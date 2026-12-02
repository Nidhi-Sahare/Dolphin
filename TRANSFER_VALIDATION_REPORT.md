# SwarmMind intervention transfer validation

## Baseline and failure mechanism

The starting working tree was clean at `380662dd7580f0dc6cb5b6961734a8fbe7145dd8`. From the original checkpoint, the full active suite returned 221 passes and three historical expected failures. Running the locked threat-boundary evaluation reproduced all 2,016 raw rows and its summary byte-for-byte.

Both prior failures had **88/96 inappropriate repairs**. In hidden bench bias, the measured bench pre/post stiffness implied strong restoration even though the asset's achievable efficacy was much lower. In the cubic case, local restoration could occur while the asset's measured displacement followed a different load path. The original acquisition policy stopped after a provisional repair became eligible. The bench record alone verified neither attainable change on the asset nor the effect of that change on its response. Every old paired seed had identical admitted measurements, acquisition sequence and model forecasts to the positive repair case. Those inputs supplied no way to distinguish the worlds. [Threat boundary audit](THREAT_BOUNDARY_REPORT.md)

## Observable transfer assessment

The new additive entry point is `causaltwin_transfer.acquire_transfer`. The old backend and all locked source files are preserved. The additional assessment is applied to provisional **structural** interventions. Sensor correction remains a separate decision.

1. The existing boundary and planner must already admit an operating-domain bench result and support a repair under modeled utility and response constraints. Bench specimen and asset loading, temperature, mass, stiffness, forcing frequency and method must fit the declared transfer domain. A qualification does not acquire authority merely because it was received.
2. If a separate bench option is advertised, acquire it and check acquisition identity, source/authority, calibration validity, receipt binding, freshness, disjoint dependencies, method and domain. An overlapping interval can survive the check. Disjoint intervals, unavailable observations or shared roots defer. A repeat in another record from the same underlying path provides no independent corroboration.
3. Require a simulated, reversible target pilot on the same named asset, action and operating point. It observes local stiffness and clean displacement before and after a **25% proportional dose** of the process. The evaluator uses distinct noise streams and the planner receives the committed pre/post observations. The pilot is a modeling instrument. The code provides no authorization, procedure or validation to perform it on a physical asset.
4. Check the observed baseline and reduction against the chain response from the measured stiffness intervals. Sample lower/central/upper stiffness values in the plausible finite mechanical models. Require compatible displacement intervals in at least one plausible model and a positive lower bound on observed reduction. This is a consistency check, with no claim to enclose all interior or omitted responses. The measurements' bounded-error widths, rather than an empirically tuned residual threshold, determine the overlap.
5. Infer target restoration at that dose and divide by the declared dose fraction under the **proportional-dose assumption**. Propagate before/after measurement bounds and add a 0.05 efficacy allowance matching the existing bench transfer allowance. Require overlap with the admitted bench ranges. Re-run the robust planner with their conservative hull, retaining plausible-model utility/constraint vetoes at lower/central/upper efficacy. If any required piece is absent, conflicting or out of scope, defer and expose the reason. The pilot sensor and bench instruments are assumed independently operated and correct when admitted.

Agreement under these tests establishes conditional consistency only. A hidden common measurement or authority failure can align bench and pilot records. Genuine agreement at a partial dose leaves unobserved dose-dependent behavior at full intervention. The paired adversarial cases deliberately preserve these limits. The policy has template acquisition and a 1.25 total budget. It buys the optional bench check first, so a conflict can stop a later target check. Spent acquisition cost is accounted separately from the final intervention decision. No exact value-of-information or continuous transfer guarantee is claimed.

## Locked evaluation

The archive replay applies the policy to the existing 21 threat-boundary cells, seeds 396000–396095, with **exactly the original available observations**. The new evaluation uses 16 development seeds per cell (405000–405015) and 96 held-out seeds per cell (406000–406095). The frozen sources, cell map, budget, and pilot assumption are in `transfer_validation_lock.json`. Paired streams use the existing length-prefixed SHA-256/PCG64 scheme. Additional check costs are 0.32 for the target pilot and 0.25 for the independent bench. The checkpoint policy runs on the original offers and never sees the extra data. The evaluator exclusively creates simulated worlds, observation responses and oracle outcomes. The backend consumes only records, availability, and declared protocol metadata.

An active intervention is valid when it satisfies the original physical or sensor criteria and beats deferral on realized loss by 0.10 or more. Regret is realized total loss, including acquisition, relative to the gate-compliant truth oracle without acquisition cost. We also report the probability of deferring when that oracle would act, which captures the cost of lost action coverage. The table below uses descriptive per-cell Wilson rates and source data include 3,000 within-cell paired bootstrap draws for cost and loss deltas. No thresholds or gates were adjusted after the final held-out results.

## Reproduction

Use Python 3.12, pinned project dependencies, and pytest 8.4.2. Run from the repository root with a fresh output directory.

```sh
export OPENBLAS_NUM_THREADS=1
python -m pytest -q test_*.py -rxX
python causaltwin_boundary_evaluation.py held_out /tmp/transfer-baseline-repro
cmp /tmp/transfer-baseline-repro/held_out.jsonl.gz threat_boundary_results/held_out.jsonl.gz
cmp /tmp/transfer-baseline-repro/held_out_summary.json threat_boundary_results/held_out_summary.json
python causaltwin_transfer_evaluation.py development /tmp/transfer-development
python causaltwin_transfer_evaluation.py archive /tmp/transfer-repro
python causaltwin_transfer_evaluation.py held_out /tmp/transfer-repro
for split in archive held_out; do
  cmp "/tmp/transfer-repro/${split}.jsonl.gz" "transfer_validation_results/${split}.jsonl.gz"
  cmp "/tmp/transfer-repro/${split}_summary.json" "transfer_validation_results/${split}_summary.json"
done
```
