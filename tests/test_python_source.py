from typing import Any

from fastapi.testclient import TestClient
import pytest
from qiskit import QuantumCircuit

from services.api.convert import python_source
from services.api.convert.qiskit import qiskit_to_schema, schema_to_code
from services.api.errors import PlatformError
from services.api.main import app


def test_generated_circuit_code_matches_all_supported_gates_without_a_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    circuit = QuantumCircuit(3, 3)
    for name in ("h", "x", "y", "z", "s", "sdg", "t", "tdg"):
        getattr(circuit, name)(0)
    for name in ("rx", "ry", "rz", "p"):
        getattr(circuit, name)(0.125, 1)
    circuit.cx(0, 1)
    circuit.cz(0, 2)
    circuit.swap(1, 2)
    circuit.ccx(0, 1, 2)
    circuit.measure([0, 1, 2], [0, 1, 2])
    expected = qiskit_to_schema(circuit)

    def reject_sandbox(*args: Any, **kwargs: Any) -> dict[str, Any]:
        pytest.fail("Declarative circuit conversion unexpectedly started a sandbox process")

    monkeypatch.setattr(python_source, "execute_sandboxed_code", reject_sandbox)
    assert python_source.code_to_schema(schema_to_code(expected)) == expected.model_dump(mode="json")


def test_screenshot_program_converts_without_executing_python(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject_sandbox(*args: Any, **kwargs: Any) -> dict[str, Any]:
        pytest.fail("The screenshot's simple circuit must not start a subprocess")

    monkeypatch.setattr(python_source, "execute_sandboxed_code", reject_sandbox)
    response = TestClient(app).post("/v1/convert", json={
        "code": "from qiskit import QuantumCircuit\ncircuit = QuantumCircuit(2, 2)\n"
                "circuit.x(0)\ncircuit.y(1)\ncircuit.z(0)\n",
        "target_format": "schema",
    })
    assert response.status_code == 200
    result = response.json()["converted"]
    assert [gate["name"] for gate in result["gates"]] == ["x", "y", "z"]
    assert result["measurements"] == []


def test_list_measurements_and_negative_angles_match_qiskit() -> None:
    code = (
        "circuit = QuantumCircuit(2, 2)\n"
        "circuit.rx(-0.125, 0)\ncircuit.ry(+0.25, 1)\n"
        "circuit.measure([0, 1], [1, 0])\n"
    )
    circuit = QuantumCircuit(2, 2)
    circuit.rx(-0.125, 0)
    circuit.ry(0.25, 1)
    circuit.measure([0, 1], [1, 0])
    assert python_source.code_to_schema(code) == qiskit_to_schema(circuit).model_dump(mode="json")


@pytest.mark.parametrize("code", [
    "circuit = QuantumCircuit(2, 2)\nfor q in range(2):\n    circuit.h(q)",
    "circuit = QuantumCircuit(2, 2)\ncircuit.x([0, 1])",
    "circuit = QuantumCircuit(2, 2)\nprint('keep this side effect')",
    "import math\ncircuit = QuantumCircuit(1)\ncircuit.rx(math.pi / 2, 0)",
    "circuit = QuantumCircuit(2, 2)\ncircuit.x(-1)",
    "circuit = QuantumCircuit(2, 2)\ncircuit.h(0)\ncircuit = QuantumCircuit(1)",
])
def test_other_programs_use_the_existing_isolated_sandbox(
    monkeypatch: pytest.MonkeyPatch, code: str,
) -> None:
    fallback = {"num_qubits": 1}
    calls: list[str] = []

    def sandbox(source: str, **kwargs: Any) -> dict[str, Any]:
        calls.append(source)
        return fallback

    monkeypatch.setattr(python_source, "execute_sandboxed_code", sandbox)
    assert python_source.code_to_schema(code) is fallback
    assert calls == [code]


@pytest.mark.parametrize("suffix", ["import os", "open('/etc/passwd')", "circuit.__class__"])
def test_declarations_do_not_skip_sandbox_security_validation(suffix: str) -> None:
    with pytest.raises(PlatformError):
        python_source.code_to_schema(f"circuit = QuantumCircuit(2, 2)\ncircuit.h(0)\n{suffix}")


@pytest.mark.parametrize("size", ["2", "+2"])
def test_declarations_obey_the_existing_resource_limits(monkeypatch: pytest.MonkeyPatch, size: str) -> None:
    monkeypatch.setenv("QORA_SANDBOX_MAX_QUBITS", "1")
    with pytest.raises(PlatformError):
        python_source.code_to_schema(f"circuit = QuantumCircuit({size}, 2)")


def test_declarations_keep_the_sandbox_output_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QORA_SANDBOX_MAX_OUTPUT_BYTES", "100")
    with pytest.raises(PlatformError):
        python_source.code_to_schema("circuit = QuantumCircuit(2, 2)\ncircuit.h(0)")
