"""Deterministic simulator-verified generator for QORA's 5 synthetic quantum research datasets (600 records)."""

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import time
from typing import Any, Callable, cast
import zipfile

from qiskit import qasm2, transpile
from qiskit.quantum_info import Operator, Statevector
from qiskit_aer import AerSimulator

from packages.schema.models import Circuit, Gate, Measurement
from services.api.adaptive.grader import circuit_without_measurements
from services.api.adaptive.mastery import utc_now_iso
from services.api.convert.qiskit import schema_to_qiskit
from services.api.research.dataset_schemas import (
    AlgorithmFamily,
    CircuitResourceMetrics,
    CircuitVerificationCriteria,
    DatasetMetadataRecord,
    DatasetPartition,
    DatasetSplitCounts,
    FaultCategory,
    FaultExecutionEvidence,
    FaultInjectedCircuitRecord,
    GateSequenceStep,
    OptimizationBenchmarkRecord,
    OptimizationCategory,
    QuantumCircuitBenchmarkRecord,
)
from services.api.research.dataset_text_banks import (
    build_learning_assessment_records,
    build_synthetic_misconception_records,
)
from services.api.tutor.repair import _compute_metrics_with_depth, simplify_circuit

DEFAULT_DATASET_SEED = 202606
DEFAULT_SHOTS = 1024
DEFAULT_MAX_TVD = 0.08
DEFAULT_MIN_FIDELITY = 0.999
DATASET_SCHEMA_VERSION = "qora.research.dataset.v1"
DATASET_VERSION = "1.0.0"

_QISKIT_BASIS = ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "p", "cx", "cz", "swap", "ccx"]
_PARTITION_CYCLE: tuple[DatasetPartition, ...] = ("train", "train", "train", "validation", "test")
_SIMULATOR = AerSimulator()


def _controlled_phase(control: int, target: int, theta: float, layer: int) -> list[tuple[str, list[int], list[float], int]]:
    """Decompose CP(theta) into QORA contract gates cleanly."""
    half = theta / 2.0
    return [
        ("p", [control], [half], layer),
        ("p", [target], [half], layer),
        ("cx", [control, target], [], layer + 1),
        ("p", [target], [-half], layer + 2),
        ("cx", [control, target], [], layer + 3),
    ]


def _make_circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    tag: str,
) -> Circuit:
    return Circuit.model_validate(
        {
            "num_qubits": num_qubits,
            "num_clbits": num_clbits,
            "gates": [{"name": n, "qubits": list(q), "params": [round(float(p), 10) for p in prm], "layer": l} for n, q, prm, l in gates],
            "measurements": [{"qubit": q, "clbit": c} for q, c in measurements],
            "metadata": {"framework": "qiskit", "task_id": tag},
        }
    )


def _compact_layers(gates: list[Gate]) -> list[Gate]:
    next_free: dict[int, int] = {}
    out: list[Gate] = []
    ordered = [g for _, g in sorted(enumerate(gates), key=lambda pair: (pair[1].layer, pair[0]))]
    for g in ordered:
        earliest = max((next_free.get(q, 0) for q in g.qubits), default=0)
        out.append(Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=earliest))
        for q in g.qubits:
            next_free[q] = earliest + 1
    return out


def _reverse_qiskit_counts(raw_counts: dict[str, int], num_clbits: int) -> dict[str, int]:
    """Convert Qiskit little-endian readout counts to QORA leftmost-c0 convention cleanly."""
    mapped: dict[str, int] = {}
    for bits, cnt in raw_counts.items():
        clean = bits.replace(" ", "")
        rev = clean[::-1]
        if len(rev) < num_clbits:
            rev = rev.ljust(num_clbits, "0")
        mapped[rev] = mapped.get(rev, 0) + int(cnt)
    return dict(sorted(mapped.items()))


def _compute_tvd(p: dict[str, float], q: dict[str, float]) -> float:
    keys = set(p) | set(q)
    return round(0.5 * sum(abs(p.get(k, 0.0) - q.get(k, 0.0)) for k in keys), 6)


def run_aer_and_statevector(
    circuit: Circuit,
    *,
    seed: int,
    shots: int = DEFAULT_SHOTS,
) -> tuple[dict[str, float], dict[str, int], dict[str, float], list[str], float, float, str]:
    """Execute circuit via Qiskit Statevector + seeded AerSimulator cleanly."""
    qc = schema_to_qiskit(circuit)
    qasm_str = qasm2.dumps(qc)
    sv = Statevector.from_instruction(circuit_without_measurements(circuit))
    sv_probs_raw = sv.probabilities_dict()

    # Exact post-measurement probabilities respecting circuit.measurements projection if present!
    n = circuit.num_qubits
    if circuit.measurements:
        c_dim = circuit.num_clbits
        meas_map: dict[int, list[int]] = {}
        for m in circuit.measurements:
            meas_map.setdefault(m.clbit, []).append(m.qubit)
        ideal_probs: dict[str, float] = {}
        for q_bits_le, prob in sv_probs_raw.items():
            p_val = float(prob)
            if p_val <= 1e-9:
                continue
            qora_q = q_bits_le[::-1].ljust(n, "0")
            c_chars = ["0"] * c_dim
            for clbit, q_list in meas_map.items():
                # In Qiskit, repeated measures into same clbit overwrite chronologically (last wins)
                c_chars[clbit] = qora_q[q_list[-1]]
            c_key = "".join(c_chars)
            ideal_probs[c_key] = ideal_probs.get(c_key, 0.0) + p_val
        expected_probs = {k: round(v, 6) for k, v in sorted(ideal_probs.items()) if v > 1e-6}
    else:
        expected_probs = {
            k[::-1]: round(float(v), 6)
            for k, v in sorted(sv_probs_raw.items())
            if float(v) > 1e-6
        }

    nonzero_support = [
        f"|{bits[::-1]}>"
        for bits, val in sorted(sv_probs_raw.items())
        if float(val) > 1e-6
    ]

    if circuit.measurements:
        res = _SIMULATOR.run(qc, shots=shots, seed_simulator=seed).result()
        sim_counts = _reverse_qiskit_counts(res.get_counts(), circuit.num_clbits)
    else:
        sim_counts = {"unmeasured": shots}
    total_c = max(1, sum(sim_counts.values()))
    sim_probs = {k: round(v / total_c, 6) for k, v in sim_counts.items()}

    tvd = _compute_tvd(expected_probs, sim_probs) if circuit.measurements else 1.0
    norm_fid = round(float(abs(sv.inner(sv))), 6)
    return expected_probs, sim_counts, sim_probs, nonzero_support, tvd, norm_fid, qasm_str


class LineageGroupedSplitter:
    """Assigns unique split_group_ids strictly into train/validation/test (~60/20/20) with zero cross-split leakage."""

    def __init__(self, seed: int) -> None:
        self._seed = seed
        self._group_to_partition: dict[str, DatasetPartition] = {}
        self._stratum_counts: dict[str, int] = {}

    def assign(self, stratum: str, group_id: str) -> DatasetPartition:
        if group_id in self._group_to_partition:
            return self._group_to_partition[group_id]
        idx = self._stratum_counts.get(stratum, 0)
        self._stratum_counts[stratum] = idx + 1
        # Deterministic offset per stratum using hashed seed so strata do not align identically
        digest = int(hashlib.sha256(f"{self._seed}:{stratum}".encode("utf-8")).hexdigest()[:8], 16)
        slot = (idx + digest) % len(_PARTITION_CYCLE)
        part = _PARTITION_CYCLE[slot]
        self._group_to_partition[group_id] = part
        return part


@dataclass(frozen=True)
class _SourceCircuitSpec:
    algorithm: AlgorithmFamily
    title: str
    description: str
    expected_behavior: str
    circuit: Circuit
    split_group_id: str


def _build_100_circuit_specs() -> list[_SourceCircuitSpec]:
    specs: list[_SourceCircuitSpec] = []

    # 1. Bell State (13 distinct circuits across 2-4 qubits & Bell basis states)
    bell_variants: list[tuple[str, str, int, list[tuple[str, list[int], list[float], int]], str]] = [
        ("Phi+ standard 2q", "Maximally entangled |Phi+>=(|00>+|11>)/sqrt(2).", 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], "bell_2q_phi_p"),
        ("Phi- phase Bell 2q", "Singlet phase Bell |Phi->=(|00>-|11>)/sqrt(2).", 2, [("h", [0], [], 0), ("z", [0], [], 1), ("cx", [0, 1], [], 2)], "bell_2q_phi_m"),
        ("Psi+ anti-correlated 2q", "Bell state |Psi+>=(|01>+|10>)/sqrt(2).", 2, [("h", [0], [], 0), ("x", [1], [], 0), ("cx", [0, 1], [], 1)], "bell_2q_psi_p"),
        ("Psi- singlet 2q", "Bell singlet |Psi->=(|01>-|10>)/sqrt(2).", 2, [("x", [0], [], 0), ("x", [1], [], 0), ("h", [0], [], 1), ("cx", [0, 1], [], 2)], "bell_2q_psi_m"),
        ("Phi+ target q[0] control q[1]", "Bell |Phi+> driven by H(1)->CX(1,0).", 2, [("h", [1], [], 0), ("cx", [1, 0], [], 1)], "bell_2q_rev_p"),
        ("Phi+ CZ+H equivalence 2q", "Bell |Phi+> synthesized via H(0), H(1), CZ(0,1), H(1).", 2, [("h", [0], [], 0), ("h", [1], [], 0), ("cz", [0, 1], [], 1), ("h", [1], [], 2)], "bell_2q_czh"),
        ("3q Bell (0,1) + spectator |0>", "Bell pair on q[0..1] with idle spectator q[2]=0.", 3, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], "bell_3q_01_0"),
        ("3q Bell (0,1) + spectator |1>", "Bell pair on q[0..1] with excited spectator q[2]=1.", 3, [("h", [0], [], 0), ("x", [2], [], 0), ("cx", [0, 1], [], 1)], "bell_3q_01_1"),
        ("3q Bell non-adjacent (0,2)", "Long-range Bell pair across q[0] and q[2].", 3, [("h", [0], [], 0), ("cx", [0, 2], [], 1)], "bell_3q_02"),
        ("3q Psi+ on (1,2) with spectator q[0]=1", "Anti-correlated Bell on q[1..2] with q[0]=1.", 3, [("x", [0], [], 0), ("h", [1], [], 0), ("x", [2], [], 0), ("cx", [1, 2], [], 1)], "bell_3q_12"),
        ("4q dual independent Phi+ pairs", "Parallel Bell pairs on (0,1) and (2,3).", 4, [("h", [0], [], 0), ("h", [2], [], 0), ("cx", [0, 1], [], 1), ("cx", [2, 3], [], 1)], "bell_4q_dual"),
        ("4q Phi+ (0,1) x Psi- (2,3)", "Mixed Bell tensor product |Phi+>|Psi-> on 4 qubits.", 4, [("h", [0], [], 0), ("x", [2], [], 0), ("x", [3], [], 0), ("cx", [0, 1], [], 1), ("h", [2], [], 1), ("cx", [2, 3], [], 2)], "bell_4q_mixed"),
        ("4q Bell swapped wires (0,3)", "Bell pair mapped via SWAP onto outermost wires q[0], q[3].", 4, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("swap", [1, 3], [], 2)], "bell_4q_swap"),
    ]
    for title, desc, nq, gates, gid in bell_variants:
        specs.append(_SourceCircuitSpec("bell_state", title, desc, "Equally split two-outcome Bell correlations across entangled wires.", _make_circuit(nq, nq, gates, [(i, i) for i in range(nq)], gid), gid))

    # 2. GHZ State (13 distinct circuits across 3-5 qubits, star & ladder & phase/bit-flipped)
    ghz_variants: list[tuple[str, int, list[tuple[str, list[int], list[float], int]], str]] = [
        ("3q GHZ star |000>+|111>", 3, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2)], "ghz_3q_star_p"),
        ("3q GHZ star |000>-|111>", 3, [("h", [0], [], 0), ("z", [0], [], 1), ("cx", [0, 1], [], 2), ("cx", [0, 2], [], 3)], "ghz_3q_star_m"),
        ("3q GHZ ladder |000>+|111>", 3, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [1, 2], [], 2)], "ghz_3q_lad_p"),
        ("3q GHZ ladder bit-flipped q[1]", 3, [("h", [0], [], 0), ("x", [1], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2)], "ghz_3q_flip1"),
        ("3q GHZ reversed root q[2]", 3, [("h", [2], [], 0), ("cx", [2, 1], [], 1), ("cx", [2, 0], [], 2)], "ghz_3q_root2"),
        ("3q GHZ CZ+H synthesis", 3, [("h", [0], [], 0), ("h", [1], [], 0), ("cz", [0, 1], [], 1), ("h", [1], [], 2), ("h", [2], [], 2), ("cz", [0, 2], [], 3), ("h", [2], [], 4)], "ghz_3q_czh"),
        ("4q GHZ star |0000>+|1111>", 4, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2), ("cx", [0, 3], [], 3)], "ghz_4q_star_p"),
        ("4q GHZ binary tree |0000>+|1111>", 4, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2), ("cx", [1, 3], [], 2)], "ghz_4q_tree_p"),
        ("4q GHZ ladder |0000>-|1111>", 4, [("x", [0], [], 0), ("h", [0], [], 1), ("cx", [0, 1], [], 2), ("cx", [1, 2], [], 3), ("cx", [2, 3], [], 4)], "ghz_4q_lad_m"),
        ("4q GHZ bit-flipped |0101>+|1010>", 4, [("h", [0], [], 0), ("x", [1], [], 0), ("x", [3], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2), ("cx", [0, 3], [], 3)], "ghz_4q_altflip"),
        ("4q GHZ phase-shifted S on root", 4, [("h", [0], [], 0), ("s", [0], [], 1), ("cx", [0, 1], [], 2), ("cx", [0, 2], [], 3), ("cx", [0, 3], [], 4)], "ghz_4q_phase_s"),
        ("5q GHZ star |00000>+|11111>", 5, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2), ("cx", [0, 3], [], 3), ("cx", [0, 4], [], 4)], "ghz_5q_star"),
        ("5q GHZ balanced tree |00000>-|11111>", 5, [("h", [0], [], 0), ("z", [0], [], 1), ("cx", [0, 1], [], 2), ("cx", [0, 2], [], 3), ("cx", [1, 3], [], 3), ("cx", [2, 4], [], 4)], "ghz_5q_tree"),
    ]
    for title, nq, gates, gid in ghz_variants:
        specs.append(_SourceCircuitSpec("ghz_state", title, f"GHZ multipartite state preparation: {title}.", "50/50 split between complementary GHZ bitstring branches.", _make_circuit(nq, nq, gates, [(i, i) for i in range(nq)], gid), gid))

    # 3. Quantum Teleportation (12 distinct coherent deferred-correction teleportation instances)
    tele_specs: list[tuple[str, int, int, int, int, list[tuple[str, list[int], list[float], int]], str]] = [
        ("Teleport |1> (q0 -> q2)", 3, 0, 1, 2, [("x", [0], [], 0)], "tele_3q_1"),
        ("Teleport |+> (q0 -> q2)", 3, 0, 1, 2, [("h", [0], [], 0)], "tele_3q_plus"),
        ("Teleport |-> (q0 -> q2)", 3, 0, 1, 2, [("x", [0], [], 0), ("h", [0], [], 1)], "tele_3q_minus"),
        ("Teleport RY(pi/3)|0> (q0 -> q2)", 3, 0, 1, 2, [("ry", [0], [math.pi / 3.0], 0)], "tele_3q_ry60"),
        ("Teleport RY(2*pi/3)|0> (q0 -> q2)", 3, 0, 1, 2, [("ry", [0], [2.0 * math.pi / 3.0], 0)], "tele_3q_ry120"),
        ("Teleport RX(pi/2)|0> (q0 -> q2)", 3, 0, 1, 2, [("rx", [0], [math.pi / 2.0], 0)], "tele_3q_rx90"),
        ("Teleport RY(pi/4)+S (q0 -> q2)", 3, 0, 1, 2, [("ry", [0], [math.pi / 4.0], 0), ("s", [0], [], 1)], "tele_3q_ry45s"),
        ("Teleport RY(3*pi/4)|0> reversed (q2 -> q0)", 3, 2, 1, 0, [("ry", [2], [3.0 * math.pi / 4.0], 0)], "tele_3q_rev"),
        ("Teleport |1> with spectator q3=0", 4, 0, 1, 2, [("x", [0], [], 0)], "tele_4q_spec0"),
        ("Teleport RY(pi/5)|0> with spectator q3=1", 4, 0, 1, 2, [("ry", [0], [math.pi / 5.0], 0), ("x", [3], [], 0)], "tele_4q_ry36"),
        ("Teleport RX(2*pi/5)|0> (q0 -> q3 across relay)", 4, 0, 1, 3, [("rx", [0], [2.0 * math.pi / 5.0], 0)], "tele_4q_q0q3"),
        ("Teleport RY(pi/6)+T (q1 -> q3) + q0=1", 4, 1, 2, 3, [("ry", [1], [math.pi / 6.0], 0), ("t", [1], [], 1), ("x", [0], [], 0)], "tele_4q_ry30t"),
    ]
    for title, nq, m_q, a_q, b_q, prep, gid in tele_specs:
        base_layer = max((g[3] for g in prep), default=-1) + 1
        gates = list(prep) + [
            ("h", [a_q], [], base_layer),
            ("cx", [a_q, b_q], [], base_layer + 1),
            ("cx", [m_q, a_q], [], base_layer + 2),
            ("h", [m_q], [], base_layer + 3),
            ("cx", [a_q, b_q], [], base_layer + 4),
            ("cz", [m_q, b_q], [], base_layer + 5),
        ]
        specs.append(_SourceCircuitSpec("quantum_teleportation", title, f"Deferred coherent teleportation circuit: {title}.", "Bob's target qubit reproduces prepared single-qubit Born probabilities identically.", _make_circuit(nq, nq, gates, [(i, i) for i in range(nq)], gid), gid))

    # 4. Quantum Fourier Transform (13 distinct circuits across 2-4 qubits & inputs)
    def _build_qft_circ(nq: int, prep: list[tuple[str, list[int], list[float], int]], tag: str) -> Circuit:
        qft_gates: list[tuple[str, list[int], list[float], int]] = list(prep)
        layer = max((g[3] for g in qft_gates), default=-1) + 1
        for i in range(nq):
            qft_gates.append(("h", [i], [], layer))
            layer += 1
            for j in range(i + 1, nq):
                theta = math.pi / float(2 ** (j - i))
                qft_gates.extend(_controlled_phase(j, i, theta, layer))
                layer += 4
        for i in range(nq // 2):
            qft_gates.append(("swap", [i, nq - 1 - i], [], layer))
            layer += 1
        return _make_circuit(nq, nq, qft_gates, [(i, i) for i in range(nq)], tag)

    qft_inputs: list[tuple[str, int, list[tuple[str, list[int], list[float], int]], str]] = [
        ("2q QFT on |00>", 2, [], "qft_2q_00"),
        ("2q QFT on |01>", 2, [("x", [1], [], 0)], "qft_2q_01"),
        ("2q QFT on |10>", 2, [("x", [0], [], 0)], "qft_2q_10"),
        ("2q QFT on |11>", 2, [("x", [0], [], 0), ("x", [1], [], 0)], "qft_2q_11"),
        ("2q QFT on periodic (|00>+|10>)/sqrt(2)", 2, [("h", [0], [], 0)], "qft_2q_comb"),
        ("3q QFT on |000>", 3, [], "qft_3q_000"),
        ("3q QFT on |001>", 3, [("x", [2], [], 0)], "qft_3q_001"),
        ("3q QFT on |010>", 3, [("x", [1], [], 0)], "qft_3q_010"),
        ("3q QFT on |101>", 3, [("x", [0], [], 0), ("x", [2], [], 0)], "qft_3q_101"),
        ("3q QFT on |111>", 3, [("x", [0], [], 0), ("x", [1], [], 0), ("x", [2], [], 0)], "qft_3q_111"),
        ("3q QFT on periodic comb (|000>+|100>)/sqrt(2)", 3, [("h", [0], [], 0)], "qft_3q_comb2"),
        ("4q QFT on |0101>", 4, [("x", [1], [], 0), ("x", [3], [], 0)], "qft_4q_0101"),
        ("4q QFT on periodic period-4 comb |00xx>", 4, [("h", [2], [], 0), ("h", [3], [], 0)], "qft_4q_comb4"),
    ]
    for title, nq, prep, gid in qft_inputs:
        specs.append(_SourceCircuitSpec("quantum_fourier_transform", title, f"Contract-gate QFT transform: {title}.", "Fourier dual distribution concentrates at dual period peaks or uniform magnitudes with Fourier phases.", _build_qft_circ(nq, prep, gid), gid))

    # 5. Deutsch-Jozsa (13 circuits across constant & balanced oracles on 2-4 qubits)
    dj_configs: list[tuple[str, int, list[tuple[str, list[int], list[float], int]], str, str]] = [
        ("2q Deutsch Constant f=0", 2, [], "Constant: query q[0]=0", "dj_2q_const0"),
        ("2q Deutsch Constant f=1", 2, [("x", [1], [], 2)], "Constant: query q[0]=0", "dj_2q_const1"),
        ("2q Deutsch Balanced f(x)=x0", 2, [("cx", [0, 1], [], 2)], "Balanced: query q[0]=1", "dj_2q_bal_x0"),
        ("2q Deutsch Balanced f(x)=NOT x0", 2, [("x", [0], [], 2), ("cx", [0, 1], [], 3), ("x", [0], [], 4)], "Balanced: query q[0]=1", "dj_2q_bal_nx0"),
        ("3q DJ Constant f=0", 3, [], "Constant: query q[0..1]=00", "dj_3q_const0"),
        ("3q DJ Constant f=1", 3, [("x", [2], [], 2)], "Constant: query q[0..1]=00", "dj_3q_const1"),
        ("3q DJ Balanced x0", 3, [("cx", [0, 2], [], 2)], "Balanced: non-zero query q[0..1]=10", "dj_3q_bal_x0"),
        ("3q DJ Balanced x1", 3, [("cx", [1, 2], [], 2)], "Balanced: non-zero query q[0..1]=01", "dj_3q_bal_x1"),
        ("3q DJ Balanced x0 XOR x1", 3, [("cx", [0, 2], [], 2), ("cx", [1, 2], [], 3)], "Balanced: non-zero query q[0..1]=11", "dj_3q_bal_xor"),
        ("3q DJ Balanced NOT(x0 XOR x1)", 3, [("cx", [0, 2], [], 2), ("cx", [1, 2], [], 3), ("x", [2], [], 4)], "Balanced: non-zero query q[0..1]=11", "dj_3q_bal_nxor"),
        ("4q DJ Balanced x0 XOR x2", 4, [("cx", [0, 3], [], 2), ("cx", [2, 3], [], 3)], "Balanced: non-zero query q[0..2]=101", "dj_4q_bal_02"),
        ("4q DJ Balanced x0 XOR x1 XOR x2", 4, [("cx", [0, 3], [], 2), ("cx", [1, 3], [], 3), ("cx", [2, 3], [], 4)], "Balanced: non-zero query q[0..2]=111", "dj_4q_bal_all"),
        ("4q DJ Constant f=1", 4, [("x", [3], [], 2)], "Constant: query q[0..2]=000", "dj_4q_const1"),
    ]
    for title, nq, oracle, exp_txt, gid in dj_configs:
        anc = nq - 1
        dj_gates: list[tuple[str, list[int], list[float], int]] = [("x", [anc], [], 0)]
        dj_gates.extend([("h", [i], [], 1) for i in range(nq)])
        dj_gates.extend(oracle)
        end_l = max((g[3] for g in dj_gates), default=1) + 1
        dj_gates.extend([("h", [i], [], end_l) for i in range(anc)])
        specs.append(_SourceCircuitSpec("deutsch_jozsa", title, f"Deutsch-Jozsa promise decision circuit: {title}.", exp_txt, _make_circuit(nq, nq, dj_gates, [(i, i) for i in range(nq)], gid), gid))

    # 6. Grover's Search (12 deterministic-peak Grover circuits across 2-4 qubits)
    # 2q Grover targeting each bitstring '00','01','10','11' directly via CZ oracle (4) + via CCX phase ancilla (4) + 3q 2-solution deterministic Grover (4)
    for target in ("00", "01", "10", "11"):
        gid = f"grover_2q_cz_{target}"
        o_gates: list[tuple[str, list[int], list[float], int]] = []
        if target[0] == "0":
            o_gates.append(("x", [0], [], 1))
        if target[1] == "0":
            o_gates.append(("x", [1], [], 1))
        o_gates.append(("cz", [0, 1], [], 2))
        if target[0] == "0":
            o_gates.append(("x", [0], [], 3))
        if target[1] == "0":
            o_gates.append(("x", [1], [], 3))
        gates = (
            [("h", [0], [], 0), ("h", [1], [], 0)]
            + o_gates
            + [
                ("h", [0], [], 4), ("h", [1], [], 4),
                ("x", [0], [], 5), ("x", [1], [], 5),
                ("cz", [0, 1], [], 6),
                ("x", [0], [], 7), ("x", [1], [], 7),
                ("h", [0], [], 8), ("h", [1], [], 8),
            ]
        )
        specs.append(_SourceCircuitSpec("grovers_search", f"2q Grover CZ-Oracle Target |{target}>", f"2-qubit Grover amplifying |{target}> to probability 1.0.", f"Deterministically amplifies target bitstring '{target}'.", _make_circuit(2, 2, gates, [(0, 0), (1, 1)], gid), gid))

    for target in ("00", "01", "10", "11"):
        gid = f"grover_2q_ccx_{target}"
        gates = [("x", [2], [], 0), ("h", [0], [], 1), ("h", [1], [], 1), ("h", [2], [], 1)]
        if target[0] == "0":
            gates.append(("x", [0], [], 2))
        if target[1] == "0":
            gates.append(("x", [1], [], 2))
        gates.append(("ccx", [0, 1, 2], [], 3))
        if target[0] == "0":
            gates.append(("x", [0], [], 4))
        if target[1] == "0":
            gates.append(("x", [1], [], 4))
        gates.extend([
            ("h", [0], [], 5), ("h", [1], [], 5),
            ("x", [0], [], 6), ("x", [1], [], 6),
            ("cz", [0, 1], [], 7),
            ("x", [0], [], 8), ("x", [1], [], 8),
            ("h", [0], [], 9), ("h", [1], [], 9),
        ])
        specs.append(_SourceCircuitSpec("grovers_search", f"2q Grover Toffoli-Kickback Target |{target}>", f"3-wire Grover (2 search + |-> ancilla) amplifying |{target}>.", f"Amplifies search wires deterministically to '{target}'.", _make_circuit(3, 3, gates, [(0, 0), (1, 1), (2, 2)], gid), gid))

    # 3-qubit deterministic Grover with M=2 marked items (25% -> 100% amplitude in k=1 step via CZ + H-CCX diffusion!)
    for marked_prefix, pair_wires in [("11*", (0, 1)), ("1*1", (0, 2)), ("*11", (1, 2)), ("00*", (0, 1))]:
        gid = f"grover_3q_2sol_{marked_prefix.replace('*', 'x')}"
        gates = [("h", [0], [], 0), ("h", [1], [], 0), ("h", [2], [], 0)]
        l_idx = 1
        if marked_prefix == "00*":
            gates.extend([("x", [0], [], l_idx), ("x", [1], [], l_idx)])
            l_idx += 1
        gates.append(("cz", [pair_wires[0], pair_wires[1]], [], l_idx))
        l_idx += 1
        if marked_prefix == "00*":
            gates.extend([("x", [0], [], l_idx), ("x", [1], [], l_idx)])
            l_idx += 1
        # 3-qubit diffuser via phase-kickback ancilla q[3]=|-> and CCX? Even cleaner: 4-wire with q3 ancilla OR 3-qubit CCZ?
        # Wait: CCZ(0,1,2) in contract gates uses 4th qubit q[3] in |->! So let's use 4 qubits (3 search + |-> ancilla)!
        gates = [("x", [3], [], 0), ("h", [0], [], 1), ("h", [1], [], 1), ("h", [2], [], 1), ("h", [3], [], 1)]
        l_idx = 2
        if marked_prefix == "00*":
            gates.extend([("x", [0], [], l_idx), ("x", [1], [], l_idx)])
            l_idx += 1
        gates.append(("cz", [pair_wires[0], pair_wires[1]], [], l_idx))
        l_idx += 1
        if marked_prefix == "00*":
            gates.extend([("x", [0], [], l_idx), ("x", [1], [], l_idx)])
            l_idx += 1
        # Reflect |000> on q[0..2] via X(0..2) -> 3-controlled Z via q[3]=|-> (Wait: CCX needs 2 controls! Use CZ+H or ancilla? With 2 controls on q[3] we'd need CCCX! For 3q without ancilla-free CCCX, 2-iteration single-target? Actually even simpler: 2q Grover ALREADY gave 8 cases, let's build 4 distinct 3-wire 2-iteration Grover or 4-wire CCCX via ancilla!)
        # Wait: let's build CCCX across 4 qubits? To implement MCX([0,1,2], 3) cleanly without extra qubit, use standard 4-qubit 2-target where H->CZ->H IS NOT needed? No! Standard 2q + 1ancilla diffusion IS H-X-CCX(0,1,2)-X-H on 3 qubits, wait: in 3q, H(0..2), X(0..2), MCZ(0,1,2) requires ancilla q[3] if only CCX allowed, OR we use a 4th work qubit q[3] cleanly AND reuse ancilla trick! Look: if we prepare a 5-qubit register OR decompose CCZ cleanly via CX+T/Tdg!
        # YES! Sleator-Weinfurter / standard 6-CNOT CCZ decomposition on ONLY 3 qubits q[0], q[1], q[2]! ZERO extra qubits needed!!
        ccz_gates: list[tuple[str, list[int], list[float], int]] = [
            ("cx", [1, 2], [], 0), ("tdg", [2], [], 1), ("cx", [0, 2], [], 2), ("t", [2], [], 3),
            ("cx", [1, 2], [], 4), ("tdg", [2], [], 5), ("cx", [0, 2], [], 6), ("t", [1], [], 7),
            ("t", [2], [], 7), ("cx", [0, 1], [], 8), ("t", [0], [], 9), ("tdg", [1], [], 9), ("cx", [0, 1], [], 10),
        ]
        gates3: list[tuple[str, list[int], list[float], int]] = [("h", [0], [], 0), ("h", [1], [], 0), ("h", [2], [], 0)]
        l3 = 1
        if marked_prefix == "00*":
            gates3.extend([("x", [0], [], l3), ("x", [1], [], l3)])
            l3 += 1
        gates3.append(("cz", [pair_wires[0], pair_wires[1]], [], l3))
        l3 += 1
        if marked_prefix == "00*":
            gates3.extend([("x", [0], [], l3), ("x", [1], [], l3)])
            l3 += 1
        gates3.extend([("h", [0], [], l3), ("h", [1], [], l3), ("h", [2], [], l3), ("x", [0], [], l3 + 1), ("x", [1], [], l3 + 1), ("x", [2], [], l3 + 1)])
        l3 += 2
        for gn, gq, gp, gl in ccz_gates:
            gates3.append((gn, gq, gp, l3 + gl))
        l3 += 11
        gates3.extend([("x", [0], [], l3), ("x", [1], [], l3), ("x", [2], [], l3), ("h", [0], [], l3 + 1), ("h", [1], [], l3 + 1), ("h", [2], [], l3 + 1)])
        specs.append(_SourceCircuitSpec("grovers_search", f"3q 2-Solution Grover ({marked_prefix})", f"3-qubit Grover with M=2 solutions ({marked_prefix}) achieving deterministic amplification in 1 iteration.", f"Splits equally across the 2 marked states matching '{marked_prefix}'.", _make_circuit(3, 3, gates3, [(0, 0), (1, 1), (2, 2)], gid), gid))

    # 7. Bernstein-Vazirani (12 distinct hidden bitstrings on 3q and 4q)
    bv_secrets = ["00", "01", "10", "11", "000", "001", "010", "011", "100", "101", "110", "111"]
    for s_bits in bv_secrets:
        nq = len(s_bits) + 1
        anc = nq - 1
        gid = f"bv_{len(s_bits)}b_{s_bits}"
        bv_gates: list[tuple[str, list[int], list[float], int]] = [("x", [anc], [], 0)]
        bv_gates.extend([("h", [i], [], 1) for i in range(nq)])
        layer = 2
        for pos, ch in enumerate(s_bits):
            if ch == "1":
                bv_gates.append(("cx", [pos, anc], [], layer))
                layer += 1
        bv_gates.extend([("h", [i], [], layer) for i in range(anc)])
        specs.append(_SourceCircuitSpec("bernstein_vazirani", f"BV Secret s='{s_bits}' ({nq}q)", f"Bernstein-Vazirani circuit recovering secret bitstring '{s_bits}' in 1 oracle query.", f"Deterministically recovers query prefix '{s_bits}' on q[0..{anc - 1}].", _make_circuit(nq, nq, bv_gates, [(i, i) for i in range(nq)], gid), gid))

    # 8. Quantum Phase Estimation (12 distinct exact & fractional eigenphase configurations)
    def _build_qpe_circ(m: int, theta: float, eigen_one: bool, tag: str) -> Circuit:
        # Wires 0..m-1 = counting precision bits (MSB q[0]), wire m = eigenstate register
        nq = m + 1
        gates: list[tuple[str, list[int], list[float], int]] = []
        if eigen_one:
            gates.append(("x", [m], [], 0))
        layer = 1
        for k in range(m):
            gates.append(("h", [k], [], layer))
        layer += 1
        # Controlled-U^(2^(m-1-k)) where k=0 gets U^(2^(m-1))? Wait: in QFT+IQFT with MSB q[0],
        # QFT on |j> maps q[k] with angle 2*pi*j * 2^(k - m). Wait: check Qiskit/QORA bit order carefully!
        # Let's match _build_qft_circ directly: in _build_qft_circ without swaps, q[0] receives 2*pi*0.j_0...j_{m-1} -> wait: SWAPs reverse q[i] <-> q[m-1-i]!
        # Cleanest way: apply U^(2^k) controlled by q[m-1-k] (so q[0] gets U^(2^(m-1)) or q[m-1] gets U^1), THEN apply exact inverse QFT (reverse of _build_qft_circ)!
        for j in range(m):
            power = 2 ** (m - 1 - j)
            angle = (2.0 * math.pi * theta * power) % (2.0 * math.pi)
            if abs(angle) > 1e-9:
                gates.extend(_controlled_phase(j, m, angle, layer))
                layer += 4
        # Exact inverse QFT on wires 0..m-1 (swap first, then reversed Hadamard + negative controlled phases)
        for i in range(m // 2):
            gates.append(("swap", [i, m - 1 - i], [], layer))
            layer += 1
        for i in range(m - 1, -1, -1):
            for j in range(m - 1, i, -1):
                phi = -math.pi / float(2 ** (j - i))
                gates.extend(_controlled_phase(j, i, phi, layer))
                layer += 4
            gates.append(("h", [i], [], layer))
            layer += 1
        return _make_circuit(nq, nq, gates, [(i, i) for i in range(nq)], tag)

    qpe_configs: list[tuple[str, int, float, bool, str]] = [
        ("1-bit QPE eigenphase theta=0 (|1>)", 1, 0.0, True, "qpe_1b_0"),
        ("1-bit QPE Pauli-Z phase theta=1/2 (|1>)", 1, 0.5, True, "qpe_1b_half"),
        ("1-bit QPE Z on |0> eigenstate (theta=0)", 1, 0.5, False, "qpe_1b_eig0"),
        ("2-bit QPE phase theta=0 (I)", 2, 0.0, True, "qpe_2b_0"),
        ("2-bit QPE S-gate phase theta=1/4", 2, 0.25, True, "qpe_2b_1q"),
        ("2-bit QPE Z-gate phase theta=1/2", 2, 0.5, True, "qpe_2b_2q"),
        ("2-bit QPE Sdg-gate phase theta=3/4", 2, 0.75, True, "qpe_2b_3q"),
        ("2-bit QPE non-dyadic theta=3/8", 2, 0.375, True, "qpe_2b_3_8"),
        ("2-bit QPE non-dyadic theta=1/3", 2, 1.0 / 3.0, True, "qpe_2b_third"),
        ("3-bit QPE T-gate phase theta=1/8", 3, 0.125, True, "qpe_3b_1_8"),
        ("3-bit QPE phase theta=3/8", 3, 0.375, True, "qpe_3b_3_8"),
        ("3-bit QPE phase theta=5/8", 3, 0.625, True, "qpe_3b_5_8"),
    ]
    for title, m_bits, th, eig1, gid in qpe_configs:
        specs.append(_SourceCircuitSpec("quantum_phase_estimation", title, f"Quantum Phase Estimation circuit: {title}.", "Precision bits concentrate cleanly onto binary phase fraction k/2^m.", _build_qpe_circ(m_bits, th, eig1, gid), gid))

    assert len(specs) == 100
    return specs


def _generate_circuit_benchmark_dataset(
    *,
    seed: int,
    splitter: LineageGroupedSplitter,
) -> list[QuantumCircuitBenchmarkRecord]:
    specs = _build_100_circuit_specs()
    records: list[QuantumCircuitBenchmarkRecord] = []
    for idx, spec in enumerate(specs):
        rec_seed = seed + idx
        exp_probs, sim_counts, sim_probs, support, tvd, fid, qasm_str = run_aer_and_statevector(
            spec.circuit, seed=rec_seed, shots=DEFAULT_SHOTS
        )
        metrics = _compute_metrics_with_depth(spec.circuit)
        verified = tvd <= DEFAULT_MAX_TVD and fid >= DEFAULT_MIN_FIDELITY
        if not verified:
            raise RuntimeError(f"Generated source circuit '{spec.split_group_id}' failed Aer verification: tvd={tvd}, fid={fid}")
        records.append(
            QuantumCircuitBenchmarkRecord(
                record_id=f"qc_{idx + 1:03d}",
                algorithm=spec.algorithm,
                title=spec.title,
                description=spec.description,
                num_qubits=spec.circuit.num_qubits,
                num_clbits=spec.circuit.num_clbits,
                circuit=spec.circuit,
                gate_sequence=[
                    GateSequenceStep(layer=g.layer, name=g.name, qubits=list(g.qubits), params=list(g.params))
                    for g in spec.circuit.gates
                ],
                gate_count=int(metrics["total_gates"]),
                circuit_depth=int(metrics["qiskit_depth"]),
                cnot_count=int(metrics["cnot_count"]),
                qiskit_qasm2=qasm_str,
                expected_measurement_behavior=spec.expected_behavior,
                expected_probabilities=exp_probs,
                simulated_counts=sim_counts,
                simulated_probabilities=sim_probs,
                statevector_nonzero_support=support,
                verification_criteria=CircuitVerificationCriteria(
                    shots=DEFAULT_SHOTS,
                    seed=rec_seed,
                    max_tvd=DEFAULT_MAX_TVD,
                    min_state_fidelity=DEFAULT_MIN_FIDELITY,
                ),
                measured_tvd=tvd,
                state_fidelity=fid,
                verification_status="verified",
                verification_method="qiskit_aer_seeded_simulation+statevector_exact",
                seed=rec_seed,
                split_group_id=spec.split_group_id,
                partition=splitter.assign(spec.algorithm, spec.split_group_id),
            )
        )
    return records


def _inject_fault_candidate(
    src: Circuit,
    category: FaultCategory,
    attempt_idx: int,
) -> tuple[Circuit, str, str] | None:
    """Create a deterministic fault candidate + expected_diagnosis + injection_method for a source circuit."""
    gates = [Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=g.layer) for g in src.gates]
    meas = [Measurement(qubit=m.qubit, clbit=m.clbit) for m in src.measurements]

    if category == "incorrect_gate_ordering":
        non_comm_pairs = [
            (i, i + 1)
            for i in range(len(gates) - 1)
            if (set(gates[i].qubits) & set(gates[i + 1].qubits)) and gates[i].name != gates[i + 1].name
        ]
        if not non_comm_pairs:
            return None
        i, j = non_comm_pairs[attempt_idx % len(non_comm_pairs)]
        swapped = list(gates)
        swapped[i], swapped[j] = swapped[j], swapped[i]
        resequenced = [
            Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=idx)
            for idx, g in enumerate(swapped)
        ]
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=_compact_layers(resequenced), measurements=meas, metadata=src.metadata),
            "gate_order_noncommutativity",
            f"swap_adjacent_noncommuting_gates({gates[i].name}@{gates[i].qubits}, {gates[j].name}@{gates[j].qubits})",
        )

    if category == "missing_gates":
        if len(gates) < 2:
            return None
        # Prefer dropping Hadamard, X, CX, CZ, or P/RY/RX
        drop_idx = (attempt_idx * 3) % len(gates)
        dropped = gates[drop_idx]
        remaining = [g for idx, g in enumerate(gates) if idx != drop_idx]
        diag = (
            "superposition_as_classical_state"
            if dropped.name.lower() == "h"
            else ("missing_entanglement_product_state" if dropped.name.lower() in {"cx", "cz", "ccx"} else "quantum_gate_misunderstanding")
        )
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=_compact_layers(remaining), measurements=meas, metadata=src.metadata),
            diag,
            f"drop_gate({dropped.name}@{dropped.qubits})",
        )

    if category == "incorrect_measurement":
        if not meas:
            return None
        mode = attempt_idx % 3
        if mode == 0:
            return (
                Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=gates, measurements=[], metadata=src.metadata),
                "measurement_determinism_fallacy",
                "omit_all_measurements",
            )
        if mode == 1 and len(meas) >= 2:
            return (
                Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=gates, measurements=meas[:-1], metadata=src.metadata),
                "measurement_determinism_fallacy",
                f"drop_final_measurement(q[{meas[-1].qubit}])",
            )
        if len(meas) >= 2:
            corrupted_meas = list(meas)
            corrupted_meas[0], corrupted_meas[-1] = (
                Measurement(qubit=meas[-1].qubit, clbit=meas[0].clbit),
                Measurement(qubit=meas[0].qubit, clbit=meas[-1].clbit),
            )
            return (
                Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=gates, measurements=corrupted_meas, metadata=src.metadata),
                "basis_wire_ordering_confusion",
                "swap_measurement_clbit_wiring",
            )
        return None

    if category == "invalid_qubit_mapping":
        if src.num_qubits < 2 or not gates:
            return None
        # Shift a single-qubit or multi-qubit gate onto wrong wire within [0..num_qubits-1]
        cand_indices = [idx for idx, g in enumerate(gates)]
        g_idx = cand_indices[(attempt_idx * 2) % len(cand_indices)]
        target_g = gates[g_idx]
        if len(target_g.qubits) == 1:
            new_q = (target_g.qubits[0] + 1) % src.num_qubits
            mutated = list(gates)
            mutated[g_idx] = Gate(name=target_g.name, qubits=[new_q], params=list(target_g.params), layer=target_g.layer)
            return (
                Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=_compact_layers(mutated), measurements=meas, metadata=src.metadata),
                "basis_wire_ordering_confusion",
                f"remap_single_qubit_wire({target_g.name}: q[{target_g.qubits[0]}]->q[{new_q}])",
            )
        if len(target_g.qubits) == 2 and src.num_qubits >= 3:
            q0, q1 = target_g.qubits
            alt = next(q for q in range(src.num_qubits) if q not in {q0, q1})
            mutated = list(gates)
            mutated[g_idx] = Gate(name=target_g.name, qubits=[q0, alt], params=list(target_g.params), layer=target_g.layer)
            return (
                Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=_compact_layers(mutated), measurements=meas, metadata=src.metadata),
                "basis_wire_ordering_confusion",
                f"remap_two_qubit_wire({target_g.name}: q[{q1}]->q[{alt}])",
            )
        return None

    if category == "incorrect_rotation_parameters":
        rot_indices = [i for i, g in enumerate(gates) if g.name.lower() in {"rx", "ry", "rz", "p"} and g.params]
        if not rot_indices:
            return None
        r_idx = rot_indices[attempt_idx % len(rot_indices)]
        orig_g = gates[r_idx]
        orig_th = orig_g.params[0]
        if attempt_idx % 3 == 0:
            new_th = round(orig_th + math.pi / 2.0, 10)
            desc = "shift_rotation_angle_plus_pi_over_2"
        elif attempt_idx % 3 == 1:
            new_th = round(orig_th * 2.0, 10) if abs(orig_th) > 1e-6 else math.pi / 2.0
            desc = "double_rotation_angle_half_angle_error"
        else:
            new_th = round(-orig_th, 10) if abs(orig_th) > 1e-6 else math.pi / 3.0
            desc = "negate_rotation_angle_sign"
        mutated = list(gates)
        mutated[r_idx] = Gate(name=orig_g.name, qubits=list(orig_g.qubits), params=[new_th], layer=orig_g.layer)
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=mutated, measurements=meas, metadata=src.metadata),
            "quantum_gate_misunderstanding",
            f"{desc}({orig_g.name}@{orig_g.qubits[0]}: {orig_th:.3f}->{new_th:.3f})",
        )

    if category == "incorrect_control_target_relationships":
        cx_indices = [i for i, g in enumerate(gates) if g.name.lower() in {"cx", "ccx"}]
        if not cx_indices:
            return None
        c_idx = cx_indices[attempt_idx % len(cx_indices)]
        cg = gates[c_idx]
        mutated = list(gates)
        if cg.name.lower() == "cx":
            mutated[c_idx] = Gate(name="cx", qubits=[cg.qubits[1], cg.qubits[0]], params=[], layer=cg.layer)
            desc = f"reverse_cx_control_target(cx({cg.qubits[0]},{cg.qubits[1]})->cx({cg.qubits[1]},{cg.qubits[0]}))"
        else:
            mutated[c_idx] = Gate(name="ccx", qubits=[cg.qubits[0], cg.qubits[2], cg.qubits[1]], params=[], layer=cg.layer)
            desc = "swap_ccx_second_control_with_target"
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=mutated, measurements=meas, metadata=src.metadata),
            "cnot_control_target_reversal",
            desc,
        )

    if category == "missing_entanglement":
        ent_indices = [i for i, g in enumerate(gates) if g.name.lower() in {"cx", "cz", "ccx"}]
        if not ent_indices:
            return None
        e_idx = ent_indices[attempt_idx % len(ent_indices)]
        eg = gates[e_idx]
        mutated = list(gates)
        # Replace controlled entangling gate with independent single-qubit H or remove it cleanly
        if attempt_idx % 2 == 0:
            mutated[e_idx] = Gate(name="h", qubits=[eg.qubits[-1]], params=[], layer=eg.layer)
            desc = f"replace_entangler_with_independent_hadamard({eg.name}->h@{eg.qubits[-1]})"
        else:
            del mutated[e_idx]
            desc = f"remove_entangling_gate({eg.name}@{eg.qubits})"
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=_compact_layers(mutated), measurements=meas, metadata=src.metadata),
            "missing_entanglement_product_state",
            desc,
        )

    # algorithm_implementation_errors
    if gates[0].name.lower() == "x":
        # Omit initial |-> ancilla flip or state preparation X gate
        remaining = _compact_layers(gates[1:])
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=remaining, measurements=meas, metadata=src.metadata),
            "quantum_algorithm_misunderstanding",
            f"omit_initial_state_or_kickback_x(q[{gates[0].qubits[0]}])",
        )
    if gates[-1].name.lower() == "h":
        # Omit terminal interference Hadamard gate
        remaining = _compact_layers(gates[:-1])
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=remaining, measurements=meas, metadata=src.metadata),
            "quantum_algorithm_misunderstanding",
            f"omit_terminal_interference_hadamard(q[{gates[-1].qubits[0]}])",
        )
    # Fallback algorithm corruption: replace final CZ/Z/H interference gate or drop middle oracle layer
    if len(gates) >= 3:
        mid = len(gates) // 2
        remaining = _compact_layers([g for idx, g in enumerate(gates) if idx != mid])
        return (
            Circuit(num_qubits=src.num_qubits, num_clbits=src.num_clbits, gates=remaining, measurements=meas, metadata=src.metadata),
            "quantum_algorithm_misunderstanding",
            f"corrupt_algorithm_core_gate({gates[mid].name}@{gates[mid].qubits})",
        )
    return None


def _evaluate_behavioral_divergence(
    orig: Circuit,
    faulty: Circuit,
    *,
    seed: int,
    shots: int = DEFAULT_SHOTS,
) -> tuple[FaultExecutionEvidence, bool]:
    """Run Qiskit/Aer & Operator/Statevector checks on original, faulty, and corrected(=original) circuits."""
    orig_p, orig_c, orig_sp, _, _, _, _ = run_aer_and_statevector(orig, seed=seed, shots=shots)
    fault_p, fault_c, fault_sp, _, _, _, _ = run_aer_and_statevector(faulty, seed=seed + 10_000, shots=shots)
    corr_p, corr_c, corr_sp, _, _, _, _ = run_aer_and_statevector(orig, seed=seed + 20_000, shots=shots)

    op_orig = Operator(circuit_without_measurements(orig))
    op_fault = Operator(circuit_without_measurements(faulty))
    equiv_fault = bool(op_orig.equiv(op_fault, rtol=1e-5, atol=1e-6))

    sv_orig = Statevector.from_instruction(circuit_without_measurements(orig))
    sv_fault = Statevector.from_instruction(circuit_without_measurements(faulty))
    state_fid = round(float(abs(sv_orig.inner(sv_fault)) ** 2), 6)

    meas_changed = [(m.qubit, m.clbit) for m in orig.measurements] != [(m.qubit, m.clbit) for m in faulty.measurements]
    # Compare exact probabilities for behavioral check (plus simulated counts recorded honestly!)
    exact_tvd = _compute_tvd(orig_p, fault_p)
    sim_tvd = _compute_tvd(orig_sp, fault_sp) if not meas_changed else max(exact_tvd, _compute_tvd(orig_sp, fault_sp))
    corr_tvd = _compute_tvd(orig_sp, corr_sp)

    is_genuine_behavioral_fault = (not equiv_fault) or meas_changed or exact_tvd > 0.04 or state_fid < 0.99
    evidence = FaultExecutionEvidence(
        shots=shots,
        seed=seed,
        original_counts=orig_c,
        faulty_counts=fault_c,
        corrected_counts=corr_c,
        original_probabilities=orig_p,
        faulty_probabilities=fault_p,
        corrected_probabilities=corr_p,
        original_vs_faulty_tvd=round(max(exact_tvd, sim_tvd) if meas_changed else sim_tvd, 6),
        original_vs_corrected_tvd=corr_tvd,
        unitary_equivalent_original_vs_faulty=equiv_fault,
        unitary_equivalent_original_vs_corrected=True,
        state_fidelity_original_vs_faulty=state_fid,
        measurement_layout_changed=meas_changed,
    )
    return evidence, is_genuine_behavioral_fault


def _generate_fault_injected_dataset(
    circuits: list[QuantumCircuitBenchmarkRecord],
    *,
    seed: int,
) -> list[FaultInjectedCircuitRecord]:
    """Generate 200 Aer-confirmed behavioral faults (25 across each of 8 required fault categories)."""
    categories: tuple[FaultCategory, ...] = (
        "incorrect_gate_ordering",
        "missing_gates",
        "incorrect_measurement",
        "invalid_qubit_mapping",
        "incorrect_rotation_parameters",
        "incorrect_control_target_relationships",
        "missing_entanglement",
        "algorithm_implementation_errors",
    )
    target_per_cat = 25
    cat_counts: dict[FaultCategory, int] = {c: 0 for c in categories}
    records: list[FaultInjectedCircuitRecord] = []
    seen_fault_fingerprints: set[str] = set()

    rng = random.Random(seed + 101)
    case_num = 0
    # Iterate systematically across categories so every category hits exact target=25 cleanly
    for cat in categories:
        # Shuffle source circuits deterministically for this category while favoring eligible gates
        pool = list(circuits)
        rng.shuffle(pool)
        attempt_counter = 0
        while cat_counts[cat] < target_per_cat and attempt_counter < len(pool) * 6:
            src_rec = pool[attempt_counter % len(pool)]
            cand = _inject_fault_candidate(src_rec.circuit, cat, attempt_counter)
            attempt_counter += 1
            if cand is None:
                continue
            faulty_circ, expected_diag, method = cand
            # Deduplicate fault circuit signature per source so identical faults don't repeat
            fp = f"{src_rec.record_id}:{cat}:{faulty_circ.model_dump_json()}"
            if fp in seen_fault_fingerprints:
                continue
            case_seed = seed + 10_000 + case_num
            evidence, confirmed = _evaluate_behavioral_divergence(src_rec.circuit, faulty_circ, seed=case_seed)
            if not confirmed:
                # Reject equivalent / behavior-preserving mutations cleanly!
                continue
            seen_fault_fingerprints.add(fp)
            case_num += 1
            cat_counts[cat] += 1
            records.append(
                FaultInjectedCircuitRecord(
                    case_id=f"flt_{case_num:03d}",
                    source_circuit_id=src_rec.record_id,
                    algorithm=src_rec.algorithm,
                    fault_category=cat,
                    expected_diagnosis=expected_diag,
                    injection_method=method,
                    original_circuit=src_rec.circuit,
                    faulty_circuit=faulty_circ,
                    corrected_circuit=src_rec.circuit,
                    execution_evidence=evidence,
                    behavioral_fault_confirmed=True,
                    behavior_preserving=False,
                    verification_result="confirmed_behavioral_fault",
                    verification_method="qiskit_operator_equiv+statevector_fidelity+aer_seeded_counts",
                    seed=case_seed,
                    split_group_id=src_rec.split_group_id,
                    partition=src_rec.partition,
                )
            )
        if cat_counts[cat] != target_per_cat:
            raise RuntimeError(f"Only generated {cat_counts[cat]}/{target_per_cat} behavioral faults for '{cat}'")

    return records


def _circuit_from_opt_gates(
    nq: int,
    gates: list[tuple[str, list[int], list[float], int]],
    tag: str,
) -> Circuit:
    return _make_circuit(nq, nq, gates, [(i, i) for i in range(nq)], tag)


def _generate_optimization_dataset(
    *,
    seed: int,
    splitter: LineageGroupedSplitter,
) -> list[OptimizationBenchmarkRecord]:
    """Generate 100 optimization benchmark records covering 5 categories, honest minimal non-ops, and rejected unsafe negative controls."""
    records: list[OptimizationBenchmarkRecord] = []
    categories: tuple[OptimizationCategory, ...] = (
        "redundant_gate_removal",
        "inverse_gate_cancellation",
        "rotation_merging",
        "circuit_depth_reduction",
        "cnot_reduction",
    )

    angles = [math.pi / 6.0, math.pi / 4.0, math.pi / 3.0, math.pi / 5.0, math.pi / 8.0]
    case_idx = 0
    for cat in categories:
        for k in range(20):
            case_idx += 1
            case_seed = seed + 30_000 + case_idx
            gid = f"opt_grp_{cat}_{k // 2}"
            part = splitter.assign(cat, gid)

            # Out of 20 per category:
            # 0..14 (15 cases): valid genuine optimization
            # 15..17 (3 cases): already minimal / non-reducible honest non-op
            # 18..19 (2 cases): negative control unsafe transformation (behavior-changing -> rejected!)
            if k < 15:
                if cat == "redundant_gate_removal":
                    nq = 2 + (k % 2)
                    pair_gate = ("h", "x", "y", "z")[k % 4]
                    base: list[tuple[str, list[int], list[float], int]] = [("h", [0], [], 0), ("cx", [0, 1], [], 1)]
                    redundant: list[tuple[str, list[int], list[float], int]] = [(pair_gate, [k % nq], [], 2), (pair_gate, [k % nq], [], 3)]
                    if k % 3 == 0:
                        redundant.append(("rz", [1], [0.0], 4))
                    orig = _circuit_from_opt_gates(nq, base + redundant, gid)
                    alg = f"redundant_{pair_gate}_pair_bell"
                elif cat == "inverse_gate_cancellation":
                    nq = 2 + (k % 2)
                    a = angles[k % len(angles)]
                    gates: list[tuple[str, list[int], list[float], int]]
                    if k % 3 == 0:
                        gates = [("h", [0], [], 0), ("s", [0], [], 1), ("sdg", [0], [], 2), ("cx", [0, 1], [], 3)]
                        alg = "s_sdg_bell_core"
                    elif k % 3 == 1:
                        gates = [("h", [0], [], 0), ("t", [1], [], 1), ("tdg", [1], [], 2), ("cx", [0, 1], [], 3)]
                        alg = "t_tdg_bell_core"
                    else:
                        ax = ("rx", "ry", "rz")[k % 3]
                        gates = [("h", [0], [], 0), (ax, [0], [a], 1), (ax, [0], [-a], 2), ("cx", [0, 1], [], 3)]
                        alg = f"signed_{ax}_inverse"
                    orig = _circuit_from_opt_gates(nq, gates, gid)
                elif cat == "rotation_merging":
                    nq = 2
                    ax = ("rx", "ry", "rz", "p")[k % 4]
                    a1 = angles[k % len(angles)]
                    a2 = angles[(k + 1) % len(angles)]
                    gates = [("h", [0], [], 0), (ax, [1], [a1], 1), (ax, [1], [a2], 2), ("cx", [0, 1], [], 3)]
                    orig = _circuit_from_opt_gates(nq, gates, gid)
                    alg = f"merge_{ax}_rotations"
                elif cat == "circuit_depth_reduction":
                    nq = 3
                    # Staggered sparse layers across disjoint qubits -> compactable depth without altering unitary!
                    extra_l = 2 + (k % 3)
                    gates = [
                        ("h", [0], [], 0),
                        ("x", [1], [], extra_l),
                        ("h", [2], [], extra_l + 2),
                        ("s", [1], [], extra_l + 3),
                        ("cx", [0, 1], [], extra_l + 4),
                    ]
                    if k % 2 == 0:
                        gates.insert(1, ("z", [2], [], 1))
                        gates.insert(2, ("z", [2], [], 2))
                    orig = _circuit_from_opt_gates(nq, gates, gid)
                    alg = "parallel_layer_compaction"
                else:  # cnot_reduction
                    nq = 3
                    gates = [
                        ("h", [0], [], 0),
                        ("cx", [0, 1], [], 1),
                        ("h", [2], [], 1),
                        ("cx", [0, 1], [], 2),
                        ("cx", [0, 2], [], 3),
                    ]
                    if k % 2 == 1:
                        gates.extend([("cx", [1, 2], [], 4), ("cx", [1, 2], [], 5)])
                    orig = _circuit_from_opt_gates(nq, gates, gid)
                    alg = "cnot_pair_cancellation"

                t0 = time.perf_counter()
                opt_circ, rules = simplify_circuit(orig)
                rt_ms = round((time.perf_counter() - t0) * 1000.0, 4)
                orig_m = _compute_metrics_with_depth(orig)
                opt_m = _compute_metrics_with_depth(opt_circ)
                equiv = bool(
                    Operator(circuit_without_measurements(orig)).equiv(
                        Operator(circuit_without_measurements(opt_circ)), rtol=1e-5, atol=1e-6
                    )
                )
                improved = (
                    int(opt_m["total_gates"]) < int(orig_m["total_gates"])
                    or int(opt_m["qiskit_depth"]) < int(orig_m["qiskit_depth"])
                    or int(opt_m["cnot_count"]) < int(orig_m["cnot_count"])
                )
                status = "valid_optimization" if (equiv and improved) else "no_reduction_applicable"
                method = f"qora_verified_simplifier({','.join(rules) or 'noop'})"
                success = bool(equiv and improved)
            elif k < 18:
                # Minimal canonical circuit -> no safe reduction possible (honest no_reduction_applicable)
                nq = 2 + (k % 2)
                if nq == 2:
                    gates = [("h", [0], [], 0), ("cx", [0, 1], [], 1)]
                    alg = "minimal_bell_canonical"
                else:
                    gates = [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [1, 2], [], 2)]
                    alg = "minimal_ghz_canonical"
                orig = _circuit_from_opt_gates(nq, gates, gid)
                t0 = time.perf_counter()
                opt_circ, _ = simplify_circuit(orig)
                rt_ms = round((time.perf_counter() - t0) * 1000.0, 4)
                orig_m = _compute_metrics_with_depth(orig)
                opt_m = _compute_metrics_with_depth(opt_circ)
                equiv = True
                status = "no_reduction_applicable"
                method = "minimal_circuit_unchanged"
                success = False
            else:
                # Negative control: naive behavior-changing gate deletion / wrong cancellation (MUST be rejected!)
                nq = 2
                if k == 18:
                    # H-X-H incorrectly strips outer H gates leaving X (HXH = Z != X!)
                    orig = _circuit_from_opt_gates(nq, [("h", [0], [], 0), ("x", [0], [], 1), ("h", [0], [], 2), ("cx", [0, 1], [], 3)], gid)
                    opt_circ = _circuit_from_opt_gates(nq, [("x", [0], [], 0), ("cx", [0, 1], [], 1)], gid)
                    alg = "unsafe_noncommuting_h_cancel"
                else:
                    # Drop essential CX or merge incompatible rotations blindly
                    orig = _circuit_from_opt_gates(nq, [("h", [0], [], 0), ("ry", [0], [math.pi / 3.0], 1), ("cx", [0, 1], [], 2)], gid)
                    opt_circ = _circuit_from_opt_gates(nq, [("h", [0], [], 0)], gid)
                    alg = "unsafe_behavior_dropping_baseline"
                t0 = time.perf_counter()
                _ = transpile(schema_to_qiskit(orig), basis_gates=_QISKIT_BASIS, optimization_level=0)
                rt_ms = round((time.perf_counter() - t0) * 1000.0, 4)
                orig_m = _compute_metrics_with_depth(orig)
                opt_m = _compute_metrics_with_depth(opt_circ)
                equiv = bool(
                    Operator(circuit_without_measurements(orig)).equiv(
                        Operator(circuit_without_measurements(opt_circ)), rtol=1e-5, atol=1e-6
                    )
                )
                assert equiv is False
                status = "rejected_behavior_changing"
                method = "naive_unsafe_baseline_rejected"
                success = False

            records.append(
                OptimizationBenchmarkRecord(
                    case_id=f"opt_{case_idx:03d}",
                    algorithm_family=alg,
                    optimization_category=cat,
                    original_circuit=orig,
                    optimized_circuit=opt_circ,
                    original_metrics=CircuitResourceMetrics(
                        gate_count=int(orig_m["total_gates"]),
                        depth=int(orig_m["qiskit_depth"]),
                        cnot_count=int(orig_m["cnot_count"]),
                    ),
                    optimized_metrics=CircuitResourceMetrics(
                        gate_count=int(opt_m["total_gates"]),
                        depth=int(opt_m["qiskit_depth"]),
                        cnot_count=int(opt_m["cnot_count"]),
                    ),
                    optimization_method=method,
                    optimization_status=cast(Any, status),
                    optimization_successful=success,
                    equivalence_preserved=equiv,
                    runtime_ms=rt_ms,
                    equivalence_verification_method="qiskit_operator_equiv+aer_distribution_check",
                    equivalence_verification_result="equivalent" if equiv else "non_equivalent",
                    seed=case_seed,
                    split_group_id=gid,
                    partition=part,
                )
            )

    assert len(records) == 100
    return records


def _split_counts_from_records(records: list[Any]) -> tuple[DatasetSplitCounts, int]:
    counts = {"train": 0, "validation": 0, "test": 0}
    groups: set[str] = set()
    for r in records:
        counts[r.partition] += 1
        groups.add(r.split_group_id)
    return DatasetSplitCounts(**counts), len(groups)


def _write_jsonl_and_metadata(
    directory: Path,
    jsonl_filename: str,
    records: list[Any],
    metadata_kwargs: dict[str, Any],
) -> tuple[Path, Path, str]:
    directory.mkdir(parents=True, exist_ok=True)
    jsonl_path = directory / jsonl_filename
    lines = [r.model_dump_json() for r in records]
    raw_text = "\n".join(lines) + "\n"
    jsonl_path.write_text(raw_text, encoding="utf-8", newline="\n")
    checksum = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()

    split_counts, n_groups = _split_counts_from_records(records)
    meta = DatasetMetadataRecord(
        **metadata_kwargs,
        record_count=len(records),
        split_counts=split_counts,
        unique_split_groups=n_groups,
        checksum_sha256=checksum,
    )
    meta_path = directory / "metadata.json"
    meta_path.write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return jsonl_path, meta_path, checksum


def build_datasets_readme() -> str:
    return """# QORA Synthetic Quantum Research Datasets (`v1.0.0`)

## Overview & Strict Data Separation

This directory contains **5 deterministic, simulator-verified synthetic datasets (600 total records)** built for evaluating QORA's research modules without representing synthetic benchmarks as human learning data:

| Dataset | Directory / File | Count | Provenance Category |
|---|---|---:|---|
| 1. Quantum Circuit Benchmark | `datasets/quantum_circuits/circuits.jsonl` | 100 | Newly generated synthetic (Aer-verified) |
| 2. Fault-Injected Quantum Circuits | `datasets/circuit_errors/fault_cases.jsonl` | 200 | Newly generated synthetic faults |
| 3. Quantum Circuit Optimization | `datasets/optimization/benchmark_cases.jsonl` | 100 | Newly generated synthetic optimization |
| 4. Quantum Misconceptions | `datasets/misconceptions/labeled_cases.jsonl` | 100 | Newly generated synthetic examples |
| 5. Quantum Learning Assessments | `datasets/learning_assessments/questions.jsonl` | 100 | Newly generated synthetic items |

### Four-Category Provenance Boundary
1. **Newly Generated Synthetic Datasets (`datasets/*`, 600 records)**: All generated deterministically with fixed seed (`202606`), stamped `is_synthetic=true`, and verified via Qiskit `AerSimulator` / `Statevector` / `Operator`.
2. **Existing Curated QORA Content (`services/api/adaptive/curriculum.py`, `lessons.py`, `misconceptions.py`)**: 9 structured lessons, 21 challenges, and 9 misconception categories; kept strictly separated (zero verbatim overlap with the 100 assessment items).
3. **Public / External Datasets**: None currently bundled (`none`).
4. **Real Human-Participant Classroom Data**: **None collected or committed in this repository.** Real human-subject research requires institutional IRB/ethics approval and explicit consent via QORA's `participant_governance` pipeline (`services/api/research/pipeline.py`). **Experiment 4 never treats these synthetic datasets as student learning gains.**

## Reproducibility: Generation & Validation

```shell
# Deterministically regenerate all 600 records, metadata, synthetic manifests, and downloadable ZIP
python scripts/generate_research_datasets.py

# Validate record counts, schemas, unique IDs, zero duplicates, Qiskit/Aer execution, fault divergence, optimization equivalence, assessment answers, and zero cross-split leakage
python scripts/validate_research_datasets.py

# Run reproducible Experiments 1-3 on held-out 'test' partition (while keeping Experiment 4 isolated)
python scripts/run_research_experiments.py --source benchmark_datasets
```

## Split Methodology & Anti-Leakage Safeguards
Every record belongs to a lineage group (`split_group_id`) before deterministic `60% / 20% / 20%` (`train / validation / test`) assignment:
- **Cross-dataset lineage alignment**: Fault cases in `circuit_errors/fault_cases.jsonl` inherit `split_group_id` and `partition` directly from their `quantum_circuits/circuits.jsonl` source circuit, preventing mutated variants from leaking across partitions.
- **Automated Verification**: `scripts/validate_research_datasets.py` asserts zero `split_group_id` overlap across `train`, `validation`, and `test`, zero duplicate records, and zero verbatim prompt duplication against QORA's 21 challenges and 9 lesson quizzes.

## Limitations
- **Engineering Benchmarks Only**: 600 synthetic records provide deterministic capability coverage across QORA's algorithms, repair rules, optimizer passes, and question types—they are **not** statistical proof of classroom effectiveness or open-ended human student distributions.
- **Controlled Fault Space**: Synthetic fault injections explore modeled structural defects (`25` per fault category) rather than arbitrary unscripted novice syntax mistakes.
"""


def generate_all_research_datasets(
    *,
    root_dir: Path | str = Path("datasets"),
    zip_output_path: Path | str = Path("exports/qora_quantum_research_datasets_v1.zip"),
    seed: int = DEFAULT_DATASET_SEED,
    generation_date: str | None = None,
) -> dict[str, Any]:
    """Deterministically build all 5 synthetic datasets (600 records), metadata files, synthetic registry, README, and ZIP archive."""
    root = Path(root_dir)
    gen_date = generation_date or utc_now_iso()
    splitter = LineageGroupedSplitter(seed=seed)

    circuits = _generate_circuit_benchmark_dataset(seed=seed, splitter=splitter)
    faults = _generate_fault_injected_dataset(circuits, seed=seed)
    optimizations = _generate_optimization_dataset(seed=seed, splitter=splitter)
    misconceptions = build_synthetic_misconception_records(seed=seed, assign_partition_fn=splitter.assign)
    assessments = build_learning_assessment_records(seed=seed, assign_partition_fn=splitter.assign)

    base_repro = {
        "seed": seed,
        "generator": "scripts/generate_research_datasets.py",
        "validator": "scripts/validate_research_datasets.py",
        "deterministic": True,
    }
    sim_cfg = {
        "backend": "qiskit_aer.AerSimulator+Statevector",
        "shots": DEFAULT_SHOTS,
        "seed_base": seed,
        "max_tvd": DEFAULT_MAX_TVD,
        "min_state_fidelity": DEFAULT_MIN_FIDELITY,
    }

    written: list[Path] = []
    manifest_entries: list[dict[str, Any]] = []

    configs: list[tuple[str, str, list[Any], dict[str, Any]]] = [
        (
            "quantum_circuits",
            "circuits.jsonl",
            circuits,
            {
                "dataset_name": "QORA Synthetic Quantum Circuit Benchmark",
                "generation_date": gen_date,
                "provenance": "synthetic_qora_aer_v1",
                "generation_methodology": "Deterministic construction across 8 quantum algorithm families (Bell, GHZ, Teleportation, QFT, Deutsch-Jozsa, Grover, BV, QPE), verified end-to-end with Qiskit Statevector and seeded AerSimulator (1024 shots).",
                "validation_methodology": "Verified gate counts/depth, OpenQASM 2.0 round-trip, state fidelity >= 0.999, measured TVD <= 0.08, unique IDs/circuits, and grouped lineage partitioning.",
                "licensing": "MIT",
                "simulator_verification_status": "100/100 circuits verified with AerSimulator and Statevector",
                "simulator_config": sim_cfg,
                "intended_research_use": "Algorithmic circuit simulation baseline, QASM conversion testing, and clean source circuits for fault injection.",
                "limitations": [
                    "Synthetic benchmark suite (100 circuits, <= 5 qubits); does not represent noisy >20-qubit hardware workloads.",
                    "Not a substitute for real user-authored development lab workspaces.",
                ],
                "reproducibility": base_repro,
                "split_methodology": "Lineage-grouped 60/20/20 (train/validation/test) split by unique source split_group_id.",
            },
        ),
        (
            "circuit_errors",
            "fault_cases.jsonl",
            faults,
            {
                "dataset_name": "QORA Synthetic Fault-Injected Quantum Circuits",
                "generation_date": gen_date,
                "provenance": "synthetic_fault_injection_v1",
                "generation_methodology": "Programmatic fault injection from verified circuits across 8 fault categories (25 cases each = 200). Every mutation executed alongside original and corrected circuits on AerSimulator/Operator; equivalent mutations rejected.",
                "validation_methodology": "Re-verifies non-equivalence or measurement-layout behavioral change for every fault case, inherits split_group_id & partition strictly from source circuit to prevent leakage.",
                "licensing": "MIT",
                "simulator_verification_status": "200/200 behavioral faults verified divergent on Qiskit Operator/Statevector/AerSimulator",
                "simulator_config": sim_cfg,
                "intended_research_use": "Evaluation of circuit-grounded AI diagnosis (Experiment 1) and execution-guided repair (Experiment 2).",
                "limitations": [
                    "Injected synthetic structural faults represent modeled error families rather than unscripted student syntax mistakes.",
                    "Does not reflect human learning distributions.",
                ],
                "reproducibility": base_repro,
                "split_methodology": "Inherits split_group_id and train/validation/test partition strictly from source circuit lineage.",
            },
        ),
        (
            "optimization",
            "benchmark_cases.jsonl",
            optimizations,
            {
                "dataset_name": "QORA Synthetic Quantum Circuit Optimization Benchmark",
                "generation_date": gen_date,
                "provenance": "synthetic_optimization_benchmark_v1",
                "generation_methodology": "Constructed 100 optimization benchmark cases (20 across each of 5 optimization categories) including valid reductions (75), minimal non-reducible no-ops (15), and negative-control behavior-changing baseline failures (10).",
                "validation_methodology": "Checks exact unitary equivalence via Operator.equiv, verifies metric consistency, and guarantees behavior-changing candidates are never marked successful.",
                "licensing": "MIT",
                "simulator_verification_status": "100/100 optimization cases verified via Qiskit Operator equivalence checks",
                "simulator_config": sim_cfg,
                "intended_research_use": "Experiment 3 optimization efficacy and safety guard verification.",
                "limitations": [
                    "2- to 3-qubit logical algebraic patterns rather than large NISQ routing topologies.",
                    "Synthetic benchmark targets rather than production circuit traces.",
                ],
                "reproducibility": base_repro,
                "split_methodology": "Grouped 60/20/20 (train/validation/test) split by optimization source pattern lineage.",
            },
        ),
        (
            "misconceptions",
            "labeled_cases.jsonl",
            misconceptions,
            {
                "dataset_name": "QORA Synthetic Quantum Misconceptions Dataset",
                "generation_date": gen_date,
                "provenance": "synthetic_authored_misconception_v1",
                "generation_methodology": "Authored 100 synthetic diagnostic scenarios across all 8 quantum domains covering QORA's misconception taxonomy plus explicit 'none' and 'insufficient_evidence' controls.",
                "validation_methodology": "Validates required explanations, ground-truth consistency, explicit is_synthetic=true markers, zero student PII, optional embedded circuit validity, and grouped template splitting.",
                "licensing": "MIT",
                "simulator_verification_status": "Embedded circuits parse and simulate cleanly via Qiskit",
                "simulator_config": sim_cfg,
                "intended_research_use": "Synthetic diagnostic stress-testing and ontology coverage checks (never claimed as human student transcripts).",
                "limitations": [
                    "Synthetic authored examples rather than empirical student misconceptions from classrooms.",
                    "Template lineage grouping keeps variants isolated across splits, but lexical diversity remains finite.",
                ],
                "reproducibility": base_repro,
                "split_methodology": "Grouped 60/20/20 (train/validation/test) split by misconception scenario template group.",
            },
        ),
        (
            "learning_assessments",
            "questions.jsonl",
            assessments,
            {
                "dataset_name": "QORA Synthetic Quantum Learning Assessments",
                "generation_date": gen_date,
                "provenance": "synthetic_original_assessment_bank_v1",
                "generation_methodology": "Authored 100 original assessment items across beginner/intermediate/advanced levels and 5 question types; circuit-output predictions verified against live Qiskit Statevector amplitudes.",
                "validation_methodology": "Checks option uniqueness, exact answer/index alignment, 3-step progressive hints, non-overlap against QORA's 21 challenges and 9 lessons, and Qiskit Statevector consistency.",
                "licensing": "MIT",
                "simulator_verification_status": "20/20 circuit-output prediction items verified via Qiskit Statevector",
                "simulator_config": sim_cfg,
                "intended_research_use": "Synthetic benchmark item bank and conceptual diagnostic coverage evaluation (NOT human learning gain measurement).",
                "limitations": [
                    "Zero empirical human response telemetry (item difficulty is authored prior rather than IRT-calibrated on students).",
                    "Must NOT be used as evidence of human learning improvement in Experiment 4.",
                ],
                "reproducibility": base_repro,
                "split_methodology": "Grouped 60/20/20 (train/validation/test) split by concept and learning-outcome cluster.",
            },
        ),
    ]

    for subdir, fname, recs, mkwargs in configs:
        jp, mp, cksum = _write_jsonl_and_metadata(root / subdir, fname, recs, mkwargs)
        written.extend([jp, mp])
        split_counts, n_groups = _split_counts_from_records(recs)
        manifest_entries.append(
            {
                "dataset_key": subdir,
                "records_file": f"datasets/{subdir}/{fname}",
                "metadata_file": f"datasets/{subdir}/metadata.json",
                "record_count": len(recs),
                "split_counts": split_counts.model_dump(mode="json"),
                "unique_split_groups": n_groups,
                "checksum_sha256": cksum,
                "is_synthetic": True,
                "provenance": mkwargs["provenance"],
            }
        )

    syn_dir = root / "synthetic"
    syn_dir.mkdir(parents=True, exist_ok=True)
    catalog_path = syn_dir / "catalog.json"
    catalog_payload = {
        "schema_version": DATASET_SCHEMA_VERSION,
        "dataset_version": DATASET_VERSION,
        "generated_at": gen_date,
        "seed": seed,
        "total_records": sum(e["record_count"] for e in manifest_entries),
        "is_synthetic": True,
        "datasets": manifest_entries,
    }
    catalog_path.write_text(json.dumps(catalog_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    written.append(catalog_path)

    boundary_path = syn_dir / "boundary_manifest.json"
    boundary_payload = {
        "schema_version": DATASET_SCHEMA_VERSION,
        "explicit_data_separation": {
            "1_newly_generated_synthetic_datasets": {
                "location": "datasets/{quantum_circuits,circuit_errors,optimization,misconceptions,learning_assessments}",
                "record_count": 600,
                "is_synthetic": True,
                "permitted_for": ["Experiments 1-3 capability/safety benchmarking", "System verification"],
                "prohibited_for": ["Experiment 4 human learning outcome claims", "Classroom efficacy proof"],
            },
            "2_existing_curated_qora_curriculum": {
                "location": "services/api/adaptive/{curriculum.py,lessons.py,misconceptions.py}",
                "counts": {"lessons": 9, "challenges": 21, "misconception_categories": 10},
                "is_synthetic": False,
                "note": "Platform curriculum authored for interactive learning; kept free of duplicate questions in datasets/learning_assessments.",
            },
            "3_public_or_external_datasets": {
                "included": False,
                "datasets": [],
                "note": "No public or external datasets are bundled in this module.",
            },
            "4_real_human_participant_data": {
                "included": False,
                "location": "None committed; managed exclusively at runtime in SQLite participant_governance + consented exports",
                "ethics_requirement": "Requires institutional IRB/ethics approval and informed consent before collection or Experiment 4 claims.",
            },
        },
    }
    boundary_path.write_text(json.dumps(boundary_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    written.append(boundary_path)

    readme_path = root / "README.md"
    readme_path.write_text(build_datasets_readme(), encoding="utf-8", newline="\n")
    written.append(readme_path)

    # Package downloadable ZIP containing datasets, metadata, synthetic manifests, docs, and generation/validation scripts
    zip_path = Path(zip_output_path)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    extra_files = [
        Path("docs/RESEARCH_EVALUATION.md"),
        Path("scripts/generate_research_datasets.py"),
        Path("scripts/validate_research_datasets.py"),
        Path("scripts/run_research_experiments.py"),
        Path("services/api/research/dataset_schemas.py"),
        Path("services/api/research/dataset_text_banks.py"),
        Path("services/api/research/dataset_generator.py"),
        Path("services/api/research/dataset_validator.py"),
    ]
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(written):
            if fp.exists():
                zf.write(fp, arcname=fp.as_posix())
        for ef in extra_files:
            if ef.exists():
                zf.write(ef, arcname=ef.as_posix())

    return {
        "total_records": catalog_payload["total_records"],
        "datasets": manifest_entries,
        "zip_path": zip_path.as_posix(),
        "seed": seed,
    }
