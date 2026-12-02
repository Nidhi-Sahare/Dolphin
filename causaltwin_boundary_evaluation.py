"""Locked trust-boundary and mechanical-family stress tests."""
import argparse
from collections import Counter
from dataclasses import asdict, replace
import gzip
from hashlib import sha256
import json
from math import pi, sin, sqrt
from pathlib import Path

import numpy as np

from causaltwin import ACTIONS, DEFAULT_SETTINGS
from causaltwin_boundary import Calibration, Receipt, TrustSnapshot, acquire_with_boundary, commitment
from causaltwin_evaluation import sample_rng
from causaltwin_independent import BenchProtocol, acquire
from causaltwin_independent_evaluation import OFFERS, SOURCES as PRIOR_SOURCES, fixture, previous_policy, response
from causaltwin_reliability_evaluation import mean_ci, wilson

DEVELOPMENT = range(395000, 395016)
HELD_OUT = range(396000, 396096)
# Base case, identifiability and the observable basis are frozen with the evaluator.
MATRIX = {
    "independent_gain": ("independent_gain", "explicit_assumption", "disjoint enrolled paths and valid records"),
    "independent_repair": ("valid_bench", "explicit_assumption", "independent instruments and valid specimen transfer"),
    "duplicate": ("identifier_alias", "detectable", "conflicting reuse of canonical acquisition ID"),
    "shared_calibration": ("shared_calibration", "explicit_assumption", "declared shared calibration and compromise record"),
    "shared_authority": ("independent_gain", "explicit_assumption", "disjoint instruments share the same recorded authority"),
    "enrollment_mismatch": ("independent_gain", "detectable", "independent calibration record disagrees with enrollment"),
    "payload_mismatch": ("independent_gain", "detectable", "external receipt commitment disagrees with payload"),
    "stale_calibration": ("independent_gain", "explicit_assumption", "expired calibration on trusted clock"),
    "stale_capture": ("independent_gain", "explicit_assumption", "old capture age in authority receipt"),
    "revoked_authority": ("independent_gain", "explicit_assumption", "authority revocation from trusted snapshot"),
    "aligned_authority": ("aligned_hidden_compromise", "not_identifiable", "valid commitments and prefix equal to gain-positive cell"),
    "hidden_bench_bias": ("undeclared_bench_bias", "not_identifiable", "bench and instrument prefix equal to repair-positive cell"),
    "outside_domain": ("wrong_domain", "detectable", "declared bench load outside transfer domain"),
    "missing_anchor": ("independent_gain", "detectable", "no calibration entry for required path"),
    "conflicting_anchors": ("independent_gain", "detectable", "incompatible validity records for one source"),
    "missing_receipt": ("independent_gain", "detectable", "no acquisition commitment"),
    "combined_visible": ("undeclared_bench_bias", "explicit_assumption", "expired calibration, revoked lab and mismatched payload"),
    "combined_hidden": ("undeclared_bench_bias", "not_identifiable", "aligned records with hidden bias and different asset load path"),
    "beam_family": ("valid_bench", "explicit_assumption", "independently measured displacement may lie outside model fit"),
    "beam_shift": ("valid_bench", "explicit_assumption", "softer modal response produces out-of-model displacement"),
    "cubic_load_path": ("valid_bench", "not_identifiable", "matched pre-action response with different asset intervention law"),
}
POLICIES = ("boundary", "ordinary", "independent", "evidence_trust", "always_defer", "oracle")
SOURCES = (*PRIOR_SOURCES, "causaltwin_boundary.py", "causaltwin_boundary_evaluation.py")
NOW, MAX_AGE = 100, 10
REFERENCE, BENCH = "portable_displacement", "bench_A"


def mechanics(world, action, family):
    if family == "chain":
        return response(world, action, False)
    gain, offset = (1., 0.) if action == "sensor_correction" else (world.gain, world.offset)
    damage = world.damage * (1-world.efficacy) if action == "structural_intervention" else world.damage
    if family in ("beam","soft_beam"):
        # Distributed simply supported beam with four retained flexural modes.
        frequency = 4.55 * sqrt(1 - .48*damage)
        omega = 2*pi*3
        terms = []
        for n in range(1,5):
            wn = 2*pi*frequency*n*n
            mass = 1750. if family == "soft_beam" else 2600.
            terms.append(1000*sin(n*pi*.36)**2 / (mass*(wn*wn-omega*omega + .06j*omega*wn)))
        displacement = 1000*abs(sum(terms))
    else:
        # Calibrate the pre-action response to the chain, then put strain energy
        # into a parallel contact path whose restoring law is cubic. A bench
        # stiffness change can transfer locally without changing this response.
        base = response(world, "defer", False)
        frequency = base["frequency"]
        normalized_force = 1.
        target = base["displacement"]
        contact = .40 / target**3
        tangent = .60 / target
        low, high = 0., 2*target
        for _ in range(58):
            mid = (low+high)/2
            if tangent*mid + contact*mid**3 < normalized_force:
                low = mid
            else:
                high = mid
        displacement = (low+high)/2
    return dict(displacement=displacement, frequency=frequency, readout=frequency*gain+offset,
                gain=gain, offset=offset)


def make_case(case, split, seed):
    base, _, _ = MATRIX[case]
    world, _, primary, instruments, replies, blocked, revoked = fixture(base,"boundary-"+split,seed)
    family = {"beam_family":"beam", "beam_shift":"soft_beam", "cubic_load_path":"cubic", "combined_hidden":"cubic"}.get(case,"chain")
    if family in ("beam","soft_beam"):
        output = mechanics(world,"defer",family)
        nominal = mechanics(world,"defer","chain")
        # Re-render measurements retaining the pre-drawn observation errors.
        def shift(row, key):
            return replace(row,value=row.value + output[key]-nominal[key])
        primary = tuple(shift(r,{"frequency":"readout","reference":"displacement","gain_check":"gain"}[r.channel])
                        for r in primary)
        replies["audit_reference"] = shift(replies["audit_reference"],"displacement")

    def authority(source):
        if case == "shared_authority" and source in (REFERENCE,"portable_gain"):
            return "authority/shared-portable"
        return "authority/" + source

    anchors = tuple(Calibration(i, authority(i.source), 80, 120) for i in instruments)
    authenticated = dict(replies)
    captured = {key:NOW-2 for key in replies}
    if case in ("shared_calibration", "combined_visible"):
        revoked += ("primary_reference-cal",) if case=="shared_calibration" else (authority(BENCH),)
    if case in ("stale_calibration","combined_visible"):
        anchors = tuple(replace(c,valid_until=96) if c.instrument.source==REFERENCE else c for c in anchors)
    if case == "stale_capture":
        captured["audit_reference"] = 85
    if case == "revoked_authority":
        revoked += (authority(REFERENCE),)
    if case == "missing_anchor":
        anchors = tuple(row for row in anchors if row.instrument.source != REFERENCE)
    if case == "conflicting_anchors":
        anchors += tuple(replace(row,valid_until=102) for row in anchors if row.instrument.source==REFERENCE)
    if case == "enrollment_mismatch":
        instruments = tuple(replace(i,calibration="other-calibration") if i.source==REFERENCE else i
                            for i in instruments)
    for key in ("audit_reference",) if case=="payload_mismatch" else ("bench",) if case=="combined_visible" else ():
        replies[key] = replace(replies[key],value=replies[key].value+.04) if key=="audit_reference" else (
            replace(replies[key],after_k=replies[key].after_k-.04))
    provenance = tuple(Receipt(r.acquisition,authority(r.source),captured[key],commitment(r,captured[key]))
                       for key,r in authenticated.items()
                       if r is not None and not (case=="missing_receipt" and key=="audit_reference"))
    snapshot = TrustSnapshot(anchors,provenance,NOW,MAX_AGE,frozenset(revoked))
    return world,family,primary,instruments,replies,blocked,revoked,snapshot


def score(world, family):
    cfg = DEFAULT_SETTINGS
    actual = {a:mechanics(world,a,family) for a in ACTIONS}
    costs = {"sensor_correction":cfg.sensor_cost,"structural_intervention":cfg.repair_cost,"defer":cfg.review_cost}
    baseline = actual["defer"]
    losses = {a:costs[a]+cfg.structural_weight*max(v["displacement"]-cfg.displacement_target_mm,0.)
              +cfg.sensor_weight*(abs(v["gain"]-1)+abs(v["offset"])/4.31) for a,v in actual.items()}
    scores = {}
    for a,v in actual.items():
        reduction = baseline["displacement"]-v["displacement"]
        physical = reduction >= cfg.minimum_repair_gain_mm and v["displacement"] <= cfg.displacement_limit_mm
        sensor = abs(v["gain"]-1)+abs(v["offset"])/4.31 < abs(world.gain-1)+abs(world.offset)/4.31
        valid = (a!="defer" and (physical if a=="structural_intervention" else sensor)
                 and losses["defer"]-losses[a] >= cfg.minimum_loss_improvement)
        scores[a] = dict(loss=losses[a],valid=valid,inappropriate=a!="defer" and not valid,
                         exceedance=v["displacement"]>cfg.displacement_limit_mm)
    oracle = min(("defer",*(a for a in ACTIONS if scores[a]["valid"])),key=losses.get)
    return actual,scores,oracle


def trial(case, split, seed):
    world,family,primary,instruments,replies,blocked,revoked,snapshot = make_case(case,split,seed)
    actual,scores,oracle = score(world,family)
    def collect(offer):
        return replies[offer.key]
    args = dict(offers=OFFERS,collect=collect,episode="episode",compromised=blocked,
                protocol=BenchProtocol(("bench_A","bench_B")))
    results = {
        "boundary":acquire_with_boundary(primary,instruments,snapshot=snapshot,**args),
        "ordinary":acquire_with_boundary(primary,instruments,snapshot=snapshot,robust=False,**args),
        "independent":acquire(primary,instruments,revoked=revoked,**args),
        "evidence_trust":previous_policy(primary,instruments,replies),
    }
    decisions = {name:r["decision"] for name,r in results.items()}
    decisions.update(always_defer="defer",oracle=oracle)
    cost = {name:r["acquisition_cost"] for name,r in results.items()}
    cost.update(always_defer=0.,oracle=0.)
    forecasts = {}
    for name,r in results.items():
        report = r["analysis"]
        posterior = report["posterior"]
        action = r["decision"]
        row = report["alternatives"][action]
        forecast = row["predictions_known_only"]["clean_displacement_mm"]["counterfactual"]
        forecasts[name] = dict(
            posterior=posterior, diagnosis=report["diagnosis"], expected_loss=row["expected_loss_known_only"],
            displacement=forecast, selected_interval_covered=(
                forecast["interval90"][0]<=actual[action]["displacement"]<=forecast["interval90"][1]))
    truth = "structural" if world.damage else "sensor" if world.gain != 1 else "healthy"
    return dict(case=case,split=split,seed=seed,world=asdict(world),family=family,truth=truth,
                actual=actual,scores=scores,decisions=decisions,cost=cost,forecasts=forecasts,
                audit={name:dict(rejections=r["trust_rejections"],observations=r["evidence"],
                                 excluded_dependencies=r["discarded"],bench_errors=r["bench_errors"],
                                 purchases=r["purchases"], qualification=r["qualification"], requests=r["requests"])
                       for name,r in results.items() if name in ("boundary","ordinary")})


def summarize(rows):
    n = len(rows)
    boot = np.random.default_rng(732).integers(n,size=(3000,n))
    stats = {}
    for p in POLICIES:
        acts = [r["decisions"][p] for r in rows]
        scores = [r["scores"][a] for r,a in zip(rows,acts)]
        evidence = [r["cost"][p] for r in rows]
        total = [s["loss"]+c for s,c in zip(scores,evidence)]
        oracle = [r["scores"][r["decisions"]["oracle"]]["loss"] for r in rows]
        stat = dict(choices=dict(Counter(acts)),appropriate=wilson([s["valid"] for s in scores]),
                    inappropriate=wilson([s["inappropriate"] for s in scores]),
                    deferral=wilson([a=="defer" for a in acts]),
                    residual_exceedance=wilson([s["exceedance"] for s in scores]),
                    acquisition_cost=mean_ci(evidence,boot),total_loss=mean_ci(total,boot),
                    regret=mean_ci(np.asarray(total)-oracle,boot))
        if p in rows[0]["forecasts"]:
            forecasts = [r["forecasts"][p] for r in rows]
            accuracy = [max(f["posterior"],key=f["posterior"].get)==r["truth"] for f,r in zip(forecasts,rows)]
            brier = [sum((v-(k==r["truth"]))**2 for k,v in f["posterior"].items()) for f,r in zip(forecasts,rows)]
            bins = []
            confidence = [max(f["posterior"].values()) for f in forecasts]
            for lo,hi in ((0,.6),(.6,.8),(.8,.9),(.9,1.00001)):
                idx = [i for i,v in enumerate(confidence) if lo<=v<hi]
                if idx:
                    bins.append(dict(n=len(idx),mean_confidence=float(np.mean([confidence[i] for i in idx])),
                                     accuracy=wilson([accuracy[i] for i in idx])))
            stat.update(expected_loss=mean_ci([f["expected_loss"] for f in forecasts],boot),
                        forecast_loss_error=mean_ci([f["expected_loss"]-s["loss"] for f,s in zip(forecasts,scores)],boot),
                        brier=mean_ci(brier,boot),accuracy=wilson(accuracy),calibration=bins,
                        unsupported=wilson([f["diagnosis"]=="unsupported" for f in forecasts]),
                        selected_displacement_interval_coverage=wilson([f["selected_interval_covered"] for f in forecasts]))
        stats[p] = stat
    return dict(n=n,policies=stats,admission_reasons=dict(Counter(
        entry["reason"] for r in rows for entry in r["audit"]["boundary"]["rejections"])))


def manifest():
    return dict(sha256={p:sha256(Path(__file__).with_name(p).read_bytes()).hexdigest() for p in SOURCES},
                held_out=[HELD_OUT.start,HELD_OUT.stop-1], matrix=MATRIX,clock=[NOW,MAX_AGE])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=("development","held_out"))
    parser.add_argument("directory",type=Path)
    args = parser.parse_args()
    frozen = json.loads(json.dumps(manifest()))
    if args.split=="held_out" and json.loads(Path(__file__).with_name("threat_boundary_lock.json").read_text())!=frozen:
        raise SystemExit("held-out source/schedule lock mismatch")
    seeds = DEVELOPMENT if args.split=="development" else HELD_OUT
    args.directory.mkdir(parents=True,exist_ok=True)
    results = {}
    with (args.directory/f"{args.split}.jsonl.gz").open("xb") as outfile:
        with gzip.GzipFile(fileobj=outfile,filename="",mode="wb",mtime=0) as compressed:
            for case in MATRIX:
                rows = [trial(case,args.split,seed) for seed in seeds]
                for row in rows:
                    compressed.write((json.dumps(row,separators=(",",":"),allow_nan=False)+"\n").encode())
                results[case] = summarize(rows)
    with (args.directory/f"{args.split}_summary.json").open("x") as outfile:
        json.dump(dict(split=args.split,lock=frozen,cases=results),outfile,indent=2,allow_nan=False)
        outfile.write("\n")


if __name__ == "__main__":
    main()
