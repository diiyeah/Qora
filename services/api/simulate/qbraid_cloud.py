"""Explicit opt-in qBraid cloud execution via the qBraid runtime SDK."""

from __future__ import annotations

import os
from typing import Any

from qiskit import QuantumCircuit

from packages.schema.models import Circuit
from services.api.convert.qiskit import schema_to_qiskit
from services.api.errors import PlatformError
from services.api.simulate.base import BackendAdapter


def qbraid_cloud_configuration() -> tuple[str | None, str | None, bool]:
    device_id = os.environ.get("QORA_QBRAID_DEVICE_ID")
    api_key = os.environ.get("QBRAID_API_KEY")
    acknowledged = os.environ.get("QORA_QBRAID_ALLOW_SUBMISSION", "").lower() == "true"
    return device_id, api_key, acknowledged


def qbraid_cloud_available() -> tuple[bool, str | None]:
    device_id, api_key, acknowledged = qbraid_cloud_configuration()
    if not device_id:
        return False, "QORA_QBRAID_DEVICE_ID is not configured."
    if not api_key:
        return False, "QBRAID_API_KEY is not configured."
    if not acknowledged:
        return False, "Set QORA_QBRAID_ALLOW_SUBMISSION=true to enable cloud submissions."
    try:
        import qbraid  # noqa: F401
    except ImportError:
        return False, "The optional qBraid SDK is not installed; install with `uv sync --extra qbraid`."
    return True, None


class QBraidCloudAdapter(BackendAdapter):
    """Submit a measured Qiskit circuit to a configured qBraid device and wait for results."""

    @property
    def name(self) -> str:
        return "qbraid_cloud"

    def capabilities(self) -> dict[str, Any]:
        return {"supports_statevector": False, "supports_noise": False, "execution_mode": "qbraid_cloud"}

    def run(
        self,
        circuit: Circuit,
        shots: int = 1024,
        noise: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        available, reason = qbraid_cloud_available()
        if not available:
            raise PlatformError("backend_unavailable", reason or "qBraid cloud is not configured.", status_code=503)
        if noise:
            raise PlatformError(
                "backend_unavailable",
                "QORA noise parameters cannot be applied to a qBraid cloud job; configure noise on the selected device.",
                status_code=422,
            )

        device_id, api_key, _ = qbraid_cloud_configuration()
        assert device_id is not None and api_key is not None
        try:
            try:
                from qbraid.runtime import QbraidProvider
            except ImportError:
                from qbraid import QbraidProvider

            provider = QbraidProvider(api_key=api_key)
            device = provider.get_device(device_id)
            metadata = device.metadata()
            device_type = str(metadata.get("device_type", "")).upper()
            if "QPU" not in device_type:
                raise PlatformError(
                    "backend_unavailable",
                    f"Configured qBraid device '{device_id}' is not reported as a QPU; cloud simulators are not enabled here.",
                    status_code=422,
                )
            device_qubits = metadata.get("num_qubits")
            if isinstance(device_qubits, int) and circuit.num_qubits > device_qubits:
                raise PlatformError(
                    "qubit_out_of_range",
                    f"Circuit has {circuit.num_qubits} qubits but qBraid QPU '{device_id}' supports {device_qubits}.",
                    status_code=422,
                )
            device_status = str(device.status()).upper()
            if "ONLINE" not in device_status:
                raise PlatformError(
                    "backend_unavailable",
                    f"Configured qBraid QPU '{device_id}' is not online.",
                    status_code=503,
                )
            circuit_for_qiskit = circuit
            if not circuit.measurements:
                circuit_for_qiskit = circuit.model_copy(
                    update={"num_clbits": circuit.num_qubits, "measurements": []}
                )
            qiskit_circuit: QuantumCircuit = schema_to_qiskit(circuit_for_qiskit)
            if not circuit.measurements:
                qiskit_circuit.measure(list(range(circuit.num_qubits)), list(range(circuit.num_qubits)))
            job = device.run(qiskit_circuit, shots=shots)
            timeout_seconds = max(1, min(3600, int(os.environ.get("QORA_QBRAID_JOB_TIMEOUT_SECONDS", "600"))))
            result = job.result(timeout=timeout_seconds)
            if not result.success:
                message = result.details.get("status_message") or "qBraid reported that the job did not complete."
                raise PlatformError("backend_unavailable", str(message), status_code=503)
            raw_counts = result.data.get_counts()
            counts = {str(bits).replace(" ", ""): int(count) for bits, count in raw_counts.items()}
            return {
                "counts": counts,
                "backend": {
                    "name": self.name,
                    "framework": "qiskit",
                    "device_id": device_id,
                    "device_type": device_type,
                    "execution_mode": "qbraid_cloud",
                    "cloud_available": True,
                    "job_id": str(job.id),
                    "job_status": str(job.status()),
                    "shots": shots,
                    "seed_applied": False,
                },
            }
        except PlatformError:
            raise
        except Exception as exc:
            # Do not include the provider request object or credential in the message.
            raise PlatformError(
                "backend_unavailable",
                f"qBraid cloud execution failed for device '{device_id}': {type(exc).__name__}.",
                status_code=503,
            ) from exc
