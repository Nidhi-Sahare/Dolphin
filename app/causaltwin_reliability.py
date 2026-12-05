"""Evidence-qualified finite decisions for the existing one-bay simulator."""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from itertools import product
import math

import numpy as np

from causaltwin import (
    ACTIONS, DEFAULT_SETTINGS, Evidence, Model, Setup, State, action_cost,
    normalize, predict_table, response,
)

VERSION = "one-bay-reliability-v1"
CLASSES = ("healthy", "sensor", "structural", "simultaneous", "unsupported")
# Nominal sigma, source label, unsupported-model Laplace centre and scale.
CHANNELS = {
    "frequency": (.045, "primary vibration sensor", 4.45, .55),
    "reference": (.035, "primary displacement reference", .85, .30),
    "gain_check": (.035, "primary calibration probe", 1.06, .14),
    "offset_check": (.030, "primary offset check", 0., .24),
    "audit_reference": (.030, "independent displacement check", .85, .30),
    "audit_gain": (.022, "independent gain check", 1.06, .14),
    "audit_offset": (.025, "independent offset check", 0., .24),
}
DEFAULT_MECHANICS = (Model("Nominal"), Model("Moderate variation", stiffness=.98, mass=1.02))


@dataclass(frozen=True)
class Qualification:
    """Declared finite efficacy envelope supplied by a separate simulated test."""
    low: float
    high: float
    source: str
    status: str = "accepted"


@dataclass(frozen=True)
class ReliabilitySettings:
    unknown_prior: float = .08
    unknown_limit: float = .20
    class_confidence: float = .80
    min_damage_probability: float = .80
    audit_sigma: float = 2.
    conflict_sigma: float = 3.
    noise_scale: float = 1.


@dataclass(frozen=True)
class Fault:
    damage: float
    gain: float
    offset: float

    @property
    def label(self):
        sensor = self.gain != 1 or self.offset != 0
        if self.damage:
            return "simultaneous" if sensor else "structural"
        return "sensor" if sensor else "healthy"


GRID = tuple((Fault(d, g, o), pd*pg*po)
             for (d,pd), (g,pg), (o,po) in product(
                 ((0.,.6), (.25,.4)), ((1.,.72),(1.15,.20),(1.20,.08)),
                 ((0.,.84),(-.22,.08),(.22,.08))))


@lru_cache(maxsize=4096)
def predict(fault, model, setup):
    raw = response(State(fault.damage, fault.gain), model, setup)
    return raw[0], raw[1], raw[2] + fault.offset, raw[3]


def transform(fault, action, efficacy):
    if action == "sensor_correction":
        return replace(fault, gain=1., offset=0.)
    if action == "structural_intervention":
        return replace(fault, damage=fault.damage * (1-efficacy))
    if action == "weaken":
        return replace(fault, damage=fault.damage + .15)
    return fault


def _means(fault, model, setup):
    displacement, _, reading, _ = predict(fault, model, setup)
    return dict(frequency=reading, reference=displacement, gain_check=fault.gain, offset_check=fault.offset,
                audit_reference=displacement, audit_gain=fault.gain, audit_offset=fault.offset)


def _inputs(evidence, mechanics, qualification, model_cfg, utility, setup):
    if not mechanics or len({m.name for m in mechanics}) != len(mechanics):
        raise ValueError("unique mechanical models required")
    if not (-20 <= setup.temperature <= 60 and 100 <= setup.load <= 2000):
        raise ValueError("invalid setup")
    for model in mechanics:
        if not (.65 <= model.stiffness <= 1.40 and .75 <= model.mass <= 1.25):
            raise ValueError("mechanical assumptions outside simulation domain")
    if not (0 < model_cfg.unknown_prior < 1 and 0 < model_cfg.unknown_limit < 1 and
            .5 < model_cfg.class_confidence <= 1 and .5 < model_cfg.min_damage_probability <= 1 and
            .2 <= model_cfg.noise_scale <= 20 and 0 < model_cfg.audit_sigma <= 20 and
            0 < model_cfg.conflict_sigma <= 20):
        raise ValueError("invalid reliability settings")
    if not all(math.isfinite(v) and v >= 0 for v in asdict(utility).values()):
        raise ValueError("invalid utility settings")
    if (utility.displacement_limit_mm < utility.displacement_target_mm or any(
        getattr(utility, key) > 1 for key in ("plausible_model_probability", "max_violation_probability",
                                             "max_worsening_probability", "minimum_sensor_fault_probability"))):
        raise ValueError("invalid utility constraints")
    if qualification is not None and (not -.3 <= qualification.low <= qualification.high <= 1 or
            not isinstance(qualification.source, str) or not qualification.source.strip() or
            qualification.status not in ("accepted", "unreliable")):
        raise ValueError("invalid qualification")
    records = {}
    for item in evidence:
        if item.signal not in CHANNELS or item.signal in records or item.status not in ("accepted","unreliable","missing"):
            raise ValueError("invalid evidence channel, status or duplicate")
        if item.value is None:
            if item.status != "missing":
                raise ValueError("missing measurement value")
        elif not math.isfinite(item.value) or abs(item.value) > 100:
            raise ValueError("invalid measurement value")
        records[item.signal] = item
    return records


def _infer(records, mechanics, setup, cfg):
    logs = np.log([(1-cfg.unknown_prior)*weight/len(mechanics) for _,weight in GRID])
    logs = np.tile(logs, (len(mechanics),1))
    unknown = math.log(cfg.unknown_prior)
    means = [[_means(fault, model, setup) for fault,_ in GRID] for model in mechanics]
    ledger, trace = [], []
    for channel, (width, source, centre, scale) in CHANNELS.items():
        item = records.get(channel, Evidence(channel,None,"missing"))
        sigma = width*cfg.noise_scale
        ledger.append(dict(**asdict(item), assumed_sigma=sigma, source=source))
        if item.status != "accepted":
            continue
        z = (item.value - np.array([[entry[channel] for entry in model] for model in means]))/sigma
        logs += -.5*z*z - math.log(sigma * math.sqrt(2*math.pi))
        unknown -= math.log(2*scale) + abs(item.value-centre)/scale
        p = normalize(np.r_[logs.ravel(),unknown])
        trace.append(dict(channel=channel, known_mass=float(1-p[-1]), unsupported=float(p[-1])))
    mixture = normalize(np.r_[logs.ravel(),unknown])
    within = np.array([normalize(row) for row in logs])
    known = normalize(logs.ravel()).reshape(logs.shape)
    classes = dict.fromkeys(CLASSES, 0.)
    modeled = mixture[:-1].reshape(logs.shape)
    for index, (fault, _) in enumerate(GRID):
        classes[fault.label] += float(modeled[:,index].sum())
    classes["unsupported"] = float(mixture[-1])
    return within, known, classes, ledger, trace


def _corroboration(records, cfg):
    def reading(channel):
        entry = records.get(channel)
        return entry.value if entry and entry.status == "accepted" else None

    conflicts = []
    for primary, audit in (("reference","audit_reference"), ("gain_check","audit_gain"),
                           ("offset_check","audit_offset")):
        left, right = reading(primary), reading(audit)
        tolerance = cfg.conflict_sigma * cfg.noise_scale * math.hypot(CHANNELS[primary][0],CHANNELS[audit][0])
        if left is not None and right is not None and abs(left-right) > tolerance:
            conflicts.append(f"{primary} disagrees with {audit}")
    sensor = {}
    for channel, nominal in (("audit_gain",1.),("audit_offset",0.)):
        value = reading(channel)
        sensor[channel] = value is not None and abs(value-nominal) >= (
            cfg.audit_sigma*cfg.noise_scale*CHANNELS[channel][0])
    return sensor, reading("audit_reference") is not None, conflicts


def _conditional(faults, baseline, after, repaired, weights, action, settings):
    delta = after[:,0] - baseline[:,0]
    penalties = np.array([abs(f.gain-1) + abs(f.offset)/4.31 for f in repaired])
    scores = np.maximum(after[:,0]-settings.displacement_target_mm,0) * settings.structural_weight
    scores += penalties * settings.sensor_weight + action_cost(action,settings)
    return dict(expected_loss=float(scores @ weights), clean_benefit_mm=float(-delta @ weights),
                worsening_probability=float((delta>1e-9) @ weights),
                violation_probability=float((after[:,0]>settings.displacement_limit_mm) @ weights),
                sensor_fault_probability=float(np.array([f.label in ("sensor","simultaneous") for f in faults]) @ weights),
                damage_probability=float(np.array([f.damage>0 for f in faults]) @ weights))


def plan_reliable(evidence, mechanics=DEFAULT_MECHANICS, setup=Setup(), utility=DEFAULT_SETTINGS,
                  settings=ReliabilitySettings(), qualification=None, controls=False):
    """Enumerate known worlds; never act on an unsupported model's missing counterfactual."""
    records = _inputs(evidence, mechanics, qualification, settings, utility, setup)
    within, known, classes, ledger, trace = _infer(records, mechanics, setup, settings)
    model_weights = known.sum(axis=1)
    faults = [entry[0] for entry in GRID]
    supported = max(CLASSES[:-1], key=classes.get)
    status = ("unsupported" if classes["unsupported"] >= settings.unknown_limit else
              "insufficient_evidence" if not trace or classes[supported] < settings.class_confidence else supported)
    sensor_audit, reference_audit, conflicts = _corroboration(records, settings)
    qualified = qualification is not None and qualification.status == "accepted"
    efficacy = (qualification.low, (qualification.low+qualification.high)/2, qualification.high) if qualified else (0.,.5,1.)
    efficacy = tuple(dict.fromkeys(efficacy))
    plausible = {i for i,w in enumerate(model_weights)
                 if w >= utility.plausible_model_probability or i == int(model_weights.argmax())}
    actions = ACTIONS + (("placebo","weaken") if controls else ())
    baseline = np.array([[predict(f, m, setup) for f in faults] for m in mechanics])
    defer = [_conditional(faults, b,b,faults,w,"defer",utility) for b,w in zip(baseline,within)]

    results = {}
    for action in actions:
        structural = action in ("structural_intervention","placebo","weaken")
        grid = efficacy if action == "structural_intervention" else (None,)
        reasons = []
        if action != "defer":
            if status in ("unsupported","insufficient_evidence"):
                reasons.append("Joint diagnosis lacks support")
            reasons.extend(conflicts)
            if action == "sensor_correction" and not any(sensor_audit.values()):
                reasons.append("Independent sensor check does not corroborate a gain or offset fault")
            if structural and not reference_audit:
                reasons.append("Independent clean displacement check required")
            if action == "structural_intervention" and not qualified:
                reasons.append("Independent repair efficacy qualification required")
        model_rows, predictions, scores = [], [], []
        for i,model in enumerate(mechanics):
            for effect in grid:
                repaired = [transform(f,action,effect) for f in faults]
                after = np.array([predict(f,model,setup) for f in repaired])
                predictions.append(after)
                row = _conditional(faults,baseline[i],after,repaired,within[i],action,utility)
                row.update(model=model.name, efficacy=effect, plausible=i in plausible)
                failures = []
                if structural:
                    if row["damage_probability"] < settings.min_damage_probability:
                        failures.append("Damage probability below threshold")
                    if row["clean_benefit_mm"] < utility.minimum_repair_gain_mm:
                        failures.append("Insufficient clean physical benefit")
                    if row["worsening_probability"] > utility.max_worsening_probability:
                        failures.append("Excess chance of physical worsening")
                    if row["violation_probability"] > utility.max_violation_probability:
                        failures.append("Excess chance of residual displacement exceedance")
                if action == "sensor_correction" and row["sensor_fault_probability"] < utility.minimum_sensor_fault_probability:
                    failures.append("Sensor fault probability below threshold")
                row["improvement_over_defer"] = defer[i]["expected_loss"] - row["expected_loss"]
                if action != "defer" and row["improvement_over_defer"] < utility.minimum_loss_improvement:
                    failures.append("Insufficient utility improvement over defer")
                if i in plausible:
                    reasons.extend(f"{model.name} (efficacy {effect}): {reason}" for reason in failures)
                row["constraint_failures"] = failures
                model_rows.append(row)
                scores.append(row["expected_loss"] * model_weights[i] / len(grid))
        results[action] = dict(eligible=not reasons, reasons=list(dict.fromkeys(reasons)),
                               cost=action_cost(action,utility), expected_loss_known_only=float(sum(scores)),
                               models=model_rows, predictions_known_only=predict_table(
                                   np.repeat(baseline,len(grid),axis=0).reshape(-1,4),
                                   np.array(predictions).reshape(-1,4),
                                   (np.repeat(known,len(grid),axis=0)/len(grid)).ravel()))
    decision = min((a for a in ACTIONS if results[a]["eligible"]),
                   key=lambda a: (results[a]["expected_loss_known_only"], results[a]["cost"],a))
    requests = []
    if decision == "defer":
        if not any(sensor_audit.values()) or conflicts:
            requests.append("Independent gain and offset checks with separate acquisition")
        if not reference_audit or conflicts or status == "unsupported":
            requests.append("Independently measure clean displacement at the declared load")
        if not qualified or not results["structural_intervention"]["eligible"]:
            requests.append("Obtain a separate repair efficacy assessment or review the qualified range")
        if not requests:
            requests.append("Repeat independently acquired measurements and review the model assumptions")
    return dict(version=VERSION, decision=decision, diagnosis=status, posterior=classes, ledger=ledger,
                trace=trace, settings=asdict(settings), utility=asdict(utility), setup=asdict(setup),
                mechanics=[asdict(m) for m in mechanics], qualification=asdict(qualification) if qualification else None,
                diagnostic_credibility=("conflicting_sources" if conflicts else
                    "uncorroborated" if (supported in ("sensor","simultaneous") and not any(sensor_audit.values())
                                         or supported in ("structural","simultaneous") and not reference_audit)
                    else "no_action_specific_conflict_observed"),
                model_disagreement={action: len({bool(row["constraint_failures"])
                                    for row in result["models"] if row["plausible"]}) > 1
                                    for action,result in results.items()},
                credibility=dict(conflicts=conflicts, sensor_audit=sensor_audit, reference_audit=reference_audit,
                                 repair_qualified=qualified, conditional_model_weights=model_weights.tolist()),
                requested_evidence=requests, alternatives=results)
