# Local verification

## Policy Q&A frontend NGINX CVE verification (2026-12-04)

Scope: `src/frontend` plus deployment/runtime evidence collection for the existing Policy Q&A frontend Container App.

| Check | Evidence |
| --- | --- |
| Frontend base image patch | [src/frontend/Dockerfile](/home/runner/work/agentic-apps/agentic-apps/src/frontend/Dockerfile) now uses `nginx:1.30.7-alpine` (reported fixed OSS stable branch for both CVEs) |
| Listener-level HTTP/2 exposure from source config | [src/frontend/nginx.conf.template](/home/runner/work/agentic-apps/agentic-apps/src/frontend/nginx.conf.template) contains `listen 80;` and no `http2` listener directive |
| Edge-vs-container protocol split from IaC | [infra/modules/platform.bicep](/home/runner/work/agentic-apps/agentic-apps/infra/modules/platform.bicep) keeps TLS at ingress (`allowInsecure: false`) and routes to container port `80` |
| Runtime inventory and provenance workflow | `scripts/policy_frontend_nginx_audit.sh --resource-group <rg> --app <frontend-app>` collects active revision, image reference/digest lookup, `nginx -V`, and `nginx -T` listener evidence |
| Local script execution in this workspace | `az account show` returned `Please run 'az login'` in this environment, so live runtime evidence must be collected in an authenticated operator session |

Use the script output as private operational evidence and summarize conclusions without raw environment identifiers in public issue threads.

## Audiogram Studio (2026-10-19)

Scope: the independent `src/audiogram` application only. The existing Policy Q&A deployment and source were not modified.

### Earlier pilot verification (before the user-reported calibration failure)

The results in the next sections describe the earlier deployment, not validation of the subsequent nonlinear-scale correction. Current correction evidence is recorded below.

| Check | Evidence |
| --- | --- |
| API/geometry/image tests | `.venv\Scripts\python.exe -m pytest tests -q` from `src\audiogram`; **58 passed, exit 0**; includes semantic-reading extraction, hollow-marker contrast, page-frame/panel separation, inset frequency labels, negative top-label disambiguation and incomplete/truncated output |
| Frontend tests | `npm test` from `src\audiogram\frontend`; 9 tests for source mapping, CSV guards, null values, review state, SVG updates and multiple same-ear exams |
| TypeScript + production build | `npm run build`, exit 0 |
| Python dependency compatibility | `python -m pip check`: no broken requirements |
| IaC compilation/deployment | Bicep compilation exit 0; isolated `azd up` and subsequent `azd deploy audiogram -e audiogram-dev-swc --no-prompt` succeeded, exit 0 |
| Local HTTP | `GET /api/health` -> 200, `application=audiogram`, `persistence=none`; `GET /` -> 200 |
| Browser manual mapping | Uploaded a synthetic marked grid, calibrated corners to `(100,100),(700,100),(700,880),(100,880)` and -10..120 dB; clicked the known marker -> 125 Hz / 50 dB |
| Browser table/chart synchronization | Edited 50 to 65 dB -> source moved to the matching location, regenerated chart reports 125 Hz / 65 dB; prior point review invalidated |
| Invalid edit handling | Entered 200 dB outside the source range -> visible error, input and chart retained 65 dB |
| Exports | Actual SVG, PNG, CSV and JSON downloads completed without errors; parsed SVG had 1300x633 viewBox/dimensions in separate-ear mode; JSON retained current values and excluded image bytes |
| Review readability | Separate-ear view uses a 1200 px minimum width and horizontal scrolling rather than shrinking both charts to illegible labels |
| Live authorization failure | Actual browser recognition returned the visible Foundry-authentication error; existing edited 65 dB point was preserved |
| Supplied files | All six supplied images decoded/normalized and were exercised through the deployed runtime's keyless model access; detailed reference/coverage limits below |

The initial browser check found pointer-rounding just outside a boundary tick. Fixed with a documented 0.5% edge tolerance and explicit source-alignment note; farther points remain unresolved. A subsequent check found invalid numeric drafts could visually disagree with the chart; inputs now retain the previous accepted value until a valid edit succeeds.

### Deployed end-to-end verification

Endpoint: <https://ca-audiogram-tdazfm6mdtj6g.wittyground-32e6017d.swedencentral.azurecontainerapps.io/>. Final verified revision: `ca-audiogram-tdazfm6mdtj6g--azd-1792405146`, Healthy/Running/active with 100% traffic. `azd show` confirms the independent service endpoint; `FRONTEND_URI` is set in this environment.

| Check | Result |
| --- | --- |
| Two-panel reference subset | **PASS**: real recognition through the deployed browser, 2 charts / 4 series; 14/14 independently read main-frequency air thresholds matched, all exact in the final run (allowed tolerance 5 dB) |
| Before/after reference subset | **PASS**: final deployed API, 1 chart / 3 series; lower-curve 7/7 thresholds matched exactly; examinations remained distinct |
| Blank template | **PASS**: final deployed API, 1 chart / 0 series / 0 points; no invented zero thresholds |
| Remaining scans | Symbol-key image: 1 chart / 2 series / 15 points, 2 unreadable; folded-left image: 1 / 2 / 14, 0 unreadable; hand-marked form: 1 / 1 / 6, 1 unreadable. HTTP 200, all points unreviewed. These are coverage checks, **not independently scored accuracy or completeness** |
| Cloud browser edit/review | Confirmed calibration and assigned masking, reviewed a real recognized 125 Hz / 45 dB point, then edited to 55 dB. Source position moved, rendered chart reported 55 dB, review reset to false |
| Cloud invalid edit | 200 dB rejected visibly; input/chart retained 55 dB |
| Cloud browser exports | All four actual downloads inspected. CSV/JSON had 38 current points; JSON retained original 45 dB alongside edited 55 dB and excluded image bytes. Separate-ear SVG: 1300x711; PNG: 2600x1422 |
| Cloud gateway failure | Browser-route-injected non-JSON 503 produced an actionable error; all 38 rows and edited 55 dB were preserved. This is an injected resilience check, not a successful inference |
| Existing app isolation | Original Policy Q&A frontend returned HTTP 200; its source and root deployment manifest were not changed |

The reference is `src\audiogram\tests\reference_points.json`; runner: `tests\live_recognition.py URL example-id image-path`. Expected readings were independently read from the original examples, not copied from model output. The runner compares a best matching series against a **partial subset**; it does not establish series completeness, false-positive rate, or clinical suitability.

Initial cloud recognition failed the two-panel reference (0/14). Model-generated pixels and compressed frequency anchors were replaced by semantic Hz/dB proposals, magnified detail views, independent printed-label/tick alignment and local source-ink localization. Additional failures exposed low-contrast hollow markers, +10/-10 ambiguity and inset frequency ticks. These have focused regressions. High-reasoning/token-limited output also failed intermittently; the final bounded call uses medium reasoning and 28,000 output tokens, and reports incomplete/truncated output distinctly.

### Remaining limitations, not deployment blockers

- **Local developer inference:** remains unauthorized (`401 PermissionDenied`); no developer grant was made or is needed for cloud operation. Manual mode still works locally.
- **Clinical/model accuracy:** only 21 main reference readings across two examples were independently scored. Proposals and counts can vary between runs; overlapping handwritten markers, masking, repeated series and missing labels still require human verification. No claim of clinical accuracy or complete detection.
- **Grid candidates:** independent panel fragments now merge correctly (the two-panel image yields 2 complete candidates, not 5 fragments/page frames). Skewed/folded/low-contrast forms can still lack reliable candidates. A homography cannot flatten nonplanar paper; manual calibration remains available.
- **Production suitability:** this is an anonymized pilot, with no end-user authentication or medical-data compliance certification.
- **Transient service failures:** revision rollover produced non-JSON gateway failures before the healthy revision settled. The UI now reports these explicitly and preserves edits. Inference can also time out or return incomplete output; no partial result replaces accepted edits.

### Reproduce locally

See `src\audiogram\README.md` for installation and startup. Open <http://127.0.0.1:8080>.

Upload an anonymized scan, add a source chart, check actual axis ranges and tick anchors, classify the series, place a marker, and compare table/source/chart values. Check no-response and unreadable states, both/separate ears, all exports, and correction review. Reloading clears the session; export before leaving.

The earlier local preview was stopped before deployment. Use the deployed URL above, or start a local server explicitly using the README. No source image or patient measurement is persisted by the server.

## Calibration correction following the failed user test

Root causes: contour bounds included frequency-header extensions; frequency conversion was always logarithmic; intensity used only linear endpoint scaling; automatic boundary rescaling and fixed-10-dB repair could manufacture a calibration. These behaviors have been replaced by actual grid strokes, numbered label/tick matching, explicit linear/logarithmic interpolation between frequency anchors and monotonic piecewise intensity anchors.

Local verification on 2026-10-19:

- Backend: **89 tests passed**, exit 0, including header extensions, partially obscured rows, inset ticks, linear/logarithmic/irregular scales, nonlinear intensity, invalid/repeated anchors, labeled-region trimming, dense low frequencies, independent printed-label grounding, colored grids and horizontally/vertically separated panels.
- Frontend: **12 tests passed**; TypeScript/Vite production build and `pip check` passed, exit 0.
- Local server started successfully at `http://127.0.0.1:8097`; browser HTTP health, upload/prepare and measurement requests succeeded. This temporary process was stopped before deployment.
- The visible source region from the failure screenshot now detects a 14-by-14 grid at `(145,118.5)..(697,597)`. The top is the actual -10 dB row, not the frequency header. The 125 Hz line is inset, not the left boundary. The full original scan was unavailable: this is a screenshot-region geometry check, **not** recognition accuracy on the full pristine scan.
- Browser manual-mapping check, deliberately using linear 125..8000 Hz and nonlinear `20:10%,60:70%` intensity anchors: placing a point produced 250 Hz/40 dB. Editing 40 to 60 dB moved source Y to 453.45; changing 250 to 500 Hz moved source X to 171.285714 while retaining 60 dB. Review remained invalidated. These are mapping-control checks, not visual readings of that underlying screenshot.

### Final corrected deployment

`azd deploy audiogram -e audiogram-dev-swc --no-prompt` completed with exit 0. Revision `ca-audiogram-tdazfm6mdtj6g--azd-1792411080` is Healthy/Running/active and receives 100% traffic. `azd show` confirms the same independent public endpoint; the Policy Q&A frontend still returns HTTP 200.

| Current check | Result |
| --- | --- |
| Two-panel original | **14/14 exact** main-frequency air thresholds; 2 charts / 4 series / 26 points, all unreviewed |
| Before/after original | **7/7 exact** lower-curve reference thresholds; 1 chart / 3 series / 21 points, all unreviewed |
| Synthetic linear-Hz/nonlinear-dB source | **7/7 exact** generated reference thresholds; source interpolation is linear, all 14 nonuniform intensity ticks retained |
| Blank template | HTTP 200, 1 chart / 0 points; no invented measurements |
| Reported screenshot-region prepare | HTTP 200; first horizontal row at Y=118.5 and 14 rows, excluding the frequency header |
| Deployed nonlinear measurement | Actual `/api/measure`: densely spaced linear 250 Hz plus nonlinear intensity -> 250 Hz / 40 dB |
| Current cloud browser recognition | Real synthetic-fixture upload/inference: 7/7 exact; linear source mode, 14 nonlinear dB anchors, all initially unreviewed |
| Current cloud edit/review | Confirmed axes, reviewed 125 Hz / 50 dB, then edited to 55 dB. Source moved to Y=621.4998 through the piecewise mapping, chart/table updated and point review reset |
| Current cloud exports | Actual SVG/PNG/CSV/JSON downloads inspected. CSV has 7 rows; JSON retains original 50 and edited 55 plus source interpolation and 14 level anchors, excludes image payloads. SVG 650x633; PNG 1300x1266 |

The three-case deployed runner completed with exit 0: `tests\live_recognition.py URL example-id image-path`. Real scans remain partial reference subsets, not completeness/false-positive checks; the added synthetic fixture tests axis conversion independently of any patient image. The full pristine original behind the failed screenshot was not available and is **not** claimed as tested.

Intermediate attempts failed and were not accepted as final evidence: indexed vision alone renumbered frequencies across unlabeled intermediate strokes; independent printed-label positions now ground the complete readable frequency set. Missing outer dB labels now trim the calibrated region instead of forcing invented endpoints. Identical repeated labels are deduplicated; conflicting labels remain explicit errors. Fast reasoning misassigned tick IDs and was rejected. Medium reasoning is retained with 210-second upstream/225-second browser bounds and no hidden retries. The final scored calls took 138.34 seconds (two panels), 133.63 seconds (before/after) and 32.15 seconds (synthetic). Operational logs contain only timing, token counts and safe validation categories.

Export any accepted edits before refreshing the application. Refresh and rerun recognition on the original scan: already-open tabs/results retain their old calibration and client code.

## Source-overlay offset correction

The later report had correct reconstructed values but source overlays approximately one 10-dB row too low. Numeric forward/inverse consistency alone cannot detect this: the same wrong calibration can project a semantic reading to the wrong pixel and remeasure it back to the expected value.

Read-only diagnosis used the screenshot's visible source region, not the unavailable pristine 480x459 image or saved result JSON. The old absolute HSV mask classified 99.33% of that region as colored ink. Row profiles split thick strokes and missed a partly visible row; the old screenshot-region detector returned 15 row IDs for the 14 printed levels. The corrected detector returns 14 distinct rows, and independently detected printed labels align -10 through 120 to their physical rows. Adaptive frequency-label segmentation also avoids tinted paper and unrelated caption words.

Local evidence for this correction:

- Backend: `python -m pytest tests -q`, exit 0, **113 passed**. Includes wrong-calibration numeric cancellation versus actual source ink; three paper tints; eight combinations of linear/nonlinear intensity, left/right labels and unlabeled boundaries; thick-stroke fragments; caption isolation; large hollow-marker centers; slightly skewed neutral/colored bare grids; neighboring curve enclosures; and a live-reference scorer that rejects correct numbers at wrong source pixels.
- Frontend: **12 passed**, TypeScript/Vite production build exit 0. `pip check` exit 0.
- Temporary local server started successfully at `http://127.0.0.1:49998`; health, frontend, prepare and measure all returned 200. The generated 480x459 sepia fixture retained 16 actual strokes (14 labeled plus two unlabeled) and all seven independently specified source pixels measured to their exact intended thresholds.
- Seven approximately observed black-marker centers in the reported screenshot region were checked independently of calibration projection. Final corrected source localization error: **0.58-1.66 screenshot pixels**, rather than a full grid row. Large hollow-marker interiors are centered instead of using their dark rims. These checks use the known semantic readings and do not rerun model recognition on the pristine original or recover its unavailable saved calibration.
- New `sepia-source-alignment.png` is synthetic, with no patient data. The live reference runner requires source-pixel accuracy (4 pixels on sepia, 8 on the dense nonlinear fixture) in addition to numeric thresholds. This is not clinical certification or a completeness guarantee.

The preceding calibration release's cloud checks are historical; the final source-alignment release has its own results below.

The first intermediate cloud release passed the sepia browser check (7/7 exact with source errors below one pixel), but the two-panel reference failed 13/14: a proposal at left 8000 Hz / 60 dB was incorrectly supported by a slightly slanted bare grid edge. It is **not accepted as final verification**. A local real-image negative control and six synthetic skewed-grid regressions now reject such edges while retaining the actual 80-dB marker. A final deployment and fresh cloud checks are required.

The next intermediate release correctly rejected the bare edge and passed sepia source pixels and all nonlinear numeric readings, but the new nonlinear source-pixel check caught a 33.15-pixel displacement onto a connecting curve at 2000 Hz / 35 dB. Grouping now excludes larger curve/grid enclosures, with a deterministic regression covering all seven independently rendered centers. That release also missed one two-panel reference and had a 5-dB difference in one before/after value; these are recorded failures/variability, not replaced with a claim of exact recognition.

### Accepted deployed source alignment

Final `azd deploy audiogram -e audiogram-dev-swc --no-prompt` exited 0. Revision **`ca-audiogram-tdazfm6mdtj6g--azd-1792416468`** is Healthy/Running/active with 100% traffic; health and the unchanged Policy Q&A frontend return HTTP 200. No infrastructure, model, permission or developer-role changes.

| Final check | Result |
| --- | --- |
| Two-panel original | **14/14 exact** reference thresholds; 2 charts / 4 series / 38 proposals, all unreviewed |
| Before/after original | **7/7 exact** reference thresholds; 1 chart / 3 series / 20 proposals, all unreviewed |
| Dense linear-Hz/nonlinear-dB fixture | **7/7 exact**, **7/7 independent source centers**; errors 0.086-3.748 pixels, required maximum 8 |
| Sepia 480x459 fixture, actual browser upload/inference | **7/7 exact**, **7/7 independent source centers**; errors 0.112-0.511 pixels, required maximum 4 |
| Rendered source overlay | All seven SVG circles match the actual response's source X/Y. SVG viewBox and source image are both 480x459; no additional display-coordinate offset |
| Blank template recognition | HTTP 200, 1 chart / **0 points** |
| Browser exports | Actual CSV/JSON/SVG/PNG downloads parsed. CSV: 7 exact rows; JSON: current equals initial recognition, no images, all unreviewed. SVG 650x633; PNG 1300x1266 |

Total: **35/35 independently specified reference values exact in the final runs**, plus 14/14 synthetic source-coordinate checks. The strengthened scorer, not just an HTTP-200 check, passed the final cloud calls. Synthetic browser exports and source-region diagnostic/preview are retained in session artifacts. The temporary local server was stopped.

This is partial, stochastic pilot verification, not a completeness/false-positive guarantee or clinical certification. Intermediate omissions and value differences above demonstrate remaining recognition variability. The pristine original and exported JSON behind the reported offset were unavailable; no claim is made that its exact previous saved calibration was recovered. Export accepted edits, refresh, and rerun recognition on the original: old results are not retroactively changed.

## Nearest-10 frequency output and timed status

The requested rounding applies literally to Hz, not dB: 125 -> 130, 134 -> 130 and 135 -> 140. Source tick labels, original source pixels and 5-dB intensity rounding are unchanged; `raw_frequency_hz` preserves the source frequency in CSV/JSON.

Local checks (2026-10-19):

- Backend: `python -m pytest tests -q`, exit 0, **141 passed**. Includes 27 frequency/response boundary cases, normalized-frequency duplicates, null/unreadable states, independent source pixels and all previous calibration/ink regressions. The existing Starlette/AnyIO deprecation warning remains.
- Frontend: `npm test`, **24 passed**, and `npm run build`, exit 0. Includes operation states/duration formatting, rounded chart/CSV output and raw-frequency inverse edits.
- Temporary server at `http://127.0.0.1:49998` started successfully; actual health, frontend, prepare and measure returned HTTP 200.
- Browser lifecycle checks used a synthetic response and explicit network delays, **not real model inference**. Preparation and recognition showed current operation, next action, start time and advancing elapsed time; final durations froze. The table and chart both reported 130 Hz for source 125 Hz. An actual `/api/measure` intensity edit from 50 to 65 dB kept source X exactly 60 pixels.
- Synthetic HTTP 503 recognition, HTTP 422 update and user cancellation retained the accepted 65-dB edit and produced failed/cancelled states. A late cancelled response did not replace data/status. Advancing the browser clock to 225 seconds exercised an explicit failed timeout (3:45), not a success or cancellation. The status panel fits a 390-pixel viewport.
- No streamed backend substages, percentage progress or finish-time estimates are claimed; the status reports the actual browser request lifecycle and labels the timeout as a limit.

### Accepted deployed frequency/status update

`azd deploy audiogram -e audiogram-dev-swc --no-prompt` exited 0. Revision **`ca-audiogram-tdazfm6mdtj6g--azd-1792419273`** is Healthy/Running with 100% traffic. Health and Policy Q&A both return HTTP 200. No dependency, infrastructure, model or permission changes.

- A real browser upload and Foundry recognition of the sepia fixture completed in **47 seconds**. The live timer advanced and retained `0:47`; current/next actions changed to completed/review. **7/7 exact dB readings**, nearest-10 Hz output, source 125 Hz retained alongside reported 130 Hz, all points unreviewed.
- The strengthened reference scorer passed **7/7 independent source centers**, maximum error **0.510 pixels** against a 4-pixel limit. All rendered source SVG circles match actual response coordinates.
- Actual cloud remeasurement of seven previously accepted source positions preserved every source coordinate, dB/raw-dB value and review flag while adding the rounded/raw frequency pair.
- Actual downloaded JSON/CSV/SVG/PNG parsed successfully. Seven CSV rows include `frequency_hz` and `raw_frequency_hz`; initial JSON equals current, excludes image bytes and retains review state. SVG is 650x633, PNG 1300x1266.
- A subsequent live browser intensity edit at reported 130/source 125 Hz changed 10 to 20 dB and kept source X at 60.5 pixels. The updated operation completed; exported JSON retained the original 10-dB snapshot and the edited 20-dB value.
- During initial revision activation the browser briefly loaded the preceding frontend. After Azure reported Healthy/Running/100%, refreshing loaded the verified new `index-CB_kFlMp.js` asset. The initial old-UI wait is not a new-release success check.

These are technical pilot checks, not clinical validation or exhaustive recognition accuracy. Earlier multi-panel/nonlinear reference results above belong to their stated historical revisions. Browser artifacts are retained in session files as `rounding-status-final.*`, `rounding-status-edited.json` and `rounding-status-browser.png`. The temporary local server was stopped; existing user tabs were preserved.

## Audiogram workspace visual redesign

Local verification (2026-10-19):

- `npm test`: **26 passed**; `npm run build`: TypeScript and Vite exit 0. Existing geometry/export/status tests pass alongside the new empty-workspace and clinical-color/selection contracts. Backend code, dependencies and inference/calibration behavior are unchanged; the earlier backend suite above is historical, not claimed as rerun for this visual-only update.
- Temporary `http://127.0.0.1:49998` server started successfully. Actual health, frontend, prepare and repeated measure operations returned HTTP 200.
- The light UI renders white `rgb(255,255,255)` surfaces and ink `rgb(36,36,36)` primary controls. No pink selection/UI fill; clinical red/right and blue/left markers remain. Desktop source and reconstructed panels share the same top coordinate and do not overflow a 1440-pixel viewport.
- Empty/import, prepared, running, review and HTTP-503 error states were exercised. The running timer advances; failed recognition preserves the accepted intensity edit. Recognition responses were synthetic UI fixtures, explicitly **not new Foundry inference**.
- Actual measurement calls verified calibration confirmation, review, 10-to-20 dB inverse editing at source 125/reported 130 Hz, review invalidation, unresolved-series auto-opening, separate-ear view, and ordinary pointer clicks on both chart and source marker centers.
- The first pointer check caught a hollow-interior hit-test problem: a connecting line received the click. Explicit interior hit targets and non-interactive connector lines fixed it; subsequent normal clicks passed without forced events. A server-controlled review checkbox is checked after its measurement response settles, not by asserting an optimistic local state.
- At 390 pixels, panels stack, the document remains exactly viewport-wide, and only the chart/table scroll within their own focusable regions. Mobile calibration corner fields have usable two-column widths. Skip navigation focuses the workspace, reduced-motion styling remains, and dark mode retains readable foreground/background contrast.
- Actual local CSV/JSON/SVG/PNG downloads parsed: seven rows/points, retained source frequency and original 10-dB snapshot versus edited 20 dB, no image payload in JSON, SVG 650x633 and PNG 1300x1266.

Cloud verification passed (2026-10-19):

- Isolated `azd deploy audiogram -e audiogram-dev-swc --no-prompt` exited 0. Revision **`ca-audiogram-tdazfm6mdtj6g--azd-1792424952`** is Healthy/Running with 100% traffic. The public frontend serves `index-DMYAPFk7.js` and `index-BiHHcrF3.css`; application health and the untouched Policy Q&A frontend return 200.
- The local browser scenarios were repeated against the deployed origin: actual upload/prepare and measurement requests, calibration confirmation, review/edit invalidation, source-linked selection through hollow marker centers, series classification, separate ears, and all four downloaded exports. JSON retains original 10 dB/current 20 dB, source 125/reported 130 Hz and unchanged source X=60.5; CSV has seven rows; SVG/PNG parse with the expected 650x633/1300x1266 dimensions.
- Deployed desktop at 1440 pixels has no document overflow and aligned source/chart panel tops. At 390 pixels the document remains 390 pixels wide and panels stack; an open calibration coordinate input measures approximately 151x38 pixels. White surfaces/ink controls, light/dark rendering, reduced-motion preference, busy/completed/error states and retained edits were checked. Keyboard skip navigation focuses `workspace`; source/chart/table scroll regions have `tabIndex=0`.
- Both successful recognition and HTTP-503 responses in these design checks were intercepted synthetic fixtures. Real cloud prepare/measure/export behavior was exercised, but no fresh model inference or new recognition-accuracy claim is attached to this frontend-only release.
- The temporary local server was stopped and only our test tab was closed; the pre-existing blank tab was preserved. No backend, dependency, infrastructure or permission changes.

Screenshots and exports are retained as `redesign-live-*`, `redesign-live.*`, `redesign-local-*`, `redesign-local.*` and `redesign-empty-*` in session files.
