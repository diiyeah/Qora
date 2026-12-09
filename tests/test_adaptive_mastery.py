"""Unit tests for the transparent Phase 3 rule-based mastery engine and BKT comparator."""

from datetime import datetime, timedelta, timezone

from packages.schema.adaptive import ConceptMasteryState, MasteryRuleConfig
from services.api.adaptive.bkt import BayesianKnowledgeTracer
from services.api.adaptive.mastery import RuleBasedMasteryEngine


def _initial_state(concept_id: str = "superposition") -> ConceptMasteryState:
    return ConceptMasteryState(
        concept_id=concept_id,
        concept_name="Superposition",
        level=1,
        prerequisites=["qubits_and_states"],
        prerequisites_met=True,
        mastery_score=0.0,
        mastery_percent=0,
        status_label="Unseen",
        status="unseen",
        confidence=0.0,
        bkt_mastery=0.15,
        attempt_count=0,
        success_count=0,
        consecutive_successes=0,
        consecutive_failures=0,
        last_practiced_at=None,
        updated_at="2026-01-01T00:00:00Z",
        rule_breakdown=None,
    )


def test_mastery_progression_and_min_attempts_guard() -> None:
    config = MasteryRuleConfig(alpha_pass=0.90, min_attempts_for_mastery=2)
    engine = RuleBasedMasteryEngine(config=config)
    state = _initial_state()

    # High single-attempt gain (>= 0.80) should stop at 'proficient' due to min_attempts guard
    s1, t1 = engine.update_concept_state(
        state,
        passed=True,
        raw_score=1.0,
        difficulty=2,
        hints_used=0,
        concept_weight=1.0,
        submitted_at="2026-01-01T12:00:00Z",
    )
    assert s1.mastery_score >= 0.80
    assert s1.mastery_percent == round(s1.mastery_score * 100)
    assert s1.status == "proficient"
    assert s1.bkt_mastery > state.bkt_mastery
    assert "MIN_ATTEMPTS_FOR_MASTERY_GUARD" in t1.rules_triggered

    # Second consecutive pass promotes to 'mastered'
    s2, t2 = engine.update_concept_state(
        s1,
        passed=True,
        raw_score=1.0,
        difficulty=2,
        hints_used=0,
        concept_weight=1.0,
        submitted_at="2026-01-01T12:10:00Z",
    )
    assert s2.status == "mastered"
    assert s2.status_label == "Strong"
    assert "STATUS_CHANGE(proficient->mastered)" in t2.rules_triggered


def test_hint_penalty_and_secondary_concept_weight() -> None:
    engine = RuleBasedMasteryEngine()
    state = _initial_state()

    no_hint_state, _ = engine.update_concept_state(
        state,
        passed=True,
        raw_score=1.0,
        difficulty=2,
        hints_used=0,
        concept_weight=1.0,
        submitted_at="2026-01-01T12:00:00Z",
    )
    hinted_state, hinted_trace = engine.update_concept_state(
        state,
        passed=True,
        raw_score=1.0,
        difficulty=2,
        hints_used=2,
        concept_weight=1.0,
        submitted_at="2026-01-01T12:00:00Z",
    )
    secondary_state, sec_trace = engine.update_concept_state(
        state,
        passed=True,
        raw_score=1.0,
        difficulty=2,
        hints_used=0,
        concept_weight=0.5,
        submitted_at="2026-01-01T12:00:00Z",
    )

    assert hinted_trace.hint_penalty == 0.16
    assert hinted_trace.effective_score == 0.84
    assert hinted_state.mastery_score < no_hint_state.mastery_score
    assert any(r.startswith("HINT_PENALTY") for r in hinted_trace.rules_triggered)
    assert secondary_state.mastery_score < no_hint_state.mastery_score
    assert any(r.startswith("SECONDARY_CONCEPT") for r in sec_trace.rules_triggered)


def test_consecutive_failure_struggle_penalty_and_recency_decay() -> None:
    engine = RuleBasedMasteryEngine()
    state = _initial_state().model_copy(
        update={
            "mastery_score": 0.72,
            "mastery_percent": 72,
            "status": "proficient",
            "attempt_count": 3,
            "success_count": 3,
            "consecutive_successes": 3,
            "last_practiced_at": "2026-01-01T00:00:00Z",
        }
    )

    f1, t1 = engine.update_concept_state(
        state,
        passed=False,
        raw_score=0.0,
        difficulty=2,
        hints_used=0,
        concept_weight=1.0,
        submitted_at="2026-01-02T00:00:00Z",
    )
    assert t1.decay_delta == 0.0
    assert t1.struggle_penalty == 0.0
    assert f1.consecutive_failures == 1
    assert f1.mastery_score < state.mastery_score

    later = (datetime(2026, 1, 2, tzinfo=timezone.utc) + timedelta(days=20)).isoformat().replace("+00:00", "Z")
    f2, t2 = engine.update_concept_state(
        f1,
        passed=False,
        raw_score=0.0,
        difficulty=2,
        hints_used=0,
        concept_weight=1.0,
        submitted_at=later,
    )
    assert t2.decay_delta > 0.0
    assert t2.struggle_penalty == engine.config.consecutive_failure_penalty
    assert any(r.startswith("RECENCY_DECAY") for r in t2.rules_triggered)
    assert any(r.startswith("STRUGGLE_PENALTY") for r in t2.rules_triggered)
    assert f2.mastery_score < f1.mastery_score


def test_bkt_and_success_probability_monotonicity() -> None:
    engine = RuleBasedMasteryEngine()
    p_low = engine.predict_success_probability(0.1, 0.2, 3)
    p_high = engine.predict_success_probability(0.85, 0.9, 3)
    p_easy = engine.predict_success_probability(0.5, 0.8, 1)
    p_hard = engine.predict_success_probability(0.5, 0.8, 4)

    assert 0.02 <= p_low < p_high <= 0.98
    assert p_easy > p_hard

    bkt = BayesianKnowledgeTracer()
    p0 = bkt.params.p_init
    p1 = bkt.update(p0, True)
    p2 = bkt.update(p1, False)
    assert p1 > p0
    assert p2 < p1
