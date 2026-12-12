"""Read simple circuit declarations without starting a Python interpreter.

Programs outside this deliberately small syntax subset use the existing isolated
sandbox. No source expression is evaluated or executed by this parser.
"""

import ast
import json
from typing import Any, cast

from packages.schema.models import (
    Circuit, CircuitMetadata, GATE_ARITY, Gate, Measurement, PARAMETER_GATES,
)
from services.api.sandbox.execute import (
    execute_sandboxed_code, get_default_sandbox_limits, validate_sandbox_ast,
)
from services.api.errors import PlatformError


class _NeedsSandbox(Exception):
    pass


def _literal_number(node: ast.AST) -> int | float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return cast(int | float, node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _literal_number(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    raise _NeedsSandbox


def _indices(node: ast.AST) -> list[int]:
    items = node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]
    result = [_literal_number(item) for item in items]
    if any(type(value) is not int for value in result):
        raise _NeedsSandbox
    return cast(list[int], result)


def _parse_declarations(tree: ast.Module) -> Circuit:
    circuit: Circuit | None = None
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom):
            if (
                statement.module == "qiskit" and statement.level == 0
                and len(statement.names) == 1
                and statement.names[0].name == "QuantumCircuit"
                and statement.names[0].asname is None
            ):
                continue
            raise _NeedsSandbox
        if isinstance(statement, ast.Assign):
            call = statement.value
            if (
                circuit is not None or len(statement.targets) != 1
                or not isinstance(statement.targets[0], ast.Name)
                or statement.targets[0].id != "circuit"
                or not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name)
                or call.func.id != "QuantumCircuit" or call.keywords
                or len(call.args) not in (1, 2)
            ):
                raise _NeedsSandbox
            sizes = [_literal_number(arg) for arg in call.args]
            if any(type(size) is not int for size in sizes):
                raise _NeedsSandbox
            circuit = Circuit(
                num_qubits=cast(int, sizes[0]),
                num_clbits=cast(int, sizes[1]) if len(sizes) == 2 else 0,
                gates=[], measurements=[], metadata=CircuitMetadata(framework="qiskit"),
            )
            continue
        if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
            raise _NeedsSandbox
        call = statement.value
        if (
            circuit is None or not isinstance(call.func, ast.Attribute)
            or not isinstance(call.func.value, ast.Name) or call.func.value.id != "circuit"
            or call.keywords
        ):
            raise _NeedsSandbox
        name = call.func.attr
        if name == "measure" and len(call.args) == 2:
            qubits, clbits = _indices(call.args[0]), _indices(call.args[1])
            if len(qubits) != len(clbits):
                raise _NeedsSandbox
            circuit.measurements.extend(
                Measurement(qubit=qubit, clbit=clbit) for qubit, clbit in zip(qubits, clbits)
            )
        elif name in GATE_ARITY:
            gate_name = name
            parameter_count = int(gate_name in PARAMETER_GATES)
            if len(call.args) != GATE_ARITY[gate_name] + parameter_count:
                raise _NeedsSandbox
            qubits = []
            for arg in call.args[parameter_count:]:
                indices = _indices(arg)
                # Vectorized gates have different broadcast semantics; let Qiskit handle them.
                if isinstance(arg, (ast.List, ast.Tuple)) or len(indices) != 1:
                    raise _NeedsSandbox
                qubits.extend(indices)
            circuit.gates.append(Gate(
                name=gate_name, qubits=qubits,
                params=[float(_literal_number(arg)) for arg in call.args[:parameter_count]],
                layer=len(circuit.gates),
            ))
        else:
            raise _NeedsSandbox
    if circuit is None:
        raise _NeedsSandbox
    return Circuit.model_validate(circuit.model_dump())


def code_to_schema(code: str) -> dict[str, Any]:
    limits = get_default_sandbox_limits()
    tree = validate_sandbox_ast(code, limits=limits)
    try:
        circuit = _parse_declarations(tree)
        if circuit.num_qubits > limits.max_qubits:
            raise PlatformError("sandbox_violation", "Circuit qubit count exceeds the sandbox limit.")
        if len(circuit.gates) > limits.max_operations:
            raise PlatformError("sandbox_violation", "Circuit gate count exceeds the sandbox limit.")
        if circuit.num_clbits > limits.max_qubits:
            # Large classical registers still go through the isolated process's memory limits.
            raise _NeedsSandbox
        result = circuit.model_dump(mode="json")
        if len(json.dumps({"circuit": result}).encode("utf-8")) > limits.max_output_bytes:
            raise PlatformError("sandbox_violation", "Serialized circuit output exceeded the sandbox byte limit.")
        return result
    except (_NeedsSandbox, ValueError):
        return execute_sandboxed_code(code, limits=limits)
