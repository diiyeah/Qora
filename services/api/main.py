"""FastAPI application; run with uvicorn services.api.main:app."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
import time
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from packages.schema.api import ErrorInfo, ErrorResponse, SimulationRequest, SimulationResult
from services.api.adaptive.auth import validate_auth_configuration
from services.api.adaptive.router import adaptive_router
from services.api.adaptive.storage import LearnerStorage
from services.api.ai.routes import router as ai_router, verification_router
from services.api.analyze.metrics import analyze_circuit
from services.api.analyze.noise import evaluate_noise_sensitivity
from services.api.convert.qiskit import qasm_to_schema, schema_to_code, schema_to_qiskit
from services.api.convert.python_source import code_to_schema
from services.api.errors import PlatformError
from services.api.research.scheduler import RetentionScheduler
from services.api.sandbox.execute import execute_sandboxed_code
from services.api.simulate import simulate_bell
from services.api.simulate import cirq_adapter, pennylane
from services.api.simulate.runner import simulate_arbitrary_circuit
from packages.schema.models import Circuit

@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    validate_auth_configuration()
    scheduler = RetentionScheduler()
    await scheduler.start()
    try:
        yield
    finally:
        await scheduler.stop()


app = FastAPI(
    title="Qora Quantum API",
    version="0.1.0",
    description="Quantum development, simulation, and Phase 3 adaptive learning API.",
    lifespan=_lifespan,
)
_default_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
]
_env_origins = [
    origin.strip()
    for origin in os.environ.get("QORA_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
_cors_origins = list(dict.fromkeys([*_default_origins, *_env_origins]))
_cors_origin_regex = os.environ.get("QORA_CORS_ORIGIN_REGEX", "").strip() or None

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
router = APIRouter()


@app.exception_handler(PlatformError)
async def platform_error_handler(request: Request, exc: PlatformError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(error=exc.error).model_dump(mode="json"),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    issues = exc.errors()
    backend_error = any("backend" in issue["loc"] for issue in issues)
    error = ErrorInfo(
        type="backend_unavailable" if backend_error else "syntax",
        message="The selected backend is unavailable or invalid." if backend_error else "Invalid request.",
        details={"issues": [
            {"location": list(issue["loc"]), "message": issue["msg"], "type": issue["type"]}
            for issue in issues
        ]},
    )
    return JSONResponse(status_code=422, content=ErrorResponse(error=error).model_dump(mode="json"))

# Backend definitions are combined with runtime availability at request time.
BACKENDS: dict[str, dict[str, Any]] = {
    "aer": {
        "id": "aer",
        "name": "Aer Simulator",
        "max_qubits": 30,
        "supports_statevector": True,
        "supports_noise": True
    },
    "pennylane_default.qubit": {
        "id": "pennylane_default.qubit",
        "name": "PennyLane default.qubit",
        "max_qubits": 20,
        "supports_statevector": True,
        "supports_noise": False,
        "module": "pennylane",
        "install_command": "python -m pip install pennylane",
    },
    "cirq_simulator": {
        "id": "cirq_simulator",
        "name": "Cirq Simulator",
        "max_qubits": 20,
        "supports_statevector": True,
        "supports_noise": True,
        "module": "cirq",
        "install_command": "python -m pip install cirq",
    },
    "qbraid_local": {
        "id": "qbraid_local",
        "name": "Local Aer (qBraid fallback)",
        "max_qubits": 20,
        "supports_statevector": True,
        "supports_noise": True,
        "execution_mode": "local_aer_fallback",
        "cloud_available": False,
    },
    "qbraid_cloud": {
        "id": "qbraid_cloud",
        "name": "qBraid Cloud Device",
        "max_qubits": None,
        "supports_statevector": False,
        "supports_noise": False,
        "execution_mode": "qbraid_cloud",
        "cloud_available": True,
        "module": "qbraid",
        "install_command": "uv sync --locked --extra qbraid",
    },
}

@router.get("/backends", tags=["backends"])
def list_backends(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """List registered backends and whether this API process can run them now."""
    backends: list[dict[str, Any]] = []
    installed_sdks = {
        "cirq": getattr(cirq_adapter, "cirq", None),
        "pennylane": getattr(pennylane, "qml", None),
    }
    for backend in BACKENDS.values():
        result = {key: value for key, value in backend.items() if key not in {"module", "install_command"}}
        module = backend.get("module")
        available = module is None or installed_sdks.get(str(module)) is not None
        if backend["id"] == "qbraid_cloud":
            from services.api.simulate.qbraid_cloud import qbraid_cloud_available

            available, reason = qbraid_cloud_available()
            if available:
                try:
                    _require_qbraid_cloud_admin(authorization)
                except PlatformError:
                    available = False
                    reason = "Cloud QPU execution is available to authenticated admin accounts only."
            result["cloud_available"] = available
            if reason:
                result["unavailable_reason"] = reason
        result["available"] = available
        if not available:
            if "unavailable_reason" not in result:
                result["unavailable_reason"] = f"Optional dependency '{module}' is not installed."
            if backend["id"] != "qbraid_cloud" or "SDK is not installed" in str(result["unavailable_reason"]):
                result["install_command"] = backend["install_command"]
        backends.append(result)
    return {"backends": backends}


def _require_qbraid_cloud_admin(authorization: str | None) -> None:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise PlatformError(
            "syntax",
            "Cloud QPU submissions require an authenticated admin account.",
            status_code=401,
        )
    token = authorization[7:].strip()
    if not token:
        raise PlatformError("syntax", "Cloud QPU submissions require an authenticated admin account.", status_code=401)
    user = LearnerStorage().get_user_from_token(token)
    if user.role != "admin":
        raise PlatformError("syntax", "Cloud QPU submissions require an authenticated admin account.", status_code=403)


@router.get("/tutor/status", tags=["tutor"])
def tutor_provider_status() -> dict[str, str | bool | None]:
    """Report whether an optional external tutor provider is configured."""
    from services.api.tutor.provider import get_llm_provider_status

    return get_llm_provider_status()

@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
    error = ErrorInfo(type="syntax", message=exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(error=error).model_dump(mode="json"),
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    error = ErrorInfo(type="backend_unavailable", message="The service could not complete this request.")
    return JSONResponse(status_code=500, content=ErrorResponse(error=error).model_dump(mode="json"))


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str = "0.1.0"


class ReadinessResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str = "0.1.0"
    database: Literal["sqlite", "postgresql"]
    simulator: Literal["aer"] = "aer"


@router.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    """Check API liveness; this does not probe simulator readiness."""
    return HealthResponse()


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    tags=["health"],
    responses={503: {"model": ErrorResponse}},
)
def readiness() -> ReadinessResponse:
    """Check storage connectivity and Aer simulator readiness for production health probes."""
    storage = LearnerStorage()
    db_backend: Literal["sqlite", "postgresql"] = "postgresql" if storage.database_url is not None else "sqlite"
    try:
        with storage._connect() as conn:
            conn.execute("SELECT 1")
    except Exception as exc:
        raise PlatformError(
            "backend_unavailable",
            f"Database readiness check failed ({db_backend}): {exc}",
            status_code=503,
        ) from exc

    try:
        simulate_bell(shots=16, seed=1)
    except Exception as exc:
        raise PlatformError(
            "backend_unavailable",
            f"Simulator readiness check failed: {exc}",
            status_code=503,
        ) from exc

    return ReadinessResponse(database=db_backend)


@router.post(
    "/simulate", response_model=SimulationResult | dict[str, Any], tags=["simulation"],
    responses={
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def simulate(
    request: SimulationRequest,
    authorization: str | None = Header(default=None),
) -> SimulationResult | dict[str, Any]:
    """Run a supplied circuit; default to the Bell demo for older clients."""
    if request.circuit is None:
        if request.backend != "aer":
            raise PlatformError("backend_unavailable", "The Bell demo supports only the Aer backend.", status_code=422)
        return simulate_bell(shots=request.shots, seed=request.seed)
    if request.backend == "qbraid_cloud":
        _require_qbraid_cloud_admin(authorization)
    return simulate_arbitrary_circuit(
        request.circuit,
        backend=request.backend,
        shots=request.shots,
        noise=request.noise,
        seed=request.seed,
        include_per_gate_states=request.include_per_gate_states,
        confirm_cloud_submission=request.confirm_cloud_submission,
    )


class CircuitSimulationRequest(BaseModel):
    circuit: Circuit
    backend: str = "aer"
    shots: int = 1024
    noise: dict[str, Any] | None = None
    seed: int | None = None
    include_per_gate_states: bool = True
    confirm_cloud_submission: bool = False


def _maybe_log_dev_telemetry(
    authorization: str | None,
    *,
    event_type: str,
    circuit: Circuit | None = None,
    backend: str | None = None,
    execution_outcome: str = "success",
    runtime_ms: float | None = None,
) -> None:
    """Persist structured development telemetry only for Bearer-authenticated callers."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return
    token = authorization[7:].strip()
    if not token:
        return
    try:
        storage = LearnerStorage()
        user = storage.get_user_from_token(token)
        metrics = analyze_circuit(circuit)["metrics"] if circuit is not None else {}
        storage.log_development_ai_event(
            learner_id=user.learner_id,
            event_type=event_type,
            task_id=circuit.metadata.task_id if circuit is not None else None,
            gate_count_before=int(metrics["total_gates"]) if "total_gates" in metrics else None,
            depth_before=int(metrics["depth"]) if "depth" in metrics else None,
            cnot_count_before=int(metrics["cnot_count"]) if "cnot_count" in metrics else None,
            execution_outcome=execution_outcome,
            backend=backend,
            runtime_ms=runtime_ms,
            provider=backend or "aer",
        )
    except Exception:
        # Telemetry must never interfere with core simulation or error contracts.
        return


@router.post(
    "/simulate/circuit",
    tags=["simulation"],
    responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def simulate_circuit(
    request: CircuitSimulationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Run an arbitrary validated Circuit on the selected quantum simulator with Bloch evolution."""
    started = time.perf_counter()
    try:
        if request.backend == "qbraid_cloud":
            _require_qbraid_cloud_admin(authorization)
        out = simulate_arbitrary_circuit(
            request.circuit,
            backend=request.backend,
            shots=request.shots,
            noise=request.noise,
            seed=request.seed,
            include_per_gate_states=request.include_per_gate_states,
            confirm_cloud_submission=request.confirm_cloud_submission,
        )
        _maybe_log_dev_telemetry(
            authorization,
            event_type="simulation",
            circuit=request.circuit,
            backend=request.backend,
            execution_outcome="success",
            runtime_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )
        return out
    except PlatformError as exc:
        outcome = "timeout" if exc.error.type == "timeout" else "error"
        _maybe_log_dev_telemetry(
            authorization,
            event_type="simulation",
            circuit=request.circuit,
            backend=request.backend,
            execution_outcome=outcome,
            runtime_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )
        raise


class SandboxExecuteRequest(BaseModel):
    code: str
    framework: str = "qiskit"
    shots: int = 1024
    backend: str = "aer"


@router.post("/sandbox/execute", tags=["sandbox"])
def sandbox_execute(
    request: SandboxExecuteRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Execute Qiskit code in the isolated sandbox and simulate the resulting circuit."""
    started = time.perf_counter()
    try:
        raw = execute_sandboxed_code(request.code)
        gates_raw = raw.get("gates", [])
        normalized_gates = [
            {
                "name": str(g["name"]).lower(),
                "qubits": list(g["qubits"]),
                "params": [float(p) for p in g.get("params", [])],
                "layer": int(g.get("layer", idx)),
            }
            for idx, g in enumerate(gates_raw)
        ]
        circuit = Circuit.model_validate(
            {
                "num_qubits": raw["num_qubits"],
                "num_clbits": raw["num_clbits"],
                "gates": normalized_gates,
                "measurements": raw.get("measurements", []),
                "metadata": {"framework": request.framework, "task_id": None},
            }
        )
        sim_results = simulate_arbitrary_circuit(
            circuit,
            backend=request.backend,
            shots=request.shots,
            include_per_gate_states=True,
        )
        _maybe_log_dev_telemetry(
            authorization,
            event_type="sandbox_execution",
            circuit=circuit,
            backend=request.backend,
            execution_outcome="success",
            runtime_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )
        return {"circuit": circuit.model_dump(mode="json"), "results": sim_results}
    except PlatformError as exc:
        outcome = (
            "sandbox_violation"
            if exc.error.type == "sandbox_violation"
            else ("timeout" if exc.error.type == "timeout" else "error")
        )
        _maybe_log_dev_telemetry(
            authorization,
            event_type="sandbox_execution",
            circuit=None,
            backend=request.backend,
            execution_outcome=outcome,
            runtime_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )
        raise


class AnalyzeRequest(BaseModel):
    circuit: Circuit
    ideal_counts: dict[str, int] | None = None
    noisy_counts: dict[str, int] | None = None
    shots: int = 1024


@router.post("/analyze", tags=["analysis"])
def analyze(request: AnalyzeRequest) -> dict[str, Any]:
    """Analyze a circuit and return its metrics and optional Hellinger noise sensitivity."""
    result = analyze_circuit(request.circuit)
    if request.ideal_counts is not None and request.noisy_counts is not None:
        result["noise_sensitivity"] = evaluate_noise_sensitivity(
            request.ideal_counts, request.noisy_counts, request.shots
        )
    return result


class ConvertRequest(BaseModel):
    circuit: Circuit | None = None
    code: str | None = None
    qasm: str | None = None
    target_format: str


@router.post("/convert", tags=["conversion"])
def convert(request: ConvertRequest) -> dict[str, Any]:
    """Convert between Circuit schema, OpenQASM 2.0, and Qiskit Python code."""
    fmt = request.target_format.lower()
    if fmt == "qasm":
        if request.circuit is None and request.code:
            raw = code_to_schema(request.code)
            circuit = Circuit.model_validate(
                {
                    "num_qubits": raw["num_qubits"],
                    "num_clbits": raw["num_clbits"],
                    "gates": [
                        {
                            "name": str(g["name"]).lower(),
                            "qubits": list(g["qubits"]),
                            "params": [float(p) for p in g.get("params", [])],
                            "layer": int(g.get("layer", idx)),
                        }
                        for idx, g in enumerate(raw.get("gates", []))
                    ],
                    "measurements": raw.get("measurements", []),
                    "metadata": {"framework": "qiskit", "task_id": None},
                }
            )
        elif request.circuit is not None:
            circuit = request.circuit
        else:
            raise HTTPException(status_code=400, detail="circuit or code is required for QASM export")
        qc = schema_to_qiskit(circuit)
        from qiskit import qasm2

        return {"converted": qasm2.dumps(qc)}

    if fmt == "code":
        if request.circuit is None:
            raise HTTPException(status_code=400, detail="circuit is required for code export")
        return {"converted": schema_to_code(request.circuit)}

    if fmt == "schema":
        if request.qasm:
            return {"converted": qasm_to_schema(request.qasm).model_dump(mode="json")}
        if request.code:
            raw = code_to_schema(request.code)
            return {"converted": raw}
        raise HTTPException(status_code=400, detail="qasm or code is required for schema export")

    raise HTTPException(status_code=400, detail=f"Unsupported target_format '{request.target_format}'")


router.include_router(adaptive_router)
router.include_router(ai_router, prefix="/ai")
router.include_router(verification_router)

app.include_router(router, prefix="/v1")
app.include_router(router, prefix="/api", include_in_schema=False)
app.include_router(router, include_in_schema=False)

