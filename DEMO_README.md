# Dolphin

Causal decision support for bridges. Dolphin runs locally on synthetic evidence and requires no network service.

## Open the bridge investigation

Open PowerShell in `Dolphin_site`. In the Windows workspace, the shared Python environment is in the parent folder:

~~~powershell
$demoPython = (Resolve-Path '..\.venv\Scripts\python.exe').Path
$env:OPENBLAS_NUM_THREADS = '1'
$env:PYTHONUTF8 = '1'
$investigationDb = Join-Path $env:TEMP ("dolphin-" + [guid]::NewGuid() + ".sqlite")
$sensorDb = Join-Path $env:TEMP ("dolphin-sensor-" + [guid]::NewGuid() + ".sqlite")
& $demoPython ai01_replay.py replay ai01_held_out.jsonl --db $investigationDb
& $demoPython ai01_replay.py replay ai01_sensor_case.jsonl --db $sensorDb
& $demoPython causaltwin_server.py --investigation-db $investigationDb --sensor-investigation-db $sensorDb
~~~

For a standalone checkout, create and install the local environment once.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Then use `.\.venv\Scripts\python.exe` in place of `..\.venv\Scripts\python.exe` in the launch commands.

Open **http://127.0.0.1:8765/** in Edge or Chrome. **Explore the investigation** opens **/investigate**, where **Evidence run** starts with the initial readings. Select **Apply next evidence batch** once per trial. The graph and recommendation update from the Python engine, and the trial plot shows recorded intervention and sham readings. Select any computed batch to inspect its receipt. In **Repair reconsidered**, apply all batches, return to **Repair · dose 0.50**, and open the receipt to view the later recheck. Switch to **Sensor correction** for its own run and discrepancy chart. **Restart run** starts the selected investigation again. Runs live in server memory. Select **Saved replay** to inspect the precomputed, read-only database instead.

**/planner-lab** reconstructs the synthetic threshold benchmark using the bundled 0.50-dose repair trial and an editable planning reading (reference 0.973 mm, channel discrepancy 0.007 mm). The 0.794 mm modeled upper bound qualifies at a 0.794 mm target. At a 0.793 mm target that dose misses, and the untested links leave the recommendation at Cannot assess. The operating-condition grid varies the starting readings at the same fixed setup. Expanding the benchmark inputs shows the exact trial and engine outputs. The 0.749 mm live repair bound and its hypothetical target checks remain in the investigation receipt.

## Open the structural investigation

Use Python 3.12 and the pinned NumPy dependency. Run the server from the repository root, then visit `http://127.0.0.1:8765` in a browser.

```sh
python -m pip install -r requirements.txt
OPENBLAS_NUM_THREADS=1 python causaltwin_server.py
```

Supply `--port` for a different port. The server binds to loopback. Four public scenarios load through the API. Unchecking a channel marks it unreliable for the new calculation. The interpretation, model preferences, probabilities, tables and replay all use server results. Download Trace saves the input controls, evidence ledger, posterior updates, per-model constraints, uncertainty and chosen action. Submit the saved `inputs` object to `POST /api/decision` to replay the same calculation. No synthetic agent traffic is displayed.

## Decision ledger on Windows

From the repository root, use the configured Python environment with NumPy installed. For a fresh run in PowerShell:

```powershell
$demoPython = (Resolve-Path '..\.venv\Scripts\python.exe').Path
$ledgerDb = Join-Path $env:TEMP ('dolphin-ledger-' + [guid]::NewGuid() + '.sqlite')
& $demoPython structural_transfer_demo.py --db $ledgerDb add bay-a --scope demo --stage target
& $demoPython causaltwin_server.py --history-db $ledgerDb
```

Open `http://127.0.0.1:8765/` in Edge. With the new `bay-a` database, the landing page opens The Fork. Use `/investigation` for Structural investigation or `/decision-history/open` to open a different case. Enter a corrected after-pilot reading and uncertainty, then choose **Reassess**. The pending correction is stored before the worker evaluates it. Filmstrip links switch the recorded view within the page. `/decision-history/viewer?case=bay-a` opens the previous read-only study-bay view.

The Fork shows recorded modeled displacement ranges by action. The separate pilot marker shows the measured after-pilot reading. The figure exaggerates plotted displacement by ×6,000 and uses illustrative geometry. The pilot check compares before-pilot displacement and pilot reduction with per-variant envelopes, using the compatibility flags saved by the planner. Use the timeline to scrub the scene locally. Create a fresh database to see the ranges. The Fork shows unavailable for records created before range capture.

The ledger uses local HTML, CSS and JavaScript and falls back to Canvas if WebGL is unavailable. To run `decision_ledger_smoke.cjs`, use a local Playwright installation and set `CAUSALTWIN_CHROMIUM` to the Edge executable. Register `bay-a`, `bay-defer`, `bay-unchanged`, `bay-invalid` and `bay-missing` in separate scopes in a fresh database before starting the server. Set `CAUSALTWIN_NO_WEBGL=1` to run the check with WebGL disabled. The local tag `swarmmind-layer-1-known-good` identifies the Layer 1 fallback.

## Transfer decision replay

Open `http://127.0.0.1:8765/transfer` or select **Transfer decision replay** in the original page header.

1. Start with **Consistent target response**. Read the structural diagnosis and compare the provisional stiffness repair with the current defer decision. The bench test supplies an efficacy estimate, while the target reading is still withheld.
2. Select **Run target-asset check** to introduce the recorded 25% pilot. Inspect its displacement, stiffness, uncertainty and dependencies. The planner reassesses the same initial evidence plus the pilot and supports the repair under its declared protocol. The modeled full-dose efficacy hull is approximately 83–100%.
3. Switch to **Bench and target disagreement**. This replay starts with the same initial evidence. The pilot's measured attainment conflicts with the bench efficacy estimate, so the planner defers.
4. Switch to **Unresolved target response**. The target displacement reading is too imprecise to establish a positive reduction. The planner again defers. A compatible pilot would still leave full-dose extrapolation as an assumption.
5. Use **Reset replay** to withhold the target evidence again. **Download replay record** saves the exact API record. Send its `inputs` object to `POST /api/transfer-replay` to reproduce it.

These are fixed synthetic traces selected for demonstration. The matched-pilot and dose-dependence trials in the research archive can look identical to the consistent case despite differing full-dose outcomes. This interface demonstrates model-conditioned intervention choice and abstention on observable conflicts or insufficient evidence. The original bridge intervention lab remains available at `/`. [Implementation and API](docs/research/LIVE_TRANSFER_REPLAY_REPORT.md) · [Transfer research](docs/research/TRANSFER_VALIDATION_REPORT.md)

## Original demo script

1. Open **Sensor fault**. Point to the frequency, displacement reference and gain check. Compare the displayed frequency change with the zero clean-displacement change under gain correction.
2. Switch to **Stiffness loss**. The decision favors restoring spring stiffness. Open **Compare by model** and show that both declared models predict improvement at the same 1,000 N load. Look at the different response estimates and the cost.
3. Change **Alternate repair efficacy** from 85% to 20% and recalculate. The nominal model favors restoration, the alternate model prefers defer, and the robust gate returns **Defer and request evidence**. The observation panel did not change. Pre-action observations cannot establish how effective the intervention will be.
4. Use **Previous** in the replay to show the evidence-to-posterior progression, then **Next** to return to the model preferences. Download the trace.
5. Close with the held-out results, including the misleading-evidence and weak-repair cases. Structural investigation compares declared models on synthetic evidence.

## Reproduction

```sh
python -m pip install -r requirements.txt -r requirements-owner-signatures.txt pytest==8.4.2
OPENBLAS_NUM_THREADS=1 python -m pytest -q test_*.py -rxX
OPENBLAS_NUM_THREADS=1 python causaltwin_evaluation.py development /tmp/causaltwin-development-repro
OPENBLAS_NUM_THREADS=1 python causaltwin_evaluation.py held_out /tmp/causaltwin-heldout-repro
cmp /tmp/causaltwin-heldout-repro/held_out.jsonl.gz causaltwin_results/held_out.jsonl.gz
cmp /tmp/causaltwin-heldout-repro/held_out_summary.json causaltwin_results/held_out_summary.json
python causaltwin_verify.py /tmp/causaltwin-heldout-repro/held_out.jsonl.gz | cmp - causaltwin_results/negative_control_checks.json
```

Use a fresh output directory for each run. Held-out runs require the committed planner, simulator, evaluator hashes and seed schedule. The raw gzip contains per-world traces and hidden truth for scoring only. Test browser interaction with the running demo and a locally installed Node Playwright package and Chromium. Install Playwright into a scratch directory and set `NODE_PATH` to its `node_modules` if needed. Use `CAUSALTWIN_CHROMIUM` for a system Chromium binary.

In the Windows workspace, run the browser check from `Dolphin_site` in a second PowerShell window:

```powershell
$env:NODE_PATH = (Resolve-Path '..\Dolphin_edge_tools\node_modules').Path
$env:CAUSALTWIN_CHROMIUM = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
node .\ai01_run_smoke.cjs http://127.0.0.1:8765 canvas
```

```sh
CAUSALTWIN_CHROMIUM=/usr/bin/chromium node causaltwin_browser_smoke.cjs http://127.0.0.1:8765
CAUSALTWIN_CHROMIUM=/usr/bin/chromium node causaltwin_transfer_smoke.cjs http://127.0.0.1:8765
```

[Model assumptions](docs/research/MODEL_ASSUMPTIONS.md) · [Evaluation](docs/research/EVALUATION_REPORT.md)
