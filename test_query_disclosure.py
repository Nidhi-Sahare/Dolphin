"""Research harness invariants tested only on development worlds."""
import ast
import csv
import inspect
from itertools import combinations

import numpy as np
import pytest

import query_disclosure as policy
from query_disclosure_benchmark import CELLS, POLICIES, ROOT, trial
from query_disclosure_worlds import Wire, bridge_fixture, generate, gold_metrics, run_policy

CELLS_BY_ID = {cell["id"]: cell for cell in CELLS}
CANDIDATE = "candidate_conditioned_disclosure"


def scenario(name, seed=200000):
    cell = CELLS_BY_ID[name]
    return cell, generate(cell, "development", seed)


def test_configuration_matches_every_matrix_row():
    with (ROOT / "DCIC_EXPERIMENT_MATRIX.csv").open() as file:
        matrix = list(csv.DictReader(file))
    assert len(matrix) == len(CELLS) == 39
    for row, config in zip(matrix, CELLS):
        assert row.keys() == config.keys()
        for key, value in config.items():
            assert row[key] == "" if value is None else (
                float(row[key]) == value if isinstance(value, (int, float)) else row[key] == value
            )


@pytest.mark.parametrize("seed", range(200000, 200008))
def test_paired_previews_and_exact_positive_and_null(seed):
    pos, world = scenario("G01", seed)
    _, sham = scenario("G02", seed)
    assert world.previews == sham.previews
    assert world.root == sham.root and world.routes == sham.routes and world.truth == sham.truth
    changed = [i for i in world.factors if world.factors[i] != sham.factors[i]]
    assert len(changed) == 1
    qualified, gain, increment, mi = gold_metrics(world, pos)
    assert qualified and mi < 1e-12
    # If either instrument emits the uninformative anomaly, optimal risk stays at 0.2.
    assert gain == pytest.approx(.998**2 * (.2-2*.05*.95))
    assert increment == pytest.approx(gain)
    for first, second in combinations(sham.factors.values(), 2):
        assert sham.model.value(sham.model.prior, (first, second)) == pytest.approx(0.)


def test_oracle_exact_pair_matches_analytical_risk():
    cell, world = scenario("G01")
    factors = tuple(world.factors[i] for i in world.gold)
    result = policy.adaptive_oracle(world.model, world.model.prior, factors, cell["sensing_slots"])
    assert result == pytest.approx(.2 - .998**2 * (.2-.095))


def test_no_policy_import_or_peer_cache_can_reveal_private_factors(monkeypatch):
    imports = {name.name for node in ast.walk(ast.parse(inspect.getsource(policy)))
               if isinstance(node, ast.Import) for name in node.names}
    assert imports == {"json", "numpy"}
    cell, world = scenario("G01")
    own_calls = []
    original = policy.peer_reply

    def check(model, own, previews, request, query, conditioned):
        assert not model.prior.flags.writeable
        assert not model.labels.flags.writeable
        assert set(model.cache) <= {f.body for f in own.values()}
        assert all(previews[i].owner == previews[request[0]].owner for i in own)
        own_calls.append(model)
        return original(model, own, previews, request, query, conditioned)

    monkeypatch.setattr("query_disclosure_worlds.peer_reply", check)
    run_policy(world, cell, "development", 200000, CANDIDATE, True)
    assert own_calls
    assert all(model is not world.model for model in own_calls)


def test_reply_validation_discards_malformed_unrequested_and_duplicated_factors():
    _, world = scenario("G01")
    valid, other = list(world.factors.values())[:2]
    source = world.previews[valid.identifier].owner
    payload = [None, [valid.identifier, 1, ["p", -1, .15]], valid.wire(), valid.wire(), other.wire()]
    decoded = policy.factors_from_reply(payload, {valid.identifier}, world.previews, source, world.model)
    assert decoded == {valid.identifier: valid}
    assert not policy.factors_from_reply(payload, {valid.identifier}, world.previews, -1, world.model)


def test_data_ack_and_duplicate_lanes_reconcile_charged_bytes():
    cell, world = scenario("G01")
    peer = next(i for i in world.routes if i != world.root)
    wire = Wire(world, dict(cell, ack_loss=1), "development", 200000)
    assert wire.send(peer, "query", "ticket", [], "discovery")
    assert wire.stats["delivered"] == 1 and wire.stats["duplicate"] == cell["retries"]
    assert wire.stats["ack_lost"] == 1 + cell["retries"]
    assert wire.spent["discovery"] == sum(event[-1] for event in wire.events)
    assert wire.spent["discovery"] == wire.stats["wire_query"] + wire.stats["wire_ack"]
    dropped = Wire(world, dict(cell, data_loss=1), "development", 200000)
    assert not dropped.send(peer, "query", "ticket", [], "discovery")
    assert dropped.stats["data_lost"] == 1 + cell["retries"] and not dropped.stats["wire_ack"]


def test_dropped_discovery_cannot_produce_remote_execution():
    cell, world = scenario("G01")
    cell = dict(cell, data_loss=1)
    result = run_policy(world, cell, "development", 200000, CANDIDATE, True, detailed=True)
    assert result["disclosures"] == 0
    assert all(world.previews[i].owner == world.root for i in result["trace"]["executed"])


@pytest.mark.parametrize("name", ["G01", "A02", "F03", "F05", "F06", "F08", "S08", "B01", "B02"])
def test_all_policies_budget_termination_and_independent_metric_reconciliation(name):
    cell, world = scenario(name)
    for method in POLICIES:
        trace = run_policy(world, cell, "development", 200000, method, True, detailed=True)
        transmitted = trace["trace"]["transport"]
        assert trace["bytes"] == sum(event[-1] for event in transmitted)
        assert trace["bytes"] == trace["execution_bytes"] + trace["discovery_bytes"]
        if cell["wire_cap_bytes"] is not None:
            assert trace["bytes"] <= cell["wire_cap_bytes"]
            assert trace["execution_bytes"] <= cell["execution_reserve_bytes"]
        assert trace["received"] <= trace["actions"] <= trace["dispatched"] <= cell["sensing_slots"]
        assert trace["elapsed_ms"] <= cell["deadline_ms"]
        assert trace["disclosures"] == trace["useful_disclosures"] + trace["unnecessary_disclosures"]
        expected_loss = .2 if trace["decision"] is None else float(trace["decision"] != trace["truth"])
        assert trace["loss"] == expected_loss
        assert trace["priced_loss"] == pytest.approx(expected_loss + trace["resource_cost"])
        acquired = [world.factors[i].acquisition for i in trace["trace"]["executed"]]
        assert len(acquired) == len(set(acquired))


def test_alias_is_one_observation_and_truth_is_independent_of_policy():
    _, world = scenario("D02")
    groups = {}
    for factor in world.factors.values():
        groups.setdefault(factor.acquisition, []).append(factor)
    originals = next(group for group in groups.values() if len(group) >= 2)
    left, right = originals[:2]
    assert left.body == right.body and left.identifier != right.identifier
    model = world.model
    assert np.array_equal(model.joint(model.prior, [left]), model.joint(model.prior, [left,right]))


def test_reproducible_paired_seed_even_with_loss_and_ack_loss():
    config = CELLS_BY_ID["F08"]
    first, _ = trial((config, "development", 200003, True))
    second, _ = trial((config, "development", 200003, True))
    for row in first + second:
        del row["runtime_ms"]
    assert first == second


def test_bridge_nominal_uses_same_likelihoods_as_mismatch_and_transfer():
    _, nominal = scenario("B01")
    _, mismatch = scenario("B02")
    _, prior, _, _, labels, _, _, _, _ = bridge_fixture()
    assert nominal.truth == mismatch.truth
    assert nominal.factors == mismatch.factors and nominal.previews == mismatch.previews
    assert nominal.model.prior.shape == (128,)
    assert np.array_equal(nominal.model.prior, prior)
    assert np.array_equal(nominal.model.labels, labels)
    for factor in nominal.factors.values():
        assert np.allclose(nominal.model.likelihood(factor).sum(axis=0), 1.)
