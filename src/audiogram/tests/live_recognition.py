"""Check a deployed recognizer against a small, independent visual reference subset.

Run from src/audiogram:
  .venv\\Scripts\\python.exe tests\\live_recognition.py URL example-id image-path

Only reference metrics and geometry diagnostics are printed. No uploaded image or
identifying text is saved.
"""

import json
import math
from pathlib import Path
import sys

import httpx


def compare(result, reference, tolerance):
    checks = []
    for expected in reference["series"]:
        candidates = [
            series for series in result["series"]
            if (expected["ear"] is None or series["ear"] == expected["ear"])
            and (expected["conduction"] is None or series["conduction"] == expected["conduction"])
        ]
        best = None
        for series in candidates:
            actual = {
                str(point["raw_frequency_hz"]): point["intensity_db"]
                for point in result["points"]
                if point["series_id"] == series["id"] and point["response"] == "measured"
                and point["frequency_hz"] is not None and point["intensity_db"] is not None
                and point["raw_frequency_hz"] is not None
                and point["frequency_hz"] == ((point["raw_frequency_hz"] + 5) // 10) * 10
            }
            matching = sum(
                hz in actual and abs(actual[hz] - db) <= tolerance
                for hz, db in expected["points"].items()
            )
            source_expected = expected.get("source_points", {})
            source_errors = {
                str(point["raw_frequency_hz"]): math.dist(
                    [point["source"]["x"], point["source"]["y"]], source_expected[str(point["raw_frequency_hz"])])
                for point in result["points"]
                if point["series_id"] == series["id"] and point["response"] == "measured"
                and str(point["raw_frequency_hz"]) in source_expected
            }
            source_matching = sum(error <= reference["source_tolerance_pixels"] for error in source_errors.values())
            if best is None or (matching, source_matching) > best[:2]:
                best = matching, source_matching, actual, source_errors
        checks.append({
            "ear": expected["ear"], "conduction": expected["conduction"],
            "expected": expected["points"], "actual_best_series": best[2] if best else {},
            "matched": best[0] if best else 0, "required": len(expected["points"]),
            **({"source_matched": best[1] if best else 0, "source_required": len(expected["source_points"]),
                "source_pixel_errors": {hz: round(error, 3) for hz, error in best[3].items()} if best else {},
                "source_tolerance_pixels": reference["source_tolerance_pixels"]}
               if "source_points" in expected else {}),
        })
    return checks


def main():
    if len(sys.argv) != 4:
        raise SystemExit("Usage: live_recognition.py URL example-id image-path")
    base, identifier, image_path = sys.argv[1:]
    reference_file = json.loads(Path(__file__).with_name("reference_points.json").read_text())
    reference = next(example for example in reference_file["examples"] if example["id"] == identifier)
    with httpx.Client(timeout=240) as client, Path(image_path).open("rb") as image:
        response = client.post(base.rstrip("/") + "/api/analyze", files={"file": ("scan.png", image, "image/png")})
    if response.status_code != 200:
        detail = (response.json().get("detail")
                  if response.headers.get("content-type", "").startswith("application/json")
                  else "Non-JSON gateway/service error.")
        print(json.dumps({"example": identifier, "http_status": response.status_code,
                          "detail": detail}))
        return 1
    result = response.json()
    checks = compare(result, reference, reference_file["tolerance_db"])
    rounding_valid = all(
        (point["frequency_hz"] is None and point["raw_frequency_hz"] is None)
        or (point["raw_frequency_hz"] is not None
            and point["frequency_hz"] == ((point["raw_frequency_hz"] + 5) // 10) * 10)
        for point in result["points"]
    )
    passed = rounding_valid and all(check["matched"] == check["required"]
                 and check.get("source_matched", 0) == check.get("source_required", 0) for check in checks)
    print(json.dumps({
        "example": identifier, "passed": passed, "charts": len(result["charts"]),
        "series": len(result["series"]), "points": len(result["points"]),
        "tolerance_db": reference_file["tolerance_db"], "reference_checks": checks,
        "all_automatic_points_unreviewed": all(not point["reviewed"] for point in result["points"]),
        "nearest_ten_frequency_output_valid": rounding_valid,
        **({"calibration": [{key: chart[key] for key in
                            ("corners", "top_db", "bottom_db", "anchors", "level_anchors")}
                           for chart in result["charts"]],
            "unreadable_points": sum(point["response"] == "unreadable" for point in result["points"]),
            "point_diagnostics": [
                {key: point[key] for key in ("series_id", "frequency_hz", "intensity_db", "response", "source")}
                for point in result["points"]],
            "series_diagnostics": [{key: series[key] for key in ("id", "chart_id", "ear", "conduction")}
                                   for series in result["series"]]}
           if not passed else {}),
    }, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
