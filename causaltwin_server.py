"""Serve Dolphin and its bridge investigation tools. Binds to loopback by default."""
import argparse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from threading import Lock
from urllib.parse import parse_qs

from causaltwin import DEFAULT_MODELS, DEFAULT_SETTINGS, SIGNALS, plan
from causaltwin_cases import FIXTURES
from causaltwin_replay import calculate_replay, scenarios
from decision_ledger import record_links, render_ledger, render_updates
from structural_evidence_store import StructuralEvidenceStore, UnknownCase
from structural_history_page import render_history, render_history_entry
from structural_transfer_demo import correct_displacement, reassess

ASSETS = Path(__file__).with_name("causaltwin_ui")
PAGES = {"/": ("index.html", "text/html"), "/investigation": ("index.html", "text/html"),
         "/demo.css": ("demo.css", "text/css"),
         "/demo.js": ("demo.js", "text/javascript"),
         "/bridge-scene.js": ("bridge-scene.js", "text/javascript"),
         "/investigate.css": ("ai01.css", "text/css"),
         "/investigate.js": ("ai01.js", "text/javascript"),
         "/dolphin-site.js": ("dolphin-site.js", "text/javascript"),
         "/history-viewer.js": ("history-viewer.js", "text/javascript"),
         "/decision-ledger.css": ("decision-ledger.css", "text/css"),
         "/decision-ledger.js": ("decision-ledger.js", "text/javascript"),
         "/decision-fork.js": ("decision-fork.js", "text/javascript"),
         "/transfer": ("transfer.html", "text/html"), "/transfer.js": ("transfer.js", "text/javascript")}
HISTORY_NAVIGATION = b'<a href="/">Decision history</a>'
HISTORY_ACTIONS = {"/api/decision-history/correct", "/api/decision-history/run"}
PRODUCT_PAGES = {"/": ("dolphin-overview.html", "Overview"), "/investigate": ("ai01.html", "Investigation"),
                 "/planner-lab": ("dolphin-lab.html", "Planner lab")}


def _reading(value):
    if value is None or type(value) in (int, float):
        return value
    if not isinstance(value, str):
        raise ValueError("Supply the reading and uncertainty as text or numbers")
    value = value.strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return value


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
        if kind == "text/html" and getattr(self.server, "ai01_db", None) is not None:
            content = content.replace(b"<!-- product-navigation -->", b'<a href="/investigate">Bridge investigation</a>')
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
        replay_db = getattr(self.server, "ai01_db", None)
        path, _, query = self.path.partition("?")
        if self.path == "/ai01" and replay_db is not None:
            self.send_response(308)
            self.send_header("Location", "/investigate")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path in PRODUCT_PAGES and replay_db is not None:
            page = (ASSETS / PRODUCT_PAGES[path][0]).read_bytes()
            nav = "".join(f'<a href="{route}"' + (' aria-current="page"' if route == path else '') +
                          f'>{label}</a>' for route, (_, label) in PRODUCT_PAGES.items())
            page = page.replace(b"<!-- dolphin-navigation -->", nav.encode("utf-8"))
            if self.server.sensor_db is not None:
                page = page.replace(b"<!-- sensor-case -->", b'<option value="sensor">Sensor correction</option>')
            self.send_bytes(page, "text/html")
        elif path == "/api/investigate/replay" and replay_db is not None:
            from ai01_replay import history

            try:
                parameters = parse_qs(query, keep_blank_values=True, max_num_fields=1)
                case_ids = parameters.get("case", ["repair"])
            except ValueError:
                parameters, case_ids = {}, []
            databases = {"repair": replay_db, "sensor": self.server.sensor_db}
            if set(parameters) - {"case"} or len(case_ids) != 1 or databases.get(case_ids[0]) is None:
                self.send_json({"error": "Investigation not found."}, 404)
                return
            try:
                records = history(databases[case_ids[0]])
            except (OSError, sqlite3.Error, ValueError):
                self.send_json({"error": "The recorded investigation could not be opened."}, 503)
            else:
                self.send_json(records)
        elif self.path == "/" and getattr(self.server, "history_store", None) is not None:
            self.send_history(render_ledger, landing=True)
        elif self.path in PAGES:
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
        elif self.path.partition("?")[0] in ("/decision-history", "/decision-history/viewer"):
            self.send_history(render_history if self.path.partition("?")[0].endswith("/viewer") else render_ledger)
        else:
            self.send_json({"error": "Unknown route"}, 404)

    def send_history(self, render, *, landing=False):
        store = getattr(self.server, "history_store", None)
        if store is None:
            self.send_json({"error": "Unknown route"}, 404)
            return
        try:
            parameters = ({"case": ["bay-a"]} if landing else
                          parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=2))
            case_ids = parameters.get("case", [])
            if set(parameters) != {"case"} or len(case_ids) != 1 or not case_ids[0].strip():
                raise ValueError("invalid case query")
        except ValueError:
            self.send_json({"error": "Supply one case name using ?case=NAME"}, 400)
            return
        try:
            page = render(store.history(case_ids[0]))
        except UnknownCase:
            if landing:
                self.send_bytes(render_history_entry().encode("utf-8"), "text/html")
                return
            self.send_json({"error": "Case not found"}, 404)
            return
        except (OSError, sqlite3.Error, ValueError):
            self.send_json({"error": "Decision history unavailable"}, 503)
            return
        self.send_bytes(page.encode("utf-8"), "text/html")

    def do_POST(self):
        if self.path == "/api/planner-lab" and getattr(self.server, "evidence_runs", None) is not None:
            self.run_lab_benchmark()
            return
        if self.path == "/api/investigate/run" and getattr(self.server, "evidence_runs", None) is not None:
            self.apply_evidence_batch()
            return
        if self.path in HISTORY_ACTIONS:
            self.send_history_action()
            return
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

    def run_lab_benchmark(self):
        from dolphin_lab import benchmark

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024 or self.headers.get_content_type() != "application/json":
                raise ValueError("Supply a JSON benchmark request.")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict) or set(request) != {"target_mm", "reference_mm", "discrepancy_mm"}:
                raise ValueError("Supply a target, reference reading and channel discrepancy.")
            result = benchmark(**request)
        except (ValueError, OverflowError) as exc:
            self.send_json({"error": str(exc)}, 400)
        except OSError:
            self.send_json({"error": "The bundled benchmark fixture is unavailable."}, 503)
        else:
            self.send_json(result)

    def apply_evidence_batch(self):
        host, origin = self.headers.get("Host"), self.headers.get("Origin")
        if self.server.server_address[0] == "127.0.0.1":
            local_hosts = {f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")}
            allowed = host in local_hosts and origin in (None, f"http://{host}")
        else:
            allowed = bool(host) and origin in (None, f"http://{host}", f"https://{host}")
        if not allowed:
            self.send_json({"error": "Open the investigation page to start an evidence run."}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024 or self.headers.get_content_type() != "application/json":
                raise ValueError("Supply a JSON run request.")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict) or set(request) != {"case", "run", "batch"}:
                raise ValueError("Supply the investigation, run ID, and batch index.")
            result = self.server.evidence_runs.advance(request["case"], request["run"], request["batch"])
        except ValueError as exc:
            self.send_json({"error": str(exc)}, 400)
        except LookupError as exc:
            self.send_json({"error": str(exc)}, 409)
        except OSError:
            self.send_json({"error": "The bundled evidence could not be opened. Saved replay is still available."}, 503)
        else:
            self.send_json(result)

    def send_history_action(self):
        store = self.server.history_store
        if store is None:
            self.send_json({"error": "Unknown route"}, 404)
            return
        local_hosts = {f"{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}
        host, origin = self.headers.get("Host"), self.headers.get("Origin")
        if host not in local_hosts or (origin is not None and origin != f"http://{host}"):
            self.send_json({"error": "Reassessment is available from the local demo page"}, 403)
            return
        queue = self.path.endswith("/correct")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError("Supply a JSON request of at most 4096 bytes")
            request = json.loads(self.rfile.read(length))
            fields = {"case", "after_mm", "uncertainty"} if queue else {"case", "revision"}
            if not isinstance(request, dict) or set(request) != fields:
                raise ValueError("Unexpected reassessment fields")
            case = request["case"]
            if not isinstance(case, str) or not case.strip():
                raise ValueError("A case name is required")
            if not queue and (type(request["revision"]) is not int or request["revision"] < 1):
                raise ValueError("A pending revision is required")
            with self.server.history_actions:
                history = store.history(case)
                pending = history["status"] == "pending_reassessment"
                message, status = "", 200
                if queue and not pending:
                    correct_displacement(store, case, _reading(request["after_mm"]),
                                         "Corrected reading submitted from the decision ledger",
                                         uncertainty=_reading(request["uncertainty"]))
                    history = store.history(case)
                    if history["status"] != "pending_reassessment":
                        message = "The submitted reading and uncertainty match the current evidence."
                elif queue:
                    message, status = "A reassessment is already pending. Resume it to continue.", 409
                elif pending and request["revision"] != history["job"]["revision"]:
                    message, status = "A newer correction is pending. Resume it to continue.", 409
                elif pending:
                    result = reassess(store, case)
                    history = store.history(case)
                    if result == "planner_error":
                        message, status = "The reassessment did not complete. You can resume it.", 503
                    elif result == "stale_snapshot":
                        message, status = "The evidence changed during reassessment. Review the ledger.", 409
        except UnknownCase:
            self.send_json({"error": "Case not found"}, 404)
            return
        except ValueError as exc:
            self.send_json({"error": str(exc)}, 400)
            return
        except (OSError, sqlite3.Error):
            self.send_json({"error": "Decision history unavailable"}, 503)
            return
        pending_revision = history["job"]["revision"] if history["status"] == "pending_reassessment" else None
        self.send_json(dict(updates=render_updates(history), links=record_links(history),
                            pending_revision=pending_revision, message=message), status)


def make_server(port, *, host="127.0.0.1", history_db=None, ai01_db=None, sensor_db=None):
    history_store = StructuralEvidenceStore(history_db) if history_db is not None else None
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.history_store = history_store
    httpd.ai01_db = ai01_db
    httpd.sensor_db = sensor_db
    if ai01_db is not None:
        from ai01_runs import EvidenceRuns

        httpd.evidence_runs = EvidenceRuns(sensor=sensor_db is not None)
    httpd.history_actions = Lock()
    return httpd


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="address to bind (default: %(default)s)")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--history-db", type=Path, help="enable the ledger for this existing SQLite store")
    parser.add_argument("--investigation-db", "--ai01-db", type=Path,
                        help="enable Dolphin's investigation using this existing replay database")
    parser.add_argument("--sensor-investigation-db", type=Path,
                        help="enable the bundled sensor correction case using its replay database")
    args = parser.parse_args(argv)
    if args.sensor_investigation_db is not None and args.investigation_db is None:
        parser.error("--sensor-investigation-db requires --investigation-db")
    try:
        httpd = make_server(args.port, host=args.host, history_db=args.history_db, ai01_db=args.investigation_db,
                            sensor_db=args.sensor_investigation_db)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    with httpd:
        path = "/investigate" if args.investigation_db is not None else "/"
        print(f"Dolphin available at http://{args.host}:{httpd.server_port}{path}", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
