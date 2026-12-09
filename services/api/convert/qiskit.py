"""Convert between Qora Circuit schema, Qiskit QuantumCircuit, Python source code, and OpenQASM 2.0."""

from qiskit import QuantumCircuit

from packages.schema.models import Circuit


def schema_to_qiskit(circuit_schema: Circuit) -> QuantumCircuit:
    qc = QuantumCircuit(circuit_schema.num_qubits, circuit_schema.num_clbits)

    ordered_gates = sorted(
        enumerate(circuit_schema.gates), key=lambda pair: (pair[1].layer, pair[0])
    )
    for _, gate in ordered_gates:
        name = gate.name.lower()
        qubits = gate.qubits
        params = gate.params

        gate_method = getattr(qc, name, None)
        if not gate_method:
            raise ValueError(f"Unsupported gate: {name}")

        if params:
            gate_method(*params, *qubits)
        else:
            gate_method(*qubits)

    for meas in circuit_schema.measurements:
        qc.measure(meas.qubit, meas.clbit)

    return qc


def qiskit_to_schema(qc: QuantumCircuit, *, task_id: str | None = None) -> Circuit:
    gates: list[dict[str, object]] = []
    measurements: list[dict[str, int]] = []
    for idx, inst in enumerate(qc.data):
        op_name = str(inst.operation.name).lower()
        if op_name == "measure":
            measurements.append(
                {
                    "qubit": qc.find_bit(inst.qubits[0]).index,
                    "clbit": qc.find_bit(inst.clbits[0]).index,
                }
            )
        elif op_name != "barrier":
            gates.append(
                {
                    "name": op_name,
                    "qubits": [qc.find_bit(q).index for q in inst.qubits],
                    "params": [float(p) for p in inst.operation.params],
                    "layer": len(gates),
                }
            )
    return Circuit.model_validate(
        {
            "num_qubits": qc.num_qubits,
            "num_clbits": qc.num_clbits,
            "gates": gates,
            "measurements": measurements,
            "metadata": {"framework": "qiskit", "task_id": task_id},
        }
    )


def schema_to_code(circuit_schema: Circuit) -> str:
    """Render deterministic Qiskit Python code matching the Circuit schema."""
    lines = [
        "from qiskit import QuantumCircuit",
        "",
        f"circuit = QuantumCircuit({circuit_schema.num_qubits}, {circuit_schema.num_clbits})",
    ]
    ordered_gates = sorted(
        enumerate(circuit_schema.gates), key=lambda pair: (pair[1].layer, pair[0])
    )
    for _, gate in ordered_gates:
        name = gate.name.lower()
        args = [f"{p:.6g}" for p in gate.params] + [str(q) for q in gate.qubits]
        lines.append(f"circuit.{name}({', '.join(args)})")
    for meas in circuit_schema.measurements:
        lines.append(f"circuit.measure({meas.qubit}, {meas.clbit})")
    return "\n".join(lines)


def qasm_to_schema(qasm_source: str) -> Circuit:
    """Parse an OpenQASM 2.0 string into a validated Circuit contract."""
    from qiskit import qasm2

    qc = qasm2.loads(qasm_source, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
    return qiskit_to_schema(qc)
