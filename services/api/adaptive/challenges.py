"""Dynamic quantum challenge generator and mandatory deterministic simulator validator (Feature 5)."""

import json
import math
import os
import random
from typing import Any, Literal
from urllib.request import Request, urlopen
import uuid

from pydantic import ValidationError
from qiskit_aer import AerSimulator

from packages.schema.adaptive import (
    ChallengeCategory,
    ChallengeValidationCheck,
    ChallengeValidationReport,
    ConceptMasteryState,
    GenerateChallengeRequest,
    GeneratedChallengeRecord,
    MisconceptionDiagnosis,
    TaskSpecSummary,
    ValidateChallengeRequest,
)
from packages.schema.models import Circuit
from services.api.adaptive.curriculum import CONCEPTS_BY_ID, InternalTaskSpec, TaskVerificationSpec
from services.api.adaptive.grader import grade_circuit_submission
from services.api.adaptive.mastery import utc_now_iso
from services.api.convert.qiskit import schema_to_qiskit
from services.api.errors import PlatformError

_INV_SQRT2 = 1.0 / math.sqrt(2.0)


def _make_circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    task_id: str,
) -> Circuit:
    return Circuit.model_validate(
        {
            "num_qubits": num_qubits,
            "num_clbits": num_clbits,
            "gates": [
                {"name": name, "qubits": qubits, "params": params, "layer": layer}
                for name, qubits, params, layer in gates
            ],
            "measurements": [{"qubit": q, "clbit": c} for q, c in measurements],
            "metadata": {"framework": "qiskit", "task_id": task_id},
        }
    )


def validate_generated_challenge(
    *,
    task: InternalTaskSpec,
    reference_circuit: Circuit | None,
    starter_circuit: Circuit | None,
    correct_option_index: int | None,
) -> ChallengeValidationReport:
    """Validate generated challenges deterministically using schema + Aer simulator + grader."""
    checks: list[ChallengeValidationCheck] = []
    schema_valid = True
    simulation_succeeded = True
    reference_passed = True
    starter_fails_as_expected: bool | None = None

    if task.summary.concept_id not in CONCEPTS_BY_ID:
        schema_valid = False
        checks.append(
            ChallengeValidationCheck(
                check_name="concept_exists",
                passed=False,
                detail=f"Unknown concept_id '{task.summary.concept_id}'.",
            )
        )
    else:
        checks.append(
            ChallengeValidationCheck(
                check_name="concept_exists",
                passed=True,
                detail=f"Concept '{task.summary.concept_id}' exists.",
            )
        )

    if task.summary.task_type in {"circuit", "code"}:
        if reference_circuit is None:
            schema_valid = False
            simulation_succeeded = False
            reference_passed = False
            checks.append(
                ChallengeValidationCheck(
                    check_name="reference_circuit_present",
                    passed=False,
                    detail="Circuit challenge must provide a reference_circuit.",
                )
            )
        else:
            try:
                validated_ref = Circuit.model_validate(reference_circuit.model_dump())
                checks.append(
                    ChallengeValidationCheck(
                        check_name="schema_validation",
                        passed=True,
                        detail=f"Reference circuit schema valid ({validated_ref.num_qubits} qubits, {len(validated_ref.gates)} gates).",
                    )
                )
            except ValidationError as exc:
                schema_valid = False
                simulation_succeeded = False
                reference_passed = False
                checks.append(
                    ChallengeValidationCheck(
                        check_name="schema_validation",
                        passed=False,
                        detail=f"Schema error: {exc}",
                    )
                )
                return ChallengeValidationReport(
                    valid=False,
                    schema_valid=schema_valid,
                    simulation_succeeded=simulation_succeeded,
                    reference_passed=reference_passed,
                    starter_fails_as_expected=None,
                    checks=checks,
                )

            try:
                qc = schema_to_qiskit(reference_circuit)
                sim = AerSimulator(max_parallel_threads=1)
                result = sim.run(qc, shots=512, seed_simulator=42).result()
                simulation_succeeded = bool(result.success)
                counts = result.get_counts() if result.success else {}
                sim_ok = simulation_succeeded and sum(int(v) for v in counts.values()) == 512
                simulation_succeeded = sim_ok
                checks.append(
                    ChallengeValidationCheck(
                        check_name="aer_simulation",
                        passed=sim_ok,
                        detail=f"AerSimulator ran 512 shots with {len(counts)} observed bitstring(s)." if sim_ok else "Aer simulation failed.",
                    )
                )
            except Exception as exc:
                simulation_succeeded = False
                checks.append(
                    ChallengeValidationCheck(
                        check_name="aer_simulation",
                        passed=False,
                        detail=f"Aer execution error: {exc}",
                    )
                )

            feedback = grade_circuit_submission(task, reference_circuit)
            reference_passed = feedback.passed and feedback.score == 1.0
            checks.append(
                ChallengeValidationCheck(
                    check_name="reference_solution_grade",
                    passed=reference_passed,
                    detail=feedback.feedback,
                )
            )

            if starter_circuit is not None and starter_circuit.model_dump() != reference_circuit.model_dump():
                starter_feedback = grade_circuit_submission(task, starter_circuit)
                starter_fails_as_expected = not starter_feedback.passed
                checks.append(
                    ChallengeValidationCheck(
                        check_name="starter_nontrivial",
                        passed=starter_fails_as_expected,
                        detail=(
                            "Starter circuit does not trivially pass before learner edits."
                            if starter_fails_as_expected
                            else "Starter circuit already passes without edits."
                        ),
                    )
                )
    else:
        opts = task.summary.assessment_options
        opt_ok = (
            len(opts) >= 2
            and len(set(opts)) == len(opts)
            and correct_option_index is not None
            and 0 <= correct_option_index < len(opts)
        )
        schema_valid = schema_valid and opt_ok
        reference_passed = opt_ok
        checks.append(
            ChallengeValidationCheck(
                check_name="assessment_options_valid",
                passed=opt_ok,
                detail="Distinct options and valid answer key verified." if opt_ok else "Invalid MCQ options or answer index.",
            )
        )

    valid = (
        schema_valid
        and simulation_succeeded
        and reference_passed
        and (starter_fails_as_expected is not False)
    )
    return ChallengeValidationReport(
        valid=valid,
        schema_valid=schema_valid,
        simulation_succeeded=simulation_succeeded,
        reference_passed=reference_passed,
        starter_fails_as_expected=starter_fails_as_expected,
        checks=checks,
    )


def _select_concept_and_difficulty(
    request: GenerateChallengeRequest,
    states: list[ConceptMasteryState] | None,
    misconceptions: list[MisconceptionDiagnosis] | None,
) -> tuple[str, int]:
    if request.concept_id is not None:
        if request.concept_id not in CONCEPTS_BY_ID:
            raise PlatformError("not_found", f"Concept '{request.concept_id}' not found.", status_code=404)
        cid = request.concept_id
        state_match = next((s for s in (states or []) if s.concept_id == cid), None)
    elif states:
        unlocked = [s for s in states if s.prerequisites_met] or states
        mis_counts: dict[str, int] = {}
        for m in misconceptions or []:
            if not m.resolved:
                mis_counts[m.concept_id] = mis_counts.get(m.concept_id, 0) + 1
        ranked = sorted(
            unlocked,
            key=lambda s: (-mis_counts.get(s.concept_id, 0), s.mastery_score, s.level),
        )
        state_match = ranked[0]
        cid = state_match.concept_id
    else:
        cid = "qubits_and_states"
        state_match = None

    if request.difficulty is not None:
        difficulty = request.difficulty
    elif state_match is not None:
        if state_match.mastery_score < 0.40:
            difficulty = 1
        elif state_match.mastery_score < 0.65:
            difficulty = 2
        elif state_match.mastery_score < 0.85:
            difficulty = 3
        else:
            difficulty = 4
    else:
        difficulty = 1
    return cid, difficulty


def _maybe_generate_via_llm(
    concept_id: str,
    difficulty: int,
    category: ChallengeCategory,
) -> dict[str, Any] | None:
    """Optional LLM API hook if QORA_LLM_API_KEY and QORA_LLM_ENDPOINT are configured."""
    api_key = os.environ.get("QORA_LLM_API_KEY")
    endpoint = os.environ.get("QORA_LLM_ENDPOINT")
    if not api_key or not endpoint:
        return None
    payload = {
        "model": os.environ.get("QORA_LLM_MODEL", "gpt-4o-mini"),
        "messages": [
            {
                "role": "system",
                "content": (
                    "Return JSON with keys: title, prompt, hints (list[str]), "
                    "reference_circuit (Qora Circuit JSON), starter_circuit (Qora Circuit JSON), "
                    "target_probs_wire (dict[str, float])."
                ),
            },
            {
                "role": "user",
                "content": f"Create a quantum computing challenge for concept='{concept_id}', difficulty={difficulty}, category='{category}'.",
            },
        ],
        "temperature": 0.2,
    }
    try:
        req = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        )
        with urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        return dict(json.loads(content))
    except Exception:
        return None


def _synthesize_template_challenge(
    *,
    concept_id: str,
    difficulty: int,
    category: ChallengeCategory | None,
    rng: random.Random,
    task_id: str,
) -> tuple[InternalTaskSpec, Circuit | None, int | None]:
    """Deterministically synthesize a grounded quantum challenge for any of the 9 concepts."""
    chosen_category: ChallengeCategory = category or (
        "debugging" if difficulty == 2 and rng.random() < 0.35 else (
            "optimization" if concept_id == "circuit_optimization" else "circuit_construction"
        )
    )

    if chosen_category in {"mcq", "conceptual"}:
        # Exact Born-rule probability / gate effect MCQ verified against Qiskit math
        theta_choices = [
            ("pi/2", 0.5, 0.5),
            ("pi/3", 0.75, 0.25),
            ("2*pi/3", 0.25, 0.75),
        ]
        theta_label, p0, p1 = rng.choice(theta_choices)
        summary = TaskSpecSummary(
            task_id=task_id,
            title=f"Generated Probability Check ({CONCEPTS_BY_ID[concept_id].name})",
            concept_id=concept_id,
            secondary_concepts=[],
            difficulty=difficulty,
            task_type="assessment",
            category=chosen_category,
            prompt=(
                f"A single qubit starts in |0> and undergoes RY({theta_label}). "
                f"What are the measurement probabilities P(0) and P(1) in the Z basis?"
            ),
            hints=[
                "Use RY(theta)|0> = cos(theta/2)|0> + sin(theta/2)|1>.",
                "Square each amplitude: P(0) = cos^2(theta/2), P(1) = sin^2(theta/2).",
            ],
            estimated_minutes=3,
            assessment_options=[
                f"P(0) = {p0:.2f}, P(1) = {p1:.2f}",
                f"P(0) = {p1:.2f}, P(1) = {p0:.2f}" if p0 != p1 else "P(0) = 1.00, P(1) = 0.00",
                "P(0) = 0.00, P(1) = 1.00",
                "P(0) = 0.90, P(1) = 0.10",
            ],
            source="template_generated",
            validated=True,
        )
        ver = TaskVerificationSpec(
            correct_option_index=0,
            distractor_misconceptions=((2, "measurement_determinism_fallacy"),),
            solution_explanation=f"For RY({theta_label})|0>, cos^2(theta/2)={p0:.2f} and sin^2(theta/2)={p1:.2f}.",
        )
        return InternalTaskSpec(summary=summary, verification=ver), None, 0

    if concept_id == "qubits_and_states":
        target_bits = rng.choice(["10", "01", "11"])
        gates: list[tuple[str, list[int], list[float], int]] = []
        if target_bits[0] == "1":
            gates.append(("x", [0], [], 0))
        if target_bits[1] == "1":
            gates.append(("x", [1], [], 0))
        starter = _make_circuit(2, 2, [], [(0, 0), (1, 1)], task_id)
        ref = _make_circuit(2, 2, gates, [(0, 0), (1, 1)], task_id)
        summary = TaskSpecSummary(
            task_id=task_id,
            title=f"Prepare 2-Qubit Basis State |{target_bits}>",
            concept_id=concept_id,
            secondary_concepts=["quantum_measurement"],
            difficulty=difficulty,
            task_type="circuit",
            category=chosen_category,
            prompt=f"Prepare the 2-qubit basis state |{target_bits}> (with q[0] as the left bit) and measure both qubits.",
            hints=[
                f"Apply X on wire q[0] if the left bit is 1, and on q[1] if the right bit is 1.",
                "Ensure both qubits are measured into c[0] and c[1].",
            ],
            estimated_minutes=3,
            starter_circuit=starter,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_state_wire={target_bits: 1.0},
            target_probs_wire={target_bits: 1.0},
            num_qubits=2,
            require_measurement=True,
            required_gates=("x",),
            solution_explanation=f"Applying X gates matching |{target_bits}> maps |00> directly to |{target_bits}>.",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    if concept_id == "superposition":
        use_minus = difficulty >= 2
        target_state = {"0": _INV_SQRT2, "1": -_INV_SQRT2 if use_minus else _INV_SQRT2}
        ref_gates: list[tuple[str, list[int], list[float], int]] = (
            [("x", [0], [], 0), ("h", [0], [], 1)] if use_minus else [("h", [0], [], 0)]
        )
        starter_gates: list[tuple[str, list[int], list[float], int]] = (
            [("h", [0], [], 0), ("x", [0], [], 1)] if chosen_category == "debugging" and use_minus else []
        )
        ref = _make_circuit(1, 1, ref_gates, [(0, 0)], task_id)
        starter = _make_circuit(1, 1, starter_gates, [(0, 0)], task_id)
        label = "|->" if use_minus else "|+>"
        summary = TaskSpecSummary(
            task_id=task_id,
            title=f"Synthesize Superposition State {label}",
            concept_id=concept_id,
            secondary_concepts=[],
            difficulty=difficulty,
            task_type="circuit",
            category=chosen_category,
            prompt=f"Build a 1-qubit circuit preparing {label} and measure q[0] -> c[0].",
            hints=[
                "H|0> = |+> and H|1> = |->.",
                "Check gate order carefully: X then H produces |->.",
            ],
            estimated_minutes=4,
            starter_circuit=starter,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_state_wire=target_state,
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h",),
            solution_explanation=f"Executing the Hadamard preparation produces {label} with balanced 50/50 probabilities.",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    if concept_id in {"quantum_measurement", "quantum_gates"}:
        angle_opts = [
            (2.0 * math.pi / 3.0, 0.25, 0.75, "2*pi/3 (~2.094)"),
            (math.pi / 3.0, 0.75, 0.25, "pi/3 (~1.047)"),
        ]
        theta, p0, p1, theta_desc = rng.choice(angle_opts)
        ref = _make_circuit(1, 1, [("ry", [0], [theta], 0)], [(0, 0)], task_id)
        starter = _make_circuit(1, 1, [], [(0, 0)], task_id)
        summary = TaskSpecSummary(
            task_id=task_id,
            title=f"Target Born Probabilities P(0)={p0:.2f}, P(1)={p1:.2f}",
            concept_id=concept_id,
            secondary_concepts=["superposition"],
            difficulty=max(2, difficulty),
            task_type="circuit",
            category="probability",
            prompt=f"Use an RY rotation on q[0] so measuring produces P(0)={p0:.2f} and P(1)={p1:.2f}. Measure q[0] -> c[0].",
            hints=[
                "RY(theta)|0> has P(0)=cos^2(theta/2) and P(1)=sin^2(theta/2).",
                f"Try angle theta = {theta_desc} radians.",
            ],
            estimated_minutes=5,
            starter_circuit=starter,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_probs_wire={"0": p0, "1": p1},
            num_qubits=1,
            require_measurement=True,
            required_gates=("ry",),
            solution_explanation=f"RY({theta_desc}) achieves exact Born probabilities ({p0:.2f}, {p1:.2f}).",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    if concept_id == "quantum_circuits":
        # Debugging challenge with reversed CX control/target
        ref = _make_circuit(2, 2, [("x", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], task_id)
        buggy = _make_circuit(2, 2, [("x", [0], [], 0), ("cx", [1, 0], [], 1)], [(0, 0), (1, 1)], task_id)
        summary = TaskSpecSummary(
            task_id=task_id,
            title="Repair Reversed CNOT Wiring",
            concept_id=concept_id,
            secondary_concepts=["quantum_gates"],
            difficulty=difficulty,
            task_type="circuit",
            category="debugging",
            prompt=(
                "The starter circuit prepares q[0]=1 via X(0) and then runs CX(1, 0), which accidentally uses q[1]=0 as control! "
                "Fix the circuit to prepare |11>."
            ),
            hints=[
                "Because q[1]=0, CX(1, 0) never fires.",
                "Replace CX(1, 0) with CX(0, 1) so q[0] controls q[1].",
            ],
            estimated_minutes=4,
            starter_circuit=buggy,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_state_wire={"11": 1.0},
            target_probs_wire={"11": 1.0},
            num_qubits=2,
            require_measurement=True,
            required_gates=("cx",),
            solution_explanation="Setting q[0] as control and q[1] as target flips q[1] to produce |11>.",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    if concept_id == "entanglement":
        bell_variants: list[
            tuple[
                str,
                dict[str, complex],
                dict[str, float],
                list[tuple[str, list[int], list[float], int]],
            ]
        ] = [
            ("Phi+", {"00": _INV_SQRT2, "11": _INV_SQRT2}, {"00": 0.5, "11": 0.5}, [("h", [0], [], 0), ("cx", [0, 1], [], 1)]),
            ("Phi-", {"00": _INV_SQRT2, "11": -_INV_SQRT2}, {"00": 0.5, "11": 0.5}, [("x", [0], [], 0), ("h", [0], [], 1), ("cx", [0, 1], [], 2)]),
            ("Psi+", {"01": _INV_SQRT2, "10": _INV_SQRT2}, {"01": 0.5, "10": 0.5}, [("h", [0], [], 0), ("x", [1], [], 0), ("cx", [0, 1], [], 1)]),
        ]
        name_b, target_sv, target_p, ref_g = rng.choice(bell_variants)
        starter_g: list[tuple[str, list[int], list[float], int]] = (
            [("cx", [0, 1], [], 0), ("h", [0], [], 1)] if chosen_category == "debugging" and name_b == "Phi+" else []
        )
        ref = _make_circuit(2, 2, ref_g, [(0, 0), (1, 1)], task_id)
        starter = _make_circuit(2, 2, starter_g, [(0, 0), (1, 1)], task_id)
        summary = TaskSpecSummary(
            task_id=task_id,
            title=f"Construct Entangled Bell State |{name_b}>",
            concept_id=concept_id,
            secondary_concepts=["superposition", "quantum_circuits"],
            difficulty=max(2, difficulty),
            task_type="circuit",
            category=chosen_category,
            prompt=f"Create the Bell state |{name_b}> on 2 qubits and measure both qubits.",
            hints=[
                "Start by placing control q[0] in superposition (|+> or |->).",
                "Entangle with CX(0, 1), and apply X(1) if anti-correlated outcomes (01/10) are needed.",
            ],
            estimated_minutes=5,
            starter_circuit=starter,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_state_wire=target_sv,
            target_probs_wire=target_p,
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation=f"Preparing the control superposition before CX(0, 1) generates |{name_b}>.",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    if concept_id == "quantum_interference":
        ref = _make_circuit(1, 1, [("h", [0], [], 0), ("z", [0], [], 1), ("h", [0], [], 2)], [(0, 0)], task_id)
        starter = _make_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], task_id)
        summary = TaskSpecSummary(
            task_id=task_id,
            title="Synthesize Phase-Flip Interference Circuit",
            concept_id=concept_id,
            secondary_concepts=["superposition"],
            difficulty=max(2, difficulty),
            task_type="circuit",
            category="gate_exercise",
            prompt="Transform |0> to |1> using interference (H and Z gates only; X gate is forbidden) and measure q[0].",
            hints=[
                "Use Z in the Hadamard basis: H -> Z -> H.",
                "Do not place an X gate.",
            ],
            estimated_minutes=5,
            starter_circuit=starter,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_state_wire={"1": 1.0},
            target_probs_wire={"1": 1.0},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h", "z"),
            forbidden_gates=("x",),
            solution_explanation="HZH implements X purely through phase interference.",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    if concept_id == "quantum_algorithms":
        ref = _make_circuit(
            3, 3, [("x", [0], [], 0), ("h", [0], [], 1), ("cx", [0, 1], [], 2), ("cx", [0, 2], [], 3)], [(0, 0), (1, 1), (2, 2)], task_id
        )
        starter = _make_circuit(3, 3, [], [(0, 0), (1, 1), (2, 2)], task_id)
        summary = TaskSpecSummary(
            task_id=task_id,
            title="Build Anti-Phase 3-Qubit GHZ- State",
            concept_id=concept_id,
            secondary_concepts=["entanglement"],
            difficulty=max(3, difficulty),
            task_type="circuit",
            category="algorithm",
            prompt="Prepare the 3-qubit state (|000> - |111>)/sqrt(2) and measure all 3 qubits.",
            hints=[
                "Start q[0] in |-> (X then H) before cascading CX(0, 1) and CX(0, 2).",
                "Verify both |000> and |111> carry opposite phase signs.",
            ],
            estimated_minutes=6,
            starter_circuit=starter,
            source="template_generated",
        )
        ver = TaskVerificationSpec(
            target_state_wire={"000": _INV_SQRT2, "111": -_INV_SQRT2},
            target_probs_wire={"000": 0.5, "111": 0.5},
            num_qubits=3,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation="Initializing q[0] in |-> before CX(0,1) and CX(0,2) produces (|000> - |111>)/sqrt(2).",
        )
        return InternalTaskSpec(summary=summary, verification=ver), ref, None

    # circuit_optimization
    ref = _make_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], task_id)
    bloated = _make_circuit(
        1, 1, [("z", [0], [], 0), ("z", [0], [], 1), ("h", [0], [], 2), ("x", [0], [], 3), ("x", [0], [], 4)], [(0, 0)], task_id
    )
    summary = TaskSpecSummary(
        task_id=task_id,
        title="Compress Redundant Single-Qubit Gates",
        concept_id="circuit_optimization",
        secondary_concepts=["quantum_circuits"],
        difficulty=max(2, difficulty),
        task_type="circuit",
        category="optimization",
        prompt=(
            "Simplify the bloated circuit (Z-Z-H-X-X on q[0]) into an equivalent circuit preparing |+> "
            "using at most 2 gates (ideally 1 gate)."
        ),
        hints=[
            "Z*Z = I and X*X = I cancel directly; note X|+> = |+>!",
            "You can reduce the entire 5-gate sequence down to a single H(0) gate.",
        ],
        estimated_minutes=4,
        starter_circuit=bloated,
        source="template_generated",
    )
    ver = TaskVerificationSpec(
        target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
        target_probs_wire={"0": 0.5, "1": 0.5},
        num_qubits=1,
        require_measurement=True,
        max_gates=2,
        solution_explanation="Canceling Z^2=I and removing X on eigenstate |+> reduces 5 gates to H(0).",
    )
    return InternalTaskSpec(summary=summary, verification=ver), ref, None


def generate_validated_challenge(
    request: GenerateChallengeRequest,
    *,
    learner_states: list[ConceptMasteryState] | None = None,
    misconceptions: list[MisconceptionDiagnosis] | None = None,
) -> tuple[GeneratedChallengeRecord, InternalTaskSpec, str]:
    """Generate and deterministically validate a personalized challenge (returns record, internal spec, provider)."""
    concept_id, difficulty = _select_concept_and_difficulty(request, learner_states, misconceptions)
    seed = request.seed if request.seed is not None else random.randint(0, 2**31 - 1)
    rng = random.Random(seed)
    task_id = f"gen_{uuid.uuid4().hex[:10]}"

    provider = "deterministic"
    llm_candidate = (
        _maybe_generate_via_llm(concept_id, difficulty, request.category or "circuit_construction")
        if request.use_llm
        else None
    )

    internal_task: InternalTaskSpec | None = None
    reference_circuit: Circuit | None = None
    correct_idx: int | None = None

    if llm_candidate is not None:
        try:
            ref_c = Circuit.model_validate(llm_candidate["reference_circuit"])
            starter_c = (
                Circuit.model_validate(llm_candidate["starter_circuit"])
                if llm_candidate.get("starter_circuit")
                else None
            )
            probs = llm_candidate.get("target_probs_wire")
            summary = TaskSpecSummary(
                task_id=task_id,
                title=str(llm_candidate["title"]),
                concept_id=concept_id,
                secondary_concepts=[],
                difficulty=difficulty,
                task_type="circuit",
                category=request.category or "circuit_construction",
                prompt=str(llm_candidate["prompt"]),
                hints=[str(h) for h in llm_candidate.get("hints", [])],
                starter_circuit=starter_c,
                source="llm_generated",
                validated=False,
            )
            ver = TaskVerificationSpec(
                target_probs_wire={str(k): float(v) for k, v in probs.items()} if isinstance(probs, dict) else None,
                num_qubits=ref_c.num_qubits,
                require_measurement=len(ref_c.measurements) > 0,
                solution_explanation="Validated LLM-generated quantum circuit challenge.",
            )
            candidate_task = InternalTaskSpec(summary=summary, verification=ver)
            report = validate_generated_challenge(
                task=candidate_task,
                reference_circuit=ref_c,
                starter_circuit=starter_c,
                correct_option_index=None,
            )
            if report.valid:
                internal_task = candidate_task
                reference_circuit = ref_c
                provider = "llm_validated"
        except Exception:
            internal_task = None

    if internal_task is None:
        internal_task, reference_circuit, correct_idx = _synthesize_template_challenge(
            concept_id=concept_id,
            difficulty=difficulty,
            category=request.category,
            rng=rng,
            task_id=task_id,
        )

    report = validate_generated_challenge(
        task=internal_task,
        reference_circuit=reference_circuit,
        starter_circuit=internal_task.summary.starter_circuit,
        correct_option_index=correct_idx,
    )
    if not report.valid:
        raise PlatformError(
            "backend_unavailable",
            "Generated challenge failed deterministic simulator validation.",
            status_code=503,
        )

    validated_summary = internal_task.summary.model_copy(update={"validated": True})
    validated_internal = InternalTaskSpec(summary=validated_summary, verification=internal_task.verification)
    record = GeneratedChallengeRecord(
        challenge=validated_summary,
        reference_circuit=reference_circuit,
        correct_option_index=correct_idx,
        solution_explanation=internal_task.verification.solution_explanation,
        validation=report,
        created_for_learner_id=request.learner_id,
        created_at=utc_now_iso(),
    )
    return record, validated_internal, provider


def validate_custom_challenge_request(req: ValidateChallengeRequest) -> ChallengeValidationReport:
    """Validate an externally proposed challenge specification using Qiskit & AerSimulator."""
    if req.concept_id not in CONCEPTS_BY_ID:
        raise PlatformError("not_found", f"Concept '{req.concept_id}' not found.", status_code=404)

    target_state: dict[str, complex] | None = None
    if req.target_state_wire is not None:
        target_state = {
            bits: complex(pair[0], pair[1] if len(pair) > 1 else 0.0)
            for bits, pair in req.target_state_wire.items()
        }

    summary = TaskSpecSummary(
        task_id="validate_preview",
        title=req.title,
        concept_id=req.concept_id,
        secondary_concepts=[],
        difficulty=req.difficulty,
        task_type=req.task_type,
        category=req.category,
        prompt=req.prompt,
        hints=req.hints,
        starter_circuit=req.starter_circuit,
        assessment_options=req.assessment_options,
        source="llm_generated",
        validated=False,
    )
    ver = TaskVerificationSpec(
        target_state_wire=target_state,
        target_probs_wire=req.target_probs_wire,
        num_qubits=req.reference_circuit.num_qubits if req.reference_circuit else None,
        require_measurement=bool(req.reference_circuit and req.reference_circuit.measurements),
        required_gates=tuple(g.lower() for g in req.required_gates),
        forbidden_gates=tuple(g.lower() for g in req.forbidden_gates),
        max_gates=req.max_gates,
        max_cnots=req.max_cnots,
        correct_option_index=req.correct_option_index,
        solution_explanation="Custom challenge validation.",
    )
    return validate_generated_challenge(
        task=InternalTaskSpec(summary=summary, verification=ver),
        reference_circuit=req.reference_circuit,
        starter_circuit=req.starter_circuit,
        correct_option_index=req.correct_option_index,
    )
