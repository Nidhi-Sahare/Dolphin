# Dolphin

Dolphin is an interactive bridge investigation that shows how synthetic evidence changes a decision and keeps the reasoning behind earlier recommendations available for review.

Start on **Overview**, then open **Investigation** and select **Apply next evidence batch**. Each batch runs through the Python planner, updates the causal graph and recommendation, and shows the recorded intervention and sham measurements.

- **Repair reconsidered.** The run starts at **Cannot assess**. A matched trial supports **Repair · dose 0.50**. Later evidence withdraws that support and changes the recommendation to **Defer**.
- **Decision Receipt.** After Defer, select the earlier Repair batch and open its receipt. The original evidence, bounds, and recommendation are still available. The later recheck shows why that same choice lost support.
- **Sensor correction.** Switch cases and advance its own evidence run. The discrepancy between the primary sensor and the independent reference falls after a matched correction trial, supporting **Correct sensor · dose 1.00**.
- **Planner lab.** Change the target or starting readings to see how the same bundled trial qualifies or falls short under different conditions.

These investigations use simulated bridge data. Their recommendations are for research demonstrations.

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
