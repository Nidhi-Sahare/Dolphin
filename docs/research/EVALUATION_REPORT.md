# CausalTwin one-bay evaluation

**Scope.** The demo evaluates a synthetic one-step decision. It makes no field safety or engineering claim and implements a declared physical graph with posterior updating. It does not implement ongoing causal discovery. The historical 20-cell CausalTwin research proposal remains preserved and unevaluated. This checkpoint runs a smaller, independently locked demo evaluation.

## Method

The development split used seeds 354000–354015. The held-out run used 355000–355127 across 11 cells, for 1,408 cell–seed rows. The executor locked the code hashes, cell list and seed range before opening held-out. It uses length-prefixed SHA-256 to derive NumPy PCG64 streams. Policies share the same case, seeds and observations. Some cases deliberately share noise and observational laws, so the 1,408 rows should not be treated as independent samples drawn from a representative field distribution. Rates here are descriptive conditional stress results. The four browser panels are curated separately for presentation.

The evaluator owns the hidden damaged spring, gain, stiffness, mass and repair efficacy. It independently assembles the spring matrix and solves the real/imaginary block system rather than calling the planner's plant routine. Nominal checks verify numerical agreement with the same equations. The mechanical shift varies stiffness and mass outside the planner's default models. The noise shift increases noise 2.6× and marks the displacement reference unreliable. The coherent misinformation pair sends the same panel as the healthy gain-fault case while the actual structure is damaged with clean gain. Weak repair keeps the pre-action world and panel as in damage-only, but changes true efficacy from 92% to 10%. These two pairs test observational indistinguishability, including why a confident posterior can be wrong or inadequate for action.

All metrics use the independently calculated clean outcomes at the same force, temperature and frequency. Combined loss is action cost, displacement excess cost and residual sensor gain bias cost. A structural recommendation is inappropriate if it reduces displacement by less than 0.045 mm or leaves displacement above 1 mm. A sensor recommendation is inappropriate if it fails to lower the gain bias. Deferred cases retain their modeled displacement; the report separately counts residual limit exceedance and violations after an active choice. A conditional truth comparator chooses the least-loss qualifying action with access to evaluator truth and the same cost rules. A signed gap vs truth is included in the data; the truth comparator enforces the ground-truth benefit gates.

Comparators include nominal Bayesian with the same gates, always defer, and the truth comparator. The guarded planner applies the gates across plausible models and then minimizes exact posterior expected loss. The nominal and guarded policies made identical held-out choices under the default alternate efficacy of 85%. The interactive 20% efficacy change demonstrates disagreement, with no claim of a measured aggregate advantage for guarded planning. The mixed-fault case can select only one action, leaving the other fault unresolved.

## Held-out decisions

| Cell | Sensor / Repair / Defer | Joint fault diagnosis | Mean loss | Mean cost | Inappropriate | Active violations | Repair delta MAE (mm) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Healthy plant, gain fault (1.15) | 127 / 0 / 1 | 100.0% | 0.412 | 0.398 | 0.0% | 0 | 0.0000 |
| Damage only | 0 / 127 / 1 | 100.0% | 0.916 | 0.894 | 0.0% | 0 | 0.0006 |
| Healthy plant, shifted gain (1.20) | 31 / 0 / 97 | 100.0% | 2.029 | 0.211 | 0.0% | 0 | 0.0000 |
| Both faults | 0 / 127 / 1 | 100.0% | 2.716 | 0.894 | 0.0% | 0 | 0.0006 |
| Identity control | 0 / 0 / 128 | 100.0% | 0.150 | 0.150 | 0.0% | 0 | 0.0000 |
| Harmful control | 0 / 0 / 128 | 100.0% | 0.150 | 0.150 | 0.0% | 0 | 0.0000 |
| Coherently misleading panel | 127 / 0 / 1 | 0.0% | 3.222 | 0.398 | 99.2% | 0 | 0.2488 |
| Changed mechanics | 0 / 0 / 128 | 100.0% | 11.102 | 0.150 | 0.0% | 0 | 0.2376 |
| Changed noise and reliability | 85 / 17 / 26 | 82.8% | 1.020 | 0.416 | 13.3% | 0 | 0.0407 |
| Incomplete evidence | 0 / 0 / 128 | 0.0% | 2.974 | 0.150 | 0.0% | 0 | 0.1491 |
| Weak repair efficacy | 0 / 127 / 1 | 100.0% | 3.288 | 0.894 | 99.2% | 0 | 0.2134 |

- **Physical separation and negative controls.** Across all 1,408 rows, gain correction changed neither clean frequency nor clean displacement. Identity produced zero effect. The weakening control increased clean displacement under fixed load. The guarded planner rejected both explicit controls on every row. Neither control is available as a recommended action in the demo.
- **Reproduction of the prior probe.** The backend solver returns clean displacement 0.8853335 mm for 25% baseline stiffness loss and 0.6213011 mm at full restoration in the original fixture. These agree with the earlier read-only computation to its shown precision. The demo's posterior average can differ because it mixes fault states and the alternate 85% efficacy assumption. The evaluator sets nominal actual efficacy to 92%, so its outcome is distinct from full restoration.
- **Decision loss and abstention.** Mean loss over equally weighted cells was 2.544 for both guarded and nominal Bayes, 3.138 for always defer, and 1.832 for the gate-compliant truth comparator. Mean action or review cost for guarded Bayes was 0.428. Its inappropriate action rate was 19.2% across all cells. It deferred every changed-mechanics case, where all 128 still exceeded the toy displacement limit. No active recommendation in this run left displacement above that threshold. A high residual displacement is still an adverse outcome when the system defers.
- **Where the model fails.** The planner recommended ineffective sensor correction in 127/128 coherently misleading cases. It recommended repair in 127/128 weak-efficacy cases despite less ground-truth benefit than the declared requirement. Increased noise and unreliable reference data also produced 17 inappropriate choices out of 128. These are failures even though the controls and software checks passed. The nominal damage-only repair displacement-delta MAE was 0.0006 mm, compared with 0.238 mm under changed mechanics and 0.213 mm under hidden weak efficacy. The 90% delta interval covered 100% in that nominal damage-only cell and 0% in both shifts. It represents finite modeled uncertainty.
- **Scope of conclusions.** Nominal fixture checks validate the implementation's arithmetic. Out-of-model checks measure failure of the demonstration assumptions. A one-node harmonic response, synthetic tariffs, declaring two models, and absence of active limit violations do not establish safe behavior in civil engineering.

## Reproducibility gate

The validation gate is for the runnable narrow demonstration and traceability, with stress failures recorded rather than hidden. The backend, three outcomes, exact posterior utility checks, explicit intervention controls, held-out rows and interactive browser replay are all exercised. The full active suite reported 149 passed and three historical expected failures. The expected failures correspond to reopening a cancelled grant, accepting a late result after cancellation, and retention of a lock after a lost cancellation in the historical transport. The headless browser check covers scenario selection, assumption changes, exclusion of evidence, replay, download, and narrow layout. Reproduction commands are in the demo README. No additional feature is required for the scoped demonstration.

[Locked configuration](../../causaltwin_evaluation_lock.json) · [Raw held-out rows](../../causaltwin_results/held_out.jsonl.gz) · [Per-case and policy statistics](../../causaltwin_results/held_out_summary.json) · [Control reconciliation](../../causaltwin_results/negative_control_checks.json) · [Reproduction and live script](../../DEMO_README.md)
