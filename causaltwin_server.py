"""Serve the local SwarmMind demonstration with a standard-library HTTP server."""
import argparse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs

from causaltwin import DEFAULT_MODELS, DEFAULT_SETTINGS, SIGNALS, plan
from causaltwin_cases import FIXTURES
from causaltwin_replay import calculate_replay, scenarios
from structural_evidence_store import StructuralEvidenceStore, UnknownCase
from structural_history_page import render_history, render_history_entry

ASSETS = Path(__file__).with_name("causaltwin_ui")
PAGES = {"/": ("index.html", "text/html"), "/demo.css": ("demo.css", "text/css"),
         "/demo.js": ("demo.js", "text/javascript"),
         "/bridge-scene.js": ("bridge-scene.js", "text/javascript"),
         "/history-viewer.js": ("history-viewer.js", "text/javascript"),
         "/transfer": ("transfer.html", "text/html"), "/transfer.js": ("transfer.js", "text/javascript")}
HISTORY_NAVIGATION = b'<a href="/decision-history/open">Decision history</a>'


def calculate(request):
    if not isinstance(request, dict) or set(request) - {"scenario", "efficacy", "stiffness", "limit", "hidden"}:
        raise ValueError("unknown request fields")
    name = request.get("scenario", "sensor")
    if not isinstance(name, str) or name not in FIXTURES:
        raise ValueError("unknown scenario")
    label, original = FIXTURES[name]
    hidden = request.get("hidden", [])
    if not isinstance(hidden, list) or any(not isinstance(key, str) or key not in SIGNALS for key in hidden):
        raise ValueError("invalid hidden channels")

    def number(key, default, low, high):
        value = request.get(key, default)
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"{key} outside demonstration limits")
        return float(value)

    nominal, alternate = DEFAULT_MODELS
    alternate = replace(alternate, repair_efficacy=number("efficacy", alternate.repair_efficacy, 0., 1.),
                        stiffness=number("stiffness", alternate.stiffness, .65, 1.40))
    settings = replace(DEFAULT_SETTINGS, displacement_limit_mm=number(
        "limit", DEFAULT_SETTINGS.displacement_limit_mm, DEFAULT_SETTINGS.displacement_target_mm, 2.))
    evidence = tuple(replace(item, status="unreliable") if item.signal in hidden and item.status == "accepted"
                     else item for item in original)
    controls = dict(scenario=name, hidden=hidden, efficacy=alternate.repair_efficacy,
                    stiffness=alternate.stiffness, limit=settings.displacement_limit_mm)
    return dict(scenario=label, inputs=controls, replay=plan(evidence, (nominal, alternate), settings=settings))


class Handler(BaseHTTPRequestHandler):
    def send_bytes(self, content, kind, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, value, status=200):
        self.send_bytes(json.dumps(value, allow_nan=False).encode(), "application/json", status)

    def do_GET(self):
        if self.path in PAGES:
            file, kind = PAGES[self.path]
            content = (ASSETS / file).read_bytes()
            if kind == "text/html" and getattr(self.server, "history_store", None) is not None:
                content = content.replace(b"<!-- history-navigation -->", HISTORY_NAVIGATION)
            self.send_bytes(content, kind)
        elif self.path == "/api/scenarios":
            self.send_json({name: label for name, (label, _) in FIXTURES.items()})
        elif self.path == "/api/transfer-scenarios":
            self.send_json(scenarios())
        elif self.path == "/decision-history/open" and getattr(self.server, "history_store", None) is not None:
            self.send_bytes(render_history_entry().encode("utf-8"), "text/html")
        elif self.path.partition("?")[0] == "/decision-history":
            self.send_history()
        else:
            self.send_json({"error": "Unknown route"}, 404)

    def send_history(self):
        store = getattr(self.server, "history_store", None)
        if store is None:
            self.send_json({"error": "Unknown route"}, 404)
            return
        try:
            parameters = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=2)
            case_ids = parameters.get("case", [])
            if set(parameters) != {"case"} or len(case_ids) != 1 or not case_ids[0].strip():
                raise ValueError("invalid case query")
        except ValueError:
            self.send_json({"error": "Supply one case name using ?case=NAME"}, 400)
            return
        try:
            page = render_history(store.history(case_ids[0]))
        except UnknownCase:
            self.send_json({"error": "Case not found"}, 404)
            return
        except (OSError, sqlite3.Error, ValueError):
            self.send_json({"error": "Decision history unavailable"}, 503)
            return
        self.send_bytes(page.encode("utf-8"), "text/html")

    def do_POST(self):
        calculate_request = {"/api/decision": calculate, "/api/transfer-replay": calculate_replay}.get(self.path)
        if calculate_request is None:
            self.send_json({"error": "Unknown route"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError("invalid request size")
            if self.headers.get_content_type() != "application/json":
                raise ValueError("application/json required")
            report = calculate_request(json.loads(self.rfile.read(length)))
        except (ValueError, OverflowError) as exc:
            self.send_json({"error": str(exc)}, 400)
            return
        self.send_json(report)


def make_server(port, *, history_db=None):
    history_store = StructuralEvidenceStore(history_db) if history_db is not None else None
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.history_store = history_store
    return httpd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--history-db", type=Path, help="enable read-only history from this existing SQLite store")
    args = parser.parse_args()
    try:
        httpd = make_server(args.port, history_db=args.history_db)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    with httpd:
        print(f"SwarmMind CausalTwin available at http://127.0.0.1:{httpd.server_port}", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
