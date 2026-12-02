from dataclasses import replace

import pytest

from causaltwin import Evidence, Setup
from causaltwin_trust import (
    BenchObservation, BenchRule, RangeClaim, Reading, Source, lineage_registry, plan_trusted,
)
from causaltwin_trust_evaluation import catalog, instantiate, trial


def test_transitive_lineage_and_metadata_fail_closed():
    sources = (Source("root"), Source("left",parents=("root",)),
               Source("right",parents=("left",)))
    _, paths = lineage_registry(sources)
    assert paths["right"] == {"root","left","right"}
    with pytest.raises(ValueError,match="cycle or missing"):
        lineage_registry((Source("cycle",parents=("cycle",)),))
    with pytest.raises(ValueError,match="cycle or missing"):
        lineage_registry((Source("lost",parents=("missing",)),))


def test_copied_and_mutated_acquisitions_are_not_independent():
    sources = catalog("nominal")
    r = Reading("first","same","gain_check","case",Evidence("gain_check",1.15))
    duplicate = replace(r, record="second")
    result = plan_trusted((r,duplicate),sources,episode="case")
    assert sum(row["admitted"] for row in result["provenance"]) == 1
    assert result["provenance"][1]["reason"] == "duplicate acquisition"
    disguised = replace(duplicate,source="extra-gain",evidence=Evidence("audit_gain",1.15))
    result = plan_trusted((r,disguised),sources,episode="case")
    assert all(row["reason"] == "conflicting or relabeled acquisition" for row in result["provenance"])


def test_shared_dependency_omits_audit_despite_enrollment():
    sources = (Source("feed"),Source("branch",parents=("feed",)),
               Source("p",("gain_check",),("feed",)),Source("a",("audit_gain",),("branch",),"reference"))
    p = Reading("p1","one","p","case",Evidence("gain_check",1.15))
    a = Reading("a1","two","a","case",Evidence("audit_gain",1.15))
    result = plan_trusted((p,a),sources,episode="case")
    assert result["provenance"][1]["reason"] == "reference shares a dependency with primary evidence"
    assert result["decision"] == "defer"


def test_unknown_or_cross_episode_source_is_not_used():
    unknown = Source("root",assurance="unknown")
    src = Source("a",("audit_gain",),("root",),"reference")
    r = Reading("one","one","a","case",Evidence("audit_gain",1.15))
    same = plan_trusted((r,),(unknown,src),episode="case")
    assert same["provenance"][0]["reason"] == "unknown source or dependency assurance"
    other = plan_trusted((r,),(unknown,src),episode="next")
    assert other["provenance"][0]["reason"] == "missing acquisition metadata or mismatched episode"


def test_bench_domain_and_unsupported_claim():
    _, _, readings, sources, _, response, rule, _ = instantiate("calibrated_strong","development",375000)
    readings.append(response["audit_reference"])
    claim = RangeClaim(.99,1.,"vendor","assumed")
    common = dict(episode="trial",rules=(rule,),claims=(claim,))
    estimate = plan_trusted(readings,sources,bench=(response["bench"],),**common)
    assert estimate["decision"] == "structural_intervention"
    expected = estimate["qualification"]["estimated_interval"]
    assert expected["low"] == pytest.approx(response["bench"].observed-.11)
    assert estimate["qualification"]["unverified_claims"][0]["low"] == .99

    for bench, kwargs in (
        ((),{}),
        ((replace(response["bench"],load=1250.),),{}),
        ((replace(response["bench"],asset="wrong-asset"),),{}),
        ((replace(response["bench"],method="unsupported"),),{}),
        ((replace(response["bench"],action="other-spring"),),{}),
        ((response["bench"],),{"epoch":6}),
        ((response["bench"],),{"setup":Setup(load=1200.)}),
        ((response["bench"],replace(response["bench"],observed=.20)),{}),
    ):
        result = plan_trusted(readings,sources,bench=bench,**kwargs,**common)
        assert result["qualification"]["estimated_interval"] is None
        assert result["decision"] == "defer"


@pytest.mark.parametrize("case,action,cost",[
    ("independent_gain","sensor_correction",.14),
    ("calibrated_strong","structural_intervention",.51),
    ("healthy","defer",0.),
    ("duplicated","defer",0.),
    ("coherent_misleading","defer",.14),
    ("outside_domain","defer",.51),
    ("combined_failures","defer",.14),
    ("fragile_primary","sensor_correction",.30),
])
def test_normal_adversarial_acquisition_and_cost(case,action,cost):
    row = trial(case,"development",375000)
    assert row["decisions"]["robust"] == action
    assert row["acquisition_cost"]["robust"] == pytest.approx(cost)
    assert row == trial(case,"development",375000)


def test_robust_choice_can_defer_on_sampled_efficacy_disagreement():
    _, _, readings, sources, _, observations, rule, claims = instantiate("calibrated_strong","development",375000)
    readings.append(observations["audit_reference"])
    sample = replace(observations["bench"],observed=.55)
    broad = replace(rule,transfer_allowance=.48)
    common = dict(episode="trial",bench=(sample,),rules=(broad,),claims=claims)
    assert plan_trusted(readings,sources,robust=False,**common)["decision"] == "structural_intervention"
    assert plan_trusted(readings,sources,robust=True,**common)["decision"] == "defer"


def test_compromise_limits_are_preserved_instead_of_removed():
    aligned = trial("aligned_reference_compromise","development",375000)
    assert aligned["scores"][aligned["decisions"]["robust"]]["inappropriate"]
    bench = trial("compromised_bench","development",375000)
    assert not bench["qualification_coverage"]
    assert bench["scores"][bench["decisions"]["robust"]]["inappropriate"]
