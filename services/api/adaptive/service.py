"""Application service orchestrating lessons, grading, hints, misconceptions, mastery, recommendations, and challenges."""

import time
import uuid

from packages.schema.adaptive import (
    AnalyticsDashboardResponse,
    AttemptRecord,
    AttemptSubmissionResponse,
    ConceptMasteryState,
    DifficultyPerformanceStat,
    EvaluationFeedback,
    ExplainCircuitRequest,
    ExplainCircuitResponse,
    GenerateChallengeRequest,
    GeneratedChallengeRecord,
    HintRequest,
    HintResponse,
    LessonListItem,
    LessonProgressUpdateRequest,
    LessonProgressUpdateResponse,
    MasteryHistoryPoint,
    RecommendationResponse,
    RepairCircuitRequest,
    RepairCircuitResponse,
    SolutionResponse,
    SubmitAttemptRequest,
    TutorAskRequest,
    TutorAskResponse,
)
from packages.schema.models import Circuit
from services.api.adaptive.challenges import generate_validated_challenge
from services.api.adaptive.curriculum import (
    CONCEPTS_BY_ID,
    TASKS_BY_ID,
    InternalTaskSpec,
)
from services.api.adaptive.grader import compile_code_to_circuit, evaluate_attempt_submission
from services.api.adaptive.lessons import LESSONS, LESSONS_BY_ID
from services.api.adaptive.mastery import RuleBasedMasteryEngine, utc_now_iso
from services.api.adaptive.misconceptions import detect_misconceptions_with_status
from services.api.adaptive.recommend import RuleBasedRecommender
from services.api.adaptive.storage import LearnerStorage, _refresh_prerequisites_met
from services.api.convert.qiskit import schema_to_code
from services.api.errors import PlatformError
from services.api.tutor.assistant import answer_tutor_question
from services.api.tutor.explainer import explain_circuit
from services.api.tutor.provider import get_llm_provider
from services.api.tutor.repair import repair_circuit_with_stats


class AdaptiveLearningService:
    """Coordinates persistent learner storage, lessons, hints, misconception diagnosis, mastery, recommendations, and tutor."""

    def __init__(
        self,
        storage: LearnerStorage | None = None,
        mastery_engine: RuleBasedMasteryEngine | None = None,
        recommender: RuleBasedRecommender | None = None,
    ) -> None:
        self.storage = storage or LearnerStorage()
        self.mastery_engine = mastery_engine or RuleBasedMasteryEngine()
        self.recommender = recommender or RuleBasedRecommender(self.mastery_engine)

    def resolve_task(self, task_id: str) -> InternalTaskSpec:
        if task_id in TASKS_BY_ID:
            return TASKS_BY_ID[task_id]
        generated = self.storage.get_generated_task(task_id)
        if generated is not None:
            return generated
        raise PlatformError("not_found", f"Task '{task_id}' not found.", status_code=404)

    # --- Lessons (Feature Group A1) ---

    def list_lessons_with_progress(self, learner_id: str | None = None) -> list[LessonListItem]:
        prog_map = self.storage.get_lesson_progress_map(learner_id) if learner_id else {}
        return [
            LessonListItem(
                lesson=lesson.to_public(),
                progress=prog_map.get(lesson.lesson_id) if learner_id else None,
            )
            for lesson in LESSONS
        ]

    def get_lesson_detail(self, lesson_id: str, learner_id: str | None = None) -> LessonListItem:
        lesson = LESSONS_BY_ID.get(lesson_id)
        if lesson is None:
            raise PlatformError("not_found", f"Lesson '{lesson_id}' not found.", status_code=404)
        prog = self.storage.get_lesson_progress_map(learner_id).get(lesson_id) if learner_id else None
        return LessonListItem(lesson=lesson.to_public(), progress=prog)

    def update_lesson_progress(
        self,
        lesson_id: str,
        learner_id: str,
        request: LessonProgressUpdateRequest,
    ) -> LessonProgressUpdateResponse:
        lesson = LESSONS_BY_ID.get(lesson_id)
        if lesson is None:
            raise PlatformError("not_found", f"Lesson '{lesson_id}' not found.", status_code=404)

        quiz_feedback: list[dict[str, object]] = []
        quiz_score: float | None = None
        if request.quiz_answers is not None and lesson.quiz_questions:
            correct_cnt = 0
            for q in lesson.quiz_questions:
                selected = request.quiz_answers.get(q.question_id)
                is_ok = selected == q.correct_index
                if is_ok:
                    correct_cnt += 1
                quiz_feedback.append(
                    {
                        "question_id": q.question_id,
                        "passed": is_ok,
                        "explanation": q.explanation,
                    }
                )
            quiz_score = round(correct_cnt / len(lesson.quiz_questions), 4)

        progress = self.storage.upsert_lesson_progress(
            learner_id=learner_id,
            lesson_id=lesson_id,
            stage=request.stage,
            quiz_score=quiz_score,
        )

        mastery_delta = 0.0
        # Passing a lesson quiz updates concept mastery gently via the rule-based engine
        if request.stage == "quiz" and quiz_score is not None:
            states = self.storage.get_concept_mastery_states(learner_id)
            state_map = {s.concept_id: s for s in states}
            prior = state_map[lesson.concept_id]
            passed_quiz = quiz_score >= 0.5
            now_iso = utc_now_iso()
            updated_state, trace = self.mastery_engine.update_concept_state(
                prior,
                passed=passed_quiz,
                raw_score=quiz_score,
                difficulty=1,
                hints_used=0,
                concept_weight=0.45,
                submitted_at=now_iso,
            )
            mastery_delta = round(updated_state.mastery_score - prior.mastery_score, 4)
            state_map[lesson.concept_id] = updated_state
            all_updated = _refresh_prerequisites_met(
                [state_map[s.concept_id] for s in states],
                prereq_threshold=self.mastery_engine.config.prereq_mastery_threshold,
            )
            self.storage.record_attempt(
                learner_id=learner_id,
                task_id=lesson.lesson_id,
                primary_concept_id=lesson.concept_id,
                concept_ids=[lesson.concept_id],
                submitted_at=now_iso,
                evaluation=self._lesson_quiz_evaluation(passed_quiz, quiz_score),
                hints_used=0,
                duration_seconds=30.0,
                circuit=None,
                updated_states=[next(s for s in all_updated if s.concept_id == lesson.concept_id)],
                mastery_before={lesson.concept_id: prior.mastery_score},
                mastery_after={lesson.concept_id: updated_state.mastery_score},
                mastery_traces=[trace],
                diagnosis_status="passed" if passed_quiz else "insufficient_evidence",
            )

        return LessonProgressUpdateResponse(
            progress=progress,
            quiz_feedback=quiz_feedback,
            mastery_delta=mastery_delta,
        )

    def _lesson_quiz_evaluation(self, passed: bool, score: float) -> EvaluationFeedback:
        return EvaluationFeedback(
            passed=passed,
            score=score,
            max_score=100.0,
            earned_points=round(score * 100.0, 2),
            submission_type="assessment",
            feedback="Lesson knowledge check completed.",
        )

    # --- Progressive Hints & Gated Solution (Feature Groups B2 & B3) ---

    def request_hint(self, task_id: str, request: HintRequest) -> HintResponse:
        task = self.resolve_task(task_id)
        hints = task.summary.hints
        if not hints:
            raise PlatformError("not_found", f"No hints configured for '{task_id}'.", status_code=404)
        idx = min(len(hints), max(1, request.level)) - 1
        raw_hint = hints[idx]

        provider = get_llm_provider(use_llm=request.use_llm)
        hint_text, provider_name = provider.enhance_text(
            system_prompt=(
                "Rephrase this quantum computing hint clearly for a learner. "
                "Do NOT invent new gates or reveal a full solution circuit."
            ),
            user_prompt=f"Challenge: {task.summary.title} ({task.summary.prompt}) | Hint level {request.level}",
            deterministic_answer=raw_hint,
        )

        hints_used_total = request.level
        if request.learner_id is not None:
            hints_used_total = self.storage.record_hint_request(
                learner_id=request.learner_id,
                task_id=task_id,
                hint_level=request.level,
            )

        penalty_pct = round(
            min(
                self.mastery_engine.config.max_hint_penalty,
                hints_used_total * self.mastery_engine.config.hint_penalty_per_hint,
            )
            * 100
        )
        return HintResponse(
            task_id=task_id,
            level=idx + 1,
            total_levels=len(hints),
            hint_text=hint_text,
            hints_used_total=hints_used_total,
            score_penalty_percent=penalty_pct,
            provider=provider_name,
        )

    def reveal_solution(self, task_id: str, learner_id: str | None) -> SolutionResponse:
        task = self.resolve_task(task_id)
        # Gate solution access: require prior engagement (2+ attempts or 3 hints or already passed)
        unlocked = False
        if learner_id is not None:
            attempts = [a for a in self.storage.get_attempts(learner_id, limit=500) if a.task_id == task_id]
            max_hint = self.storage.get_max_hint_level_used(learner_id, task_id)
            if any(a.passed for a in attempts) or len(attempts) >= 2 or max_hint >= 3:
                unlocked = True
        if not unlocked:
            return SolutionResponse(
                task_id=task_id,
                unlocked=False,
                message="Solution remains locked until you request all 3 progressive hints or submit at least 2 attempts.",
            )

        ref_circuit = task.verification.reference_circuit
        probs = (
            {str(k): float(v) for k, v in task.verification.target_probs_wire.items()}
            if task.verification.target_probs_wire is not None
            else None
        )
        return SolutionResponse(
            task_id=task_id,
            unlocked=True,
            message="Reference solution unlocked.",
            solution_circuit=ref_circuit,
            solution_code=schema_to_code(ref_circuit) if ref_circuit is not None else None,
            expected_probabilities=probs,
            explanation=task.verification.solution_explanation,
        )

    # --- Attempts & Mastery ---

    def submit_attempt(
        self,
        learner_id: str,
        request: SubmitAttemptRequest,
    ) -> AttemptSubmissionResponse:
        task = self.resolve_task(request.task_id)
        current_states = self.storage.get_concept_mastery_states(learner_id)
        evaluation, evaluated_circuit = evaluate_attempt_submission(task, request)
        submitted_at = request.submitted_at or utc_now_iso()
        attempt_id = f"att_{uuid.uuid4().hex[:12]}"

        server_hints = self.storage.get_max_hint_level_used(learner_id, request.task_id)
        effective_hints = max(request.hints_used, server_hints)

        misconceptions, diagnosis_status = detect_misconceptions_with_status(
            task=task,
            evaluation=evaluation,
            circuit=evaluated_circuit,
            selected_option=request.selected_option,
            learner_id=learner_id,
            attempt_id=attempt_id,
            detected_at=submitted_at,
        )

        state_map: dict[str, ConceptMasteryState] = {s.concept_id: s for s in current_states}
        affected_weights: list[tuple[str, float]] = [(task.summary.concept_id, 1.0)]
        if evaluation.passed:
            for sec_id in task.summary.secondary_concepts:
                if sec_id in CONCEPTS_BY_ID and sec_id != task.summary.concept_id:
                    affected_weights.append(
                        (sec_id, self.mastery_engine.config.secondary_concept_weight)
                    )

        mastery_before: dict[str, float] = {}
        mastery_after: dict[str, float] = {}
        traces = []
        updated_only: list[ConceptMasteryState] = []

        for cid, weight in affected_weights:
            prior_state = state_map[cid]
            mastery_before[cid] = prior_state.mastery_score
            new_state, trace = self.mastery_engine.update_concept_state(
                prior_state,
                passed=evaluation.passed,
                raw_score=evaluation.score,
                difficulty=task.summary.difficulty,
                hints_used=effective_hints,
                concept_weight=weight,
                submitted_at=submitted_at,
                duration_seconds=request.duration_seconds,
            )
            state_map[cid] = new_state
            mastery_after[cid] = new_state.mastery_score
            traces.append(trace)
            updated_only.append(new_state)

        all_updated = _refresh_prerequisites_met(
            [state_map[s.concept_id] for s in current_states],
            prereq_threshold=self.mastery_engine.config.prereq_mastery_threshold,
        )
        refreshed_by_id = {s.concept_id: s for s in all_updated}
        synced_updated_only = [refreshed_by_id[s.concept_id] for s in updated_only]

        attempt_record: AttemptRecord = self.storage.record_attempt(
            attempt_id=attempt_id,
            learner_id=learner_id,
            task_id=task.summary.task_id,
            primary_concept_id=task.summary.concept_id,
            concept_ids=[cid for cid, _ in affected_weights],
            submitted_at=submitted_at,
            evaluation=evaluation,
            hints_used=effective_hints,
            duration_seconds=request.duration_seconds,
            circuit=evaluated_circuit,
            updated_states=synced_updated_only,
            mastery_before=mastery_before,
            mastery_after=mastery_after,
            mastery_traces=traces,
            diagnosis_status=diagnosis_status,
            misconceptions=misconceptions,
            assessment_phase=request.assessment_phase,
        )

        if misconceptions or diagnosis_status in {"confirmed_misconception", "insufficient_evidence"}:
            self.storage.log_development_ai_event(
                learner_id=learner_id,
                event_type="diagnosis",
                task_id=task.summary.task_id,
                ai_diagnosis_category=(
                    misconceptions[0].misconception_code
                    if misconceptions
                    else diagnosis_status
                ),
                state_fidelity=evaluation.state_fidelity,
                measurement_tvd=evaluation.measurement_tvd,
                execution_outcome="success" if evaluation.passed else "rejected",
                provider="deterministic_quantum_counterfactual",
                created_at=submitted_at,
            )

        if misconceptions:
            self.storage.log_ai_interaction(
                learner_id=learner_id,
                interaction_type="misconception_diagnosis",
                provider="deterministic_quantum_counterfactual",
                prompt_summary=f"task={task.summary.task_id}, attempt={attempt_id}",
                response_payload={
                    "diagnosis_status": diagnosis_status,
                    "misconceptions": [m.model_dump(mode="json") for m in misconceptions],
                },
            )

        attempts = self.storage.get_attempts(learner_id, limit=500)
        active_mis = self.storage.get_misconceptions(learner_id, include_resolved=False)
        lesson_prog = self.storage.get_lesson_progress_map(learner_id)
        extra_tasks = self.storage.list_generated_tasks(learner_id=learner_id)
        recommendations = self.recommender.recommend(
            learner_id=learner_id,
            mastery_states=all_updated,
            attempts=attempts,
            misconceptions=active_mis,
            lesson_progress=lesson_prog,
            extra_tasks=extra_tasks,
            limit=5,
            as_of=submitted_at,
        )
        self.storage.save_recommendation_log(recommendations, all_updated)

        return AttemptSubmissionResponse(
            attempt=attempt_record,
            updated_mastery=all_updated,
            recommendations=recommendations,
            diagnosis_status=diagnosis_status,
            detected_misconceptions=misconceptions,
        )

    def get_recommendations(
        self,
        learner_id: str,
        *,
        limit: int = 5,
        persist: bool = True,
        as_of: str | None = None,
    ) -> RecommendationResponse:
        states = self.storage.get_concept_mastery_states(learner_id)
        attempts = self.storage.get_attempts(learner_id, limit=500)
        active_mis = self.storage.get_misconceptions(learner_id, include_resolved=False)
        lesson_prog = self.storage.get_lesson_progress_map(learner_id)
        extra_tasks = self.storage.list_generated_tasks(learner_id=learner_id)
        recommendation = self.recommender.recommend(
            learner_id=learner_id,
            mastery_states=states,
            attempts=attempts,
            misconceptions=active_mis,
            lesson_progress=lesson_prog,
            extra_tasks=extra_tasks,
            limit=limit,
            as_of=as_of,
        )
        if persist:
            self.storage.save_recommendation_log(recommendation, states)
        return recommendation

    def generate_challenge_for_learner(
        self,
        request: GenerateChallengeRequest,
    ) -> GeneratedChallengeRecord:
        states = None
        misconceptions = None
        if request.learner_id is not None:
            states = self.storage.get_concept_mastery_states(request.learner_id)
            misconceptions = self.storage.get_misconceptions(
                request.learner_id, include_resolved=False
            )

        record, internal_spec, provider = generate_validated_challenge(
            request,
            learner_states=states,
            misconceptions=misconceptions,
        )
        self.storage.save_generated_challenge(record, internal_spec)
        self.storage.log_ai_interaction(
            learner_id=request.learner_id,
            interaction_type="challenge_generation",
            provider=provider,
            prompt_summary=(
                f"concept={record.challenge.concept_id}, difficulty={record.challenge.difficulty}, "
                f"category={record.challenge.category}"
            ),
            response_payload={
                "task_id": record.challenge.task_id,
                "validated": record.validation.valid,
            },
        )
        self.storage.log_development_ai_event(
            learner_id=request.learner_id,
            event_type="challenge_generation",
            task_id=record.challenge.task_id,
            verified=record.validation.valid,
            gate_count_before=(
                len(internal_spec.verification.reference_circuit.gates)
                if internal_spec.verification.reference_circuit is not None
                else None
            ),
            execution_outcome="success" if record.validation.valid else "rejected",
            provider=provider,
        )
        return record

    # --- Tutor Service (Feature Group C) ---

    def explain_circuit_request(self, request: ExplainCircuitRequest) -> ExplainCircuitResponse:
        circuit: Circuit | None = request.circuit
        if circuit is None and request.code:
            circuit = compile_code_to_circuit(request.code, task_id=request.task_id)
        elif circuit is None and request.lesson_id:
            lesson = LESSONS_BY_ID.get(request.lesson_id)
            if lesson:
                circuit = lesson.demo_circuit
        elif circuit is None and request.task_id:
            task = self.resolve_task(request.task_id)
            circuit = task.summary.starter_circuit
        if circuit is None:
            raise PlatformError("syntax", "Provide a 'circuit', 'code', 'lesson_id', or 'task_id' with a circuit.")
        started = time.perf_counter()
        resp = explain_circuit(circuit, use_llm=request.use_llm)
        runtime_ms = round((time.perf_counter() - started) * 1000.0, 3)
        self.storage.log_development_ai_event(
            learner_id=None,
            event_type="explain",
            task_id=request.task_id,
            gate_count_before=int(resp.circuit_metrics.get("total_gates", len(circuit.gates))),
            depth_before=int(resp.circuit_metrics.get("depth", 0)),
            cnot_count_before=int(resp.circuit_metrics.get("cnot_count", 0)),
            execution_outcome="success",
            provider=resp.provider,
            runtime_ms=runtime_ms,
        )
        return resp

    def ask_tutor(self, request: TutorAskRequest) -> TutorAskResponse:
        task = None
        if request.task_id:
            try:
                task = self.resolve_task(request.task_id)
            except PlatformError:
                task = None

        states = None
        misconceptions = None
        if request.learner_id:
            try:
                states = self.storage.get_concept_mastery_states(request.learner_id)
                misconceptions = self.storage.get_misconceptions(request.learner_id, include_resolved=False)
            except PlatformError:
                pass

        started = time.perf_counter()
        resp = answer_tutor_question(
            request,
            task=task,
            learner_states=states,
            active_misconceptions=misconceptions,
        )
        runtime_ms = round((time.perf_counter() - started) * 1000.0, 3)
        self.storage.log_ai_interaction(
            learner_id=request.learner_id,
            interaction_type="tutor_ask",
            provider=resp.provider,
            prompt_summary=request.question[:180],
            response_payload={"detected_issues": resp.detected_issues},
        )
        self.storage.log_development_ai_event(
            learner_id=request.learner_id,
            event_type="diagnosis",
            task_id=request.task_id,
            ai_diagnosis_category=(
                misconceptions[0].misconception_code
                if misconceptions
                else ("detected_issue" if resp.detected_issues else "none")
            ),
            gate_count_before=(
                int(resp.circuit_metrics.get("total_gates", 0))
                if resp.circuit_metrics
                else None
            ),
            depth_before=(
                int(resp.circuit_metrics.get("depth", 0))
                if resp.circuit_metrics
                else None
            ),
            cnot_count_before=(
                int(resp.circuit_metrics.get("cnot_count", 0))
                if resp.circuit_metrics
                else None
            ),
            execution_outcome="success",
            provider=resp.provider,
            runtime_ms=runtime_ms,
        )
        return resp

    def repair_circuit_request(self, request: RepairCircuitRequest) -> RepairCircuitResponse:
        task = None
        if request.task_id:
            task = self.resolve_task(request.task_id)

        circuit: Circuit | None = request.circuit
        if circuit is None and request.code:
            circuit = compile_code_to_circuit(request.code, task_id=request.task_id)
        if circuit is None and task is not None:
            circuit = task.summary.starter_circuit
        if circuit is None:
            raise PlatformError("syntax", "Provide a 'circuit', 'code', or 'task_id' with a starter circuit.")

        started = time.perf_counter()
        resp, repair_stats = repair_circuit_with_stats(circuit, request, task=task)
        runtime_ms = round((time.perf_counter() - started) * 1000.0, 3)
        self.storage.log_ai_interaction(
            learner_id=request.learner_id,
            interaction_type="circuit_repair",
            provider=resp.provider,
            prompt_summary=f"mode={request.mode}, task={request.task_id or 'workspace'}",
            response_payload={
                "verified": resp.verified,
                "status": resp.status,
                "rules_applied": resp.rules_applied,
            },
        )
        m_before = resp.metrics_before or {}
        m_after = resp.metrics_after or {}
        is_opt = resp.mode_used == "optimize"
        self.storage.log_development_ai_event(
            learner_id=request.learner_id,
            event_type="optimization" if is_opt else "repair",
            task_id=request.task_id,
            circuit_id=circuit.metadata.task_id,
            repair_strategy="ai_assisted" if is_opt else "execution_guided",
            repair_status=resp.status,
            circuit_equivalent=(
                resp.state_fidelity >= 0.99
                if resp.state_fidelity is not None and (task is None or is_opt)
                else None
            ),
            task_correct=resp.verified if task is not None else None,
            verified=resp.verified,
            repair_iterations=int(repair_stats["candidates_evaluated"]),
            gate_count_before=(
                int(m_before["total_gates"]) if "total_gates" in m_before else len(circuit.gates)
            ),
            gate_count_after=(
                int(m_after["total_gates"])
                if "total_gates" in m_after
                else (len(resp.repaired_circuit.gates) if resp.repaired_circuit is not None else None)
            ),
            depth_before=(
                int(m_before["qiskit_depth"])
                if "qiskit_depth" in m_before
                else (int(m_before["depth"]) if "depth" in m_before else None)
            ),
            depth_after=(
                int(m_after["qiskit_depth"])
                if "qiskit_depth" in m_after
                else (int(m_after["depth"]) if "depth" in m_after else None)
            ),
            cnot_count_before=int(m_before["cnot_count"]) if "cnot_count" in m_before else None,
            cnot_count_after=int(m_after["cnot_count"]) if "cnot_count" in m_after else None,
            state_fidelity=resp.state_fidelity,
            measurement_tvd=resp.measurement_tvd,
            execution_outcome="success" if resp.verified else "rejected",
            backend="aer",
            runtime_ms=runtime_ms,
            provider=resp.provider,
        )
        return resp

    def get_analytics_dashboard(self, learner_id: str) -> AnalyticsDashboardResponse:
        profile = self.storage.get_learner_profile(learner_id)
        attempts = self.storage.get_attempts(learner_id, limit=500)
        active_mis = self.storage.get_misconceptions(learner_id, include_resolved=False)
        lesson_prog_map = self.storage.get_lesson_progress_map(learner_id)
        recs = self.get_recommendations(learner_id, limit=5, persist=False)

        diff_buckets: dict[int, list[AttemptRecord]] = {1: [], 2: [], 3: [], 4: []}
        for att in attempts:
            try:
                diff = self.resolve_task(att.task_id).summary.difficulty
            except PlatformError:
                diff = 1 if att.task_id.startswith("lesson_") else 2
            diff_buckets.setdefault(diff, []).append(att)

        perf_by_diff: list[DifficultyPerformanceStat] = []
        for d in (1, 2, 3, 4):
            bucket = diff_buckets.get(d, [])
            cnt = len(bucket)
            passed_cnt = sum(1 for a in bucket if a.passed)
            avg_dur = round(sum(a.duration_seconds for a in bucket) / cnt, 2) if cnt else 0.0
            perf_by_diff.append(
                DifficultyPerformanceStat(
                    difficulty=d,
                    attempts=cnt,
                    passed=passed_cnt,
                    accuracy=round(passed_cnt / cnt, 4) if cnt else 0.0,
                    avg_duration_seconds=avg_dur,
                )
            )

        running_scores: dict[str, float] = {c_id: 0.0 for c_id in CONCEPTS_BY_ID}
        timeline: list[MasteryHistoryPoint] = []
        for idx, att in enumerate(attempts, start=1):
            for cid, score in att.mastery_after.items():
                if cid in running_scores:
                    running_scores[cid] = score
            avg_pct = round(100.0 * sum(running_scores.values()) / max(1, len(running_scores)))
            primary_pct = round(100.0 * running_scores.get(att.primary_concept_id, 0.0))
            timeline.append(
                MasteryHistoryPoint(
                    step=idx,
                    submitted_at=att.submitted_at,
                    task_id=att.task_id,
                    primary_concept_id=att.primary_concept_id,
                    passed=att.passed,
                    overall_mastery_percent=avg_pct,
                    primary_mastery_percent=primary_pct,
                )
            )

        strong = [s.concept_id for s in profile.concept_mastery if s.mastery_score >= 0.70]
        weak = [
            s.concept_id
            for s in profile.concept_mastery
            if s.attempt_count > 0 and s.mastery_score < 0.50
        ]
        avg_duration = (
            round(profile.total_time_seconds / profile.total_attempts, 2)
            if profile.total_attempts > 0
            else 0.0
        )

        return AnalyticsDashboardResponse(
            learner_id=profile.learner_id,
            display_name=profile.display_name,
            experience_level=profile.experience_level,
            total_attempts=profile.total_attempts,
            completed_challenges=profile.completed_challenges,
            completed_lessons=profile.completed_lessons,
            total_lessons=len(LESSONS),
            overall_accuracy=profile.accuracy,
            overall_mastery_percent=profile.overall_mastery_percent,
            avg_duration_seconds=avg_duration,
            total_hints_used=profile.total_hints_used,
            strong_concepts=strong,
            weak_concepts=weak,
            concept_mastery=profile.concept_mastery,
            lesson_progress=list(lesson_prog_map.values()),
            performance_by_difficulty=perf_by_diff,
            mastery_timeline=timeline,
            active_misconceptions=active_mis,
            recent_attempts=list(reversed(attempts[-15:])),
            recommendations=recs.items,
        )
