"""Transparent, deterministic rule-based mastery engine with time-taken factor, BKT comparator, and adaptive difficulty."""

from datetime import datetime, timezone
import math

from packages.schema.adaptive import (
    ConceptMasteryState,
    ExperienceLevel,
    MasteryRuleBreakdown,
    MasteryRuleConfig,
    MasteryRuleTrace,
    MasteryStatus,
)
from services.api.adaptive.bkt import BayesianKnowledgeTracer
from services.api.adaptive.curriculum import CONCEPTS_BY_ID


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_timestamp(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def status_display_label(mastery_score: float, attempt_count: int) -> str:
    if attempt_count <= 0:
        return "Unseen"
    pct = round(mastery_score * 100)
    if pct >= 80:
        return "Strong"
    if pct >= 60:
        return "Good"
    if pct >= 40:
        return "Developing"
    return "Needs improvement"


def recommend_difficulty_tier(
    mastery_score: float,
    attempt_count: int,
    consecutive_failures: int,
    *,
    avg_duration_seconds: float = 0.0,
    recent_hints: int = 0,
) -> ExperienceLevel:
    """Determine recommended difficulty tier (Feature B4) from mastery, attempts, hints, and time taken."""
    if attempt_count == 0 or mastery_score < 0.40 or consecutive_failures >= 2:
        return "beginner"
    if mastery_score >= 0.78 and consecutive_failures == 0 and recent_hints <= 1:
        if avg_duration_seconds <= 180.0:
            return "advanced"
        return "intermediate"
    if mastery_score >= 0.40:
        if avg_duration_seconds > 240.0 and mastery_score < 0.55:
            return "beginner"
        return "intermediate"
    return "beginner"


class RuleBasedMasteryEngine:
    """Interpretable rule engine updating learner concept mastery from attempt evidence."""

    def __init__(
        self,
        config: MasteryRuleConfig | None = None,
        bkt: BayesianKnowledgeTracer | None = None,
    ) -> None:
        self.config = config or MasteryRuleConfig()
        self.bkt = bkt or BayesianKnowledgeTracer()

    def classify_status(self, mastery_score: float, attempt_count: int) -> MasteryStatus:
        if attempt_count <= 0:
            return "unseen"
        if mastery_score < self.config.novice_max:
            return "novice"
        if mastery_score < self.config.developing_max:
            return "developing"
        if mastery_score < self.config.proficient_max:
            return "proficient"
        if attempt_count >= self.config.min_attempts_for_mastery:
            return "mastered"
        return "proficient"

    def compute_decayed_mastery(
        self,
        prior_mastery: float,
        last_practiced_at: str | None,
        current_time: datetime,
    ) -> tuple[float, float, float]:
        """Apply transparent recency decay if the concept has been idle beyond grace period."""
        if last_practiced_at is None:
            return prior_mastery, 0.0, 0.0
        last_dt = parse_iso_timestamp(last_practiced_at)
        days_elapsed = max(0.0, (current_time - last_dt).total_seconds() / 86400.0)
        if days_elapsed <= self.config.decay_grace_days or prior_mastery <= self.config.decay_floor:
            return prior_mastery, 0.0, round(days_elapsed, 4)

        overdue_days = days_elapsed - self.config.decay_grace_days
        decayed = max(
            self.config.decay_floor,
            prior_mastery * math.exp(-self.config.decay_rate_per_day * overdue_days),
        )
        decayed = min(prior_mastery, decayed)
        decay_delta = round(prior_mastery - decayed, 4)
        return round(decayed, 4), decay_delta, round(days_elapsed, 4)

    def predict_success_probability(
        self,
        concept_mastery: float,
        prereq_min_mastery: float,
        task_difficulty: int,
    ) -> float:
        """Transparent baseline prediction of P(pass) used for ranking and research calibration."""
        difficulty_demand = {1: 0.20, 2: 0.42, 3: 0.62, 4: 0.78}.get(task_difficulty, 0.50)
        effective_skill = 0.75 * concept_mastery + 0.25 * prereq_min_mastery
        logit = 3.0 * (effective_skill - difficulty_demand) + 0.20
        prob = 1.0 / (1.0 + math.exp(-logit))
        return round(min(0.98, max(0.02, prob)), 4)

    def update_concept_state(
        self,
        state: ConceptMasteryState,
        *,
        passed: bool,
        raw_score: float,
        difficulty: int,
        hints_used: int,
        concept_weight: float,
        submitted_at: str,
        duration_seconds: float = 0.0,
    ) -> tuple[ConceptMasteryState, MasteryRuleTrace]:
        """Compute updated mastery state, time-taken adjustment, BKT shadow estimate, and auditable trace."""
        event_time = parse_iso_timestamp(submitted_at)
        prior_mastery = state.mastery_score
        status_before = state.status

        decayed_prior, decay_delta, days_elapsed = self.compute_decayed_mastery(
            prior_mastery, state.last_practiced_at, event_time
        )

        rules_triggered: list[str] = []
        if decay_delta > 0.0:
            rules_triggered.append(f"RECENCY_DECAY(-{decay_delta:.3f})")

        raw_clamped = min(1.0, max(0.0, raw_score))
        hint_penalty = (
            min(self.config.max_hint_penalty, hints_used * self.config.hint_penalty_per_hint)
            if (hints_used > 0 and raw_clamped > 0.0)
            else 0.0
        )

        # Transparent time-taken adjustment when positive duration is logged
        time_adjustment = 0.0
        if passed and duration_seconds > 0.0:
            if duration_seconds <= self.config.fast_solve_threshold_seconds and hints_used == 0:
                time_adjustment = self.config.fast_solve_bonus
                rules_triggered.append(f"FLUENT_SOLVE_BONUS(+{time_adjustment:.2f})")
            elif duration_seconds >= self.config.slow_solve_threshold_seconds:
                time_adjustment = -self.config.slow_solve_penalty
                rules_triggered.append(f"HIGH_TIME_COST({time_adjustment:.2f})")

        effective_score = round(min(1.0, max(0.0, raw_clamped - hint_penalty + time_adjustment)), 4)
        if hint_penalty > 0.0:
            rules_triggered.append(f"HINT_PENALTY(-{hint_penalty:.2f})")

        difficulty_factor = self.config.difficulty_multipliers.get(difficulty, 1.0)
        if difficulty_factor != 1.0:
            rules_triggered.append(f"DIFFICULTY_WEIGHT(x{difficulty_factor:.2f})")
        if concept_weight < 1.0:
            rules_triggered.append(f"SECONDARY_CONCEPT(x{concept_weight:.2f})")

        if passed:
            new_consec_success = state.consecutive_successes + 1
            new_consec_fail = 0
            learning_rate = round(
                min(0.95, self.config.alpha_pass * concept_weight * difficulty_factor), 4
            )
            streak_bonus = round(
                min(
                    self.config.max_streak_bonus,
                    max(0, new_consec_success - 1) * self.config.streak_bonus_step,
                )
                * concept_weight,
                4,
            )
            struggle_penalty = 0.0
            updated = (1.0 - learning_rate) * decayed_prior + learning_rate * effective_score + streak_bonus
            rules_triggered.append("PASS_UPDATE")
            if streak_bonus > 0.0:
                rules_triggered.append(f"STREAK_BONUS(+{streak_bonus:.3f})")
        else:
            new_consec_success = 0
            new_consec_fail = state.consecutive_failures + 1
            learning_rate = round(
                min(0.50, self.config.alpha_fail * concept_weight * difficulty_factor), 4
            )
            streak_bonus = 0.0
            struggle_penalty = (
                round(self.config.consecutive_failure_penalty * concept_weight, 4)
                if new_consec_fail >= 2
                else 0.0
            )
            updated = (1.0 - learning_rate) * decayed_prior + learning_rate * effective_score - struggle_penalty
            rules_triggered.append("FAIL_UPDATE")
            if struggle_penalty > 0.0:
                rules_triggered.append(f"STRUGGLE_PENALTY(-{struggle_penalty:.3f})")

        new_mastery = round(min(1.0, max(0.0, updated)), 4)
        new_attempt_count = state.attempt_count + 1
        new_success_count = state.success_count + (1 if passed else 0)
        weighted_acc = round(new_success_count / new_attempt_count, 4)

        evidence_factor = 1.0 - math.exp(-0.45 * new_attempt_count)
        consistency = 1.0 - 0.25 * min(1.0, new_consec_fail / 3.0)
        new_confidence = round(min(1.0, max(0.05, evidence_factor * consistency)), 4)

        new_bkt = (
            self.bkt.update(state.bkt_mastery, passed)
            if concept_weight >= 1.0
            else state.bkt_mastery
        )

        status_after = self.classify_status(new_mastery, new_attempt_count)
        if new_mastery >= self.config.proficient_max and new_attempt_count < self.config.min_attempts_for_mastery:
            rules_triggered.append("MIN_ATTEMPTS_FOR_MASTERY_GUARD")
        if status_after != status_before:
            rules_triggered.append(f"STATUS_CHANGE({status_before}->{status_after})")

        rec_tier = recommend_difficulty_tier(
            new_mastery,
            new_attempt_count,
            new_consec_fail,
            avg_duration_seconds=duration_seconds,
            recent_hints=hints_used,
        )

        concept_name = CONCEPTS_BY_ID[state.concept_id].name if state.concept_id in CONCEPTS_BY_ID else state.concept_id
        outcome_label = "Passed" if passed else "Failed"
        explanation = (
            f"{outcome_label} {concept_name} task (effective score {effective_score:.2f}, "
            f"lr={learning_rate:.2f}): mastery {prior_mastery:.2f} -> {new_mastery:.2f} "
            f"[{status_after}]."
        )

        breakdown = MasteryRuleBreakdown(
            weighted_accuracy=weighted_acc,
            decay_applied=decay_delta,
            streak_bonus_last=streak_bonus,
            hint_penalty_last=hint_penalty,
            time_adjustment_last=time_adjustment,
            last_effective_score=effective_score,
            rules_triggered=rules_triggered,
        )

        updated_state = ConceptMasteryState(
            concept_id=state.concept_id,
            concept_name=state.concept_name,
            level=state.level,
            prerequisites=list(state.prerequisites),
            prerequisites_met=state.prerequisites_met,
            mastery_score=new_mastery,
            mastery_percent=round(new_mastery * 100),
            status_label=status_display_label(new_mastery, new_attempt_count),
            status=status_after,
            confidence=new_confidence,
            bkt_mastery=new_bkt,
            attempt_count=new_attempt_count,
            success_count=new_success_count,
            consecutive_successes=new_consec_success,
            consecutive_failures=new_consec_fail,
            recommended_difficulty_tier=rec_tier,
            last_practiced_at=submitted_at,
            updated_at=submitted_at,
            rule_breakdown=breakdown,
        )

        trace = MasteryRuleTrace(
            concept_id=state.concept_id,
            concept_weight=concept_weight,
            prior_mastery=prior_mastery,
            days_since_last_practice=days_elapsed,
            decay_delta=decay_delta,
            decayed_prior=decayed_prior,
            raw_score=raw_clamped,
            hint_penalty=round(hint_penalty, 4),
            time_adjustment=round(time_adjustment, 4),
            effective_score=effective_score,
            difficulty_factor=difficulty_factor,
            learning_rate=learning_rate,
            streak_bonus=streak_bonus,
            struggle_penalty=struggle_penalty,
            new_mastery=new_mastery,
            new_confidence=new_confidence,
            status_before=status_before,
            status_after=status_after,
            rules_triggered=rules_triggered,
            explanation=explanation,
        )
        return updated_state, trace
