import io
import json
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from openai import AuthenticationError
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
from pydantic import ValidationError
import httpx

from backend.geometry import chart_transform, frequency_at, measure, rectify
from backend.imaging import MAX_BYTES, grid_candidates, line_centers, normalize_image, printed_frequency_ticks, printed_level_ticks
from backend.main import app
from backend.models import Chart, MeasurementRequest, Position, Proposals, ReadingChart, VisionReadings
from backend.markers import CalibrationError, MarkerLocator, calibrate_chart, source_position

client = TestClient(app)


def request():
    return {
        "width": 1000, "height": 1000,
        "charts": [{
            "id": "c1", "label": "Right source", "corners": [
                {"x": 100, "y": 100}, {"x": 700, "y": 100},
                {"x": 700, "y": 880}, {"x": 100, "y": 880},
            ], "top_db": -10, "bottom_db": 120,
            "anchors": [{"position": i / 6, "hz": f} for i, f in enumerate([125, 250, 500, 1000, 2000, 4000, 8000])],
            "calibration_confirmed": True,
        }],
        "series": [{"id": "s1", "chart_id": "c1", "label": "Right air", "ear": "right", "conduction": "air", "masking": "unmasked"}],
        "points": [{"id": "p1", "series_id": "s1", "source": {"x": 100, "y": 460}, "response": "measured", "reviewed": True, "note": ""}],
        "warnings": [],
    }


def reading_chart(body=None, **changes):
    candidate = changes.pop("candidate_index", None)
    frequencies = changes.pop("frequency_ticks", [])
    levels = changes.pop("level_ticks", [])
    values = {**(body or request()["charts"][0]), "frequency_interpolation": "logarithmic",
              "level_anchors": [], **changes}
    return ReadingChart(
        id=values["id"], label=values["label"], frequency_interpolation=values["frequency_interpolation"],
        candidate_index=candidate, frequency_ticks=frequencies, level_ticks=levels,
        manual_calibration=values if candidate is None else None,
    )


def image_bytes(grid=True, markers=False):
    image = Image.new("RGB", (800, 950), "white")
    draw = ImageDraw.Draw(image)
    if grid:
        for i in range(7):
            draw.line((100 + i * 100, 100, 100 + i * 100, 880), fill="gray", width=1)
        for i in range(14):
            draw.line((100, 100 + i * 60, 700, 100 + i * 60), fill="gray", width=1)
    if markers:
        draw.ellipse((94, 454, 106, 466), outline="red", width=3)
    buffer = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("patient", "MUST_NOT_LEAVE_IMAGE")
    image.save(buffer, format="PNG", pnginfo=metadata)
    return buffer.getvalue()


def test_frequency_rounding_preserves_source_frequency_and_decibels():
    result = measure(MeasurementRequest(**request()))
    point = result.points[0]
    assert (point.frequency_hz, point.raw_frequency_hz, point.intensity_db, point.raw_intensity_db) == (130, 125, 50, 50)
    assert point.source.model_dump() == request()["points"][0]["source"]
    assert point.issues == ["Frequency rounded to nearest 10 Hz; source frequency retained."]


@pytest.mark.parametrize("hz,expected", [(125, 130), (126, 130), (129, 130), (130, 130),
                                       (134, 130), (135, 140), (136, 140), (15999, 16000), (16000, 16000)])
@pytest.mark.parametrize("response", ["measured", "no_response", "unreadable"])
def test_nearest_ten_frequency_boundaries_and_response_states(hz, expected, response):
    body = request()
    body["charts"][0]["anchors"] = [{"hz": hz, "position": 0}, {"hz": 16000, "position": 1}] if hz < 16000 else [
        {"hz": 125, "position": 0}, {"hz": 16000, "position": 1}]
    body["points"][0]["source"]["x"] = 100 if hz < 16000 else 700
    body["points"][0]["response"] = response
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.frequency_hz == expected and point.frequency_hz % 10 == 0
    assert point.raw_frequency_hz == hz
    assert point.source.model_dump() == body["points"][0]["source"]
    assert point.intensity_db == (None if response == "unreadable" else 50)
    assert any(issue.startswith("Frequency rounded") for issue in point.issues) == (hz != expected)


def test_rounded_frequency_collisions_are_explicit_duplicates():
    body = request()
    body["charts"][0]["anchors"] = [{"hz": 125, "position": 0}, {"hz": 129, "position": .5},
                                    {"hz": 8000, "position": 1}]
    body["points"].append({**body["points"][0], "id": "p2", "source": {"x": 400, "y": 460}})
    points = measure(MeasurementRequest(**body)).points
    assert [point.frequency_hz for point in points] == [130, 130]
    assert [point.raw_frequency_hz for point in points] == [125, 129]
    assert all(any("Multiple markers" in issue for issue in point.issues) for point in points)


def test_low_contrast_hollow_marker_is_not_discarded():
    image = Image.new("RGB", (800, 950), "white")
    draw = ImageDraw.Draw(image)
    for x in range(100, 701, 100):
        draw.line((x, 100, x, 880), fill=210)
    for y in range(100, 881, 60):
        draw.line((100, y, 700, y), fill=210)
    draw.ellipse((396, 456, 404, 464), outline=(135, 135, 135), width=2)
    source, problem = MarkerLocator(image, Chart(**request()["charts"][0])).locate(1000, 50)
    assert problem is None and source is not None
    assert source.x == pytest.approx(400, abs=4)
    assert source.y == pytest.approx(460, abs=4)


def test_numbered_ticks_preserve_inset_frequencies_and_nonlinear_levels():
    original = request()["charts"][0]
    candidate = {
        "corners": original["corners"],
        "vertical_ticks": [0, .1, .24, .39, .48, .61, .75, .91, 1],
        "horizontal_ticks": [0, .1, .3, .7, 1],
    }
    proposal = reading_chart(
        candidate_index=0, top_db=10,
        frequency_ticks=[{"tick_index": i + 1, "hz": hz}
                         for i, hz in enumerate([125, 250, 500, 1000, 2000, 4000, 8000])],
        level_ticks=[{"tick_index": i, "db": db} for i, db in enumerate([-10, 0, 20, 70, 120])],
    )
    chart = calibrate_chart(proposal, [candidate])
    assert chart.top_db == -10 and chart.bottom_db == 120
    assert [a.position for a in chart.anchors] == candidate["vertical_ticks"][1:-1]
    assert [a.db for a in chart.level_anchors] == [-10, 0, 20, 70, 120]
    assert not chart.calibration_confirmed


@pytest.mark.parametrize("kind", ["missing_grid", "missing_tick", "duplicate_tick", "reversed_labels"])
def test_invalid_numbered_calibration_is_not_silently_repaired(kind):
    candidate = {"corners": request()["charts"][0]["corners"],
                 "vertical_ticks": [0, .5, 1], "horizontal_ticks": [0, .3, 1]}
    changes = {"candidate_index": 0, "frequency_ticks": [{"tick_index": 0, "hz": 125}, {"tick_index": 2, "hz": 8000}],
               "level_ticks": [{"tick_index": 0, "db": -10}, {"tick_index": 2, "db": 120}]}
    if kind == "missing_grid": changes["candidate_index"] = 5
    if kind == "missing_tick": changes["frequency_ticks"][1]["tick_index"] = 9
    if kind == "duplicate_tick": changes["level_ticks"][0]["tick_index"] = 2
    if kind == "reversed_labels": changes["level_ticks"][0]["db"] = 130
    with pytest.raises(ValueError):
        calibrate_chart(reading_chart(**changes), [candidate])


def test_unlabeled_outer_rows_are_trimmed_without_extrapolating_the_scale():
    candidate = {"corners": request()["charts"][0]["corners"],
                 "vertical_ticks": [0, .5, 1], "horizontal_ticks": [0, .1, .3, .7, 1]}
    proposal = reading_chart(
        candidate_index=0, frequency_ticks=[{"tick_index": 0, "hz": 125}, {"tick_index": 2, "hz": 8000}],
        level_ticks=[{"tick_index": 1, "db": 0}, {"tick_index": 3, "db": 80}],
    )
    chart = calibrate_chart(proposal, [candidate])
    assert (chart.top_db, chart.bottom_db) == (0, 80)
    assert chart.corners[0].y == pytest.approx(178)
    assert chart.corners[2].y == pytest.approx(646)
    assert [a.position for a in chart.level_anchors] == [0, 1]
    point = source_position(chart, 1000, 40)
    assert point is not None and point.y == pytest.approx(412)
    assert source_position(chart, 1000, -10) is None
    body = request()
    body["charts"] = [chart.model_dump()]
    body["points"][0]["source"] = point.model_dump()
    assert measure(MeasurementRequest(**body)).points[0].intensity_db == 40
    from backend.recognition import extract
    image, url = normalize_image(image_bytes())
    readings = VisionReadings(charts=[proposal], series=body["series"], readings=[], warnings=[])
    with patch("backend.recognition.client") as mocked:
        mocked.return_value.responses.parse.return_value = SimpleNamespace(output_parsed=readings)
        result = extract(url, 800, 950, [candidate], image)
    assert any("Unlabeled outer grid rows" in warning for warning in result.warnings)


@pytest.mark.parametrize("repeated", ["frequency", "level", "both"])
def test_repeated_identical_axis_labels_do_not_create_duplicate_anchors(repeated):
    candidate = {"corners": request()["charts"][0]["corners"],
                 "vertical_ticks": [0, .5, 1], "horizontal_ticks": [0, .3, 1]}
    frequencies = [{"tick_index": 0, "hz": 125}, {"tick_index": 2, "hz": 8000}]
    levels = [{"tick_index": 0, "db": -10}, {"tick_index": 1, "db": 20}, {"tick_index": 2, "db": 120}]
    if repeated in {"frequency", "both"}:
        frequencies += [frequencies[0].copy()]
    if repeated in {"level", "both"}:
        levels += [levels[0].copy()]
    chart = calibrate_chart(reading_chart(candidate_index=0, frequency_ticks=frequencies, level_ticks=levels),
                            [candidate])
    assert len(chart.anchors) == 2 and len(chart.level_anchors) == 3


@pytest.mark.parametrize("interpolation,hz", [("linear", 750), ("logarithmic", 750), ("linear", 250)])
def test_frequency_scale_forward_and_inverse_round_trip(interpolation, hz):
    body = request()
    body["charts"][0].update(
        frequency_interpolation=interpolation, anchors=[{"hz": 125, "position": 0}, {"hz": 8000, "position": 1}],
    )
    chart = Chart(**body["charts"][0])
    point = source_position(chart, hz, 45)
    assert point is not None
    expected_x = ((hz - 125) / (8000 - 125) if interpolation == "linear"
                  else np.log(hz / 125) / np.log(8000 / 125))
    assert point.x == pytest.approx(100 + expected_x * 600)
    body["points"][0]["source"] = point.model_dump()
    result = measure(MeasurementRequest(**body)).points[0]
    assert (result.frequency_hz, result.intensity_db) == (hz, 45)


def test_irregular_frequency_and_nonlinear_intensity_round_trip():
    body = request()
    body["charts"][0].update(
        frequency_interpolation="linear",
        anchors=[{"hz": hz, "position": position} for hz, position in
                 [(125, .05), (500, .2), (750, .35), (1000, .6), (4000, .8), (8000, .97)]],
        level_anchors=[{"db": 20, "position": .1}, {"db": 60, "position": .7}],
    )
    chart = Chart(**body["charts"][0])
    point = source_position(chart, 750, 40)
    assert point is not None
    assert (point.x, point.y) == pytest.approx((310, 412))
    body["points"][0]["source"] = point.model_dump()
    result = measure(MeasurementRequest(**body)).points[0]
    assert (result.frequency_hz, result.intensity_db) == (750, 40)
    assert source_position(chart, 16000, 40) is None


def test_dense_linear_frequency_ticks_do_not_snap_to_the_wrong_neighbor():
    chart = Chart(**{**request()["charts"][0], "frequency_interpolation": "linear",
                     "anchors": [{"hz": 125, "position": 0}, {"hz": 8000, "position": 1}]})
    assert frequency_at(chart, (250 - 125) / (8000 - 125)) == 250
    assert frequency_at(chart, (500 - 125) / (8000 - 125)) == 500


@pytest.mark.parametrize("levels", [
    [{"position": .2, "db": 20}, {"position": .2, "db": 30}],
    [{"position": .2, "db": 60}, {"position": .5, "db": 30}],
    [{"position": 0, "db": 0}],
    [{"position": 1, "db": 110}],
    [{"position": .5, "db": 130}],
    [{"position": .2, "db": 20}, {"position": .202, "db": 30}],
])
def test_invalid_nonlinear_level_anchors_are_rejected(levels):
    with pytest.raises(ValidationError):
        Chart(**{**request()["charts"][0], "level_anchors": levels})


@pytest.mark.parametrize("index,hz", list(enumerate([125, 250, 500, 1000, 2000, 4000, 8000])))
def test_all_major_frequency_ticks(index, hz):
    body = request()
    body["points"][0]["source"]["x"] = 100 + index * 100
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.frequency_hz == ((hz + 5) // 10) * 10 and point.raw_frequency_hz == hz


@pytest.mark.parametrize("db", [-10, -5, 0, 5, 35, 65, 120])
def test_downward_axis_and_five_db(db):
    body = request()
    body["points"][0]["source"]["y"] = 100 + (db + 10) * 6
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.intensity_db == db
    assert abs(point.raw_intensity_db - db) < .001


def test_perspective_rectification_known_truth():
    body = request()
    chart = body["charts"][0]
    chart["corners"] = [{"x": 70, "y": 130}, {"x": 720, "y": 75},
                        {"x": 790, "y": 850}, {"x": 110, "y": 920}]
    matrix = chart_transform(Chart(**chart))
    inverse = np.linalg.inv(matrix)
    for x, y in [(0, 0), (.5, 55 / 130), (1, 1), (2 / 6, 75 / 130)]:
        source = inverse @ [x, y, 1]
        actual = rectify(matrix, Position(x=source[0] / source[2], y=source[1] / source[2]))
        assert actual == pytest.approx((x, y), abs=1e-6)
    source = inverse @ [.5, 55 / 130, 1]
    body["points"][0]["source"] = {"x": source[0] / source[2], "y": source[1] / source[2]}
    result = measure(MeasurementRequest(**body)).points[0]
    assert (result.frequency_hz, result.intensity_db) == (1000, 45)


def test_nonstandard_source_spacing_and_y_range():
    body = request()
    chart = body["charts"][0]
    chart["top_db"], chart["bottom_db"] = -10, 90
    chart["anchors"] = [{"position": x, "hz": hz} for x, hz in [(0, 250), (.2, 500), (.4, 1000), (.6, 2000), (.8, 4000), (1, 8000)]]
    body["points"][0]["source"] = {"x": 340, "y": 490}
    result = measure(MeasurementRequest(**body)).points[0]
    assert (result.frequency_hz, result.intensity_db) == (1000, 40)


def test_explicit_intermediate_tick():
    body = request()
    body["charts"][0]["anchors"].insert(4, {"position": .58, "hz": 1500})
    body["points"][0]["source"]["x"] = 100 + .58 * 600
    assert measure(MeasurementRequest(**body)).points[0].frequency_hz == 1500


def test_unknown_frequency_not_silently_snapped():
    body = request()
    body["points"][0]["source"]["x"] = 138
    result = measure(MeasurementRequest(**body)).points[0]
    assert result.frequency_hz is None
    assert result.raw_frequency_hz is None
    assert any("supported" in issue for issue in result.issues)


def test_no_response_and_unreadable_are_not_zero():
    body = request()
    body["points"][0]["response"] = "no_response"
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.response == "no_response" and point.intensity_db == 50
    body["points"][0]["response"] = "unreadable"
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.intensity_db is None and point.raw_intensity_db is None


def test_rounding_retains_raw_value():
    body = request()
    body["points"][0]["source"]["y"] = 100 + 62 * 6
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.intensity_db == 50 and point.raw_intensity_db == 52
    assert any("rounded" in issue for issue in point.issues)


def test_unresolved_series_and_calibration_require_review():
    body = request()
    body["charts"][0]["calibration_confirmed"] = False
    body["series"][0]["ear"] = "unknown"
    body["points"][0]["reviewed"] = False
    point = measure(MeasurementRequest(**body)).points[0]
    assert any("Calibration" in issue for issue in point.issues)
    assert any("Ear" in issue for issue in point.issues)
    assert any("review" in issue for issue in point.issues)


def test_out_of_chart_does_not_extrapolate():
    body = request()
    body["points"][0]["source"]["y"] = 960
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.intensity_db is None and point.frequency_hz is None


def test_near_boundary_marker_requires_explicit_alignment_note():
    body = request()
    body["points"][0]["source"]["x"] = 99
    point = measure(MeasurementRequest(**body)).points[0]
    assert point.frequency_hz == 130 and point.raw_frequency_hz == 125 and point.intensity_db == 50
    assert any("clamped" in issue for issue in point.issues)


def test_duplicate_markers_are_flagged():
    body = request()
    body["points"].append({**body["points"][0], "id": "p2"})
    assert all(any("Multiple markers" in issue for issue in p.issues)
               for p in measure(MeasurementRequest(**body)).points)


def test_adjacent_charts_and_multiple_same_ear_exams_remain_independent():
    body = request()
    body["width"] = 1800
    second = {**body["charts"][0], "id": "c2", "label": "Left source", "top_db": 0, "bottom_db": 100,
              "corners": [{"x": 900, "y": 100}, {"x": 1500, "y": 100},
                          {"x": 1500, "y": 880}, {"x": 900, "y": 880}]}
    body["charts"].append(second)
    body["series"].extend([
        {"id": "s2", "chart_id": "c2", "label": "Left bone", "ear": "left", "conduction": "bone", "masking": "masked"},
        {**body["series"][0], "id": "s3", "label": "Right after examination"},
    ])
    body["points"].extend([
        {**body["points"][0], "id": "p2", "series_id": "s2", "source": {"x": 900, "y": 412}},
        {**body["points"][0], "id": "p3", "series_id": "s3", "source": {"x": 100, "y": 220}},
    ])
    result = measure(MeasurementRequest(**body))
    assert [(p.series_id, p.frequency_hz, p.intensity_db) for p in result.points] == [
        ("s1", 130, 50), ("s2", 130, 40), ("s3", 130, 10),
    ]
    assert all(p.issues == ["Frequency rounded to nearest 10 Hz; source frequency retained."] for p in result.points)


def test_model_extraction_never_self_confirms_and_disables_response_storage():
    from backend.recognition import extract
    body = request()
    proposal = VisionReadings(
        charts=[reading_chart(body["charts"][0])],
        series=body["series"],
        readings=[{"id": "p1", "series_id": "s1", "frequency_hz": 125, "intensity_db": 50,
                   "response": "measured", "note": ""}], warnings=[],
    )
    result = SimpleNamespace(output_parsed=proposal)
    image, url = normalize_image(image_bytes(markers=True))
    with patch("backend.recognition.client") as mocked:
        mocked.return_value.responses.parse.return_value = result
        proposals = extract(url, 800, 950, [], image)
        kwargs = mocked.return_value.responses.parse.call_args.kwargs
    assert kwargs["store"] is False
    assert kwargs["reasoning"] == {"effort": "medium"}
    assert all(not c.calibration_confirmed for c in proposals.charts)
    assert all(not p.reviewed for p in proposals.points)


def test_indexed_vision_contract_does_not_request_duplicate_pixel_estimates():
    proposal = reading_chart(candidate_index=0)
    assert proposal.manual_calibration is None
    assert not {"corners", "anchors", "level_anchors"} & proposal.model_dump().keys()
    assert '"default"' not in json.dumps(VisionReadings.model_json_schema())
    with pytest.raises(CalibrationError, match="No detected grid"):
        calibrate_chart(ReadingChart(**{**proposal.model_dump(), "candidate_index": None}), [])


def test_inference_timeout_is_bounded_without_hidden_retries(monkeypatch):
    from backend.recognition import client as inference_client
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    inference_client.cache_clear()
    with patch("backend.recognition.DefaultAzureCredential"), patch("backend.recognition.get_bearer_token_provider"), \
            patch("backend.recognition.OpenAI") as factory:
        inference_client()
        arguments = factory.call_args.kwargs
    inference_client.cache_clear()
    assert arguments["timeout"] == 210 and arguments["max_retries"] == 0


def test_truncated_model_json_is_an_explicit_incomplete_extraction():
    from backend.recognition import IncompleteExtraction, extract
    with pytest.raises(ValidationError) as malformed:
        VisionReadings.model_validate_json('{"charts":')
    image, url = normalize_image(image_bytes())
    with patch("backend.recognition.client") as mocked:
        mocked.return_value.responses.parse.side_effect = malformed.value
        with pytest.raises(IncompleteExtraction, match="incomplete structured output"):
            extract(url, 800, 950, [], image)


def test_uncorroborated_boundary_assumptions_do_not_rescale_source_ticks():
    body = request()["charts"][0]
    for anchor in body["anchors"]:
        anchor["position"] *= 6 / 7
    chart = calibrate_chart(reading_chart(body))
    assert chart.anchors[-1].position == pytest.approx(6 / 7)
    assert chart.anchors[3].position == pytest.approx(3 / 7)
    assert not chart.calibration_confirmed


def test_cv_marker_locator_finds_source_ink_near_semantic_threshold():
    image, _ = normalize_image(image_bytes(markers=True))
    chart = Chart(**request()["charts"][0])
    point, warning = MarkerLocator(image, chart).locate(125, 50)
    assert point is not None and warning is None
    assert point.x == pytest.approx(100, abs=5)
    assert point.y == pytest.approx(460, abs=8)


def test_cv_marker_locator_rejects_empty_grid_and_plain_connector():
    image, _ = normalize_image(image_bytes())
    chart = Chart(**request()["charts"][0])
    assert MarkerLocator(image, chart).locate(1000, 50)[0] is None
    draw = ImageDraw.Draw(image)
    draw.line((300, 460, 500, 460), fill="black", width=1)
    assert MarkerLocator(image, chart).locate(1000, 50)[0] is None


def test_unsupported_model_reading_is_unreadable_not_fabricated_threshold():
    from backend.recognition import extract
    body = request()
    proposal = VisionReadings(
        charts=[reading_chart(body["charts"][0])],
        series=body["series"],
        readings=[{"id": "p1", "series_id": "s1", "frequency_hz": 1000, "intensity_db": 50,
                   "response": "measured", "note": ""}], warnings=[],
    )
    image, url = normalize_image(image_bytes())
    with patch("backend.recognition.client") as mocked:
        mocked.return_value.responses.parse.return_value = SimpleNamespace(output_parsed=proposal)
        proposal = extract(url, 800, 950, [], image)
    assert proposal.points[0].response == "unreadable"
    result = measure(MeasurementRequest(**proposal.model_dump(), width=800, height=950))
    assert result.points[0].intensity_db is None


@pytest.mark.parametrize("mutation", ["duplicate_id", "missing_chart", "missing_series", "bad_anchors", "nonfinite"])
def test_schema_rejects_invalid_references_and_axes(mutation):
    body = request()
    if mutation == "duplicate_id": body["points"].append(body["points"][0].copy())
    if mutation == "missing_chart": body["series"][0]["chart_id"] = "missing"
    if mutation == "missing_series": body["points"][0]["series_id"] = "missing"
    if mutation == "bad_anchors": body["charts"][0]["anchors"][1]["hz"] = 100
    if mutation == "nonfinite": body["points"][0]["source"]["x"] = float("nan")
    with pytest.raises(ValidationError):
        MeasurementRequest(**body)


def test_invalid_corners_return_clear_error():
    body = request()
    body["charts"][0]["corners"] = [{"x": 10, "y": 10}] * 4
    response = client.post("/api/measure", json=body)
    assert response.status_code == 422
    assert "convex" in response.json()["detail"]


def test_image_strips_metadata():
    image, url = normalize_image(image_bytes())
    assert image.size == (800, 950)
    import base64
    with Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))) as normalized:
        assert "patient" not in normalized.info
        assert normalized.mode == "RGB"


def test_transparent_background_is_flattened():
    image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    buffer = io.BytesIO(); image.save(buffer, "PNG")
    normalized, _ = normalize_image(buffer.getvalue())
    assert normalized.getpixel((0, 0)) == (255, 255, 255)


def test_grid_detector_finds_empty_grid_without_inventing_points():
    image, _ = normalize_image(image_bytes())
    candidates = grid_candidates(image)
    assert len(candidates) == 1
    assert candidates[0].horizontal_lines == 14
    assert candidates[0].vertical_lines == 7
    assert grid_candidates(Image.new("RGB", (800, 950), "white")) == []


def test_nonlinear_reference_fixture_retains_actual_tick_positions():
    path = Path(__file__).parent / "fixtures" / "linear-frequency-nonlinear-intensity.png"
    with Image.open(path) as image:
        candidates = grid_candidates(image.convert("RGB"))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.horizontal_ticks == pytest.approx(
        [0, .05, .12, .2, .3, .42, .50, .59, .68, .76, .84, .90, .95, 1], abs=.002)
    assert candidate.vertical_ticks == pytest.approx(
        [(hz - 125) / 7875 for hz in [125, 250, 500, 1000, 2000, 4000, 8000]], abs=.002)


def test_nonlinear_fixture_centers_do_not_snap_to_neighboring_curve_enclosures():
    reference = next(example for example in json.loads(Path(__file__).with_name("reference_points.json").read_text())["examples"]
                     if example["id"] == "linear-frequency-nonlinear-intensity")
    expected = reference["series"][0]
    with Image.open(Path(__file__).parent / "fixtures" / "linear-frequency-nonlinear-intensity.png") as source:
        image = source.convert("RGB")
    candidate = grid_candidates(image)[0].model_dump()
    frequencies = printed_frequency_ticks(image, candidate, [int(hz) for hz in expected["points"]])
    levels = printed_level_ticks(image, candidate, list(range(-10, 121, 10)))
    assert frequencies is not None and levels is not None
    proposal = reading_chart(
        candidate_index=0, frequency_interpolation="linear",
        frequency_ticks=[{"hz": anchor.hz, "tick_index": min(
            range(len(candidate["vertical_ticks"])), key=lambda i: abs(candidate["vertical_ticks"][i] - anchor.position))}
            for anchor in frequencies], level_ticks=levels,
    )
    locator = MarkerLocator(image, calibrate_chart(proposal, [candidate]))
    for hz, db in expected["points"].items():
        point, problem = locator.locate(int(hz), db)
        assert point is not None and problem is None
        assert np.linalg.norm(np.array([point.x, point.y]) - expected["source_points"][hz]) <= reference["source_tolerance_pixels"]


def test_live_reference_cases_have_valid_series_and_points():
    references = json.loads(Path(__file__).with_name("reference_points.json").read_text())
    assert len(references["examples"]) >= 3 and references["tolerance_db"] > 0
    for example in references["examples"]:
        assert example["id"] and example["series"]
        for series in example["series"]:
            assert {"ear", "conduction", "points"} <= set(series) <= {"ear", "conduction", "points", "source_points"}
            assert all(125 <= int(hz) <= 16000 and -30 <= db <= 140 for hz, db in series["points"].items())
            if "source_points" in series:
                assert set(series["source_points"]) == set(series["points"])
                assert example["source_tolerance_pixels"] > 0
                assert all(len(point) == 2 and min(point) >= 0 for point in series["source_points"].values())


def test_live_reference_checks_source_pixels_not_just_correct_values():
    from live_recognition import compare
    result = {"series": request()["series"], "points": [
        {"series_id": "s1", "frequency_hz": 130, "raw_frequency_hz": 125, "intensity_db": 10, "response": "measured",
         "source": {"x": 100, "y": 280}},
    ]}
    reference = {"source_tolerance_pixels": 4, "series": [
        {"ear": "right", "conduction": "air", "points": {"125": 10}, "source_points": {"125": [100, 220]}},
    ]}
    check = compare(result, reference, 5)[0]
    assert check["matched"] == 1 and check["source_matched"] == 0
    assert check["source_pixel_errors"] == {"125": 60}


def test_printed_labels_ground_major_ticks_without_renumbering_intermediates():
    from backend.recognition import extract
    image, url = normalize_image(image_bytes())
    draw = ImageDraw.Draw(image)
    for x in (450, 550, 650):
        draw.line((x, 100, x, 880), fill="gray")
    frequencies = [125, 250, 500, 1000, 2000, 4000, 8000]
    for i, hz in enumerate(frequencies):
        draw.text((100 + i * 100, 60), str(hz), fill="black",
                  font=ImageFont.load_default(size=16), anchor="mt")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    image, url = normalize_image(buffer.getvalue())
    candidate = grid_candidates(image)[0]
    assert candidate.vertical_lines == 10
    proposal = reading_chart(
        candidate_index=0, frequency_ticks=[{"tick_index": i, "hz": hz} for i, hz in enumerate(frequencies)],
        level_ticks=[{"tick_index": 0, "db": -10}, {"tick_index": 13, "db": 120}],
    )
    readings = VisionReadings(charts=[proposal], series=[], readings=[], warnings=[])
    with patch("backend.recognition.client") as mocked:
        mocked.return_value.responses.parse.return_value = SimpleNamespace(output_parsed=readings)
        result = extract(url, image.width, image.height, [candidate.model_dump()], image)
    assert [anchor.position for anchor in result.charts[0].anchors] == pytest.approx([i / 6 for i in range(7)])
    assert any("independent printed-label positions" in warning for warning in result.warnings)
    assert printed_frequency_ticks(image, candidate.model_dump(), frequencies[:-1]) is None


def test_printed_label_grounding_preserves_dense_linear_axis_positions():
    with Image.open(Path(__file__).parent / "fixtures" / "linear-frequency-nonlinear-intensity.png") as source:
        image = source.convert("RGB")
    candidate = grid_candidates(image)[0]
    frequencies = [125, 250, 500, 1000, 2000, 4000, 8000]
    anchors = printed_frequency_ticks(image, candidate.model_dump(), frequencies)
    assert anchors is not None
    assert [anchor.position for anchor in anchors] == pytest.approx(
        [(hz - 125) / 7875 for hz in frequencies], abs=.002)


def test_frequency_labels_on_tinted_paper_do_not_mix_with_axis_caption():
    image = Image.new("RGB", (800, 950), (213, 186, 156))
    draw = ImageDraw.Draw(image)
    frequencies = [125, 250, 500, 1000, 2000, 4000, 8000]
    font = ImageFont.load_default(size=16)
    for i, hz in enumerate(frequencies):
        x = 100 + i * 100
        draw.line((x, 100, x, 880), fill=(100, 85, 70))
        draw.text((x, 65), str(hz), fill=(40, 35, 25), font=font, anchor="mt")
    for y in range(100, 881, 60):
        draw.line((100, y, 700, y), fill=(100, 85, 70))
    draw.text((400, 23), "(Frequency in Hz)", fill=(40, 35, 25), font=font, anchor="mt")
    candidate = grid_candidates(image)[0]
    anchors = printed_frequency_ticks(image, candidate.model_dump(), frequencies)
    assert anchors is not None
    assert [anchor.position for anchor in anchors] == pytest.approx([i / 6 for i in range(7)])


def test_unlabeled_grid_does_not_invent_printed_frequency_positions():
    image, _ = normalize_image(image_bytes())
    assert printed_frequency_ticks(image, grid_candidates(image)[0].model_dump(),
                                   [125, 250, 500, 1000, 2000, 4000, 8000]) is None


def test_fragments_within_one_thick_stroke_are_not_separate_ticks():
    profile = np.zeros(100, dtype=bool)
    profile[[10, 11, 14, 15, 40, 41, 44, 70, 71]] = True
    assert line_centers(profile) == pytest.approx([12.5, 125 / 3, 70.5])


@pytest.mark.parametrize("paper", [(213, 186, 156), (155, 135, 110), (165, 165, 165)])
def test_tinted_paper_cannot_corroborate_a_one_row_source_offset(paper):
    image = Image.new("RGB", (800, 950), paper)
    draw = ImageDraw.Draw(image)
    for x in range(100, 701, 100):
        draw.line((x, 100, x, 880), fill=(75, 65, 55))
    for y in range(100, 881, 60):
        draw.line((100, y, 700, y), fill=(75, 65, 55))
    draw.ellipse((394, 214, 406, 226), outline=(40, 35, 25), width=2)
    correct = Chart(**request()["charts"][0])
    wrong = Chart(**{
        **correct.model_dump(), "bottom_db": 110,
        "level_anchors": [{"db": -10, "position": 0}] + [
            {"db": db, "position": (db + 20) / 130} for db in range(0, 111, 10)],
    })
    predicted = source_position(wrong, 1000, 10)
    assert predicted is not None and predicted.y == pytest.approx(280)
    body = request()
    body["charts"] = [wrong.model_dump()]
    body["points"][0]["source"] = predicted.model_dump()
    # Numeric round trips pass even though this pixel is one row below the actual marker.
    assert measure(MeasurementRequest(**body)).points[0].intensity_db == 10
    assert MarkerLocator(image, wrong).locate(1000, 10)[0] is None
    source, problem = MarkerLocator(image, correct).locate(1000, 10)
    assert problem is None and source is not None
    assert (source.x, source.y) == pytest.approx((400, 220), abs=4)


@pytest.mark.parametrize("db", [20, 25, 60])
def test_large_hollow_marker_is_centered_not_snapped_to_its_rim(db):
    image = Image.new("RGB", (800, 950), (213, 186, 156))
    draw = ImageDraw.Draw(image)
    for x in range(100, 701, 100):
        draw.line((x, 100, x, 880), fill=(100, 85, 70), width=2)
    for y in range(100, 881, 60):
        draw.line((100, y, 700, y), fill=(100, 85, 70), width=2)
    y = 100 + (db + 10) * 6
    draw.ellipse((382, y - 14, 418, y + 14), outline=(40, 35, 25), width=3)
    source, problem = MarkerLocator(image, Chart(**request()["charts"][0])).locate(1000, db)
    assert problem is None and source is not None
    assert (source.x, source.y) == pytest.approx((400, y), abs=3)


@pytest.mark.parametrize("grid_ink", [(200, 200, 200), (180, 0, 0)])
@pytest.mark.parametrize("hz", [125, 1000, 8000])
def test_slightly_skewed_or_colored_grid_is_not_marker_evidence(grid_ink, hz):
    image = Image.new("RGB", (800, 950), "white")
    draw = ImageDraw.Draw(image)
    for x in range(100, 701, 100):
        draw.line((x, 100, x + 6, 880), fill=grid_ink, width=2)
    for y in range(100, 881, 60):
        offset = (y - 100) / 780 * 6
        draw.line((100 + offset, y, 700 + offset, y), fill=grid_ink, width=2)
    chart = Chart(**{**request()["charts"][0], "corners": [
        {"x": 100, "y": 100}, {"x": 706, "y": 100}, {"x": 706, "y": 880}, {"x": 100, "y": 880},
    ]})
    point, problem = MarkerLocator(image, chart).locate(hz, 50)
    assert point is None and "marker ink" in problem


@pytest.mark.parametrize("nonlinear", [False, True])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("partial", [False, True])
def test_intensity_grounding_preserves_original_marker_pixels(nonlinear, side, partial):
    from backend.recognition import extract
    image = Image.new("RGB", (800, 950), (213, 186, 156))
    draw = ImageDraw.Draw(image)
    positions = ([0, .05, .12, .2, .3, .42, .50, .59, .68, .76, .84, .90, .95, 1]
                 if nonlinear else [i / 13 for i in range(14)])
    levels = list(range(-10, 121, 10))
    labeled = levels[1:-1] if partial else levels
    for x in range(100, 701, 100):
        draw.line((x, 100, x, 880), fill=(100, 85, 70), width=2)
    for db, position in zip(levels, positions):
        y = 100 + position * 780
        draw.line((100, y, 700, y), fill=(100, 85, 70), width=2)
        if db in labeled:
            draw.text((88 if side == "left" else 712, y), str(db), fill=(40, 35, 25),
                      font=ImageFont.load_default(size=16), anchor="rm" if side == "left" else "lm")
    # Extra unlabeled rows make sequential model indices wrong without imposing a scale template.
    for index in (0, 3):
        y = 100 + (positions[index] + positions[index + 1]) * 390
        draw.line((100, y, 700, y), fill=(100, 85, 70), width=2)
    expected = {}
    values = [(125, 10), (250, 10), (500, 20), (1000, 25), (2000, 40), (4000, 60), (8000, 25)]
    for index, (hz, db) in enumerate(values):
        position = float(np.interp(db, levels, positions))
        x, y = 100 + index * 100, 100 + position * 780
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), outline=(40, 35, 25), width=2)
        expected[hz] = (x, y)
    image = image.resize((480, 459), Image.Resampling.LANCZOS)
    candidate = grid_candidates(image)[0]
    assert candidate.horizontal_lines == 16
    ticks = printed_level_ticks(image, candidate.model_dump(), labeled)
    assert ticks is not None and [tick.db for tick in ticks] == labeled
    assert printed_level_ticks(image, candidate.model_dump(), labeled[:-1]) is None
    proposal = reading_chart(
        candidate_index=0,
        frequency_ticks=[{"tick_index": i, "hz": hz} for i, (hz, _) in enumerate(values)],
        level_ticks=[{"tick_index": i, "db": db} for i, db in enumerate(labeled)],
    )
    readings = VisionReadings(
        charts=[proposal], series=request()["series"],
        readings=[{"id": f"p{i}", "series_id": "s1", "frequency_hz": hz, "intensity_db": db,
                   "response": "measured", "note": ""} for i, (hz, db) in enumerate(values)],
        warnings=[],
    )
    with patch("backend.recognition.client") as mocked:
        mocked.return_value.responses.parse.return_value = SimpleNamespace(output_parsed=readings)
        result = extract("not-forwarded-by-mock", image.width, image.height, [candidate.model_dump()], image)
    assert any("Intensity labels were aligned" in warning for warning in result.warnings)
    measured = measure(MeasurementRequest(**result.model_dump(), width=image.width, height=image.height))
    assert all(point.response == "measured" and not point.reviewed for point in measured.points)
    assert [(point.raw_frequency_hz, point.intensity_db) for point in measured.points] == values
    assert all(point.frequency_hz == ((point.raw_frequency_hz + 5) // 10) * 10 for point in measured.points)
    for point in measured.points:
        x, y = expected[point.raw_frequency_hz]
        assert point.source.x == pytest.approx(x * 480 / 800, abs=3)
        assert point.source.y == pytest.approx(y * 459 / 950, abs=3)
    if partial:
        assert (result.charts[0].top_db, result.charts[0].bottom_db) == (0, 110)
        assert source_position(result.charts[0], 1000, -10) is None


def test_grid_boundaries_exclude_frequency_header_extensions():
    image = Image.new("RGB", (800, 950), "white")
    draw = ImageDraw.Draw(image)
    for index in range(7):
        x = 100 + index * 100
        draw.line((x, 90, x, 880), fill=(130, 130, 130), width=1)
        draw.text((x, 60), str(125 * 2 ** index), fill="black",
                  font=ImageFont.load_default(size=16), anchor="mt")
    for index in range(14):
        y = 160 + index * 720 / 13
        draw.line((100, y, 700, y), fill=(130, 130, 130), width=1)
    draw.line((100, 447, 700, 447), fill="red", width=3)
    obscured_row = int(160 + 5 * 720 / 13)
    draw.rectangle((330, obscured_row - 2, 500, obscured_row + 2), fill="red")
    candidates = grid_candidates(image)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.corners[0].y == pytest.approx(160, abs=1)
    assert candidate.corners[2].y == pytest.approx(880, abs=1)
    assert candidate.horizontal_lines == 14
    assert len(candidate.horizontal_ticks) == 14 and len(candidate.vertical_ticks) == 7
    assert MarkerLocator(image, Chart(**{
        **request()["charts"][0], "corners": [p.model_dump() for p in candidate.corners],
    })).locate(1000, -10)[0] is None


@pytest.mark.parametrize("stacked", [False, True])
@pytest.mark.parametrize("ink", ["gray", (180, 0, 0)])
def test_page_frame_does_not_hide_two_independent_grids(stacked, ink):
    image = Image.new("RGB", (800, 1300) if stacked else (1220, 704), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, image.width - 10, image.height - 10), outline="black", width=2)
    panels = [(115, 100), (115, 760)] if stacked else [(115, 100), (665, 100)]
    for start, top in panels:
        for index in range(7):
            x = start + index * 65
            draw.line((x, top, x, top + 416), fill=ink, width=2)
        for index in range(14):
            y = top + index * 32
            draw.line((start, y, start + 390, y), fill=ink, width=2)
    candidates = grid_candidates(image)
    assert len(candidates) == 2
    assert all(c.horizontal_lines == 14 for c in candidates)
    if stacked:
        assert candidates[0].corners[2].y < candidates[1].corners[0].y
    else:
        assert candidates[0].corners[2].x < candidates[1].corners[0].x


def test_prepare_does_not_call_model():
    with patch("backend.recognition.extract") as extract:
        response = client.post("/api/prepare", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["grid_candidates"][0]["horizontal_lines"] == 14
    extract.assert_not_called()


@pytest.mark.parametrize("content", [b"", b"not an image", b"%PDF-1.7"])
def test_bad_files_rejected(content):
    response = client.post("/api/prepare", files={"file": ("scan.png", content, "image/png")})
    assert response.status_code == 422


def test_oversize_image_rejected():
    with pytest.raises(ValueError, match="12 MiB"):
        normalize_image(b"x" * (MAX_BYTES + 1))


def test_oversize_declared_body_rejected():
    response = client.post("/api/prepare", headers={"content-length": str(MAX_BYTES + 2 * 1024 * 1024)})
    assert response.status_code == 413


def test_oversize_chunked_body_rejected():
    def chunks():
        for _ in range(15):
            yield b"x" * 1024 * 1024
    response = client.post("/api/measure", content=chunks(), headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_no_config_is_not_fake_success(monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 503 and "manual" in response.json()["detail"]


def test_missing_calibration_evidence_returns_actionable_error_without_measurements(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    reason = "Axis label references a missing grid tick."
    with patch("backend.recognition.extract", side_effect=CalibrationError(reason)):
        response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 502
    assert reason in response.json()["detail"]
    assert "points" not in response.json()


def test_axis_validation_failure_returns_safe_actionable_message(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    body = request()["charts"][0]
    with pytest.raises(ValidationError) as invalid:
        Chart(**{**body, "level_anchors": [{"position": .2, "db": 20}, {"position": .2, "db": 30}]})
    with patch("backend.recognition.extract", side_effect=invalid.value):
        response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 502
    assert "distinct increasing positions" in response.json()["detail"]
    assert "points" not in response.json() and "input" not in response.json()


def test_unauthorized_model_does_not_return_measurements(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    upstream = httpx.Response(401, request=httpx.Request("POST", "https://example.openai.azure.com"))
    with patch("backend.recognition.extract", side_effect=AuthenticationError("blocked", response=upstream, body=None)):
        response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 503
    assert "authentication" in response.json()["detail"]
    assert "points" not in response.json()


def test_blank_recognition_is_empty_not_zero(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    proposal = request()
    del proposal["width"]; del proposal["height"]
    proposal["points"] = []
    with patch("backend.recognition.extract", return_value=Proposals(**proposal)):
        response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 200
    assert response.json()["points"] == []
    assert any("No plotted" in warning for warning in response.json()["warnings"])


def test_invalid_model_geometry_returns_explicit_failure(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    proposal = request()
    del proposal["width"]; del proposal["height"]
    proposal["charts"][0]["corners"][0]["x"] = 2000
    with patch("backend.recognition.extract", return_value=Proposals(**proposal)):
        response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 502 and "points" not in response.json()


def test_incomplete_model_output_is_not_reported_as_geometry_or_success(monkeypatch):
    from backend.recognition import IncompleteExtraction
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    with patch("backend.recognition.extract", side_effect=IncompleteExtraction("incomplete")):
        response = client.post("/api/analyze", files={"file": ("scan.png", image_bytes(), "image/png")})
    assert response.status_code == 502
    assert "did not finish" in response.json()["detail"]
    assert "points" not in response.json()


def test_health_does_not_expose_secrets():
    response = client.get("/api/health")
    assert response.json()["application"] == "audiogram"
    assert response.json()["persistence"] == "none"
    assert "endpoint" not in json.dumps(response.json()).lower()
