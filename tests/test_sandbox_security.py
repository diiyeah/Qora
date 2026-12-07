"""Stage 4 security and regression tests for AST sandbox validation, resource caps, secret isolation, and cleanup."""

import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from services.api.errors import PlatformError
from services.api.main import app
from services.api.sandbox.execute import (
    SandboxLimits,
    _build_sanitized_env,
    _make_posix_preexec,
    execute_sandboxed_code,
    validate_sandbox_ast,
)


def test_ast_rejects_dangerous_imports_aliases_dunders_and_builtins() -> None:
    malicious_payloads = [
        "import os\ncircuit = QuantumCircuit(1, 1)\n",
        "import os as sneaky\ncircuit = QuantumCircuit(1, 1)\n",
        "from sys import exit\ncircuit = QuantumCircuit(1, 1)\n",
        "from qiskit import *\ncircuit = QuantumCircuit(1, 1)\n",
        "import importlib\ncircuit = QuantumCircuit(1, 1)\n",
        "import subprocess\ncircuit = QuantumCircuit(1, 1)\n",
        "import socket\ncircuit = QuantumCircuit(1, 1)\n",
        "eval('1+1')\ncircuit = QuantumCircuit(1, 1)\n",
        "exec('x=1')\ncircuit = QuantumCircuit(1, 1)\n",
        "compile('x=1', '', 'exec')\ncircuit = QuantumCircuit(1, 1)\n",
        "__import__('os')\ncircuit = QuantumCircuit(1, 1)\n",
        "getattr(QuantumCircuit(1, 1), '__class__')\n",
        "globals()\ncircuit = QuantumCircuit(1, 1)\n",
        "locals()\ncircuit = QuantumCircuit(1, 1)\n",
        "open('/etc/passwd', 'r')\ncircuit = QuantumCircuit(1, 1)\n",
        "with open('x.txt', 'w') as f:\n    pass\ncircuit = QuantumCircuit(1, 1)\n",
        "x = ().__class__.__base__.__subclasses__()\ncircuit = QuantumCircuit(1, 1)\n",
        "def _hidden():\n    return 1\ncircuit = QuantumCircuit(1, 1)\n",
        "funcs = [abs]\nfuncs[0](1)\ncircuit = QuantumCircuit(1, 1)\n",
        "circuit = QuantumCircuit(1, 1)\ncircuit.from_qasm_file('secret.qasm')\n",
    ]
    for code in malicious_payloads:
        with pytest.raises(PlatformError) as exc_info:
            validate_sandbox_ast(code)
        assert exc_info.value.error.type == "sandbox_violation", f"Failed to reject: {code!r}"


def test_ast_and_runtime_enforce_code_qubit_op_and_output_limits() -> None:
    tiny_limits = SandboxLimits(
        timeout_seconds=45.0,
        max_code_bytes=200,
        max_ast_nodes=100,
        max_qubits=4,
        max_operations=5,
        max_output_bytes=512,
    )

    # Oversized code rejected pre-execution
    with pytest.raises(PlatformError) as exc_bytes:
        validate_sandbox_ast("# " + ("a" * 250) + "\ncircuit = QuantumCircuit(1, 1)", limits=tiny_limits)
    assert exc_bytes.value.error.type == "sandbox_violation"

    # Excessive qubit request rejected pre-execution
    with pytest.raises(PlatformError) as exc_q:
        validate_sandbox_ast("circuit = QuantumCircuit(8, 8)", limits=tiny_limits)
    assert exc_q.value.error.type == "sandbox_violation"

    # Excessive range / exponent rejected pre-execution
    with pytest.raises(PlatformError) as exc_pow:
        validate_sandbox_ast("x = 2 ** 50000\ncircuit = QuantumCircuit(1, 1)", limits=tiny_limits)
    assert exc_pow.value.error.type == "sandbox_violation"

    # Loop-generated operation flood caught post-execution without crashing main process
    op_flood = (
        "circuit = QuantumCircuit(2, 2)\n"
        "for _ in range(12):\n"
        "    circuit.h(0)\n"
    )
    with pytest.raises(PlatformError) as exc_ops:
        execute_sandboxed_code(op_flood, limits=tiny_limits)
    assert exc_ops.value.error.type == "sandbox_violation"

    # Excessive stdout print capped cleanly
    print_flood = (
        "for i in range(15):\n"
        "    print('X' * 60)\n"
        "circuit = QuantumCircuit(1, 1)\n"
    )
    with pytest.raises(PlatformError) as exc_out:
        execute_sandboxed_code(print_flood, limits=tiny_limits)
    assert exc_out.value.error.type == "sandbox_violation"


def test_allowed_qiskit_math_print_and_comments_with_strings_succeed() -> None:
    # Demonstrates benign comments/strings containing old blocklisted substrings AND print() + math helpers work safely
    valid_code = (
        "# Comment mentioning import os and eval( does not break AST mode\n"
        "import math\n"
        "import numpy as np\n"
        "def prepare_bell(qc):\n"
        "    qc.h(0)\n"
        "    qc.cx(0, 1)\n"
        "print('Preparing parameterized Bell variant')\n"
        "circuit = QuantumCircuit(2, 2)\n"
        "prepare_bell(circuit)\n"
        "circuit.rz(float(np.pi / 4) + math.pi / 4, 0)\n"
        "circuit.measure(0, 0)\n"
        "circuit.measure(1, 1)\n"
    )
    out = execute_sandboxed_code(valid_code)
    assert out["num_qubits"] == 2
    assert len(out["gates"]) == 3
    assert len(out["measurements"]) == 2


def test_timeout_cleanup_and_env_secret_stripping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Host secrets must not propagate into sandbox subprocess env
    monkeypatch.setenv("QORA_AUTH_SECRET", "top-secret-signing-key-never-expose")
    monkeypatch.setenv("QORA_LLM_API_KEY", "sk-secret-llm-key")
    clean_env = _build_sanitized_env(str(tmp_path))
    assert "QORA_AUTH_SECRET" not in clean_env
    assert "QORA_LLM_API_KEY" not in clean_env
    assert clean_env["HOME"] == str(tmp_path)

    # Confirm preexec helper behaves consistently per OS (None on Windows, callable on POSIX)
    preexec = _make_posix_preexec(SandboxLimits())
    if os.name == "nt":
        assert preexec is None
    else:
        assert callable(preexec)

    # Short timeout aborts infinite loops cleanly via subprocess termination
    with pytest.raises(PlatformError) as exc_to:
        execute_sandboxed_code(
            "circuit = QuantumCircuit(1, 1)\nwhile True:\n    pass\n",
            timeout_seconds=0.5,
        )
    assert exc_to.value.error.type == "timeout"


def test_sandbox_api_endpoint_rejects_malicious_code_with_422(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "stage4_api.db"))
    with TestClient(app) as client:
        bad = client.post(
            "/v1/sandbox/execute",
            json={"code": "from subprocess import Popen\ncircuit = QuantumCircuit(1, 1)\n"},
        )
        assert bad.status_code == 422
        assert bad.json()["error"]["type"] == "sandbox_violation"
