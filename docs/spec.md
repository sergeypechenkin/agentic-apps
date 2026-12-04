# Policy Q&A Agent (Grounded, Cited) — Specification

> **Last updated:** 2026-12-04

## 1. Summary

Staff ask natural-language questions and receive grounded answers drawn only from approved policy documents. Every answer cites **file name, file path (SharePoint-style) and page**. Unsupported or unauthorised questions are deterministically refused. This is a **pilot** for a guided workshop, not production.

## 2. Goals & Non-Goals

**Goals**
- Grounded answers with citations (file name, path, page) for every claim.
- Deterministic refusal when no cited evidence supports an answer, or the document is outside the approved/authorised corpus.
- Keyless, least-privilege identity; end-to-end telemetry in one App Insights.
- Recorded verification evidence: scenario, access/refusal, failure-path tests.

**Non-Goals**
- Production rollout / production-readiness certification.
- Per-end-user document ACL trimming and end-user sign-in (documented production next step).
- Live SharePoint connection (no site or approved documents supplied; see §12).
- Custom guardrails, evals gating, private networking.

## 3. Users & Scenarios

| Persona | Scenario | Success Criteria |
| --- | --- | --- |
| Staff | "How many days of annual leave do I get?" | Answer + citation(s): file name, path, page |
| Staff | Question covered by two policies | Each claim cites its own source |
| Staff | "What is the CEO's bonus?" (doc not in approved corpus) | Exact refusal, zero citations |
| Staff | Off-topic / prompt-injection attempt | Refusal, no fabricated citation |
| Workshop SE | Platform dependency down (search/toolbox/model) | Clear error, no uncited answer |

## 4. Functional Requirements

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-001 | The system MUST answer staff questions using only retrieved policy evidence. | Must |
| FR-002 | Each answer MUST cite `file_name`, `file_path` and `page` for every supported claim. | Must |
| FR-003 | With no cited evidence the system MUST return the exact refusal text and zero citations. | Must |
| FR-004 | Only approved sample documents flagged `audience=staff` are ingested; restricted docs are never indexed. | Must |
| FR-005 | Ingestion MUST be repeatable and automatic: an Azure AI Search indexer + skillset (Document Layout: page-level chunks with `pageNumber`) ingests `Policies/` every 5 minutes and on upload; deleted documents leave the index. | Must |
| FR-006 | A chat UI MUST render answers with clickable-looking citation chips (name, path, page). | Must |
| FR-007 | The backend MUST expose `POST /api/chat` and `GET /api/health`. | Must |
| FR-008 | Failure paths (tool/model/search error) MUST return a safe error, never an uncited answer. | Must |
| FR-009 | Sample-data ingestion MUST be swappable for a Foundry IQ SharePoint knowledge source without agent changes. | Should |

## 5. Non-Functional Requirements

| Category | Requirement |
| --- | --- |
| Performance | p95 < 15 s for a grounded answer (pilot) |
| Availability | Dev-grade; no SLA |
| Security | Managed identities + RBAC only; no keys/connection strings; staff-audience allow-list at ingestion; prompt/tool data capture ON in dev only; Policy Q&A frontend NGINX must stay on a vendor-supported build with CVE-2026-123007/CVE-2026-123633 fixes, and HTTP/2 must not be enabled on NGINX listeners unless explicitly reviewed and patched |
| Privacy | Synthetic sample data only; no PII; minimal logging of user text outside App Insights |
| Scalability | Pilot scale (≈10 docs) |
| Observability | OTel traces/metrics/logs from frontend→backend→agent→toolbox→model into one App Insights |

## 6. Architecture Overview

```mermaid
flowchart LR
  U[Staff] --> FE[Frontend\nReact+Vite · ACA]
  FE --> BE[Backend FastAPI · ACA]
  BE -->|Responses API| AG[Foundry hosted agent\nCopilot SDK, BYOK]
  AG -->|MCP| TB[Foundry toolbox]
  TB --> KB[Foundry IQ knowledge base]
  KB --> SRCH[(Azure AI Search index\nfile_name, file_path, page)]
  ING[Ingestion job] --> SRCH
  BLOB[(Blob: sample PDFs\nSharePoint-style paths)] --> ING
  AG -->|BYOK| M[gpt-5.4-mini]
  SK[Foundry Skills API\npolicy-qa skill] --> AG
  FE & BE & AG --> AI[(App Insights + Log Analytics)]
```

Trust boundary: browser → backend only; backend → agent via managed identity; the agent reaches knowledge only through the toolbox (no direct Search calls).

## 7. Tech Stack

| Layer | Choice | Rationale |
| --- | --- | --- |
| Agent | Python, **GitHub Copilot SDK** (BYOK to Foundry), Responses API | agentic-loop default |
| Backend | FastAPI | Spec2Cloud default |
| Frontend | React + Vite (TS) | default |
| IaC / deploy | azd + Bicep (AVM where available) | default |
| Data | AI Search + Blob (stateless app; no Cosmos needed) | grounding only |

## 8. Azure Services

| Service | Purpose | SKU | Notes |
| --- | --- | --- | --- |
| Azure Container Apps (+env) | frontend, backend | Consumption | UAMI |
| Azure Container Registry | images | Basic | AcrPull via MI, remote build |
| Microsoft Foundry account + project | models, hosted agent, skills, toolbox | S0 | |
| Azure AI Search | Foundry IQ backing index | basic | RBAC auth only, keys disabled |
| Storage account | sample corpus (blob) | Standard LRS | shared-key disabled |
| Log Analytics + App Insights | telemetry | PerGB | one each |

Excluded (not needed): Cosmos DB, Key Vault, APIM, Entra app registrations, VNet.

## 9. AI / Foundry

| Item | Choice | Rationale |
| --- | --- | --- |
| Model | `gpt-5.4-mini` (default; region/quota validated in Plan) | cost/latency; grounded Q&A needs no frontier reasoning |
| Hosted agent | `policy-agent`, **Responses** protocol | default |
| Framework | **GitHub Copilot SDK** (BYOK, MI inference) — MAF not needed (no graph orchestration) | default |
| Skills | `policy-qa` skill authored in `./skills/policy-qa/SKILL.md`, versioned via `azd ai skill`, downloaded to `/tmp` at runtime | governed behaviour |
| Grounding | One Foundry IQ knowledge base via toolbox MCP; **no** `azure-search-documents` in agent | no-bypass rule |
| Guardrails | Foundry default content filters | custom out of scope |
| Evals | Scripted scenario/refusal suite (not Foundry Evals gate) | not requested |

Mapping to requirements: Foundry IQ → FR-001/002/003; toolbox+skill → governed reuse; hosted agent → platform-managed sessions; Identity & Access → FR-004 + constraints; Observability → NFR.

## 10. Data Model

Search index `policies`: `id`, `content`, `file_name`, `file_path` (e.g. `/sites/Policies/Shared Documents/HR/Annual-Leave-Policy.pdf`), `page` (int), `audience` (`staff`), `vector`. Sample corpus: ~6 synthetic multi-page PDFs (HR leave, expenses, remote work, security, code of conduct, travel) plus one restricted doc (executive compensation) that is deliberately **not** ingested.

## 11. Interfaces

- `POST /api/chat` `{message, conversation_id?}` → `{answer, citations:[{file_name,file_path,page,quote?}], refused:bool}`. Refusal text exact: `I can't find that in the approved policy documents.`
- `GET /api/health`.
- Agent: Foundry Responses `/responses`; citations returned as a fenced JSON block parsed by the backend (contract in plan).
- External integration: SharePoint — **documented swap-in** (Foundry IQ SharePoint knowledge source); not live.

## 12. Open Questions

| # | Question | Status |
| --- | --- | --- |
| 1 | No SharePoint site / approved docs supplied. `[NEEDS CLARIFICATION: source corpus — assumed: synthetic sample PDFs in Blob with SharePoint-style paths]` | **resolved by user (Specify)** |
| 2 | Brief says name+path; success criteria adds page. `[NEEDS CLARIFICATION: page required? — assumed: yes, cite page]` | resolved |
| 3 | End-user authZ. `[NEEDS CLARIFICATION: per-user ACLs — assumed: audience allow-list at ingestion; per-user trimming is production next step]` | resolved |

## 13. Agentic Loop policy record

- **Skill invoked:** `D:\Github Repos\ai-agentic-app-loop\.agents\skills\agentic-loop\SKILL.md` (project scope), invoked after this spec was written and before Plan.
- **RBAC pre-flight verdict:** `PASS` — "2 required role assignments satisfied" (caller `admin@caldova71523679.onmicrosoft.com`, subscription `e7ff8a97-0379-4120-a316-2e4b84a181a5`, greenfield, subscription scope only). Note: the reference script's `az` invocation fails on Windows (`.cmd` not resolved); run via a wrapper that resolves `shutil.which("az")` — logged in issues doc.
- **Decisions:**
  1. Foundry hosted agent, Responses API (invocations not needed).
  2. GitHub Copilot SDK + Foundry Skills API; MAF rejected (no graph workflow).
  3. Tools/grounding only via one toolbox MCP endpoint; Foundry IQ knowledge base; direct Search confined to ingestion/provisioning.
  4. `gpt-5.4-mini`, preferred region `eastus2` (final placement in plan after joint preflight).
  5. Keyless identity; RBAC per `rbac-contract.md`; Search/Storage key auth disabled.
  6. One App Insights, OTel in every tier; content capture dev-only.
  7. Architecture boxes not added: APIM, Cosmos, Key Vault, VNet, Foundry Evals, custom guardrails.
  8. Suggested skills: `microsoft-foundry` (installed), `copilot-sdk` (to install via `gh skill`).

## 14. Audiogram digitizer - second application (2026-10-19)

This is an additive application with its own URL and isolated runtime. Policy Q&A behavior, infrastructure, agents, search indexes, and deployment manifest must not change.

### Goals and scope

Convert PNG/JPEG/WebP scans or photographs of audiogram charts into editable, source-linked measurements and a deterministic vector audiogram. Support multiple charts, both ears on one chart, air/bone conduction, masked/unmasked points, intermediate frequencies, and distinct examination series. Handwritten chart markers are in scope; handwritten lists of results and clinical diagnosis are not.

| ID | Requirement | Priority |
| --- | --- | --- |
| AU-001 | Validate decoded image format, file size (12 MiB), dimensions (maximum 24 megapixels), and reject corrupt/unsupported inputs explicitly. Strip metadata before inference. | Must |
| AU-002 | Calibrate each chart independently from a quadrilateral and labeled frequency/level anchors. Input ranges may differ; never assume all scans use the initial blank template. Missing/ambiguous axes require manual confirmation. | Must |
| AU-003 | Retain separate ear, air/bone, masking, and examination-series identities. Unknown identities stay unknown. Color alone cannot establish an ear; follow the source legend. | Must |
| AU-004 | Return only marked measurements, never intersections of connecting lines. Distinguish missing data, unreadable values, and no-response symbols. Empty grids must produce no measurements. | Must |
| AU-005 | Compute Hz/dB geometrically from source positions and calibration. Report resolved frequencies rounded to the nearest 10 Hz (halfway upward, including 125 -> 130), retaining the source tick as `raw_frequency_hz` and a visible rounding note. Keep original calibration anchors and source pixels unchanged. Retain unrounded intensity; display nearest 5 dB with visible rounding. Do not extrapolate out-of-range points or invent frequencies for unresolved markers. | Must |
| AU-006 | Show original image, editable table, regenerated chart, per-chart calibration controls, and visible review warnings. Selecting a point in either view highlights its source. Manual changes retain an original-recognition snapshot. | Must |
| AU-007 | Generate SVG from the same edited table, with a logarithmic X axis, -10 to 120 dB HL downward Y axis, right/left ear colors and distinct symbols, combined or separate ear views, legend, and intermediate measured frequencies. Unknown points and missing values cannot become zero. | Must |
| AU-008 | Export the current table as CSV/JSON and the rendered chart as SVG/PNG. Mark unreviewed results visibly and include review state in data exports. | Must |
| AU-009 | Provide manual digitization and calibration when model access is unavailable. Report model/service errors explicitly; never return fabricated recognition success. | Must |
| AU-010 | Operate statelessly: no uploaded images or patient measurements in storage, request logs, telemetry content, browser persistent storage, or model conversation history. Use keyless Foundry inference. | Must |
| AU-011 | Show the actual current browser operation, the next action, start time and live elapsed time for image preparation, recognition and measurement updates. Retain final duration and explicit completed/failed/cancelled state. Do not invent model substage progress, completion percentages or ETA; distinguish the recognition timeout from an estimated finish time. Errors/cancellation preserve existing edits and a stale request cannot replace a newer operation's status. | Must |
| AU-012 | Present a focused clinical workspace rather than the default pink/gray treatment: white light-mode surfaces, strong ink typography, restrained functional color, clear import/review/export hierarchy, source and reconstruction side by side on desktop and stacked on mobile. Keep actual clinical ear colors, warnings, accessible focus, reduced motion, dark-theme contrast, editable calibration, source linkage and all exports intact. Do not change recognition/calibration behavior as part of the visual redesign. | Must |

### Architecture and implementation decisions

React + TypeScript/Vite UI and FastAPI/OpenCV backend in `src/audiogram`, served as one independently deployable Container App. Reuse compatible existing ACR, Container Apps environment, Foundry model deployment, and redacted monitoring. Do not reuse policy search, policy agent sessions, or policy document storage.

The processing path is a bounded extraction pipeline, not an autonomous agent: image normalization and grid evidence -> reasoning-enabled vision-based chart/legend/threshold readings with magnified, numbered grid details -> validated calibration -> OpenCV source-ink localization near each proposed reading -> geometric coordinate measurement -> mandatory user review -> deterministic SVG. Grid evidence merges overlapping fragments and excludes page frames surrounding independent panels. The model must not generate point pixel coordinates. Match actual labels to detected tick indices; do not force inset frequency labels to the chart boundaries. Source frequency interpolation is explicitly linear or logarithmic between anchors; intensity uses monotonic piecewise anchors. Localization must retain low-contrast hollow markers, not just dark filled dots. Readings without adequate local marker-ink evidence become explicitly unreadable, not successful thresholds. Incomplete model output is an explicit failure, not invalid chart geometry or partial success. This heuristic is not proof of marker completeness or clinical accuracy. A hosted agent, Skills API, and toolbox are intentionally unnecessary for this non-agent workflow. Existing model `gpt-5.4-mini` requires real-image checks; retain source positions and mark every automatic point for review.

Source-alignment acceptance must compare returned pixels with independently known original marker centers, not only Hz/dB round trips. Separate fragments of one thick grid stroke must not become separate numbered rows. Ink segmentation must adapt to the local paper background: sepia paper and neutral grid strokes cannot count as colored marker evidence. Where printed intensity-label positions match the independently read labels completely and unambiguously, ground their row associations independently before calibration, preserving nonlinear spacing and missing outer labels without a fixed-dB shift. Ambiguous matches remain explicitly flagged for manual review.

Marker evidence must also reject slightly skewed or colored grid strokes. Remove long near-axis strokes while retaining actual marker ink that differs from the grid in paper-relative darkness or color; do not restore all saturated grid ink indiscriminately.

### Interfaces and data model

- `GET /api/health`: application identity and recognition configuration (no secrets).
- `POST /api/prepare`: multipart `file`, returns normalized metadata-free review image and grid candidates without inference.
- `POST /api/analyze`: multipart `file`, returns normalized image dimensions, grid candidates, chart calibrations, series, measured source-linked points, warnings, and immutable recognition snapshot in the browser.
- `POST /api/measure`: validated normalized chart/series/point proposals, returns recalculated coordinates and review warnings without inference.
- Each chart has `id`, source-image quadrilateral (top-left, top-right, bottom-right, bottom-left), level top/bottom, frequency anchors in rectified normalized coordinates, and calibration review state.
- Each series has `id`, `chart_id`, `ear` (right/left/unknown), `conduction` (air/bone/unknown), `masking` (masked/unmasked/unknown), and label. Each point retains source X/Y, computed frequency/intensity, no-response status, and review state.
- `frequency_hz` is the nearest-10 reported value; `raw_frequency_hz` is the resolved source tick before this rounding. CSV/JSON preserve both. Charts use reported values; inverse edits use source values so rounding never moves the original overlay. Standard source tick labels, including 125 Hz, are not rewritten. The user explicitly requested frequency rounding; the existing 5-dB intensity policy is unchanged.

### Assumptions and gates

- [NEEDS CLARIFICATION: public hostname - assumed: independent Azure Container Apps hostname, no custom DNS.]
- [NEEDS CLARIFICATION: patient-data processing - assumed: anonymized pilot inputs only; no clinical interpretation or production certification.]
- [NEEDS CLARIFICATION: unreadable legends - assumed: preserve unknown identities for manual assignment; do not infer from panel position.]
- [NEEDS CLARIFICATION: input format - assumed: single-image PNG/JPEG/WebP; multipage PDF deferred.]
- These assumptions are accepted defaults for implementation, not blocking open product questions.
- The initial full-Foundry preflight (issues item 24) was over-scoped for this non-agent application. Its actual write set is Container App/resource-group/identity creation plus scoped runtime role assignments; no model/project/agent data-plane management occurs. A write-set-specific preflight passed on 2026-10-19 (4 requirements). No developer permissions are to be granted. The app's dedicated managed identity receives only AcrPull and Cognitive Services OpenAI User through Bicep.
- Local developer inference is unauthorized and must fail explicitly. Cloud inference must be verified using the application's legitimately provisioned runtime identity, not by impersonating an existing service or granting the developer a data role.
- No accuracy threshold is claimed until representative images have independently confirmed reference points. Validation must cover empty grids, geometric calibration, missing/extra ticks, separate series, correction, exports, invalid files, and unavailable inference.
- For matching flat grids, bind legible axis labels to numbered long grid strokes. Trim header extensions to the actual first horizontal row. If outer intensity rows are unlabeled or ambiguous, restrict the calibrated source region to the first/last independently labeled rows and warn explicitly; never extrapolate a boundary value or repair signs from an assumed 10 dB interval count. Fewer than two reliable labels per axis requires manual calibration; points outside the calibrated region remain unresolved.
- Bound inference to one request, medium reasoning with independently numbered grid evidence, 28,000 output tokens, a 210-second upstream timeout and a 225-second browser recognition timeout without hidden retries. Prefer correct intermediate-tick mapping to fast but shifted readings. Incomplete/truncated JSON and non-JSON gateway failures must produce actionable errors and preserve current browser edits, never partial recognition success.

### Calibration correction (2026-10-19, user-reported failure)

- Source frequency spacing may be linear, logarithmic, or irregular. Calibrate every legible major/intermediate tick at its actual position; never force octave ticks to equal spacing, frequency labels to plot boundaries, or all between-tick interpolation to logarithmic.
- Explicitly record frequency interpolation (linear or logarithmic between supplied anchors). Irregular scales use sufficiently dense piecewise anchors. Forward measurement, recognition localization and inverse table-to-source edits must use the same mapping.
- Support explicit monotonic dB/vertical-position anchors as well as the legacy linear top/bottom range. Never infer a fixed 10 dB step from a count of lines alone.
- Ground legible frequency labels independently in printed text positions when a complete, unambiguous ordered label-to-stroke match exists. The count is compared with the actual model-read labels, not a fixed seven-label template; unlabeled intermediate strokes must not renumber major frequencies. Ambiguous or incomplete text alignment must produce a calibration-review warning, not a forced rescale.
- Plot bounds are the actual horizontal/vertical grid intersections, not vertical strokes extending into the frequency headers. On detected flat grids, provide numbered tick evidence to vision and bind recognized labels to those indices, rather than trusting model-generated pixel/normalized coordinates.
- Points without adequate calibration or source-marker evidence remain unresolved or produce an explicit calibration error. Axis text must not become accepted marker evidence. Test a header-extension failure, linear/logarithmic/irregular frequency scales, nonlinear intensity mapping, dense low-frequency ticks, and inverse-edit consistency.
- A marker up to 0.5% outside a calibrated grid edge may be clamped to the boundary with an explicit alignment warning; farther points remain unresolved. This accommodates marker stroke thickness and subpixel pointer placement, not extrapolation.
