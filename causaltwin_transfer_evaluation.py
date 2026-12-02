"""Locked conditional transfer evaluation, with a replay of the untouched old panel."""
import argparse
from dataclasses import asdict, replace
import gzip
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from causaltwin_boundary import Calibration, Receipt, acquire_with_boundary, commitment
from causaltwin_boundary_evaluation import (
    HELD_OUT as PREVIOUS_SEEDS, MATRIX as PREVIOUS_MATRIX, NOW, SOURCES as BASE_SOURCES,
    make_case, mechanics, score,
)
from causaltwin_evaluation import sample_rng
from causaltwin_independent import BenchProtocol, Instrument, Offer, OperatingPoint
from causaltwin_independent_evaluation import OFFERS
from causaltwin_reliability_evaluation import mean_ci, wilson
from causaltwin_transfer import PilotProtocol, TargetPilot, acquire_transfer

DEVELOPMENT = range(405000,405016)
HELD_OUT = range(406000,406096)
CASES = {
    "gain_control": "independent_gain",
    "benign_target": "independent_repair",
    "benign_dual": "independent_repair",
    "hidden_bench_bias": "hidden_bench_bias",
    "independent_bench_conflict": "hidden_bench_bias",
    "shared_bench_root": "hidden_bench_bias",
    "cubic_target": "cubic_load_path",
    "out_of_domain_bench": "outside_domain",
    "moderate_beam": "beam_family",
    "out_of_model_beam": "beam_shift",
    "wrong_target_domain": "independent_repair",
    "missing_target": "independent_repair",
    "conflicting_target": "independent_repair",
    "imprecise_target": "independent_repair",
    "revoked_target": "independent_repair",
    "matched_pilot_hidden": "combined_hidden",
    "dose_dependence": "cubic_load_path",
}
DUAL = frozenset(("benign_dual","independent_bench_conflict","shared_bench_root"))
SOURCES = (*BASE_SOURCES,"causaltwin_transfer.py","causaltwin_transfer_evaluation.py")
PILOT = PilotProtocol("bay-1")
PILOT_OFFER = Offer("target_pilot","pilot-trolley",.32)
REPLICATE = Offer("replicate_bench","replicate-A",.25)
BUDGET = 1.25
POLICIES = ("boundary","transfer","always_defer","oracle")


def augmented(case, split, seed, base):
    world,family,primary,instruments,replies,blocked,revoked,snapshot = base
    replies = dict(replies)
    before = mechanics(world,"defer",family)["displacement"]
    after_world = replace(world,damage=world.damage*(1-PILOT.fraction*world.efficacy))
    after = before if family == "cubic" else mechanics(after_world,"defer",family)["displacement"]
    if case in ("matched_pilot_hidden","dose_dependence"):
        # Hidden bias or unmodeled dose break. The small-dose pair equals the legitimate
        # positive experiment, while the full-dose outcome still follows the cubic path.
        before = mechanics(world,"defer","chain")["displacement"]
        after_world = replace(world,damage=world.damage*(1-PILOT.fraction*.92))
        after = mechanics(after_world,"defer","chain")["displacement"]
    if case == "conflicting_target":
        after = before+.02
    force = 1250. if case=="wrong_target_domain" else 1000.
    ue = .0015
    de = .06 if case=="imprecise_target" else .004
    rng = sample_rng("transfer-"+split,seed,"pilot-instruments")
    errors = rng.uniform(-.55,.55,4)
    row = TargetPilot("pilot-record","pilot-capture",PILOT_OFFER.source,"episode",PILOT.asset,
                      OperatingPoint(load=force),PILOT.fraction,
                      1-world.damage+ue*float(errors[0]),1-after_world.damage+ue*float(errors[1]),
                      before+de*float(errors[2]),after+de*float(errors[3]),ue,de)
    if case=="missing_target":
        row = None
    replies[PILOT_OFFER.key] = row
    instruments += (Instrument(PILOT_OFFER.source,"pilot-displacement-and-stiffness","pilot-cal",
                                ("mobile-field-root",),"target_pilot","separate simulated field trolley"),)
    offers = (PILOT_OFFER,)
    if case in DUAL:
        offers += (REPLICATE,)
        rng = sample_rng("transfer-"+split,seed,"replicate-specimen")
        example = replies["bench"]
        initial = .75 + float(rng.uniform(-.004,.004))
        post = initial + (1-initial)*world.efficacy
        replies[REPLICATE.key] = replace(
            example, record="replicate-record",acquisition="replicate-capture",source=REPLICATE.source,
            before_k=initial+.001*float(rng.normal()),after_k=post+.001*float(rng.normal()),error_bound=.005)
        shared = ("lab-A-root",) if case=="shared_bench_root" else ("external-lab-root",)
        instruments += (Instrument(REPLICATE.source,"extensometer-A","replicate-cal",shared,"bench",
                                   "externally operated simulated bench"),)
    for offer in offers:
        source = offer.source
        authority = "authority/"+source
        instrument = next(i for i in instruments if i.source==source)
        snapshot = replace(snapshot,calibrations=snapshot.calibrations + (Calibration(instrument,authority,80,120),))
        row = replies[offer.key]
        if row is not None:
            snapshot = replace(snapshot,receipts=snapshot.receipts + (
                Receipt(row.acquisition,authority,NOW-2,commitment(row,NOW-2)),))
        if case=="revoked_target" and offer.key=="target_pilot":
            snapshot = replace(snapshot,revoked=snapshot.revoked | {authority})
    return instruments,replies,tuple(offers),snapshot


def trial(case,split,seed):
    archival = split == "archive"
    base = make_case(case if archival else CASES[case], "held_out" if archival else "transfer-"+split, seed)
    world,family,primary,instruments,replies,blocked,revoked,snapshot = base
    def collect(offer):
        return replies[offer.key]
    common = dict(episode="episode",compromised=blocked,revoked=revoked)
    baseline = acquire_with_boundary(primary,instruments,snapshot=snapshot,offers=OFFERS,collect=collect,
                                     protocol=BenchProtocol(("bench_A","bench_B")),**common)
    extra = ()
    if not archival:
        instruments,replies,extra,snapshot = augmented(case,split,seed,base)
    result = acquire_transfer(primary,instruments,snapshot=snapshot,offers=OFFERS+extra,collect=collect,
                              protocol=BenchProtocol(("bench_A","bench_B","replicate-A")),
                              pilot_protocol=PILOT,budget=BUDGET if extra else .85,**common)
    actual,scores,oracle = score(world,family)
    decision = dict(boundary=baseline["decision"],transfer=result["decision"],always_defer="defer",oracle=oracle)
    costs = dict(boundary=baseline["acquisition_cost"],transfer=result["acquisition_cost"],always_defer=0.,oracle=0.)
    return dict(case=case,split=split,seed=seed,family=family,world=asdict(world),actual=actual,scores=scores,
                decisions=decision,acquisition_cost=costs,transfer=result["transfer"],
                previous_qualification=baseline["qualification"],previous_purchases=baseline["purchases"],
                expected_loss=dict(
                    boundary=baseline["analysis"]["alternatives"][decision["boundary"]]["expected_loss_known_only"],
                    transfer=result["transfer"].get("predicted_repair_loss",
                        result["analysis"]["alternatives"][decision["transfer"]]["expected_loss_known_only"])
                    if decision["transfer"]=="structural_intervention" else
                    result["analysis"]["alternatives"][decision["transfer"]]["expected_loss_known_only"]))


def summarize(rows):
    n = len(rows)
    indexes = np.random.default_rng(805).integers(n,size=(3000,n))
    by_policy = {}
    oracle = [r["scores"][r["decisions"]["oracle"]]["loss"] for r in rows]
    old = np.array([r["scores"][r["decisions"]["boundary"]]["loss"]+r["acquisition_cost"]["boundary"] for r in rows])
    for name in POLICIES:
        actions = [r["decisions"][name] for r in rows]
        scores = [r["scores"][a] for r,a in zip(rows,actions)]
        cost = [r["acquisition_cost"][name] for r in rows]
        total = np.array([r["loss"]+c for r,c in zip(scores,cost)])
        by_policy[name] = dict(
            valid=wilson([s["valid"] for s in scores]),
            inappropriate=wilson([s["inappropriate"] for s in scores]),
            deferred=wilson([a=="defer" for a in actions]),
            missed_valid_action=wilson([a=="defer" and r["decisions"]["oracle"]!="defer" for a,r in zip(actions,rows)]),
            acquisition_cost=mean_ci(cost,indexes), decision_loss=mean_ci([r["loss"] for r in scores],indexes),
            total_loss=mean_ci(total,indexes), regret=mean_ci(total-oracle,indexes),
            total_loss_difference_from_boundary=mean_ci(total-old,indexes))
        if name in rows[0]["expected_loss"]:
            by_policy[name]["expected_loss"] = mean_ci([r["expected_loss"][name] for r in rows],indexes)
    return dict(n=n,policies=by_policy)


def manifest():
    return dict(sha256={name:sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in SOURCES},
                cases=CASES,development=[DEVELOPMENT.start,DEVELOPMENT.stop-1],
                held_out=[HELD_OUT.start,HELD_OUT.stop-1],pilot=asdict(PILOT),budget=BUDGET)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=("development","held_out","archive"))
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    lock = manifest()
    if args.split=="held_out" and json.loads(Path(__file__).with_name("transfer_validation_lock.json").read_text())!=lock:
        raise SystemExit("held-out lock mismatch")
    cases = PREVIOUS_MATRIX if args.split=="archive" else CASES
    seeds = PREVIOUS_SEEDS if args.split=="archive" else DEVELOPMENT if args.split=="development" else HELD_OUT
    args.out.mkdir(parents=True,exist_ok=True)
    summaries = {}
    with (args.out/f"{args.split}.jsonl.gz").open("xb") as raw:
        with gzip.GzipFile(fileobj=raw,filename="",mode="wb",mtime=0) as handle:
            for case in cases:
                rows = [trial(case,args.split,seed) for seed in seeds]
                for row in rows:
                    handle.write((json.dumps(row,separators=(",",":"),allow_nan=False)+"\n").encode())
                summaries[case] = summarize(rows)
    with (args.out/f"{args.split}_summary.json").open("x") as handle:
        json.dump(dict(split=args.split,seeds=[seeds.start,seeds.stop-1],lock=lock,cases=summaries),handle,
                  indent=2,allow_nan=False)
        handle.write("\n")


if __name__ == "__main__":
    main()
