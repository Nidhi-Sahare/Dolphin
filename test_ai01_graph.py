"""One planner replay with development, held-out, and correlated-control fixtures."""
import pytest

from ai01_graph import CandidateGraph, InterventionPair, LossReading
from causaltwin import ACTIONS, DEFAULT_SETTINGS, Evidence, Setup


@pytest.mark.parametrize(("setup", "treated_after", "sham_after", "resolved"), [
    pytest.param(Setup(), .065, .247, True, id="matched-repair"),
    pytest.param(Setup(load=1040.), .079, .240, True, id="held-out"),
    pytest.param(Setup(), .187, .187, False, id="correlated-common-trend"),
])
def test_matched_intervention_revises_graph_used_by_planner(setup, treated_after, sham_after, resolved):
    evidence = (Evidence("reference", .89), Evidence("gain_check", 1.))
    before = LossReading(.25, .005)
    treated = InterventionPair("target-analogue", setup, "repair", before, LossReading(treated_after, .005))
    sham = InterventionPair("matched-reference", setup, "sham", before, LossReading(sham_after, .005))
    old = CandidateGraph()
    revised = old.update(treated, sham)
    assert old.repair_edge is None
    old_plan = old.plan(evidence, setup, DEFAULT_SETTINGS)
    new_plan = revised.plan(evidence, setup, DEFAULT_SETTINGS)

    for key in ("setup", "settings", "evidence", "explanations"):
        assert old_plan[key] == new_plan[key]
    assert tuple(old_plan["alternatives"]) == tuple(new_plan["alternatives"]) == ACTIONS
    for action in ACTIONS:
        assert old_plan["alternatives"][action]["cost"] == new_plan["alternatives"][action]["cost"]
    assert old_plan["alternatives"]["defer"] == new_plan["alternatives"]["defer"]

    repair = "structural_intervention"
    old_delta, new_delta = (
        result["alternatives"][repair]["predictions"]["clean_displacement_mm"]["delta"]["mean"]
        for result in (old_plan, new_plan)
    )
    print(f"repair delta {old_delta:.4f} -> {new_delta:.4f} mm; "
          f"{old_plan['decision']} -> {new_plan['decision']}; edge={revised.repair_edge}")
    assert old_delta == 0
    assert old_plan["decision"] == "defer"
    if resolved:
        assert revised.repair_edge is not None
        assert new_delta < old_delta
        assert new_plan["decision"] == repair
    else:
        assert treated.after.value < treated.before.value
        assert sham.after.value < sham.before.value
        assert revised == old
        assert new_plan == old_plan
