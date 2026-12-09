from __future__ import annotations

import sys
from types import ModuleType

import pytest

from packages.schema.models import Circuit
from services.api.errors import PlatformError
from services.api.main import list_backends
from services.api.simulate.qbraid_cloud import QBraidCloudAdapter
from services.api.simulate import runner
from services.api.simulate.runner import simulate_arbitrary_circuit


def _one_qubit_circuit() -> Circuit:
    return Circuit.model_validate(
        {
            "num_qubits": 1,
            "num_clbits": 1,
            "gates": [],
            "measurements": [{"qubit": 0, "clbit": 0}],
            "metadata": {"framework": "qiskit"},
        }
    )


def test_cloud_backend_requires_explicit_submission_acknowledgement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QORA_QBRAID_DEVICE_ID", "example-device")
    monkeypatch.setenv("QBRAID_API_KEY", "test-key")
    monkeypatch.delenv("QORA_QBRAID_ALLOW_SUBMISSION", raising=False)

    with pytest.raises(PlatformError, match="QORA_QBRAID_ALLOW_SUBMISSION=true"):
        QBraidCloudAdapter().run(_one_qubit_circuit())


def test_simulation_request_must_confirm_remote_submission() -> None:
    with pytest.raises(PlatformError, match="Confirm the qBraid cloud submission"):
        simulate_arbitrary_circuit(_one_qubit_circuit(), backend="qbraid_cloud")


def test_remote_results_do_not_claim_local_statevector(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeAdapter:
        @staticmethod
        def run(*args: object, **kwargs: object) -> dict[str, object]:
            return {
                "counts": {"0": 3, "1": 1},
                "backend": {"name": "qbraid_cloud", "job_id": "job-1"},
            }

    monkeypatch.setattr(runner, "QBraidCloudAdapter", FakeAdapter)
    result = simulate_arbitrary_circuit(
        _one_qubit_circuit(), backend="qbraid_cloud", confirm_cloud_submission=True
    )

    assert result["statevector"] == []
    assert result["ideal_probabilities"] == {}
    assert result["per_gate_states"] == []
    assert result["backend_info"]["statevector_source"] == "not_available_for_remote_execution"


def test_cloud_backend_submits_and_returns_sdk_counts_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: dict[str, object] = {}

    class FakeResultData:
        @staticmethod
        def get_counts() -> dict[str, int]:
            return {"0": 3, "1": 1}

    class FakeJobResult:
        success = True
        details: dict[str, str] = {}
        data = FakeResultData()

    class FakeJob:
        id = "test-job-id"

        @staticmethod
        def result(*, timeout: int) -> FakeJobResult:
            observed["timeout"] = timeout
            return FakeJobResult()

        @staticmethod
        def status() -> str:
            return "COMPLETED"

    class FakeDevice:
        @staticmethod
        def metadata() -> dict[str, str]:
            return {"device_type": "QPU"}

        @staticmethod
        def status() -> str:
            return "ONLINE"

        @staticmethod
        def run(qc: object, *, shots: int) -> FakeJob:
            observed["circuit"] = qc
            observed["shots"] = shots
            return FakeJob()

    class FakeProvider:
        def __init__(self, *, api_key: str) -> None:
            observed["api_key"] = api_key

        @staticmethod
        def get_device(device_id: str) -> FakeDevice:
            observed["device_id"] = device_id
            return FakeDevice()

    qbraid_module = ModuleType("qbraid")
    setattr(qbraid_module, "__path__", [])
    runtime_module = ModuleType("qbraid.runtime")
    setattr(runtime_module, "QbraidProvider", FakeProvider)
    monkeypatch.setitem(sys.modules, "qbraid", qbraid_module)
    monkeypatch.setitem(sys.modules, "qbraid.runtime", runtime_module)
    monkeypatch.setenv("QORA_QBRAID_DEVICE_ID", "test-device")
    monkeypatch.setenv("QBRAID_API_KEY", "test-key")
    monkeypatch.setenv("QORA_QBRAID_ALLOW_SUBMISSION", "true")
    monkeypatch.setenv("QORA_QBRAID_JOB_TIMEOUT_SECONDS", "45")

    result = QBraidCloudAdapter().run(_one_qubit_circuit(), shots=4)

    assert result["counts"] == {"0": 3, "1": 1}
    assert result["backend"]["job_id"] == "test-job-id"
    assert result["backend"]["execution_mode"] == "qbraid_cloud"
    assert result["backend"]["device_type"] == "QPU"
    assert observed["api_key"] == "test-key"
    assert observed["device_id"] == "test-device"
    assert observed["shots"] == 4
    assert observed["timeout"] == 45


def test_cloud_backend_is_not_advertised_as_available_to_unauthenticated_callers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    qbraid_module = ModuleType("qbraid")
    monkeypatch.setitem(sys.modules, "qbraid", qbraid_module)
    monkeypatch.setenv("QORA_QBRAID_DEVICE_ID", "test-device")
    monkeypatch.setenv("QBRAID_API_KEY", "test-key")
    monkeypatch.setenv("QORA_QBRAID_ALLOW_SUBMISSION", "true")

    result = list_backends(authorization=None)
    cloud_backend = next(backend for backend in result["backends"] if backend["id"] == "qbraid_cloud")

    assert cloud_backend["available"] is False
    assert "admin" in str(cloud_backend["unavailable_reason"])
