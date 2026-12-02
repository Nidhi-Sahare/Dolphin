import pytest

from causaltwin import Evidence, Model, Setup, plan
from causaltwin_evaluation import sample
from causaltwin_reliability import (
    ACTIONS, Fault, Qualification, plan_reliable, predict, transform,
)
from causaltwin_reliability_evaluation import fixture, trial, truth_response

SEED = 365000


@pytest.mark.parametrize("nominal,failure,action", [
    ("healthy_sensor_fault","misleading_diagnosis","sensor_correction"),
    ("damage_only","ineffective_repair","structural_intervention"),
])
def test_original_identical_panels_require_more_information(nominal,failure,action):
    _, a = sample(nominal,"held_out",355000)
    _, b = sample(failure,"held_out",355000)
    assert a == b and plan(a)["decision"] == action
    ra, rb = plan_reliable(a), plan_reliable(b)
    assert ra == rb and ra["decision"] == "defer"
    assert ra["diagnostic_credibility"] == "uncorroborated" and ra["requested_evidence"]


@pytest.mark.parametrize("case,expected", [
    ("clean_gain","sensor_correction"),("strong_repair","structural_intervention"),
    ("coherent_misleading","defer"),("weak_repair","defer"),("uncertain_repair","defer"),
    ("adverse_repair","defer"),("drift_gain","sensor_correction"),("healthy","defer"),
    ("missing","defer"),("shifted_mechanics","defer"),("out_of_distribution","defer"),
])
def test_reliable_decision_and_rejection(case,expected):
    row = trial(case,"development",SEED)
    assert row["decisions"]["reliable"] == expected
    assert not row["alternatives"]["placebo"]["eligible"]
    assert not row["alternatives"]["weaken"]["eligible"]
    assert row["posterior"] and sum(row["posterior"].values()) == pytest.approx(1)
    assert row["requested_evidence"] or expected != "defer"


def test_sensor_correction_preserves_physics_but_removes_both_biases():
    start = Fault(.25,1.15,.22)
    end = transform(start,"sensor_correction",None)
    model, setup = Model("nominal"), Setup()
    assert predict(start,model,setup)[:2] == predict(end,model,setup)[:2]
    assert predict(start,model,setup)[2] != predict(end,model,setup)[2]
    assert end.offset == 0 and end.gain == 1 and end.damage == start.damage
    restored = transform(start,"structural_intervention",.9)
    assert predict(restored,model,setup)[0] < predict(start,model,setup)[0]
    assert (restored.gain,restored.offset) == (start.gain,start.offset)


def test_worst_sampled_efficacy_can_veto_favorable_expected_utility():
    _, panel, narrow, _ = fixture("strong_repair","development",SEED)
    wide = Qualification(.08,1.,"bench qualification")
    nominal = plan_reliable(panel,qualification=narrow)
    cautious = plan_reliable(panel,qualification=wide)
    options = cautious["alternatives"]
    repair = options["structural_intervention"]
    assert nominal["decision"] == "structural_intervention"
    assert cautious["model_disagreement"]["structural_intervention"]
    assert repair["expected_loss_known_only"] < options["defer"]["expected_loss_known_only"]
    assert cautious["decision"] == "defer"
    assert {m["efficacy"] for m in repair["models"]} == {.08,.54,1.}
    assert any(m["constraint_failures"] for m in repair["models"] if m["efficacy"] == .08)


def test_unknown_scope_and_poor_evidence_do_not_get_a_decision():
    empty = plan_reliable(())
    assert empty["decision"] == "defer" and empty["diagnosis"] == "insufficient_evidence"
    extreme = plan_reliable((Evidence("frequency",20.),))
    assert extreme["diagnosis"] == "unsupported" and extreme["decision"] == "defer"
    with pytest.raises(ValueError,match="invalid qualification"):
        plan_reliable((),qualification=Qualification(.9,.2,"impossible"))
    with pytest.raises(ValueError,match="duplicate"):
        plan_reliable([Evidence("frequency",4.)]*2)


def test_exact_conditional_utility_is_weighted_over_the_finite_rows():
    _, panel, qualification, _ = fixture("strong_repair","development",SEED)
    report = plan_reliable(panel,qualification=qualification)
    weights = dict(zip([m["name"] for m in report["mechanics"]],
                       report["credibility"]["conditional_model_weights"]))
    for action in ACTIONS:
        result = report["alternatives"][action]
        samples = len(result["models"])//len(weights)
        weighted = sum(row["expected_loss"]*weights[row["model"]]/samples for row in result["models"])
        assert weighted == pytest.approx(result["expected_loss_known_only"])
    allowed = [a for a in ACTIONS if report["alternatives"][a]["eligible"]]
    assert report["decision"] == min(allowed,key=lambda a:report["alternatives"][a]["expected_loss_known_only"])


def test_breaking_trust_assumptions_remains_a_failure():
    for case in ("audit_compromised","optimistic_qualification"):
        row = trial(case,"development",SEED)
        assert row["scores"][row["decisions"]["reliable"]]["inappropriate"]
        assert row == trial(case,"development",SEED)
    world, _, _, _ = fixture("adverse_repair","development",SEED)
    assert (truth_response(world,"structural_intervention")["clean_displacement_mm"] >
            truth_response(world,"defer")["clean_displacement_mm"])
