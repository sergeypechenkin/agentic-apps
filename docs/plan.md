# Policy Q&A Agent — Implementation Plan

> **Last updated:** 2026-12-04 · Spec: [spec.md](spec.md) · Deployment: [.azure/deployment-plan.md](../.azure/deployment-plan.md)

## 1. Agentic Loop gates (carried from spec §13)

| Gate | Result |
| --- | --- |
| Skill invoked | `.agents/skills/agentic-loop/SKILL.md`, after spec, before plan |
| RBAC pre-flight | **PASS** (2 required assignments satisfied, subscription scope, greenfield). Re-run as `preprovision` hook. |
| Joint placement preflight | `eastus2` passes: `gpt-5.4-mini 2026-03-17` GlobalStandard (limit 1000, used 50), `text-embedding-3-large` GlobalStandard (limit 1000), providers Registered. Hosted-agent availability is validated at provision time (preview) — fallback `swedencentral` (same quota). |
| AZD template | **Accept** `Azure-Samples/azd-ai-starter-basic` (Foundry account/project, ACR, AI Search, Storage, App Insights/LA); extend with ACA frontend/backend module. |

## 2. Teaching map (for the workshop)

| Requirement | Capability | Why |
| --- | --- | --- |
| FR-001/002/003 grounded + cited + refusal | **Foundry IQ** knowledge base via toolbox MCP | Agentic retrieval gives ranked, cited chunks; refusal is structural (zero chunks) not prose-matching |
| Governed behaviour | Foundry Skills API (`policy-qa`) | Change behaviour/versions without redeploying the agent |
| Single tool surface | Toolbox MCP | One governed endpoint; no Search client in agent (no-bypass) |
| Agent hosting | Hosted agent, Responses API, Copilot SDK BYOK | Platform manages sessions; keyless inference |
| Identity & access | UAMI + RBAC; allow-list ingestion | Least privilege; restricted docs never indexed |
| Observability | OTel → one App Insights | One trace browser→model |

## 3. Components & repo layout

```
azure.yaml                      services: frontend, backend (containerapp, remoteBuild), policy-agent (azure.ai.agent)
infra/                          starter infra + app.bicep (ACA env, UAMI, roles)
src/agents/policy-agent/        Copilot SDK hosted agent (Responses)
src/backend/                    FastAPI
src/frontend/                   React+Vite
src/ingestion/                  sample PDF generator, page-level indexer, KB creator
skills/policy-qa/SKILL.md       authoring artifact (NOT copied into agent image)
src/tools.yaml                  toolbox definition
tests/                          scenario, access/refusal, failure-path
scripts/                        preflight wrapper, post-provision hooks
docs/                           spec, plan, walkthrough, evidence, issues
```

## 4. Frozen implementation contract

| Contract | Frozen value | Producer | Consumers | Verification |
| --- | --- | --- | --- | --- |
| azure.yaml services | `frontend`, `backend`, `policy-agent` | infra | azd hooks | manifest review |
| Env vars | `FOUNDRY_PROJECT_ENDPOINT`, `AZURE_AI_MODEL_DEPLOYMENT_NAME=gpt-5.4-mini`, `TOOLBOX_NAME=policy-kb`, `TOOLBOX_VERSION` (optional, default promoted), `TOOLBOX_POLICY_KB_MCP_ENDPOINT`, `APPLICATIONINSIGHTS_CONNECTION_STRING`, `AGENT_NAME=policy-agent`, `AGENT_ENDPOINT` (backend), `AZURE_CLIENT_ID` (backend UAMI), `SEARCH_ENDPOINT`, `STORAGE_ACCOUNT` (ingestion only), `SKILLS_DIR` (default `/tmp/skills`), `ENABLE_SENSITIVE_DATA=true` (dev only) | provision outputs | per service | env map vs code grep |
| Protocol | Responses API, `POST {project}/agents/policy-agent/endpoint/protocols/openai/responses` (exact path resolved at deploy and recorded in evidence) | Foundry | backend | contract test |
| Toolbox | `<project>/toolboxes/policy-kb/versions/<v>/mcp?api-version=v1`, header `Foundry-Features: Toolboxes=V1Preview`, token scope `https://ai.azure.com/.default` | `azd ai toolbox create` | agent | MCP initialize + `tools/list` |
| Model | deployment `gpt-5.4-mini` (2026-03-17, GlobalStandard, cap 50), embeddings `text-embedding-3-large` (cap 50) | Foundry | agent, KB | smoke |
| Index | `policies` fields: `id, content, file_name, file_path, page, audience, vector` | ingestion | KB | index schema test |
| Chat body | req `{message, conversation_id?}`; resp `{answer, citations[{file_name,file_path,page,quote}], refused}` | backend | frontend | API test |
| Agent citation block | final message ends with fenced ```` ```citations ```` JSON array of `{file_name,file_path,page,quote}`; backend parses; absence ⇒ refusal | agent skill | backend | scenario test |
| Refusal text | `I can't find that in the approved policy documents.` | skill + backend | all | refusal test |
| Runtime versions | Python ≥3.11 (hosted agent image 3.12), Node 22; `github-copilot-sdk` and others resolved at implement time, recorded in lockfiles | pip/npm | CI | lockfile |

## 5. Role assignments (keyless)

Follows `rbac-contract.md`: backend UAMI → AcrPull(ACR), invoke rights on the Foundry project (Azure AI User); frontend UAMI → AcrPull; Foundry project MI → Search Index Data Reader + Search Service Contributor (KB), Storage Blob Data Reader; agent identity → Search Index Data Reader (toolbox-brokered, re-granted post-deploy); hosted-agent runtime MI → Cognitive Services OpenAI User (BYOK); App Insights: Monitoring Metrics Publisher for every publisher; deployer → Storage Blob Data Contributor + Search Index Data Contributor + Search Service Contributor for ingestion. Search/Storage keys disabled.

## 6. Build order

1. Infra (starter + app module, preprovision RBAC hook). 2. Sample corpus + ingestion (page-level index, audience allow-list). 3. KB + skill + toolbox hooks. 4. Agent. 5. Backend. 6. Frontend. 7. Tests + evidence. 8. Deploy.

## 7. Verification plan (evidence → `docs/verification-evidence.md`)

- Scenario: known answers cite correct file/path/page (≥5 questions).
- Access/refusal: restricted doc question, off-topic, prompt-injection → exact refusal, zero citations; restricted doc absent from index.
- Failure path: toolbox unavailable / bad endpoint → safe error, no uncited answer.
- Runtime: toolbox `tools/list` snapshot; telemetry shows toolbox call; no direct Search client calls.

## 8. Risks / assumptions

- Hosted agents, toolboxes, Skills API, Foundry IQ KB are **preview**; any unsupported call is recorded in `spec2cloud-issues.md` and, if it blocks, stops the run rather than being faked.
- Page-level citation: the Document Layout skill returns `locationMetadata.pageNumber`, so every index record is one page chunk with `file_name`, `file_url`, `page`; the backend verifies the quote against the cited PDF (see implementation.md deviation 1).
- Per-user ACL trimming deferred (production next step).

## 9. Policy Q&A frontend NGINX CVE response (2026-12-04)

Scope: `src/frontend` only. No backend, hosted-agent, ingestion, or audiogram behavior changes.

1. Inventory source vs running image references: track Dockerfile base image separately from active Container App revision image/digest and traffic assignment using `scripts/policy_frontend_nginx_audit.sh`.
2. Verify live NGINX binary, build flags/modules and effective listeners (`nginx -V`, `nginx -T`) from the active revision; treat edge TLS/HTTP2 negotiation independently from in-container listeners.
3. Keep frontend NGINX on an OSS build reported fixed for CVE-2026-123007 and CVE-2026-123633 (`1.30.7` stable line); document advisory mapping and any packaging/backport notes.
4. If a live NGINX listener is found with HTTP/2 before patching, temporarily disable HTTP/2 at that listener only as mitigation, then proceed with full patch rollout.
5. After deploy, re-collect active revision, image digest/provenance, NGINX version, listener evidence, health and frontend/API/streaming behavior checks through the existing azd workflow.

## 10. Audiogram implementation plan (2026-10-19)

Scope: spec section 14; additive second application only. Discovery of existing source/deployment is complete. Preserve all policy application services.

### Frozen contract

| Surface | Value |
| --- | --- |
| Application/service | `audiogram`, `src/audiogram`, single container serving built React UI and FastAPI on port 8080 |
| Local development | API 8080, Vite 5174 proxying `/api`; production serves same-origin UI/API |
| Runtime | Python 3.13; React/TypeScript/Vite; OpenCV headless; Pillow; Pydantic; OpenAI SDK; azure-identity |
| Inference | Existing Azure OpenAI v1 Responses API, `gpt-5.4-mini`, managed identity or developer `DefaultAzureCredential`; `store=false`, bounded output, strict Pydantic schema |
| Environment | `AZURE_OPENAI_ENDPOINT`, `AZURE_AI_MODEL_DEPLOYMENT_NAME`, optional `AZURE_CLIENT_ID`; no keys |
| Geometry | Pixel source coordinates; normalized rectified chart coordinates; perspective homography; piecewise source-axis anchors without assuming logarithmic source spacing |
| Review | Automatic points and calibrations require review; human edits retained alongside initial result, no autonomous diagnosis |
| Output | Deterministic SVG, PNG rasterized from SVG, CSV and JSON from current data; unresolved and no-response flags preserved |
| Persistence | None, browser memory only; normalized image returned as a metadata-free data URL; no application content telemetry |
| Cloud deployment | Independent `apps/audiogram/azure.yaml` and Bicep referencing existing environment/registry/model, not root policy provisioning |

### Build order and verification

1. Validated schemas, image normalization/grid evidence, calibrated geometric measurement, bounded vision extraction, explicit HTTP errors.
2. Source-linked review UI, calibration/series/point editors, manual point entry, deterministic chart and exports.
3. Backend synthetic perspective and empty-grid tests, bad-input/upstream-error tests, frontend typecheck/build, browser exercise of manual editing, chart regeneration, source selection and exports.
4. Separate azd deployment scaffold. Cloud execution is gated on permission checks; do not self-grant permissions or reprovision Policy Q&A.

Template decision: use the minimal azd manifest shape already proven in the existing Container Apps application; no agent/template initialization that could overwrite root artifacts. Existing starter-template infrastructure is reference only. Alternatives (full starter, another catalog template, or no azd) add unnecessary scope. Region: reuse Sweden Central; existing model deployment is provisioned, but inference authorization and image capability must be checked independently.

Historical initial gate: the full Foundry preflight was BLOCKED (issues item 24). This did not authorize permission changes. The write-set correction below supersedes that deployment blocker.

Steps 1-4 are implemented and the isolated application is deployed. Backend regressions cover semantic readings, low-contrast markers, independent panels, inset ticks and explicit incomplete-output failures. Direct developer invocation still returns 401; cloud inference uses the dedicated runtime identity. Real-image reference checks and browser evidence are recorded in `verify.md`; mocked tests alone are not accuracy evidence.

### Deployment-gate correction

The initial hook applied account/project management requirements although this Bicep performs no such operations. The frozen deployment contract contains only control-plane creation and least-privilege runtime role assignments. The wrapper now selects the applicable subscription/resource-group requirements while inspecting inherited/group-derived grants at all existing scopes. Result: **PASS, 4 required assignments satisfied**. This does not grant developer inference or change third-party skill code. Proceed with the independent `apps/audiogram` azd project and test recognition through the app's dedicated MI after provisioning.

### User-reported calibration correction

1. Replace contour-envelope bounds with actual grid-stroke intersections; retain every detected tick position and exclude header extensions.
2. Bind model-read labels to numbered CV ticks. Remove forced boundary rescaling and fixed-10-dB range repair.
3. Add explicit source frequency interpolation and piecewise intensity anchors, sharing forward/inverse behavior across Python, TypeScript, calibration UI, recognition and exports.
4. Add regressions for header text, dense linear ticks, logarithmic/irregular scales and source-edit round trips; verify the reported scan or visible source region, redeploy only `audiogram`, and report actual limitations.

Completed with independent printed-frequency-label grounding after indexed vision alone failed intermediate-tick checks. Final evidence: 89 backend / 12 frontend tests; deployed 28/28 reference readings exact, blank grid, nonlinear browser correction/review and four exports. See `verify.md` for the partial-reference and unavailable-original limits.

### Source-overlay offset correction

- [x] Replace absolute paper-saturation marker evidence with background-relative color and local ink contrast, shared with grid detection.
- [x] Merge small within-stroke profile gaps and independently ground printed intensity-label positions before constructing chart calibration.
- [x] Regress source pixels against known marker centers on sepia and nonlinear fixtures; reject a numerically self-consistent one-row misprojection onto blank paper.
- [x] Deploy only `audiogram` and verify both readings and source alignment. The reported screenshot is diagnostic evidence, not the unavailable pristine 480x459 original or its saved JSON.

Accepted source-alignment revision: `ca-audiogram-tdazfm6mdtj6g--azd-1792416468`, Healthy/Running, 100% traffic. Final checks: 35/35 reference values exact; 14/14 synthetic source centers within independent pixel tolerances; empty grid; rendered browser circles; all exports. Intermediate failures and model variability remain documented in `verify.md`.

### Nearest-10 frequency output and operation status

- [x] Round resolved output frequencies to nearest 10 Hz, halfway upward; retain source frequency, calibration and pixel coordinates. Keep dB behavior unchanged. Wire table edits, charts, review and exports consistently.
- [x] Add a timed operation status with actual current operation, next action, start time and elapsed/final duration; distinguish failed/cancelled operations and avoid fabricated recognition substages or ETA.
- [x] Regress rounding boundaries, unknown/unreadable points, duplicates, inverse edits, exports and status lifecycle; exercise the browser and deploy only `audiogram`.

Accepted frequency/status revision: `ca-audiogram-tdazfm6mdtj6g--azd-1792419273`, Healthy/Running, 100% traffic. 141 backend/24 frontend tests and build passed; local lifecycle/error/cancellation/timeout checks and live cloud inference, source pixels, inverse edit and four exports passed. See `verify.md` for exact evidence and scope.

### Audiogram workspace visual redesign

- [x] Replace the default pink/gray presentation with white surfaces, ink controls/typography, restrained functional accents and a compact application header with real workflow state.
- [x] Rebuild the import/empty state, comparison panels, statistics, review controls and timed status as one responsive workspace. Retain warnings and all editing/export behavior.
- [x] Verify actual empty/prepared/review/busy/error layouts, desktop/mobile and light/dark themes, calibration, source selection, edits and exports; deploy only Audiogram Studio and record live evidence.
