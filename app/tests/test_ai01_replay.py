import json
from pathlib import Path
import sqlite3

import pytest

import ai01_replay
from ai01_planning import REFERENCE_TARGET_MM
from ai01_stream import CANDIDATES, TARGET, Replay


REPAIR = "structural_intervention"
SENSOR = "sensor_correction"


def reading(name, time, reference, gap, *, unit=TARGET, bound=.001):
    return dict(id=name, time=time, unit=unit, primary={"mm": reference + gap, "bound_mm": bound},
                reference={"mm": reference, "bound_mm": bound})


def batch(time, readings, interventions=(), plan_from="anchor"):
    return dict(id=f"batch-{time}", time=time, readings=list(readings), interventions=list(interventions), plan_from=plan_from)


def matched(tick, action, dose, effect, *, reference, gap, common_reference=0., common_gap=0.):
    ids = [f"{tick}-{suffix}" for suffix in ("tb", "ta", "sb", "sa")]
    before, after = tick, tick + 2
    target_reference = reference - common_reference - (effect if action == REPAIR else 0.)
    target_gap = gap - common_gap - (effect if action == SENSOR else 0.)
    rows = [reading(ids[0], before, reference, gap), reading(ids[1], after, target_reference, target_gap),
            reading(ids[2], before, reference, gap, unit="sham"),
            reading(ids[3], after, reference - common_reference, gap - common_gap, unit="sham")]
    event = dict(id=f"intervention-{tick}", time=tick + 1, action=action, dose=dose,
                 **dict(zip(("target_before", "target_after", "sham_before", "sham_after"), ids)))
    return batch(after, rows, [event])


def stream(effects, *, reference, gap, common_reference=0., common_gap=0.):
    rows = [batch(2, [reading("anchor", 2, reference, gap)])]
    for i, ((action, dose), effect) in enumerate(zip(CANDIDATES, effects, strict=True), 1):
        rows.append(matched(i * 10, action, dose, effect, reference=reference, gap=gap,
                            common_reference=common_reference, common_gap=common_gap))
    return rows


def option(decision, action, dose):
    return next(row for row in decision["alternatives"] if (row["action"], row["dose"]) == (action, dose))


def test_saved_target_checks_change_only_the_displacement_target(tmp_path, monkeypatch):
    fixture = Path(__file__).parents[1] / "ai01_held_out.jsonl"
    with fixture.open(encoding="utf-8") as lines:
        batches = list(ai01_replay.read_stream(lines))
    planner = ai01_replay.recommend
    calls = []

    def capture(graph, reading, **overrides):
        result = planner(graph, reading, **overrides)
        calls.append((graph, reading, overrides, result))
        return result

    monkeypatch.setattr(ai01_replay, "recommend", capture)
    snapshots = list(ai01_replay.replay(batches))
    repair = next(row for row in snapshots if row["decision"]["outcome"] == "Repair")
    decision = repair["decision"]
    original = decision["selection"]
    assert original["dose"] == .5
    assert original["reference_mm"]["high"] == pytest.approx(.749)
    original_graph, original_reading, overrides, _ = next(row for row in calls if row[3] is decision)
    assert overrides == {}
    alternatives = [row for row in calls if row[2]]
    assert len(alternatives) == 2
    assert len(repair["target_checks"]) == 2
    expected = [(0.750, "Repair", .5, True), (0.740, "Defer", 0., False)]
    for (graph, reading, overrides, result), saved, (target, outcome, dose, qualifies) in zip(
            alternatives, repair["target_checks"], expected, strict=True):
        assert graph is original_graph and reading is original_reading
        assert overrides == {"reference_target_mm": target}
        assert result["protocol"] == dict(decision["protocol"], reference_target_mm=target)
        checked = option(result, REPAIR, .5)
        assert checked == dict(original, qualifies=qualifies, reason=checked["reason"])
        assert saved == dict(reference_target_mm=target, checked_option=checked, outcome=outcome,
                             selection=result["selection"], reason=result["reason"])
        assert (result["outcome"], result["selection"]["dose"]) == (outcome, dose)
    assert decision == planner(original_graph, original_reading)
    assert not repair["rechecks"]
    assert "target_checks" not in snapshots[-1]
    assert snapshots[-1]["rechecks"][0]["checked_option"]["edge_state"] == "withdrawn"
    database = tmp_path / "target-checks.sqlite"
    ai01_replay.save_new(database, snapshots)
    assert ai01_replay.history(database) == json.loads(json.dumps(snapshots))


def test_recheck_keeps_the_original_reading_when_later_planning_changes_inputs():
    batches = stream((0., 0., .064, .184), reference=.928, gap=.007)
    revision = matched(50, REPAIR, .5, .150, reference=.928, gap=.007)
    revision["readings"].append(reading("new-anchor", 52, .70, .007))
    revision["plan_from"] = "new-anchor"
    earlier, later = list(ai01_replay.replay([*batches, revision]))[-2:]
    [check] = later["rechecks"]
    assert check["target_reading"] == earlier["decision"]["target_reading"] == "anchor"
    assert later["decision"]["target_reading"] == "new-anchor"
    assert check["checked_option"]["reference_mm"]["high"] == pytest.approx(.783)
    assert option(later["decision"], REPAIR, .5)["reference_mm"]["high"] == pytest.approx(.555)


def test_held_out_stream_revises_plan_and_reloads_old_graph_without_calls_or_writes(tmp_path, monkeypatch, capsys):
    # This operating reading and these synthetic interventions are separate from the milestone fixtures.
    batches = stream((0., 0., .064, .184), reference=.928, gap=.007)
    batches.append(matched(50, REPAIR, .5, 0., reference=.928, gap=.007))
    source, database = tmp_path / "held-out.jsonl", tmp_path / "ai01.sqlite"
    source.write_text("\n".join(map(json.dumps, batches)), encoding="utf-8")
    fixture = Path(__file__).parents[1] / "ai01_held_out.jsonl"
    with fixture.open(encoding="utf-8") as lines:
        assert list(ai01_replay.read_stream(lines)) == batches
    ai01_replay.main(["replay", str(source), "--db", str(database)])
    snapshots = json.loads(capsys.readouterr().out)
    old, revised, later = (snapshots[index] for index in (0, -2, -1))
    decisions = [record["decision"] for record in (old, revised, later)]
    assert [item["outcome"] for item in decisions] == ["Cannot assess", "Repair", "Defer"]
    assert [item["graph_version"] for item in decisions] == [0, 4, 5]
    assert old["passive"] and not old["revisions"]
    assert all(item["target_reading"] == "anchor" and item["target_time"] == 2 for item in decisions)
    assert all(item["protocol"] == decisions[0]["protocol"] for item in decisions)
    assert all(option(item, "defer", 0.) == option(decisions[0], "defer", 0.) for item in decisions)
    assert all(option(item, action, dose)["cost"] == option(decisions[0], action, dose)["cost"]
               for item in decisions for action, dose in CANDIDATES)
    assert option(decisions[0], REPAIR, .5)["effect_mm"] is None
    small = option(decisions[1], REPAIR, .25)
    selected = decisions[1]["selection"]
    assert small["reference_mm"]["high"] > REFERENCE_TARGET_MM and not small["qualifies"]
    assert selected["dose"] == .5 and selected["reference_mm"]["high"] <= REFERENCE_TARGET_MM
    assert selected["effect_mm"]["low"] > 0 and len(selected["evidence"]) == 6
    [withdrawal] = later["revisions"]
    assert (withdrawal["from_state"], withdrawal["state"]) == ("supported", "withdrawn")
    assert withdrawal["evidence"][0] == "intervention-50"
    [check] = later["rechecks"]
    assert revised["rechecks"] == []
    assert check["original_option"] == selected
    assert check["checked_option"] == option(decisions[2], REPAIR, .5)
    assert check["checked_option"]["edge_state"] == "withdrawn"
    assert "reference_mm" not in check["checked_option"]
    assert (check["original_graph_version"], check["later_graph_version"]) == (4, 5)
    assert check["original_batch"] == revised["batch_id"] and check["later_batch"] == later["batch_id"]
    assert check["revisions"] == [withdrawal] and check["protocol"] == decisions[1]["protocol"]

    connect = sqlite3.connect
    connections, statements = [], []

    def inspect_connect(database_uri, **kwargs):
        connections.append(database_uri)
        db = connect(database_uri, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    def forbidden(*args, **kwargs):
        pytest.fail("history attempted to run the planner")

    before = {path.name: path.read_bytes() for path in tmp_path.glob("ai01.sqlite*")}
    with monkeypatch.context() as audit:
        audit.setattr(ai01_replay, "recommend", forbidden)
        audit.setattr(ai01_replay, "evaluate_dose", forbidden)
        audit.setattr(sqlite3, "connect", inspect_connect)
        ai01_replay.main(["history", "--db", str(database)])
    reloaded = json.loads(capsys.readouterr().out)
    assert reloaded == snapshots
    assert connections == [database.resolve().as_uri() + "?mode=ro"]
    assert statements and all(sql.startswith(("PRAGMA application_id", "SELECT ")) for sql in statements)
    assert before == {path.name: path.read_bytes() for path in tmp_path.glob("ai01.sqlite*")}
    with pytest.raises(FileExistsError):
        ai01_replay.save_new(database, [])
    assert database.read_bytes() == before[database.name]

    print(f"{[(item['graph_version'], item['outcome']) for item in decisions]}; "
          f"repair 0.25 upper={small['reference_mm']['high']:.3f} mm, "
          f"0.50 upper={selected['reference_mm']['high']:.3f} mm; replay planner calls=0, writes=0")


@pytest.mark.parametrize(("effects", "result", "edge_state"), [
    pytest.param((0., 0., 0., 0.), "Defer", "no_support", id="correlated-control"),
    pytest.param((0., 0., .045, .075), "Defer", "supported", id="no-dose-qualifies"),
    pytest.param((0., 0., .045, .022), "Cannot assess", "unresolved", id="ambiguous-bound"),
])
def test_no_qualifying_graphs(effects, result, edge_state):
    batches = stream(effects, reference=.92, gap=.008, common_reference=.12)
    # Store both observed trends even when their matched contrast is zero.
    last = list(ai01_replay.replay(batches))[-1]
    assert last["decision"]["outcome"] == result
    assert last["graph"]["edges"][-1]["state"] == edge_state
    assert not any(row["qualifies"] for row in last["decision"]["alternatives"])
    if not any(effects):
        assert all(edge["state"] == "no_support" for edge in last["graph"]["edges"])
        assert all(abs(edge["bounds"]["high"]) < .01 for edge in last["graph"]["edges"])


def test_sensor_interventions_update_discrepancy_without_claiming_stiffness(tmp_path):
    rows = stream((.065, .155, 0., 0.), reference=.706, gap=.160)
    fixture = Path(__file__).parents[1] / "ai01_sensor_case.jsonl"
    with fixture.open(encoding="utf-8") as lines:
        bundled = list(ai01_replay.read_stream(lines))
    assert bundled == rows
    snapshots = list(ai01_replay.replay(bundled))
    database = tmp_path / "sensor.sqlite"
    ai01_replay.save_new(database, snapshots)
    records = ai01_replay.history(database)
    assert records == json.loads(json.dumps(snapshots))
    assert records[0]["decision"]["outcome"] == "Cannot assess"
    assert not any(record["rechecks"] for record in records)
    final = records[-1]["decision"]
    assert final["outcome"] == "Correct sensor"
    assert final["selection"]["dose"] == 1.
    assert not option(final, SENSOR, .5)["qualifies"]
    assert final["selection"]["reference_mm"]["high"] == pytest.approx(.727)
    assert final["selection"]["discrepancy_mm"]["high"] == pytest.approx(.015)
    assert final["protocol"]["stiffness_estimate"] is None


def test_missing_reference_and_unobservable_inputs_are_not_causal_evidence():
    engine = Replay()
    raw = reading("anchor", 1, .92, .01)
    raw["reference"] = None
    [snapshot] = ai01_replay.replay([batch(1, [raw])])
    assert snapshot["graph"]["version"] == 0 and snapshot["decision"]["outcome"] == "Cannot assess"
    with pytest.raises(ValueError, match="expected fields"):
        engine.ingest(batch(1, [dict(raw, true_stiffness=.75)]))
    assert engine.graph.version == 0 and not engine.readings
