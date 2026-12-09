from typing import Any
from services.api.simulate.base import BackendAdapter
from packages.schema.models import Circuit
from services.api.errors import PlatformError

class qBraidAdapter(BackendAdapter):
    def __init__(self, fallback_adapter: BackendAdapter) -> None:
        self.fallback = fallback_adapter

    @property
    def name(self) -> str:
        return "qbraid_local"
        
    def capabilities(self) -> dict[str, Any]:
        return {
            "max_qubits": 20,
            "supports_statevector": True,
            "supports_noise": True
        }
        
    def run(self, circuit: Circuit, shots: int = 1024, noise: dict[str, Any] | None = None, seed: int | None = None) -> dict[str, Any]:
        try:
            result = self.fallback.run(circuit, shots, noise, seed)
            result["backend"]["requested_backend"] = self.name
            result["backend"]["execution_mode"] = "local_aer_fallback"
            result["backend"]["cloud_available"] = False
            return result
        except Exception as fallback_e:
            raise PlatformError(
                "backend_unavailable",
                f"The local Aer fallback for '{self.name}' could not complete the circuit: {fallback_e}",
            ) from fallback_e
