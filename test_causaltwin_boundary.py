from dataclasses import replace

import pytest

from causaltwin_boundary import acquire_with_boundary, commitment
from causaltwin_boundary_evaluation import OFFERS, make_case, mechanics, trial
from causaltwin_independent import BenchProtocol

SEED = 395000


def run(case, **overrides):
    _, _, primary, instruments, replies, blocked, _, snapshot = make_case(case, "development", SEED)
    options = dict(snapshot=snapshot, offers=OFFERS, collect=lambda offer: replies[offer.key],
                   episode="episode", compromised=blocked, protocol=BenchProtocol(("bench_A","bench_B")))
    options.update(overrides)
    return acquire_with_boundary(primary, instruments, **options)


@pytest.mark.parametrize(("case","reason"),[
    ("enrollment_mismatch","instrument enrollment disagrees with calibration anchor"),
    ("payload_mismatch","acquisition receipt does not bind this observation"),
    ("stale_calibration","calibration expired or trusted clock unavailable"),
    ("stale_capture","capture outside trusted freshness window"),
    ("revoked_authority","revoked or compromised trust path"),
    ("missing_anchor","missing or conflicting calibration anchor"),
    ("conflicting_anchors","missing or conflicting calibration anchor"),
    ("missing_receipt","missing or conflicting acquisition receipt"),
    ("shared_calibration","revoked or compromised trust path"),
])
def test_observable_anchor_failures(case,reason):
    report = run(case)
    assert report["decision"] == "defer"
    assert reason in {item["reason"] for item in report["trust_rejections"]}


def test_known_path_failure_skips_purchase():
    assert run("stale_calibration")["acquisition_cost"] == 0
    assert run("payload_mismatch")["acquisition_cost"] == pytest.approx(.16)


def test_duplicate_and_shared_authority_do_not_supply_independence():
    duplicate = run("duplicate")
    assert duplicate["decision"] == "defer"
    assert any(x["reason"] == "conflicting or relabeled acquisition" for x in duplicate["evidence"])
    shared = run("shared_authority")
    assert len(shared["independent_channels"]) == 1
    assert shared["decision"] == "defer" and shared["discarded"]


def test_combined_visible_failures_and_bench_transfer_check():
    report = run("combined_visible")
    assert report["decision"] == "defer"
    assert {x["reason"] for x in report["trust_rejections"]} == {
        "revoked or compromised trust path","calibration expired or trusted clock unavailable"}
    outside = run("outside_domain")
    assert outside["qualification"] is None and outside["decision"] == "defer"
    assert any("transfer domain" in row["reason"] for row in outside["bench_errors"])


def test_receipt_binds_acquisition_and_time_but_allows_retransmission_label():
    _, _, _, _, replies, _, _, _ = make_case("independent_gain","development",SEED)
    sample = replies["audit_reference"]
    assert commitment(sample,99) == commitment(replace(sample,record="next-copy"),99)
    assert commitment(sample,99) != commitment(replace(sample,episode="other"),99)
    assert commitment(sample,99) != commitment(replace(sample,acquisition="other"),99)
    assert commitment(sample,99) != commitment(sample,98)


def test_missing_clock_and_mismatched_receipt_authority_fail_closed():
    *_, snapshot = make_case("independent_gain","development",SEED)
    assert run("independent_gain",snapshot=replace(snapshot,now=None))["decision"] == "defer"
    records = tuple(replace(r,authority="other") for r in snapshot.receipts)
    report = run("independent_gain",snapshot=replace(snapshot,receipts=records))
    assert report["decision"] == "defer"
    assert report["trust_rejections"][0]["reason"] == "receipt authority differs from calibration anchor"


def test_same_trusted_prefix_can_support_wrong_action():
    positive = make_case("independent_gain","development",SEED)
    wrong = make_case("aligned_authority","development",SEED)
    assert positive[0] != wrong[0] and positive[2:4] == wrong[2:4]
    for key in ("audit_reference","audit_gain"):
        assert positive[4][key] == wrong[4][key]
    left = run("independent_gain")
    right = run("aligned_authority")
    assert left == right and left["decision"] == "sensor_correction"
    assert trial("aligned_authority","development",SEED)["scores"]["sensor_correction"]["inappropriate"]


def test_hidden_bench_bias_and_cubic_response_share_repair_observations():
    positive = run("independent_repair")
    for case in ("hidden_bench_bias","combined_hidden","cubic_load_path"):
        result = run(case)
        assert result == positive
        assert result["decision"] == "structural_intervention"
        assert trial(case,"development",SEED)["scores"]["structural_intervention"]["inappropriate"]


def test_modal_and_cubic_families_change_counterfactual_response():
    world,*_ = make_case("independent_repair","development",SEED)
    chain = mechanics(world,"defer","chain")
    cubic = mechanics(world,"defer","cubic")
    assert chain["displacement"] == pytest.approx(cubic["displacement"])
    assert mechanics(world,"structural_intervention","cubic")["displacement"] == cubic["displacement"]
    assert mechanics(world,"structural_intervention","chain")["displacement"] < chain["displacement"]
    assert mechanics(world,"defer","beam")["frequency"] != chain["frequency"]
