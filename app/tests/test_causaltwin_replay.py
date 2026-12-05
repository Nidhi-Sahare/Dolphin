import gzip
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import causaltwin_replay as replay
from causaltwin_boundary import commitment
from export_transfer_replay_fixtures import export
from test_causaltwin_server import server

CASES = {"consistent": "benign_target", "conflict": "hidden_bench_bias", "unresolved": "imprecise_target"}
ROUNDING_TOLERANCE = 1e-12


def inputs(scenario, stage):
    return dict(scenario=scenario, stage=stage)


def post(server, payload):
    request = Request(server + "/api/transfer-replay", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def test_export_contains_only_observable_fixture_fields():
    exported = json.loads(json.dumps(export()))
    expected = json.loads(json.dumps(replay.PANELS))
    for panels in (exported, expected):
        for panel in panels.values():
            observations = [replay.Acquisition(**row) for row in panel["primary"]]
            observations.extend(replay.observation(row) for row in panel["replies"].values() if row is not None)
            by_acquisition = {row.acquisition: row for row in observations}
            for receipt in panel["receipts"]:
                assert receipt.pop("digest") == commitment(by_acquisition[receipt["acquisition"]], receipt["captured_at"])

    # Across numerical backends, only these observable floating-point fields may round differently.
    for panel in expected.values():
        primary_reference = next(row for row in panel["primary"] if row["channel"] == "reference")
        for row, field in ((primary_reference, "value"), (panel["replies"]["audit_reference"][1], "value"),
                           (panel["replies"]["target_pilot"][1], "before_mm"),
                           (panel["replies"]["target_pilot"][1], "after_mm")):
            row[field] = pytest.approx(row[field], abs=ROUNDING_TOLERANCE, rel=0)
    assert exported == expected
    assert all(set(panel) == {"label", "primary", "instruments", "offers", "replies", "calibration",
                               "receipts", "now", "max_age", "revoked", "blocked", "withdrawn"}
               for panel in replay.PANELS.values())


@pytest.mark.parametrize("scenario", CASES)
def test_initial_stage_does_not_offer_collect_or_expose_pilot(scenario, monkeypatch):
    run = replay.acquire_transfer
    observed = []

    def inspect(primary, instruments, **context):
        observed.append(context)
        assert all(item.source != "pilot-trolley" for item in instruments)
        return run(primary, instruments, **context)

    monkeypatch.setattr(replay, "acquire_transfer", inspect)
    result = replay.calculate_replay(inputs(scenario, "initial"))
    assert result["initial"]["decision"] == "structural_intervention"
    assert result["initial"]["independent_channels"] == ["audit_gain", "audit_reference"]
    assert result["decision"]["action"] == "defer"
    assert result["target"] == dict(offered=False, observation=None, provenance=None)
    assert result["transfer"]["purchases"] == []
    assert "pilot-capture" not in json.dumps(result)
    assert len(observed) == 1
    assert all(offer.key != "target_pilot" for offer in observed[0]["offers"])
    assert all(row.acquisition != "pilot-capture" for row in observed[0]["snapshot"].receipts)


@pytest.mark.parametrize("scenario", CASES)
def test_target_stage_matches_archived_planner_trace(scenario):
    archive = Path(__file__).with_name("transfer_validation_results") / "held_out.jsonl.gz"
    with gzip.open(archive, "rt") as handle:
        rows = map(json.loads, handle)
        original = next(row for row in rows if row["case"] == CASES[scenario] and row["seed"] == 406000)
    before = replay.calculate_replay(inputs(scenario, "initial"))
    after = replay.calculate_replay(inputs(scenario, "target"))
    assert before["initial"] == after["initial"]
    assert after["initial"]["decision"] == original["decisions"]["boundary"]
    assert after["decision"]["action"] == original["decisions"]["transfer"]
    assert after["decision"]["acquisition_cost"] == original["acquisition_cost"]["transfer"]
    archived = original["transfer"]
    for check in archived["compatibility"]:
        for field in ("before", "reduction"):
            check[field] = pytest.approx(check[field], abs=ROUNDING_TOLERANCE, rel=0)
    if "predicted_repair_loss" in archived:
        archived["predicted_repair_loss"] = pytest.approx(archived["predicted_repair_loss"],
                                                        abs=ROUNDING_TOLERANCE, rel=0)
    assert after["transfer"] == archived
    if scenario == "consistent":
        assert after["decision"]["outcome"] == "Repair"
        assert after["decision"]["conflict"] == "none"
    else:
        assert after["decision"]["outcome"] == "Defer"
        assert after["decision"]["reason"] == archived["reasons"][0]
        assert after["decision"]["conflict"] == ("bench-vs-target" if scenario == "conflict" else "none")
    observation = after["target"]["observation"]
    assert observation == {key: value for key, value in after["transfer"]["evidence"][0].items()
                           if key != "dependencies"}
    assert after["target"]["provenance"]["receipts"][0]["acquisition"] == observation["acquisition"]


def test_corrupted_pilot_is_collected_but_rejected_by_receipt(monkeypatch):
    panel = replay.PANELS["consistent"]
    kind, raw = panel["replies"]["target_pilot"]
    monkeypatch.setitem(panel["replies"], "target_pilot", (kind, {**raw, "before_mm": raw["before_mm"] + .02}))
    record = replay.calculate_replay(inputs("consistent", "target"))
    assert record["target"]["observation"]["before_mm"] != raw["before_mm"]
    assert record["decision"]["action"] == "defer"
    assert record["transfer"]["evidence"] == []
    assert record["transfer"]["reasons"] == ["receipt does not bind this observation"]


def test_http_round_trip_reset_and_repeat(server):
    with urlopen(server + "/api/transfer-scenarios", timeout=5) as response:
        assert json.load(response) == replay.scenarios()
    initial = post(server, inputs("consistent", "initial"))
    final = post(server, inputs("consistent", "target"))
    assert final == post(server, final["inputs"])
    assert initial == post(server, initial["inputs"])
    assert initial["decision"]["action"] == "defer"
    assert final["decision"]["action"] == "structural_intervention"


@pytest.mark.parametrize("payload", [
    {}, {"scenario": "missing", "stage": "target"}, {"scenario": "consistent", "stage": "final"},
    {"scenario": "consistent", "stage": "target", "target": {"before_mm": 1}},
    {"scenario": ["consistent"], "stage": "initial"},
])
def test_http_rejects_client_evidence_and_invalid_controls(server, payload):
    with pytest.raises(HTTPError) as error:
        post(server, payload)
    assert error.value.code == 400
    error.value.close()


def test_server_replay_path_runs_without_evaluator_imports():
    script = """
import sys

class BlockEvaluator:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith("causaltwin") and fullname.endswith("evaluation"):
            raise ImportError(fullname)

sys.meta_path.insert(0, BlockEvaluator())
from causaltwin_server import calculate_replay
report = calculate_replay(dict(scenario="consistent", stage="target"))
assert report["transfer"]["status"] == "supported_under_protocol"
"""
    subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).parents[1], check=True, timeout=10)
