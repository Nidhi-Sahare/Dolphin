# Decision reliability baseline audit

Checkpoint `a51dadcd7d8f88f5ceaea7bd57bda9dd0988afd9` was clean before branching. The complete active suite reported **149 passed and three historical expected failures** with `OPENBLAS_NUM_THREADS=1 python -m pytest -q test_*.py -rxX`. A new run of `OPENBLAS_NUM_THREADS=1 python causaltwin_evaluation.py held_out <empty-directory>` reproduced the archived raw gzip, summary and independently reconciled control audit byte for byte.

| Original cell | Inappropriate recommendations | Baseline action pattern |
|---|---:|---|
| Coherently misleading diagnosis | 127/128 | 127 sensor corrections, one defer |
| Ineffective repair | 127/128 | 127 repairs, one defer |
| Changed noise | 17/128 | 85 sensor corrections, 17 repairs, 26 defers |
| Changed mechanics | 0/128 | 128 defers, all with residual limit exceedance |
| Other seven cells | 0/896 | See archived per-cell counts |
| Explicit placebo and weakening | 0 accepted / 1,408 each | Both rejected everywhere |

Overall baseline inappropriate count was 271/1,408. The evaluation cells are chosen stress strata, and their average is descriptive. [Archive](../../causaltwin_results/held_out_summary.json)

## Reproduced mechanisms

1. **Coherent evidence can be indistinguishable.** The original evaluator replaces the complete input panel for the damaged clean-gain world with one drawn under the healthy gain-fault world, including the same noise. The input panels match exactly at every paired seed. The original planner normalizes a four-state fault catalog inside two models with the same pre-action likelihoods, assumes independent channel errors, and tests fit against the best represented state. It has no branch for an unsupported source and no corroboration requirement. At 355000 its confidence in a gain fault rounds to 1.0 in both worlds, with best residual 2.0042 against a 4.0 threshold. Sensor correction is useful in the first world and ineffective in the second. Retuning posterior or defer thresholds cannot separate identical inputs. A support score can pass coherent misinformation. An independently acquired measurement can break the equivalence under a declared independence assumption. In its absence, a conservative gate trades action coverage for protection. [Generator](../../causaltwin_evaluation.py#L74) · [Inference and fit](../../causaltwin.py#L181)
2. **Repair efficacy has no observational update.** The damage-only and ineffective-repair cases share exactly the same panel and pre-action mechanics, even though the evaluator changes the true repair efficacy from 0.92 to 0.10. Baseline models use deterministic 1.00 and 0.85. The old gates really do compare model-conditional expected loss, expected physical benefit, violation probabilities and worsening probabilities. Both models agree because neither represents the weak repair. At seed 355000 both cases recommend repair. Realized loss is 0.9000 under strong repair and 3.2909 under weak repair, where deferral costs about 2.9740 total. The source measures no action-specific evidence that could update efficacy. Lowering reliability permissions without an independent qualification still forces a coverage trade-off. [Declared models and action](../../causaltwin.py#L79) · [Gates](../../causaltwin.py#L218) · [Evaluator](../../causaltwin_evaluation.py#L81)
3. **Absent mechanisms and fixed errors support unjustified confidence.** Gain is modeled at 1 or 1.15 only. Drift is absent and observation widths remain nominal even on high-noise accepted channels. The fit threshold is a best-state residual check, separate from posterior calibration. The changed-noise cell shows 17 ineffective actions, and shifted gain at 1.20 already produces 97 deferrals. The equations and costs give the documented exact finite expectations. The baseline tests recalculate those expectations from the explicit joint posterior. No arithmetic defect explains the two primary failures. The default model set and input evidence assumptions do. [Likelihood and utility](../../causaltwin.py#L108) · [Exact calculation test](../../test_causaltwin.py)

Minimal executable reproduction uses only the archived policy and its published generator.

```python
from causaltwin import plan
from causaltwin_evaluation import sample, evaluate

for matched in (("healthy_sensor_fault", "misleading_diagnosis"),
                ("damage_only", "ineffective_repair")):
    cases = [sample(name, "held_out", 355000) for name in matched]
    assert cases[0][1] == cases[1][1]
    decision = plan(cases[0][1])["decision"]
    print(decision, [evaluate(name, "held_out", 355000)["scores"][decision]
                     for name in matched])
```

## Pre-run acceptance criteria

Preserve the original panel and results. Every old misleading-panel and weak-repair row should defer in the absence of independently accepted corroboration or action qualification respectively. Report lost coverage on the matched nominal rows as well. With separately acquired evidence, require at least 75% appropriate-action coverage in nominal gain and strong-repair positive controls, at most 5% inappropriate actions in individually corroborated misleading, weak-action and no-effect/harmful controls, and zero clean physical change for sensor correction. A compromised corroboration source and an optimistic qualification outside its truthful support remain falsification cases. Report them, do not fold them into the acceptance subset. Report intervals, coverage, calibration and residual exceedance across all cells. No threshold adjustment based on final held-out data.
