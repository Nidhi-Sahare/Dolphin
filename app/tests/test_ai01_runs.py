from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

import ai01_replay
from ai01_stream import Replay
from causaltwin_server import make_server
from dolphin_lab import benchmark


def test_evidence_runs_apply_exactly_one_batch_and_match_saved_replays(tmp_path, monkeypatch):
    databases = {}
    for case, filename in (("repair", "ai01_held_out.jsonl"), ("sensor", "ai01_sensor_case.jsonl")):
        with (Path(__file__).parents[1] / filename).open(encoding="utf-8") as fixture:
            records = list(ai01_replay.replay(ai01_replay.read_stream(fixture)))
        database = tmp_path / f"{case}.sqlite"
        ai01_replay.save_new(database, records)
        databases[case] = database
    before = {case: database.read_bytes() for case, database in databases.items()}
    ingestions, plans = [], []
    ingest, recommend = Replay.ingest, ai01_replay.recommend

    def record_ingest(engine, batch):
        ingestions.append(batch["id"])
        return ingest(engine, batch)

    def record_plan(graph, reading, **kwargs):
        if not kwargs:
            plans.append(graph.version)
        return recommend(graph, reading, **kwargs)

    monkeypatch.setattr(Replay, "ingest", record_ingest)
    monkeypatch.setattr(ai01_replay, "recommend", record_plan)
    with make_server(0, ai01_db=databases["repair"], sensor_db=databases["sensor"]) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}/api/investigate"

        def send(case, run, batch, **extra):
            request = Request(base + "/run", json.dumps(dict(case=case, run=run, batch=batch, **extra)).encode(),
                              {"Content-Type": "application/json"})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status, json.load(response)
            except HTTPError as error:
                with error:
                    return error.code, json.load(error)

        try:
            expected = {}
            for case in databases:
                with urlopen(base + f"/replay?case={case}", timeout=5) as response:
                    expected[case] = json.load(response)
            assert ingestions == plans == []
            repair, sensor, restarted = (str(uuid4()) for _ in range(3))
            assert send("repair", repair, 1)[0] == 409
            assert send("repair", repair, 0, readings=[])[0] == 400
            assert send("repair", repair, 0)[1]["record"] == expected["repair"][0]
            assert send("sensor", repair, 0)[0] == 409
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: send("repair", repair, 1), range(2)))
            assert results[0] == results[1] == (200, dict(batch=1, total=6, record=expected["repair"][1]))
            assert ingestions == ["batch-2", "batch-12"] and plans == [0, 1]
            for index, previous in enumerate(expected["sensor"]):
                assert send("sensor", sensor, index)[1]["record"] == previous
            for index, previous in enumerate(expected["repair"][2:], 2):
                assert send("repair", repair, index)[1]["record"] == previous
            assert send("repair", repair, 6)[0] == 409
            assert send("repair", repair, 4)[1]["record"]["decision"]["outcome"] == "Repair"
            assert send("repair", restarted, 0)[1]["record"] == expected["repair"][0]
            assert send("repair", repair, 5)[1]["record"] == expected["repair"][5]
            assert plans == [0, 1, *range(5), *range(2, 6), 0]
            assert len(ingestions) == len(plans) == 12
        finally:
            server.shutdown()
            thread.join()
    assert before == {case: database.read_bytes() for case, database in databases.items()}


@pytest.mark.parametrize(("bind", "host", "origin", "status"), [
    ("0.0.0.0", "dolphin.example", "https://dolphin.example", 200),
    ("0.0.0.0", "localhost:8080", "http://localhost:8080", 200),
    ("0.0.0.0", "dolphin.example", "https://other.example", 403),
    ("127.0.0.1", "dolphin.example", "https://dolphin.example", 403),
])
def test_evidence_run_origin_with_public_and_local_binds(bind, host, origin, status):
    with make_server(0, host=bind, ai01_db=Path("unused.sqlite")) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/investigate/run",
            json.dumps(dict(case="repair", run=str(uuid4()), batch=0)).encode(),
            {"Content-Type": "application/json", "Host": host, "Origin": origin},
        )
        try:
            if status == 403:
                with pytest.raises(HTTPError) as forbidden:
                    urlopen(request, timeout=5)
                assert forbidden.value.code == status
                forbidden.value.close()
            else:
                with urlopen(request, timeout=5) as response:
                    assert response.status == status
                    assert json.load(response)["batch"] == 0
        finally:
            server.shutdown()
            thread.join()


def test_lab_reconstructs_the_threshold_and_matched_sham_control():
    at_bound = benchmark(.794, .973, .007)
    below = benchmark(.793, .973, .007)
    assert [at_bound["decision"]["outcome"], below["decision"]["outcome"]] == ["Repair", "Cannot assess"]
    selected = at_bound["decision"]["selection"]
    assert selected["dose"] == .5 and round(selected["reference_mm"]["high"], 3) == .794
    assert below["evidence"] == at_bound["evidence"]
    assert len(at_bound["conditions"]) == 4
    assert at_bound["control"]["evidence"]["revisions"][0]["state"] == "no_support"
