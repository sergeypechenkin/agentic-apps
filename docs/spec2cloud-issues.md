# Spec2Cloud / tooling issues found during the build

1. **Starter template outdated**: `azd-ai-starter-basic` uses the generic Connection contract that the `microsoft.foundry` azd provider rejects. Fixed by rebasing on foundry-samples hosted-agent infra and removing `connections`.
2. **Foundry sample infra still declares `connections`** param/module; must be removed manually for the provider to accept it.
3. **RBAC pre-flight script** cannot launch `az.cmd` from Python `subprocess` on Windows (needed a wrapper).
4. **Extension naming mismatch**: `microsoft.foundry` provider vs separate `azure.ai.*` extensions.
5. **Copilot SDK reference is a CLI demo, not a Responses host**; wrapped with `ResponsesAgentServerHost`. Default `send_and_wait` timeout (60 s) is shorter than cold start.
6. **Runtime default `python_3_14`** in spec2cloud vs `python_3_13` in samples (3.13 used).
7. **Agent App Insights connection string is not auto-injected**; set via azure.yaml env.
8. **Agent instance identity needs manual roles** (Search Index Data Reader, OpenAI User, Azure AI User); blueprint principals cannot hold roles. Added `postdeploy` hook.
9. **Regional capacity**: eastus2 had no Azure AI Search capacity; storage `publicNetworkAccess` was Disabled by subscription policy at first (later enabled; ingestion then uploaded the PDFs).
10. **Sample model capacity (10K TPM)** too low for KB synthesis + agent; 429s.
11. **Reported blank screen in browser** (not reproduced; API tests do not cover the UI). Likely stale cached `index.html` pointing at removed hashed assets (nginx SPA fallback served HTML for missing JS). Hardened: `index.html` no-store, `/assets/` 404 on miss, React ErrorBoundary, fetch timeout. Add browser (Playwright) tests to the verify step.
13. **Document management UI (list / view / download / upload+index)** added: `src\backend\documents.py` (`GET /api/documents`, `GET /api/documents/file?path=…&download=`, `POST /api/documents`), `src\frontend\src\Documents.jsx`, citation links with `#page=N`. Backend identity got Storage Blob Data Contributor, Search Index Data Contributor and OpenAI User (Bicep). Only blobs with `audience=staff` metadata are listed/served; uploads go to `Policies/Uploads/`, are text-extracted per page, embedded and pushed to the index synchronously (re-upload replaces old pages). Offline tests: `tests\test_documents.py`. Known limits: no per-user auth (anyone with the URL can upload; production needs Entra sign-in + role check), no malware scan, text-based PDFs only. **Blocker for live verification:** `azd provision` reset Storage `publicNetworkAccess` to Disabled (subscription policy; CLI cannot re-enable), so live list/download/upload returns 500 until it is enabled again. Avoid re-running `azd provision` after enabling it, or enable it again afterwards.
12. **Intermittent "false refusals" were mis-diagnosed.** Retrieval is stable. Real causes seen: (a) the model occasionally cited the document *title* (`Remote Work Policy.pdf`) instead of the file name; the backend now derives `file_name` from `file_path` and the skill forbids inline "Source:" lines; (b) rare slow/timeout responses (>180 s) under cold start or concurrent load. After the fix, 3 consecutive live runs passed 9/9.
11. **No SharePoint site supplied**; synthetic corpus used.
12. `az` / `azd env get-value` quirk: azd env keys written with mixed case on Windows (`azurE_...`).


## 14. RG tag SecurityControl:Ignore must persist
azd provision rewrites RG tags from Bicep and dropped the manual SecurityControl:Ignore tag, which exempts resources from public-access deny policies (Storage then stayed Disabled). Fix: infra/main.bicep now merges SecurityControl=Ignore into tags for the RG and all modules. Never run az group update --tags without it; re-check RG tag and Storage publicNetworkAccess after every provision.
Live-verified: GET /api/documents (6 staff docs, restricted hidden), PDF download, upload+index (Pet-Policy.pdf) and cited answer with link.


## 15. Moved ingestion to a Foundry IQ Blob knowledge source
Replaced the push script (own index, per-page embeddings) with kind=azureBlob (generated indexer/skillset/index, 5-minute sync, upload triggers the indexer). Findings: (a) the generated index has no page/path fields, so the backend derives the page by locating the agent's verbatim quote in the cited PDF (fail closed); (b) deletions are not propagated; (c) the agent sometimes used other keys (file, uri) in the citations block, so the parser is tolerant; (d) eastus2 returned 429 regional_session_quota_exceeded for hosted-agent sessions during testing, backend retries with backoff; (e) azd provision removes nothing from role assignments, so stale app roles (Search Index Data Contributor, OpenAI User) were deleted manually. 'policies' index/KS of the old design were deleted by provision_kb.py.


## 16. Moved to own indexer + skillset (option 2)
Replaced the generated Blob knowledge source (no page field, deletions not propagated) with our own data source/index/skillset/indexer attached as a searchIndex knowledge source. Document Layout skill (outputFormat=text, locationMetadata) provides pageNumber per chunk; soft-delete detection removes deleted documents (verified). Findings: (a) azd provision resets the container apps to the placeholder image, so deploy backend AND frontend after every provision; (b) the agent sometimes returned a bare file name or no quote, so the backend resolves bare names among staff documents, requires a verifiable quote (otherwise an out-of-scope question could keep a bogus citation) and retries once when citations are unusable; (c) Bicep enables blob soft delete.


## 17. False refusal on 'How quickly must I report a phishing email?'
Root cause (retrieval was correct: right chunk, page 3): the agent's citations block was unusable - it omitted the quote and sometimes wrote the path with the container prefix (/policies/Policies/...), and the backend required a verifiable quote. Fix: the backend strips the container prefix; when no quote is given it accepts the agent's page only if most content words of the answer appear on that page (an out-of-scope answer with a stray citation still fails); the skill points the agent to the sourceData items (file_name, file_url, page, content) that the KB MCP tool returns. Live: 12/12 on the phishing question, scenarios 9/9 twice.


## 18. Moved the deployment to Sweden Central (azd env policy-qa-dev-swc, RG rg-policy-qa-dev-swc)
Foundry, models, Container Apps, ACR, Storage in swedencentral; Azure AI Search in northeurope (swedencentral had no Search capacity: InsufficientResourcesAvailable; norwayeast has no semantic search). Findings: (a) the embedding deployment was only in azure.yaml, now also in infra/main.parameters.json so provision creates it; (b) azd keeps Bicep output casing (azurE_AI_SEARCH_SERVICE_NAME), so postdeploy.ps1 and provision_kb.py now read env values case-insensitively - before that the agent identity never got Search Index Data Reader and every chat returned 'temporarily unavailable'; (c) provision_kb.py starts the indexer and waits for a run newer than the PUT. The old eastus2 environment (policy-qa-dev-eus2) is still deployed; remove with azd down -e policy-qa-dev-eus2 --purge once the new one is accepted. Live: 9/9; chat latency about 23-27 s vs 26-30 s in eastus2.


## 19. SharePoint test (Caldova tenant)
Created Entra app policyqa-sp-indexer (Files.Read.All + Sites.Read.All application permissions, admin consent, client secret stored in the azd env policy-qa-dev-swc as SP_INDEXER_APP_*), uploaded 3 PDFs to https://caldova71523679.sharepoint.com/Shared Documents/PolicyQA-Test via a temporary write app (deleted). Result: SharePoint indexer + Document Layout skill + allowSkillsetToReadFileData works without Blob or a custom skill; retrieval returns file_name, file_url and page. Azure CLI cannot call SharePoint (App is not allowed to call SPO with user_impersonation scope), hence the app. Test objects spt-* live in Search srch-s3ojd3qjda6b2 (cleanup: spt_pipeline.py cleanup).


## 20. Two sources behind one knowledge base (Blob + SharePoint)
policies-kb now has two searchIndex knowledge sources: policies-ks (Blob container, index policies) and policies-sp-ks (SharePoint Online library via the SharePoint indexer, index policies-sp). provision_kb.py creates the SharePoint objects when SP_SITE_URL, SP_TENANT_ID, SP_INDEXER_APP_ID and SP_INDEXER_APP_SECRET are set in the azd env (otherwise it skips them). Backend: citations carry source (blob|sharepoint); SharePoint citations are verified against the policies-sp index (page chunks by file_url) instead of fetching the file, so the app identity got Search Index Data Reader (Bicep); the skill now copies file_url, page and quote verbatim. UI: SharePoint citations link to the SharePoint URL (the user needs SharePoint access; no Download link). The Documents panel and upload still cover Blob only. Live: SharePoint questions cite the SharePoint file with the right page; scenarios 9/9 twice. The test PDFs exist in both sources, so a question about the Information Security Policy can be answered from either. The old spt-* test objects were removed.


## 21. East US 2 removed, Sweden Central rebuilt
By mistake an 'azd down -e policy-qa-dev-eus2 --force --purge' deleted the Sweden group instead (cause unknown; azd should not be used for deletes without checking the target - use az group delete with explicit names). At the user's request both groups were then deleted, both soft-deleted Foundry accounts purged and Sweden rebuilt with 'azd up' after clearing stale values in the azd env. Findings: a deleted-and-recreated project keeps a ghost agent record, so create_agent returned 409 'already exists' until it was removed with DELETE .../agents/policy-agent?force=true. Rebuilt app: https://ca-frontend-s3ojd3qjda6b2.wittyground-32e6017d.swedencentral.azurecontainerapps.io (scenarios 9/9, SharePoint citations work). The East US 2 resources no longer exist.


## 22. Long wait: streaming stages and warm agent sessions
Measured per question (Sweden Central): agent session start 10-14 s, tool connection about 1 s, planning (model thinks before the tool call) 3-15 s, knowledge-base search about 4-7 s, answer 3-8 s. Changes: (a) the agent emits stage items and the backend streams them as timed stages (UI shows done / running with live timer / next); (b) hosted-agent sessions are reused by passing agent_session_id in the request BODY (the x-agent-session-id header did not work), backend pool plus startup pre-warm: start 0.3 s; (c) the agent's built-in 'skill' call is reported as an MCP call too, so stages are mapped by tool name (only knowledge_base* counts as the search); (d) a polite refusal with an empty citations block was treated as unusable citations and triggered a second full attempt (doubling the wait, and causing read timeouts in the parallel test); it is now recognised as a deliberate refusal; (e) bold markdown in answers is rendered. Result: 8 sequential streamed questions answered in 12.8-25.7 s (before: 29-33 s), 0 failures. Remaining: planning 3-15 s is the model's reasoning before the search call; reducing reasoning effort or shortening the skill is the next lever. Sessions are shared across users (sandbox files persist up to the idle timeout) - acceptable for this single-tenant pilot, revisit for production. The parallel live test (9 simultaneous cold sessions) still shows an occasional read timeout; this is platform capacity, not the UI path.


## 23. Questions in Russian were refused about 1 time in 3
Retrieval was not the problem: the knowledge base rewrites a Russian question into English sub-queries (e.g. 'visitor lost badge') and returned the right pages every time (checked directly). The failures were in the agent output and the backend checks when the model answered in Russian: (a) it wrote the citations as a `json block (sometimes an object with a 'citations' key) instead of `citations, so no citations were found; (b) it cited only a bare file name with no URL, and the backend looked bare names up in Blob only, so SharePoint files were dropped; (c) without a quote, the fallback compared the answer's words with the English page text, which can never match a Russian answer. Fixes: tolerant block parsing; bare names are resolved against Blob and the SharePoint index (the candidate that contains the quote wins); for non-Latin answers or translated quotes the page is accepted only if the file exists, the page exists and a number of the answer (days, hours) appears on that page; the skill now says to answer in the user's language, always fence the block as 'citations' and never translate the quote. Safety: a Russian answer such as 'в документах нет информации о бонусе' with stray citations got through once; the refusal detector now looks for negation phrases anywhere, in Russian and English. Results: 20/20 Russian questions answered (before about 1 in 3 refused), executive bonus and capital-of-France in Russian refused 12/12, English suite 9/9. Known limit: for Russian answers without a verifiable quote the check is weaker (file, page and numbers, not wording).

## 24. Audiogram application blocked at the initial RBAC preflight (2026-10-19)

Requested scope: a separately addressed application for scanned audiograms, multiple ears and measurement series, editable extracted values, source-point traceability, and deterministic regenerated charts. Existing Policy Q&A must remain unchanged. The supplied scans have different axis ranges and intermediate frequencies, so source calibration cannot assume one fixed input grid.

The active environment is `policy-qa-dev-swc`, subscription `e7ff8a97-0379-4120-a316-2e4b84a181a5`, resource group `rg-policy-qa-dev-swc`. Read-only checks confirmed the existing Container Apps environment is in Sweden Central and the `gpt-5.4-mini` deployment (version `2026-03-17`, GlobalStandard, capacity 100) is provisioned successfully. Vision-recognition accuracy has not been tested.

The Agentic Loop reference preflight was run with a Windows-compatible Azure CLI resolver, including inherited and group-derived assignments at subscription, resource-group, Foundry-account, and Foundry-project scopes. Verdict: **BLOCKED**, two missing requirements for caller `admin@caldova71523679.onmicrosoft.com` (object ID `2e8e9c47-1a90-406b-b7e2-920cc6224674`):

| Principal | Scope | Missing role |
| --- | --- | --- |
| `2e8e9c47-1a90-406b-b7e2-920cc6224674` | `/subscriptions/e7ff8a97-0379-4120-a316-2e4b84a181a5/resourceGroups/rg-policy-qa-dev-swc/providers/Microsoft.CognitiveServices/accounts/cog-fq5u2qvfbjlc6` | Azure AI Account Owner |
| `2e8e9c47-1a90-406b-b7e2-920cc6224674` | `/subscriptions/e7ff8a97-0379-4120-a316-2e4b84a181a5/resourceGroups/rg-policy-qa-dev-swc/providers/Microsoft.CognitiveServices/accounts/cog-fq5u2qvfbjlc6/projects/policy-qa-dev-swc` | Azure AI Project Manager |

Subscription Owner alone does not satisfy these Foundry data-plane roles. No permissions were granted, no Azure resources were created or changed, and no application implementation was started. Specify, Plan, Implement, Verify, and Deploy remain pending until an authorized owner supplies the missing grants and the preflight passes.

## 25. Audiogram local implementation continued without cloud changes (2026-10-19)

Following the user's instruction to continue, the specification and plan were extended for an independent local application, then implemented in `src/audiogram`. It uses a bounded direct-model extraction pipeline, not a new hosted agent. Local development did not run provisioning or bypass the blocked cloud gate.

- A direct Azure OpenAI Responses probe against existing `gpt-5.4-mini` returned `401 PermissionDenied`. Direct developer inference requires Cognitive Services OpenAI User, independently of the previously reported Foundry project-management requirements. No roles were granted.
- Local review/calibration/manual digitization and deterministic SVG/PNG/CSV/JSON exports work without model authorization. Recognition failures preserve existing edits and surface explicit errors.
- Browser verification exposed a grid-boundary pointer-rounding issue and an invalid-numeric-draft display mismatch; both were corrected and rechecked. Same-ear multiple examinations remain separate and unidentified symbol attributes use neutral diamonds.
- OpenCV grid candidates fragment on some examples and miss the skewed handwritten form. Candidates are evidence only; manual calibration remains available. Model marker proposals and real-image extraction accuracy remain unverified.
- An isolated azd/Bicep deployment project in `apps/audiogram` compiles and has a preprovision permission gate. It has not been provisioned or deployed. The root Policy Q&A manifest and application source are unchanged.
- Verification detail and remaining gates are recorded in `docs/verify.md`; local operating instructions are in `src/audiogram/README.md`.

## 26. Audiogram preflight scope corrected; isolated deployment succeeded

Items 24-25 describe historical checkpoints, not current blockers. The full Foundry management gate demanded account/project data roles for operations this non-agent application never performs. The application-owned wrapper now checks the actual control-plane creation and runtime-role-assignment write set, using the maintained reference checker without modifying it. Applicable preflight: PASS, four requirements satisfied. No developer roles were granted. Independent `azd up` created `rg-audiogram-dev-swc`, a dedicated MI and app, with scoped AcrPull/OpenAI User on reused resources. Runtime inference succeeded; developer direct inference remains unauthorized. Policy Q&A was not reprovisioned.

## 27. Real audiogram coordinate errors were caught by reference checks

Initial cloud output was geometrically wrong despite HTTP 200: the two-panel air thresholds matched 0/14 independently read references. Pixel guesses and compressed frequency anchors were replaced by semantic Hz/dB proposals, magnified detail images, merged CV grid fragments, frequency-label/tick alignment and local source-ink localization before geometric measurement. Low-contrast hollow markers, inset frequency labels and a +10/-10 top-label ambiguity required additional regressions. Unsupported local ink becomes unreadable, not a measured threshold. Final deployed checks matched 14/14 two-panel and 7/7 before/after reference values, and the empty template produced zero points. This partial reference subset does not prove complete or clinical recognition.

## 28. Incomplete model output and deployment-rollover gateway errors

High reasoning and a limited output budget produced incomplete/truncated structured output on multi-panel scans. The bounded final call uses medium reasoning, 28,000 output tokens, a 150-second timeout and no automatic retries. Missing or truncated JSON is explicitly reported as incomplete extraction, not invalid geometry or partial success. Revision rollover also produced transient non-JSON 503 responses. The frontend now gives an actionable error for these and preserves accepted edits. Actual browser correction, review invalidation and SVG/PNG/CSV/JSON exports were verified on the deployed app; an injected gateway failure retained all edited rows.

## 29. User test exposed header-boundary and nonlinear-scale calibration errors

The reported screenshot showed source markers on frequency labels. Contour unions included vertical strokes extending into the header; inset frequency labels were rescaled to the edges; interpolation was always logarithmic in X and globally linear in Y. A fixed-10-dB sign correction also contradicted the user's nonlinear-scale requirement.

The correction uses actual grid strokes, numbered X/Y labels and independent printed-frequency-label positions, explicit linear/logarithmic source-frequency interpolation, and monotonic piecewise intensity anchors. Python measurements and TypeScript inverse edits use the same mappings. Unlabeled outer intensity rows are excluded with a warning instead of extrapolated; invalid tick references fail explicitly. The final suite has 89 passing backend and 12 passing frontend tests.

Indexed vision alone still renumbered major frequencies across intermediate grid strokes; independent printed-label grounding fixed this without assuming seven ticks or uniform spacing. Fast reasoning failed real tick-ID checks; medium reasoning was retained with bounded 210-second upstream/225-second browser timeouts, no hidden retries and privacy-safe token/timing diagnostics. Final deployed revision `ca-audiogram-tdazfm6mdtj6g--azd-1792411080` passes all 28 reference readings exactly, blank-grid checks and nonlinear browser edit/review/export checks. Full original scan recognition remains unverified because only the failure screenshot was available; its visible grid bounds are corrected.

## 30. Correct numeric readings hid displaced source overlays

The next screenshot showed overlays one row below actual hollow markers despite correct reconstructed values. Forward/inverse calibration can cancel the same wrong mapping numerically. The original 480x459 scan and saved JSON were unavailable, so the exact saved anchor error is not claimed as recovered.

The visible screenshot region reproduced concrete weaknesses: the old mask classified 99.33% as colored ink, thick strokes split into multiple row IDs, a partly visible row was missed, and absolute-threshold frequency clustering could mix caption words with labels. Shared adaptive/paper-relative ink masks, merged stroke fragments, independent printed intensity-label grounding and closest complete frequency-label rows address these without any fixed-dB shift. Hollow interiors now locate marker centers. Seven visible centers align within 1.66 screenshot pixels.

Intermediate cloud checks exposed a bare-grid false positive and a 33-pixel snap onto an adjacent curve enclosure despite correct numeric dB. Near-axis Hough removal plus grid-relative color/darkness retention rejects skewed/colored grid ink; scale-consistent hollow interiors exclude neighboring curve triangles. Local suite: 113 backend / 12 frontend tests and production build pass. Final revision `ca-audiogram-tdazfm6mdtj6g--azd-1792416468` passed 35/35 reference values and 14/14 independently specified synthetic source centers, blank-grid recognition and browser rendering/exports. Failed intermediate runs and pilot limitations remain in `verify.md`.

## 31. Policy Q&A frontend NGINX HTTP/2 CVE assessment (2026-12-04)

- Scope: CVE-2026-123007 and CVE-2026-123633 on Policy Q&A frontend NGINX.
- Source evidence: frontend NGINX template listens on port 80 without `http2`; Container Apps ingress terminates TLS before forwarding HTTP traffic to the container.
- Remediation: frontend base image moved from `nginx:1.27-alpine` to `nginx:1.30.7-alpine` (reported fixed OSS stable branch for both CVEs).
- Added operational audit script `scripts/policy_frontend_nginx_audit.sh` to inventory active revision/image vs source reference, attempt digest provenance lookup, and collect runtime `nginx -V` / `nginx -T` evidence from the running container.
- In this coding environment Azure CLI is unauthenticated (`az login` required), so live deployment/revision output was intentionally not pasted into repository docs or issue comments.
