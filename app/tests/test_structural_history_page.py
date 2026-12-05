from contextlib import contextmanager
import json
import sqlite3
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from causaltwin_server import HISTORY_NAVIGATION, make_server
from structural_evidence_store import StructuralEvidenceStore
from structural_transfer_demo import correct_displacement, reassess, register


PATH = "/decision-history/viewer?case=bay-a"


@contextmanager
def live_server(history_db=None):
    with make_server(0, history_db=history_db) as httpd:
        worker = Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}"
        finally:
            httpd.shutdown()
            worker.join()


def fetch(base, path, data=None):
    request = Request(base + path, data=json.dumps(data).encode() if data is not None else None,
                      headers={"Content-Type": "application/json"} if data is not None else {})
    with urlopen(request, timeout=5) as response:
        assert response.headers["Cache-Control"] == "no-store"
        return response.read().decode(), response.headers.get_content_type()


@pytest.fixture
def evidence_store(tmp_path):
    store = StructuralEvidenceStore(tmp_path / "structural.sqlite", create=True)
    assert register(store, "bay-a", "synthetic-a") == "published"
    return store


def test_history_is_opt_in_and_browser_cannot_select_a_database(evidence_store, tmp_path):
    with live_server() as base:
        for path in (PATH, "/decision-history/open"):
            with pytest.raises(HTTPError) as error:
                fetch(base, path)
            assert error.value.code == 404
            error.value.close()

    with live_server(evidence_store.path) as base:
        entry, mime = fetch(base, "/decision-history/open")
        assert mime == "text/html"
        assert 'method="get" action="/decision-history"' in entry
        assert 'name="case"' in entry
        for path in ("/decision-history", PATH + "&db=another.sqlite", PATH + "&case=other"):
            with pytest.raises(HTTPError) as error:
                fetch(base, path)
            assert error.value.code == 400
            error.value.close()
        with pytest.raises(HTTPError) as unknown:
            fetch(base, "/decision-history?case=missing")
        assert unknown.value.code == 404
        unknown.value.close()
        with pytest.raises(HTTPError) as write:
            urlopen(Request(base + PATH, method="POST"), timeout=5)
        assert write.value.code == 404
        write.value.close()

    missing = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        make_server(0, history_db=missing)
    assert not missing.exists()


def test_history_shows_original_correction_and_successor_without_running_work(evidence_store, monkeypatch):
    with live_server(evidence_store.path) as base:
        original, mime = fetch(base, PATH)
        assert mime == "text/html"
        assert "Original decision" in original
        assert "Restore spring stiffness" in original
        assert "Transfer supported under the declared protocol" in original
        assert "Corrected target observation" not in original
        assert "What changed?" in original
        assert "Synthetic measurements · Illustrative geometry · Fixed causal model · Pilot evidence only." in original
        assert 'data-history-stage="decision-1"' in original

        correct_displacement(evidence_store, "bay-a", .88, "Bench note <corrected>")
        before = evidence_store.history("bay-a")
        db_bytes = evidence_store.path.read_bytes()

        def planner_must_not_run(*args):
            pytest.fail("history read attempted planner work")

        with monkeypatch.context() as scoped:
            scoped.setattr("structural_transfer_demo.replay_panel", planner_must_not_run)
            pending, _ = fetch(base, PATH)
            assert fetch(base, PATH)[0] == pending
        assert evidence_store.path.read_bytes() == db_bytes
        assert evidence_store.history("bay-a") == before
        assert "Reassessment pending" in pending
        assert "<strong>Restore spring stiffness</strong>" in pending
        assert "<strong>Defer</strong>" not in pending
        assert "Corrected target observation" in pending and "0.880000 mm" in pending
        assert "Bench note &lt;corrected&gt;" in pending
        assert 'data-history-stage="correction-2"' in pending
        assert 'data-history-stage="decision-2"' not in pending
        assert "± 0.004 mm per reading" in pending

        assert reassess(evidence_store, "bay-a") == "published"
        updated, _ = fetch(base, PATH)
        assert "Decision history is current" in updated
        assert "Original decision" in updated and "Reassessment decision" in updated
        assert "<strong>Restore spring stiffness</strong>" in updated
        assert "<strong>Defer</strong>" in updated
        assert "measured target response conflicts with mechanical models" in updated
        assert "The planner changed its action" in updated
        assert 'data-history-stage="decision-2"' in updated


def test_history_keeps_prior_action_visible_when_worker_fails(evidence_store, monkeypatch):
    correct_displacement(evidence_store, "bay-a", .88, "Synthetic measurement correction")

    def unavailable(*args):
        raise RuntimeError("temporary solver failure")

    monkeypatch.setattr("structural_transfer_demo.replay_panel", unavailable)
    assert reassess(evidence_store, "bay-a") == "planner_error"
    with live_server(evidence_store.path) as base:
        before = evidence_store.history("bay-a")
        db_bytes = evidence_store.path.read_bytes()
        page, _ = fetch(base, PATH)
        assert "Reassessment pending. The last attempt failed" in page
        assert "Corrected target observation" in page
        assert "<strong>Restore spring stiffness</strong>" in page
        assert "<strong>Defer</strong>" not in page
        assert evidence_store.history("bay-a") == before
        assert evidence_store.path.read_bytes() == db_bytes


def test_existing_pages_and_apis_are_identical_with_history_enabled(evidence_store):
    static = ("/investigation", "/transfer", "/api/scenarios", "/api/transfer-scenarios")
    replay = [("/api/transfer-replay", {"scenario": scenario, "stage": stage})
              for scenario in ("consistent", "conflict", "unresolved") for stage in ("initial", "target")]
    with live_server() as default, live_server(evidence_store.path) as enabled:
        for path in static:
            default_body, default_type = fetch(default, path)
            enabled_body, enabled_type = fetch(enabled, path)
            assert default_type == enabled_type
            if default_type == "text/html":
                assert HISTORY_NAVIGATION.decode() in enabled_body
                nav = enabled_body.split('<nav aria-label="Main navigation">', 1)[1].split("</nav>", 1)[0]
                assert nav.lstrip().startswith(HISTORY_NAVIGATION.decode())
                enabled_body = enabled_body.replace(HISTORY_NAVIGATION.decode(), "<!-- history-navigation -->")
            assert default_body == enabled_body
        for path, payload in [("/api/decision", {"scenario": "sensor"}), *replay]:
            assert fetch(default, path, payload) == fetch(enabled, path, payload)


def test_history_landing_is_read_only_and_supports_databases_without_demo_case(evidence_store, tmp_path, monkeypatch):
    other = StructuralEvidenceStore(tmp_path / "other.sqlite", create=True)
    register(other, "another-bay", "other")

    def unexpected_plan(*args):
        pytest.fail("opening history called the planner")

    monkeypatch.setattr("causaltwin_server.calculate_replay", unexpected_plan)
    monkeypatch.setattr("structural_transfer_demo.replay_panel", unexpected_plan)
    before = evidence_store.path.read_bytes()
    with live_server(evidence_store.path) as base:
        page, _ = fetch(base, "/")
        assert 'id="fork-title">The Fork' in page
    assert evidence_store.path.read_bytes() == before
    with live_server(other.path) as base:
        assert 'action="/decision-history"' in fetch(base, "/")[0]
    with live_server() as base:
        assert 'id="studio-title">Bridge diagnosis' in fetch(base, "/")[0]
