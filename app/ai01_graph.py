"""A single candidate repair edge for the isolated synthetic AI-01 experiment."""
from dataclasses import dataclass

from causaltwin import DEFAULT_SETTINGS, Model, Setup, plan


@dataclass(frozen=True)
class LossReading:
    """Direct measurement of fractional spring stiffness loss with a declared bound."""

    value: float
    bound: float

    def __post_init__(self):
        if not (0 <= self.bound and 0 <= self.value - self.bound <= self.value + self.bound <= 1):
            raise ValueError("stiffness loss and its bound must stay within [0, 1]")

    @property
    def interval(self):
        return self.value - self.bound, self.value + self.bound


@dataclass(frozen=True)
class InterventionPair:
    unit: str
    setup: Setup
    action: str
    before: LossReading
    after: LossReading


@dataclass(frozen=True)
class CandidateGraph:
    """Only the repair → stiffness-loss edge is revisable in this experiment."""

    repair_edge: tuple[float, float] | None = None

    def update(self, treated, sham):
        if (treated.action != "repair" or sham.action != "sham" or treated.unit == sham.unit
                or treated.setup != sham.setup):
            return self
        pre_low, pre_high = treated.before.interval
        sham_pre_low, sham_pre_high = sham.before.interval
        if pre_low <= 0 or max(pre_low, sham_pre_low) > min(pre_high, sham_pre_high):
            return self

        post_low, post_high = treated.after.interval
        sham_post_low, sham_post_high = sham.after.interval
        # Subtract the sham's reduction before expressing the effect as a recovery fraction.
        lower = (pre_low - post_high - sham_pre_high + sham_post_low) / pre_high
        upper = (pre_high - post_low - sham_pre_low + sham_post_high) / pre_low
        if not 0 < lower <= upper <= 1:
            return self
        return CandidateGraph(repair_edge=(lower, upper))

    def plan(self, evidence, setup, settings=DEFAULT_SETTINGS):
        # An unresolved edge earns no predicted repair benefit. A resolving contrast
        # uses the lower bound as the coefficient in the existing planner's intervention.
        efficacy = self.repair_edge[0] if self.repair_edge is not None else 0.
        return plan(evidence, models=(Model("AI-01 synthetic bay", repair_efficacy=efficacy),),
                    setup=setup, settings=settings)
