# Agentic application loop

Two independent pilots share compatible Azure infrastructure without sharing application data or runtime sessions.

| Application | Source | Deployment |
| --- | --- | --- |
| Policy Q&A | `src\frontend`, `src\backend`, `src\agents` | Root `azure.yaml`; existing service |
| Audiogram Studio | [`src\audiogram`](src/audiogram/README.md) | [`apps\audiogram`](apps/audiogram/README.md); independent Container App |

Audiogram Studio: <https://ca-audiogram-tdazfm6mdtj6g.wittyground-32e6017d.swedencentral.azurecontainerapps.io/>. Anonymized technical pilot only; verify all extracted values against the source.

Source calibration supports linear/logarithmic frequency spacing and explicit nonlinear intensity anchors; the regenerated chart remains standardized and logarithmic. Source alignment additionally grounds printed intensity rows and distinguishes marker ink from tinted paper. See [source-overlay verification](docs/verify.md#source-overlay-offset-correction). Export existing edits, refresh, and rerun recognition after updating an already-open app tab.

Reported frequencies round to nearest 10 Hz (including 125 -> 130), while source frequencies/pixels and raw values are retained; dB behavior is unchanged. A timed status panel shows the current operation, next action and elapsed/final duration without an invented ETA. See [frequency/status verification](docs/verify.md#nearest-10-frequency-output-and-timed-status).

The redesigned workspace uses white surfaces, ink controls, clinical red/blue symbols and unfilled blue selection instead of pink fills. Source and reconstruction sit side by side on desktop and stack on mobile; review notices, calibration and exports stay source-linked. See [visual-redesign verification](docs/verify.md#audiogram-workspace-visual-redesign).

## Development lifecycle

- [Specification](docs/spec.md)
- [Implementation plan](docs/plan.md)
- [Implementation](docs/implementation.md)
- [Verification and limits](docs/verify.md)
- [Deployment and end-to-end checks](docs/deploy.md)

Deploy audiogram changes from `apps\audiogram`, not the root project. Root provisioning can reset the existing Policy Q&A revisions.
