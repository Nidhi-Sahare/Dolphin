"""Conditional transfer checks for a simulated, reversible target-asset pilot."""
from dataclasses import asdict, dataclass, replace
from math import isfinite

from causaltwin import Evidence, Model, Setup
from causaltwin_boundary import acquire_with_boundary, commitment
from causaltwin_independent import BenchOutcome, Offer, OperatingPoint, _efficacy
from causaltwin_reliability import Fault, Qualification, ReliabilitySettings, plan_reliable, predict


@dataclass(frozen=True)
class TargetPilot:
    record: str
    acquisition: str
    source: str
    episode: str
    asset: str
    point: OperatingPoint
    fraction: float
    before_k: float
    after_k: float
    before_mm: float
    after_mm: float
    stiffness_error: float
    displacement_error: float
    method: str = "spring-restoration-v1"
    status: str = "accepted"


@dataclass(frozen=True)
class PilotProtocol:
    asset: str
    fraction: float = .25
    # Allowance on inferred fractional restoration, conditional on proportional dose.
    transfer_allowance: float = .05


def _trusted(row, offer, instruments, snapshot, episode, blocked):
    if row is None:
        return None, "required observation unavailable"
    if (type(snapshot.now) is not int or type(snapshot.max_age) is not int or snapshot.max_age < 0
            or row.source != offer.source or row.episode != episode or row.status != "accepted"
            or not row.acquisition or not row.record):
        return None, "observation context or freshness metadata invalid"
    anchors = {c for c in snapshot.calibrations if c.instrument.source == row.source}
    receipts = {r for r in snapshot.receipts if r.acquisition == row.acquisition}
    if len(anchors) != 1 or len(receipts) != 1:
        return None, "missing or conflicting anchor or receipt"
    anchor = next(iter(anchors))
    receipt = next(iter(receipts))
    channel = "target_pilot" if isinstance(row,TargetPilot) else "bench"
    roots = anchor.instrument.dependencies | {anchor.authority, row.source}
    if (instruments.get(row.source) != anchor.instrument or anchor.instrument.channel != channel or not anchor.authority
            or roots & blocked or receipt.authority != anchor.authority):
        return None, "enrollment, authority or dependency conflict"
    if (type(receipt.captured_at) is not int
            or not anchor.valid_from <= receipt.captured_at <= snapshot.now <= anchor.valid_until
            or not 0 <= snapshot.now - receipt.captured_at <= snapshot.max_age):
        return None, "observation or calibration outside freshness window"
    try:
        if commitment(row, receipt.captured_at) != receipt.digest:
            return None, "receipt does not bind this observation"
    except (ValueError, TypeError):
        return None, "invalid observed numbers"
    return replace(anchor.instrument, upstream=tuple(sorted(roots))), None


def _overlap(intervals):
    return max(low for low, _ in intervals) <= min(high for _, high in intervals)


PILOT_DOMAIN_ERROR = "pilot action, asset, dose or operating domain differs"
PILOT_EFFICACY_ERROR = "pilot restoration outside modeled efficacy support"


def _pilot_values_reason(row):
    fields = (("before displacement", row.before_mm), ("after displacement", row.after_mm),
              ("displacement uncertainty", row.displacement_error), ("before stiffness", row.before_k),
              ("after stiffness", row.after_k), ("stiffness uncertainty", row.stiffness_error))
    for label, value in fields:
        if value is None:
            return f"pilot {label} is missing"
        if type(value) not in (int, float) or (isinstance(value, float) and not isfinite(value)):
            return f"pilot {label} must be a finite number"
        if value < 0:
            return f"pilot {label} must be nonnegative"
    b, a, u, v = row.before_k, row.after_k, row.stiffness_error, row.displacement_error
    # Use the same numerical envelope as the one-bay measurement intake.
    if not (0 < u < .25 and 0 < v < 1 and u <= b < 1-u and u <= a <= 1-u
            and v <= row.before_mm <= 100 and v <= row.after_mm <= 100):
        return "pilot response or uncertainty outside the supported input range"
    return None


def _pilot_interval(row, protocol, bench_protocol, point, models):
    b, a, u = row.before_k, row.after_k, row.stiffness_error
    v = row.displacement_error
    if (row.asset != protocol.asset or row.method != bench_protocol.method or row.point != point
            or row.fraction != protocol.fraction or not 0 < protocol.fraction < 1
            or not 0 <= protocol.transfer_allowance <= 1
            or not bench_protocol.domain.contains(row.point)):
        return None, [], PILOT_DOMAIN_ERROR
    setup = Setup(point.temperature, point.load)
    observed_before = (row.before_mm-v, row.before_mm+v)
    observed_delta = (row.before_mm-row.after_mm-2*v, row.before_mm-row.after_mm+2*v)
    compatibility = []
    for model in models:
        # The chain response is evaluated at the three supported stiffness values
        # of each bounded observation. This is a finite envelope, not a proof of extrema.
        before = [predict(Fault(1-k,1.,0.),model,setup)[0] for k in (b-u,b,b+u)]
        after = [predict(Fault(1-k,1.,0.),model,setup)[0] for k in (a-u,a,a+u)]
        model_delta = (min(before)-max(after),max(before)-min(after))
        compatible = (_overlap((observed_before, (min(before),max(before))))
                      and _overlap((observed_delta,model_delta)))
        compatibility.append(dict(model=model.name, before=[min(before),max(before)],
                                  reduction=list(model_delta), compatible=compatible))
    if not any(item["compatible"] for item in compatibility):
        return None, compatibility, "measured target response conflicts with mechanical models"
    if observed_delta[0] <= 0:
        return None, compatibility, "pilot displacement reduction unresolved at declared uncertainty"
    corners = [(post-pre)/((1-pre)*row.fraction) for pre in (b-u,b+u) for post in (a-u,a+u)]
    interval = (max(-.3,min(corners)-protocol.transfer_allowance),
                min(1.,max(corners)+protocol.transfer_allowance))
    if interval[0] > interval[1]:
        return None, compatibility, PILOT_EFFICACY_ERROR
    return interval, compatibility, None


OUTCOMES = {"structural_intervention": "Repair", "defer": "Defer", "sensor_correction": "Correct sensor"}


def _recommendation(action, previous_action, reason, unavailable=None, conflict="none"):
    if unavailable:
        outcome, reason = "Cannot assess", unavailable
    elif action != "defer" and action == previous_action:
        outcome = "Recommendation unchanged"
    else:
        outcome = OUTCOMES[action]
    return dict(outcome=outcome, reason=reason, conflict=conflict)


def _displacement_ranges(before_pilot, with_pilot=None):
    analysis = with_pilot or before_pilot
    return dict(
        basis="pilot_qualified" if with_pilot else "before_pilot",
        action_intervals_mm={
            action: option["predictions_known_only"]["clean_displacement_mm"]["counterfactual"]["interval90"]
            for action, option in analysis["alternatives"].items()
        },
    )


def acquire_transfer(primary, instruments, *, snapshot, offers, collect, episode, protocol, pilot_protocol,
                     point=OperatingPoint(), compromised=(), revoked=(), budget=1.25,
                     require_target=True, previous_action=None, include_model_ranges=False):
    """Require in-domain target evidence before following a bench-based repair."""
    primary, instruments = tuple(primary), tuple(instruments)
    registry = {i.source:i for i in instruments}
    offers = tuple(offers)
    added = {offer.key:offer for offer in offers if offer.key in ("replicate_bench","target_pilot")}
    report = acquire_with_boundary(primary,instruments,snapshot=snapshot,
                                   offers=[o for o in offers if o.key not in added],collect=collect,
                                   episode=episode,protocol=protocol,point=point,compromised=compromised,
                                   revoked=revoked,budget=budget)
    assessment = dict(status="not_required", reasons=[], purchases=[], evidence=[], compatibility=[], interval=None)
    if report["decision"] != "structural_intervention":
        action = report["decision"]
        unavailable = None
        if report["diagnosis"] == "unsupported":
            unavailable = "Primary evidence is outside the fixed causal model's support"
        elif "audit_reference" not in report["independent_channels"]:
            unavailable = "No usable independent displacement measurement is available"
        elif not protocol.domain.contains(point):
            unavailable = "The operating point is outside the declared transfer domain"
        reason = ("No modeled intervention passed the evidence and utility checks" if action == "defer"
                  else "Independent evidence supports a modeled sensor correction")
        if include_model_ranges:
            report["modeled_displacement"] = _displacement_ranges(report["analysis"])
        return dict(**report, transfer=assessment,
                    recommendation=_recommendation(action, previous_action, reason, unavailable))

    blocked = set(compromised) | set(revoked) | snapshot.revoked
    observed = report["evidence"]
    used = {row["acquisition"] for row in observed}
    roots = {node for row in observed for node in row["dependencies"]}
    for row in primary:
        if row.source in registry:
            roots.update(registry[row.source].dependencies)
            roots.update(c.authority for c in snapshot.calibrations if c.instrument.source == row.source)
    spent = report["acquisition_cost"]
    base_interval = report["qualification"]
    intervals = [(base_interval["low"],base_interval["high"])]

    def buy(key, expected_type):
        nonlocal spent
        offer = added.get(key)
        if not offer or not isfinite(offer.cost) or offer.cost < 0 or spent + offer.cost > budget + 1e-12:
            return None, None, "observation missing or outside acquisition budget"
        row = collect(offer)
        spent += offer.cost
        assessment["purchases"].append(dict(key=key,cost=offer.cost,returned=row is not None))
        if isinstance(row,expected_type):
            if isinstance(row, TargetPilot):
                invalid = _pilot_values_reason(row)
                if invalid:
                    return None, None, invalid
            if row.acquisition in used:
                return None, None, "reused acquisition is not independent"
            instrument, reason = _trusted(row,offer,registry,snapshot,episode,blocked)
            if instrument and instrument.dependencies & roots:
                return None, None, "observation shares a dependency with existing evidence"
            if instrument:
                used.add(row.acquisition)
                roots.update(instrument.dependencies)
                assessment["evidence"].append(dict(asdict(row), dependencies=sorted(instrument.dependencies)))
                return row,instrument,None
            return None,None,reason
        return None,None,"required observation unavailable or wrong type"

    unavailable = None
    conflict = "none"
    rerun = None
    if "replicate_bench" in added:
        extra, instrument, reason = buy("replicate_bench", BenchOutcome)
        if extra:
            estimate, _, errors = _efficacy([(extra,instrument)],protocol,point,set())
            if estimate:
                intervals.append((estimate.low,estimate.high))
                if not _overlap(intervals):
                    assessment["reasons"].append("independent bench estimates conflict")
            else:
                assessment["reasons"].extend(row["reason"] for row in errors)
        elif reason:
            assessment["reasons"].append(reason)

    if not assessment["reasons"]:
        pilot, _, reason = buy("target_pilot",TargetPilot)
        if pilot is None and (require_target or "target_pilot" in added):
            unavailable = reason
        if pilot:
            models = [Model(**row) for row in report["analysis"]["mechanics"]]
            plausible = {r["model"] for r in report["analysis"]["alternatives"]["structural_intervention"]["models"]
                         if r["plausible"]}
            interval, checks, reason = _pilot_interval(
                pilot,pilot_protocol,protocol,point,[model for model in models if model.name in plausible])
            if reason in (PILOT_DOMAIN_ERROR, PILOT_EFFICACY_ERROR):
                unavailable = reason
            elif reason == "measured target response conflicts with mechanical models":
                conflict = "sensor-vs-structural"
            assessment["compatibility"] = checks
            if interval:
                intervals.append(interval)
                if not _overlap(intervals):
                    reason = "target attainment conflicts with bench efficacy"
                    conflict = "bench-vs-target"
            if not reason:
                # Intersect eligibility by retaining the conservative hull for utility.
                low, high = min(lo for lo,_ in intervals),max(hi for _,hi in intervals)
                assessment["interval"] = [low,high]
                context = report["analysis"]
                evidence = [Evidence(row["signal"],row["value"],row["status"])
                            for row in context["ledger"]]
                rerun = plan_reliable(evidence,mechanics=models,setup=Setup(point.temperature,point.load),
                                      settings=ReliabilitySettings(**context["settings"]),
                                      qualification=Qualification(low,high,"conditional transfer hull"))
                assessment["predicted_repair_loss"] = rerun["alternatives"]["structural_intervention"][
                    "expected_loss_known_only"]
                if rerun["decision"] != "structural_intervention":
                    reason = "repair fails robust utility or response limits under transfer uncertainty"
        if reason:
            assessment["reasons"].append(reason)

    assessment["status"] = "supported_under_protocol" if not assessment["reasons"] else "defer"
    final = "defer" if assessment["reasons"] else report["decision"]
    if final == "defer":
        report["eligible"]["structural_intervention"] = False
        report["reasons"]["structural_intervention"].extend(assessment["reasons"])
        report["requests"].extend(assessment["reasons"])
    reason = (assessment["reasons"][0] if assessment["reasons"] else
              "The synthetic pilot is compatible under the declared protocol and repair passes the modeled checks")
    if include_model_ranges:
        report["modeled_displacement"] = _displacement_ranges(report["analysis"], rerun)
    return {**report, "decision":final, "acquisition_cost":spent, "transfer":assessment,
            "recommendation": _recommendation(final, previous_action, reason, unavailable, conflict)}
