"""Independent acquisition and utility-aware decisions for the synthetic one-bay model."""
from dataclasses import asdict, dataclass, replace
from math import isfinite

from causaltwin import ACTIONS, Evidence, Setup, DEFAULT_SETTINGS
from causaltwin_reliability import (
    CHANNELS, DEFAULT_MECHANICS, Qualification, ReliabilitySettings, plan_reliable,
)


@dataclass(frozen=True)
class Instrument:
    """Metadata bound by trusted intake, with canonical transitive upstream roots."""
    source: str
    sensor: str
    calibration: str
    upstream: tuple[str, ...]
    channel: str
    provenance: str

    @property
    def dependencies(self):
        return {self.sensor, self.calibration, *self.upstream}


@dataclass(frozen=True)
class Acquisition:
    record: str
    acquisition: str
    source: str
    episode: str
    channel: str
    value: float
    sigma: float
    status: str = "accepted"


@dataclass(frozen=True)
class OperatingPoint:
    load: float = 1000.
    temperature: float = 40.
    stiffness: float = 1.
    mass: float = 1.
    frequency: float = 3.


@dataclass(frozen=True)
class TransferDomain:
    load: tuple[float, float] = (900., 1100.)
    temperature: tuple[float, float] = (35., 45.)
    stiffness: tuple[float, float] = (.96, 1.04)
    mass: tuple[float, float] = (.96, 1.04)
    frequency: tuple[float, float] = (3., 3.)

    def contains(self, point):
        values = asdict(point)
        return all(lo <= values[key] <= hi for key, (lo, hi) in asdict(self).items())


@dataclass(frozen=True)
class BenchOutcome:
    record: str
    acquisition: str
    source: str
    episode: str
    operating_point: OperatingPoint
    before_k: float
    after_k: float
    error_bound: float
    method: str = "spring-restoration-v1"
    status: str = "accepted"


@dataclass(frozen=True)
class BenchProtocol:
    sources: tuple[str, ...]
    domain: TransferDomain = TransferDomain()
    transfer_bound: float = .05
    method: str = "spring-restoration-v1"


@dataclass(frozen=True)
class Offer:
    key: str
    source: str
    cost: float


def _admit(records, instruments, episode, blocked):
    """Reject ambiguous acquisition identity before admitting any representative."""
    groups = {}
    for row in records:
        groups.setdefault(row.acquisition, []).append(row)
    accepted, ledger = [], []
    for group in groups.values():
        versions = {replace(row, record="") for row in group}
        first = min(group, key=lambda row: row.record)
        used = False
        for row in group:
            instrument = instruments.get(row.source)
            reason = ""
            if not row.record or not row.acquisition or row.episode != episode:
                reason = "missing acquisition binding or different episode"
            elif len(versions) != 1:
                reason = "conflicting or relabeled acquisition"
            elif not instrument or instrument.dependencies & blocked or instrument.source in blocked:
                reason = "unknown, compromised or revoked acquisition path"
            elif row.status != "accepted":
                reason = "measurement unavailable"
            elif isinstance(row, Acquisition) and row.channel != instrument.channel:
                reason = "instrument is not enrolled for channel"
            elif isinstance(row, BenchOutcome) and instrument.channel != "bench":
                reason = "instrument is not enrolled for bench testing"
            elif row != first or used:
                reason = "duplicate acquisition"
            if not reason:
                accepted.append((row, instrument))
                used = True
            ledger.append(dict(**asdict(row), accepted=not reason, reason=reason,
                               provenance=instrument.provenance if instrument else None,
                               dependencies=sorted(instrument.dependencies) if instrument else []))
    return accepted, ledger


def _physical_panel(primary, candidates):
    """Use disjoint acquisition paths and one contribution per physical observable."""
    accepted, rejected, used_paths = [], [], set(primary)
    channels = set()
    for row, instrument in sorted(candidates, key=lambda item: (item[0].channel, item[0].sigma, item[0].record)):
        if row.channel not in ("audit_reference", "audit_gain", "audit_offset"):
            continue
        if (not isfinite(row.value) or abs(row.value) > 100 or not isfinite(row.sigma) or
                not 0 < row.sigma <= 20 * CHANNELS[row.channel][0]):
            rejected.append(dict(record=row.record, reason="invalid value or uncertainty"))
        elif instrument.dependencies & used_paths or row.channel in channels:
            rejected.append(dict(record=row.record, reason="dependent or already represented measurement"))
        else:
            accepted.append(row)
            used_paths.update(instrument.dependencies)
            channels.add(row.channel)
    return accepted, rejected, used_paths


def _efficacy(accepted, protocol, operating_point, used_paths):
    """Bound efficacy from observed, normalized pre/post stiffness with interval arithmetic."""
    evidence, errors = [], []
    dependencies = set(used_paths)
    for sample, instrument in sorted(accepted, key=lambda item: item[0].record):
        if (not protocol or sample.source not in protocol.sources or sample.method != protocol.method or
                not protocol.domain.contains(sample.operating_point) or not protocol.domain.contains(operating_point)):
            errors.append(dict(record=sample.record, reason="bench method or transfer domain mismatch"))
            continue
        if instrument.dependencies & dependencies:
            errors.append(dict(record=sample.record, reason="bench shares a dependency or calibration path"))
            continue
        b, a, u = sample.before_k, sample.after_k, sample.error_bound
        if not (isfinite(u) and 0 < u <= .25 and 0 <= b-u <= b+u < 1
                and 0 <= a-u <= a+u <= 1.10 and 0 <= protocol.transfer_bound <= 1):
            errors.append(dict(record=sample.record, reason="bench response or uncertainty is uninformative"))
            continue
        # e = 1 - (1 - after) / (1 - before). Enumerate extrema incl. over-restoration.
        values = [1 - (1 - post)/(1 - pre) for pre in (b-u,b+u) for post in (a-u,a+u)]
        raw_low = min(values) - protocol.transfer_bound
        raw_high = max(values) + protocol.transfer_bound
        if raw_high < -.3 or raw_low > 1:
            errors.append(dict(record=sample.record, reason="bench outcome exceeds modeled efficacy support"))
            continue
        evidence.append(dict(record=sample.record, observed_before=b, observed_after=a,
                             measured_effect=(a-b)/(1-b), transfer_interval=[max(-.3,raw_low), min(1.,raw_high)]))
        dependencies.update(instrument.dependencies)
    bounds = [row["transfer_interval"] for row in evidence]
    if bounds and max(lo for lo, _ in bounds) > min(hi for _, hi in bounds):
        return None, evidence, errors + [{"reason":"conflicting bench outcome intervals"}]
    if not bounds:
        return None, evidence, errors
    low, high = min(lo for lo, _ in bounds), max(hi for _, hi in bounds)
    return Qualification(low, high, "admitted bench outcome hull"), evidence, errors


def decide(primary, acquisitions, bench, instruments, *, episode, protocol=None, point=OperatingPoint(),
           compromised=(), revoked=(), advisory=(), robust=True):
    """The decision consumes observations through the trusted intake, no evaluator state."""
    instruments = tuple(instruments)
    registry = {value.source:value for value in instruments}
    if len(registry) != len(instruments) or any(
        not all((i.source,i.sensor,i.calibration,i.upstream,i.provenance)) for i in instruments
    ):
        raise ValueError("incomplete or duplicate instrument enrollment")
    blocked = set(compromised) | set(revoked)
    raw, ledger = _admit((*primary,*acquisitions,*bench), registry, episode, blocked)
    # Include enrolled primary lineages even when their recordings were rejected.
    primary_paths = set().union(*(registry[row.source].dependencies for row in primary if row.source in registry))
    panel, discarded, paths = _physical_panel(
        primary_paths, [(row, inst) for row, inst in raw if isinstance(row, Acquisition)])
    qualifier, estimates, bench_errors = _efficacy(
        [(row, inst) for row, inst in raw if isinstance(row, BenchOutcome)],protocol,point,paths)
    noise_scale = max([1.] + [row.sigma/CHANNELS[row.channel][0] for row in panel])
    setup = Setup(point.temperature,point.load)
    models = tuple(replace(model, stiffness=model.stiffness * point.stiffness, mass=model.mass * point.mass)
                   for model in DEFAULT_MECHANICS)
    settings = ReliabilitySettings(noise_scale=noise_scale)
    report = plan_reliable(tuple(Evidence(row.channel,row.value) for row in panel),mechanics=models,
                           setup=setup,settings=settings,qualification=qualifier)
    utility = DEFAULT_SETTINGS
    options = report["alternatives"]
    reasons, enabled = {}, {"defer":True}
    for action in ("sensor_correction","structural_intervention"):
        veto = []
        if point.frequency != 3:
            veto.append("mechanical response is unsupported at the requested frequency")
        got = {row.channel for row in panel}
        if "audit_reference" not in got:
            veto.append("independent clean displacement is required to resolve structural ambiguity")
        if action == "sensor_correction" and "audit_gain" not in got:
            veto.append("independent calibration gain is required")
        if action == "structural_intervention" and qualifier is None:
            veto.append("valid intervention outcome evidence in the current operating domain is required")
        if robust:
            veto.extend(options[action]["reasons"])
        else:
            expected = options["defer"]["expected_loss_known_only"]-options[action]["expected_loss_known_only"]
            rows = options[action]["models"]
            weights = dict(zip((m["name"] for m in report["mechanics"]),
                               report["credibility"]["conditional_model_weights"]))
            repeats = len(rows)//len(weights)

            def mean(field):
                return sum(row[field]*weights[row["model"]]/repeats for row in rows)

            if report["diagnosis"] in ("unsupported","insufficient_evidence") or expected < utility.minimum_loss_improvement:
                veto.append("insufficient modeled expected net utility or diagnostic support")
            if action == "sensor_correction" and (
                not any(report["credibility"]["sensor_audit"].values()) or
                mean("sensor_fault_probability") < utility.minimum_sensor_fault_probability
            ):
                veto.append("independent sensor evidence does not support correction")
            if action == "structural_intervention" and (
                mean("clean_benefit_mm") < utility.minimum_repair_gain_mm or
                mean("damage_probability") < settings.min_damage_probability or
                mean("violation_probability") > utility.max_violation_probability or
                mean("worsening_probability") > utility.max_worsening_probability
            ):
                veto.append("average structural benefit or probability constraints failed")
        reasons[action] = list(dict.fromkeys(veto))
        enabled[action] = not veto
    action = min((a for a in ACTIONS if enabled[a]),
                 key=lambda a:(options[a]["expected_loss_known_only"],options[a]["cost"],a))
    missing = []
    if action == "defer":
        missing = reasons["sensor_correction"] + reasons["structural_intervention"]
    return dict(decision=action, eligible=enabled, reasons=reasons, requests=list(dict.fromkeys(missing)),
                evidence=ledger, discarded=discarded, independent_channels=[row.channel for row in panel],
                qualification=asdict(qualifier) if qualifier else None, observed_outcomes=estimates,
                untrusted_assumptions=list(advisory), bench_errors=bench_errors, diagnosis=report["diagnosis"],
                posterior=report["posterior"], analysis=report)


def acquire(primary, instruments, *, offers, collect, episode, budget=.85, **context):
    """Use action-specific request templates. The collector sees only the selected offer."""
    primary, instruments = tuple(primary), tuple(instruments)
    acquisitions, bench, purchases = [], [], []
    offers = {offer.key:offer for offer in offers}
    if any(not isfinite(o.cost) or o.cost < 0 for o in offers.values()) or not isfinite(budget) or budget < 0:
        raise ValueError("invalid cost or budget")
    spent = 0.
    while True:
        result = decide(primary, acquisitions, bench, instruments, episode=episode, **context)
        if result["decision"] != "defer":
            break
        got = result["independent_channels"]
        # Physical displacement and instrument gain address distinct ambiguities.
        # A bench check is useful only when the independent panel supports damage.
        if "audit_reference" not in got:
            key = "audit_reference"
        elif "audit_gain" not in got:
            key = "audit_gain"
        elif result["posterior"]["structural"] + result["posterior"]["simultaneous"] >= .60:
            key = next((k for k in ("bench", "bench_repeat") if k in offers), None)
        else:
            key = None
        offer = offers.pop(key, None)
        if offer is None or spent + offer.cost > budget + 1e-12:
            break
        reply = collect(offer)
        if reply is not None:
            if reply.source != offer.source:
                raise ValueError("collector returned a different source")
            if isinstance(reply, Acquisition) and reply.channel == key:
                acquisitions.append(reply)
            elif isinstance(reply, BenchOutcome) and key in ("bench","bench_repeat"):
                bench.append(reply)
            else:
                raise ValueError("collector returned a different acquisition type")
        spent += offer.cost
        purchases.append(dict(key=key, source=offer.source, cost=offer.cost, returned=reply is not None))
    return dict(**result, acquisition_cost=spent, purchases=purchases)
