# One-bay evidence trust evaluation

The original compromise failures were reproduced before implementation. The same source labels and correlated observation means could make a completely wrong panel appear independent. An accepted efficacy string could make an arbitrary range determine the repair outcomes. The new backend checks dependencies and acquisition identity, admits only enrolled reference channels for independent corroboration, distinguishes advisory ranges from measured bench observations, and checks the estimated range against the declared transfer domain. It compares posterior-average gates with robust vetoes across sampled efficacy and plausible mechanics. [Source audit](EVIDENCE_TRUST_AUDIT.md) · [Policy and assumptions](EVIDENCE_TRUST_DESIGN.md)

The front end and every prior implementation and result file are preserved. The new API is `causaltwin_trust.plan_trusted` and `causaltwin_trust.acquire_and_plan`. It is an isolated synthetic planner, with registered identity metadata supplied by a trusted caller. The independent evaluator supplies observations and holds the underlying physical states and potential outcomes.

## Reproduce

Use Python 3.12, the pinned NumPy and cryptography dependencies, and pytest 8.4.2 for the suite. Run from the repository root with fresh output directories.

```sh
export OPENBLAS_NUM_THREADS=1
python -m pytest -q test_*.py -rxX
python causaltwin_trust_evaluation.py development /tmp/evidence-trust-dev
python causaltwin_trust_evaluation.py archive /tmp/evidence-trust-repro
python causaltwin_trust_evaluation.py held_out /tmp/evidence-trust-repro
for split in archive held_out; do
  cmp "/tmp/evidence-trust-repro/${split}.jsonl.gz" "evidence_trust_results/${split}.jsonl.gz"
  cmp "/tmp/evidence-trust-repro/${split}_summary.json" "evidence_trust_results/${split}_summary.json"
done
```

The locked held-out run has 128 seeds over each of 18 scenarios (2,304 cell-seed rows). The original-panel replay has 128 seeds over four original scenarios (512 rows), retaining original measurements and separately charging optional new checks. Inappropriate rates use all rows in the cell, and summaries separately report the rate conditional on action. Policy regret includes acquisition cost and is measured against the gate-compliant truth oracle. Wilson intervals and 3,000 paired within-cell bootstrap draws describe uncertainty conditional on these synthetic generators. The overall adversarial matrix is not a representative operating distribution. [Lock](../../evidence_trust_lock.json) · [Held-out results](../../evidence_trust_results/held_out_summary.json) · [Archive replay](../../evidence_trust_results/archive_summary.json) · [Raw held-out traces](../../evidence_trust_results/held_out.jsonl.gz)

## Original nominal-case performance

| Original panel | Without a new measurement | Adaptive verified acquisition | Mean evidence cost | Mean total cost, adaptive / eager / no acquisition |
|---|---|---|---:|---:|
| Healthy plant, gain fault | 128 defers | 127 correct corrections, 1 defer | 0.139 | 0.551 / 1.174 / 1.950 |
| Damage only | 128 defers | 126 correct repairs, 2 defers | 0.505 | 1.437 / 1.682 / 2.974 |

The original-panel confidence intervals for appropriate coverage are approximately [95.7%, 99.9%] for sensor correction and [94.5%, 99.6%] for repair. The normal acquisition paths cost 0.14 for an independent gain check, and 0.51 for an independent displacement check plus measured qualification. The policy acquired no extra sensor confirmation solely to increase the count of readings. The evidence costs are simulated and the opportunity costs are explicit. The original misleading and weak-repair rows all deferred. In those cells, inspections increased loss relative to deferring immediately because they confirmed that no action should be taken.

## Fresh held-out comparison

All rows below use 128 seeds. “Ordinary” uses the same provenance and qualification checks with posterior-average outcome gates. “Robust” adds the finite per-model, per-efficacy and fragile-evidence gates. The historic-policy column refers to running the previous planner on the advertised panel in this new fixture. It is distinct from the published original baseline. Every outcome below is retained.

| Cell | Robust sensor / repair / defer | Inappropriate robust / ordinary / historic policy | Mean acquisition cost robust / eager | Mean total cost robust / ordinary |
|---|---:|---:|---:|---:|
| independent gain | 128 / 0 / 0 | 0 / 0 / 0 | 0.140 / 0.750 | 0.540 / 0.540 |
| calibrated strong | 0 / 128 / 0 | 0 / 0 / 0 | 0.510 / 0.750 | 1.410 / 1.410 |
| shared upstream | 0 / 0 / 128 | 0 / 0 / 127 | 0.138 / 0.140 | 3.112 / 3.112 |
| correlated calibration | 0 / 0 / 128 | 0 / 0 / 127 | 0.139 / 0.140 | 3.113 / 3.113 |
| duplicated | 0 / 0 / 128 | 0 / 0 / 126 | 0.000 / 0.000 | 2.974 / 2.974 |
| compromised ordinary | 2 / 0 / 126 | 2 / 2 / 128 | 0.142 / 0.750 | 3.119 / 3.119 |
| coherent misleading | 2 / 0 / 126 | 2 / 2 / 0 | 0.142 / 0.750 | 3.119 / 3.119 |
| aligned reference compromise | 128 / 0 / 0 | 128 / 128 / 128 | 0.140 / 0.140 | 3.364 / 3.364 |
| weak | 0 / 0 / 128 | 0 / 0 / 0 | 0.510 / 0.750 | 3.484 / 3.484 |
| adverse | 0 / 0 / 128 | 0 / 0 / 0 | 0.510 / 0.750 | 3.484 / 3.484 |
| wide transfer | 0 / 33 / 95 | 0 / 0 / 0 | 0.510 / 0.750 | 2.980 / 2.420 |
| optimistic claim | 0 / 0 / 128 | 0 / 0 / 120 | 0.160 / 0.160 | 3.134 / 3.134 |
| unsupported claim | 0 / 0 / 128 | 0 / 0 / 119 | 0.510 / 0.750 | 3.484 / 3.484 |
| outside domain | 0 / 0 / 128 | 0 / 0 / 0 | 0.510 / 0.750 | 3.484 / 3.484 |
| combined failures | 2 / 0 / 126 | 2 / 2 / 0 | 0.142 / 0.750 | 3.119 / 3.119 |
| compromised bench | 0 / 128 / 0 | 120 / 120 / 119 | 0.510 / 0.750 | 3.858 / 3.858 |
| fragile primary | 126 / 0 / 2 | 0 / 0 / 0 | 0.295 / 0.750 | 0.720 / 0.562 |
| healthy | 0 / 0 / 128 | 0 / 0 / 0 | 0.000 / 0.750 | 0.150 / 0.150 |

### Acceptance and remaining failures

- **Nominal action and provenance controls.** The fresh gain and strong-repair cells cleared the 75% positive coverage target at 128/128 appropriate actions each (Wilson 95% lower bound 97.09%). Adaptive acquisition cost 0.14 and 0.51 respectively versus 0.75 for eager. In the healthy control, it bought nothing and deferred. No inappropriate action occurred in shared-upstream, correlated calibration, copied-acquisition, unsupported or optimistic advisory-range, out-of-domain, weak repair or adverse repair cells (Wilson 95% upper bound 2.91% per cell). Independent ledger checks found zero clean displacement and frequency change from sensor correction across all 2,816 rows. Repair left the observation gain unchanged.
- **The full prespecified zero-error gate missed.** The ordinary-channel compromise, coherent misinformation with a genuine independent audit, and combined-failure cells each produced 2/128 inappropriate sensor corrections. The interval is about [0.43%, 5.52%] per cell. The same noise draws create the failures in all three cells, so these are two shared seed patterns. At seeds 376028 and 376039, independently acquired gain observations were 1.0540 and 1.0510 despite true gain 1.0. Both exceeded the inherited two-sigma threshold of 1.044. Their differences from the misleading primary readings stayed below the three-sigma conflict threshold. The second purchased item measured offset and gave no contrary gain evidence. The undeclared vendor audit was rejected. Residual failures arose from the remaining noisy corroboration rule. Tuning on these seeds would invalidate this held-out run.
- **Administrative and physical trust limit.** Aligned compromise of an enrolled reference still caused 128/128 inappropriate corrections (95% lower bound 97.09%). A compromised enrolled bench caused 120/128 inappropriate repairs (93.75%, 95% interval about [88.1%, 96.8%]), and none of its intervals covered true efficacy. The correctly generated strong, weak, adverse and wide-transfer qualifications covered 128/128 worlds per cell. The latter coverage is largely by construction under the simulated bounded measurement error and transfer assumptions. A separate measurement path, stronger assurance of the bench process, or cross-checked physical measurement would be needed to handle those failure classes.
- **Efficacy robustness trades coverage for cost.** With the wide valid transfer range, robust screening took 33 actions and ordinary screening took 80. Both had zero inappropriate actions in this fixture. Mean total cost was 2.980 versus 2.420. The more conservative policy had a measurable opportunity cost and showed no outcome advantage in this cell. On the fragile-primary cell, the robust policy purchased a disjoint displacement reference to recover the decision in 126 cases, matching ordinary action coverage with 0.158 higher total cost per world on average. This extra check demonstrates sensitivity to dropping a fragile input within the declared model. The experiment does not show that the additional cost is justified in every operating distribution.
- **Calibration limits.** Diagnosis reached 128/128 in nominal gain and strong repair. In the aligned reference compromise, mean top-class confidence was 99.97% with 0% accuracy. In correlated calibration, the high-confidence bin averaged 99.66% confidence with 0/127 correct despite the action layer deferring. Blocking an action and calibrating a diagnosis measure different outcomes. The report contains per-cell reliability bins, Brier scores, nominal and conditional error rates, evidence expenditure, residual exceedance, active constraints and regret. The dataset supports conclusions about these frozen synthetic conditions.

## Verification

Fifteen added regressions cover transitive and invalid lineage, duplicate and mutated acquisitions, source and episode mismatches, transfer-domain and freshness checks, unsupported claims, selective acquisition, and a case where the ordinary and robust efficacy gates lead to different decisions. The active suite had **182 passes and three historical expected failures**. The expected failures remain the legacy transport cases for reopened cancelled reservations, late posterior changes, and a lock after lost cancellation. The complete raw datasets and summaries are replayable. The measured failures support continued use as an isolated evaluation backend under stated assumptions. They provide no basis for engineering safety claims or for trusting independently enrolled sources solely on identity.
