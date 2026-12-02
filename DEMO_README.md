# SwarmMind CausalTwin demo

An evidence-to-decision lab for one synthetic bridge bay. The page runs locally, uses a Python backend, and requires no network service. The previous research checkpoints remain in the repository history.

## Run locally

Use Python 3.12 and the pinned NumPy dependency. Run the server from the repository root, then visit `http://127.0.0.1:8765` in a browser.

```sh
python -m pip install -r requirements.txt
OPENBLAS_NUM_THREADS=1 python causaltwin_server.py
```

Supply `--port` for a different port. The server binds to loopback. Four public scenarios load through the API. Unchecking a channel marks it unreliable for the new calculation. The interpretation, model preferences, probabilities, tables and replay all use server results. Download Trace saves the input controls, evidence ledger, posterior updates, per-model constraints, uncertainty and chosen action. Submit the saved `inputs` object to `POST /api/decision` to replay the same calculation. No synthetic agent traffic is displayed.

## Live demo script

1. Open **Sensor fault**. Point to the frequency, displacement reference and gain check. Compare the displayed frequency change with the zero clean-displacement change under gain correction.
2. Switch to **Stiffness loss**. The decision favors restoring spring stiffness. Open **Compare by model** and show that both declared models predict improvement at the same 1,000 N load. Look at the different response estimates and the cost.
3. Change **Alternate repair efficacy** from 85% to 20% and recalculate. The nominal model favors restoration, the alternate model prefers defer, and the robust gate returns **Defer and request evidence**. The observation panel did not change. Pre-action observations cannot establish how effective the intervention will be.
4. Use **Previous** in the replay to show the evidence-to-posterior progression, then **Next** to return to the model preferences. Download the trace.
5. Close with the held-out results, including the misleading-evidence and weak-repair failures. Explain that this is a simulator and that dynamic causal discovery is outside the implemented AI-01 scope.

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

```sh
CAUSALTWIN_CHROMIUM=/usr/bin/chromium node causaltwin_browser_smoke.cjs http://127.0.0.1:8765
```

[Model assumptions](MODEL_ASSUMPTIONS.md) · [Evaluation](EVALUATION_REPORT.md)
