"""Run the local Edge walkthroughs against isolated, instrumented replay databases."""
from contextlib import redirect_stdout
from hashlib import sha256
import io
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Thread
from unittest.mock import patch
from urllib.request import urlopen

import ai01_planning
import ai01_replay
import causaltwin_server
from structural_evidence_store import StructuralEvidenceStore
from structural_transfer_demo import register


def legacy_smoke(root, script, mode, *, history_db=None):
    with causaltwin_server.make_server(0, history_db=history_db) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            subprocess.run(["node", str(root / script), base], check=True,
                           env=dict(os.environ, CAUSALTWIN_NO_WEBGL=mode))
        finally:
            server.shutdown()
            thread.join()


def audit(output):
    output.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parent
    for index, graphics in enumerate(("webgl", "webgl", "webgl", "canvas", "failure"), 1):
        database = output / f"replay-{index}.sqlite"
        sensor = output / f"sensor-{index}.sqlite"
        with redirect_stdout(io.StringIO()):
            ai01_replay.main(["replay", str(root.parent / "ai01_held_out.jsonl"), "--db", str(database)])
            ai01_replay.main(["replay", str(root.parent / "ai01_sensor_case.jsonl"), "--db", str(sensor)])
        digests = [sha256(path.read_bytes()).digest() for path in (database, sensor)]
        connections, statements = [], []
        connect = sqlite3.connect

        def observe(connection_uri, *args, **kwargs):
            connections.append(connection_uri)
            db = connect(connection_uri, *args, **kwargs)
            db.set_trace_callback(statements.append)
            return db

        with causaltwin_server.make_server(0, ai01_db=database, sensor_db=sensor) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            command = ["node", str(root / "ai01_browser_smoke.cjs"), base, graphics]
            if index == 1:
                command.append(str(output))
            try:
                with (
                    patch.object(sqlite3, "connect", side_effect=observe),
                    patch.object(ai01_replay, "recommend", wraps=ai01_replay.recommend) as recommend,
                    patch.object(ai01_replay, "evaluate_dose", wraps=ai01_replay.evaluate_dose) as recheck,
                    patch.object(ai01_planning, "evaluate_dose", wraps=ai01_planning.evaluate_dose) as evaluate,
                    patch.object(causaltwin_server, "plan", wraps=causaltwin_server.plan) as legacy,
                ):
                    subprocess.run(command, check=True)
                    with urlopen(base) as response:
                        landing = response.read()
                        assert b"Should you repair the bridge?" in landing and b'href="/investigate"' in landing
                    with urlopen(base + "/ai01") as response:
                        assert response.url == base + "/investigate"
                        assert b"Dolphin" in response.read()
                    assert recommend.call_count == recheck.call_count == evaluate.call_count == legacy.call_count == 0
                assert connections == [path.as_uri() + "?mode=ro" for path in (database, database, sensor, database)]
                assert len(statements) == 8 and all(s.startswith(("PRAGMA application_id", "SELECT ")) for s in statements)
                assert [sha256(path.read_bytes()).digest() for path in (database, sensor)] == digests
                print(f"Run {index}: 4 read-only loads across both cases, 0 planner/dose calls, 0 writes, SQLite bytes unchanged",
                      flush=True)
            finally:
                server.shutdown()
                thread.join()
    for mode in ("0", "1"):
        legacy_smoke(root, "causaltwin_browser_smoke.cjs", mode)
        ledger = output / f"legacy-ledger-{mode}.sqlite"
        store = StructuralEvidenceStore(ledger, create=True)
        for case in ("bay-a", "bay-defer", "bay-unchanged", "bay-invalid", "bay-missing"):
            register(store, case, case)
        legacy_smoke(root, "decision_ledger_smoke.cjs", mode, history_db=ledger)


if __name__ == "__main__":
    audit(Path(sys.argv[1]).resolve())
