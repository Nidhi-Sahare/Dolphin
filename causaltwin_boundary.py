"""Admission of one-bay evidence against a separately supplied trust snapshot."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json

from causaltwin_independent import Acquisition, BenchOutcome, Instrument, acquire


@dataclass(frozen=True)
class Calibration:
    instrument: Instrument
    authority: str
    valid_from: int
    valid_until: int


@dataclass(frozen=True)
class Receipt:
    acquisition: str
    authority: str
    captured_at: int
    digest: str


@dataclass(frozen=True)
class TrustSnapshot:
    """Records and clock supplied independently of the acquisition collector."""
    calibrations: tuple[Calibration, ...]
    receipts: tuple[Receipt, ...]
    now: int
    max_age: int
    revoked: frozenset[str] = frozenset()


def commitment(row, captured_at):
    """Bind a canonical observation, including provenance-relevant fields and time."""
    fields = asdict(row)
    # A retransmission may have a different presentation label.
    del fields["record"]
    payload = json.dumps([type(row).__name__, captured_at, fields], sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode()).hexdigest()


def _index(items, key):
    result = {}
    for item in items:
        result.setdefault(key(item), set()).add(item)
    return result


def acquire_with_boundary(primary, instruments, *, snapshot, offers, collect, episode,
                          compromised=(), revoked=(), robust=True, **options):
    """Reject observable trust violations before passing a record to the existing planner.

    The collector cannot supply the trust snapshot. A consistent but false record
    committed by the trusted external authority remains outside this check.
    """
    instruments = tuple(instruments)
    registry = {i.source: i for i in instruments}
    if len(registry) != len(instruments):
        raise ValueError("duplicate instrument source")
    blocked = set(compromised) | set(revoked) | snapshot.revoked
    calibrations = _index(snapshot.calibrations, lambda c: c.instrument.source)
    receipts = _index(snapshot.receipts, lambda r: r.acquisition)
    rejected = []

    def reject(offer, reason):
        rejected.append(dict(source=offer.source, key=offer.key, reason=reason))

    available = []
    for offer in offers:
        entries = calibrations.get(offer.source, ())
        if len(entries) != 1:
            reject(offer, "missing or conflicting calibration anchor")
            continue
        binding = next(iter(entries))
        expected = binding.instrument
        if registry.get(offer.source) != expected:
            reject(offer, "instrument enrollment disagrees with calibration anchor")
        elif not binding.authority or (expected.dependencies | {binding.authority, expected.source}) & blocked:
            reject(offer, "revoked or compromised trust path")
        elif (type(snapshot.now) is not int or type(snapshot.max_age) is not int or snapshot.max_age < 0
              or type(binding.valid_from) is not int or type(binding.valid_until) is not int
              or not binding.valid_from <= snapshot.now <= binding.valid_until):
            reject(offer, "calibration expired or trusted clock unavailable")
        else:
            available.append(offer)

    def receive(offer):
        row = collect(offer)
        if row is None:
            return None
        is_bench = offer.key in ("bench", "bench_repeat")
        if ((is_bench and not isinstance(row, BenchOutcome))
                or (not is_bench and (not isinstance(row, Acquisition) or row.channel != offer.key))
                or row.source != offer.source or row.episode != episode):
            reject(offer, "acquisition does not match offer or episode")
            return None
        binding = next(iter(calibrations[offer.source]))
        entries = receipts.get(row.acquisition, ())
        if len(entries) != 1:
            reject(offer, "missing or conflicting acquisition receipt")
            return None
        receipt = next(iter(entries))
        if receipt.authority != binding.authority:
            reject(offer, "receipt authority differs from calibration anchor")
        elif (type(receipt.captured_at) is not int or
              not 0 <= snapshot.now - receipt.captured_at <= snapshot.max_age or
              not binding.valid_from <= receipt.captured_at <= binding.valid_until):
            reject(offer, "capture outside trusted freshness window")
        else:
            try:
                matches = commitment(row, receipt.captured_at) == receipt.digest
            except (TypeError, ValueError):
                matches = False
            if matches:
                return row
            reject(offer, "acquisition receipt does not bind this observation")
        return None

    # The stated authority is another dependency, even for legitimately distinct devices.
    effective_instruments = []
    for instrument in instruments:
        entries = calibrations.get(instrument.source, ())
        authorities = {binding.authority for binding in entries}
        effective_instruments.append(replace(
            instrument, upstream=tuple(sorted(set(instrument.upstream) | authorities))))
    report = acquire(primary, effective_instruments, offers=available, collect=receive, episode=episode,
                     compromised=compromised, revoked=tuple(set(revoked) | snapshot.revoked),
                     robust=robust, **options)
    return dict(**report, trust_rejections=rejected)
