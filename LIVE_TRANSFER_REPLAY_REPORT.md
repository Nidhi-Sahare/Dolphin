# Live transfer decision replay

The local demo now exposes the validated transfer planner. A single replay follows the initial observations and diagnosis, introduction of a recorded target pilot, model and evidence reassessment, and the decision. The comparison preserves both the provisional recommendation and the transfer-qualified action.

## Verified scenarios

Each replay uses observable records from reviewed transfer trial 406000. Initial cost is 0.55 synthetic units in each case. Running the offered target check costs another 0.32, including when its evidence leaves the decision unchanged.

| Replay | Provisional | With pilot withheld | After target check |
|---|---|---|---|
| Consistent target response (`benign_target`) | Restore spring stiffness | Defer | Restore spring stiffness. The combined conditional efficacy bound is approximately [0.831, 1.0]. |
| Bench and target disagreement (`hidden_bench_bias`) | Restore spring stiffness | Defer | Defer. Target attainment conflicts with bench efficacy. The conflict is observable, while a compromised bench is an evaluator-only explanation. |
| Unresolved target response (`imprecise_target`) | Restore spring stiffness | Defer | Defer. Displacement reduction is unresolved at the declared uncertainty. |

In the archived matched-pilot and dose-dependence cases the full-dose outcomes differ despite identical acquired pilot traces. The same planner recommends repair in those cases. The unresolved replay uses a real, observable uncertainty failure. The demo leaves the matched cases in the research report because it cannot honestly demonstrate a runtime refusal on those inputs.

## Data flow and changed files

- `export_transfer_replay_fixtures.py` exports a fixed observable-only projection to `transfer_replay_fixtures.json`. The offline exporter imports the evaluator, while the running service loads the resulting observation, offer, and trust records without evaluator imports. The dataset carries no hidden world, oracle action, or realized reward. Regenerate in a scratch file with `OPENBLAS_NUM_THREADS=1 python export_transfer_replay_fixtures.py > /tmp/replay-fixtures.json` and compare it with the checked-in fixture.
- `causaltwin_replay.py` reconstructs typed observations and trust context. It calls the existing boundary planner on the initial evidence for the provisional recommendation and `acquire_transfer` on the requested prefix for the actual decision. The initial transfer invocation excludes the pilot offer, enrollment, and receipt. The target stage adds the offer, and the engine itself decides whether to acquire it. The JSON record distinguishes a collected measurement from one admitted by provenance checks and from a pilot that supports transfer. The posterior and provisional loss are for the initial independent diagnosis and action. The existing planner can expose rerun repair loss, while it does not return a complete rerun posterior or alternatives table.
- `causaltwin_server.py` serves the additive page at `/transfer`, `GET /api/transfer-scenarios` for labels, and `POST /api/transfer-replay` for the versioned replay. The POST body is exactly `{"scenario":"consistent","stage":"target"}`, with one of the listed scenario IDs and stage `initial` or `target`. Each call is independent and deterministic, so reset resubmits the initial stage. Clients cannot override observations, authorization metadata, budgets, or outcomes. Existing routes retain their request and response formats.
- `causaltwin_ui/transfer.html`, `causaltwin_ui/transfer.js`, `causaltwin_ui/demo.css`, and `causaltwin_ui/index.html` add an evidence timeline and navigation within the existing visual design. The frontend formats measurements and labels from the response, checks that the response corresponds to the requested stage, and saves the exact record. It does not implement policy gates. A failed target request keeps the earlier record visible and allows retry.
- `test_causaltwin_replay.py` and `causaltwin_transfer_smoke.cjs` test the staged workflow, exact archived transfer assessment parity, receipt rejection, unsupported client inputs, reset and repetition, display parity and browser failure recovery. `DEMO_README.md` gives the launch and walkthrough.

## Reproduction

Install dependencies using the repository requirements. Browser checks also need Node Playwright and a system Chromium or Playwright-managed Chromium.

```sh
python -m pip install -r requirements.txt -r requirements-owner-signatures.txt pytest==8.4.2
OPENBLAS_NUM_THREADS=1 python causaltwin_server.py --port 8765
```

In a second terminal from the repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 python -m pytest -q -p no:cacheprovider test_*.py -rxX
node --check causaltwin_ui/demo.js
node --check causaltwin_ui/transfer.js
CAUSALTWIN_CHROMIUM=/usr/bin/chromium node causaltwin_browser_smoke.cjs http://127.0.0.1:8765
CAUSALTWIN_CHROMIUM=/usr/bin/chromium node causaltwin_transfer_smoke.cjs http://127.0.0.1:8765
out=$(mktemp -d)
OPENBLAS_NUM_THREADS=1 python causaltwin_transfer_evaluation.py held_out "$out"
cmp "$out/held_out.jsonl.gz" transfer_validation_results/held_out.jsonl.gz
cmp "$out/held_out_summary.json" transfer_validation_results/held_out_summary.json
```

## Validation results

- The full Python suite passed 254 tests, including 15 new replay cases. The three historical transport cancellation tests remain expected failures.
- Both JavaScript syntax checks and both Chromium smoke tests passed. The original smoke covered scenario selection, evidence exclusion, changed assumptions, replay, and download. The transfer smoke covered all three staged workflows, displayed evidence and verdict parity with the response, reset, replay, simulated service failure and retry, record download, and narrow layout.
- The locked held-out and retrospective transfer evaluations were rerun in separate scratch directories. Both raw gzip files and both summary JSON files matched their committed counterparts byte-for-byte. To reproduce the retrospective check, substitute `archive` for `held_out` in both the command and filenames.

## Scope and limits

The replay is offline and synthetic. It uses a fixed modeled load, domain and pilot dose with a proportional extrapolation assumption. The receipt binds the simulated record to its supplied context. It cannot establish physical truth or rule out a full-dose response that agrees at the pilot dose. The original evaluator, planner implementations and benchmark outputs remain separate. No claim of continuous causal discovery, a validated digital twin or field deployment follows from this workflow.
