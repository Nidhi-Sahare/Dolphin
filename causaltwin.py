"""Finite Bayesian inference and counterfactual planning for a synthetic bridge bay."""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import math

import numpy as np

from bridge import Bridge, Condition

VERSION = "one-bay-v1"
SIGNALS = {
    "frequency": ("Frequency readout", "Hz", "vibration sensor", .045),
    "reference": ("Clean displacement reference", "mm", "independent reference", .035),
    "gain_check": ("Sensor gain check", "ratio", "calibration probe", .035),
}
ACTIONS = ("sensor_correction", "structural_intervention", "defer")
LABELS = {
    "sensor_correction": "Correct sensor gain",
    "structural_intervention": "Restore spring stiffness",
    "defer": "Defer and request evidence",
    "placebo": "Identity intervention (control)",
    "weaken": "Weaken spring (control)",
}
METRICS = ("clean_displacement_mm", "clean_frequency_hz", "frequency_readout_hz", "gain")


@dataclass(frozen=True)
class State:
    damage: float
    gain: float

    @property
    def explanation(self):
        if self.damage:
            return "Stiffness loss and sensor gain fault" if self.gain != 1 else "Stiffness loss"
        return "Sensor gain fault" if self.gain != 1 else "Healthy model state"


@dataclass(frozen=True)
class Model:
    name: str
    stiffness: float = 1.
    mass: float = 1.
    repair_efficacy: float = 1.


@dataclass(frozen=True)
class Setup:
    temperature: float = 40.
    load: float = 1000.


@dataclass(frozen=True)
class Evidence:
    signal: str
    value: float | None
    status: str = "accepted"


@dataclass(frozen=True)
class Settings:
    sensor_cost: float = .40
    repair_cost: float = .90
    review_cost: float = .15
    structural_weight: float = 12.
    sensor_weight: float = 12.
    displacement_target_mm: float = .65
    displacement_limit_mm: float = 1.
    max_violation_probability: float = .10
    max_worsening_probability: float = .05
    minimum_repair_gain_mm: float = .045
    minimum_sensor_fault_probability: float = .80
    minimum_loss_improvement: float = .10
    plausible_model_probability: float = .10
    maximum_standardized_residual: float = 4.
    noise_scale: float = 1.


STATES = tuple(State(d, g) for d in (0., .25) for g in (1., 1.15))
STATE_PRIOR = np.array([.36, .24, .24, .16])
STATE_PRIOR.flags.writeable = False
DEFAULT_MODELS = (Model("Nominal"), Model("Alternate", repair_efficacy=.85))
DEFAULT_SETTINGS = Settings()


@lru_cache(maxsize=1024)
def response(state, model, setup):
    """Re-solve the original plant at the same applied load, location and 3 Hz."""
    bridge = Bridge(mass=1000. * model.mass, stiffness=2e6 * model.stiffness)
    condition = Condition((state.damage, 0., 0., 0., 0.), temperature=setup.temperature, load=setup.load)
    freq = bridge.observe(condition, 0, "frequency", noise=0)
    displacement = bridge.observe(condition, 0, "displacement", noise=0)
    return float(displacement * 1000), float(freq), float(freq * state.gain), state.gain


def apply_action(state, model, action):
    if action == "sensor_correction":
        return replace(state, gain=1.)
    if action == "structural_intervention":
        return replace(state, damage=state.damage * (1 - model.repair_efficacy))
    if action == "weaken":
        return replace(state, damage=state.damage + .15)
    if action in ("defer", "placebo"):
        return state
    raise ValueError("unknown action")


def observation_means(state, model, setup):
    displacement, _, readout, gain = response(state, model, setup)
    return {"frequency": readout, "reference": displacement, "gain_check": gain}


def action_cost(action, settings):
    return {
        "sensor_correction": settings.sensor_cost, "structural_intervention": settings.repair_cost,
        "defer": settings.review_cost, "placebo": .05, "weaken": .05,
    }[action]


def loss(outcome, action, settings):
    displacement, _, _, gain = outcome
    return (settings.structural_weight * max(displacement - settings.displacement_target_mm, 0.)
            + settings.sensor_weight * abs(gain - 1.) + action_cost(action, settings))


def normalize(log_weights):
    shifted = np.exp(log_weights - log_weights.max())
    return shifted / shifted.sum()


def weighted_summary(values, weights):
    order = np.argsort(values)
    cumulative = np.cumsum(weights[order])
    indexes = np.clip(np.searchsorted(cumulative, [.05, .95]), 0, len(values)-1)
    return {"mean": float(values @ weights), "interval90": [float(v) for v in values[order[indexes]]]}


def predict_table(before, after, weights):
    result = {}
    for index, metric in enumerate(METRICS):
        baseline, alternative = before[:, index], after[:, index]
        delta = alternative - baseline
        result[metric] = {
            "baseline": weighted_summary(baseline, weights),
            "counterfactual": weighted_summary(alternative, weights),
            "delta": weighted_summary(delta, weights),
            "relative_percent": weighted_summary(100 * delta / baseline, weights),
        }
    return result


def check_inputs(evidence, models, setup, settings):
    if not (math.isfinite(setup.temperature) and -20 <= setup.temperature <= 60
            and math.isfinite(setup.load) and 100 <= setup.load <= 2000):
        raise ValueError("setup outside the demonstration range")
    if not models or len({m.name for m in models}) != len(models):
        raise ValueError("pass at least one uniquely named model")
    for m in models:
        if not (.65 <= m.stiffness <= 1.40 and .75 <= m.mass <= 1.25 and 0 <= m.repair_efficacy <= 1):
            raise ValueError("mechanical assumption outside the demonstration range")
    numbers = asdict(settings)
    if not all(math.isfinite(x) and 0 <= x <= 1000 for x in numbers.values()):
        raise ValueError("invalid decision settings")
    if settings.noise_scale < .2 or settings.displacement_limit_mm < settings.displacement_target_mm:
        raise ValueError("invalid noise scale or displacement limit")
    for name in ("max_violation_probability", "max_worsening_probability",
                 "minimum_sensor_fault_probability", "plausible_model_probability"):
        if numbers[name] > 1:
            raise ValueError("probability threshold outside [0, 1]")
    if len({item.signal for item in evidence}) != len(evidence):
        raise ValueError("duplicate measurement channel")
    for item in evidence:
        if item.signal not in SIGNALS or item.status not in ("accepted", "unreliable", "missing"):
            raise ValueError("invalid measurement status or channel")
        if item.value is None and item.status != "missing":
            raise ValueError("measurement value required")
        if item.value is not None and (not math.isfinite(item.value) or abs(item.value) > 100):
            raise ValueError("invalid measurement value")


def plan(evidence, models=DEFAULT_MODELS, setup=Setup(), settings=DEFAULT_SETTINGS, controls=False):
    """Return a replayable decision. The input contains observations and assumptions only."""
    evidence, models = tuple(evidence), tuple(models)
    check_inputs(evidence, models, setup, settings)
    provided = {item.signal: item for item in evidence}
    log_weights = np.tile(np.log(STATE_PRIOR / len(models)), (len(models), 1))
    means = [[observation_means(s, m, setup) for s in STATES] for m in models]
    residual = np.zeros_like(log_weights)
    trace, ledger = [], []
    for index, (signal, (name, unit, source, base_sigma)) in enumerate(SIGNALS.items(), 1):
        item = provided.get(signal, Evidence(signal, None, "missing"))
        width = base_sigma * settings.noise_scale
        record = dict(id=f"E{index}", order=index, name=name, unit=unit, source=source,
                      assumed_sigma=width, **asdict(item))
        ledger.append(record)
        if item.status != "accepted":
            continue
        z = (item.value - np.array([[row[signal] for row in model] for model in means])) / width
        residual = np.maximum(residual, abs(z))
        log_weights += -.5 * z*z - math.log(width * math.sqrt(2 * math.pi))
        trace.append(dict(evidence_id=record["id"], joint_posterior=normalize(log_weights).tolist()))
    posterior = normalize(log_weights)
    model_weights = posterior.sum(axis=1)
    state_weights = posterior.sum(axis=0)
    per_model = np.array([normalize(w) for w in log_weights])
    plausible = [i for i, weight in enumerate(model_weights)
                 if weight >= settings.plausible_model_probability or i == int(model_weights.argmax())]
    best_residual = float(residual.min())
    fit = bool(trace) and best_residual <= settings.maximum_standardized_residual

    baseline = np.array([[response(s, m, setup) for s in STATES] for m in models])
    results = {}
    actions = ACTIONS + (("placebo", "weaken") if controls else ())
    for action in actions:
        outcomes = np.array([[response(apply_action(s, m, action), m, setup) for s in STATES] for m in models])
        score = np.array([[loss(row, action, settings) for row in group] for group in outcomes])
        rows = []
        for i, (model, p) in enumerate(zip(models, per_model)):
            delta = outcomes[i, :, 0] - baseline[i, :, 0]
            violation = float(p @ (outcomes[i, :, 0] > settings.displacement_limit_mm))
            worsening = float(p @ (delta > 1e-9))
            benefit = float(p @ -delta)
            sensor_fault = float(p @ [s.gain != 1. for s in STATES])
            reasons = []
            if action == "sensor_correction" and sensor_fault < settings.minimum_sensor_fault_probability:
                reasons.append("Sensor fault probability below threshold")
            if action in ("structural_intervention", "placebo", "weaken"):
                if benefit < settings.minimum_repair_gain_mm:
                    reasons.append("Insufficient predicted clean displacement reduction")
                if violation > settings.max_violation_probability:
                    reasons.append("Predicted displacement limit violation too likely")
                if worsening > settings.max_worsening_probability:
                    reasons.append("Predicted physical worsening too likely")
            rows.append(dict(model=model.name, posterior_weight=float(model_weights[i]), plausible=i in plausible,
                             expected_loss=float(score[i] @ p), expected_clean_benefit_mm=benefit,
                             sensor_fault_probability=sensor_fault, violation_probability=violation,
                             worsening_probability=worsening, constraint_failures=reasons,
                             predictions=predict_table(baseline[i], outcomes[i], p)))
        results[action] = dict(
            label=LABELS[action], cost=action_cost(action, settings), expected_loss=float((score * posterior).sum()),
            predictions=predict_table(baseline.reshape(-1, 4), outcomes.reshape(-1, 4), posterior.ravel()),
            models=rows,
        )

    defer_rows = results["defer"]["models"]
    for action, result in results.items():
        rejected = []
        for i, row in enumerate(result["models"]):
            row["improvement_vs_defer"] = defer_rows[i]["expected_loss"] - row["expected_loss"]
            if action != "defer" and row["improvement_vs_defer"] < settings.minimum_loss_improvement:
                row["constraint_failures"].append("Expected loss advantage over defer below threshold")
            if i in plausible:
                rejected.extend(f"{row['model']}: {reason}" for reason in row["constraint_failures"])
        if not fit and action != "defer":
            rejected.append("Evidence fails the predictive-fit check or no measurements were accepted")
        result["eligible"] = not rejected
        result["rejection_reasons"] = rejected

    def best(candidates, index=None):
        def key(action):
            result = results[action]
            expected = result["expected_loss"] if index is None else result["models"][index]["expected_loss"]
            return expected, result["cost"], action
        return min(candidates, key=key)

    choice = best([action for action in ACTIONS if results[action]["eligible"]])
    preferred = {m.name: best(
        [a for a in ACTIONS if fit and not results[a]["models"][i]["constraint_failures"] or a == "defer"], i)
        for i, m in enumerate(models)}
    # List known missing channels first. With a complete panel, ask for an independent check.
    requested = [record["name"] for record in ledger if record["status"] != "accepted"]
    if not requested:
        requested = ["Independent repeated displacement measurement at the same load",
                     "Direct spring stiffness check to test the assumed repair response"]
    return dict(version=VERSION, setup=asdict(setup), settings=asdict(settings), models=[asdict(m) for m in models],
                explanation_order=[s.explanation for s in STATES], state_prior=STATE_PRIOR.tolist(),
                explanations=[dict(label=s.explanation, posterior=float(w), **asdict(s))
                              for s, w in zip(STATES, state_weights)],
                evidence=ledger, trace=trace, accepted_evidence_ids=[item["evidence_id"] for item in trace],
                predictive_fit=dict(passed=fit, best_maximum_standardized_residual=best_residual),
                alternatives=results, decision=choice, model_preferences=preferred,
                model_disagreement=len({preferred[models[i].name] for i in plausible}) > 1,
                requested_evidence=requested if choice == "defer" else [])
