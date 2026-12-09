# QORA — Final Technical Audit

**Branch:** `feature/member-a`  
**Baseline Commit:** `0f22db3` (`Stabilize Playwright E2E and configure Next.js ESLint`)  
**Date:** 2026-12-08

## 1. Existing Functionality
- **Backend (`services/api/`)**: FastAPI application with Qiskit Aer primary simulation, Cirq / PennyLane / qBraid adapters, AST-validated Python sandbox (`services/api/sandbox/execute.py`), circuit converter/analyzer, adaptive learning & BKT mastery engine, SQLite or opt-in PostgreSQL persistence, JWT authentication & role/ownership enforcement, and 5 synthetic research datasets (600 total records) with dataset validation and experiment runners. Retention runs in the separate Compose worker (`scripts/retention_worker.py`); the API's in-process scheduler is disabled by default.
- **Frontend (`frontend/`)**: Next.js 15 + TypeScript + Tailwind CSS application with Development Lab (Circuit Builder, Monaco Code Editor, Results/Bloch/Metrics, Verified Repair), Learning Hub (Lessons, Challenges, Hints, AI Tutor), Visual Lab, Algorithm Playground, and Auth/Workspaces.
- **CI & Tooling**: GitHub Actions `Backend CI` (Python 3.11, Python 3.13, Docker E2E), ESLint (`next/core-web-vitals`, `next/typescript`), `tsc --noEmit`, `tsc --noEmit -p tsconfig.e2e.json`, `node --test`, and Playwright E2E (6/6 passing across 3 consecutive runs).

## 2. Verified Implementation Gaps
1. **Research Validity (`services/api/research/experiments.py`)**:
   - Experiment 1 (Diagnosis) needs strict verification that ground-truth `expected_diagnosis` / labels never leak into predictions, plus separate Generic Baseline, Circuit-Grounded, and Ablation (without execution evidence) conditions, Wilson CIs, confusion matrix, and lineage-grouped splits.
   - Experiment 2 (Repair) and Experiment 3 (Optimization) need independent task-correctness and recomputed metric verification.
   - Experiment 4 (Adaptive Learning) must clearly separate synthetic simulations from human-participant evaluation.
2. **Dataset Validation (`services/api/research/dataset_validator.py`)**:
   - Needs deeper independent execution-based validation (recomputing probabilities, depth, gate counts, CNOT counts, behavioral fault verification, semantic equivalence, and leakage/near-duplicate checks) while preserving all 600 records.
3. **Frontend Auth Proxy Regression Coverage**:
   - Simulation and sandbox routes currently forward incoming `Authorization` headers and preserve backend status and structured response bodies. Add focused proxy tests for authenticated and unauthenticated requests, backend errors, and token non-disclosure so these guarantees stay covered.
4. **Security and Backend Parity**:
   - `docs/SANDBOX_SECURITY.md` documents the current sandbox boundary. Remaining work includes broader adversarial/resource-limit testing and parity checks across Cirq, PennyLane, and the qBraid local fallback.

## 3. Existing Test Coverage
- **Backend**: 113 `pytest` tests passing (`0` failed, `0` skipped), `mypy` (Windows & Linux) passing on 78 source files, `packages.schema.export --check` passing.
- **Frontend**: `next lint` (0 errors/warnings), `tsc --noEmit`, `tsc --noEmit -p tsconfig.e2e.json`, 8/8 unit tests, `next build`, and 6/6 Playwright E2E tests (3 consecutive passes).

## 4. Known Technical Limitations
- Synthetic datasets (600 records) are not human-validated educational studies.
- SQLite remains the local default. The opt-in PostgreSQL adapter is enabled by `QORA_DATABASE_URL`; migration of existing SQLite records is not automatic.
- Local sandbox mode uses Python AST + OS process limits. An optional ephemeral Docker mode adds container resource limits and network isolation; the supplied Compose API does not mount the Docker socket and therefore still uses local mode. Docker shares the host kernel; gVisor is optional and Firecracker/dedicated sandbox workers are not implemented.
- Synthetic datasets (600 records) do not replace an approved human-participant study, validated misconception labels, or classroom learning-outcome evidence; see [classroom pilot readiness](docs/CLASSROOM_PILOT_READINESS.md).
- qBraid cloud submission is explicit and device-configured; the synchronous request waits for a result and does not persist/reconnect timed-out jobs. Choose the target carefully because remote jobs can use account credits.

## 5. Proposed Changes & Dependencies
1. **Research & Dataset Validation** (`services/api/research/experiments.py`, `dataset_validator.py`, tests) — independent of frontend, highest priority.
2. **Frontend Auth Proxy Tests** (`frontend/src/app/api/**/route.ts`, tests) -- verify authenticated and unauthenticated forwarding, error preservation, and token non-disclosure.
3. **AI Tutor, Backend Parity & Sandbox Hardening** (`services/api/sandbox/execute.py`, `docs/SANDBOX_SECURITY.md`, parity tests).
4. **Frontend CI** (`.github/workflows/frontend.yml`) is implemented; broaden browser/platform coverage and keep its results aligned with local setup docs.
5. **Documentation & Final Regression** (`README.md`, `docs/RESEARCH_EVALUATION.md`, `datasets/README.md`, `docs/QORA_FINAL_COMPLETION_REPORT.md`).
