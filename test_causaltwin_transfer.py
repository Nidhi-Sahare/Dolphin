from dataclasses import replace

import pytest

from causaltwin_boundary import Receipt, commitment
from causaltwin_boundary_evaluation import make_case
from causaltwin_independent import BenchProtocol
from causaltwin_independent_evaluation import OFFERS
from causaltwin_transfer import acquire_transfer
from causaltwin_transfer_evaluation import CASES, PILOT, augmented, trial


SEED = 405000


@pytest.mark.parametrize(("case", "decision", "reason"), [
    ("gain_control","sensor_correction",None),
    ("benign_target","structural_intervention",None),
    ("benign_dual","structural_intervention",None),
    ("hidden_bench_bias","defer","target attainment conflicts with bench efficacy"),
    ("independent_bench_conflict","defer","independent bench estimates conflict"),
    ("shared_bench_root","defer","observation shares a dependency with existing evidence"),
    ("cubic_target","defer","measured target response conflicts with mechanical models"),
    ("wrong_target_domain","defer","pilot action, asset, dose or operating domain differs"),
    ("missing_target","defer","required observation unavailable or wrong type"),
    ("conflicting_target","defer","measured target response conflicts with mechanical models"),
    ("imprecise_target","defer","pilot displacement reduction unresolved at declared uncertainty"),
    ("revoked_target","defer","enrollment, authority or dependency conflict"),
])
def test_transfer_cases(case,decision,reason):
    result = trial(case,"development",SEED)
    assert result["decisions"]["transfer"] == decision
    if reason:
        assert reason in result["transfer"]["reasons"]
    if decision == "structural_intervention":
        info = result["transfer"]
        assert info["status"] == "supported_under_protocol"
        assert info["interval"][0] < info["interval"][1]
        assert info["predicted_repair_loss"] < result["scores"]["defer"]["loss"]


def test_archive_withholds_repair_when_target_evidence_is_absent():
    result = trial("independent_repair","archive",396000)
    assert result["decisions"]["boundary"] == "structural_intervention"
    assert result["decisions"]["transfer"] == "defer"
    assert result["transfer"]["status"] == "defer"


def test_identical_acquired_pilot_preserves_fundamental_limit():
    clean = trial("benign_target","development",SEED)
    for case in ("matched_pilot_hidden","dose_dependence"):
        adverse = trial(case,"development",SEED)
        assert clean["transfer"] == adverse["transfer"]
        assert clean["decisions"]["transfer"] == adverse["decisions"]["transfer"] == "structural_intervention"
        assert adverse["scores"]["structural_intervention"]["inappropriate"]
        assert clean["scores"]["structural_intervention"]["valid"]


@pytest.mark.parametrize("mutation", ["stale","tampered","wrong_asset","small_budget"])
def test_explicit_transfer_guards(mutation):
    case = "benign_target"
    base = make_case(CASES[case],"transfer-development",SEED)
    _,_,primary,_,_,blocked,revoked,_ = base
    instruments,replies,offers,snapshot = augmented(case,"development",SEED,base)
    pilot = replies["target_pilot"]
    budget = 1.25
    if mutation == "tampered":
        replies["target_pilot"] = replace(pilot,after_mm=pilot.after_mm+.002)
    if mutation in ("stale","wrong_asset"):
        if mutation == "wrong_asset":
            pilot = replace(pilot,asset="different-bay")
            replies["target_pilot"] = pilot
        old = next(r for r in snapshot.receipts if r.acquisition==pilot.acquisition)
        epoch = snapshot.now-15 if mutation=="stale" else old.captured_at
        new = Receipt(old.acquisition,old.authority,epoch,commitment(pilot,epoch))
        snapshot = replace(snapshot,receipts=tuple(new if r==old else r for r in snapshot.receipts))
    if mutation=="small_budget":
        budget = .55
    result = acquire_transfer(primary,instruments,snapshot=snapshot,offers=OFFERS+offers,
                              collect=lambda offer:replies[offer.key],episode="episode",
                              protocol=BenchProtocol(("bench_A","bench_B","replicate-A")),
                              pilot_protocol=PILOT,budget=budget,compromised=blocked,revoked=revoked)
    assert result["decision"] == "defer"
    assert result["eligible"]["structural_intervention"] is False
    assert result["reasons"]["structural_intervention"]
