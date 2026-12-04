# Deployment

## Policy Q&A frontend (NGINX CVE remediation)

Use the root azd project for Policy Q&A frontend updates:

```bash
cd /home/runner/work/agentic-apps/agentic-apps
azd deploy frontend
```

Post-deploy runtime verification (private evidence only):

```bash
scripts/policy_frontend_nginx_audit.sh --resource-group <policy-rg> --app <policy-frontend-containerapp-name>
```

The audit inspects every active revision, including zero-weight revisions, and prints ingress traffic rules plus the latest revision name so each revision's image and NGINX evidence can be correlated with routing.

Acceptance checks for this issue:
1. Active revision/image and digest provenance captured from runtime (not only Dockerfile tags).
2. Runtime `nginx -V` confirms edition/version/build modules.
3. Runtime `nginx -T` confirms no HTTP/2 listener on NGINX unless intentionally enabled and patched.
4. Frontend health, static assets, API proxy and streaming chat still work after deployment.

## Audiogram Studio

Public pilot: <https://ca-audiogram-tdazfm6mdtj6g.wittyground-32e6017d.swedencentral.azurecontainerapps.io/>.

| Setting | Value |
| --- | --- |
| azd project/environment | `apps\audiogram` / `audiogram-dev-swc` |
| Subscription | `e7ff8a97-0379-4120-a316-2e4b84a181a5` |
| Resource group / region | `rg-audiogram-dev-swc` / `swedencentral` |
| Container App | `ca-audiogram-tdazfm6mdtj6g` |
| Runtime | One FastAPI container serving the built React frontend, port 8080 |
| Reused services | Existing ACA environment, ACR and `gpt-5.4-mini` model |
| Runtime permissions | Dedicated MI: AcrPull on ACR, OpenAI User on the Foundry account |

The applicable preflight passed (four requirements); isolated `azd up` provisioned and deployed successfully. No developer role grants or Policy Q&A reprovisioning were needed. Direct local developer inference remains unauthorized.

Current visual-redesign release: revision **`ca-audiogram-tdazfm6mdtj6g--azd-1792424952`** is Healthy/Running with 100% traffic; isolated `azd deploy` exited 0. The frontend now has a white/ink clinical workspace, compact import/digitize/review navigation, aligned source/reconstruction panels, restrained review notices, unfilled blue selection and responsive controls. Hollow markers remain clickable without colored fill obscuring source ink. Verification: 26 frontend tests and production build, followed by actual cloud prepare/measure operations, review and inverse edits, source/chart pointer selection, all four validated downloads, desktop/mobile and light/dark layouts, keyboard navigation and failure retention. Served assets: `index-DMYAPFk7.js`, `index-BiHHcrF3.css`. Recognition UI responses were synthetic fixtures, not new model inference. Application health and untouched Policy Q&A return 200. Backend, calibration, dependencies, infrastructure and permissions are unchanged; see [verification evidence](verify.md#audiogram-workspace-visual-redesign).

Previous frequency/status release: revision `ca-audiogram-tdazfm6mdtj6g--azd-1792419273` was Healthy/Running with 100% traffic when accepted; `azd deploy` exited 0. Reported Hz rounds to nearest 10 (halfway upward, including 125 -> 130), with original source Hz/pixels retained and dB behavior unchanged. The status panel shows current/next actions, start time, elapsed/final duration and explicit failure/cancellation. It does not invent an ETA or model substages. Historical verification: 141 backend and 24 frontend tests, production build, real cloud sepia inference (47 seconds, 7/7 exact thresholds, 7/7 source centers, maximum 0.510 pixels), seven-point cloud remeasurement, actual four-format downloads and live inverse editing. No extra services or permissions.

Previous source-alignment release: revision `ca-audiogram-tdazfm6mdtj6g--azd-1792416468` passed 14/14 two-panel, 7/7 before/after, 7/7 nonlinear and 7/7 sepia reference readings, all exact in its final runs. Independent source-center checks passed 7/7 nonlinear (maximum 3.748 pixels) and 7/7 sepia (maximum 0.511 pixels). Blank grid produced zero points. Actual browser SVG circles matched response pixels, and all four exports were inspected. This is historical partial technical validation, not medical certification; intermediate failures and remaining variability are documented in `verify.md`. The pristine original and saved JSON behind the reported offset were unavailable; its visible screenshot-region markers were checked separately.

The corrected release excludes frequency-header extensions, grounds frequency labels against independently detected printed positions, and uses explicit source interpolation/piecewise intensity anchors rather than a fixed template. Recognition may take several minutes: bounded upstream timeout 210 seconds, browser timeout 225 seconds, no automatic retries. Export accepted work, refresh the app, and rerun recognition; old open tabs/results are not retroactively recalibrated.

Source alignment also independently grounds printed dB rows, merges fragments of thick strokes, rejects tinted paper and skewed/colored grid strokes as marker evidence, and centers hollow symbols without snapping to neighboring curve enclosures. No fixed 10-dB cosmetic offset is applied. No extra services or permissions were introduced.

For a code-only update:

```powershell
Set-Location 'apps\audiogram'
$env:AZURE_DEV_USER_AGENT = 'microsoft_foundry_skill'
azd deploy audiogram -e audiogram-dev-swc --no-prompt
azd show -e audiogram-dev-swc -o json
```

For infrastructure changes, run `azd provision --preview` before provisioning and redeploy afterward: the Bicep bootstrap image is not the application image. Never run root provisioning for this application. Consult `.azure\deployment-plan.md` before changing scope.

## Post-deployment checks

1. Check `GET /api/health` returns 200 with `application=audiogram`; confirm the active revision is healthy and receives 100% traffic. Brief gateway failures can occur during revision rollover; verify readiness before testing recognition.
2. Run `src\audiogram\tests\live_recognition.py` against the deployed URL with an independently annotated anonymized scan. Compare actual values, not just HTTP status. See `verify.md` for evidence and limitations.
3. In the deployed browser UI, recognize the scan, inspect source overlays and table/chart agreement, edit a value and verify review invalidation, switch ear layout, and export SVG/PNG/CSV/JSON.
4. Confirm the original [Policy Q&A frontend](https://ca-frontend-s3ojd3qjda6b2.wittyground-32e6017d.swedencentral.azurecontainerapps.io/) remains available.

No hosted agent or playground exists for this fixed extraction pipeline. ACA logs contain operational status/timing, token counts and safe schema/axis error categories, never image or measurement payloads. Application telemetry content capture is deliberately disabled.

## Pilot restrictions

Public hosting currently has no end-user authentication. Use anonymized examples only. All automatic measurements and axes require review; local ink evidence and a small reference subset are not medical certification or a completeness guarantee. Production patient-data use requires authentication, access controls, rate limits, compliance/residency review and approved provider data handling.
