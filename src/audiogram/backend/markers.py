"""Ground semantic threshold proposals in the source image, never invented pixel coordinates."""

import math

import cv2
import numpy as np
from PIL import Image

from .geometry import chart_transform, frequency_position, frequency_spacing, level_position
from .imaging import ink_masks
from .models import Chart, Position, ReadingChart


class CalibrationError(ValueError):
    pass


def source_position(chart: Chart, hz: int, db: float) -> Position | None:
    x, y = frequency_position(chart, hz), level_position(chart, db)
    if x is None or y is None:
        return None
    vector = np.linalg.inv(chart_transform(chart)) @ [x, y, 1]
    return Position(x=float(vector[0] / vector[2]), y=float(vector[1] / vector[2]))


def calibrate_chart(proposal: ReadingChart, candidates: list[dict] | None = None) -> Chart:
    if proposal.candidate_index is None and proposal.manual_calibration is None:
        raise CalibrationError("No detected grid or manual axis calibration was provided.")
    values = proposal.manual_calibration.model_dump() if proposal.manual_calibration is not None else {}
    values.update(id=proposal.id, label=proposal.label, calibration_confirmed=False,
                  frequency_interpolation=proposal.frequency_interpolation)
    if proposal.candidate_index is not None:
        if candidates is None or not 0 <= proposal.candidate_index < len(candidates):
            raise CalibrationError("Recognition references a missing grid candidate.")
        candidate = candidates[proposal.candidate_index]
        xs, ys = candidate["vertical_ticks"], candidate["horizontal_ticks"]
        frequencies = list({(tick.tick_index, tick.hz): tick for tick in proposal.frequency_ticks}.values())
        levels = sorted({(tick.tick_index, tick.db): tick for tick in proposal.level_ticks}.values(),
                        key=lambda tick: tick.tick_index)
        if len(frequencies) < 2 or len(levels) < 2:
            raise CalibrationError("Detected grid needs at least two independently labeled ticks on each axis.")
        if any(t.tick_index >= len(xs) for t in proposal.frequency_ticks) or any(
            t.tick_index >= len(ys) for t in proposal.level_ticks
        ):
            raise CalibrationError("Axis label references a missing grid tick.")
        top, bottom = ys[levels[0].tick_index], ys[levels[-1].tick_index]
        if bottom <= top:
            raise CalibrationError("Detected grid needs two distinct labeled intensity rows.")
        values.update(
            corners=candidate["corners"],
            anchors=[{"hz": tick.hz, "position": xs[tick.tick_index]} for tick in frequencies],
            top_db=levels[0].db, bottom_db=levels[-1].db,
            level_anchors=[{"db": tick.db, "position": (ys[tick.tick_index] - top) / (bottom - top)}
                           for tick in levels],
        )
        if top > 0 or bottom < 1:
            inverse = np.linalg.inv(chart_transform(Chart(**values)))
            corners = []
            for x, y in [(0, top), (1, top), (1, bottom), (0, bottom)]:
                point = inverse @ [x, y, 1]
                corners.append({"x": float(point[0] / point[2]), "y": float(point[1] / point[2])})
            values["corners"] = corners
    return Chart(**values)


class MarkerLocator:
    def __init__(self, image: Image.Image, chart: Chart):
        self.chart = chart
        self.width, self.height = 800, 1040
        matrix = chart_transform(chart)
        self.inverse = np.linalg.inv(matrix)
        warped = cv2.warpPerspective(
            np.array(image), np.diag([self.width - 1, self.height - 1, 1]) @ matrix,
            (self.width, self.height), borderValue=(255, 255, 255),
        )
        binary, _ = ink_masks(warped)
        contours, hierarchy = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        self.holes = []
        if hierarchy is not None:
            self.holes = [(contour, cv2.boundingRect(contour)) for contour, entry in zip(contours, hierarchy[0])
                          if entry[3] >= 0 and cv2.contourArea(contour) >= 3 and cv2.boundingRect(contour)[2] <= 36]
        # Only remove long, full-grid strokes, not short connecting curve segments.
        horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((1, self.width // 2), np.uint8))
        vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((self.height // 2, 1), np.uint8))
        grid = cv2.bitwise_or(horizontal, vertical)
        lines = cv2.HoughLinesP(binary, 1, np.pi / 720, 60,
                                minLineLength=min(self.width, self.height) // 3, maxLineGap=20)
        if lines is not None:
            for (x0, y0, x1, y1), in lines:
                dx, dy = abs(x1 - x0), abs(y1 - y0)
                if min(dx, dy) <= max(dx, dy) * .05:
                    cv2.line(grid, (x0, y0), (x1, y1), 255, 3)
        clean = (binary > 0) & ~(grid > 0)
        grid_ink = (grid > 0) & (binary > 0)
        if grid_ink.any():
            pixels = warped.astype(np.float32)
            paper = cv2.GaussianBlur(pixels, (0, 0), 7)
            relative_ink = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY) / np.maximum(
                cv2.cvtColor(paper, cv2.COLOR_RGB2GRAY), 1)
            contrast = 1 - pixels / np.maximum(paper, 1)
            direction = np.median(contrast[grid_ink], axis=0)
            direction /= max(float(np.linalg.norm(direction)), 1e-6)
            strength = np.linalg.norm(contrast, axis=2)
            similarity = (contrast @ direction) / np.maximum(strength, 1e-6)
            # Retain darker or differently colored marker ink, not tinted/antialiased grid ink.
            clean |= (binary > 0) & ((relative_ink < np.median(relative_ink[grid_ink]) - .12)
                                    | ((strength > .15) & (similarity < .94)))
        source_width = (math.dist(
            (chart.corners[0].x, chart.corners[0].y),
            (chart.corners[1].x, chart.corners[1].y),
        ) + math.dist(
            (chart.corners[3].x, chart.corners[3].y),
            (chart.corners[2].x, chart.corners[2].y),
        )) / 2
        kernel = max(9, int(9 * self.width / source_width)) | 1
        kernel = min(kernel, 61)
        self.score = cv2.boxFilter(clean.astype(np.float32), -1, (kernel, kernel))

    def locate(self, hz: int, db: float) -> tuple[Position | None, str | None]:
        proposal = source_position(self.chart, hz, db)
        if proposal is None:
            return None, "Threshold is outside the source calibration."
        matrix = chart_transform(self.chart)
        location = matrix @ [proposal.x, proposal.y, 1]
        target_x = float(location[0] / location[2] * (self.width - 1))
        target_y = float(location[1] / location[2] * (self.height - 1))
        x_position = target_x / (self.width - 1)
        rx = min(18, max(2, int(frequency_spacing(self.chart, x_position) * (self.width - 1) * .4)))
        y_low = level_position(self.chart, max(self.chart.top_db, db - 4.5))
        y_high = level_position(self.chart, min(self.chart.bottom_db, db + 4.5))
        if y_low is None or y_high is None:
            return None, "Threshold is outside the source calibration."
        x0, x1 = max(0, int(target_x) - rx), min(self.width, int(target_x) + rx + 1)
        y0 = max(0, int(y_low * (self.height - 1)))
        y1 = min(self.height, int(y_high * (self.height - 1)) + 1)
        if x0 >= x1 or y0 >= y1:
            return None, "Threshold is outside the source image."
        ry = max(1, target_y - y0, y1 - 1 - target_y)
        # Grid strokes split hollow markers into small enclosed regions. Rejoin their
        # interiors to locate the marker center instead of snapping to a dark rim.
        holes = [(contour, box) for contour, box in self.holes
                 if box[2] <= 2 * rx and box[3] <= y1 - y0
                 and x0 <= box[0] + (box[2] - 1) / 2 < x1
                 and y0 <= box[1] + (box[3] - 1) / 2 < y1
                 and ((box[0] + (box[2] - 1) / 2 - target_x) / rx) ** 2
                 + ((box[1] + (box[3] - 1) / 2 - target_y) / ry) ** 2 <= 1]
        if holes:
            seed, seed_box = min(holes, key=lambda item:
                ((item[1][0] + (item[1][2] - 1) / 2 - target_x) / rx) ** 2
                + ((item[1][1] + (item[1][3] - 1) / 2 - target_y) / ry) ** 2)
            seed_area = cv2.contourArea(seed)
            # Nearby curve/grid triangles are not parts of the small hollow symbol.
            holes = [(contour, box) for contour, box in holes
                     if box[2] <= seed_box[2] * 2 and box[3] <= seed_box[3] * 2
                     and seed_area / 4 <= cv2.contourArea(contour) <= seed_area * 3]
            hx = min(box[0] for _, box in holes)
            hy = min(box[1] for _, box in holes)
            hw = max(box[0] + box[2] for _, box in holes) - hx
            hh = max(box[1] + box[3] for _, box in holes) - hy
            mask = np.zeros((hh, hw), np.uint8)
            for contour, _ in holes:
                cv2.drawContours(mask, [contour - [hx, hy]], -1, 255, cv2.FILLED)
            joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
            _, _, stats, _ = cv2.connectedComponentsWithStats(joined)
            centers = [(hx + x + (w - 1) / 2, hy + y + (h - 1) / 2) for x, y, w, h, _ in stats[1:]
                       if hx + x - 1 <= target_x <= hx + x + w
                       and hy + y - 1 <= target_y <= hy + y + h
                       and self.score[hy + y:hy + y + h, hx + x:hx + x + w].max() >= .16]
            if centers:
                x, y = min(centers, key=lambda p: ((p[0] - target_x) / rx) ** 2
                           + ((p[1] - target_y) / max(1, (y1 - y0) / 2)) ** 2)
                if x0 <= x < x1 and y0 <= y < y1:
                    source = self.inverse @ [x / (self.width - 1), y / (self.height - 1), 1]
                    return Position(x=float(source[0] / source[2]), y=float(source[1] / source[2])), None
        score = self.score[y0:y1, x0:x1].copy()
        yy, xx = np.mgrid[y0:y1, x0:x1]
        distance = ((xx - target_x) / rx) ** 2 + ((yy - target_y) / ry) ** 2
        weighted = score * np.maximum(.3, 1 - .3 * distance)
        row, column = np.unravel_index(np.argmax(weighted), weighted.shape)
        if float(score[row, column]) < .16:
            return None, "No sufficiently strong marker ink near the proposed threshold."
        x, y = float(column + x0), float(row + y0)
        source = self.inverse @ [x / (self.width - 1), y / (self.height - 1), 1]
        return Position(x=float(source[0] / source[2]), y=float(source[1] / source[2])), None
