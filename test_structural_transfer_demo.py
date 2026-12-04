import json
import sqlite3

import pytest

from causaltwin_boundary import commitment
from causaltwin_replay import calculate_replay, observation, replay_panel
from structural_evidence_store import StructuralEvidenceStore, TARGET, encode
from structural_transfer_demo import correct_displacement, reassess, register


@pytest.fixture
def store(tmp_path):
    return StructuralEvidenceStore(tmp_path / "structural.sqlite", create=True)


def test_correction_preserves_history_and_only_enqueues_target_cases_in_scope(store):
    assert register(store, "bridge-a", "episode-a") == "published"
    assert register(store, "bridge-b", "episode-b") == "published"
    assert register(store, "withheld", "episode-a", "initial") == "published"
    original = store.history("bridge-a")["decisions"][0]
    assert original["trace"]["status"] == "published"
    assert original["trace"]["outcome"] == "Repair"
    assert original["trace"]["parent_decision_id"] is None
    with sqlite3.connect(store.path) as db:
        original_bytes = encode(db.execute("SELECT * FROM decisions WHERE id = ?", (original["id"],)).fetchone())
    unrelated = store.history("bridge-b")
    withheld = store.history("withheld")
    assert {key: value for key, value in original["result"].items() if key != "model_ranges"} == json.loads(json.dumps(
        calculate_replay({"scenario": "consistent", "stage": "target"})
    ))
    assert original["result"]["decision"]["action"] == "structural_intervention"
    assert original["inputs"]["panel"]["replies"]["target_pilot"]
    assert original["result"]["target"]["provenance"]["receipts"]
    assert original["result"]["transfer"]["evidence"][0]["dependencies"]
    assert not withheld["decisions"][0]["result"]["target"]["offered"]
    assert "pilot-capture" not in json.dumps(withheld)
    assert "pilot-trolley" not in json.dumps(withheld)
    with pytest.raises(ValueError, match="already revealed"):
        correct_displacement(store, "withheld", .88, "Correct the synthetic pilot")

    assert correct_displacement(store, "bridge-a", .88, "Correct the synthetic pilot") == 2
    pending = store.history("bridge-a")
    assert pending["status"] == "pending_reassessment"
    assert pending["decisions"] == [original]
    queued = pending["pending_decision"]
    assert queued["status"] == "pending"
    assert queued["parent_decision_id"] == original["id"]
    assert queued["outcome"] is None
    [queued_pilot] = [row for row in queued["evidence"] if "after_mm" in row["values"]]
    assert queued_pilot["values"]["after_mm"] == .88
    assert store.history("bridge-b") == unrelated
    assert store.history("withheld") == withheld
    assert reassess(StructuralEvidenceStore(store.path), "bridge-a") == "published"
    completed = store.history("bridge-a")
    before, after = completed["decisions"]
    assert before == original
    with sqlite3.connect(store.path) as db:
        assert encode(db.execute("SELECT * FROM decisions WHERE id = ?", (original["id"],)).fetchone()) == original_bytes
    assert after["predecessor"] == before["id"]
    assert completed["status"] == "current"
    assert completed["pending_decision"] is None
    assert completed["pending_records"] == [queued]
    trace = after["trace"]
    assert trace["decision_id"] == after["id"]
    assert trace["parent_decision_id"] == original["id"]
    assert trace["status"] == "final"
    assert trace["outcome"] == "Defer"
    assert trace["reason"] == after["result"]["transfer"]["reasons"][0]
    assert trace["conflict"] == "sensor-vs-structural"
    assert trace["assumptions"]["fixed_causal_model"] is True
    assert trace["assumptions"]["full_dose_safety_established"] is False
    [pilot] = [row for row in trace["evidence"] if "after_mm" in row["values"]]
    assert pilot["values"]["after_mm"] == .88
    assert pilot["uncertainty"]["displacement_error"] == .004
    assert pilot["source"] == after["result"]["target"]["observation"]["source"]
    assert pilot["timestamp"] == after["result"]["target"]["provenance"]["receipts"][0]["captured_at"]
    assert after["result"]["decision"]["action"] == "defer"
    assert after["result"]["transfer"]["reasons"]
    assert after["explanation"]["action_changed"] is True
    assert after["explanation"]["transfer_reasons"] == after["result"]["transfer"]["reasons"]
    [change] = after["explanation"]["evidence_changes"]
    assert change["slot"] == TARGET
    assert change["previous_id"] != change["id"]
    assert change["reason"] == "Correct the synthetic pilot"
    assert after["result"]["target"]["observation"]["after_mm"] == .88
    assert store.history("bridge-b") == unrelated
    assert store.history("withheld") == withheld


@pytest.mark.parametrize("statement", [
    "UPDATE decisions SET explanation = '{}'",
    "DELETE FROM decisions",
    "INSERT OR REPLACE INTO decisions SELECT * FROM decisions",
])
def test_decision_rows_are_append_only(store, statement):
    register(store, "bay", "episode")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with store._connect(write=True) as db:
            db.execute(statement)


def test_read_list_and_select_perform_no_planning_or_writes(store, monkeypatch):
    register(store, "bay", "episode")
    correct_displacement(store, "bay", .88, "Revised displacement")
    before = store.path.read_bytes()
    history = store.history("bay")
    [original] = history["decisions"]
    connect = StructuralEvidenceStore._connect

    def read_only(self, **options):
        assert not options.get("write"), "history opened a write connection"
        return connect(self, **options)

    def unexpected_plan(*args):
        pytest.fail("history invoked the planner")

    monkeypatch.setattr(StructuralEvidenceStore, "_connect", read_only)
    monkeypatch.setattr("structural_transfer_demo.replay_panel", unexpected_plan)
    reader = StructuralEvidenceStore(store.path)
    assert reader.history("bay") == history
    assert reader.list_decisions("bay") == [original]
    assert reader.select_decision("bay", original["id"]) == original
    assert reader.select_decision("bay", -1) is None
    assert store.path.read_bytes() == before


def test_retry_is_idempotent_and_records_same_action_successor(store):
    register(store, "bridge", "episode")
    assert correct_displacement(store, "bridge", .807, "Small synthetic correction") == 2
    assert correct_displacement(store, "bridge", .807, "Retry correction") == 2
    assert reassess(store, "bridge") == "published"
    assert reassess(store, "bridge") == "no_pending_job"
    history = store.history("bridge")
    assert len(history["decisions"]) == 2
    explanation = history["decisions"][1]["explanation"]
    assert explanation["action"] == "structural_intervention"
    assert explanation["action_changed"] is False
    assert explanation["transfer_status"] == "supported_under_protocol"


@pytest.mark.parametrize(("corrected", "outcome"), [
    (.8075, "Recommendation unchanged"),
    (.88, "Defer"),
])
def test_corrected_value_and_uncertainty_reach_the_planner(store, corrected, outcome):
    assert register(store, "bay", "episode") == "published"
    assert store.history("bay")["decisions"][0]["result"]["decision"]["outcome"] == "Repair"

    correct_displacement(store, "bay", corrected, "Revised displacement", uncertainty=.0035)
    assert reassess(store, "bay") == "published"

    result = store.history("bay")["decisions"][-1]["result"]
    assert result["target"]["observation"]["after_mm"] == corrected
    assert result["target"]["observation"]["displacement_error"] == .0035
    assert result["decision"]["outcome"] == outcome
    if outcome == "Defer":
        assert result["decision"]["reason"] == result["transfer"]["reasons"][0]


@pytest.mark.parametrize(("value", "uncertainty", "reason"), [
    (None, .004, "pilot after displacement is missing"),
    ("unreadable", .004, "pilot after displacement must be a finite number"),
    (True, .004, "pilot after displacement must be a finite number"),
    (float("inf"), .004, "pilot after displacement must be a finite number"),
    (-.1, .004, "pilot after displacement must be nonnegative"),
    (101, .004, "pilot response or uncertainty outside the supported input range"),
    (.81, None, "pilot displacement uncertainty is missing"),
    (.81, -1, "pilot displacement uncertainty must be nonnegative"),
    (.81, 1, "pilot response or uncertainty outside the supported input range"),
])
def test_invalid_corrections_publish_cannot_assess(store, value, uncertainty, reason):
    register(store, "bay", "episode")
    correct_displacement(store, "bay", value, "Revised reading", uncertainty=uncertainty)
    assert reassess(store, "bay") == "published"
    decision = store.history("bay")["decisions"][-1]["result"]["decision"]
    assert decision["outcome"] == "Cannot assess"
    assert decision["action"] == "defer"
    assert decision["reason"] == reason
    assert not decision["eligible"]["structural_intervention"]


def test_missing_or_out_of_model_target_evidence_cannot_be_assessed(store):
    register(store, "bay", "episode")
    inputs = store.history("bay")["decisions"][0]["inputs"]
    panel, request, config = (inputs[key] for key in ("panel", "request", "configuration"))
    pilot = panel["replies"]["target_pilot"]
    panel["replies"]["target_pilot"] = None
    decision = replay_panel(panel, request, config)["decision"]
    assert decision["outcome"] == "Cannot assess"
    assert decision["reason"] == "required observation unavailable or wrong type"

    panel["replies"]["target_pilot"] = pilot
    pilot[1]["fraction"] = .5
    receipt = next(row for row in panel["receipts"] if row["acquisition"] == pilot[1]["acquisition"])
    receipt["digest"] = commitment(observation(pilot), receipt["captured_at"])
    decision = replay_panel(panel, request, config)["decision"]
    assert decision["outcome"] == "Cannot assess"
    assert decision["reason"] == "pilot action, asset, dose or operating domain differs"


def test_newer_revision_during_reassessment_prevents_stale_publication(store, monkeypatch):
    register(store, "bridge", "episode")
    first = store.history("bridge")["decisions"][0]
    correct_displacement(store, "bridge", .88, "First correction")

    def revise_after_snapshot(panel, request, configuration):
        assert panel["replies"]["target_pilot"][1]["after_mm"] == .88
        correct_displacement(StructuralEvidenceStore(store.path), "bridge", .807, "Newer correction")
        return replay_panel(panel, request, configuration)

    with monkeypatch.context() as scoped:
        scoped.setattr("structural_transfer_demo.replay_panel", revise_after_snapshot)
        assert reassess(store, "bridge") == "stale_snapshot"

    pending = store.history("bridge")
    assert pending["status"] == "pending_reassessment"
    assert pending["job"]["revision"] == 3
    assert pending["decisions"] == [first]
    assert reassess(store, "bridge") == "published"
    final = store.history("bridge")
    assert [decision["revision"] for decision in final["decisions"]] == [1, 3]
    assert final["decisions"][1]["result"]["target"]["observation"]["after_mm"] == .807


def test_planner_failure_leaves_prior_action_readable_and_job_retryable(store, monkeypatch):
    register(store, "bridge", "episode")
    original = store.history("bridge")["decisions"][0]
    correct_displacement(store, "bridge", .88, "Correct pilot displacement")

    def unavailable(*args):
        raise RuntimeError("solver temporarily unavailable")

    with monkeypatch.context() as scoped:
        scoped.setattr("structural_transfer_demo.replay_panel", unavailable)
        assert reassess(store, "bridge") == "planner_error"

    pending = store.history("bridge")
    assert pending["status"] == "pending_reassessment"
    assert pending["job"]["attempts"] == 1
    assert pending["job"]["last_error"] == "RuntimeError: solver temporarily unavailable"
    assert pending["decisions"] == [original]
    assert original["result"]["decision"]["action"] == "structural_intervention"
    assert reassess(StructuralEvidenceStore(store.path), "bridge") == "published"
    complete = store.history("bridge")
    assert complete["job"]["attempts"] == 2
    assert complete["job"]["last_error"] is None
    assert len(complete["decisions"]) == 2


def test_two_workers_on_same_snapshot_publish_at_most_one_successor(store, monkeypatch):
    register(store, "bridge", "episode")
    correct_displacement(store, "bridge", .88, "Correct pilot displacement")
    other = StructuralEvidenceStore(store.path)

    def finish_other_worker(panel, request, configuration):
        with monkeypatch.context() as scoped:
            scoped.setattr("structural_transfer_demo.replay_panel", replay_panel)
            assert reassess(other, "bridge") == "published"
        return replay_panel(panel, request, configuration)

    with monkeypatch.context() as scoped:
        scoped.setattr("structural_transfer_demo.replay_panel", finish_other_worker)
        assert reassess(store, "bridge") == "stale_snapshot"
    assert len(store.history("bridge")["decisions"]) == 2


def test_refuses_existing_experiment_database(tmp_path):
    database = tmp_path / "experiment.sqlite"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        db.execute("INSERT INTO state VALUES (1, '{}')")
    before = database.read_bytes()
    with pytest.raises(ValueError, match="not a SwarmMind structural evidence store"):
        StructuralEvidenceStore(database, create=True)
    assert database.read_bytes() == before
