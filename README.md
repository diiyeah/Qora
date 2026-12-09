# QORA — AI-Powered Quantum Computing Development, Optimization & Adaptive Learning Platform

QORA is a full-stack quantum computing development environment and adaptive learning platform. It combines a visual circuit builder, a Monaco-based Qiskit code editor, multi-backend quantum simulation, an AST- and process/container-isolated Python sandbox, a simulator-grounded AI tutor with verified circuit repair, and a mastery-driven adaptive learning engine.

---

## System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend — Next.js 15 (TypeScript / React)"]
        UI_DEV["Development Lab<br/>(Circuit Builder, Monaco Editor, Bloch/Metrics)"]
        UI_LEARN["Adaptive Learning Hub<br/>(Lessons, Challenges, Hints, Progress)"]
        UI_VIS["Visual Lab & Algorithm Playground<br/>(8 Interactive Demos)"]
        UI_AUTH["Auth & Workspaces<br/>(JWT Session, Saved Circuits)"]
        PROXY["Next.js API Proxy Routes<br/>(/api/simulate, /api/execute-code, /api/adaptive/*)"]
    end

    subgraph Backend["Backend — FastAPI (Python 3.11+)"]
        API["FastAPI Router & Auth/Ownership<br/>(JWT, Role Checks, Rate Limiting)"]
        SIM["Simulation Runner<br/>(Qiskit Aer, Cirq, PennyLane, qBraid)"]
        SBX["Code Sandbox<br/>(AST Allowlist + OS Limits / Docker)"]
        TUTOR["AI Tutor & Verified Repair<br/>(Deterministic Grounded + Optional LLM)"]
        ADAPT["Adaptive Engine<br/>(Rule-Based + BKT Mastery)"]
        RES["Research Pipeline<br/>(Experiments 1–4 & Dataset Validator)"]
    end

    subgraph Data["Persistence & Execution"]
        DB[("SQLite / PostgreSQL<br/>(Learners, Attempts, Mastery, Workspaces)")]
        DOCKER["Ephemeral Docker Sandbox<br/>(--network=none, --read-only)"]
        DATASETS["5 Synthetic Research Datasets<br/>(600 Records)"]
    end

    UI_DEV & UI_LEARN & UI_VIS & UI_AUTH --> PROXY
    PROXY -->|"Forwards Authorization & JSON"| API
    API --> SIM
    API --> SBX
    API --> TUTOR
    API --> ADAPT
    API --> RES
    SBX -->|"QORA_SANDBOX_MODE=docker"| DOCKER
    ADAPT & API --> DB
    RES --> DATASETS
```

---

## Implementation & Verification Flow

```mermaid
flowchart LR
    A["User Circuit / Qiskit Code"] --> B["AST Allowlist & Schema Validation"]
    B -->|"Valid"| C["Isolated Execution<br/>(Subprocess / Docker)"]
    C --> D["Qiskit Aer / Cirq / PennyLane"]
    D --> E["Statevector, Counts & Metrics"]
    E --> F["Verified Repair & Diagnosis"]
    F -->|"Passes Semantic + Task Checks"| G["Apply Repair / Update Mastery"]
```

---

## Key Features

### 1. Quantum Development Lab (`/development`)
- **Visual Circuit Builder**: Drag-and-drop gate palette (`h`, `x`, `y`, `z`, `s`, `sdg`, `t`, `tdg`, `rx`, `ry`, `rz`, `p`, `cx`, `cz`, `swap`, `ccx`, `measure`) with undo/redo history.
- **Monaco Code Editor**: Bidirectional sync between visual circuits and Qiskit Python code, plus OpenQASM 2.0 export.
- **Multi-Backend Simulation & Comparison**:
  - **Qiskit Aer (`aer_simulator`)**: Primary verified backend with statevector, shot counts, per-gate Bloch vectors, and depolarizing noise.
  - **PennyLane (`pennylane_default.qubit`)**: Optional SDK supporting `default.qubit` and `default.mixed` depolarizing noise channels.
  - **Cirq (`cirq_simulator`)**: Optional SDK for circuit conversion and simulation.
  - **qBraid (`qbraid_local` / Cloud)**: Local Aer fallback and configurable cloud job submission (`services/api/simulate/qbraid_cloud.py`).
- **Results & Visualization**: Measurement histograms, statevector amplitudes, circuit depth/CNOT metrics, Hellinger fidelity, and Total Variation Distance (TVD).

### 2. Simulator-Grounded AI Tutor & Verified Repair
- **Circuit-Aware Explanations**: Grounded in live simulator statevectors, probabilities, and circuit metrics.
- **Verified Repair & Optimization**: Proposes circuit repairs/optimizations with before/after metrics, semantic equivalence checks, and task-specific grading. Unverified proposals cannot be auto-applied.
- **Deterministic Fallback**: Operates deterministically when external LLM providers are unavailable, rate-limited, or unconfigured.

### 3. Adaptive Learning & Mastery (`/learning`)
- **Structured Lessons & Interactive Challenges**: Curated quantum computing curriculum with progressive hints and solution reveals.
- **Mastery Tracking**: Combines transparent rule-based adaptation with Bayesian Knowledge Tracing (BKT).
- **Authentication & Ownership**: JWT-based learner/instructor/researcher roles, invite-code registration, and strict resource ownership enforcement.

### 4. Sandboxed Code Execution (`services/api/sandbox/execute.py`)
- **Defense-in-Depth**: Static AST allowlisting, environment secret stripping, wall-clock timeouts, and temp-directory cleanup.
- **OS Isolation**: Windows Job Objects (`ActiveProcessLimit`, `KILL_ON_JOB_CLOSE`) and POSIX `rlimit` CPU/memory caps.
- **Container Mode**: Optional `QORA_SANDBOX_MODE=docker` runs code in ephemeral `--network=none --read-only --cap-drop=ALL` containers.
- See [SANDBOX_SECURITY.md](docs/SANDBOX_SECURITY.md) for the threat model and residual risks.

### 5. Research Pipeline & Synthetic Datasets
- **5 Synthetic Datasets (600 records)**: Quantum circuits, circuit errors, optimization benchmarks, misconceptions, and learning assessments.
- **Leakage-Free Evaluation**: Experiment 1 independently predicts fault categories from circuit structure and execution evidence without ground-truth label leakage.
- **Honest Scope**: All 600 records are synthetic benchmarks; they validate algorithmic behavior and do **not** replace IRB-approved human-participant educational studies.

---

## Project Structure

```text
Qora/
├── .github/workflows/
│   ├── backend.yml          # Python 3.11 & 3.13 CI + Docker E2E
│   └── frontend.yml         # ESLint, TypeScript, Unit Tests, Build & Playwright E2E
├── datasets/                # 5 synthetic research datasets (600 records)
├── docs/
│   ├── FINAL_TECHNICAL_AUDIT.md
│   ├── QORA_FINAL_COMPLETION_REPORT.md
│   ├── RESEARCH_EVALUATION.md
│   └── SANDBOX_SECURITY.md
├── frontend/                # Next.js 15 + TypeScript + Tailwind + Playwright
│   ├── src/app/             # Pages & API proxy routes
│   ├── src/components/      # CircuitCanvas, CodeEditor, ResultsPanel, Tutor, etc.
│   └── tests/               # Unit tests & Playwright E2E specs
├── packages/                # Shared schemas & schema export check
├── scripts/                 # Auth bootstrap, retention worker, API smoke tests
├── services/api/            # FastAPI app, adaptive engine, sandbox, simulators, research
└── tests/                   # Backend pytest suite (unit, security, API, research)
```

---

## Quick Start

### Prerequisites
- Python `3.11+` and [`uv`](https://docs.astral.sh/uv/)
- Node.js `20+` / `22` and `npm`

### 1. Backend Setup
```bash
uv sync --locked
uv run uvicorn services.api.main:app --host 127.0.0.1 --port 8000
```
API docs: `http://127.0.0.1:8000/docs`

### 2. Frontend Setup
```bash
cd frontend
npm ci
npm run build
npm run start -- -H 127.0.0.1 -p 3000
```
Web app: `http://127.0.0.1:3000`

### 3. Docker Compose
```bash
docker compose up --build --detach --wait
```

---

## Testing & Verification

### Backend
```bash
uv run mypy
uv run mypy --platform linux
uv run python -m packages.schema.export --check
uv run pytest
```

### Frontend
```bash
cd frontend
npm run lint
npm run typecheck
npm run typecheck:e2e
npm run test:unit
npm run build
npm run test:e2e
```
