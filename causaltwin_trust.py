"""Provenance and qualification policy for the synthetic one-bay planner.

The trusted intake binds sources and acquisition IDs before calling this module.
"""
from dataclasses import asdict, dataclass
from itertools import chain
from math import isfinite

from causaltwin import ACTIONS, Evidence, Setup, DEFAULT_SETTINGS
from causaltwin_reliability import CHANNELS, Qualification, plan_reliable


@dataclass(frozen=True)
class Source:
    name: str
    channels: tuple[str, ...] = ()
    parents: tuple[str, ...] = ()
    assurance: str = "registered"  # registered, reference, fragile, unknown


@dataclass(frozen=True)
class Reading:
    record: str
    acquisition: str
    source: str
    episode: str
    evidence: Evidence


@dataclass(frozen=True)
class BenchRule:
    source: str
    method: str
    asset: str
    action: str = "spring-0-restore"
    load: tuple[float, float] = (900., 1100.)
    temperature: tuple[float, float] = (35., 45.)
    measured_error_bound: float = .045
    transfer_allowance: float = .065
    max_age: int = 5


@dataclass(frozen=True)
class BenchObservation:
    source: str
    acquisition: str
    episode: str
    method: str
    asset: str
    action: str
    observed: float
    load: float
    temperature: float
    epoch: int


@dataclass(frozen=True)
class RangeClaim:
    low: float
    high: float
    source: str
    kind: str = "assumed"


def lineage_registry(sources):
    """Return immutable ancestry sets from enrolled dependency metadata."""
    sources = tuple(sources)
    by_id = {item.name: item for item in sources}
    if len(by_id) != len(sources) or any(not name for name in by_id):
        raise ValueError("invalid source registry")
    paths = {}

    def expand(name, visiting):
        if name in visiting or name not in by_id:
            raise ValueError("dependency cycle or missing registered ancestor")
        if name not in paths:
            item = by_id[name]
            if item.assurance not in ("registered", "reference", "fragile", "unknown"):
                raise ValueError("invalid source assurance")
            paths[name] = frozenset({name}).union(*(expand(parent, visiting | {name}) for parent in item.parents))
        return paths[name]

    for key in by_id:
        expand(key, set())
    return by_id, paths


def _select(readings, sources, paths, episode):
    """Use one likelihood contribution per dependent component without a covariance model."""
    ledger, records = [], {}
    for reading in readings:
        entry = dict(asdict(reading), admitted=False, reason="")
        ledger.append(entry)
        source = sources.get(reading.source)
        signal = reading.evidence.signal
        if not reading.record or not reading.acquisition or reading.episode != episode:
            entry["reason"] = "missing acquisition metadata or mismatched episode"
        elif not source or signal not in source.channels or signal not in CHANNELS:
            entry["reason"] = "source not enrolled for channel"
        elif any(sources[node].assurance == "unknown" for node in paths[source.name]):
            entry["reason"] = "unknown source or dependency assurance"
        elif signal.startswith("audit_") and source.assurance != "reference":
            entry["reason"] = "audit channel lacks enrolled reference"
        elif reading.evidence.status != "accepted":
            entry["reason"] = "measurement unavailable or unreliable"
        elif (reading.evidence.value is None or not isfinite(reading.evidence.value)
              or abs(reading.evidence.value) > 100):
            entry["reason"] = "invalid numeric observation"
        else:
            entry["lineage"] = sorted(paths[source.name])
            records.setdefault(reading.acquisition, []).append((reading, entry))

    admitted = []
    for group in records.values():
        # Retransmissions of an immutable acquisition are one observation. Mutation is rejected.
        keys = {(r.source, r.evidence) for r, _ in group}
        if len(keys) != 1:
            for _, entry in group:
                entry["reason"] = "conflicting or relabeled acquisition"
            continue
        group.sort(key=lambda item: item[0].record)
        admitted.append(group[0])
        for _, entry in group[1:]:
            entry["reason"] = "duplicate acquisition"

    components = []
    for reading, entry in admitted:
        lineage = set(paths[reading.source])
        joined, separate = [(reading, entry)], []
        for nodes, previous in components:
            if nodes & lineage:
                joined.extend(previous)
                lineage.update(nodes)
            else:
                separate.append((nodes, previous))
        components = separate + [(lineage, joined)]

    # Provenance and declared precision determine which reading represents each component.
    # An audit sharing a dependency with primary evidence cannot serve as corroboration.
    choices = []
    for nodes, component in components:
        primary = any(not reading.evidence.signal.startswith("audit_") for reading, _ in component)
        audit = any(reading.evidence.signal.startswith("audit_") for reading, _ in component)
        if primary and audit:
            for reading, entry in component:
                if reading.evidence.signal.startswith("audit_"):
                    entry["reason"] = "reference shares a dependency with primary evidence"
        pool = [(r,e) for r,e in component if not e["reason"]]
        selected, picked = min(pool, key=lambda item: (
            CHANNELS[item[0].evidence.signal][0], item[0].evidence.signal, item[0].record))
        for _, entry in pool:
            if entry is not picked:
                entry["reason"] = "dependent measurement omitted from likelihood"
        fragile = any(sources[node].assurance == "fragile" for node in nodes)
        choices.append((selected,picked,fragile,frozenset(nodes)))

    by_channel = {}
    for item in sorted(choices,key=lambda row:(row[2],row[0].record)):
        reading, entry, _, _ = item
        key = reading.evidence.signal
        if key in by_channel:
            entry["reason"] = "channel already represented"
        else:
            entry["admitted"] = True
            by_channel[key] = item
    return tuple(by_channel.values()), ledger


def _qualify(bench, rules, sources, paths, selected, claims, episode, asset, setup, epoch):
    by_source = {rule.source:rule for rule in rules}
    if len(by_source) != len(rules):
        raise ValueError("duplicate bench rules")
    ledger = []
    bounds = []
    bench = tuple(bench)
    by_acquisition = {}
    for sample in bench:
        by_acquisition.setdefault(sample.acquisition, set()).add(sample)
    measurement_nodes = set(chain.from_iterable(item[3] for item in selected))
    measurement_acquisitions = {item[0].acquisition for item in selected}
    counted = set()
    for sample in bench:
        rule = by_source.get(sample.source)
        enrolled = sources.get(sample.source)
        entry = dict(asdict(sample),accepted=False,reason="")
        ledger.append(entry)
        if not rule or not enrolled or enrolled.assurance != "reference":
            entry["reason"] = "no authoritative qualification rule or source"
        elif (sample.acquisition in measurement_acquisitions or paths[sample.source] & measurement_nodes) or any(
                sources[node].assurance in ("unknown","fragile") for node in paths[sample.source]):
            entry["reason"] = "qualification has a shared or uncertain dependency"
        elif (sample.episode != episode or not sample.acquisition or rule.asset != asset or
              (sample.method,sample.asset,sample.action) != (rule.method,rule.asset,rule.action) or
              rule.action != "spring-0-restore"):
            entry["reason"] = "qualification method, action, asset or episode mismatch"
        elif (type(sample.epoch) is not int or not 0 <= epoch - sample.epoch <= rule.max_age or
              not rule.load[0] <= sample.load <= rule.load[1] or
              not rule.load[0] <= setup.load <= rule.load[1] or
              not rule.temperature[0] <= sample.temperature <= rule.temperature[1] or
              not rule.temperature[0] <= setup.temperature <= rule.temperature[1]):
            entry["reason"] = "qualification expired or outside its transfer domain"
        elif (not -.3 <= sample.observed <= 1 or not isfinite(rule.measured_error_bound) or
              not isfinite(rule.transfer_allowance) or min(rule.measured_error_bound,rule.transfer_allowance) < 0):
            entry["reason"] = "invalid observed efficacy or uncertainty bounds"
        elif len(by_acquisition[sample.acquisition]) != 1:
            entry["reason"] = "conflicting qualification acquisition"
        elif sample.acquisition in counted:
            entry["reason"] = "duplicate qualification acquisition"
        else:
            counted.add(sample.acquisition)
            width = rule.measured_error_bound + rule.transfer_allowance
            entry["interval"] = [max(-.3,sample.observed-width),min(1.,sample.observed+width)]
            entry["accepted"] = True
            bounds.append(entry["interval"])
    interval = None
    if bounds:
        # A conservative hull avoids acquiring artificial precision from repeats.
        interval = Qualification(min(lo for lo,_ in bounds),max(hi for _,hi in bounds),"observed bench transfer hull")
    return interval, dict(observations=ledger, unverified_claims=[asdict(claim) for claim in claims],
                          estimated_interval=asdict(interval) if interval else None)


def plan_trusted(readings, sources, *, episode, asset="bay-1", setup=Setup(), epoch=0, bench=(), rules=(),
                 claims=(), utility=DEFAULT_SETTINGS, robust=True):
    if not episode or type(epoch) is not int:
        raise ValueError("invalid decision context")
    by_id, paths = lineage_registry(sources)
    selected, ledger = _select(tuple(readings),by_id,paths,episode)
    qualification, qualification_log = _qualify(bench,tuple(rules),by_id,paths,selected,claims,
                                                episode,asset,setup,epoch)
    report = plan_reliable([entry[0].evidence for entry in selected],setup=setup,utility=utility,
                           qualification=qualification,controls=True)
    estimates = report["alternatives"]
    # Same qualified data and utility. The ordinary comparator tests posterior average constraints.
    model_weights = dict(zip((m["name"] for m in report["mechanics"]),
                             report["credibility"]["conditional_model_weights"]))

    def ordinary_passes(action):
        rows = estimates[action]["models"]
        repeats = len(rows)//len(model_weights)

        def avg(field):
            return sum(r[field]*model_weights[r["model"]]/repeats for r in rows)

        if report["diagnosis"] in ("unsupported","insufficient_evidence") or report["credibility"]["conflicts"]:
            return False
        if avg("improvement_over_defer") < utility.minimum_loss_improvement:
            return False
        if action == "sensor_correction":
            return any(report["credibility"]["sensor_audit"].values()) and (
                avg("sensor_fault_probability") >= utility.minimum_sensor_fault_probability)
        return (qualification is not None and report["credibility"]["reference_audit"]
                and avg("damage_probability") >= .80 and avg("clean_benefit_mm") >= utility.minimum_repair_gain_mm
                and avg("violation_probability") <= utility.max_violation_probability
                and avg("worsening_probability") <= utility.max_worsening_probability)

    eligible = {action: ("defer" == action or ordinary_passes(action)) for action in ACTIONS} if not robust else {
        action: estimates[action]["eligible"] for action in ACTIONS}
    exclusions = []
    if robust:
        for reading, _, fragile, nodes in selected:
            if not fragile or not any(eligible[action] for action in ACTIONS if action != "defer"):
                continue
            variant = plan_reliable([entry[0].evidence for entry in selected if not entry[3] & nodes],
                                    setup=setup,utility=utility,qualification=qualification)
            for action in ACTIONS:
                eligible[action] &= variant["alternatives"][action]["eligible"]
            exclusions.append(dict(removed=reading.evidence.signal, dependencies=sorted(nodes),
                                   preference=variant["decision"],
                                   eligible={a:variant["alternatives"][a]["eligible"] for a in ACTIONS}))
    choice = min((a for a in ACTIONS if eligible[a]),
                 key=lambda a:(estimates[a]["expected_loss_known_only"],estimates[a]["cost"],a))
    requesting = [] if choice != "defer" else list(report["requested_evidence"])
    if choice == "defer" and exclusions:
        requesting.append("Replace fragile evidence with a measurement on a disjoint registered path")
    return dict(decision=choice,eligible=eligible,provenance=ledger,qualification=qualification_log,
                exclusions=exclusions,requesting=requesting,analysis=report)


@dataclass(frozen=True)
class Offer:
    key: str
    cost: float


def acquire_and_plan(readings, sources, *, offers, collect, budget=.80, eager=False, robust=True,
                     bench=(), **context):
    """Choose from priced registered measurements before their values are revealed.

    The collector is a trusted acquisition callback. Selection uses a benefit ceiling
    from current model predictions, rather than assuming every new reading will help.
    """
    available = {offer.key:offer.cost for offer in offers}
    if any(key not in ("audit_gain","audit_offset","audit_reference","bench") or
           not isfinite(cost) or cost < 0 for key,cost in available.items()):
        raise ValueError("invalid acquisition offer")
    if not isfinite(budget) or budget < 0:
        raise ValueError("invalid acquisition budget")
    readings, bench, purchases = list(readings), list(bench), []
    spent = 0.
    while True:
        result = plan_trusted(readings,sources,bench=bench,robust=robust,**context)
        if not eager and (result["decision"] != "defer" or result["analysis"]["credibility"]["conflicts"]):
            break
        fitted = result["analysis"]
        estimates = fitted["alternatives"]
        defer_loss = estimates["defer"]["expected_loss_known_only"]
        sensor = defer_loss - estimates["sensor_correction"]["expected_loss_known_only"]
        # Upper screen for the repair prospect. Its current estimate may assume a weak range.
        repair = max(r["improvement_over_defer"] for r in estimates["structural_intervention"]["models"])
        support = fitted["posterior"]
        sensor_support = support["sensor"] + support["simultaneous"]
        structural_support = support["structural"] + support["simultaneous"]
        options = {}
        for key,cost in available.items():
            if spent+cost > budget+1e-12:
                continue
            if eager:
                options[key] = -cost
            elif (key == "audit_reference" and sensor_support >= .45 and sensor > cost
                  and any(v["removed"] == "reference" for v in result["exclusions"])):
                options[key] = sensor - cost + .10
            elif key in ("audit_gain","audit_offset") and sensor_support >= .45 and sensor > cost:
                # Offset checks are most useful when the measured gain is nominal.
                gain = next((r.evidence.value for r in readings if r.evidence.signal == "gain_check" and
                             r.evidence.status == "accepted"),None)
                preferred = "audit_offset" if gain is not None and abs(gain-1) <= .05 else "audit_gain"
                options[key] = sensor-cost + (.08 if key == preferred else 0.)
            elif key in ("audit_reference","bench") and structural_support >= .45 and repair > cost:
                if key == "bench" and not result["analysis"]["credibility"]["reference_audit"]:
                    continue
                options[key] = repair-cost
        if not options:
            break
        key = min(options,key=lambda value:(-options[value],available[value],value))
        cost = available.pop(key)
        observed = collect(key)
        spent += cost
        if isinstance(observed,Reading) and observed.evidence.signal == key:
            readings.append(observed)
        elif key == "bench" and isinstance(observed,BenchObservation):
            bench.append(observed)
        elif observed is not None:
            raise ValueError("unexpected acquisition response")
        purchases.append(dict(key=key,cost=cost,returned=observed is not None))
    return dict(**result, acquisition_cost=spent, purchases=purchases)
