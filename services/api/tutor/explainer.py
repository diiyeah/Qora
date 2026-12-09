"""Simulator-backed step-by-step quantum circuit explanation engine (Feature Group C2)."""

from typing import Any

from packages.schema.adaptive import ExplainCircuitResponse, GateExplanationStep
from packages.schema.models import Circuit
from services.api.analyze.metrics import analyze_circuit
from services.api.simulate.runner import compute_per_gate_evolution
from services.api.tutor.provider import get_llm_provider

_GATE_MATH: dict[str, tuple[str, str]] = {
    "h": (
        "H = (1/sqrt(2))[[1, 1], [1, -1]]",
        "Creates or interferes equal superposition between |0> and |1>.",
    ),
    "x": (
        "X = [[0, 1], [1, 0]]",
        "Bit flip (pi rotation about Bloch X axis): swaps |0> <-> |1>.",
    ),
    "y": (
        "Y = [[0, -i], [i, 0]]",
        "Combined bit and phase flip (pi rotation about Bloch Y axis).",
    ),
    "z": (
        "Z = [[1, 0], [0, -1]]",
        "Phase flip (pi rotation about Bloch Z axis): negates |1> relative phase.",
    ),
    "s": (
        "S = diag(1, i)",
        "Quarter-turn (+pi/2) Z-axis phase gate.",
    ),
    "sdg": (
        "S^dagger = diag(1, -i)",
        "Inverse quarter-turn (-pi/2) Z-axis phase gate.",
    ),
    "t": (
        "T = diag(1, e^(i*pi/4))",
        "Eighth-turn (+pi/4) Z-axis phase gate.",
    ),
    "tdg": (
        "T^dagger = diag(1, e^(-i*pi/4))",
        "Inverse eighth-turn (-pi/4) Z-axis phase gate.",
    ),
    "rx": (
        "RX(theta) = cos(theta/2)I - i*sin(theta/2)X",
        "Continuous rotation around the Bloch X axis.",
    ),
    "ry": (
        "RY(theta) = cos(theta/2)I - i*sin(theta/2)Y",
        "Continuous rotation in the real X-Z plane adjusting Z-basis probabilities.",
    ),
    "rz": (
        "RZ(theta) = diag(e^(-i*theta/2), e^(i*theta/2))",
        "Continuous relative-phase rotation around the Bloch Z axis.",
    ),
    "p": (
        "P(lambda) = diag(1, e^(i*lambda))",
        "Phase shift multiplying the |1> amplitude by e^(i*lambda).",
    ),
    "cx": (
        "CX|c, t> = |c, c XOR t>",
        "Controlled-NOT: flips target qubit iff control qubit is |1>, generating entanglement on superposed controls.",
    ),
    "cz": (
        "CZ|c, t> = (-1)^(c*t)|c, t>",
        "Controlled-Z: applies a -1 phase shift only to the |11> component.",
    ),
    "swap": (
        "SWAP|a, b> = |b, a>",
        "Exchanges the quantum states of two qubit wires.",
    ),
    "ccx": (
        "CCX|c1, c2, t> = |c1, c2, t XOR (c1 AND c2)>",
        "Toffoli doubly-controlled NOT gate.",
    ),
}


def _format_ket_summary(sv_pairs: list[list[float]], num_qubits: int) -> str:
    terms: list[str] = []
    for idx, (re, im) in enumerate(sv_pairs):
        if abs(re) < 1e-3 and abs(im) < 1e-3:
            continue
        bits = format(idx, f"0{num_qubits}b")
        if abs(im) < 1e-3:
            amp = f"{re:+.3f}"
        elif abs(re) < 1e-3:
            amp = f"{im:+.3f}i"
        else:
            amp = f"({re:+.3f}{im:+.3f}i)"
        terms.append(f"{amp}|{bits}>")
    return " ".join(terms[:6]) + (" ..." if len(terms) > 6 else "") if terms else "|0>"


def _format_probs_summary(probs: dict[str, float]) -> str:
    top = sorted(probs.items(), key=lambda kv: -kv[1])[:4]
    return ", ".join(f"{bits}: {p * 100:.1f}%" for bits, p in top)


def build_step_explanations(circuit: Circuit) -> tuple[list[GateExplanationStep], dict[str, Any], list[dict[str, Any]]]:
    """Compute simulator-grounded step-by-step explanations for every gate in a Circuit."""
    metrics = analyze_circuit(circuit)["metrics"]
    _, step_traces, _ = compute_per_gate_evolution(circuit)
    final_probs = step_traces[-1]["probabilities"] if step_traces else {}

    explanations: list[GateExplanationStep] = []
    for idx in range(1, len(step_traces)):
        prev = step_traces[idx - 1]
        curr = step_traces[idx]
        gate_name = str(curr["gate"]).lower()
        qubits = [int(q) for q in curr["qubits"]]
        params = [float(p) for p in curr["params"]]
        math_op, purpose = _GATE_MATH.get(
            gate_name, (f"{gate_name.upper()} unitary", "Transforms quantum amplitudes on target wires.")
        )
        if params:
            param_str = ", ".join(f"{p:.4f}" for p in params)
            math_op = f"{math_op} (params=[{param_str}])"

        before_str = _format_ket_summary(prev["statevector"], circuit.num_qubits)
        after_str = _format_ket_summary(curr["statevector"], circuit.num_qubits)
        bloch_list = curr["bloch_vectors"]

        if gate_name in {"cx", "cz"} and len(qubits) == 2:
            target_r = bloch_list[qubits[1]]["r"] if qubits[1] < len(bloch_list) else 1.0
            ent_note = (
                f" Reduced Bloch purity on q[{qubits[1]}] dropped to r={target_r:.2f} (entangled)."
                if target_r < 0.95
                else ""
            )
            contrib = f"Updates conditional correlation between control q[{qubits[0]}] and target q[{qubits[1]}].{ent_note}"
        else:
            contrib = f"Shifts intermediate distribution to [{_format_probs_summary(curr['probabilities'])}]."

        if idx == len(step_traces) - 1:
            contrib += f" Establishes final readout distribution [{_format_probs_summary(final_probs)}]."

        explanations.append(
            GateExplanationStep(
                step=idx,
                gate=gate_name,
                qubits=qubits,
                params=params,
                mathematical_operation=math_op,
                state_before_summary=before_str,
                state_after_summary=after_str,
                probabilities=curr["probabilities"],
                bloch_vectors=bloch_list,
                purpose=purpose,
                contribution_to_output=contrib,
            )
        )

    return explanations, metrics, step_traces


def explain_circuit(
    circuit: Circuit,
    *,
    use_llm: bool = False,
) -> ExplainCircuitResponse:
    """Produce a complete deterministic (and optionally LLM-enhanced) step-by-step circuit explanation."""
    steps, metrics, step_traces = build_step_explanations(circuit)
    final_trace = step_traces[-1]
    final_probs: dict[str, float] = final_trace["probabilities"]
    final_sv: list[list[float]] = final_trace["statevector"]

    summary_lines = [
        f"Circuit has {circuit.num_qubits} qubit(s), {len(circuit.gates)} gate(s), and layer depth {metrics['depth']}.",
    ]
    for s in steps:
        summary_lines.append(
            f"Step {s.step}: {s.gate.upper()} on q{s.qubits} -> {s.state_after_summary} ({s.purpose})"
        )
    summary_lines.append(f"Final probabilities: {_format_probs_summary(final_probs)}.")
    det_summary = "\n".join(summary_lines)

    provider = get_llm_provider(use_llm=use_llm)
    final_summary, provider_name = provider.enhance_text(
        system_prompt="You are a concise quantum computing tutor. Summarize the verified circuit evolution accurately.",
        user_prompt="Summarize how this quantum circuit transforms the initial state into the final distribution.",
        deterministic_answer=det_summary,
    )

    return ExplainCircuitResponse(
        num_qubits=circuit.num_qubits,
        gate_count=len(circuit.gates),
        circuit_metrics=metrics,
        final_probabilities=final_probs,
        final_statevector=final_sv,
        steps=steps,
        overall_summary=final_summary,
        provider=provider_name,
    )
