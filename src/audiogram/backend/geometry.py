import math

import cv2
import numpy as np

from .models import Chart, MeasuredPoint, MeasurementRequest, MeasurementResult, Position

STANDARD_FREQUENCIES = (125, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 10000, 12000, 16000)


def chart_transform(chart: Chart) -> np.ndarray:
    corners = np.array([[p.x, p.y] for p in chart.corners], dtype=np.float32)
    contour = corners.reshape(-1, 1, 2)
    if not cv2.isContourConvex(contour) or cv2.contourArea(contour) < 100:
        raise ValueError(f"Chart {chart.id}: corners must form a convex quadrilateral of at least 100 pixels.")
    if cv2.contourArea(contour, oriented=True) <= 0:
        raise ValueError(f"Chart {chart.id}: use top-left, top-right, bottom-right, bottom-left corner order.")
    matrix = cv2.getPerspectiveTransform(
        corners, np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32)
    )
    if not np.isfinite(matrix).all() or np.linalg.cond(matrix) > 1e10:
        raise ValueError(f"Chart {chart.id}: degenerate calibration.")
    return matrix


def rectify(matrix: np.ndarray, source: Position) -> tuple[float, float]:
    value = matrix @ np.array([source.x, source.y, 1])
    if abs(value[2]) < 1e-12:
        raise ValueError("Source point cannot be mapped to the chart plane.")
    return float(value[0] / value[2]), float(value[1] / value[2])


def interpolate(value: float, anchors: list[tuple[float, float]], logarithmic: bool = False) -> float | None:
    for coordinate, result in anchors:
        if abs(value - coordinate) < 1e-9:
            return result
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x0 < value < x1:
            ratio = (value - x0) / (x1 - x0)
            return y0 * math.exp(math.log(y1 / y0) * ratio) if logarithmic else y0 + (y1 - y0) * ratio
    return None


def frequency_position(chart: Chart, hz: int) -> float | None:
    pairs = [(a.hz, a.position) for a in chart.anchors]
    if chart.frequency_interpolation == "logarithmic":
        pairs = [(math.log(value), position) for value, position in pairs]
        return interpolate(math.log(hz), pairs)
    return interpolate(hz, pairs)


def level_pairs(chart: Chart) -> list[tuple[float, float]]:
    return [(0., chart.top_db), *[(a.position, a.db) for a in chart.level_anchors if 0 < a.position < 1],
            (1., chart.bottom_db)]


def level_position(chart: Chart, db: float) -> float | None:
    return interpolate(db, [(value, position) for position, value in level_pairs(chart)])


def frequency_spacing(chart: Chart, position: float) -> float:
    positions = [frequency_position(chart, hz) for hz in {*STANDARD_FREQUENCIES, *(a.hz for a in chart.anchors)}]
    gaps = [abs(value - position) for value in positions
            if value is not None and abs(value - position) > 1e-8]
    return min(gaps, default=.055)


def frequency_at(chart: Chart, x: float) -> int | None:
    # Snap to an explicit tick before considering supported intermediate frequencies.
    nearest_anchor = min(chart.anchors, key=lambda a: abs(a.position - x))
    tolerance = min(.022, frequency_spacing(chart, nearest_anchor.position) * .4)
    if abs(nearest_anchor.position - x) <= tolerance:
        return nearest_anchor.hz
    hz = interpolate(x, [(a.position, a.hz) for a in chart.anchors],
                     chart.frequency_interpolation == "logarithmic")
    if hz is None:
        return None
    nearest = min(STANDARD_FREQUENCIES, key=lambda f: abs(math.log(f / hz)))
    return nearest if abs(math.log(nearest / hz)) <= .055 else None


def measure(request: MeasurementRequest) -> MeasurementResult:
    charts = {c.id: c for c in request.charts}
    series = {s.id: s for s in request.series}
    matrices = {}
    for chart in request.charts:
        for corner in chart.corners:
            if corner.x > request.width or corner.y > request.height:
                raise ValueError(f"Chart {chart.id}: corner outside the source image.")
        matrices[chart.id] = chart_transform(chart)
    measured = []
    for point in request.points:
        group = series[point.series_id]
        chart = charts[group.chart_id]
        issues = []
        hz = raw_hz = raw = db = rectified = None
        if not chart.calibration_confirmed:
            issues.append("Calibration requires confirmation.")
        if group.ear == "unknown":
            issues.append("Ear is unresolved.")
        if group.conduction == "unknown":
            issues.append("Conduction is unresolved.")
        if group.masking == "unknown":
            issues.append("Masking is unresolved.")
        if not point.reviewed:
            issues.append("Source marker requires review.")
        if point.source.x > request.width or point.source.y > request.height:
            issues.append("Marker is outside the source image.")
        else:
            x, y = rectify(matrices[chart.id], point.source)
            if not -0.005 <= x <= 1.005 or not -0.005 <= y <= 1.005:
                issues.append("Marker is outside the calibrated chart.")
            else:
                if not 0 <= x <= 1 or not 0 <= y <= 1:
                    issues.append("Marker within 0.5% grid-edge tolerance; clamped to boundary. Check source alignment.")
                x, y = min(1., max(0., x)), min(1., max(0., y))
                rectified = Position(x=x, y=y)
                hz = frequency_at(chart, x)
                if hz is None:
                    issues.append("Frequency is not on a supported or explicitly calibrated tick.")
                else:
                    raw_hz = hz
                    hz = ((hz + 5) // 10) * 10
                    if hz != raw_hz:
                        issues.append("Frequency rounded to nearest 10 Hz; source frequency retained.")
                if point.response == "unreadable":
                    issues.append("Unreadable marker; no intensity reported.")
                else:
                    intensity = interpolate(y, level_pairs(chart))
                    if intensity is None:
                        raise ValueError("Marker cannot be mapped to the source intensity anchors.")
                    raw = round(intensity, 3)
                    # Consistent nearest-5 rounding, including negative levels (no bankers' rounding).
                    db = float(math.floor(raw / 5 + 0.5) * 5)
                    if abs(db - raw) > 0.01:
                        issues.append("Intensity rounded to nearest 5 dB; raw measurement retained.")
                    if raw < -10 or raw > 120:
                        issues.append("Intensity is outside the regenerated chart range (-10 to 120 dB).")
        measured.append(MeasuredPoint(
            **point.model_dump(), frequency_hz=hz, raw_frequency_hz=raw_hz, intensity_db=db,
            raw_intensity_db=raw, rectified=rectified, issues=issues,
        ))
    seen = set()
    for point in measured:
        key = (point.series_id, point.frequency_hz)
        if point.frequency_hz is not None:
            if key in seen:
                for other in measured:
                    if (other.series_id, other.frequency_hz) == key:
                        if "Multiple markers at this frequency; separate series or correct duplicates." not in other.issues:
                            other.issues.append("Multiple markers at this frequency; separate series or correct duplicates.")
            seen.add(key)
    return MeasurementResult(charts=request.charts, series=request.series, points=measured, warnings=request.warnings)
