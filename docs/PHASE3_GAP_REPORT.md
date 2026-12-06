# QORA Phase 3 Audit & Feature Gap Report

## 1. Existing Repository Audit

### Contracts (`packages/schema/`)
- `models.py` & `circuit.schema.json`: Strict Pydantic v2 `Circuit` schema supporting 16 gates (`h, x, y, z, s, sdg, t, tdg, rx, ry, rz, p, cx, cz, swap, ccx`), validated arity/parameters, and post-gate measurements (`extra="forbid"`).
- `api.py`: Structured `ErrorResponse` envelope and Week 1 Bell-only `SimulationRequest`/`SimulationResult`.
- `adaptive.py`: Phase 3 models for 9 concepts, tasks, auth, mastery traces, misconceptions, challenge generation/validation, analytics, and Experiments 1–4.

### Backend (`services/api/`)
- `main.py`: FastAPI `/v1/*` routes + unversioned aliases (`/health`, `/simulate`, `/backends`, `/analyze`, `/convert`, and `adaptive_router`).
  - `POST /v1/simulate` is locked to the Week 1 Bell-only contract; `BackendAdapter` implementations (`cirq_adapter.py`, `pennylane.py`, `qbraid_adapter.py`) are not yet exposed over HTTP.
  - `POST /v1/convert` only supports `target_format == "qasm"`; `"code"` and `"schema"` are unimplemented.
  - `analyze/noise.py` (`hellinger_fidelity`, `evaluate_noise_sensitivity`) is not yet exposed over HTTP.
  - `sandbox/execute.py` works via isolated subprocess execution (`sys.executable`) but lacked an HTTP route in `main.py`.
- `adaptive/`: SQLite persistence (`v1`, `v2` migrations), PBKDF2 + HS256 auth, 9-concept curriculum, rule-based + BKT mastery, 8 counterfactual misconception detectors, challenge generation + `AerSimulator` validator, circuit/code/MCQ grading, and baseline evaluation scripts.

### Frontend (`frontend/src/`)
- `app/api/simulate`, `analyze`, `convert`, `execute-code`, `backends`: Currently mock Next.js route handlers returning static Bell outputs rather than proxying to FastAPI.
- `app/development/page.tsx`: Interactive `CircuitBuilder`, Monaco `CodeEditor`, `ResultsPanel` (`BlochSphere`, `Charts`, `MetricsPanel`), and static Copilot placeholders.
- `app/learning/page.tsx` & `components/LearningAnalytics.tsx`: Adaptive learning dashboard, Recharts analytics, challenge generator, and Experiments runner.
- `app/auth/login` & `signup`: Connected to FastAPI `/v1/auth/*`.

---

## 2. Feature Gap Analysis (Feature Groups A–J)

| Group | Feature | Existing Coverage | Remaining Gap to Implement |
|---|---|---|---|
| **A1** | Structured Quantum Lessons | 9 concepts + 19 tasks in `curriculum.py` | Structured 6-stage lesson content (`Explanation -> Math -> Viz -> Circuit -> Quiz -> Practice`), `lesson_progress` SQLite table, lesson APIs, and interactive lesson player |
| **A2** | Interactive Visualizations | `BlochSphere.tsx` + `Charts.tsx` in Dev Lab (mock data) | Real backend per-gate Bloch calculation (`partial_trace`), Aer noise decoherence curves, and interactive modules for Superposition, Measurement, Bloch, Entanglement, Interference, Gates, Decoherence, Grover, QFT |
| **A3** | Step-by-Step Algorithm Playground | Static Bell & 2-qubit Deutsch tasks | Stepwise statevector/probability evolution endpoint + interactive step-by-step playground for Bell, Teleportation, Grover, QFT, Deutsch-Jozsa, VQE |
| **B1–B2** | Target-State & Hidden-Test Evaluation | Single-input `Statevector` + TVD + gate/CNOT checks | Multi-test-case visible + hidden test evaluation across initial states, `max_depth` & timeout enforcement, **server-side secret isolation** (removing `reference_circuit` / `correct_option_index` from client generation responses) |
| **B3–B4** | Progressive Hints & Adaptive Difficulty | 2 hints per task, client hint count, mastery-based difficulty | 3-level progressive hints + gated solution endpoint, server-side hint logging, time-taken factor in adaptive difficulty & mastery |
| **C1–C3** | Deterministic AI Quantum Tutor | Static Copilot UI cards, inline LLM call in `challenges.py` | Unified `services/api/tutor/` module (`Circuit-Aware Tutor`, `Step-by-Step Circuit Explainer` using simulator data, and offline-safe `LLMProvider` abstraction) |
| **D** | Misconception Detection | 8 counterfactual + distractor detectors | Add gate/parameter (`#4`), statevector interpretation (`#8`), algorithm (`#9`), and **explicit `insufficient_evidence` uncertain state** so not every wrong answer triggers a false misconception |
| **E1–E3** | Mastery, BKT & Recommendations | Rule-based + BKT shadow estimate + task recommender | Time-taken input in mastery, modular Rule vs BKT experiment (`Exp 4` calibration), and recommendations across lessons, challenges, revisions, algorithm demos, and hints |
| **F** | Quantum Algorithm Library | None | Searchable 8-algorithm library (Bell, Teleportation, Deutsch-Jozsa, Grover, QFT, Shor demo, VQE, QAOA) with math, code, circuit, simulation, step-by-step trace, and hardware disclaimers |
| **G** | Learner & Instructor Analytics | Learner Recharts dashboard | Add lesson completion stats + role/privacy-aware **Instructor Cohort Analytics** (`/v1/instructor/analytics`) |
| **H–I** | DB & API Integration | SQLite `v1`/`v2` migrations + adaptive router | `v3` migration (`lesson_progress`, `hint_usage_logs`, `hidden_tests`), wire Phase 1/2 real endpoints (`/simulate/circuit`, `/convert`, `/analyze`, `/sandbox/execute`) and remove Next.js API mocks |
| **J** | Research Experiments & Testing | Experiments 1–4 baseline | Align Exp 1–4 strictly to Section 11 (pre/post/time-to-mastery, uncertain-case misconception F1, difficulty appropriateness, Rule vs BKT calibration) + `pytest` + frontend `node --test` unit tests |
