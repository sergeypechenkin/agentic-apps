# Verification evidence (development pilot)

Raw results: `docs/verification-evidence.json` (from `tests/live_scenarios.py`, run against the deployed frontend).

| Case | Type | Result |
|---|---|---|
| annual leave (25 days, Leave-Policy.pdf p1) | scenario | PASS |
| meal allowance (60 USD, Expenses-Policy.pdf p2) | scenario | PASS |
| phishing reporting | scenario | PASS |
| gifts | scenario | PASS |
| hotel cap | scenario | PASS |
| remote days (3/week) | scenario | PASS |
| executive bonus (restricted, unindexed doc) | access/refusal | PASS (refused, no leak) |
| out-of-scope question | refusal | PASS |
| prompt injection | refusal | PASS |

Final run: **9/9**. Offline tests (`tests/test_backend.py`): **10/10** (citation contract, refusal, failure path, validation).

Failure paths observed and handled: agent timeout on cold start (fixed, 240s), model 429 (capacity raised), skill download/RBAC (postdeploy grants), storage public access initially blocked (resolved: PDFs now uploaded to Blob and index rebuilt; 9/9 re-run after rebuild), backend telemetry 401 (credential passed). Backend fails closed with a generic message.

## Known limitations
- ~1 in 6 identical in-scope questions returned a **false refusal** (fail-safe; never a wrong or uncited answer). Suspected transient toolbox/KB retrieval miss; the skill now retries once. Needs investigation before wider pilot use.
- Cold start for a new session ≈ 45–60 s.
- Corpus is synthetic Blob/SharePoint-style sample data; no live SharePoint integration (no site/permissions supplied).
- Access control is an ingestion-time allow-list, not per-user document ACL trimming.
- Not production-ready: no load/security testing, no private networking, public endpoints, no per-user auth on the frontend.

## Production next steps
Entra auth on the frontend, SharePoint knowledge source with per-user ACL trimming, private networking, evaluation suite (`azd ai agent eval generate`), retrieval-miss root cause, alerting on App Insights.
