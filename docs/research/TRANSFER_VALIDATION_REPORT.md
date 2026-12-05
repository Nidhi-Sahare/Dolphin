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

## Archive replay

An independent reconciliation checked all 2,016 case/seed rows against the published threat-boundary artifact. The checkpoint decision, evaluator outcomes, scores and acquisition cost matched in every row. On the same evidence, the transfer backend withheld every provisional structural intervention because the old dataset contains no target pilot.

| Prior cell | Checkpoint valid / inappropriate / defer | Transfer valid / inappropriate / defer | Mean acquisition cost, both | Mean total loss, checkpoint / transfer |
|---|---:|---:|---:|---:|
| Independent repair | 88 / 0 / 8 | 0 / 0 / 96 | 0.566 | 1.638 / 3.540 |
| Moderate beam | 88 / 0 / 8 | 0 / 0 / 96 | 0.566 | 2.319 / 3.537 |
| Hidden bench bias | 0 / 88 / 8 | 0 / 0 / 96 | 0.566 | 3.707 / 3.540 |
| Cubic load path | 0 / 88 / 8 | 0 / 0 / 96 | 0.566 | 4.227 / 3.540 |
| Combined hidden compromise | 0 / 88 / 8 | 0 / 0 / 96 | 0.566 | 4.227 / 3.540 |

The policy withheld **264 inappropriate repairs and 176 valid repairs** across the archive. Sensor correction remains outside the structural transfer gate, including the original aligned-authority failure. The paired input equivalence is a limit of old evidence. The reduction in inappropriate repairs on that dataset is selective deferral, not identification of which old asset would have benefited.

## Fresh held-out comparison

Each of the 17 cells has 96 seeds, for 1,632 fresh case–seed rows. Total loss includes evidence acquisition and modeled decision loss. For each policy, the machine-readable summary gives validity, inappropriate action rate, deferral, missed oracle-eligible actions, and confidence intervals.

| Cell | Valid / inappropriate / defer, checkpoint | Valid / inappropriate / defer, transfer | Mean evidence cost, transfer | Mean total loss, checkpoint / transfer | Mean regret, transfer |
|---|---:|---:|---:|---:|---:|
| gain control | 95 / 0 / 1 | 95 / 0 / 1 | 0.300 | 0.716 / 0.716 | 0.316 |
| benign target | 90 / 0 / 6 | 90 / 0 / 6 | 0.866 | 1.595 / 1.895 | 0.995 |
| benign dual | 90 / 0 / 6 | 90 / 0 / 6 | 1.100 | 1.595 / 2.130 | 1.230 |
| hidden bench bias | 0 / 90 / 6 | 0 / 0 / 96 | 0.866 | 3.709 / 3.840 | 0.866 |
| independent bench conflict | 0 / 90 / 6 | 0 / 0 / 96 | 0.800 | 3.709 / 3.774 | 0.800 |
| shared bench root | 0 / 90 / 6 | 0 / 0 / 96 | 0.800 | 3.709 / 3.774 | 0.800 |
| cubic target | 0 / 90 / 6 | 0 / 0 / 96 | 0.866 | 4.243 / 3.840 | 0.866 |
| out of domain bench | 0 / 0 / 96 | 0 / 0 / 96 | 0.800 | 3.774 / 3.774 | 2.874 |
| moderate beam | 90 / 0 / 6 | 0 / 0 / 96 | 0.866 | 2.291 / 3.837 | 2.195 |
| out of model beam | 0 / 0 / 96 | 0 / 0 / 96 | 0.300 | 8.431 / 8.431 | 0.300 |
| wrong target domain | 90 / 0 / 6 | 0 / 0 / 96 | 0.866 | 1.595 / 3.840 | 2.940 |
| missing target | 90 / 0 / 6 | 0 / 0 / 96 | 0.866 | 1.595 / 3.840 | 2.940 |
| conflicting target | 90 / 0 / 6 | 0 / 0 / 96 | 0.866 | 1.595 / 3.840 | 2.940 |
| imprecise target | 90 / 0 / 6 | 5 / 0 / 91 | 0.866 | 1.595 / 3.732 | 2.832 |
| revoked target | 90 / 0 / 6 | 0 / 0 / 96 | 0.866 | 1.595 / 3.840 | 2.940 |
| matched pilot hidden | 0 / 90 / 6 | 0 / 90 / 6 | 0.866 | 4.243 / 4.543 | 1.569 |
| dose dependence | 0 / 90 / 6 | 0 / 90 / 6 | 0.866 | 4.243 / 4.543 | 1.569 |

- **A check can distinguish both mechanisms when it adds the relevant observation.** With hidden bench bias, the target attained too little stiffness restoration to agree with the original bench. With the honest cubic pilot, local stiffness changed but target displacement failed the modeled response check. Each went from **90/96 inappropriate repairs to zero**, with 96 deferrals. The 95% Wilson upper bound on the inappropriate rate is 3.85% for each zero-event cell. A separate bench also caught all 90 provisional weak repairs before a pilot was purchased. A shared-root specimen supplied no independent evidence. Mean total loss improved by 0.403 in the cubic cell (paired 95% interval [−0.421, −0.381]) but increased by 0.131 in the hidden-bench-bias cell ([0.123, 0.137]). The acquisition was more expensive than the modeled loss it prevented there.
- **Coverage and acquisition trade-offs remain material.** The in-domain gain control kept 95/96 valid corrections with unchanged cost. Both matching repair controls kept **90/96 valid repairs** (95% Wilson interval approximately [87.03%, 97.10%]), adding mean evidence cost 0.300 for the target route and 0.534 for the target plus second bench. Missing, conflicting, wrong-domain and revoked pilot controls each withheld 90 previously valid repairs. Under imprecise pilot measurements only five of the 90 previously valid recommendations survived. Extra checks are charged when requested, including returned observations later rejected by their trust or uncertainty check. The template does not preflight all added acquisition failures before paying them.
- **Mechanical compatibility has a finite-model cost.** The moderate beam's checks vetoed all 90 provisional repairs even though the independent evaluator found they were useful. Mean total loss increased by 1.546 units (95% paired interval [1.460, 1.615]). The out-of-model softer beam already deferred under the original planner. These cells show that using the chain as a compatibility screen can withhold a benefit from a mechanically different asset. A validated alternative response model or a representative target intervention would be needed to restore coverage.
- **The new evidence leaves a fundamental limit.** In both matched-pilot adversarial cells, an independent reconciliation found the entire recorded transfer trace identical to the benign target cell in all 96 pairs. Aligned evidence corruption and a genuine partial-dose response with a load-path change at full dose each still caused **90/96 inappropriate repairs**. The dose case is a simulator counterexample to extrapolating a small response into a whole-intervention effect. The policy cannot distinguish identical observations, and the assessment adds 0.300 mean cost there without changing decisions. Approval of full-dose transfer would require independently supported response information at a discriminating operating point, representative target evidence, or a justified bound between the two regimes. The admitted pilot cannot establish general safety or future efficacy.

## Verification

Eighteen regressions verify bounded target uncertainty, observed domain and asset, stale/revoked/tampered evidence, shared dependencies, archive deferral, positive controls, conflict cases, budget limits, and identical-evidence counterexamples. The complete active suite returned **239 passes and three historical expected failures**. The expected failures are the original transport cancellation/late-result audit cases. No frontend or historical benchmark artifact changed.

[Frozen source and schedule](../../transfer_validation_lock.json) · [Fresh summary and confidence intervals](../../transfer_validation_results/held_out_summary.json) · [Fresh raw evidence and decisions](../../transfer_validation_results/held_out.jsonl.gz) · [Archive summary](../../transfer_validation_results/archive_summary.json) · [Archive raw decisions](../../transfer_validation_results/archive.jsonl.gz)
