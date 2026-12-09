# Qora Frontend

The frontend is a Next.js 15 application for the quantum development lab and adaptive learning experience. It uses the FastAPI backend for simulation, analysis, code execution, authentication, lessons, workspaces, tutoring, and research features.

## Development setup

From the repository root, install and start the Python API:

```shell
uv sync --locked
uv run --locked uvicorn services.api.main:app --reload --host 127.0.0.1 --port 8000
```

In another terminal, install the locked JavaScript dependencies and start Next.js:

```shell
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [http://localhost:3000](http://localhost:3000). The frontend uses `QORA_API_URL=http://127.0.0.1:8000` by default; set `QORA_API_URL` when the API runs elsewhere.

## Current features

- **Development Lab**: drag-and-drop circuit builder, 16-gate shared schema, code editor, simulator results, noise controls, backend comparison, OpenQASM export, saved workspaces, and verified repair preview.
- **Adaptive Learning**: structured lessons, quizzes, challenges, progressive hints, learner progress, and analytics.
- **Algorithm and visualization demos**: nine simulator-backed visual experiments and eight educational algorithm examples. These run against local simulation; they do not submit jobs to quantum hardware.
- **Authentication and tutoring**: login/signup, authenticated API proxies, deterministic tutor responses, and optional external LLM phrasing when configured.
- **Research views**: consent-aware, pseudonymized exports and experiment tools are provided by the backend; exports can still carry re-identification risk.

Next.js route handlers forward requests to FastAPI. They are API proxies, not static mock implementations. The API reports optional backends as unavailable when their SDK is missing from the runtime environment.

## Checks

```shell
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run typecheck:e2e
npm --prefix frontend run test:unit
npm --prefix frontend run build
```

ESLint uses `eslint-config-next` through `frontend/.eslintrc.json`. Browser tests use Chromium and a production build. Build first, then run:

```shell
npm --prefix frontend run test:e2e
```

The E2E setup starts its own FastAPI and Next.js processes and stops them after the run. Keep ports 3000 and 8000 free. The current suite covers its listed workflows; it does not establish behavior for every browser, backend SDK, deployment, or hardware device. See the repository [README](../README.md) for the test coverage list and known limits.
