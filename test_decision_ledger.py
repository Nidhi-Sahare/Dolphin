from html import escape
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import structural_transfer_demo as demo
from decision_ledger import render_ledger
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
        assert '<canvas' not in html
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
    assert '<h1>Decision ledger</h1>' in page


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
