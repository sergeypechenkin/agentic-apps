import base64
import io
import warnings

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Anchor, GridCandidate, LevelTick, Position

MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_EDGE = 1800
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def normalize_image(data: bytes) -> tuple[Image.Image, str]:
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Upload a non-empty image of at most 12 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError("Only PNG, JPEG, and WebP images are supported.")
                if getattr(source, "n_frames", 1) != 1:
                    raise ValueError("Animated or multipage images are not supported.")
                if source.width * source.height > MAX_PIXELS or min(source.size) < 80:
                    raise ValueError("Image must be at least 80 pixels per side and at most 24 megapixels.")
                oriented = ImageOps.exif_transpose(source).convert("RGBA")
                background = Image.new("RGBA", oriented.size, "white")
                background.alpha_composite(oriented)
                image = background.convert("RGB")
                image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("The image is corrupt, unsupported, or exceeds the safe pixel limit.") from exc
    buffer = io.BytesIO()
    # A fresh RGB image and fresh encoder prevent source metadata from being forwarded.
    clean = Image.fromarray(np.asarray(image))
    clean.save(buffer, format="PNG")
    return clean, "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def grid_candidates(image: Image.Image) -> list[GridCandidate]:
    neutral = _grid_candidates(image, neutral_only=True)
    return neutral if neutral else _grid_candidates(image, neutral_only=False)


def ink_masks(pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 35, 12)
    paper = np.median(pixels[gray >= np.percentile(gray, 70)], axis=0).astype(np.uint8)
    lab = cv2.cvtColor(pixels, cv2.COLOR_RGB2LAB)
    paper_lab = cv2.cvtColor(paper.reshape(1, 1, 3), cv2.COLOR_RGB2LAB)[0, 0]
    chroma = np.linalg.norm(lab[:, :, 1:].astype(np.float32) - paper_lab[1:], axis=2)
    # Paper tint is not marker color; near-black ink remains usable as neutral grid ink.
    colored = binary.copy()
    colored[(chroma <= 30) | (pixels.max(axis=2) <= 60)] = 0
    return binary, colored


def _grid_candidates(image: Image.Image, neutral_only: bool) -> list[GridCandidate]:
    pixels = np.array(image)
    binary, colored = ink_masks(pixels)
    if neutral_only:
        binary[colored > 0] = 0
    h, w = binary.shape
    horizontal = cv2.morphologyEx(
        cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((1, 9), np.uint8)),
        cv2.MORPH_OPEN, np.ones((1, max(20, w // 22)), np.uint8))
    vertical = cv2.morphologyEx(
        cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8)),
        cv2.MORPH_OPEN, np.ones((max(20, h // 22), 1), np.uint8))
    merged = cv2.dilate(cv2.bitwise_or(horizontal, vertical), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(merged, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, cw, ch = cv2.boundingRect(contour)
        if cw < w * .18 or ch < h * .18 or cw * ch < w * h * .045:
            continue
        if cw / ch < .25 or cw / ch > 4:
            continue
        horizontal_profile = (horizontal[y:y + ch, x:x + cw] > 0).sum(axis=1) > cw * .45
        vertical_profile = (vertical[y:y + ch, x:x + cw] > 0).sum(axis=0) > ch * .4
        rows = int(np.count_nonzero(np.diff(np.r_[False, horizontal_profile].astype(int)) == 1))
        cols = int(np.count_nonzero(np.diff(np.r_[False, vertical_profile].astype(int)) == 1))
        if rows < 4 or cols < 3:
            continue
        candidates.append(GridCandidate(
            corners=[Position(x=x, y=y), Position(x=x + cw - 1, y=y),
                     Position(x=x + cw - 1, y=y + ch - 1), Position(x=x, y=y + ch - 1)],
            horizontal_lines=rows, vertical_lines=cols,
        ))
    # Broken grid strokes can split a chart into overlapping upper/lower contours.
    merged_candidates: list[GridCandidate] = []
    for candidate in sorted(candidates, key=lambda c: c.corners[0].y):
        left, top = candidate.corners[0].x, candidate.corners[0].y
        right, bottom = candidate.corners[2].x, candidate.corners[2].y
        for existing in merged_candidates:
            a, b = existing.corners[0], existing.corners[2]
            if abs(a.x - left) <= 5 and abs(b.x - right) <= 5 and top <= b.y and bottom >= a.y:
                x0, y0, x1, y1 = int(min(a.x, left)), int(min(a.y, top)), int(max(b.x, right)), int(max(b.y, bottom))
                existing.corners = [Position(x=x0, y=y0), Position(x=x1, y=y0),
                                    Position(x=x1, y=y1), Position(x=x0, y=y1)]
                hp = (horizontal[y0:y1 + 1, x0:x1 + 1] > 0).sum(axis=1) > (x1 - x0) * .45
                vp = (vertical[y0:y1 + 1, x0:x1 + 1] > 0).sum(axis=0) > (y1 - y0) * .4
                existing.horizontal_lines = int(np.count_nonzero(np.diff(np.r_[False, hp].astype(int)) == 1))
                existing.vertical_lines = int(np.count_nonzero(np.diff(np.r_[False, vp].astype(int)) == 1))
                break
        else:
            merged_candidates.append(candidate)
    result = []
    for candidate in merged_candidates:
        a, b = candidate.corners[0], candidate.corners[2]
        children = [c for c in merged_candidates if c is not candidate
                    and a.x <= c.corners[0].x and a.y <= c.corners[0].y
                    and b.x >= c.corners[2].x and b.y >= c.corners[2].y]
        area = (b.x - a.x) * (b.y - a.y)
        if any(area * .4 <= (c.corners[2].x - c.corners[0].x) * (c.corners[2].y - c.corners[0].y) < area * .95
               and c.horizontal_lines >= candidate.horizontal_lines * .8
               and c.vertical_lines >= candidate.vertical_lines * .6 for c in children):
            continue
        # A page frame surrounding two independent panels is not another chart.
        if any(c.corners[2].x < d.corners[0].x or d.corners[2].x < c.corners[0].x
               or c.corners[2].y < d.corners[0].y or d.corners[2].y < c.corners[0].y
               for c in children for d in children):
            continue
        x0, y0, x1, y1 = int(a.x), int(a.y), int(b.x), int(b.y)
        long_rows = cv2.morphologyEx(
            horizontal[y0:y1 + 1, x0:x1 + 1], cv2.MORPH_OPEN,
            np.ones((1, max(20, int((x1 - x0) * .35))), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        hp = ((long_rows > 0).sum(axis=1) > (x1 - x0) * .3) & (
            (horizontal[y0:y1 + 1, x0:x1 + 1] > 0).sum(axis=1) > (x1 - x0) * .4)
        rows = line_centers(hp)
        if len(rows) < 4:
            continue
        top, bottom = y0 + rows[0], y0 + rows[-1]
        vp = (vertical[int(top):int(bottom) + 1, x0:x1 + 1] > 0).sum(axis=0) > (bottom - top) * .4
        columns = line_centers(vp)
        if len(columns) < 3:
            continue
        left, right = x0 + columns[0], x0 + columns[-1]
        candidate.corners = [Position(x=left, y=top), Position(x=right, y=top),
                             Position(x=right, y=bottom), Position(x=left, y=bottom)]
        candidate.horizontal_ticks = [(y0 + value - top) / (bottom - top) for value in rows]
        candidate.vertical_ticks = [(x0 + value - left) / (right - left) for value in columns]
        candidate.horizontal_lines = len(rows)
        candidate.vertical_lines = len(columns)
        result.append(candidate)
    return sorted(result, key=lambda c: (c.corners[0].x, c.corners[0].y))[:12]


def line_centers(profile: np.ndarray) -> list[float]:
    indices = np.flatnonzero(profile)
    if not len(indices):
        return []
    groups = np.split(indices, np.flatnonzero(np.diff(indices) > 3) + 1)
    return [float(group.mean()) for group in groups]


def printed_frequency_ticks(image: Image.Image, candidate: dict, labels: list[int]) -> list[Anchor] | None:
    labels = sorted(set(labels))
    left, top = candidate["corners"][0]["x"], candidate["corners"][0]["y"]
    right, bottom = candidate["corners"][2]["x"], candidate["corners"][2]["y"]
    width, height = right - left, bottom - top
    ticks = candidate["vertical_ticks"]
    if len(labels) < 2 or len(ticks) < len(labels):
        return None
    binary, _ = ink_masks(np.array(image))
    x0, x1 = max(0, int(left) - 35), min(image.width, int(right) + 35)
    bands = [(max(0, int(top) - 80), max(0, int(top) - 8)),
             (min(image.height, int(bottom) + 8), min(image.height, int(bottom) + 80))]
    for y0, y1 in bands:
        if y1 <= y0:
            continue
        ink = binary[y0:y1, x0:x1]
        strokes = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(18, int(height * .06)), 1), np.uint8))
        ink = cv2.bitwise_and(ink, cv2.bitwise_not(strokes))
        words = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((2, 6), np.uint8))
        _, _, stats, _ = cv2.connectedComponentsWithStats(words)
        rows: list[list[tuple[float, float, float]]] = []
        for x, y, w, h, area in stats[1:]:
            if w < 5 or h < 5 or h > max(30, height * .08) or w > width * .18:
                continue
            word = (x0 + x + (w - 1) / 2, y0 + y + (h - 1) / 2, float(h))
            for row in rows:
                if abs(word[1] - row[0][1]) <= max(word[2], row[0][2]) * .5:
                    row.append(word)
                    break
            else:
                rows.append([word])
        rows.sort(key=lambda row: abs(row[0][1] - (top if y1 <= top else bottom)))
        words_to_match = []
        for row in rows[:2]:
            words_to_match.extend(row)
            if len(words_to_match) != len(labels):
                continue
            matched: dict[int, int] = {}
            for x, _, _ in words_to_match:
                position = (x - left) / width
                index = min(range(len(ticks)), key=lambda i: abs(ticks[i] - position))
                spacing = min(abs(ticks[index] - tick) for i, tick in enumerate(ticks) if i != index)
                if abs(ticks[index] - position) <= min(.045, spacing * .35 + 3 / width):
                    matched[index] = matched.get(index, 0) + 1
            # Complete closest label rows only; a caption must not fill a missing frequency.
            if len(matched) == len(labels) and all(count == 1 for count in matched.values()):
                return [Anchor(hz=hz, position=ticks[index]) for hz, index in zip(labels, sorted(matched))]
    return None


def printed_level_ticks(image: Image.Image, candidate: dict, labels: list[float]) -> list[LevelTick] | None:
    labels = sorted(set(labels))
    ticks = candidate["horizontal_ticks"]
    if len(labels) < 2 or len(ticks) < len(labels):
        return None
    left, top = candidate["corners"][0]["x"], candidate["corners"][0]["y"]
    right, bottom = candidate["corners"][2]["x"], candidate["corners"][2]["y"]
    height = bottom - top
    y0, y1 = max(0, int(top) - 20), min(image.height, int(bottom) + 21)
    bands = [(max(0, int(left) - 65), max(0, int(left) - 6)),
             (min(image.width, int(right) + 6), min(image.width, int(right) + 65))]
    binary, _ = ink_masks(np.array(image))
    for x0, x1 in bands:
        if x1 <= x0:
            continue
        ink = binary[y0:y1, x0:x1]
        strokes = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(30, int(height * .08)), 1), np.uint8))
        ink = cv2.bitwise_and(ink, cv2.bitwise_not(strokes))
        profile = (ink > 0).sum(axis=1) >= 2
        indices = np.flatnonzero(profile)
        if not len(indices):
            continue
        groups = np.split(indices, np.flatnonzero(np.diff(indices) > 3) + 1)
        matched: dict[int, int] = {}
        for group in groups:
            if not 5 <= group[-1] - group[0] + 1 <= max(30, height * .08):
                continue
            position = (y0 + (group[0] + group[-1]) / 2 - top) / height
            index = min(range(len(ticks)), key=lambda i: abs(ticks[i] - position))
            spacing = min(abs(ticks[index] - tick) for i, tick in enumerate(ticks) if i != index)
            if abs(ticks[index] - position) <= min(.035, spacing * .35 + 3 / height):
                matched[index] = matched.get(index, 0) + 1
        if len(matched) == len(labels) and all(count == 1 for count in matched.values()):
            return [LevelTick(db=db, tick_index=index) for db, index in zip(labels, sorted(matched))]
    return None
