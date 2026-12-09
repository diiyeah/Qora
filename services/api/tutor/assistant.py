"""Circuit-aware deterministic quantum tutor receiving circuit, metrics, lesson, and learner mastery context (Feature Group C1)."""

from typing import Any

from packages.schema.adaptive import (
    ConceptMasteryState,
    GateExplanationStep,
    MisconceptionDiagnosis,
    TutorAskRequest,
    TutorAskResponse,
)
from packages.schema.models import Circuit
from services.api.adaptive.curriculum import CONCEPTS_BY_ID, InternalTaskSpec
from services.api.adaptive.grader import compile_code_to_circuit
from services.api.adaptive.lessons import LESSONS_BY_CONCEPT, LESSONS_BY_ID
from services.api.analyze.metrics import analyze_circuit
from services.api.simulate.runner import simulate_arbitrary_circuit
from services.api.tutor.explainer import build_step_explanations
from services.api.tutor.provider import get_llm_provider


def answer_tutor_question(
    request: TutorAskRequest,
    *,
    task: InternalTaskSpec | None = None,
    learner_states: list[ConceptMasteryState] | None = None,
    active_misconceptions: list[MisconceptionDiagnosis] | None = None,
) -> TutorAskResponse:
    """Answer a learner question grounded in actual circuit execution, lesson formulas, and mastery state."""
    circuit: Circuit | None = request.circuit
    compile_error: str | None = None
    if circuit is None and request.code:
        try:
            circuit = compile_code_to_circuit(request.code, task_id=request.task_id)
        except Exception as exc:
            compile_error = str(exc)

    lesson = LESSONS_BY_ID.get(request.lesson_id) if request.lesson_id else None
    if lesson is None and task is not None:
        lesson = LESSONS_BY_CONCEPT.get(task.summary.concept_id)

    metrics: dict[str, Any] | None = None
    probs: dict[str, float] | None = None
    steps: list[GateExplanationStep] = []
    detected_issues: list[str] = []
    next_steps: list[str] = []

    if compile_error is not None:
        detected_issues.append(f"Sandbox code error: {compile_error}")

    if circuit is not None:
        metrics = analyze_circuit(circuit)["metrics"]
        sim_out = simulate_arbitrary_circuit(circuit, backend="aer", shots=1024, seed=42, include_per_gate_states=True)
        probs = sim_out["ideal_probabilities"]
        steps, _, _ = build_step_explanations(circuit)

        if len(circuit.gates) == 0:
            detected_issues.append("The circuit currently contains zero gates, so qubits remain in |0...0>.")
        if circuit.num_clbits > 0 and len(circuit.measurements) == 0:
            detected_issues.append("No measurement operations are placed yet; add measurements to record classical shot counts.")

        # Check entanglement purity on multi-qubit circuits
        if circuit.num_qubits >= 2 and steps:
            last_bloch = steps[-1].bloch_vectors
            if all(b["r"] > 0.98 for b in last_bloch):
                detected_issues.append("All single-qubit reduced states remain pure (r=1.0), meaning this circuit produces a separable product state (not entangled).")

    # Incorporate learner mastery & misconception context (strictly NO hidden test/solution leaks!)
    mastery_note = ""
    if learner_states:
        target_cid = task.summary.concept_id if task else (lesson.concept_id if lesson else None)
        if target_cid:
            st = next((s for s in learner_states if s.concept_id == target_cid), None)
            if st is not None:
                mastery_note = (
                    f"Your current mastery on {st.concept_name} is {st.mastery_percent}% "
                    f"({st.status_label}; recommended difficulty: {st.recommended_difficulty_tier})."
                )
        weak = [s for s in learner_states if s.attempt_count > 0 and s.mastery_score < 0.50]
        if weak and not mastery_note:
            mastery_note = f"Focus concept needing reinforcement: {weak[0].concept_name} ({weak[0].mastery_percent}%)."

    if active_misconceptions:
        top_mis = active_misconceptions[0]
        detected_issues.append(f"Recent misconception ({top_mis.title}): {top_mis.corrective_explanation}")
        if top_mis.recommended_task_id:
            next_steps.append(f"Practice corrective exercise '{top_mis.recommended_task_id}'.")

    # Compose deterministic technical response grounded in question + simulator context
    q_lower = request.question.lower()
    sections: list[str] = []

    if compile_error:
        sections.append(f"Code Issue: {compile_error}")
    if circuit is not None and probs is not None and metrics is not None:
        prob_str = ", ".join(f"|{k}>: {v * 100:.1f}%" for k, v in sorted(probs.items(), key=lambda kv: -kv[1])[:4])
        sections.append(
            f"Simulator Analysis ({circuit.num_qubits} qubits, {metrics['total_gates']} gates, "
            f"CNOTs={metrics['cnot_count']}, depth={metrics['depth']}): ideal state probabilities are {prob_str}."
        )
        if steps:
            if "why" in q_lower or "step" in q_lower or "explain" in q_lower or "how" in q_lower:
                trace_lines = [
                    f"Step {s.step} ({s.gate.upper()} on q{s.qubits}): {s.purpose} State -> {s.state_after_summary}"
                    for s in steps[:6]
                ]
                sections.append("Gate-by-Gate Execution:\n" + "\n".join(trace_lines))
    if lesson is not None:
        formulas_str = "; ".join(f"{f.title}: {f.expression}" for f in lesson.mathematical_formulas[:2])
        sections.append(f"Lesson Concept ({lesson.title}): {lesson.concept_explanation} Key math: {formulas_str}")
        next_steps.append(f"Review interactive experiment '{lesson.interactive_experiment_id}' in Lesson '{lesson.title}'.")
    elif task is not None and task.summary.concept_id in CONCEPTS_BY_ID:
        concept = CONCEPTS_BY_ID[task.summary.concept_id]
        sections.append(f"Concept Context ({concept.name}): {concept.description}")

    if task is not None:
        sections.append(
            f"Challenge Guidance ({task.summary.title}): Expected behavior is {task.summary.expected_behavior or task.summary.prompt} "
            "Use the progressive Hint button if you need step-by-step guidance."
        )
    if mastery_note:
        sections.append(mastery_note)
    if detected_issues:
        sections.append("Observed Diagnostics:\n- " + "\n- ".join(detected_issues))
    if not sections:
        sections.append(
            "Ask about a specific gate, circuit, or lesson concept, and include your current circuit or code so I can run deterministic simulator diagnostics."
        )

    deterministic_answer = "\n\n".join(sections)
    provider = get_llm_provider(use_llm=request.use_llm)
    final_answer, provider_name = provider.enhance_text(
        system_prompt=(
            "You are QORA's quantum computing tutor. Explain clearly using only the verified simulator context and lesson facts. "
            "Never reveal complete challenge solutions."
        ),
        user_prompt=f"Learner question: {request.question}",
        deterministic_answer=deterministic_answer,
    )

    return TutorAskResponse(
        answer=final_answer,
        provider=provider_name,
        circuit_metrics=metrics,
        probabilities=probs,
        step_by_step=steps,
        detected_issues=detected_issues,
        suggested_next_steps=next_steps,
    )
