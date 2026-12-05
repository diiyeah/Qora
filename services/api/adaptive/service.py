"""Application service orchestrating grading, misconception detection, mastery updates, recommendations, and challenge generation."""

import uuid

from packages.schema.adaptive import (
    AnalyticsDashboardResponse,
    AttemptRecord,
    AttemptSubmissionResponse,
    ConceptMasteryState,
    DifficultyPerformanceStat,
    GenerateChallengeRequest,
    GeneratedChallengeRecord,
    MasteryHistoryPoint,
    RecommendationResponse,
    SubmitAttemptRequest,
)
from services.api.adaptive.challenges import generate_validated_challenge
from services.api.adaptive.curriculum import (
    CONCEPTS_BY_ID,
    TASKS_BY_ID,
    InternalTaskSpec,
)
from services.api.adaptive.grader import evaluate_attempt_submission
from services.api.adaptive.mastery import RuleBasedMasteryEngine, utc_now_iso
from services.api.adaptive.misconceptions import detect_misconceptions
from services.api.adaptive.recommend import RuleBasedRecommender
from services.api.adaptive.storage import LearnerStorage, _refresh_prerequisites_met
from services.api.errors import PlatformError


class AdaptiveLearningService:
    """Coordinates persistent learner storage, misconception diagnosis, mastery, recommendations, and challenges."""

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

        misconceptions = detect_misconceptions(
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
                hints_used=request.hints_used,
                concept_weight=weight,
                submitted_at=submitted_at,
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
            hints_used=request.hints_used,
            duration_seconds=request.duration_seconds,
            circuit=evaluated_circuit,
            updated_states=synced_updated_only,
            mastery_before=mastery_before,
            mastery_after=mastery_after,
            mastery_traces=traces,
            misconceptions=misconceptions,
        )

        if misconceptions:
            self.storage.log_ai_interaction(
                learner_id=learner_id,
                interaction_type="misconception_diagnosis",
                provider="deterministic_quantum_counterfactual",
                prompt_summary=f"task={task.summary.task_id}, attempt={attempt_id}",
                response_payload={
                    "misconceptions": [m.model_dump(mode="json") for m in misconceptions]
                },
            )

        attempts = self.storage.get_attempts(learner_id, limit=500)
        active_mis = self.storage.get_misconceptions(learner_id, include_resolved=False)
        extra_tasks = self.storage.list_generated_tasks(learner_id=learner_id)
        recommendations = self.recommender.recommend(
            learner_id=learner_id,
            mastery_states=all_updated,
            attempts=attempts,
            misconceptions=active_mis,
            extra_tasks=extra_tasks,
            limit=5,
            as_of=submitted_at,
        )
        self.storage.save_recommendation_log(recommendations, all_updated)

        return AttemptSubmissionResponse(
            attempt=attempt_record,
            updated_mastery=all_updated,
            recommendations=recommendations,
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
        extra_tasks = self.storage.list_generated_tasks(learner_id=learner_id)
        recommendation = self.recommender.recommend(
            learner_id=learner_id,
            mastery_states=states,
            attempts=attempts,
            misconceptions=active_mis,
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
        return record

    def get_analytics_dashboard(self, learner_id: str) -> AnalyticsDashboardResponse:
        profile = self.storage.get_learner_profile(learner_id)
        attempts = self.storage.get_attempts(learner_id, limit=500)
        active_mis = self.storage.get_misconceptions(learner_id, include_resolved=False)
        recs = self.get_recommendations(learner_id, limit=5, persist=False)

        # Performance by difficulty 1..4
        diff_buckets: dict[int, list[AttemptRecord]] = {1: [], 2: [], 3: [], 4: []}
        for att in attempts:
            try:
                diff = self.resolve_task(att.task_id).summary.difficulty
            except PlatformError:
                diff = 2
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

        # Reconstruct overall mastery timeline across attempts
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
            overall_accuracy=profile.accuracy,
            overall_mastery_percent=profile.overall_mastery_percent,
            avg_duration_seconds=avg_duration,
            total_hints_used=profile.total_hints_used,
            strong_concepts=strong,
            weak_concepts=weak,
            concept_mastery=profile.concept_mastery,
            performance_by_difficulty=perf_by_diff,
            mastery_timeline=timeline,
            active_misconceptions=active_mis,
            recent_attempts=list(reversed(attempts[-15:])),
            recommendations=recs.items,
        )
