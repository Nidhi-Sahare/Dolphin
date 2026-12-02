from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from causaltwin_independent import BenchProtocol, OperatingPoint, acquire, decide
from causaltwin_independent_evaluation import OFFERS, fixture, trial, truth_scores

SEED = 385000


def run(case, **settings):
    _, _, primary, instruments, replies, blocked, revoked = fixture(case,"development",SEED)
    return acquire(primary,instruments,offers=OFFERS,collect=lambda offer:replies[offer.key],
                   episode="episode",protocol=BenchProtocol(("bench_A","bench_B")),
                   compromised=blocked,revoked=revoked,**settings)


@pytest.mark.parametrize("case,expected", [
    ("independent_gain","sensor_correction"),
    ("physical_disambiguation","structural_intervention"),
    ("identifier_alias","defer"), ("shared_calibration","defer"),
    ("known_compromised_root","defer"), ("missing_reference","defer"),
    ("noisy_reference","defer"), ("valid_bench","structural_intervention"),
    ("single_noisy_bench","defer"), ("compromised_bench","defer"),
    ("duplicated_bench","defer"), ("wrong_domain","defer"),
    ("adverse_outcomes","defer"), ("conflicting_bench","defer"),
    ("benefit_without_utility","defer"), ("mechanical_mismatch","defer"),
])
def test_nominal_and_adversarial_acquisition(case,expected):
    report = run(case)
    assert report["decision"] == expected
    assert report["acquisition_cost"] == pytest.approx(sum(x["cost"] for x in report["purchases"]))
    if expected == "defer":
        assert report["requests"]


def test_move_from_misleading_panel_to_independent_physical_measurement():
    _, _, primary, instruments, replies, *_ = fixture("physical_disambiguation","development",SEED)
    bare = decide(primary,(),(),instruments,episode="episode")
    assert bare["decision"] == "defer"
    report = run("physical_disambiguation")
    assert report["diagnosis"] == "structural"
    assert report["independent_channels"] == ["audit_gain","audit_reference"]
    assert report["qualification"]["low"] > .7
    assert report["observed_outcomes"][0]["measured_effect"] == pytest.approx(
        (replies["bench"].after_k-replies["bench"].before_k)/(1-replies["bench"].before_k))


def test_provenance_duplicate_shared_calibration_and_revocation():
    duplicate = run("identifier_alias")
    assert any(x["reason"] == "conflicting or relabeled acquisition" for x in duplicate["evidence"])
    shared = run("shared_calibration")
    assert shared["discarded"] == [{"record":"portable-d-record",
                                     "reason":"dependent or already represented measurement"}]
    bad = run("known_compromised_root")
    assert any("revoked" in row["reason"] for row in bad["evidence"])
    _, _, primary, instruments, replies, *_ = fixture("physical_disambiguation","development",SEED)
    for blocked in (dict(compromised=("portable-displacement-root",)),
                    dict(revoked=("portable_displacement",))):
        d = decide(primary,[replies["audit_reference"]],[],instruments,episode="episode",**blocked)
        assert d["decision"] == "defer" and not d["independent_channels"]


def test_bench_conflict_domain_and_assumptions():
    conflict = run("conflicting_bench")
    assert len(conflict["observed_outcomes"]) == 2 and conflict["qualification"] is None
    assert {"reason":"conflicting bench outcome intervals"} in conflict["bench_errors"]
    duplicate = run("duplicated_bench")
    assert len(duplicate["observed_outcomes"]) == 0
    _, _, primary, instruments, replies, *_ = fixture("valid_bench","development",SEED)
    independent = [replies["audit_reference"],replies["audit_gain"]]
    options = dict(episode="episode",protocol=BenchProtocol(("bench_A","bench_B")),
                   advisory=({"interval":[.78,1.]},))
    for point in (OperatingPoint(load=1250),OperatingPoint(stiffness=.90),OperatingPoint(mass=1.14)):
        report = decide(primary,independent,[replies["bench"]],instruments,point=point,**options)
        assert report["decision"] == "defer" and report["qualification"] is None
    no_bench = decide(primary, independent, [],instruments,**options)
    assert no_bench["qualification"] is None and no_bench["decision"] == "defer"


def test_physical_benefit_and_net_utility_scoring_are_separate():
    world, mismatch, *_ = fixture("benefit_without_utility","development",SEED)
    actual,scores,oracle = truth_scores(world,mismatch)
    row = scores["structural_intervention"]
    assert row["physical_benefit"] and row["utility_advantage"] < 0
    assert row["inappropriate"] and oracle == "defer"
    assert actual["sensor_correction"]["displacement"] == actual["defer"]["displacement"]


def test_blind_prefix_equivalence_and_universal_offer_metadata():
    gain = fixture("independent_gain","development",SEED)
    compromise = fixture("aligned_hidden_compromise","development",SEED)
    assert gain[0] != compromise[0] and gain[2:4] == compromise[2:4]
    for key in ("audit_reference","audit_gain"):
        assert gain[4][key] == compromise[4][key]
    for world in (gain,compromise,fixture("healthy","development",SEED)):
        assert set(world[4]) == {o.key for o in OFFERS}
    traces = [trial(case,"development",SEED) for case in ("independent_gain","aligned_hidden_compromise")]
    assert traces[0]["raw_trace"] == traces[1]["raw_trace"]
    assert traces[1]["scores"]["sensor_correction"]["inappropriate"]


def test_backend_runs_with_evaluator_imports_forbidden(tmp_path):
    for name in ("bridge.py","causaltwin.py","causaltwin_reliability.py","causaltwin_independent.py"):
        shutil.copyfile(Path(__file__).with_name(name),tmp_path/name)
    probe = """
import importlib.abc
import sys

class RejectEvaluator(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if 'evaluation' in fullname:
            raise AssertionError('backend attempted evaluator import ' + fullname)
sys.meta_path.insert(0, RejectEvaluator())
sys.path.insert(0, sys.argv[1])
from causaltwin_independent import decide
assert decide((), (), (), (), episode='no-evidence')['decision'] == 'defer'
"""
    subprocess.run([sys.executable,"-I","-c",probe,str(tmp_path)],cwd=tmp_path,check=True)
