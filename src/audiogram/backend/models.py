from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Position(StrictModel):
    x: float = Field(ge=0)
    y: float = Field(ge=0)


class Anchor(StrictModel):
    position: float = Field(ge=0, le=1)
    hz: int = Field(ge=125, le=16000)


class LevelAnchor(StrictModel):
    position: float = Field(ge=0, le=1)
    db: float = Field(ge=-30, le=140)


class Chart(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(max_length=160)
    corners: list[Position] = Field(min_length=4, max_length=4)
    top_db: float = Field(ge=-30, le=130)
    bottom_db: float = Field(ge=-20, le=140)
    anchors: list[Anchor] = Field(min_length=2, max_length=24)
    frequency_interpolation: Literal["linear", "logarithmic"] = "logarithmic"
    level_anchors: list[LevelAnchor] = Field(default_factory=list, max_length=32)
    calibration_confirmed: bool

    @model_validator(mode="after")
    def validate_axes(self):
        if self.bottom_db <= self.top_db:
            raise PydanticCustomError("axis_level_range", "Bottom intensity must exceed top intensity.")
        anchors = sorted(self.anchors, key=lambda a: a.position)
        for left, right in zip(anchors, anchors[1:]):
            if right.position - left.position < 0.005 or right.hz <= left.hz:
                raise PydanticCustomError("axis_frequency_order", "Frequency anchors must have distinct increasing positions and Hz.")
        self.anchors = anchors
        levels = sorted(self.level_anchors, key=lambda a: a.position)
        for anchor in levels:
            if not self.top_db <= anchor.db <= self.bottom_db:
                raise PydanticCustomError("axis_level_range", "Level anchors must lie within the chart range.")
            if (anchor.position == 0 and anchor.db != self.top_db
                    or anchor.position == 1 and anchor.db != self.bottom_db):
                raise PydanticCustomError("axis_level_boundary", "Level boundary anchors must match top/bottom intensity.")
        effective = [a for a in levels if 0 < a.position < 1]
        effective = [LevelAnchor(position=0, db=self.top_db), *effective,
                     LevelAnchor(position=1, db=self.bottom_db)]
        for left, right in zip(effective, effective[1:]):
            if right.position - left.position < .005 or right.db <= left.db:
                raise PydanticCustomError("axis_level_order", "Level anchors must have distinct increasing positions and dB.")
        if len({a.position for a in levels}) != len(levels):
            raise PydanticCustomError("axis_level_duplicates", "Duplicate level anchor positions.")
        self.level_anchors = levels
        return self


class Series(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    chart_id: str = Field(min_length=1, max_length=80)
    label: str = Field(max_length=160)
    ear: Literal["right", "left", "unknown"]
    conduction: Literal["air", "bone", "unknown"]
    masking: Literal["masked", "unmasked", "unknown"]


class Point(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    series_id: str = Field(min_length=1, max_length=80)
    source: Position
    response: Literal["measured", "no_response", "unreadable"]
    reviewed: bool
    note: str = Field(max_length=300)


class Proposals(StrictModel):
    charts: list[Chart] = Field(max_length=12)
    series: list[Series] = Field(max_length=80)
    points: list[Point] = Field(max_length=600)
    warnings: list[str] = Field(max_length=80)

    @model_validator(mode="after")
    def references(self):
        for name in ("charts", "series", "points"):
            identifiers = [item.id for item in getattr(self, name)]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError(f"Duplicate {name} identifiers.")
        chart_ids = {c.id for c in self.charts}
        series_ids = {s.id for s in self.series}
        if any(s.chart_id not in chart_ids for s in self.series):
            raise ValueError("Series references a missing chart.")
        if any(p.series_id not in series_ids for p in self.points):
            raise ValueError("Point references a missing series.")
        return self


class FrequencyTick(StrictModel):
    tick_index: int = Field(ge=0, le=63)
    hz: int = Field(ge=125, le=16000)


class LevelTick(StrictModel):
    tick_index: int = Field(ge=0, le=63)
    db: float = Field(ge=-30, le=140)


class ManualCalibration(Chart):
    frequency_interpolation: Literal["linear", "logarithmic"]
    level_anchors: list[LevelAnchor] = Field(max_length=32)


class ReadingChart(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(max_length=160)
    frequency_interpolation: Literal["linear", "logarithmic"]
    candidate_index: int | None
    frequency_ticks: list[FrequencyTick] = Field(max_length=24)
    level_ticks: list[LevelTick] = Field(max_length=32)
    manual_calibration: ManualCalibration | None


class Reading(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    series_id: str = Field(min_length=1, max_length=80)
    frequency_hz: int = Field(ge=125, le=16000)
    intensity_db: float | None = Field(ge=-30, le=140)
    response: Literal["measured", "no_response", "unreadable"]
    note: str = Field(max_length=300)


class VisionReadings(StrictModel):
    charts: list[ReadingChart] = Field(max_length=12)
    series: list[Series] = Field(max_length=80)
    readings: list[Reading] = Field(max_length=600)
    warnings: list[str] = Field(max_length=80)


class MeasurementRequest(Proposals):
    width: int = Field(gt=0, le=5000)
    height: int = Field(gt=0, le=5000)


class MeasuredPoint(Point):
    frequency_hz: int | None
    raw_frequency_hz: int | None
    intensity_db: float | None
    raw_intensity_db: float | None
    rectified: Position | None
    issues: list[str]


class MeasurementResult(StrictModel):
    charts: list[Chart]
    series: list[Series]
    points: list[MeasuredPoint]
    warnings: list[str]


class GridCandidate(StrictModel):
    corners: list[Position]
    horizontal_lines: int
    vertical_lines: int
    horizontal_ticks: list[float] = Field(default_factory=list)
    vertical_ticks: list[float] = Field(default_factory=list)


class AnalysisResult(MeasurementResult):
    width: int
    height: int
    image_data_url: str
    grid_candidates: list[GridCandidate]
