# Implementation – Policy Q&A pilot (development, not production-ready)

Deployed to `rg-policy-qa-dev-eus2` (azd env `policy-qa-dev-eus2`, eastus2; Search in centralus).
Frontend: https://ca-frontend-k4yjrc6wciaug.blueisland-73062c3f.eastus2.azurecontainerapps.io

## Runtime architecture

```mermaid
flowchart LR
  U[Staff user] -->|HTTPS| FE[Frontend: React + nginx<br/>Container App]
  FE -->|/api/chat| BE[Backend: FastAPI<br/>Container App, UAMI]
  BE -->|Responses API, Entra token| AG[policy-agent<br/>Foundry hosted agent<br/>GitHub Copilot SDK BYOK]
  AG -->|skill policy-qa| SK[(Foundry Skills API)]
  AG -->|MCP| TB[Toolbox policy-kb]
  TB -->|connection policy-kb-mcp| KB[Foundry IQ knowledge base<br/>Azure AI Search policies-kb]
  KB --> KS[searchIndex knowledge source policies-ks<br/>fields: file_name, file_url, page, content]
  KS --> IDX[(index policies<br/>one record per page chunk)]
  IDXR[Indexer policies-indexer<br/>Document Layout + embedding skillset] -->|sync every 5 min + on upload<br/>soft-delete detection| IDX
  BLOB[(Blob container policies<br/>folder Policies/ only)] --> IDXR
  AG -->|BYOK inference, MI| M[gpt-5.4-mini]
  KB -->|answer synthesis, MI| M
  AG -.traces.-> AI[(App Insights)]
  BE -.traces.-> AI
  classDef flow stroke:#0a7,stroke-width:2px,stroke-dasharray:6 4,animation:dash 1s linear infinite;
  class U,FE,BE,AG,TB,KB flow
```

```mermaid
flowchart TD
  Q[Question] --> V[Backend validates length/JSON]
  V --> A[Agent calls knowledge_base_retrieve]
  A -->|results| C[Answer + citations JSON block]
  A -->|empty / out of scope / injection| R[Exact refusal sentence]
  C --> P{Backend: cited PDF exists (staff only)<br/>and quote found on the page?}
  P -->|yes, page = index page or page where quote is found| OK[Answer + citation cards]
  P -->|no: one retry, then refusal| R
  A -->|error| E[Fail closed: service unavailable]
  classDef flow stroke:#0a7,stroke-width:2px,stroke-dasharray:6 4,animation:dash 1s linear infinite;
  class Q,V,A,C,P flow
```

## Key decisions (from agentic-loop policy layer, see spec §13)
- Foundry hosted agent, Responses protocol; GitHub Copilot SDK (BYOK, managed identity) wrapped in `ResponsesAgentServerHost`.
- Governed skill `policy-qa` (Foundry Skills API) + toolbox `policy-kb` exposing the Foundry IQ KB through MCP.
- Keyless: Search `disableLocalAuth`, Storage shared-key off, App Insights local auth off; all access via RBAC.
- Access boundary: the data source ingests only the `Policies/` folder; `Restricted/` is never indexed (refusal test proves it). The document API also serves only blobs with `audience=staff`.
- Citations are enforced twice: skill contract (`file_path` from `file_url`, `page`, verbatim `quote`) + backend verification: the backend opens the cited staff PDF and requires the quote to be found on the reported page (or corrects the page when it is found elsewhere). A citation without a verifiable quote is dropped; no valid citation ⇒ refusal. An answer whose citations are unusable (not a deliberate refusal) is retried once.

## Deviations from plan.md
1. **Ingestion = own Azure AI Search indexer + skillset (option 2), attached as a `searchIndex` knowledge source.** `provision_kb.py` creates the data source (Blob `Policies/`, native soft-delete detection), the index `policies` (one record per page chunk: `file_name`, `file_url`, `page`, `content`, `content_vector`), the skillset (Document Layout skill with `outputFormat=text` + `locationMetadata` gives `pageNumber`; chunks never cross a page; Azure OpenAI embedding skill; index projections) and the indexer (every 5 minutes, also started by the upload API). The knowledge source exposes `file_name`, `file_url`, `page`, `content` through `sourceDataFields`. History: first a push script (own index), then a generated Blob knowledge source (no page field), now this.
   - Keyless: Search identity has Storage Blob Data Reader + Cognitive Services User + OpenAI User (Bicep); skillset billing uses `AIServicesByIdentity`. Blob soft delete (7 days) is enabled in Bicep so deleted documents leave the index (verified: upload → answerable in ~1–2 min; delete → chunks removed after the next run). The app identity has Storage Blob Data Contributor + Search Service Contributor (run the indexer).
   - Limits: the file path is the blob URL (`file_url`), the agent derives `/Policies/...` from it; Document Layout is billed per page after the free tier; Word and other formats supported by the skill would also get page numbers (not enabled in the upload API, PDF only).
2. Blob upload is part of the script (storage public access enabled via the `SecurityControl=Ignore` tag, now set in `infra\main.bicep`).
3. Search placed in centralus (eastus2 had no Search capacity); model/agent stay in eastus2.
4. Model capacity raised to 100K TPM (10K caused 429s in KB synthesis).
5. Infra rebased on the foundry-samples hosted-agent template (starter template contract was rejected by the azd Foundry provider).
6. Agent `send_and_wait` timeout raised to 240s (cold CLI start ≈45s).
7. `hooks/postdeploy.ps1` grants the agent instance identity roles; `postdeploy.sh` is a stub (not exercised on Linux/macOS).

## Post-implementation checks
- `AZD_AGENT_SKIP_ACR=false` ✔; ACR provisioned with the project ACR connection ✔
- azure.yaml services: `policy-agent` (azure.ai.agent), `backend`, `frontend` (remoteBuild) ✔; no MCP server service (toolbox is managed) ✔
- CORS: backend `ALLOWED_ORIGINS` = frontend FQDN + localhost:5173; frontend proxies `/api` via nginx ✔
- Backend calls the agent's dedicated endpoint (`AIProjectClient.get_openai_client(agent_name=...)`, Responses) with a managed-identity token ✔

## Workshop walkthrough (for the Solution Engineer)
1. Customer need → Foundry IQ knowledge base over our own page-level index: the Document Layout skill gives the page number, so the citation (name, path, page) comes from the index and is verified by the backend, not model-invented.
2. Show `skills/policy-qa/SKILL.md` – behaviour is governed centrally, versioned in Foundry.
3. Show `src/tools.yaml` + toolbox – one MCP endpoint for grounding.
4. Ask the 6 scenario questions, then the restricted/out-of-scope/injection ones; compare with `docs/verification-evidence.md`.
5. Repeat for new customers: point the data source at the customer's Blob/SharePoint (indexer data source), keep the skillset, index and knowledge source.

## Policy Q&A frontend NGINX HTTP/2 CVE assessment and remediation (2026-12-04)

- CVEs in scope: `CVE-2026-123007` and `CVE-2026-123633`, both requiring HTTP/2 on an NGINX listener.
- Source configuration evidence:
  - Frontend image base is NGINX OSS in [src/frontend/Dockerfile](/home/runner/work/agentic-apps/agentic-apps/src/frontend/Dockerfile) (updated from `nginx:1.27-alpine` to `nginx:1.30.7-alpine`).
  - Effective template in [src/frontend/nginx.conf.template](/home/runner/work/agentic-apps/agentic-apps/src/frontend/nginx.conf.template) has only `listen 80;` and no `http2` directive.
  - Container Apps ingress in [infra/modules/platform.bicep](/home/runner/work/agentic-apps/agentic-apps/infra/modules/platform.bicep) terminates external TLS (`allowInsecure: false`) and forwards to container port `80`.
- Applicability rationale:
  - Public edge HTTP/2 does not by itself make backend NGINX vulnerable; exposure requires HTTP/2 on the NGINX listener itself.
  - Repository configuration indicates HTTP/1.x at the NGINX listener, so these CVEs are not triggered by current listener config.
  - The base image was still upgraded to a reported fixed OSS branch (`1.30.7`) to remove latent risk if HTTP/2 is introduced later.
- Operational evidence collection:
  - Use [scripts/policy_frontend_nginx_audit.sh](/home/runner/work/agentic-apps/agentic-apps/scripts/policy_frontend_nginx_audit.sh) against the active Container App revision to collect image/digest provenance, runtime `nginx -V`, and effective listeners (`nginx -T`).
  - Keep raw environment identifiers and command output out of public issue comments.

## Update: SharePoint as a second source

policies-kb = policies-ks (Blob, index policies) + policies-sp-ks (SharePoint Online via the SharePoint indexer, Document Layout skill, index policies-sp). Citations are verified per source: Blob PDFs are opened from storage, SharePoint pages are read from the policies-sp index. See spec2cloud-issues.md item 20.

## Update: streaming progress and warm sessions

The UI no longer shows a spinner. POST /api/chat/stream (server-sent events) reports six timed stages: starting the agent, connecting to the knowledge tools, planning the search, searching the approved documents, writing the answer, checking the citations. The hosted agent emits real mcp_list_tools and mcp_call items (from the Copilot SDK tool events), the backend maps them to stages and adds the citation check. The answer itself is shown only after the backend has verified its citations (fail closed), so the text is not streamed token by token. After the answer the UI offers a per-stage timing breakdown. The backend keeps a small pool of hosted-agent sessions (gent_session_id in the request body, AGENT_SESSION_POOL, default 3) and pre-warms one at startup (PREWARM_AGENT), which cuts the agent start from about 10-14 s to about 0.3 s. /api/chat (non-streaming) is unchanged and still used by the live tests.

## Audiogram Studio - independent application (2026-10-19)

Source: `src/audiogram`; separate azd project: `apps/audiogram`. Policy Q&A source and root deployment manifest are unchanged.

```mermaid
flowchart LR
  U[Browser: scan + review table] --> API[FastAPI: image normalization]
  API --> CV[OpenCV grid evidence]
  CV --> V[Foundry vision: semantic readings + magnified chart details]
  V --> L[OpenCV label/tick alignment + local marker ink]
  L --> G[Validated chart geometry + perspective transform]
  M[Manual calibration / marker placement] --> G
  G --> T[Source-linked measurements in browser memory]
  T --> SVG[Deterministic SVG + PNG]
  T --> E[CSV + JSON with initial recognition snapshot]
  classDef flow stroke:#b11f4b,stroke-width:2px,stroke-dasharray:6 4,animation:dash 1s linear infinite;
  class API,CV,V,G,T flow
```

- Backend: strict Pydantic image/chart/series/point contracts; bounded metadata-free images, grid-line morphology, quadrilateral homography, explicit frequency anchors, no extrapolation, nearest-5 dB plus raw values, no-response and unreadable states, duplicate warnings. `prepare` supports manual operation without model access.
- Vision: one Responses API call, Azure OpenAI v1, medium reasoning with numbered grid evidence, 28,000 output tokens, 210-second upstream and 225-second browser recognition timeouts without automatic retries, `store=false`, `DefaultAzureCredential`, no tools or arbitrary code execution. Original image plus magnified chart details are supplied in bounded memory. X IDs appear above and below the crop to align with labels on either side and distinguish unlabeled intermediate ticks. Candidate-based extraction returns only label/tick mappings, not duplicate coordinate estimates; the separate nullable manual calibration is used only when no candidate matches. The model proposes Hz/dB, not point pixels. Incomplete/truncated output is an explicit failure, distinct from geometry errors. All proposals require review; prompt excludes patient text and distinguishes legend examples from markers. Lower reasoning passed the synthetic nonlinear scan but misassigned intermediate ticks on real panels, so it was not retained. Timeouts stay below the Container Apps ingress limit; operational logs record durations, token counts and safe axis-validation codes, never scan contents.
- Source grounding: overlapping grid fragments are merged and surrounding page frames excluded, including vertically stacked panels. Actual first/last horizontal and vertical strokes define bounds, excluding header extensions. Neutral-ink detection suppresses colored review overlays; colored-grid detection is used when no neutral grid survives. Long-stroke and aggregate-coverage checks retain true rows partially covered by colored curves without admitting colored review borders. Numbered X/Y detail views let the model bind real labels to independently detected tick positions, preserving inset and intermediate frequencies. Candidate-based calibration rejects invalid/missing tick references. Unlabeled outer intensity rows are excluded by homographically trimming the source region to the first/last labeled rows, with an explicit warning; no boundary values are extrapolated. Fewer than two labels requires manual calibration. There is no fixed-10-dB sign repair or frequency-boundary rescaling. Explicit linear/logarithmic frequency interpolation and monotonic piecewise dB anchors are shared by forward measurement and inverse edits in Python and TypeScript. Marker search radii use the actual local mappings; low-contrast hollow markers are retained. Unsupported proposals are explicitly unreadable rather than measured.
- Independent frequency grounding: complete printed-label clusters above/below a detected grid are matched to nearby vertical strokes and the ordered frequencies actually read by the model. This corrects an observed model failure that renumbered only labeled frequencies while ignoring intervening unlabeled strokes. It assumes neither seven labels nor equal/logarithmic spacing. Missing, extra, duplicate or ambiguous text clusters disable this refinement and add an explicit manual-review warning. Backend calibration warnings take priority over model warnings within the bounded response.
- Source-overlay correction: shared adaptive ink segmentation compares color with the estimated paper background, rather than treating sepia paper as marker ink. Small profile gaps within a thick grid stroke are merged; long-row aggregate coverage admits partially obscured rows. Complete printed intensity-label positions independently correct row associations before chart calibration. Frequency matching uses the same ink mask and closest complete label rows, including staggered rows, rather than mixing axis captions into labels. Missing/ambiguous matches remain warned, without fixed-10-dB repair. Enclosed marker interiors are rejoined to center large hollow symbols instead of snapping to their rims; local ink evidence is still required. Source-coordinate regressions independently check known marker centers on sepia, linear and nonlinear fixtures. The live reference runner now checks source-pixel errors as well as numeric values.
- Skewed-grid guard: near-axis Hough segments supplement morphology so slightly slanted grid edges do not become marker evidence. Marker ink crossing those edges is retained only when paper-normalized darkness or color differs from the grid, preserving faint gray symbols on colored grids without restoring the colored grid itself. This addresses a real two-panel negative control: 8000 Hz / 60 dB has no marker and is rejected, whereas its actual 80-dB marker remains measurable.
- Hollow-marker grouping starts with the enclosed region nearest the proposal, joins only comparably sized regions of that symbol and requires the resulting bounds to contain the proposal. Large neighboring curve/grid triangles cannot shift the center onto a connector. An independent nonlinear source-pixel regression caught a 33-pixel displacement that a correct 35-dB numeric value alone had hidden.
- UI: React 19/TypeScript with Clawpilot theme. Source overlays, corner picking, axis-anchor editor, series classification, point placement/correction, combined/separate ear SVG, inspectable raw values and explicit review. CSV guards against formula injection. JSON excludes image bytes and preserves original recognition.
- Frequency reporting: geometric tick resolution is unchanged, then reported Hz rounds half-up to the nearest 10 (including 125 -> 130). `raw_frequency_hz`, calibration anchors and source pixels are retained. Table selections and intensity inverse edits use source frequencies; clean chart/CSV/JSON use reported Hz and data exports retain both. Unresolved frequencies remain null. Rounded collisions retain duplicate warnings. Intensity still rounds to 5 dB.
- Timed operation status: browser request lifecycle drives actual preparing, recognizing/calibrating and measurement-update states. An isolated component updates elapsed time each second without rerendering the entire source/table, and retains start time, final duration, next action and complete/failed/cancelled state. Versioned status updates cannot overwrite newer operations. Recognition's 3:45 timeout is labeled as a limit, not an ETA; no timed/fabricated model substages or percentages are displayed. Existing edits survive errors/cancellation.
- Visual redesign: white light-mode canvas, ink typography/actions and restrained functional/clinical color replace the default pink and large gray surfaces without introducing a second theme system. A compact waveform brand and live three-step workflow lead into an actual file-picker import area; the decorative chart is explicitly labeled as an illustration, never recognized data. Source/reconstruction panels are aligned at desktop widths and stack on narrower screens. Compact counts and review notices keep the actual charts prominent; recognition notes are expandable, while unresolved series settings open automatically. Source and clean-chart selection use unfilled blue rings, preserving clinical red/right and blue/left symbols and not obscuring original ink. Focus/skip navigation, reduced motion, dark-mode contrast, status timing and all source-linked editing/export behavior are retained. No inference, calibration, infrastructure or dependency changes.
- Marker hit targets remain clickable through hollow interiors: source rings accept pointer events throughout their interiors, chart markers have invisible geometry-only hit areas, and connecting guide lines cannot intercept clicks. This preserves click selection without reintroducing a tinted fill over source ink. Scrollable source/chart/table regions are keyboard focusable; the skip link focuses the main workspace.
- No persistent storage, source-image logging, policy-agent session sharing, or sensitive-content telemetry. Upload parser spooling is disabled within the bounded upload limit. Separate inference and upload concurrency limits prevent unbounded processing.
- Model/agent deviation: this is a fixed extraction pipeline, not an autonomous agent; no hosted agent/skills/toolbox is added. Local ink evidence is a heuristic, **not proof of complete or clinically accurate marker recognition**.
- Deployment: isolated `azd up` succeeded in `audiogram-dev-swc` / `rg-audiogram-dev-swc`; subsequent code changes use `azd deploy audiogram`. Public endpoint: https://ca-audiogram-tdazfm6mdtj6g.wittyground-32e6017d.swedencentral.azurecontainerapps.io/. Actual write-set preflight passed; dedicated runtime MI has only AcrPull and OpenAI User on reused resources. No developer grants or Policy Q&A revisions were changed. Direct local developer inference remains unauthorized.
- Python direct dependencies are pinned; full environment is in `requirements.lock.txt`; frontend has `package-lock.json`.
