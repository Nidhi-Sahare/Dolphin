from html import escape
import json
import sqlite3
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import structural_transfer_demo as demo
import causaltwin_transfer as transfer
from causaltwin_replay import PANELS, calculate_replay, replay_configuration, replay_panel
from decision_ledger import _scene_details, _story, render_ledger
from structural_evidence_store import StructuralEvidenceStore
from test_structural_history_page import evidence_store, fetch, live_server


PATH = "/decision-history?case=bay-a"
CORRECT = "/api/decision-history/correct"
RUN = "/api/decision-history/run"


@pytest.mark.parametrize(("reading", "uncertainty", "outcome"), [
    ("0.88", "0.0035", "Defer"),
    ("0.8075", "0.0035", "Recommendation unchanged"),
    ("<script>invalid</script>", "0.0035", "Cannot assess"),
    ("", "0.0035", "Cannot assess"),
    ("0.81", "", "Cannot assess"),
])
def test_ledger_reassesses_through_the_existing_workflow(evidence_store, monkeypatch, reading, uncertainty, outcome):
    [original] = evidence_store.list_decisions("bay-a")
    calls = []
    planner = demo.replay_panel

    def count_plan(*args):
        calls.append(args)
        return planner(*args)

    monkeypatch.setattr(demo, "replay_panel", count_plan)
    with live_server(evidence_store.path) as base:
        html, _ = fetch(base, PATH)
        assert 'data-outcome>Repair<' in html
        assert 'data-fork-details' in html
        queued = json.loads(fetch(base, CORRECT, dict(case="bay-a", after_mm=reading, uncertainty=uncertainty))[0])
        assert queued["pending_revision"] == 2
        assert "Corrected evidence is awaiting reassessment" in queued["updates"]
        assert "Before correction" in queued["updates"] and "After correction" in queued["updates"]
        assert "Uncertainty per reading" in queued["updates"] and "Capture timestamp (synthetic)" in queued["updates"]
        assert 'id="correction-2"' in queued["updates"] and 'id="decision-2"' not in queued["updates"]
        assert evidence_store.list_decisions("bay-a") == [original]

        queued_bytes = evidence_store.path.read_bytes()
        for suffix in ("", "#decision-1", "#correction-2"):
            page, _ = fetch(base, PATH + suffix)
            assert 'data-outcome>Repair<' in page and 'id="correction-2"' in page
        assert calls == [] and evidence_store.path.read_bytes() == queued_bytes

        completed = json.loads(fetch(base, RUN, dict(case="bay-a", revision=queued["pending_revision"]))[0])
        assert completed["pending_revision"] is None
        assert len(calls) == 1
        before, final = evidence_store.list_decisions("bay-a")
        assert before == original and final["trace"]["outcome"] == outcome
        assert f'data-outcome>{outcome}<' in completed["updates"]
        assert f'data-reason>{escape(final["trace"]["reason"])}<' in completed["updates"]
        assert f'href="#decision-{original["id"]}">Based on decision {original["id"]}' in completed["updates"]

        final_bytes = evidence_store.path.read_bytes()
        page, _ = fetch(base, PATH + "#decision-2")
        assert f'data-outcome>{outcome}<' in page and 'data-outcome>Repair<' in page
        assert '<script>invalid</script>' not in page
        assert len(calls) == 1 and evidence_store.path.read_bytes() == final_bytes
        if outcome == "Cannot assess":
            legacy, _ = fetch(base, "/decision-history/viewer?case=bay-a")
            assert "Cannot assess" in legacy


def test_ledger_accepts_trace_with_reading_fields_absent(evidence_store):
    history = evidence_store.history("bay-a")
    trace = history["decisions"][0]["trace"]
    pilot = next(row for row in trace["evidence"] if "after_mm" in row["values"])
    del pilot["values"]["after_mm"]
    del pilot["uncertainty"]["displacement_error"]
    del pilot["source"]
    del pilot["timestamp"]
    page = render_ledger(history)
    assert "Not recorded" in page
    assert '<h1>Decision history</h1>' in page


def test_stories_use_only_the_selected_records_and_report_missing_values():
    parent = {"evidence": [{"values": {"after_mm": .6123}}]}
    correction = {"evidence": [{"values": {"before_mm": 93, "after_mm": .9123},
                                "uncertainty": {"displacement_error": .013}}], "unrelated": 402}
    pending = _story(correction, "Pending", parent)
    assert pending == ("The reading changed from 0.6123 mm to 0.9123 mm (+/-0.013 mm). "
                       "The original decision stays on the record while the planner reassesses.")
    assert "from not recorded mm to not recorded mm (+/-not recorded mm)" in _story({}, "Pending")
    assert "not recorded" in _story({}, "Cannot assess")
    check = "pilot after displacement must be a finite number"
    assert check in _story({"reason": check}, "Cannot assess")
    assert "falls outside" not in _story(dict(correction, conflict="bench-vs-target"), "Defer", parent)
    assert "falls outside" in _story(dict(correction, conflict="sensor-vs-structural"), "Defer", parent)


def test_chart_projects_recorded_values_and_separate_quantities(evidence_store):
    def check(trace, html):
        for interval in trace['model_ranges']['action_intervals_mm'].values():
            low, high = interval
            assert f'data-low="{low}" data-high="{high}"' in html
            assert f'title="{low} to {high} mm">{low:.4f}–{high:.4f} mm' in html
        block = html.split('<div class="pilot-rail"', 1)[1]
        pilot = next(row for row in trace['evidence'] if 'after_mm' in row['values'])
        assert f'title="{pilot["values"]["after_mm"]} mm"' in block
        assert f'±{pilot["uncertainty"]["displacement_error"]:g} mm per reading' in block
        assert len(html.split('data-axis-low=')) == 2
        for variant in trace['model_ranges']['pilot_envelopes']:
            left = 'data-compatible="' + str(variant['compatible']).lower() + '">'
            section = next(part for part in block.split(left)[1:] if f'<h4>{variant["model"]} ' in part)
            before, reduction = (f'{lo} to {hi} mm' for lo, hi in (variant['before'], variant['reduction']))
            assert f'Modeled before-pilot displacement</dt><dd><span title="{before}"' in section
            assert f'Modeled pilot reduction</dt><dd><span title="{reduction}"' in section

    original = evidence_store.history('bay-a')['decisions'][0]['trace']
    check(original, _scene_details(original))
    demo.correct_displacement(evidence_store, 'bay-a', .88, 'Audit correction')
    assert demo.reassess(evidence_store, 'bay-a') == 'published'
    final = evidence_store.history('bay-a')['decisions'][-1]['trace']
    check(final, _scene_details(final))


def test_worker_failure_keeps_pending_and_local_page_can_resume(evidence_store, monkeypatch):
    def fail(*args):
        raise RuntimeError("temporary worker failure")

    with live_server(evidence_store.path) as base:
        queue = json.loads(fetch(base, CORRECT, dict(case="bay-a", after_mm="0.88", uncertainty="0.004"))[0])
        with monkeypatch.context() as scoped:
            scoped.setattr(demo, "replay_panel", fail)
            with pytest.raises(HTTPError) as failure:
                fetch(base, RUN, dict(case="bay-a", revision=queue["pending_revision"]))
            with failure.value as response:
                assert response.code == 503
                assert json.load(response)["pending_revision"] == queue["pending_revision"]
        assert "Resume reassessment" in fetch(base, PATH)[0]
        final = json.loads(fetch(base, RUN, dict(case="bay-a", revision=queue["pending_revision"]))[0])
        assert 'data-outcome>Defer<' in final["updates"]


def test_mutations_use_only_the_configured_local_store(evidence_store):
    with live_server(evidence_store.path) as base:
        before = evidence_store.path.read_bytes()
        body = dict(case="bay-a", after_mm="0.88", uncertainty="0.004")
        request = Request(base + CORRECT, data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json", "Origin": "https://example.invalid"})
        with pytest.raises(HTTPError) as foreign:
            urlopen(request, timeout=5)
        with foreign.value as response:
            assert response.code == 403
        with pytest.raises(HTTPError) as other_database:
            fetch(base, CORRECT, dict(body, db="other.sqlite"))
        with other_database.value as response:
            assert response.code == 400
        assert evidence_store.path.read_bytes() == before


@pytest.mark.parametrize("case", ["consistent", "conflict", "unresolved"])
def test_snapshot_uses_the_already_computed_model_ranges(case, monkeypatch):
    before, qualified = [], []
    boundary, reliable = transfer.acquire_with_boundary, transfer.plan_reliable

    def capture_boundary(*args, **kwargs):
        report = boundary(*args, **kwargs)
        before.append(report["analysis"])
        return report

    def capture_qualified(*args, **kwargs):
        report = reliable(*args, **kwargs)
        qualified.append(report)
        return report

    request = dict(scenario=case, stage="target")
    expected = calculate_replay(request)
    monkeypatch.setattr(transfer, "acquire_with_boundary", capture_boundary)
    monkeypatch.setattr(transfer, "plan_reliable", capture_qualified)
    actual = replay_panel(PANELS[case], request, dict(replay_configuration(), include_model_ranges=True))
    ranges = actual.pop("model_ranges")
    assert actual == expected
    assert len(before) == 1
    assert len(qualified) == (1 if case == "consistent" else 0)
    assert ranges["basis"] == ("pilot_qualified" if qualified else "before_pilot")
    assert ranges["pilot_envelopes"] == expected["transfer"]["compatibility"]
    analysis = (qualified or before)[0]
    for action, interval in ranges["action_intervals_mm"].items():
        option = analysis["alternatives"][action]["predictions_known_only"]["clean_displacement_mm"]
        assert interval == option["counterfactual"]["interval90"]


def test_old_record_ranges_stay_unavailable_after_publishing_new_decision(tmp_path, monkeypatch):
    store = StructuralEvidenceStore(tmp_path / "legacy.sqlite", create=True)

    def legacy_output(panel, request, config):
        return replay_panel(panel, request, dict(config, include_model_ranges=False))

    with monkeypatch.context() as scoped:
        scoped.setattr(demo, "replay_panel", legacy_output)
        assert demo.register(store, "bay-a", "scope") == "published"

    [legacy] = store.list_decisions("bay-a")
    assert "model_ranges" not in legacy["trace"]
    with sqlite3.connect(store.path) as db:
        previous_bytes = db.execute("SELECT * FROM decisions WHERE id = ?", (legacy["id"],)).fetchone()
    with live_server(store.path) as base:
        before_html, _ = fetch(base, PATH)
        assert 'data-action="structural_intervention"><b>Repair</b>' in before_html
        assert '<span class="range-track" aria-hidden="true"></span><span>Unavailable</span>' in before_html
        assert 'data-fork-outcome>Repair<' in before_html
        queued = json.loads(fetch(base, CORRECT, dict(case="bay-a", after_mm="0.88", uncertainty="0.004"))[0])
        fetch(base, RUN, dict(case="bay-a", revision=queued["pending_revision"]))
        page, _ = fetch(base, PATH)
        assert '<span class="range-track" aria-hidden="true"></span><span>Unavailable</span>' in page
        assert 'data-compatible="false"' in page

    original, successor = store.list_decisions("bay-a")
    assert original == legacy
    assert successor["trace"]["model_ranges"] == successor["result"]["model_ranges"]
    assert successor["trace"]["model_ranges"]["basis"] == "before_pilot"
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT * FROM decisions WHERE id = ?", (legacy["id"],)).fetchone() == previous_bytes
