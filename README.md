# Dolphin

Dolphin is a causal decision-support prototype for bridge monitoring. It uses simulated intervention trials to evaluate repair and sensor correction, shows how new evidence changes a recommendation, and preserves the reasoning behind each decision.

**[Try the live demo](https://saharenidhi.prod.page/)** · [Investigation](https://saharenidhi.prod.page/investigate) · [Planner lab](https://saharenidhi.prod.page/planner-lab)

## Try the demo

1. Open **Investigation** and apply evidence batches in **Repair reconsidered**. Watch the causal graph and recommendation change from **Cannot assess** to **Repair · dose 0.50** and then to **Defer**.
2. Reopen the earlier Repair batch and export its **Decision Receipt** to review the original evidence, modeled bounds, and later recheck.
3. Switch to **Sensor correction** and advance to **Correct sensor · dose 1.00**.
4. In **Planner lab**, lower the displacement target from **0.794 mm** to **0.793 mm** to see the recommendation change from **Repair** to **Cannot assess**.

The demo uses synthetic bridge data and evaluates a bounded set of causal links. Its recommendations are for research demonstrations.

## Run locally

From the repository root in PowerShell, set up the local environment once.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Run the following from the repository root. If the workspace uses a shared environment, set `$demoPython` to its Python executable instead.

```powershell
$demoPython = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$env:OPENBLAS_NUM_THREADS = '1'
$env:PYTHONUTF8 = '1'
$repairDb = Join-Path $env:TEMP ("dolphin-repair-" + [guid]::NewGuid() + ".sqlite")
$sensorDb = Join-Path $env:TEMP ("dolphin-sensor-" + [guid]::NewGuid() + ".sqlite")
Set-Location app
& $demoPython ai01_replay.py replay ai01_held_out.jsonl --db $repairDb
& $demoPython ai01_replay.py replay ai01_sensor_case.jsonl --db $sensorDb
& $demoPython causaltwin_server.py --investigation-db $repairDb --sensor-investigation-db $sensorDb
```

Open `http://127.0.0.1:8765/`. In **Investigation**, **Restart run** starts the selected live case again. **Saved replay** opens the matching read-only replay. In **Planner lab**, the bundled 0.50-dose trial qualifies at the 0.794 mm target. Set the target to 0.793 mm to see the recommendation change to **Cannot assess**.

## Run with Docker

Build and start the image from the repository root.

```sh
docker build --platform linux/amd64 -t dolphin:local .
docker run --rm -p 127.0.0.1:8080:8080 dolphin:local
```

Open `http://127.0.0.1:8080/`. The [Dockerfile](Dockerfile) builds both SQLite replays from the bundled evidence. The [startup script](app/docker_start.py) serves Overview (`/`), Investigation (`/investigate`), and Planner lab (`/planner-lab`) on `0.0.0.0`. Set `PORT` to override `8080` and map the corresponding container port.

## Run the tests

From the repository root, use the same Python environment as the server.

```powershell
$demoPython = (Resolve-Path '.\.venv\Scripts\python.exe').Path
& $demoPython -m pip install pytest==8.4.2
$env:OPENBLAS_NUM_THREADS = '1'
Set-Location app
& $demoPython -m pytest -q
```

With the live server running, open a second PowerShell window at the repository root. Use Node.js and a local Playwright installation. These commands install Playwright into a temporary directory and run the existing smoke test in Edge.

```powershell
$browserTools = Join-Path $env:TEMP ('dolphin-browser-' + [guid]::NewGuid())
npm install --prefix $browserTools playwright
$env:NODE_PATH = Join-Path $browserTools 'node_modules'
$env:CAUSALTWIN_CHROMIUM = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
Set-Location app/tests
node .\ai01_run_smoke.cjs http://127.0.0.1:8765 canvas
```

Use `webgl` for the WebGL renderer. The smoke test covers both live cases, receipt reopening and export, saved replay, and Planner lab.

## Earlier demos

From `app/`, run `python causaltwin_server.py` to open the original structural investigation at `/` and the staged transfer replay at `/transfer`. To start the decision ledger, run `python structural_transfer_demo.py --db <new-database> add bay-a --scope demo --stage target`, then `python causaltwin_server.py --history-db <new-database>`. Use the same database path in both commands. The ledger opens at `/`, and the structural investigation stays at `/investigation`.

With the matching server running, run `causaltwin_browser_smoke.cjs`, `causaltwin_transfer_smoke.cjs`, or `decision_ledger_smoke.cjs` with Node from `app/tests/`, passing the server URL. For the ledger smoke test, also register `bay-defer`, `bay-unchanged`, `bay-invalid`, and `bay-missing` in separate scopes in the fresh database. The [archived walkthrough](https://github.com/Nidhi-Sahare/Dolphin/blob/e2864607980f114061c4eeec77372da82d360580/DEMO_README.md) describes these cases.

## Research

The [research archive](https://github.com/Nidhi-Sahare/Dolphin/blob/2cd38e0ad41608b3cbfca3a77d61dbca11286c01/docs/research/README.md) contains the earlier reports, benchmark instructions, and links to the original result exports. Use the [archived source snapshot](https://github.com/Nidhi-Sahare/Dolphin/tree/2cd38e0ad41608b3cbfca3a77d61dbca11286c01) to reproduce the broader research experiments.
