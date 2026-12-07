# Qora

Backend and Next.js frontend for the **AI-Powered Quantum Computing Development, Optimization and Adaptive Learning Platform**. The repository now includes circuit simulation, conversion, analysis, sandboxed execution, adaptive learning, and research tooling.

## Week 1 milestone

- Python 3.11+ package with locked dependencies, FastAPI, Pydantic v2, Qiskit, and Qiskit Aer.
- Shared circuit contract and checked-in JSON Schema for frontend consumers.
- Versioned health and simulation endpoints, with the originally requested unversioned aliases.
- Hardcoded Bell-circuit simulation with shot counts, seed support, and qubit 0 on the left.
- Structured API errors and a Python simulation function usable without HTTP.
- Docker/Compose runtime and GitHub Actions checks on pushes and pull requests.
- Tests covering schema validation, Bell counts, asymmetric X-flips, reproducibility, failure handling, and OpenAPI response contracts; strict mypy checks.

Validation: 64 tests and strict mypy pass locally on Windows/Python 3.13. GitHub Actions verifies Python 3.11 and 3.13, plus Docker build/start and live HTTP checks.

Week 1 accepts **only the fixed Bell circuit** at `/simulate`. Arbitrary circuit input, probabilities, statevectors, and fixtures are Week 2 work. No AI/LLM, learner models, or dashboards are implemented.

## Repository layout

```text
services/api/
  main.py                 FastAPI application
  errors.py               Structured engine errors
  simulate/               Importable Aer engine
  convert/                Reserved for Weeks 2/4
  sandbox/                Reserved for Week 3
  analyze/                Reserved for Week 5
packages/schema/
  models.py               Circuit models and validation
  api.py                  Week 1 request/result/error models
  circuit.schema.json     Exported circuit contract
data/fixtures/            Reserved for Week 2 fixtures
tests/                    pytest suite
scripts/smoke_api.py       Checks a running API
docker-compose.yml        API container configuration
.github/workflows/        Backend CI
```

## Run locally

Install Python 3.11 or newer. From the repository root:

```shell
python -m pip install --user uv==0.12.22
python -m uv sync --locked
python -m uv run --locked uvicorn services.api.main:app --reload --host 127.0.0.1 --port 8000
```

`uv` creates `.venv` and installs the versions from `uv.lock`, including Qiskit/Aer and development tools. The lock includes separate dependency resolutions where Python 3.11 needs older compatible releases. There are no cloud credentials or environment variables required for Week 1.

- [Interactive API documentation](http://127.0.0.1:8000/docs)
- [Alternative API reference](http://127.0.0.1:8000/redoc)
- [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)

## Run with Docker

Install Docker with the Compose v2 plugin and start the Docker engine:

```shell
docker compose up --build --detach --wait
docker compose logs --follow api
```

The container uses Python 3.13, installs locked runtime dependencies, runs as a non-root user, and checks `/v1/health`. It exposes the API at `http://127.0.0.1:8000`. Set `API_PORT` to change the host port. Stop it with `docker compose down`. It does not build or copy `apps/web`.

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

`GET /v1/backends` reports runtime availability. Aer is included by default. To enable the optional adapters, install `cirq` or `pennylane` in the same Python environment as the API (`python -m pip install cirq` or `python -m pip install pennylane`). Unavailable adapters include an install command in the response and are disabled in the development lab. `qbraid_local` currently means local Aer fallback only; it does not submit jobs to qBraid cloud.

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
- **Defense-in-Depth Sandbox (`services/api/sandbox/execute.py`, `docker-compose.yml`)**: Enforces Python AST allowlisting (approved `qiskit`/`math`/`cmath`/`numpy` imports, allowlisted callables, attribute/dunder blocking, pre-execution qubit/operation/exponent checks) inside an isolated `-I` subprocess with stripped secret environment variables, output caps, and process-tree termination. Linux adds POSIX CPU, memory, file-size, and file-count limits; Docker adds container caps. Windows now applies CPU-time and memory caps through a Job Object, and fails closed if it cannot assign those limits. This is defense in depth, not a hardened boundary against every attack; prefer the constrained Docker deployment for untrusted code.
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

Run real-browser Chromium Playwright tests against live `next start` + FastAPI `uvicorn` (`QORA_STRICT_AUTH=true`, `QORA_ALLOW_DEMO_LEARNER=true`, isolated `QORA_DB_PATH=data/qora_e2e.db` configured in `frontend/playwright.config.ts`):

```shell
npm --prefix frontend run test:e2e
```

Covered end-to-end workflows (`frontend/tests/e2e/workspace.spec.ts`, `frontend/tests/e2e/learning-and-auth.spec.ts`, `frontend/tests/e2e/visual-lab-and-algorithms.spec.ts`):
- **Development Lab (`/development`)**: task starter loading, Gate Palette & drag-and-drop placement, Undo/Redo & `Ctrl+Z`, Monaco Qiskit editing & sandbox sync, Aer metrics/counts/probabilities/statevector simulation, `Noise: ON (1%)` + Hellinger fidelity, backend comparison (`qbraid_local` + graceful unavailability for `pennylane_default.qubit`), OpenQASM 2.0 download/preview, Saved Workspaces persistence/reload, and `Verify & Repair` (preview, `Reject` preservation, `Apply Verified Repair` + simulation, disabled `Apply` on unverified GHZ starter).
- **Adaptive Learning & Auth (`/learning`, `/auth/signup`, `/auth/login`)**: `demo-learner` structured lesson quiz completion & reload persistence, unauthorized `instructor` invite rejection (`403`), real signup/sign-out/login (`Authorization` header forwarding through Next.js API proxies), 3-level progressive hints + gated solution reveal, AST `sandbox_violation` (`422`) rejection, passing code submission persistence, and `401`/`403` learner ownership checks with API cleanup.
- **Simulator-backed Visuals & Algorithms (`/learning`)**: runs all nine interactive visual experiments and all eight algorithm examples against live API simulation routes; checks Bloch coordinates for a known superposition and Bell-state reduced purity; verifies the UI labels these as educational Aer simulations rather than hardware results.

The Playwright project currently runs Chromium only. These E2E checks cover the listed flows against the local Aer simulator; they do not cover every UI state, browser, optional backend SDK, production deployment, or physical quantum hardware.

Optional dependency notes:
- `eslint` / `.eslintrc` are not installed in `frontend/`, so `npm --prefix frontend run lint` is interactive/unconfigured rather than enforced here (`npm run build` validates strict TypeScript types across all app routes and components).
- `cirq` and `pennylane` remain optional backend dependencies not bundled in `pyproject.toml`/`uv.lock`; adapter parity is verified with deterministic fake-SDK tests and graceful live unavailability handling (`pennylane_default.qubit` comparison in Playwright).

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
