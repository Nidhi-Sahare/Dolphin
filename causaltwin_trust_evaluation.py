"""Independent one-bay evidence trust stress matrix and original-panel replay."""
from collections import Counter
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import argparse
import gzip
import json

import numpy as np

from causaltwin import Evidence, Setup
from causaltwin_evaluation import sample, sample_rng
from causaltwin_reliability import CHANNELS, Qualification, plan_reliable
from causaltwin_reliability_evaluation import World, classify, mean_ci, score_world, truth_response, wilson
from causaltwin_trust import (
    BenchObservation, BenchRule, Offer, RangeClaim, Reading, Source, acquire_and_plan,
)

DEV = range(375000,375024)
HELD = range(376000,376128)
ARCHIVE = ("healthy_sensor_fault","damage_only","misleading_diagnosis","ineffective_repair")
CASES = (
    "independent_gain","calibrated_strong","shared_upstream","correlated_calibration","duplicated",
    "compromised_ordinary","coherent_misleading","aligned_reference_compromise","weak","adverse",
    "wide_transfer","optimistic_claim","unsupported_claim","outside_domain","combined_failures",
    "compromised_bench","fragile_primary","healthy",
)
POLICIES = ("legacy","ordinary","robust","eager","no_acquisition","oracle")
SOURCES = ("bridge.py","causaltwin.py","causaltwin_evaluation.py","causaltwin_reliability.py",
           "causaltwin_reliability_evaluation.py","causaltwin_trust.py","causaltwin_trust_evaluation.py")
PRICE = {"audit_gain":.14,"audit_offset":.10,"audit_reference":.16,"bench":.35}
PRIMARY = ("frequency","reference","gain_check","offset_check")
AUDIT = ("audit_reference","audit_gain","audit_offset")


def catalog(topology):
    sources = [Source("site-clock"),Source("calibration-root"),Source("raw-feed"),Source("vendor")]
    for signal in (*PRIMARY,*AUDIT):
        parent = ()
        tier = "reference" if signal in AUDIT else "registered"
        if topology == "shared_upstream" and signal in ("reference","audit_reference","gain_check","audit_gain"):
            parent = ("raw-feed",)
        if topology == "correlated_calibration" and signal in ("gain_check","audit_gain","audit_offset"):
            parent = ("calibration-root",)
        if topology == "fragile_primary" and signal == "reference":
            tier = "fragile"
        sources.append(Source(signal,(signal,),parent,tier))
    sources.extend((Source("extra-gain",("audit_gain",),("gain_check",),"reference"),
                    Source("bench",(),(),"reference"),Source("unsupported-lab",(),("vendor",),"unknown")))
    return tuple(sources)


def panel(w,split,seed):
    truth = truth_response(w,"defer")
    choices = {"frequency":"frequency_readout_hz","reference":"clean_displacement_mm",
               "gain_check":"gain","offset_check":"offset","audit_reference":"clean_displacement_mm",
               "audit_gain":"gain","audit_offset":"offset"}
    z = sample_rng(split,seed,"instruments").normal(size=len(choices))
    return {key: Evidence(key,truth[metric]+float(noise)*CHANNELS[key][0])
            for (key,metric),noise in zip(choices.items(),z)}


def instantiate(case,split,seed):
    nominal = World()
    gain_fault = World(gain=1.15)
    damaged = World(damage=.25)
    rng = sample_rng(split,seed,"efficacy")
    weak = replace(damaged,efficacy=float(rng.uniform(.04,.13)))
    adverse = replace(damaged,efficacy=-.22)
    setup = Setup()
    data_setup = setup
    claim = RangeClaim(.80,1.,"vendor","estimated")
    if case == "wide_transfer":
        world = replace(damaged,efficacy=float(rng.uniform(.3,.88)))
    elif case in ("weak","optimistic_claim","unsupported_claim","compromised_bench","combined_failures"):
        world = weak
    elif case == "adverse":
        world = adverse
    elif case in ("independent_gain","fragile_primary"):
        world = gain_fault
    elif case == "healthy":
        world = nominal
    else:
        world = damaged

    if split == "archive":
        old, observations = sample(case,"held_out",seed)
        world = World(old.damage,old.gain,0.,old.stiffness,old.mass,old.repair_efficacy)
        primary = {e.signal:e for e in observations}
    else:
        primary = {name:e for name,e in panel(world,split,seed).items() if name in PRIMARY}
    audits = {name:e for name,e in panel(world,split,seed).items() if name in AUDIT}
    available = tuple(PRICE)
    # Infrastructure availability varies by fixture, independently of the policy and its observations.
    claimed = ()
    if case in ("shared_upstream","correlated_calibration","duplicated","compromised_ordinary",
                "coherent_misleading","aligned_reference_compromise","combined_failures"):
        primary = {name:e for name,e in panel(gain_fault,split,seed).items() if name in PRIMARY}
    if case in ("shared_upstream","correlated_calibration","duplicated","aligned_reference_compromise"):
        audits = {name:e for name,e in panel(gain_fault,split,seed).items() if name in AUDIT}
        available = ("audit_gain",)
    if case in ("optimistic_claim","unsupported_claim","combined_failures","outside_domain"):
        claimed = (claim,)
    if case == "optimistic_claim":
        available = ("audit_reference",)
    if case == "outside_domain":
        data_setup = replace(setup,load=1250.)
    if split == "archive":
        available = tuple(PRICE)
        if case == "misleading_diagnosis":
            claimed = (claim,)

    episode = "trial"
    sources = catalog(case)
    readings = [Reading(f"record-{key}",f"capture-{key}",key,episode,ev) for key,ev in primary.items()]
    if case in ("shared_upstream","correlated_calibration"):
        common = float(sample_rng(split,seed,"shared_upstream").normal())
        for key in ("gain_check","audit_gain"):
            route = audits if key.startswith("audit_") else primary
            ev = route[key]
            route[key] = replace(ev,value=ev.value + .025*common)
        readings = [replace(r,evidence=primary[r.evidence.signal]) for r in readings]
    if case == "duplicated":
        readings.append(Reading("copied-record","capture-gain_check","extra-gain",episode,
                                replace(primary["gain_check"],signal="audit_gain")))
        available = ()
    if case == "compromised_ordinary":
        readings.append(Reading("preexisting-aud","preexisting-capture","vendor",episode,
                                panel(gain_fault,split,seed)["audit_gain"]))
    if case == "fragile_primary":
        readings = [r for r in readings if r.source != "frequency"]
    measured = (.94 if case=="compromised_bench" else world.efficacy+float(rng.uniform(-.035,.035)))
    measured = min(1.,max(-.3,measured))
    bench_source = "unsupported-lab" if case in ("unsupported_claim","combined_failures") else "bench"
    result = BenchObservation(bench_source,"test-acq",episode,"sim-transfer-v1","bay-1","spring-0-restore",
                              measured,data_setup.load,data_setup.temperature,0)
    rule = BenchRule("bench","sim-transfer-v1","bay-1",
                     transfer_allowance=.48 if case=="wide_transfer" else .065)
    response = {name:Reading(f"new-{name}",f"new-capture-{name}",name,episode,evidence)
                for name,evidence in audits.items()}
    response["bench"] = result
    return world, primary, readings, sources, available, response, rule, claimed


def trial(case,split,seed):
    world, primary, readings, sources, available, responses, rule, claims = instantiate(case,split,seed)
    offers = [Offer(k,PRICE[k]) for k in available]
    common = dict(episode="trial",rules=(rule,),claims=claims)
    rows = {}
    scoring = score_world(world)
    actual,scores,oracle = scoring
    for policy,options in (
        ("robust",{}),("ordinary",{"robust":False}),("eager",{"eager":True}),("no_acquisition",{}),
    ):
        rows[policy] = acquire_and_plan(readings,sources,offers=() if policy=="no_acquisition" else offers,
                                        collect=responses.get,**options,**common)
    # Old system receives the same putative audit and vendor claims as if no provenance boundary existed.
    previous_checks = [responses[k].evidence for k in available if k in AUDIT]
    if case == "duplicated":
        previous_checks = [replace(primary["gain_check"],signal="audit_gain")]
    if case == "compromised_ordinary":
        previous_checks = [panel(World(gain=1.15),split,seed)["audit_gain"]]
    historical_claim = next(iter(claims),None)
    if historical_claim:
        qual = Qualification(historical_claim.low,historical_claim.high,historical_claim.source)
    elif "bench" in available:
        sample = responses["bench"].observed
        qual = Qualification(max(-.3,sample-.11),min(1.,sample+.11),"accepted without transfer check")
    else:
        qual = None
    previous = plan_reliable((*primary.values(),*previous_checks),qualification=qual)
    decisions = {key:r["decision"] for key,r in rows.items()}
    costs = {key:r["acquisition_cost"] for key,r in rows.items()}
    decisions.update(legacy=previous["decision"],oracle=oracle)
    costs.update(legacy=sum(PRICE[key] for key in available),oracle=0.)
    posterior = rows["robust"]["analysis"]["posterior"]
    chosen = max(posterior,key=posterior.get)
    expected = rows["robust"]["qualification"]["estimated_interval"]
    return dict(case=case,split=split,seed=seed,truth=classify(world,False),world=asdict(world),
                scores=scores,actual=actual,decisions=decisions,acquisition_cost=costs,
                prognosis=posterior,top_label=chosen,qualification_coverage=(
                    expected["low"] <= world.efficacy <= expected["high"]) if expected else None,
                purchase_traces={k:r["purchases"] for k,r in rows.items()},
                provenance=rows["robust"]["provenance"], qualification=rows["robust"]["qualification"],
                exclusions=rows["robust"]["exclusions"], requested=rows["robust"]["requesting"])


def summarize(rows):
    n = len(rows)
    rng = np.random.default_rng(642)
    indexes = rng.integers(n,size=(3000,n))
    metrics = {}
    for policy in POLICIES:
        acts = [r["decisions"][policy] for r in rows]
        scores = [r["scores"][a] for r,a in zip(rows,acts)]
        cost = [r["acquisition_cost"][policy] for r in rows]
        outcomes = [s["loss"]+pay for s,pay in zip(scores,cost)]
        oracle_loss = [r["scores"][r["decisions"]["oracle"]]["loss"] for r in rows]
        active = [s for s,a in zip(scores,acts) if a!="defer"]
        useful = [a!="defer" and not s["inappropriate"] for r,a,s in zip(rows,acts,scores)
                  if r["decisions"]["oracle"]!="defer"]
        metrics[policy] = dict(
            choices=dict(Counter(acts)), inappropriate=wilson([s["inappropriate"] for s in scores]),
            inappropriate_given_action=wilson([s["inappropriate"] for s in active]) if active else None,
            deferral=wilson([a=="defer" for a in acts]),
            active_violation=wilson([a!="defer" and s["exceedance"] for a,s in zip(acts,scores)]),
            residual_exceedance=wilson([s["exceedance"] for s in scores]),
            oracle_eligible_coverage=wilson(useful) if useful else None,
            evidence_cost=mean_ci(cost,indexes), total_cost=mean_ci(outcomes,indexes),
            signed_regret=mean_ci(np.array(outcomes)-oracle_loss,indexes),
            acquisition_counts=dict(Counter(x["key"] for r in rows for x in r["purchase_traces"].get(policy,[]))))
    for policy in POLICIES:
        paired = [(r["scores"][r["decisions"][policy]]["loss"]+r["acquisition_cost"][policy])
                  -(r["scores"][r["decisions"]["eager"]]["loss"]+r["acquisition_cost"]["eager"]) for r in rows]
        metrics[policy]["paired_total_minus_eager"] = mean_ci(paired,indexes)
    correct = [r["top_label"]==r["truth"] for r in rows]
    covered = [r["qualification_coverage"] for r in rows if r["qualification_coverage"] is not None]
    calibration = []
    for lo,hi in ((0.,.6),(.6,.8),(.8,.9),(.9,1.000001)):
        indices = [i for i,r in enumerate(rows) if lo<=max(r["prognosis"].values())<hi]
        if indices:
            calibration.append(dict(lo=lo,hi=min(1.,hi),mean_confidence=float(np.mean(
                [max(rows[i]["prognosis"].values()) for i in indices])),
                observed_accuracy=wilson([correct[i] for i in indices])))
    return dict(n=n,policies=metrics,diagnosis=wilson(correct),calibration=calibration,
                brier=mean_ci([sum((p-(key==r["truth"]))**2 for key,p in r["prognosis"].items()) for r in rows],indexes),
                observed_interval_coverage=wilson(covered) if covered else None)


def manifest():
    return dict(sha256={name:sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in SOURCES},
                seeds=[HELD.start,HELD.stop-1],cases=list(CASES))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=("development","held_out","archive"))
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    lock = manifest()
    if args.split=="held_out":
        if json.loads(Path(__file__).with_name("evidence_trust_lock.json").read_text()) != lock:
            raise SystemExit("held-out lock mismatch")
    seeds = range(355000,355128) if args.split=="archive" else DEV if args.split=="development" else HELD
    cells = ARCHIVE if args.split=="archive" else CASES
    args.out.mkdir(parents=True,exist_ok=True)
    metrics = {}
    with (args.out/f"{args.split}.jsonl.gz").open("xb") as file:
        with gzip.GzipFile(fileobj=file,filename="",mode="wb",mtime=0) as stream:
            for cell in cells:
                rows = [trial(cell,args.split,seed) for seed in seeds]
                for row in rows:
                    stream.write((json.dumps(row,separators=(",",":"),allow_nan=False)+"\n").encode())
                metrics[cell] = summarize(rows)
    with (args.out/f"{args.split}_summary.json").open("x") as file:
        json.dump(dict(split=args.split,seed_range=[seeds.start,seeds.stop-1],n_per_cell=len(seeds),
                       cases=metrics,sha256=lock["sha256"]),file,indent=2,allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()
