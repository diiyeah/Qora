"""Transparent rule-based recommender suggesting lessons, challenges, revisions, algorithm demos, and hints (Feature E3)."""

from datetime import datetime
import uuid

from packages.schema.adaptive import (
    ActivityType,
    AttemptRecord,
    ConceptMasteryState,
    LessonProgressState,
    MisconceptionDiagnosis,
    RecommendationCategory,
    RecommendationItem,
    RecommendationResponse,
    RecommendationScoreBreakdown,
)
from services.api.adaptive.algorithms import ALGORITHMS
from services.api.adaptive.curriculum import (
    CONCEPTS_BY_ID,
    TASKS,
    InternalTaskSpec,
    difficulty_to_tier,
    get_downstream_concept_counts,
)
from services.api.adaptive.lessons import LESSONS_BY_CONCEPT
from services.api.adaptive.mastery import (
    RuleBasedMasteryEngine,
    parse_iso_timestamp,
    recommend_difficulty_tier,
    utc_now_iso,
)


class RuleBasedRecommender:
    """Prerequisite-aware, ZPD and misconception-guided rule-based recommender."""

    STRATEGY_NAME = "rule_based_v3_unified"

    def __init__(self, mastery_engine: RuleBasedMasteryEngine | None = None) -> None:
        self.mastery_engine = mastery_engine or RuleBasedMasteryEngine()
        self._downstream_counts = get_downstream_concept_counts()
        self._max_downstream = max(1, max(self._downstream_counts.values(), default=1))
        self._alg_by_concept = self._map_algorithms_to_concepts()

    def _map_algorithms_to_concepts(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for alg in ALGORITHMS:
            if alg.category == "entanglement" and "entanglement" not in mapping:
                mapping["entanglement"] = alg.algorithm_id
            elif alg.category in {"algorithms", "variational"} and "quantum_algorithms" not in mapping:
                mapping["quantum_algorithms"] = alg.algorithm_id
        mapping.setdefault("circuit_optimization", "qaoa_demo")
        mapping.setdefault("quantum_interference", "grover_search")
        return mapping

    def recommend(
        self,
        *,
        learner_id: str,
        mastery_states: list[ConceptMasteryState],
        attempts: list[AttemptRecord],
        misconceptions: list[MisconceptionDiagnosis] | None = None,
        lesson_progress: dict[str, LessonProgressState] | None = None,
        extra_tasks: list[InternalTaskSpec] | None = None,
        limit: int = 5,
        as_of: str | None = None,
    ) -> RecommendationResponse:
        now_iso = as_of or utc_now_iso()
        now_dt: datetime = parse_iso_timestamp(now_iso)
        config = self.mastery_engine.config

        state_by_concept = {s.concept_id: s for s in mastery_states}
        decayed_by_concept: dict[str, tuple[float, float, float]] = {}
        for cid, state in state_by_concept.items():
            decayed_by_concept[cid] = self.mastery_engine.compute_decayed_mastery(
                state.mastery_score, state.last_practiced_at, now_dt
            )

        passed_tasks = {a.task_id for a in attempts if a.passed}
        attempted_tasks = {a.task_id for a in attempts}
        last_task_id = attempts[-1].task_id if attempts else None

        active_mis_by_concept: dict[str, list[MisconceptionDiagnosis]] = {}
        target_task_mis: dict[str, MisconceptionDiagnosis] = {}
        for mis in misconceptions or []:
            if not mis.resolved:
                active_mis_by_concept.setdefault(mis.concept_id, []).append(mis)
                if mis.recommended_task_id and mis.recommended_task_id not in target_task_mis:
                    target_task_mis[mis.recommended_task_id] = mis

        prereq_status: dict[str, tuple[bool, float]] = {}
        for cid, concept in CONCEPTS_BY_ID.items():
            if not concept.prerequisites:
                prereq_status[cid] = (True, 1.0)
            else:
                prereq_scores = [decayed_by_concept[p][0] for p in concept.prerequisites]
                min_prereq = min(prereq_scores)
                prereq_status[cid] = (min_prereq >= config.prereq_mastery_threshold, round(min_prereq, 4))

        candidate_tasks: list[InternalTaskSpec] = list(TASKS)
        if extra_tasks:
            seen_ids = {t.summary.task_id for t in candidate_tasks}
            for extra in extra_tasks:
                if extra.summary.task_id not in seen_ids:
                    candidate_tasks.append(extra)
                    seen_ids.add(extra.summary.task_id)

        unlocked_exists = any(
            t.summary.concept_id in prereq_status and prereq_status[t.summary.concept_id][0]
            for t in candidate_tasks
        )

        scored_candidates: list[tuple[float, RecommendationItem]] = []
        for task in candidate_tasks:
            summary = task.summary
            cid = summary.concept_id
            if cid not in state_by_concept:
                continue
            state = state_by_concept[cid]
            decayed_mastery, decay_delta, days_since = decayed_by_concept[cid]
            prereqs_met, min_prereq_mastery = prereq_status[cid]

            if unlocked_exists and not prereqs_met:
                continue

            concept_mis = active_mis_by_concept.get(cid, [])
            has_repeated_misconception = len(concept_mis) >= 2
            direct_mis_match = target_task_mis.get(summary.task_id)

            category: RecommendationCategory
            if (
                state.consecutive_failures >= 2
                or has_repeated_misconception
                or direct_mis_match is not None
                or (state.attempt_count >= 1 and decayed_mastery < config.novice_max)
            ):
                category = "remediate"
            elif state.mastery_score >= config.prereq_mastery_threshold and (
                days_since >= config.review_interval_days or decay_delta >= 0.05
            ):
                category = "review"
            elif decayed_mastery < config.proficient_max:
                category = "advance"
            else:
                category = "challenge"

            lesson = LESSONS_BY_CONCEPT.get(cid)
            lesson_done = (
                bool(lesson_progress and lesson and lesson_progress.get(lesson.lesson_id) and lesson_progress[lesson.lesson_id].completed)
                if lesson
                else True
            )

            # Determine unified activity type (lesson, challenge, revision, algorithm, hint)
            activity_type: ActivityType = "challenge"
            recommended_lesson_id: str | None = lesson.lesson_id if lesson else None
            recommended_alg_id: str | None = self._alg_by_concept.get(cid)
            if category == "remediate":
                activity_type = "hint" if state.consecutive_failures >= 2 else "revision"
            elif category == "review":
                activity_type = "revision"
            elif not lesson_done and decayed_mastery < 0.40 and lesson is not None:
                activity_type = "lesson"
            elif category == "challenge" and recommended_alg_id is not None:
                activity_type = "algorithm"

            need_score = round(1.0 - decayed_mastery, 4)
            prereq_readiness = round(min_prereq_mastery if prereqs_met else 0.25 * min_prereq_mastery, 4)

            if decayed_mastery < 0.40:
                target_difficulty = 1.0
            elif decayed_mastery < 0.60:
                target_difficulty = 2.0
            elif decayed_mastery < 0.80:
                target_difficulty = 2.8
            else:
                target_difficulty = 3.7
            if state.consecutive_failures >= 2:
                target_difficulty = max(1.0, target_difficulty - 1.0)

            zpd_fit = round(max(0.0, 1.0 - abs(summary.difficulty - target_difficulty) / 3.0), 4)

            if summary.task_id not in attempted_tasks:
                novelty = 1.0
            elif summary.task_id not in passed_tasks:
                novelty = 0.45 if summary.task_id == last_task_id else 0.85
            else:
                novelty = 0.08 if summary.task_id == last_task_id else 0.20

            decay_urgency = (
                round(min(1.0, days_since / 21.0), 4) if state.attempt_count > 0 else 0.0
            )
            unlock_impact = round(
                self._downstream_counts.get(cid, 0) / self._max_downstream, 4
            )
            misconception_boost = 0.0
            target_mis_title: str | None = None
            if direct_mis_match is not None:
                misconception_boost = 0.30
                target_mis_title = direct_mis_match.title
            elif concept_mis:
                misconception_boost = min(0.25, 0.12 * len(concept_mis))
                target_mis_title = concept_mis[0].title

            category_bonus = {
                "remediate": 0.35,
                "review": 0.25,
                "advance": 0.20,
                "challenge": 0.05,
            }[category]

            raw_priority = (
                0.28 * need_score
                + 0.14 * prereq_readiness
                + 0.20 * zpd_fit
                + 0.18 * novelty
                + 0.08 * decay_urgency
                + 0.12 * unlock_impact
                + misconception_boost
                + category_bonus
            )
            priority_score = round(100.0 * raw_priority / 1.65, 2)

            predicted_p = self.mastery_engine.predict_success_probability(
                decayed_mastery, min_prereq_mastery, summary.difficulty
            )
            rec_tier = recommend_difficulty_tier(
                decayed_mastery, state.attempt_count, state.consecutive_failures
            )

            rationale = self._build_rationale(
                category=category,
                activity_type=activity_type,
                concept_name=state.concept_name,
                decayed_mastery=decayed_mastery,
                difficulty=summary.difficulty,
                prereq_names=[CONCEPTS_BY_ID[p].name for p in state.prerequisites],
                downstream_count=self._downstream_counts.get(cid, 0),
                days_since=days_since,
                consecutive_failures=state.consecutive_failures,
                already_passed=summary.task_id in passed_tasks,
                target_mis_title=target_mis_title,
            )

            item = RecommendationItem(
                rank=0,
                activity_type=activity_type,
                task_id=summary.task_id,
                lesson_id=recommended_lesson_id,
                algorithm_id=recommended_alg_id,
                title=summary.title,
                concept_id=cid,
                concept_name=state.concept_name,
                difficulty=summary.difficulty,
                recommended_difficulty_tier=rec_tier if rec_tier else difficulty_to_tier(summary.difficulty),
                task_type=summary.task_type,
                category=category,
                priority_score=priority_score,
                score_breakdown=RecommendationScoreBreakdown(
                    need_score=need_score,
                    prereq_readiness=prereq_readiness,
                    zpd_fit=zpd_fit,
                    novelty=novelty,
                    decay_urgency=decay_urgency,
                    unlock_impact=unlock_impact,
                    misconception_boost=round(misconception_boost, 4),
                    category_bonus=category_bonus,
                ),
                prerequisites_met=prereqs_met,
                current_mastery=decayed_mastery,
                predicted_success_prob=predicted_p,
                target_misconception=target_mis_title,
                rationale=rationale,
            )
            scored_candidates.append((priority_score, item))

        scored_candidates.sort(key=lambda pair: (-pair[0], pair[1].difficulty, pair[1].task_id))
        top_items = [
            pair[1].model_copy(update={"rank": idx + 1})
            for idx, pair in enumerate(scored_candidates[: max(1, limit)])
        ]

        return RecommendationResponse(
            recommendation_id=f"rec_{uuid.uuid4().hex[:12]}",
            learner_id=learner_id,
            generated_at=now_iso,
            strategy=self.STRATEGY_NAME,
            items=top_items,
        )

    def _build_rationale(
        self,
        *,
        category: RecommendationCategory,
        activity_type: ActivityType,
        concept_name: str,
        decayed_mastery: float,
        difficulty: int,
        prereq_names: list[str],
        downstream_count: int,
        days_since: float,
        consecutive_failures: int,
        already_passed: bool,
        target_mis_title: str | None,
    ) -> str:
        pct = round(decayed_mastery * 100)
        if category == "remediate":
            if target_mis_title:
                return (
                    f"Targeted {activity_type} for '{target_mis_title}' on {concept_name} "
                    f"(mastery {pct}%). Level {difficulty} practice with progressive hints rebuilds the mental model."
                )
            return (
                f"Remediation priority ({activity_type}) for {concept_name} (mastery {pct}%, "
                f"{consecutive_failures} recent failure(s)). Lower-friction Level {difficulty} practice recommended."
            )
        if category == "review":
            return (
                f"Spaced-repetition revision for {concept_name}: {days_since:.1f} day(s) since last practice "
                f"(effective mastery {pct}%)."
            )
        if category == "advance":
            tier_guidance = (
                "structured lesson + Level 1 scaffold"
                if activity_type == "lesson"
                else ("guided exercise" if pct < 60 else "intermediate challenge")
            )
            prereq_text = (
                f"Prerequisites met ({', '.join(prereq_names)}). "
                if prereq_names
                else "Foundational entry concept. "
            )
            unlock_text = (
                f" Unlocks {downstream_count} downstream concept(s)."
                if downstream_count > 0
                else ""
            )
            return (
                f"{prereq_text}Advancing {concept_name} (mastery {pct}%) via {tier_guidance} (Level {difficulty}).{unlock_text}"
            )
        status_note = "algorithm demonstration & consolidation" if activity_type == "algorithm" else (
            "advanced consolidation" if not already_passed else "extra reinforcement"
        )
        return (
            f"Challenge ({status_note}) on {concept_name} (mastery {pct}%, Level {difficulty})."
        )
