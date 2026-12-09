# Qora

Backend and Next.js frontend for the **AI-Powered Quantum Computing Development, Optimization and Adaptive Learning Platform**. The repository now includes circuit simulation, conversion, analysis, sandboxed execution, adaptive learning, and research tooling.

## Initial Week 1 milestone (historical)

The first milestone introduced the FastAPI service, shared circuit schema, Bell-circuit simulation, structured errors, Docker/Compose, and Python CI. Its original fixed-circuit and feature-scope notes are historical: later milestones added arbitrary circuit simulation, conversion, analysis, sandboxing, adaptive learning, and research tooling. See the current API reference and feature status below for the maintained behavior.

The current backend CI matrix runs Python 3.11 and 3.13, pytest, strict mypy, schema-drift checks, and a separate Docker HTTP smoke test. The current test count changes with the suite; consult CI for the latest result.

## Repository layout

```text
services/api/
  main.py                 FastAPI application
  errors.py               Structured engine errors
  simulate/               Aer and backend adapter engines
  convert/                Qiskit/OpenQASM conversion
  sandbox/                Isolated code execution
  analyze/                Circuit and noise analysis
  adaptive/               Auth, lessons, challenges, analytics, algorithms
  research/               Consent, exports, retention, experiments
  tutor/                  Deterministic tutor and verified repair
packages/schema/
  models.py               Circuit models and validation
  circuit.schema.json     Exported circuit contract
frontend/                 Next.js app, API proxies, unit and Playwright tests
tests/                    Python regression suite
scripts/                  Bootstrap, validation, research and smoke-test CLIs
docker-compose.yml        API container configuration
.github/workflows/        Backend and frontend CI
```

## Run locally

Install Python 3.11 or newer. From the repository root:

```shell
python -m pip install --user uv==0.12.22
python -m uv sync --locked
python -m uv run --locked uvicorn services.api.main:app --reload --host 127.0.0.1 --port 8000
```

`uv` creates `.venv` and installs the locked runtime and development dependencies, including Qiskit/Aer, Cirq, PennyLane, and the Python development tools. Cirq and PennyLane remain optional at runtime; the developer install includes them so adapter tests can run without being skipped. PostgreSQL support is an optional extra (`uv sync --locked --extra postgres`); SQLite remains the default for local development. The Docker image includes the PostgreSQL extra and Compose configures it to use the bundled PostgreSQL service. Setting `QORA_DATABASE_URL` selects PostgreSQL; otherwise `QORA_DB_PATH` selects SQLite. Existing SQLite data is not copied automatically when switching databases. No cloud credentials are needed for local simulation; production authentication and optional LLM phrasing have separate configuration requirements described below.

- [Interactive API documentation](http://127.0.0.1:8000/docs)
- [Alternative API reference](http://127.0.0.1:8000/redoc)
- [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)

## Run with Docker

Install Docker with the Compose v2 plugin and start the Docker engine:

```shell
docker compose up --build --detach --wait
docker compose logs --follow api
```

Compose starts PostgreSQL, the API, and a separate retention worker. The API and worker use Python 3.13 and locked runtime dependencies as non-root users. The API is health-checked at `/v1/health` and exposed at `http://127.0.0.1:8000`; set `API_PORT` to change the host port. Stop the stack with `docker compose down`. It does not build or copy `apps/web`.

The API container does not mount the host Docker socket, so Compose uses the existing OS-limited local sandbox. To opt into ephemeral Docker sandboxing, build `qora-sandbox:latest` with `docker build -f services/api/sandbox/Dockerfile -t qora-sandbox:latest .`, then run the API process on a trusted host with `QORA_SANDBOX_MODE=docker`. An optional gVisor runtime can be selected with `QORA_SANDBOX_DOCKER_RUNTIME=runsc` when the Docker daemon has it configured. Docker shares the host kernel; see [the sandbox security model](docs/SANDBOX_SECURITY.md) for remaining boundaries.

## Week 1 API reference

`/v1` is the documented API version. `/health` and `/simulate` are aliases for compatibility with the project endpoint list. Both aliases behave identically to their `/v1` counterparts. `/v1/simulate` accepts an optional `circuit`: when omitted it preserves the Bell demo contract; when supplied it runs that circuit through the general simulator. `/v1/simulate/circuit` remains available for clients that prefer the explicit route.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/v1/health` | API liveness; does not probe simulator readiness |
| POST | `/v1/simulate` | Bell demo by default, or arbitrary validated circuit when `circuit` is supplied |
| POST | `/v1/simulate/circuit` | Arbitrary validated circuit simulation (explicit route) |

Health response:

```json
{"status": "ok", "version": "0.1.0"}
```

Bell demo request (backward-compatible default):

```json
{"backend": "aer", "shots": 1024, "seed": 17}
```

For an arbitrary circuit, include the shared `Circuit` contract in `circuit`:

```json
{
  "circuit": {
    "num_qubits": 1,
    "num_clbits": 1,
    "gates": [{"name": "x", "qubits": [0], "params": [], "layer": 0}],
    "measurements": [{"qubit": 0, "clbit": 0}],
    "metadata": {"framework": "qiskit", "task_id": null}
  },
  "backend": "aer",
  "shots": 1024,
  "seed": 17
}
```

`backend` defaults to `aer`; available adapters depend on installed optional dependencies. `shots` defaults to 1024 and must be an integer from 1 to 100000. `seed` defaults to `null`; an integer from 0 to 4294967295 makes sampling reproducible within the same dependency environment. The circuit contract currently supports 16 gate types and final measurements after all gates; mid-circuit measurements and conditional operations are not represented.

`GET /v1/backends` reports runtime availability. Aer is included by default. A standard developer setup (`uv sync --locked`) installs the Cirq and PennyLane SDKs from the dev dependency group. Minimal runtime installs omit them; those backends are then reported unavailable and disabled in the development lab. `qbraid_local` is a local Aer fallback. The separate `qbraid_cloud` adapter submits to the configured online qBraid QPU only when the optional SDK is installed, an authenticated admin sends a per-request confirmation, and `QBRAID_API_KEY`, `QORA_QBRAID_DEVICE_ID`, and `QORA_QBRAID_ALLOW_SUBMISSION=true` are configured. qBraid cloud jobs may consume account credits; check the device and pricing before enabling submissions. The API waits synchronously up to `QORA_QBRAID_JOB_TIMEOUT_SECONDS` (default 600 seconds) for results; it has no durable job history or separate polling endpoint, so recover timed-out jobs in qBraid. Remote responses contain counts, not statevectors or local ideal-probability estimates.

To install the optional client, run `uv sync --locked --extra qbraid`. Keep the API key in the server environment; do not put it in frontend configuration. See the [qBraid SDK guide](https://docs.qbraid.com/v2/sdk/user-guide/providers/getting-started) for credential setup and the [job guide](https://docs.qbraid.com/v2/sdk/user-guide/providers/managing-jobs) for status, results, and pricing.

The circuit applies `h` to qubit 0, then `cx` from qubit 0 to qubit 1, and measures both qubits into their matching classical bits. Example response (counts are illustrative):

```json
{
  "circuit": "bell",
  "counts": {"00": 510, "11": 514},
  "shots": 1024,
  "seed": 17,
  "backend": {
    "name": "aer",
    "version": "0.17.2",
    "framework": "qiskit",
    "framework_version": "2.5.2"
  }
}
```

Backend versions are read from the installed packages. Counts sum to the requested shots. **Qubit 0 is the leftmost bit**: an X gate on qubit 0 alone produces `10`, and X on qubit 1 alone produces `01`. The Week 1 engine reverses Qiskit's output for its identity measurement mapping; general measurement mapping is Week 2 work.

Invalid requests return HTTP 422. Simulator failures return 503; unexpected service failures return 500. Responses use this envelope without stack traces:

```json
{
  "error": {
    "type": "syntax",
    "line": null,
    "message": "Invalid request.",
    "details": {"issues": [{"location": ["body", "shots"], "message": "Input should be greater than or equal to 1", "type": "greater_than_equal"}]}
  }
}
```

An unsupported backend uses `backend_unavailable`. The shared error contract also reserves `invalid_gate`, `qubit_out_of_range`, `measurement`, `timeout`, and `sandbox_violation` for later endpoints. `line` is null in Week 1; code execution with source line reporting arrives in Week 3.

PowerShell request example:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/simulate `
  -ContentType 'application/json' -Body '{"shots":1024,"seed":17}'
```

## Shared circuit contract

Frontend consumers can use [`packages/schema/circuit.schema.json`](packages/schema/circuit.schema.json). Python consumers import the models directly:

```python
from packages.schema import Circuit

circuit = Circuit.model_validate({
    "num_qubits": 2,
    "num_clbits": 2,
    "gates": [
        {"name": "h", "qubits": [0], "params": [], "layer": 0},
        {"name": "cx", "qubits": [0, 1], "params": [], "layer": 1},
    ],
    "measurements": [{"qubit": 0, "clbit": 0}, {"qubit": 1, "clbit": 1}],
    "metadata": {"framework": "qiskit", "task_id": None},
})
```

Supported gates: `h`, `x`, `y`, `z`, `s`, `sdg`, `t`, `tdg`, `rx`, `ry`, `rz`, `p`, `cx`, `cz`, `swap`, `ccx`. Rotations and `p` require one finite angle parameter; other gates require none. Gates must have the correct number of distinct qubits. Qubit and classical-bit indices must be in range. Zero classical bits are valid for an unmeasured circuit. Gate `layer` is a nonnegative drawing position; it does not establish computed circuit depth. Measurements occur after all gates.

JSON Schema validates structure, field types, and gate names. The Python models additionally enforce cross-field rules such as arity, parameter counts, and indices relative to circuit size. Direct model validation raises Pydantic `ValidationError`; HTTP endpoints translate request failures into the shared error envelope.

Regenerate or verify the exported contract:

```shell
python -m uv run --locked python -m packages.schema.export
python -m uv run --locked python -m packages.schema.export --check
```

## Python engine interface

```python
from services.api.simulate import simulate_bell
from services.api.errors import PlatformError

try:
    result = simulate_bell(shots=1024, seed=17)
    print(result.counts)
except PlatformError as error:
    print(error.error.model_dump())
```

The engine has no FastAPI dependency in its simulation implementation. `simulate_arbitrary_circuit` runs validated circuits through Aer and the configured optional adapters.

## Validation and CI

```shell
python -m uv run --locked pytest
python -m uv run --locked mypy
python -m uv run --locked python -m packages.schema.export --check
```

With the API running in another terminal:

```shell
python scripts/smoke_api.py
```

[Backend CI](https://github.com/diiyeah/Qora/actions/workflows/backend.yml) runs pytest, strict mypy, and schema-drift checks on Python 3.11 and 3.13. Its separate Docker job builds and starts Compose, waits for the container health check, and exercises real HTTP health, seeded simulation, route aliases, and structured validation errors. GitHub Actions is also the Docker validation environment when Docker is unavailable on the local workstation.

[Frontend CI](.github/workflows/frontend.yml) runs ESLint, both TypeScript checks, unit tests, and a production build. A separate job builds the API and frontend, installs Chromium, and runs Playwright E2E tests. This workflow currently runs on pushes to `main`, `master`, and `feature/*`, and on pull requests targeting `main` or `master`.

## Phase 1 Features Completed

| Week | Scope | Status |
| --- | --- | --- |
| 1 | FastAPI skeleton, schema validation, fixed Bell circuit on Aer | ✅ Done |
| 2 | Arbitrary Aer circuits, converter, probabilities, statevectors | ✅ Done |
| 3 | Per-gate states and isolated code execution sandbox | ✅ Done |
| 4 | Qiskit/OpenQASM round trips and conversion API | ✅ Done |
| 5 | Circuit analysis and metrics verified against Qiskit | ✅ Done |
| 6 | Backend abstraction layer and PennyLane adapter | ✅ Done |
| 7 | Cirq adapter, qBraid fallback adapter, backend discovery | ✅ Done |
| 8 | Noise injection, resource estimates, TVD checks, API freeze | ✅ Done |

Phase 1 is fully complete for Member A. All implementation steps have been documented and the APIs are frozen for Phase 2.

## Phase 3: Adaptive Learning, Platform Services & Evaluation

Phase 3 delivers persistent learner data, role-based authentication, structured lessons, interactive visualizations, hidden-test evaluation, deterministic AI tutoring, an 8-algorithm playground, cohort analytics, and Section 11 Experiments 1–4:

- **Auth, RBAC, Ownership & SQLite Migrations (`services/api/adaptive/auth.py`, `storage.py`, `scripts/bootstrap_auth.py`)**: PBKDF2-HMAC-SHA256 password hashing and HS256 bearer session tokens (`/v1/auth/register`, `/v1/auth/login`, `/v1/auth/logout`, `/v1/auth/me`) across SQLite migrations `v1`–`v4` (`users`, `learners`, `learning_sessions`, `role_invites`, `concept_mastery`, `challenges`, `attempt_logs`, `misconceptions`, `recommendation_logs`, `lesson_progress`, `hint_usage_logs`, `workspaces`). Privileged `instructor`/`researcher`/`admin` onboarding requires hashed single/multi-use invite codes (`/v1/auth/invites` or `QORA_INSTRUCTOR_INVITE_CODE`) or CLI bootstrapping (`python -m scripts.bootstrap_auth`), enforces learner ownership checks on authenticated requests and optional `QORA_STRICT_AUTH=true` (while preserving scoped `demo-learner` guest compatibility when `QORA_ALLOW_DEMO_LEARNER=true`), and enforces strong `QORA_AUTH_SECRET` configuration when `QORA_ENV=production`.
- **Structured 9-Concept Lessons (`services/api/adaptive/lessons.py`, `frontend/src/components/LessonPlayer.tsx`)**: Sequential 6-stage learning workflow (`Explanation -> Math -> Visualization -> Circuit -> Quiz -> Practice`) covering all 9 quantum concepts, persisted via `/v1/lessons*` with server-side quiz grading and gentle mastery updates.
- **Hidden-Test Challenge Engine & Progressive 3-Level Hints (`services/api/adaptive/curriculum.py`, `grader.py`, `challenges.py`)**: Expands the 20-task curriculum with visible and server-only hidden test cases, `max_depth` constraints, target fidelity/TVD verification, `/v1/learning/challenges/{task_id}/hint`, and gated `/solution` reveal—never exposing reference solutions or hidden targets to client APIs or AI prompts.
- **Transparent Rule-Based Mastery + BKT Comparator (`services/api/adaptive/mastery.py`, `bkt.py`)**: Computes 0–100% mastery with auditable `MasteryRuleTrace` factors (correctness, difficulty, progressive hint penalties, time-taken modifiers, streak/decay) alongside a modular BKT comparator and adaptive difficulty recommendation (`beginner | intermediate | advanced`).
- **Deterministic AI Quantum Tutor & Execution-Verified Repair (`services/api/tutor/assistant.py`, `explainer.py`, `repair.py`, `provider.py`)**: Grounded step-by-step circuit explainer (`/v1/tutor/explain-circuit`), circuit/mastery-aware tutor (`/v1/tutor/ask`), and execution-verified circuit repair/simplification engine (`/v1/tutor/repair`) that validates behavioral equivalence or task constraints on `AerSimulator` before returning any repaired circuit or diff, with optional external LLM phrasing and deterministic offline fallback.
- **Tutor Provider Disclosure**: External phrasing is opt-in and only offered when both `QORA_LLM_API_KEY` and `QORA_LLM_ENDPOINT` are configured; `QORA_LLM_MODEL` is optional. `GET /v1/tutor/status` reports configuration readiness, not live service health. The UI shows which provider actually answered, including deterministic fallback after a provider error. When opted in, the learner's question and derived tutor context (including circuit, lesson, or mastery details when supplied) are sent to that external endpoint.
- **Dev Lab Controls & Adapter Parity (`frontend/src/app/development/page.tsx`, `GatePalette.tsx`, `CircuitCanvas.tsx`, `QuantumTutorPanel.tsx`, `cirq_adapter.py`, `pennylane.py`)**: Wired Undo/Redo (buttons + `Ctrl+Z`/`Ctrl+Y`), Aer noise toggle, side-by-side backend comparison with TVD and unavailability isolation, OpenQASM 2.0 export/preview, all 16 schema gates (`h, x, y, z, s, sdg, t, tdg, rx, ry, rz, p, cx, cz, swap, ccx`), persistent SQLite Saved Workspaces drawer with Bearer auth forwarding, and Verified Repair Preview / Apply / Reject (`POST /v1/tutor/repair`). Expanded `CirqAdapter` and `PennyLaneAdapter` to support all 16 contract gates cleanly (with `pennylane_default.qubit` explicitly preserving `supports_noise=False`).
- **Defense-in-Depth Sandbox (`services/api/sandbox/execute.py`)**: Enforces Python AST allowlisting (approved `qiskit`/`math`/`cmath`/`numpy` imports, allowlisted callables, attribute/dunder blocking, pre-execution qubit/operation/exponent checks) inside an isolated `-I` subprocess with stripped secret environment variables, output caps, and process-tree termination. Linux adds POSIX CPU, memory, file-size, and file-count limits; Windows applies CPU-time and memory caps through a Job Object. Optional Docker mode adds container caps and network isolation when the API host can access a trusted Docker daemon. The supplied Compose API does not mount the Docker socket and uses local mode; Docker shares the host kernel, so this remains defense in depth rather than a hardened hypervisor boundary. See [the sandbox security model](docs/SANDBOX_SECURITY.md).
- **Misconception Detection Across 9 Categories + `insufficient_evidence` (`services/api/adaptive/misconceptions.py`)**: Diagnoses recurring conceptual errors via counterfactual circuit tests (including rotation angle confusion, statevector amplitude/order errors, and missing oracle interference) while explicitly returning `insufficient_evidence` instead of false positives when diagnostic evidence is absent.
- **Interactive Quantum Visual Lab & 8-Algorithm Library (`services/api/adaptive/algorithms.py`, `QuantumVisualLab.tsx`, `AlgorithmPlayground.tsx`)**: Real `AerSimulator`-backed visualizations (Superposition, Measurement, Bloch sphere, Entanglement, Interference, Gate transforms, Decoherence, Grover, QFT) and a searchable 8-algorithm playground (Bell, Teleportation, Deutsch-Jozsa, Grover, QFT, Shor educational toy demo, VQE, QAOA) with step-by-step state scrubbing.
- **Real Simulator Proxies & Analytics (`frontend/src/app/api/*`, `LearningAnalytics.tsx`, `/v1/instructor/analytics`)**: Wired Next.js API routes directly to FastAPI `/v1/simulate/circuit`, `/v1/sandbox/execute`, `/v1/analyze`, and `/v1/convert`, paired with Recharts learner dashboards and role-gated instructor cohort analytics.
- **Section 11 Experiments 1–4 (`services/api/adaptive/evaluation.py`, `scripts/evaluate_baseline.py`)**: Reproducible synthetic software benchmarks comparing Rule-Based vs BKT vs Static Linear vs Random policies (`+0.1221` simulated mastery gain and `0.000` prerequisite violations), 9-category misconception evaluation (`95.65%` accuracy), simulator-validated challenge generation (`100%` valid / `100%` invalid candidate rejection), and Rule-Based vs BKT predictive calibration comparison (`70.28%` vs `64.17%` accuracy on 720 replay interactions). These are not real learner outcomes or evidence of classroom effectiveness; see [the research evaluation protocol](docs/RESEARCH_EVALUATION.md).

Run Section 11 Experiments from the repository root:

```shell
python -m uv run --locked python scripts/evaluate_baseline.py
```

## Frontend Build & Real Browser E2E Verification

Install frontend dependencies (and Chromium if not already cached locally):

```shell
npm --prefix frontend install
npx --prefix frontend playwright install chromium
```

Run production build, strict TypeScript scopes (`tsconfig.json` and `tsconfig.e2e.json`), and unit tests:

```shell
npm --prefix frontend run typecheck
npm --prefix frontend run typecheck:e2e
npm --prefix frontend run test:unit
npm --prefix frontend run build
```

Run real-browser Chromium Playwright tests against live `next start` + FastAPI `uvicorn` (`QORA_STRICT_AUTH=true`, `QORA_ALLOW_DEMO_LEARNER=true`, isolated `QORA_DB_PATH=data/qora_e2e.db` configured in `frontend/tests/e2e/global-setup.ts`). Build the frontend first; the E2E harness starts and stops its own servers and requires ports 3000 and 8000 to be free:

```shell
npm --prefix frontend run test:e2e
```

Covered end-to-end workflows (`frontend/tests/e2e/workspace.spec.ts`, `frontend/tests/e2e/learning-and-auth.spec.ts`, `frontend/tests/e2e/visual-lab-and-algorithms.spec.ts`):
- **Development Lab (`/development`)**: task starter loading, Gate Palette & drag-and-drop placement, Undo/Redo & `Ctrl+Z`, Monaco Qiskit editing & sandbox sync, Aer metrics/counts/probabilities/statevector simulation, `Noise: ON (1%)` + Hellinger fidelity, backend comparison (`qbraid_local` + graceful unavailability for `pennylane_default.qubit`), OpenQASM 2.0 download/preview, Saved Workspaces persistence/reload, and `Verify & Repair` (preview, `Reject` preservation, `Apply Verified Repair` + simulation, disabled `Apply` on unverified GHZ starter).
- **Adaptive Learning & Auth (`/learning`, `/auth/signup`, `/auth/login`)**: `demo-learner` structured lesson quiz completion & reload persistence, unauthorized `instructor` invite rejection (`403`), real signup/sign-out/login (`Authorization` header forwarding through Next.js API proxies), 3-level progressive hints + gated solution reveal, AST `sandbox_violation` (`422`) rejection, passing code submission persistence, and `401`/`403` learner ownership checks with API cleanup.
- **Simulator-backed Visuals & Algorithms (`/learning`)**: runs all nine interactive visual experiments and all eight algorithm examples against live API simulation routes; checks Bloch coordinates for a known superposition and Bell-state reduced purity; verifies the UI labels these as educational Aer simulations rather than hardware results.

The Playwright project currently runs Chromium only. These E2E checks cover the listed flows against the local Aer simulator; they do not cover every UI state, browser, optional backend SDK, production deployment, or physical quantum hardware.

Optional dependency notes:
- Frontend lint is configured with ESLint and `eslint-config-next`; run `npm --prefix frontend run lint`.
- Cirq and PennyLane are in the default developer dependency group and lockfile. Minimal production/runtime installs can omit them; adapter availability is reported by `/v1/backends`.

## Stage 6: Consent Governance, Anonymized Data Pipeline & Experiments 1–4

See [docs/RESEARCH_EVALUATION.md](docs/RESEARCH_EVALUATION.md) for the complete protocol, schema reference (`qora.research.v1`), statistical formulas, and ethics constraints.

- **Consent & Governance (`services/api/adaptive/storage.py` migration `v5_consent_and_research_telemetry`, `router.py`)**: Separates participant identity/PII from research governance (`participant_governance`) and telemetry (`development_ai_events`). Existing and newly registered learners default to `consent_status='not_requested'`, `evaluation_participation=False`, and `cohort_type='developer_test'`. Owner-gated `GET/PUT /v1/learners/{learner_id}/consent` records explicit consent, refusal, or withdrawal (including `purge_telemetry=true` data removal), while staff-gated `POST /v1/research/participants/{learner_id}/cohort` sets cohort provenance (`synthetic | developer_test | pilot | human_participant`) and retention policy (`standard_90d | course_semester_180d`) without altering consent.
- **Pseudonymized Export & Validated Import (`services/api/research/pipeline.py`, `scripts/research_data.py`, `/v1/research/datasets/*`)**: Uses salted HMAC-SHA256 participant IDs, day-precision UTC event dates, per-export event IDs, consent/retention exclusion, and direct identifier/secret checks before exporting. It also validates checksums, duplicate/inconsistent records, and cohort separation. Pseudonymized exports can still be re-identified from rare behavior patterns or linked datasets; keep them access-controlled. Human-subject collection requires appropriate review and consent.
- **Reproducible Experiments 1–4 (`services/api/research/experiments.py`, `scripts/run_research_experiments.py`, `POST /v1/research/experiments`)**: Evaluates (1) Circuit-Grounded vs. Generic Diagnosis, (2) Execution-Guided vs. One-Shot Repair (separating circuit equivalence from task correctness), (3) Original vs. Standard `transpile(L1)` vs. QORA Execution-Verified Optimization (rejecting behavior-changing rewrites), and (4) Adaptive vs. Static Learning (95% Wilson/Student-$t$ CIs, Welch's $t$, Hedges' $g$, explicit missing-data reporting, and zero causal claims on observational data). Synthetic benchmarks never substitute for missing human-subject logs.
- **Automated Research Data Retention (`services/api/research/retention.py`, migration `v6_automated_research_retention`, `/v1/research/retention/*`)**: Enforces `standard_90d` (90d UTC) and `course_semester_180d` (180d UTC) expirations over research telemetry (`development_ai_events`, `ai_interactions`) while strictly preserving identity/auth (`users`, `learners`, `learning_sessions`), operational learning progress (`attempt_logs`, `concept_mastery`, `lesson_progress`, `workspaces`), consent/withdrawal history, and unknown/invalid policies without deletion. Expired and withdrawn participants are excluded from future exports, per-participant transactions isolate partial failures for safe retries, and `retention_cleanup_logs` records sanitized pseudonym-only audits for `--dry-run` (default) and explicit `--execute` runs (`python scripts/research_data.py retention --dry-run` / `--execute`).

```shell
# Export, validate, import, enforce retention & evaluate consented datasets or synthetic benchmarks
python scripts/research_data.py export --cohort human_participant --output data/export_human.json
python scripts/research_data.py validate --input data/export_human.json
python scripts/research_data.py retention --dry-run
python scripts/research_data.py retention --execute
python scripts/run_research_experiments.py --source synthetic_benchmark --seed 42
```

Implementation references: [AerSimulator documentation](https://qiskit.github.io/qiskit-aer/stubs/qiskit_aer.AerSimulator.html), [FastAPI error handling](https://fastapi.tiangolo.com/tutorial/handling-errors/), and [uv Docker integration](https://docs.astral.sh/uv/guides/integration/docker/).
