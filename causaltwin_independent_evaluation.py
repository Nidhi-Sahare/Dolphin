"""Seeded physical acquisition and utility scoring, outside the decision modules."""
import argparse
from collections import Counter
from dataclasses import asdict, replace
import gzip
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from causaltwin import ACTIONS, DEFAULT_SETTINGS, Evidence
from causaltwin_evaluation import sample_rng
from causaltwin_independent import (
    Acquisition, BenchOutcome, BenchProtocol, Instrument, Offer, OperatingPoint, acquire,
)
from causaltwin_reliability import CHANNELS
from causaltwin_reliability_evaluation import World, mean_ci, wilson
from causaltwin_trust import (
    BenchObservation, BenchRule, Offer as PriorOffer, Reading, Source, acquire_and_plan,
)

DEV = range(385000, 385024)
HELD = range(386000, 386128)
CASES = (
    "independent_gain", "physical_disambiguation", "identifier_alias", "shared_calibration",
    "known_compromised_root", "aligned_hidden_compromise", "missing_reference", "noisy_reference",
    "valid_bench", "single_noisy_bench", "compromised_bench", "duplicated_bench", "wrong_domain",
    "adverse_outcomes", "conflicting_bench", "benefit_without_utility", "mechanical_mismatch",
    "undeclared_bench_bias", "healthy",
)
POLICIES = ("previous", "ordinary", "robust", "always_defer", "oracle")
SOURCES = (
    "bridge.py", "causaltwin.py", "causaltwin_evaluation.py", "causaltwin_reliability.py",
    "causaltwin_reliability_evaluation.py", "causaltwin_trust.py", "causaltwin_independent.py",
    "causaltwin_independent_evaluation.py",
)
OFFERS = (
    Offer("audit_reference", "portable_displacement", .16),
    Offer("audit_gain", "portable_gain", .14),
    Offer("bench", "bench_A", .25),
    Offer("bench_repeat", "bench_B", .25),
)


def physical_response(damage, stiffness, mass, mismatch):
    """Assemble evaluator matrices independently, including an unseen compliant support."""
    n = 5 if mismatch else 4
    k = np.zeros((n, n))
    rows = [(0, 4 if mismatch else None), (0, 1), (1, 2), (2, 3), (3, None)]
    for pos, (left, right) in enumerate(rows):
        strength = 2e6 * stiffness * .96 * (1 - damage if pos == 0 else 1)
        k[left,left] += strength
        if right is not None:
            k[right,right] += strength
            k[left,right] -= strength
            k[right,left] -= strength
    if mismatch:
        k[4,4] += 1.5e6
    masses = np.full(n, 1000. * mass)
    if mismatch:
        masses[4] = 280.
    m = np.diag(masses)
    omega = 2 * np.pi * 3
    a = k - omega**2 * m
    b = omega * (.02*m + .0005*k)
    force = np.zeros(n*2)
    force[0] = 1000.
    x = np.linalg.solve(np.block([[a,-b],[b,a]]),force)
    inv = 1/np.sqrt(masses)
    f = np.sqrt(np.linalg.eigvalsh(inv[:,None]*k*inv)[0])/(2*np.pi)
    return float(np.hypot(x[0],x[n])*1000), float(f)


def response(world, action, mismatch):
    damage, gain, offset = world.damage, world.gain, world.offset
    if action == "sensor_correction":
        gain, offset = 1., 0.
    elif action == "structural_intervention":
        damage *= 1-world.efficacy
    displacement, frequency = physical_response(damage,world.stiffness,world.mass,mismatch)
    return dict(displacement=displacement, frequency=frequency, readout=frequency*gain+offset,
                gain=gain, offset=offset)


def truth_scores(world, mismatch):
    cfg = DEFAULT_SETTINGS
    actual = {action:response(world,action,mismatch) for action in ACTIONS}
    baseline = actual["defer"]
    costs = dict(sensor_correction=cfg.sensor_cost, structural_intervention=cfg.repair_cost,
                 defer=cfg.review_cost)
    losses = {a:costs[a] + cfg.structural_weight*max(p["displacement"]-cfg.displacement_target_mm,0.) +
               cfg.sensor_weight*(abs(p["gain"]-1) + abs(p["offset"])/4.31) for a,p in actual.items()}
    scores = {}
    for action, outcome in actual.items():
        reduction = baseline["displacement"]-outcome["displacement"]
        physical = reduction >= cfg.minimum_repair_gain_mm and outcome["displacement"] <= cfg.displacement_limit_mm
        sensor = abs(outcome["gain"]-1)+abs(outcome["offset"])/4.31 < abs(world.gain-1)+abs(world.offset)/4.31
        beneficial = (physical if action == "structural_intervention" else sensor)
        valid = action != "defer" and beneficial and losses["defer"]-losses[action] >= cfg.minimum_loss_improvement
        scores[action] = dict(loss=losses[action], cost=costs[action], physical_benefit=physical,
                              reduction_mm=reduction, action_valid=valid, inappropriate=action!="defer" and not valid,
                              exceedance=outcome["displacement"]>cfg.displacement_limit_mm,
                              worsening=reduction < -1e-9, utility_advantage=losses["defer"]-losses[action])
    oracle = min(("defer",*(a for a in ACTIONS if scores[a]["action_valid"])), key=losses.get)
    return actual, scores, oracle


def fixture(case, split, seed):
    rng = sample_rng(split,seed,"independent-world")
    efficacy = .92
    if case == "adverse_outcomes":
        efficacy = -.21
    if case in ("benefit_without_utility","undeclared_bench_bias","compromised_bench"):
        efficacy = float(rng.uniform(.128,.138))
    world = World(damage=.25,efficacy=efficacy)
    if case == "independent_gain":
        world = World(gain=1.15)
    elif case == "healthy":
        world = World()
    mismatch = case == "mechanical_mismatch"
    apparent = World(gain=1.15) if case in (
        "physical_disambiguation","known_compromised_root","aligned_hidden_compromise",
        "identifier_alias","shared_calibration","missing_reference","noisy_reference",
    ) else world
    apparent_pre = response(apparent,"defer",mismatch)
    true_pre = response(world,"defer",mismatch)
    drawn = sample_rng(split,seed,"original-panel").normal(size=3)
    displacement_error = float(sample_rng(split,seed,"portable-displacement").normal())
    gain_error = float(sample_rng(split,seed,"portable-gain").normal())
    instruments, primary = [], []
    for i, (channel, key) in enumerate((("frequency","readout"),("reference","displacement"),("gain_check","gain"))):
        source = f"primary_{channel}"
        instruments.append(Instrument(source,source+"-sensor",source+"-cal",(source+"-root",),
                                      channel,"registered plant recorder"))
        width = CHANNELS[channel][0]
        primary.append(Acquisition(source+"-record",source+"-capture",source,"episode",channel,
                                   apparent_pre[key]+width*float(drawn[i]),width))
    calibration = "primary_reference-cal" if case == "shared_calibration" else "portable-displacement-cal"
    displaced_root = "shared-sacrificial-root" if case == "known_compromised_root" else "portable-displacement-root"
    instruments.extend((
        Instrument("portable_displacement","portable-displacement-sensor",calibration,(displaced_root,),
                   "audit_reference","portable displacement fixture and calibration register"),
        Instrument("portable_gain","portable-gain-sensor","portable-gain-cal",("portable-gain-root",),
                   "audit_gain","separate portable calibration rig"),
        Instrument("bench_A","bench-A-sensor","bench-A-cal",
                   ("known-bench-compromise",) if case == "compromised_bench" else ("lab-A-root",),
                   "bench","sacrificial specimen A load cell"),
        Instrument("bench_B","bench-B-sensor","bench-B-cal",
                   ("lab-A-root",) if case == "duplicated_bench" else
                   ("known-bench-compromise",) if case == "compromised_bench" else ("lab-B-root",),
                   "bench","sacrificial specimen B load cell"),
    ))
    reference_source = apparent_pre if case == "aligned_hidden_compromise" else true_pre
    sigma = .13 if case == "noisy_reference" else .02
    audit = Acquisition("portable-d-record","portable-d-capture","portable_displacement","episode",
                        "audit_reference",reference_source["displacement"]+displacement_error*sigma,sigma)
    if case == "identifier_alias":
        audit = replace(audit,acquisition=primary[1].acquisition,value=primary[1].value)
    gain_source = apparent_pre if case == "aligned_hidden_compromise" else true_pre
    gain = Acquisition("portable-g-record","portable-g-capture","portable_gain","episode",
                       "audit_gain",gain_source["gain"]+.022*gain_error,.022)
    responses = {"audit_reference":None if case == "missing_reference" else audit, "audit_gain":gain}
    for index, (key, source) in enumerate((("bench","bench_A"),("bench_repeat","bench_B"))):
        # Measure normalized stiffness before and after in a separate loaded specimen.
        effect = world.efficacy
        if case in ("compromised_bench","undeclared_bench_bias"):
            effect = .92
        if case == "conflicting_bench":
            effect = .11 if index == 0 else .91
        width = .11 if case == "single_noisy_bench" else .003
        bench_rng = sample_rng(split,seed,f"bench-outcomes-{index}")
        before_actual = .75 + float(bench_rng.uniform(-.004,.004))
        after_actual = before_actual+(1-before_actual)*effect
        errors = bench_rng.uniform(-width*.45,width*.45,size=2)
        point = OperatingPoint(load=1280.) if case == "wrong_domain" else OperatingPoint()
        responses[key] = BenchOutcome(f"bench-{index}",f"bench-capture-{index}",source,"episode",point,
                                      float(before_actual+errors[0]),float(after_actual+errors[1]),width)
    if case == "single_noisy_bench":
        responses["bench_repeat"] = None
    if case == "duplicated_bench":
        # Two record IDs with one immutable acquisition and a separately claimed source.
        responses["bench"] = replace(responses["bench"],after_k=.77)
        responses["bench_repeat"] = replace(responses["bench"],record="alias-bench-record",source="bench_B")
    blocked = ("shared-sacrificial-root",) if case=="known_compromised_root" else (
        ("known-bench-compromise",) if case=="compromised_bench" else ())
    revoked = ("portable_displacement",) if case=="known_compromised_root" else ()
    return world,mismatch,tuple(primary),tuple(instruments),responses,blocked,revoked


def previous_policy(primary, instruments, responses):
    """Run the preceding planner with a documented lossy adapter for richer inputs."""
    paths = sorted({token for i in instruments for token in i.dependencies})
    registry = tuple(Source(name) for name in paths) + tuple(
        Source(i.source,(i.channel,) if i.channel!="bench" else (),tuple(sorted(i.dependencies)),
               "reference" if i.channel.startswith("audit_") or i.channel=="bench" else "registered")
        for i in instruments)

    def reading(row):
        return Reading(row.record,row.acquisition,row.source,row.episode,
                       Evidence(row.channel,row.value,row.status))

    def collect(key):
        row = responses[key]
        if row is None:
            return None
        if isinstance(row, Acquisition):
            return reading(row)
        return BenchObservation(row.source,row.acquisition,row.episode,"spring-restoration-v1",
                                "bay-1","spring-0-restore",(row.after_k-row.before_k)/(1-row.before_k),
                                row.operating_point.load,row.operating_point.temperature,0)

    return acquire_and_plan(tuple(map(reading,primary)),registry,
                            offers=tuple(PriorOffer(o.key,o.cost) for o in OFFERS if o.key!="bench_repeat"),
                            collect=collect,episode="episode",budget=.85,
                            rules=(BenchRule("bench_A","spring-restoration-v1","bay-1"),))


def trial(case,split,seed):
    world,mismatch,primary,instruments,responses,compromised,revoked = fixture(case,split,seed)
    actual,scores,oracle = truth_scores(world,mismatch)
    results = {}
    for policy in ("ordinary","robust"):
        result = acquire(primary,instruments,offers=OFFERS,collect=lambda offer:responses[offer.key],
                         episode="episode",protocol=BenchProtocol(("bench_A","bench_B")),
                         compromised=compromised,revoked=revoked,robust=policy=="robust",
                         advisory=({"kind":"assumed","interval":[.78,1.],"supplies_authority":False},))
        results[policy] = result
    prior = previous_policy(primary,instruments,responses)
    decisions = {name:result["decision"] for name,result in results.items()}
    costs = {name:result["acquisition_cost"] for name,result in results.items()}
    decisions.update(previous=prior["decision"],always_defer="defer",oracle=oracle)
    costs.update(previous=prior["acquisition_cost"],always_defer=0.,oracle=0.)
    robust = results["robust"]
    action = decisions["robust"]
    qualification = robust["qualification"]
    prediction = robust["analysis"]["alternatives"][action]["predictions_known_only"]["clean_displacement_mm"]
    return dict(case=case,split=split,seed=seed,world=asdict(world),actual=actual,scores=scores,decisions=decisions,
                acquisition_cost=costs,qualification_covered=qualification["low"]<=world.efficacy<=qualification["high"]
                if qualification else None,posterior=robust["posterior"],diagnosis=robust["diagnosis"],
                raw_trace={name: {k:res[k] for k in ("independent_channels","evidence","discarded","observed_outcomes",
                            "qualification","untrusted_assumptions","bench_errors","reasons","purchases")} for name,res in results.items()},
                displacement_prediction_error=prediction["counterfactual"]["mean"]-actual[action]["displacement"])


def summarize(rows):
    n = len(rows)
    index = np.random.default_rng(635).integers(n,size=(3000,n))
    summary = {}
    for p in POLICIES:
        decisions = [r["decisions"][p] for r in rows]
        realized = [r["scores"][a] for r,a in zip(rows,decisions)]
        costs = [r["acquisition_cost"][p] for r in rows]
        total = [score["loss"]+cost for score,cost in zip(realized,costs)]
        oracle = [r["scores"][r["decisions"]["oracle"]]["loss"] for r in rows]
        summary[p] = dict(choices=dict(Counter(decisions)), valid=wilson([s["action_valid"] for s in realized]),
                          optimal=wilson([a==r["decisions"]["oracle"] for a,r in zip(decisions,rows)]),
                          inappropriate=wilson([s["inappropriate"] for s in realized]),
                          deferral=wilson([a=="defer" for a in decisions]),
                          physical_without_utility=wilson([a=="structural_intervention" and s["physical_benefit"]
                                                            and not s["action_valid"] for a,s in zip(decisions,realized)]),
                          active_exceedance=wilson([a!="defer" and s["exceedance"] for a,s in zip(decisions,realized)]),
                          residual_exceedance=wilson([s["exceedance"] for s in realized]),
                          evidence_cost=mean_ci(costs,index), total_cost=mean_ci(total,index),
                          regret=mean_ci(np.array(total)-oracle,index))
    covered = [r["qualification_covered"] for r in rows if r["qualification_covered"] is not None]
    return dict(n=n,policies=summary,qualification_coverage=wilson(covered) if covered else None,
                physical_benefit_without_utility=wilson([
                    r["scores"]["structural_intervention"]["physical_benefit"] and
                    not r["scores"]["structural_intervention"]["action_valid"] for r in rows]),
                diagnosis=dict(Counter(r["diagnosis"] for r in rows)),
                selected_displacement_mae=mean_ci([abs(r["displacement_prediction_error"]) for r in rows],index))


def manifest():
    return dict(sha256={name:sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in SOURCES},
                held_out=[HELD.start,HELD.stop-1],cases=list(CASES))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=("development","held_out"))
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    if args.split=="held_out":
        lock = json.loads(Path(__file__).with_name("independent_evidence_lock.json").read_text())
        if lock != manifest():
            raise SystemExit("held-out lock mismatch")
    seeds = DEV if args.split=="development" else HELD
    args.out.mkdir(parents=True,exist_ok=True)
    reports = {}
    with (args.out/f"{args.split}.jsonl.gz").open("xb") as file:
        with gzip.GzipFile(fileobj=file,filename="",mode="wb",mtime=0) as gz:
            for case in CASES:
                rows = [trial(case,args.split,seed) for seed in seeds]
                for row in rows:
                    gz.write((json.dumps(row,separators=(",",":"),allow_nan=False)+"\n").encode())
                reports[case] = summarize(rows)
    with (args.out/f"{args.split}_summary.json").open("x") as file:
        json.dump(dict(split=args.split,n_per_cell=len(seeds),cases=reports,lock=manifest()),
                  file,indent=2,allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()
