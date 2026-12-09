# Phase 3 Status and Current Gaps

**Reviewed: 2026-12-08.** This is the current implementation summary, not the original pre-implementation gap list. The repository [README](../README.md) is the primary overview; verify detailed behavior against the linked code and tests.

## Implemented

- **Circuit and simulator APIs:** shared 16-gate circuit schema, Bell-compatible and arbitrary-circuit simulation, analysis, Qiskit/OpenQASM conversion, sandbox execution, backend discovery, and noise controls.
- **Backend adapters:** Aer is part of the runtime install. Cirq and PennyLane adapters are implemented and included in the default developer install (`uv sync --locked`); minimal runtime/container installs can omit their SDKs, and `/v1/backends` reports availability.
- **Persistence:** SQLite remains the local default. A PostgreSQL adapter can be selected with `QORA_DATABASE_URL`; the Docker Compose setup uses its PostgreSQL service. No automatic data migration runs when switching an existing SQLite installation to PostgreSQL.
- **Adaptive learning:** learner/auth storage and ownership checks, 9-concept lessons, challenge grading with hidden tests, progressive hints, mastery and recommendations, learner analytics, and instructor cohort analytics.
- **Tutor and algorithm demos:** deterministic simulator-grounded tutoring and verified repair with optional external LLM phrasing; eight algorithm examples and nine interactive visual experiments use local Aer simulation.
- **Research tooling:** consent/governance, pseudonymized export/import, retention jobs, a standalone retention worker, and reproducible benchmark scripts.
- **Frontend and checks:** Next.js proxies to FastAPI, a configured ESLint/Next rule set, unit tests, TypeScript checks, and Chromium Playwright workflows. The current E2E coverage list is in the root README.

## Current boundaries and gaps

- The circuit contract represents 16 gate types and final measurements. It does not represent mid-circuit measurement, classical conditions, or all features available in quantum frameworks.
- A configured backend or SDK does not imply a physical-device connection. `qbraid_local` is a local Aer fallback. The separately configured `qbraid_cloud` path submits jobs only to an online device reported as a QPU; it requires an authenticated admin, per-request confirmation, and explicit environment opt-in, and may consume account credits. Visualizations and algorithm examples remain educational local simulations, not hardware jobs.
- PostgreSQL support currently covers fresh schema creation and runtime persistence. Moving existing SQLite records requires an explicit migration/export process; deployments should back up both databases and validate application data before switching.
- qBraid results are returned synchronously. There is no QORA job history or resume/poll endpoint if an API request times out; job recovery must use qBraid directly.
- External LLM wording is optional. The tutor has a deterministic fallback; the tutor status endpoint reports configuration readiness, not live provider health.
- The 600-record research benchmark set consists of synthetic engineering examples at five or fewer qubits. It is not classroom transcript data or large-device hardware traces, does not establish statistical sufficiency, and does not demonstrate student learning gains.
- Research exports are pseudonymized, not fully anonymous. Rare learning histories or timestamps can still identify a person when combined with other data. Human-participant research needs appropriate consent and ethics review.
- The sandbox is an early execution boundary. Optional Docker mode provides an ephemeral network-isolated container on a host with a configured Docker daemon; the supplied Compose API does not mount the daemon socket and remains in local mode. Docker shares the host kernel, gVisor is optional and untested, and Firecracker/remote sandbox-worker deployment are not implemented. This is defense in depth, not a guarantee against every attack.
- Retention now runs in the separate Compose `retention-worker` by default. In-process scheduling is disabled by default; standalone deployments can use the worker or a system scheduler with the one-shot CLI. A single worker should be configured per database.
- No human-participant study, pre/post retention dataset, or human-validated misconception labels are present. The [classroom pilot readiness checklist](CLASSROOM_PILOT_READINESS.md) describes prerequisites; it is not ethics approval or study evidence.
- Browser verification currently targets Chromium and local Aer. The tests do not prove every browser, optional runtime installation, production deployment, security edge case, or physical backend works.

## Development commands

From the repository root:

```shell
uv sync --locked
uv run --locked pytest
uv run --locked mypy
npm --prefix frontend ci
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run test:e2e
```

The frontend E2E suite requires a production build and free local ports 3000 and 8000. See the root README for the full order and workflow coverage.
