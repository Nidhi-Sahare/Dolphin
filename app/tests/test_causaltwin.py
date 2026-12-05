import numpy as np
import pytest

from causaltwin import (
    ACTIONS, DEFAULT_MODELS, DEFAULT_SETTINGS, SIGNALS, STATES, Evidence, Model, Setup,
    apply_action, loss, observation_means, plan, response,
)
from causaltwin_cases import FIXTURES
from causaltwin_evaluation import CASES, HiddenWorld, evaluate, outcome, sample


@pytest.mark.parametrize("case,expected", [
    ("sensor", "sensor_correction"), ("structural", "structural_intervention"),
    ("ambiguous", "defer"), ("both", "structural_intervention"),
])
def test_demo_decisions_and_replay(case, expected):
    panel = FIXTURES[case][1]
    report = plan(panel)
    assert report["decision"] == expected
    replay = [Evidence(row["signal"], row["value"], row["status"]) for row in report["evidence"]]
    assert plan(replay) == report


def test_sensor_action_does_not_touch_clean_response_and_matches_independent_solver():
    setup, model = Setup(), Model("nominal")
    for state in STATES:
        original = response(state, model, setup)
        correction = response(apply_action(state, model, "sensor_correction"), model, setup)
        independent = outcome(HiddenWorld(state.damage, state.gain), "sensor_correction")
        assert original[:2] == correction[:2]
        assert correction[0] == pytest.approx(independent["clean_displacement_mm"])
        assert correction[1] == pytest.approx(independent["clean_frequency_hz"])
        assert correction[2] == correction[1]


def test_structural_action_changes_response_at_fixed_load_and_preserves_gain():
    setup, model = Setup(), Model("nominal")
    for state in STATES:
        repaired = apply_action(state, model, "structural_intervention")
        before = response(state, model, setup)
        after = response(repaired, model, setup)
        assert after[3] == before[3]
        if state.damage > 0:
            assert after[0] < before[0]
        else:
            assert before == after


def test_two_plausible_models_disagree_after_efficacy_change():
    panel = FIXTURES["structural"][1]
    result = plan(panel, (DEFAULT_MODELS[0], Model("Alternate", repair_efficacy=.20)))
    assert result["model_preferences"] == {"Nominal": "structural_intervention", "Alternate": "defer"}
    assert result["model_disagreement"] and result["decision"] == "defer"
    assert result["requested_evidence"]


def test_exact_joint_posterior_loss_and_decision():
    panel = FIXTURES["structural"][1]
    result = plan(panel)
    distributions = result["trace"][-1]["joint_posterior"]
    assert sum(sum(weights) for weights in distributions) == pytest.approx(1)
    # Recompute normalized Gaussian weights without the production log-sum function.
    posterior = []
    for model in DEFAULT_MODELS:
        for state, weight in zip(STATES, result["state_prior"]):
            for observation in panel:
                expected = observation_means(state, model, Setup())[observation.signal]
                sigma = SIGNALS[observation.signal][3]
                weight *= np.exp(-.5*((observation.value-expected)/sigma)**2)/sigma
            posterior.append(weight)
    posterior = np.asarray(posterior)/sum(posterior)
    assert posterior == pytest.approx(np.ravel(distributions))
    for action in ACTIONS:
        expected_loss = [
            loss(response(apply_action(state, model, action), model, Setup()), action, DEFAULT_SETTINGS)
            for model in DEFAULT_MODELS for state in STATES
        ]
        assert posterior @ expected_loss == pytest.approx(result["alternatives"][action]["expected_loss"])
    eligible = [a for a in ACTIONS if result["alternatives"][a]["eligible"]]
    assert result["decision"] == min(eligible, key=lambda a: result["alternatives"][a]["expected_loss"])


def test_excludes_unreliable_and_requires_predicted_fit():
    panel = (Evidence("gain_check", 1.1, "unreliable"), Evidence("frequency", None, "missing"))
    result = plan(panel)
    assert not result["trace"] and not result["accepted_evidence_ids"]
    assert result["decision"] == "defer"
    assert not plan((Evidence("frequency", 20.),))["predictive_fit"]["passed"]
    with pytest.raises(ValueError, match="duplicate"):
        plan((Evidence("frequency", 4.), Evidence("frequency", 4.)))
    with pytest.raises(ValueError, match="invalid measurement value"):
        plan((Evidence("frequency", float("nan")),))


@pytest.mark.parametrize("case", CASES)
def test_independent_evaluator_and_negative_controls(case):
    row = evaluate(case, "development", 354000)
    actual = row["actual"]
    before = actual["defer"]
    assert actual["sensor_correction"]["clean_displacement_mm"] == before["clean_displacement_mm"]
    assert actual["sensor_correction"]["clean_frequency_hz"] == before["clean_frequency_hz"]
    assert actual["placebo"] == before
    assert actual["weaken"]["clean_displacement_mm"] > before["clean_displacement_mm"]
    assert row["controls"] == {"placebo": False, "weaken": False}
    assert row["decisions"]["guarded_bayes"] == plan(sample(case, "development", 354000)[1])["decision"]
    assert row == evaluate(case, "development", 354000)


def test_evaluator_exposes_unidentifiable_misleading_evidence():
    first, panel = sample("healthy_sensor_fault", "development", 354003)
    second, misleading = sample("misleading_diagnosis", "development", 354003)
    assert first.core != second.core
    assert panel == misleading
    assert evaluate("misleading_diagnosis", "development", 354003)["scores"]["sensor_correction"]["inappropriate"]


def test_hidden_repair_efficacy_requires_external_evidence():
    nominal, panel = sample("damage_only", "development", 354004)
    weak, same = sample("ineffective_repair", "development", 354004)
    assert panel == same
    assert outcome(weak, "structural_intervention") != outcome(nominal, "structural_intervention")
    row = evaluate("ineffective_repair", "development", 354004)
    assert row["scores"]["structural_intervention"]["inappropriate"]
