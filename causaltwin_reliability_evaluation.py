"""Independent stress matrix for evidence-qualified one-bay decisions."""
from collections import Counter
from dataclasses import asdict, dataclass
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from causaltwin import ACTIONS, DEFAULT_SETTINGS, Evidence, plan
from causaltwin_evaluation import CASES as OLD_CASES, mechanics, sample, sample_rng
from causaltwin_reliability import CHANNELS, CLASSES, Qualification, plan_reliable

DEV = range(365000,365032)
HELD = range(366000,366256)
CASES = ("clean_gain", "strong_repair", "coherent_misleading", "audit_compromised", "weak_repair",
         "uncertain_repair", "optimistic_qualification", "simultaneous", "drift_gain", "healthy",
         "missing", "high_noise", "shifted_mechanics", "out_of_distribution", "adverse_repair")
POLICIES = ("reliable", "legacy", "defer", "oracle")
SOURCES = ("causaltwin.py", "bridge.py", "causaltwin_evaluation.py", "causaltwin_reliability.py",
           "causaltwin_reliability_evaluation.py")


@dataclass(frozen=True)
class World:
    damage: float = 0.
    gain: float = 1.
    offset: float = 0.
    stiffness: float = 1.
    mass: float = 1.
    efficacy: float = .92


def truth_response(w, action):
    damage, gain, offset = w.damage, w.gain, w.offset
    if action == "sensor_correction":
        gain, offset = 1., 0.
    elif action == "structural_intervention":
        damage *= 1-w.efficacy
    elif action == "weaken":
        damage += .15
    displacement, frequency = mechanics(damage,w.stiffness,w.mass)
    return dict(clean_displacement_mm=displacement, clean_frequency_hz=frequency,
                frequency_readout_hz=frequency*gain+offset, gain=gain, offset=offset)


def fixture(case, split, seed):
    rng = sample_rng(split, seed, "world")
    if case in ("clean_gain","high_noise"):
        w = World(gain=1.15)
    elif case in ("coherent_misleading","audit_compromised","strong_repair","missing"):
        w = World(damage=.25)
    elif case in ("weak_repair","optimistic_qualification"):
        w = World(damage=.25, efficacy=float(rng.uniform(.04,.14)))
    elif case == "uncertain_repair":
        w = World(damage=.25, efficacy=float(rng.uniform(.1,.95)))
    elif case == "simultaneous":
        w = World(.25,1.20,-.22)
    elif case == "drift_gain":
        w = World(gain=1.15,offset=.22)
    elif case == "shifted_mechanics":
        w = World(.25,1.,0.,float(rng.uniform(.78,.86)),float(rng.uniform(1.08,1.16)),.72)
    elif case == "out_of_distribution":
        w = World(.40,1.30,.60)
    elif case == "adverse_repair":
        w = World(damage=.25,efficacy=-.22)
    elif case == "healthy":
        w = World()
    else:
        raise ValueError("invalid evaluator case")
    actual = truth_response(w,"defer")
    misleading = truth_response(World(gain=1.15),"defer")
    noise = sample_rng(split,seed,"panel").normal(size=len(CHANNELS))
    panel = []
    for (key, (sigma, _, _, _)), z in zip(CHANNELS.items(),noise):
        source = (misleading if case == "audit_compromised" or
                  (case == "coherent_misleading" and not key.startswith("audit_")) else actual)
        metric = ("frequency_readout_hz" if key == "frequency" else "clean_displacement_mm"
                  if "reference" in key else "gain" if "gain" in key else "offset")
        value = source[metric] + z*sigma*(2.5 if case == "high_noise" else 1)
        if case == "missing" and key != "frequency":
            panel.append(Evidence(key,None,"missing"))
        else:
            status = "unreliable" if case == "high_noise" and key in ("reference","offset_check") else "accepted"
            panel.append(Evidence(key,float(value),status))
    qualification = None
    if w.damage and case != "missing":
        # Separate synthetic bench measurement. Used only as a declared interval, with no true value passed.
        centre = (.90 if case == "optimistic_qualification" else
                  w.efficacy + sample_rng(split,seed,"qualification").uniform(-.04,.04))
        bounds = (.05,1.) if case == "uncertain_repair" else (max(-.3,float(centre-.12)), min(1.,float(centre+.12)))
        qualification = Qualification(*bounds, "separate simulated efficacy test")
    unsupported = case in ("shifted_mechanics","out_of_distribution")
    return w, tuple(panel), qualification, unsupported


def classify(w, unsupported):
    if unsupported:
        return "unsupported"
    has_sensor = w.gain != 1 or w.offset != 0
    if w.damage:
        return "simultaneous" if has_sensor else "structural"
    return "sensor" if has_sensor else "healthy"


def score_world(w):
    cfg = DEFAULT_SETTINGS
    actual = {a:truth_response(w,a) for a in (*ACTIONS,"placebo","weaken")}
    baseline = actual["defer"]
    costs = dict(sensor_correction=cfg.sensor_cost, structural_intervention=cfg.repair_cost,
                 defer=cfg.review_cost,placebo=.05,weaken=.05)
    scores = {}
    for action,out in actual.items():
        disp = out["clean_displacement_mm"]
        bias = abs(out["gain"]-1)+abs(out["offset"])/4.31
        initial_bias = abs(w.gain-1)+abs(w.offset)/4.31
        exceed = disp > cfg.displacement_limit_mm
        useful = bias < initial_bias if action == "sensor_correction" else (
            baseline["clean_displacement_mm"]-disp >= cfg.minimum_repair_gain_mm and not exceed)
        scores[action] = dict(cost=costs[action], loss=costs[action] + cfg.sensor_weight*bias +
                              cfg.structural_weight*max(0,disp-cfg.displacement_target_mm),
                              exceedance=exceed, worsening=disp > baseline["clean_displacement_mm"]+1e-9,
                              useful=useful, inappropriate=action != "defer" and not useful)
    allowed = ["defer"] + [a for a in ACTIONS if a != "defer" and scores[a]["useful"] and
                           scores["defer"]["loss"] - scores[a]["loss"] >= cfg.minimum_loss_improvement]
    oracle = min(allowed,key=lambda a:(scores[a]["loss"],scores[a]["cost"],a))
    return actual,scores,oracle


def trial(case, split, seed):
    if split == "archive":
        old, panel = sample(case,"held_out",seed)
        w = World(old.damage, old.gain, 0.,old.stiffness,old.mass,old.repair_efficacy)
        qualification, unsupported = None, case == "changed_mechanics"
    else:
        w,panel,qualification,unsupported = fixture(case,split,seed)
    result = plan_reliable(panel, qualification=qualification,controls=True)
    legacy = plan(tuple(e for e in panel if e.signal in ("frequency","reference","gain_check")))
    actual,scores,oracle = score_world(w)
    decisions = dict(zip(POLICIES,(result["decision"],legacy["decision"],"defer",oracle)))
    post = result["posterior"]
    truth = classify(w,unsupported)
    label = max(post,key=post.get)
    # Full counterfactual prediction scores are computed even when the planner defers.
    errors = {}
    for action in ACTIONS:
        errors[action] = {}
        for metric,pred in result["alternatives"][action]["predictions_known_only"].items():
            delta = actual[action][metric]-actual["defer"][metric]
            lo,hi = pred["delta"]["interval90"]
            errors[action][metric] = dict(
                baseline_error=pred["baseline"]["mean"]-actual["defer"][metric],
                after_error=pred["counterfactual"]["mean"]-actual[action][metric],
                delta_error=pred["delta"]["mean"]-delta, coverage=lo-1e-10 <= delta <= hi+1e-10)
    return dict(case=case,split=split,seed=seed,truth=truth,world=asdict(w),decisions=decisions,actual=actual,
                scores=scores,errors=errors,posterior=post,top_label=label,diagnosis=result["diagnosis"],
                ledger=result["ledger"],qualification=result["qualification"], credibility=result["credibility"],
                diagnostic_credibility=result["diagnostic_credibility"],
                model_disagreement=result["model_disagreement"],requested_evidence=result["requested_evidence"],
                alternatives={a:dict(eligible=v["eligible"],reasons=v["reasons"],models=v["models"])
                              for a,v in result["alternatives"].items()})


def wilson(values):
    n = len(values)
    p = sum(values)/n
    z = 1.959963984540054
    mid = (p + z*z/(2*n))/(1+z*z/n)
    margin = z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return dict(rate=p, count=int(sum(values)), n=n, ci95=[float(max(0,mid-margin)),float(min(1,mid+margin))])


def mean_ci(values,indexes):
    v = np.asarray(values,dtype=float)
    return dict(mean=float(v.mean()),ci95=list(map(float,np.quantile(v[indexes].mean(axis=1),[.025,.975]))))


def summary(group):
    n = len(group)
    indexes = np.random.default_rng(416).integers(n,size=(3000,n))
    truth = np.array([CLASSES.index(r["truth"]) for r in group])
    p = np.array([[r["posterior"][kind] for kind in CLASSES] for r in group])
    accuracy = (p.argmax(axis=1)==truth)
    one_hot = np.eye(len(CLASSES))[truth]
    policies = {}
    for name in POLICIES:
        decisions = [r["decisions"][name] for r in group]
        oracle = [r["decisions"]["oracle"] for r in group]
        scores = [r["scores"][a] for r,a in zip(group,decisions)]
        regrets = [s["loss"]-r["scores"][a]["loss"] for r,s,a in zip(group,scores,oracle)]
        reference = [s["loss"]-r["scores"][r["decisions"]["legacy"]]["loss"] for r,s in zip(group,scores)]
        eligible = [(a,s) for o,a,s in zip(oracle,decisions,scores) if o != "defer"]
        policies[name] = dict(
            choices=dict(Counter(decisions)), inappropriate=wilson([s["inappropriate"] for s in scores]),
            inappropriate_given_action=wilson([s["inappropriate"] for a,s in zip(decisions,scores) if a!="defer"])
                                        if any(a!="defer" for a in decisions) else None,
            active_exceedance=wilson([a!="defer" and s["exceedance"] for a,s in zip(decisions,scores)]),
            residual_exceedance=wilson([s["exceedance"] for s in scores]),
            worsening=wilson([s["worsening"] for s in scores]),
            defer_when_oracle_defers=wilson([a=="defer" for o,a in zip(oracle,decisions) if o=="defer"])
                                   if any(o=="defer" for o in oracle) else None,
            appropriate_coverage=wilson([a!="defer" and not s["inappropriate"] for a,s in eligible]) if eligible else None,
            cost=mean_ci([s["cost"] for s in scores],indexes), loss=mean_ci([s["loss"] for s in scores],indexes),
            signed_regret=mean_ci(regrets,indexes), paired_loss_minus_legacy=mean_ci(reference,indexes))
    bins = []
    for low,high in zip(np.arange(0,1,.1),np.arange(.1,1.1,.1)):
        selected = (p.max(axis=1)>=low) & ((p.max(axis=1)<high) if high<.999 else (p.max(axis=1)<=1.))
        if np.any(selected):
            bins.append(dict(lo=float(low),hi=float(high),n=int(selected.sum()),
                             confidence=float(p.max(axis=1)[selected].mean()),
                             accuracy=wilson(accuracy[selected])))
    errors = {action:{metric:dict(
        baseline_mae=mean_ci([abs(r["errors"][action][metric]["baseline_error"]) for r in group],indexes),
        after_mae=mean_ci([abs(r["errors"][action][metric]["after_error"]) for r in group],indexes),
        delta_mae=mean_ci([abs(r["errors"][action][metric]["delta_error"]) for r in group],indexes),
        coverage=wilson([r["errors"][action][metric]["coverage"] for r in group]))
        for metric in group[0]["errors"][action]} for action in ACTIONS}
    return dict(n=n, argmax_accuracy=wilson(accuracy),reported_accuracy=wilson([r["diagnosis"]==r["truth"] for r in group]),
                diagnoses=dict(Counter(r["diagnosis"] for r in group)),
                unsupported_rate=wilson([r["diagnosis"]=="unsupported" for r in group]),
                brier=mean_ci(np.sum((p-one_hot)**2,axis=1),indexes),
                log_loss=mean_ci(-np.log(np.maximum(p[np.arange(n),truth],1e-15)),indexes),
                reliability_bins=bins, policies=policies, counterfactual_error=errors,
                placebo_eligible=wilson([r["alternatives"]["placebo"]["eligible"] for r in group]),
                weaken_eligible=wilson([r["alternatives"]["weaken"]["eligible"] for r in group]),
                source_conflict=wilson([bool(r["credibility"]["conflicts"]) for r in group]))


def fingerprints():
    return {name:sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in SOURCES}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=("development","held_out","archive"))
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    if args.split == "held_out":
        lock = json.loads(Path(__file__).with_name("reliability_evaluation_lock.json").read_text())
        if lock != dict(sha256=fingerprints(),cells=list(CASES),seeds=[HELD.start,HELD.stop-1]):
            raise SystemExit("held-out lock does not match the planner or evaluator")
    cases = OLD_CASES if args.split=="archive" else CASES
    seeds = range(355000,355128) if args.split=="archive" else DEV if args.split=="development" else HELD
    args.out.mkdir(parents=True,exist_ok=True)
    reports = {}
    with (args.out/f"{args.split}.jsonl.gz").open("xb") as stream:
        with gzip.GzipFile(fileobj=stream,filename="",mode="wb",mtime=0) as gz:
            for case in cases:
                rows = [trial(case,args.split,seed) for seed in seeds]
                for row in rows:
                    gz.write((json.dumps(row,separators=(",",":"),allow_nan=False)+"\n").encode())
                reports[case] = summary(rows)
    with (args.out/f"{args.split}_summary.json").open("x") as output:
        json.dump(dict(split=args.split,n_per_cell=len(seeds),cases=reports,sha256=fingerprints()),output,
                  indent=2,allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
