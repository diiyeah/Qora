from __future__ import annotations

import os
from pathlib import Path

import pytest

from services.api.sandbox.execute import SandboxLimits, _build_docker_sandbox_command, execute_sandboxed_code


def test_docker_command_uses_restricted_ephemeral_container(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("QORA_SANDBOX_DOCKER_IMAGE", "qora-sandbox:test")
    command = _build_docker_sandbox_command("runner.py", str(tmp_path), SandboxLimits(max_memory_mb=512), "qora-test")

    assert command[:2] == ["docker", "run"]
    assert "--rm" in command
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges" in command
    assert "--memory=512m" in command
    assert "--memory-swap=512m" in command
    assert "--pids-limit=32" in command
    assert command[command.index("--mount") + 1] == f"type=bind,source={tmp_path},target=/sandbox,readonly"
    assert command[command.index("--tmpfs") + 1] == "/tmp:rw,noexec,nosuid,nodev,size=64m"
    assert command[command.index("--user") + 1] == "10001:10001"
    assert "qora-sandbox:test" in command


@pytest.mark.skipif(os.getenv("QORA_TEST_SANDBOX_DOCKER") != "1", reason="Docker sandbox integration is enabled in CI")
def test_docker_sandbox_executes_circuit_in_ephemeral_container() -> None:
    result = execute_sandboxed_code(
        "from qiskit import QuantumCircuit\n"
        "circuit = QuantumCircuit(1, 1)\n"
        "circuit.h(0)\n"
        "circuit.measure(0, 0)\n"
    )

    assert result["num_qubits"] == 1
    assert len(result["gates"]) == 1
    assert len(result["measurements"]) == 1
