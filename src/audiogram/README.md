# Audiogram Studio

Independent pilot for digitizing scanned audiograms. The Policy Q&A app is not modified or redeployed.

Deployed pilot: <https://ca-audiogram-tdazfm6mdtj6g.wittyground-32e6017d.swedencentral.azurecontainerapps.io/>. Use anonymized scans only; every automatic result requires source review.

## Local run (PowerShell)

From the workspace root:

```powershell
python -m venv src\audiogram\.venv
& src\audiogram\.venv\Scripts\python.exe -m pip install -r src\audiogram\requirements.lock.txt
Set-Location src\audiogram\frontend
npm ci
npm run build
Set-Location ..
$env:AZURE_OPENAI_ENDPOINT = 'https://cog-fq5u2qvfbjlc6.openai.azure.com'
$env:AZURE_AI_MODEL_DEPLOYMENT_NAME = 'gpt-5.4-mini'
& .venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8080 --no-access-log
```

Open <http://127.0.0.1:8080>. The built UI and API share one origin. For frontend development, run `npm run dev` in `frontend` in a separate terminal; port 5174 proxies `/api` to 8080.

Automatic recognition uses `DefaultAzureCredential` and the Azure OpenAI Responses API with `store=false`. It requires **Cognitive Services OpenAI User** on the account; a subscription Owner grant alone is insufficient. Unset `AZURE_OPENAI_ENDPOINT` to use manual mode explicitly. No API keys are accepted.

## Review workflow

The white/ink workspace follows **Import -> Digitize -> Review & export**. Desktop shows the source and reconstructed chart side by side; mobile stacks them with separately scrollable charts/table. Recognition notes and resolved-series settings are expandable, while review warnings stay visible and unresolved classifications open automatically. Blue unfilled selection rings preserve source ink and clinical red/right and blue/left symbols.

1. Upload an anonymized PNG/JPEG/WebP (12 MiB, 24 megapixels maximum). EXIF orientation is applied and metadata is removed. The review image is resized to at most 1800 pixels per side, and all source coordinates refer to that normalized image.
2. Run recognition, or choose **Grid calibration -> Add source chart**. OpenCV grid candidates are starting suggestions, not validated calibration.
3. Check each source grid's four corners, top/bottom dB, and frequency anchors. Click a corner-name button to pick its position on the source. Frequency anchors use `Hz:percent` (e.g. `250:0`, `500:20`, `1000:40`); select linear or logarithmic interpolation **between** those anchors. For irregular spacing include every intermediate labeled tick. Nonlinear intensity anchors use `dB:vertical-percent` (e.g. `20:10`, `60:70`), increasing downward; omitted anchors retain a linear top/bottom range. Confirm the actual calibration; do not assume the default template matches the scan.
4. Set each series' source chart, ear, conduction, masking and examination label. Keep before/after curves distinct. Unresolved identities remain unresolved.
5. Select **Place markers** and click source marker centers; choose the target series above the table. Inspect automatic proposals, correct frequency/intensity in the table, or **Move selected** on the image. Calibrations and series edits invalidate previous point review.
6. Check each point after resolving its calibration and series. No-response points are lower bounds, not measured thresholds; unreadable points have no reported intensity.
7. Export SVG/PNG, CSV, or JSON. The chart is generated from the current table. JSON includes the initial extraction snapshot, current values and source positions, but not image bytes. All remaining review warnings stay visible.

The processing status shows the current operation, next step, start time and live elapsed time. Completion, failure and cancellation retain their final duration. Recognition has one combined operation because the API does not stream internal model substages; the UI never invents stages, percentages or an ETA. The 3:45 limit is a timeout, not a predicted completion time.

Reported frequencies round to the nearest 10 Hz, halfway upward (125 -> 130, 134 -> 130, 135 -> 140). The table and exports retain the source tick as `raw_frequency_hz`; calibration anchors and source overlay positions do not change. Editing intensity uses that source frequency rather than moving the marker to the rounded Hz. This applies to Hz, not dB: nearest-5 dB behavior is unchanged.

## Limits and privacy

- This is technical digitization, not diagnosis, clinical interpretation, or production medical software.
- Vision proposes semantic Hz/dB readings from the source and magnified chart details; OpenCV independently aligns complete printed frequency/intensity labels with ticks and locates nearby marker ink. Paper-relative color and adaptive contrast prevent sepia paper from becoming marker evidence; hollow interiors help center large rings. Weak proposals become unreadable. These heuristics do **not** prove every marker was found or correctly classified. No clinical recognition-accuracy claim is made.
- Source axes may have inset frequency ticks and nonlinear spacing. On matching flat grids, recognition binds labels to numbered CV ticks rather than forcing labels to edges or inferring a fixed dB step. Header strokes are excluded from grid bounds. Unlabeled outer intensity rows are excluded from the calibrated region with a warning, not extrapolated. Confirm every axis before reviewing points; fewer than two reliable labels per axis requires manual calibration.
- Recognition has a bounded 210-second upstream timeout, a 225-second browser timeout and no automatic retry. Detailed multi-panel scans may take a few minutes; full reasoning is retained because the faster mode misassigned unlabeled intermediate ticks. Incomplete output or service failures are explicit errors and preserve current edits. A cold deployment rollover may briefly return a gateway error; retry after health/readiness recovers.
- Missing axes may be inherently ambiguous; human calibration is required rather than inventing a template.
- Source frequency positions use explicit anchors and local log interpolation only between them. Unsupported off-tick frequencies remain unresolved. Output uses a consistent logarithmic scale, -10 to 120 dB HL.
- Markers up to 0.5% outside a grid edge are clamped with an explicit source-alignment note; farther positions remain unresolved.
- The pipeline preserves raw dB and displays nearest-5 dB rounding. Folded/nonplanar charts may need manual correction; a single homography does not undo paper curvature.
- Single image only; no multipage PDF, handwritten result-list parser, or patient metadata extraction.
- Uploads remain in bounded memory; no local image files, database, browser localStorage, persistent conversation, or payload telemetry. Azure provider-level data handling still applies. Use anonymized examples only.
- Public pilot hosting has no end-user authentication. Production patient data needs authentication, access policy, compliance/residency review, rate limiting, and provider data-handling approval first.

## Checks

```powershell
Set-Location src\audiogram
& .venv\Scripts\python.exe -m pytest tests -q
Set-Location frontend
npm test
npm run build
```

These tests verify geometry, review state, image validation, errors and deterministic output. Mocked recognition tests do not establish real-image model accuracy.

`tests\live_recognition.py URL example-id image-path` checks deployed recognition. Synthetic `sepia-source-alignment` and `linear-frequency-nonlinear-intensity` cases also require independently specified source-pixel accuracy: correct numbers alone cannot pass when overlays land on the wrong grid row.

## Isolated Azure deployment

The independent azd project is `apps\audiogram` (see its README and `docs\deploy.md`). Do **not** run root provisioning: it can reset existing policy service revisions. The application-specific permission preflight and isolated provisioning/deployment succeeded; runtime managed identity performs inference without developer grants.
