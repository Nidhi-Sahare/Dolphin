import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from causaltwin_server import Handler, ThreadingHTTPServer, calculate


@pytest.fixture
def server():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}"
        finally:
            httpd.shutdown()
            thread.join()


def request(base, payload):
    return urlopen(Request(base+"/api/decision", data=json.dumps(payload).encode(),
                           headers={"Content-Type": "application/json"}), timeout=5)


def test_assets_scenarios_decision_and_exact_replay(server):
    for path, mime in (("/", "text/html"), ("/demo.css", "text/css"), ("/demo.js", "text/javascript")):
        with urlopen(server+path, timeout=5) as response:
            assert response.headers.get_content_type() == mime
            assert response.read()
    with urlopen(server+"/api/scenarios", timeout=5) as response:
        assert set(json.load(response)) == {"sensor", "structural", "both", "ambiguous"}
    with request(server, {"scenario": "structural", "efficacy": .20}) as response:
        result = json.load(response)
    assert result["replay"]["decision"] == "defer"
    assert result == calculate(result["inputs"])


def test_malformed_requests_and_unrecognized_routes(server):
    for payload in ({"scenario": []}, {"efficacy": float("nan")}, {"hidden": [{}]}, {"truth": "unknown"}):
        with pytest.raises(HTTPError) as e:
            request(server, payload)
        assert e.value.code == 400
        e.value.close()
    with pytest.raises(HTTPError) as e:
        urlopen(server+"/bridge.py", timeout=5)
    assert e.value.code == 404
    e.value.close()
