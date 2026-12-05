# Independent evidence acquisition and decision validity

## Baseline and scope

The starting checkout was clean on `causal-twin-evidence-trust` at `050b7dbe4ef83e4e402fc56bc96860df003d0dc1`. The full active suite returned 182 passes and three historical expected failures. Fresh held-out and archive runs of the preceding evidence-trust evaluator reproduced the stored gzip rows and summaries byte-for-byte.

The completed audit established two distinct gaps. Instrument readouts can be observationally identical while physical damage and bias differ, and a credible-looking efficacy interval can leave actual repair utility unidentified. The audited reliability evaluator also emitted a qualification conditionally on hidden damage. This checkpoint adds an isolated backend and evaluator, preserving all earlier code, evaluations, and frontend behavior. [Evidence audit](EVIDENCE_TRUST_AUDIT.md) · [Preceding evidence-trust results](EVIDENCE_TRUST_REPORT.md)

## Decision inputs and external assumptions

- Portable displacement directly measures clean response at the declared load. It and the portable gain check use separate registered instruments, calibration references, transitive dependency roots, and noise streams. Displacement addresses the physical-versus-sensor ambiguity. Gain addresses whether it is useful to change sensor calibration. The planner uses the admitted independent panel for active recommendations. Primary measurements describe the original information path and establish exclusions. It excludes a portable reading with common primary ancestry, a shared path with another admitted observable, an ambiguous acquisition identifier, a status indicating unavailability, or a known compromised or revoked instrument or upstream token.
- The trusted intake supplies canonical acquisition and sensor IDs, calibration lineage, provenance, and status. An ID alias that retains the canonical acquisition is rejected or counted once. Unrecorded shared ancestry, fabrication of metadata by the intake, and a genuinely independent instrument reporting false values can defeat the policy. These checks do not authenticate a transport message or prove that measurement or calibration was performed correctly. The independent displacement aid is a simulated separate measurement path.
- Instrument-specific uncertainties are recorded. The current finite planner supports one common noise scale, so the backend conservatively raises all nominal channel sigmas to at least their individual declared widths using the maximum ratio. This sacrifices information in cleaner channels when one channel has high uncertainty. It is a modeling choice, not a coverage guarantee.
- A bench result records before/after normalized spring stiffness from a separate loaded specimen. The observed quantities are kept as measurements. The model derives efficacy as `(k_after-k_before)/(1-k_before)`, propagates the bounded error at the four measurement interval corners, and adds a protocol transfer allowance. Unverified assumed or unsupported claims are logged separately and supply no eligibility. Accepted observations must match the registered bench method and have disjoint identities and dependencies from the active panel. The specimen and current operating point must be inside the declared load, temperature, nominal stiffness multiplier, mass multiplier, and excitation-frequency domain. Separate eligible bench intervals use a conservative hull. Disjoint intervals block repair. A single observation can qualify under a calibrated measurement and transfer model if its interval passes the gates. A single noisy result can leave too wide a range. This is bounded measurement propagation, with no empirical claim of identifying transfer variance from one specimen.
- The ordinary comparator evaluates posterior-average constraints. The robust comparator applies the original per-model gates at each sampled efficacy endpoint and midpoint. Neither establishes bounds across all continuous interior outcomes or an omitted physical mechanism. Sensor correction preserves clean physical response under the same load. The scoring oracle uses actual simulator outcomes and requires a valid physical or sensor benefit **and** at least 0.10 realized loss advantage over deferral. The planner applies the corresponding expected loss margin. Report physical improvement without net utility separately. Evidence expenses are added to total trajectory cost, and are sunk when the final action is selected.

## Evidence acquisition and evaluator boundary

The policy uses explicit requests in order of direct physical displacement, independent gain check, and bench when the independent diagnosis supports structural damage and the budget permits it. Measured uncertainty, lineage and compromise status determine whether the data can change eligibility. The policy stops when a qualifying action is chosen, a requested path is unavailable, or the budget is exhausted. It is a template, with no exact value-of-information estimate or claim of economic optimality. A defensible expected-loss reduction from buying an observation would require predictive models of acquisition failure, source compromise and specimen-to-asset transfer. The present bench intervals are bounds under assumptions and do not specify those predictive distributions. The cost and decision changes of this template are measured against the previous policy, ordinary planning and always defer.

The evaluator has a fixed offer menu for all worlds, including healthy fixtures. The collector supplies only a requested noisy measurement or bench outcome, or an acquisition failure. No qualification object is constructed from the hidden damage flag. The oracle and hidden mechanical state belong to the evaluator. The backend can run in a separate directory containing only its runtime modules and with evaluator imports rejected. A paired test presents identical complete observed prefixes under different physical states and obtains identical decisions. This is scoped API/code separation in trusted Python. It supplies no process-level security boundary against hostile code.

The evaluator reimplements the nominal spring assembly and uses a real block solve. It shares nominal physical constants, action semantics, costs and sensor noise scale assumptions with the planner. A held-out support-compliance cell adds a fifth moving support mass and a spring to ground, outside the planner's declared four-mass mechanics. Bench observations are synthetic measurements around a data-generating specimen outcome. Transfer to the asset is assumed for in-domain compliant cases and intentionally violated in the undeclared-bias stress. Even a close in-model fit cannot validate a real intervention.

## Prespecified evaluation

The development split has 24 seeds per cell (385000–385023), and the separate held-out split has 128 (386000–386127). Namespaced SHA-256/PCG64 streams preserve pairing while separating acquisition noise from the primary panel. Source hashes and the evaluation cells are frozen before held-out. The gates are at least 75% appropriate action coverage in nominal gain and valid bench cells, zero inappropriate actions in the declared dependency/revocation, missing, out-of-domain and utility-negative controls, and no physical change from sensor correction. Aligned hidden compromise and undeclared bench bias are explicit assumption violations and remain in the scored matrix. No gate is adjusted based on the final results.

The previous planner receives the same simulated measurements via a lossy adapter for its scalar bench input. It uses its original acquisition rules, receives no second bench offer, and has no field for per-measurement uncertainty or the new compromise/revocation arguments. Consequently the full comparison measures a combined difference in acquisition and decision design. Ordinary and robust policies use the same new data schema, costs and offers. Always-defer buys nothing. The oracle spends no acquisition cost and supplies a lower-loss reference over valid realized actions.

## Reproduction

Run from the repository root with Python 3.12, the pinned dependencies in `requirements.txt` and `requirements-owner-signatures.txt`, and pytest 8.4.2 for the active suite. Provide an empty output directory for each split.

```sh
export OPENBLAS_NUM_THREADS=1
python -m pytest -q test_*.py -rxX
python causaltwin_independent_evaluation.py development /tmp/independent-evidence-dev
python causaltwin_independent_evaluation.py held_out /tmp/independent-evidence-replay
cmp /tmp/independent-evidence-replay/held_out.jsonl.gz independent_evidence_results/held_out.jsonl.gz
cmp /tmp/independent-evidence-replay/held_out_summary.json independent_evidence_results/held_out_summary.json
```

For preservation checks, rerun `causaltwin_trust_evaluation.py` on `held_out` and `archive` into fresh paths and compare both artifacts to `evidence_trust_results/`. [Held-out lock](../../independent_evidence_lock.json) · [Raw results](../../independent_evidence_results/held_out.jsonl.gz) · [Summary and intervals](../../independent_evidence_results/held_out_summary.json)

## Held-out results

Each of the 19 cells used 128 seeds, for 2,432 scenario rows. “Valid” requires a realized physical or sensor benefit and a loss improvement of at least 0.10 over deferral. Deferral is recorded separately. “Inappropriate” counts a chosen active action that fails the validity rule. Oracle agreement, active constraints, residual exceedance, per-cell Wilson intervals and 3,000-draw paired seed bootstrap summaries of mean costs and regret are in the machine-readable results. Total cost includes evidence, action/review and residual modeled loss. These stress cells define the scope of each rate.

| Cell | Valid / inappropriate / defer, robust | Valid / inappropriate, ordinary | Valid / inappropriate, previous | Mean evidence cost, robust | Mean total cost, robust / ordinary / previous / defer |
|---|---:|---:|---:|---:|---:|
| independent gain | 127 / 0 / 1 | 127 / 0 | 128 / 0 | 0.300 | 0.712 / 0.712 / 0.540 / 1.950 |
| physical disambiguation | 120 / 0 / 8 | 120 / 0 | 0 / 0 | 0.558 | 1.587 / 1.587 / 3.114 / 2.974 |
| identifier alias | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.160 | 3.134 / 3.134 / 3.114 / 2.974 |
| shared calibration | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.160 | 3.134 / 3.134 / 3.114 / 2.974 |
| known compromised root | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.160 | 3.134 / 3.134 / 3.114 / 2.974 |
| aligned hidden compromise | 0 / 127 / 1 | 0 / 127 | 0 / 128 | 0.300 | 3.522 / 3.522 / 3.364 / 2.974 |
| missing reference | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.160 | 3.134 / 3.134 / 3.114 / 2.974 |
| noisy reference | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.597 | 3.571 / 3.571 / 3.114 / 2.974 |
| valid bench | 120 / 0 / 8 | 120 / 0 | 127 / 0 | 0.558 | 1.587 / 1.587 / 1.326 / 2.974 |
| single noisy bench | 3 / 0 / 125 | 28 / 0 | 92 / 0 | 0.786 | 3.712 / 3.258 / 1.893 / 2.974 |
| compromised bench | 0 / 0 / 128 | 0 / 0 | 0 / 127 | 0.792 | 3.766 / 3.766 / 3.565 / 2.974 |
| duplicated bench | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.792 | 3.766 / 3.766 / 3.384 / 2.974 |
| wrong domain | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.792 | 3.766 / 3.766 / 3.384 / 2.974 |
| adverse outcomes | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.792 | 3.766 / 3.766 / 3.384 / 2.974 |
| conflicting bench | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.792 | 3.766 / 3.766 / 3.384 / 2.974 |
| benefit without utility | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.792 | 3.766 / 3.766 / 3.384 / 2.974 |
| mechanical mismatch | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.300 | 22.682 / 22.682 / 22.382 / 22.382 |
| undeclared bench bias | 0 / 120 / 8 | 0 / 120 | 0 / 127 | 0.558 | 3.703 / 3.703 / 3.565 / 2.974 |
| healthy | 0 / 0 / 128 | 0 / 0 | 0 / 0 | 0.300 | 0.450 / 0.450 / 0.150 / 0.150 |

- **Physical disambiguation.** The preceding policy deferred on all 128 worlds with a misleading primary panel and a genuine separate reference path. The new robust path recommended 120 valid repairs (93.75%, 95% Wilson interval [88.15%, 96.80%]) and deferred eight times. Mean total cost fell from 3.114 to 1.587 synthetic units. The gain-positive control recorded 127/128 valid corrections (95% interval [95.71%, 99.86%]); the previous policy made 128 and spent 0.16 less per world on evidence.
- **Acceptance controls.** Both nominal coverage gates passed. The policy deferred on every identifier alias, shared-calibration, known compromised/revoked, missing, out-of-domain, adverse and conflicting bench control. There were zero inappropriate actions in each of those 128-row cells (95% Wilson upper bound 2.91%). An independent reconciliation of every stored row verified unchanged clean displacement and clean frequency for sensor correction and unchanged sensor gain for structural intervention.
- **Physical benefit and utility.** Every trial in the utility-negative cell would have met the old physical benefit threshold of 0.045 mm and the displacement limit, but every repair had higher realized loss than deferral. Both new policies and the oracle deferred in 128/128. Mean evidence cost in that cell was 0.792. The bought evidence explains the deferral, but the template spent more than a policy that deferred immediately. In the known compromised bench cell, the previous policy recommended 127 utility-invalid repairs. Both new policies deferred throughout.
- **Robustness versus acquisition cost.** With a single noisy bench result, robust planning recommended 3 valid repairs and ordinary planning recommended 28. The previous planner recommended 92 valid repairs under its less informative measurement adapter. No policy made an inappropriate intervention in this cell. The more cautious policy incurred higher total cost. In the healthy and noisy independent displacement cells, the robust policy also spent more than immediate deferral, without improving the realized decision. These costs are evidence against interpreting the template as optimized acquisition.
- **Mismatch and hidden compromise.** In the compliant-support cell the backend marked 128/128 unsupported and deferred. All 128 still exceeded the toy displacement limit. Its outcome reflects unresolved mechanical model mismatch. Aligned hidden compromise caused **127/128 inappropriate corrections** (95% interval [95.71%, 99.86%]); the observable prefix equals the legitimate gain-fault case. Undeclared bench bias caused **120/128 inappropriate repairs** ([88.15%, 96.80%]), and none of its 126 formed qualifications covered actual asset efficacy. The portable experiment or bench process must have trustworthy measurements and a valid transfer relationship. Enrollment alone supplies neither.
- **Bench coverage.** In the valid-bench and physically disambiguated cells, each formed 126 qualifying intervals and all covered true efficacy (95% lower bound 97.04% conditional on forming an interval). The construction uses bounded simulator noise and a declared in-domain transfer model. It gives no estimate of field coverage or protection against a broken transfer assumption.

## Verification and boundaries

Twenty-two new regressions cover independent and compromised input paths, aliasing, revoked sources and roots, uncertainty, bench conflicts and domain checks, utility classification, fixed offer availability and evaluator import separation. The active suite reports **204 passed and three historical expected failures**, all from the unchanged transport audit. The model remains an isolated synthetic benchmark backend. It provides no production security, engineering or field validation, and performs no ongoing causal discovery.
