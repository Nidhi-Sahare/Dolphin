# SwarmMind decision reliability results

This checkpoint adds an evidence-qualified backend for the synthetic one-bay system. It preserves the original demo, planner, benchmark outputs, historical algorithms and failure traces. The frozen frontend still uses the original planner. The new backend is available through `causaltwin_reliability.plan_reliable`, and the independent evaluation calls that entry point directly.

The baseline was first reproduced byte for byte. The old planner gave the same answer to indistinguishable observation panels with different hidden causes or intervention effects. Its cost and constraint calculations agreed with the documented finite model. The decisive problems were missing support for shared-source failure and a repair model set containing only optimistic efficiencies. The new backend requires independent corroboration for intervention, guards against source conflicts, exposes insufficient evidence and an explicit unsupported class, and propagates a separate finite efficacy envelope through the expected cost and action gates. [Source-level findings and minimal reproductions](DECISION_RELIABILITY_AUDIT.md) · [Design and assumptions](DECISION_RELIABILITY_DESIGN.md)

## Reproduction

Run these commands from the repository root with Python 3.12 and the pinned dependencies in `requirements.txt` and `requirements-owner-signatures.txt`. The active test command additionally needs pytest 8.4.2. Each evaluation invocation requires fresh output filenames.

```sh
export OPENBLAS_NUM_THREADS=1
python -m pytest -q test_*.py -rxX
python causaltwin_evaluation.py held_out /tmp/causaltwin-original-repro
cmp /tmp/causaltwin-original-repro/held_out.jsonl.gz causaltwin_results/held_out.jsonl.gz

python causaltwin_reliability_evaluation.py development /tmp/causaltwin-reliability-dev
python causaltwin_reliability_evaluation.py archive /tmp/causaltwin-reliability-repro
python causaltwin_reliability_evaluation.py held_out /tmp/causaltwin-reliability-repro

reference=$(mktemp -d)
git -c core.autocrlf=false archive --format=tar 06bc2f7d48f89f75027deee39b8e7d84d4b1b17f reliability_results | tar -xf - -C "$reference"
for part in archive held_out; do
  cmp "/tmp/causaltwin-reliability-repro/${part}.jsonl.gz" "$reference/reliability_results/${part}.jsonl.gz"
  cmp "/tmp/causaltwin-reliability-repro/${part}_summary.json" "$reference/reliability_results/${part}_summary.json"
done
```

For a shallow clone or a source download, use the individual export links below to retrieve the comparison files.

| Evaluation | Summary | Raw traces |
| --- | --- | --- |
| Original-panel replay | [Archive summary](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/reliability_results/archive_summary.json) | [Archive traces](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/reliability_results/archive.jsonl.gz) |
| Held-out evaluation | [Held-out summary](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/reliability_results/held_out_summary.json) | [Held-out traces](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/reliability_results/held_out.jsonl.gz) |

The new suites retain evidence, supplied qualification, scored actions and hidden evaluator outcomes for every seed. Confidence intervals are conditional on the simulated cell definitions. The replay of known original failures is a regression check. New held-out cells use separate seeds, a locked schedule and unmodified policy following development. [Evaluation lock](../../reliability_evaluation_lock.json)

## Original-panel replay

On the unchanged 1,408 original inputs, inappropriate recommendations fell from **271 to zero**. Both priority failure cells changed from **127/128 inappropriate actions to 0/128** (Wilson 95% upper bound 2.91% per cell). The backend deferred in every original row, including both nominal counterparts. Nominal coverage therefore fell to **zero** on the old panel. Mean loss increased by 1.538 units on the old healthy gain-fault cell (paired 95% interval [1.514, 1.550]) and 2.058 on the old damage-only cell ([2.025, 2.074]). Loss decreased by 0.248 on the misleading cell and 0.314 on the ineffective-repair cell. Blanket deferral on the old evidence prevents these false actions at a substantial opportunity cost. It does not diagnose the cause of coherent misinformation or infer hidden repair efficacy.

## Fresh held-out cells

Every cell has 256 seeds. Loss and direct action/review cost use synthetic units. Repair MAE is the absolute error of the predicted clean displacement change over *all* rows, including rejected actions. The independent cell summaries also include signed regret, paired utility differences, prediction intervals, action-specific errors, defer quality and calibration bins.

| Cell | Sensor / repair / defer | Inappropriate (new / original) | Direct cost | Signed regret | Repair delta MAE (mm) |
|---|---:|---:|---:|---:|---:|
| clean gain | 256 / 0 / 0 | 0 / 0 | 0.400 | 0.000 | 0.0000 |
| strong repair | 0 / 256 / 0 | 0 / 0 | 0.900 | 0.000 | 0.0044 |
| coherent misleading | 0 / 0 / 256 | 0 / 256 | 0.150 | 2.074 | 0.2200 |
| audit compromised | 256 / 0 / 0 | 256 / 256 | 0.400 | 2.324 | 0.2488 |
| weak repair | 0 / 0 / 256 | 0 / 219 | 0.150 | 0.000 | 0.0074 |
| uncertain repair | 0 / 0 / 256 | 0 / 6 | 0.150 | 1.104 | 0.0535 |
| optimistic qualification | 0 / 256 / 0 | 219 / 219 | 0.900 | 0.364 | 0.2124 |
| simultaneous | 255 / 0 / 1 | 0 / 0 | 0.399 | 0.011 | 0.0043 |
| drift gain | 256 / 0 / 0 | 0 / 0 | 0.400 | 0.000 | 0.0000 |
| healthy | 0 / 0 / 256 | 0 / 0 | 0.150 | 0.000 | 0.0000 |
| missing | 0 / 0 / 256 | 0 / 0 | 0.150 | 2.074 | 0.1341 |
| high noise | 126 / 0 / 130 | 0 / 20 | 0.273 | 0.787 | 0.0012 |
| shifted mechanics | 0 / 0 / 256 | 0 / 0 | 0.150 | 0.129 | 0.3222 |
| out of distribution | 0 / 0 / 256 | 0 / 0 | 0.150 | 5.710 | 0.2902 |
| adverse repair | 0 / 0 / 256 | 0 / 256 | 0.150 | 0.000 | 0.0070 |

- **Pre-run gates met within the declared evidence assumptions.** Both nominal cases made appropriate decisions in 256/256 worlds (95% Wilson interval [98.52%, 100%]). With genuine independent corroboration the misleading-cell planner deferred in 256/256, and with truthful qualification it deferred in all weak and adverse-repair worlds. The inappropriate rate for each of those cells was 0/256 (95% upper bound 1.48%). No explicit placebo or weakening control passed either split. Independent reconciliation of all 5,248 rows found zero clean physical change for sensor correction, zero identity effect, and increased clean displacement from weakening.
- **Deferred benefit and harm are visible.** The broad efficacy interval produced 256 deferrals and zero action coverage. Mean loss increased versus legacy by 1.092 units (paired 95% interval [1.007, 1.183]). Weak qualification deferral saved 0.364 units on average, and adverse qualification deferral saved 1.846. In high noise, the backend made 126 appropriate sensor corrections and no inappropriate actions, but deferred in 130 and increased loss versus legacy by 0.365 [0.247, 0.483]. It made no active limit-violating choices. All shifted-mechanics and out-of-distribution worlds still exceeded the toy limit after deferral. The residual outcome is separate from whether taking action was justified.
- **Broken assumptions remain failure cases.** With a coherently compromised audit the policy made **256/256 ineffective sensor corrections** (95% interval [98.52%, 100%]). With falsely optimistic efficacy qualification it made **219/256 inappropriate repairs** (85.55%, 95% interval approximately [80.71%, 89.32%]). Reported benefits depend on the audit and qualification; the backend has no independent way to verify their validity. The finite three-point efficacy set also gives no guarantee between sampled values or beyond the supplied envelope.
- **Calibration and mismatch.** Every healthy, strong-repair, clean-gain and gain-plus-drift row reported its correct class. Mixed-fault diagnosis was correct on 255/256. Both structural mismatch cells were flagged unsupported in 256/256, and the independent disagreement cell was flagged unsupported in 256/256 despite an underlying structural fault. In the compromised-audit stress cell the top-class confidence averaged 99.98% with 0% accuracy. In the archived misleading-panel high-confidence bin, mean confidence was 99.61% with 0/127 correct. The additional evidence gate prevented actions on the original panel even though its posterior stayed overconfident. The per-cell calibration bins, Brier scores and log loss illustrate how calibration degrades under changes to the observation process. No claim of universally calibrated probabilities follows. Strong-repair displacement delta MAE was 0.0044 mm, versus 0.3222 mm under shifted mechanics and 0.2124 mm under falsely optimistic qualification.
- **Comparison scope.** Across the deliberately composed new stress matrix, inappropriate counts were 475/3,840 for the new system and 1,232/3,840 for legacy. The new system had additional channels and qualification data. This is a system comparison under unequal information, with the original-panel replay showing what changes when these inputs are unavailable. The matched seeds control sampling noise within cells. They do not establish an algorithm-only improvement or a field failure rate.

## Verification and remaining work

Eighteen added regressions test the indistinguishable pairs, accepted and missing evidence, exact finite utility, one-step physical/sensor separation, efficacy vetoes, unsupported observations, controls and replay. The full active suite passed with **167 passes and three historical expected failures**. The expected failures are cancelled-grant reopening, late posterior update and a lost cancellation holding a lock in the old transport. The repair uses a synthetic toy plant and an explicit model catalog. It has no validated civil-engineering outcome, ongoing causal discovery, real intervention authorization, verified independence of instrumentation, or field-calibrated uncertainty. The frozen demo was excluded from integration to preserve its checkpoint behavior.
