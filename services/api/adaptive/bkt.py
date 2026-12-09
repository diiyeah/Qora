"""Optional Bayesian Knowledge Tracing (BKT) estimator (P3-13 comparator)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class BKTParams:
    p_init: float = 0.15
    p_transit: float = 0.22
    p_slip: float = 0.10
    p_guess: float = 0.20


class BayesianKnowledgeTracer:
    """Standard 4-parameter BKT model used alongside the transparent rule-based baseline."""

    def __init__(self, params: BKTParams | None = None) -> None:
        self.params = params or BKTParams()

    def predict_correct(self, p_mastered: float) -> float:
        p = min(0.999, max(0.001, p_mastered))
        pred = p * (1.0 - self.params.p_slip) + (1.0 - p) * self.params.p_guess
        return round(min(0.98, max(0.02, pred)), 4)

    def update(self, p_mastered: float, passed: bool) -> float:
        p = min(0.999, max(0.001, p_mastered))
        p_slip = self.params.p_slip
        p_guess = self.params.p_guess
        if passed:
            num = p * (1.0 - p_slip)
            den = num + (1.0 - p) * p_guess
        else:
            num = p * p_slip
            den = num + (1.0 - p) * (1.0 - p_guess)
        posterior = num / den if den > 0.0 else p
        next_p = posterior + (1.0 - posterior) * self.params.p_transit
        return round(min(0.999, max(0.001, next_p)), 4)
