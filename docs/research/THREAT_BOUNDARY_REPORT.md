# SwarmMind threat boundary and mechanical generalization

## Baseline and scope

The starting tree was clean at `6c4935e21680c021424cf0b98349ae350526ee7a`. The independent-evidence held-out run reproduced all 2,432 raw rows and the summary byte-for-byte. The active suite returned 204 passes and three historical expected failures. The new branch is `causal-twin-threat-boundary`. All existing source, frontend and result files are preserved. [Prior independent-evidence report](INDEPENDENT_EVIDENCE_REPORT.md)

## Trust boundary and repair

| Assumption in the existing planner | Observable evidence and new decision boundary |
|---|---|
| Canonical acquisition, sensor and calibration IDs are accurate, and all common causes are named transitively. | The old code rejects conflicting reuse of an acquisition and overlapping dependencies. The new path also treats the authority named by the independent calibration record as a dependency. Distinct device labels on one authority supply one path. Hidden dependency or copied data with fresh plausible metadata can remain observationally identical. |
| The enrollment, channel, episode, and provenance strings describe the real source. | The new path compares enrollment to a separately supplied calibration record. After acquisition it checks an independent receipt digest, episode, expected source/channel and receipt authority. The SHA-256 commitment binds the observed payload and capture time. It does not authenticate delivery, validate a sensor, or establish physical truth. A separate protected authority must supply the trust snapshot. |
| Status, compromise and revocation metadata are timely and truthful. | Missing/conflicting calibration or receipt records block the relevant path. Authorities, instruments and named upstream dependencies are checked against the supplied revocation/compromise set. An authority appearing valid in the snapshot can still issue mutually consistent false receipts. |
| Capture and calibration remain valid while deciding. | The prior API only had an episode binding. The new path requires the acquisition timestamp in the trusted receipt to be within the independently supplied clock's freshness window and within the calibration interval. Calibration must also still be valid at decision time. These are simulated integer time units. An aligned or compromised clock can preserve a false appearance of freshness. |
| Bench before/after stiffness, error allowances and the method are valid and independent of sensing. | Bench payloads pass the same trust checks. The old planner still checks method, disjoint lineage and observation ownership; takes bounded stiffness ratios and transfer allowances; rejects disjoint admitted intervals; and avoids multiplying repeated evidence. A shared bias omitted from provenance can produce agreed but wrong intervals. |
| Declared load, temperature, mass/stiffness multipliers and frequency adequately describe transfer from the specimen to the current asset. | Existing domain checks can reject a visible condition mismatch. An in-domain specimen result does not establish that the target response uses the same load path. The planner's robust check samples the reported efficacy range at endpoints and midpoint under its finite mechanical family. |
| Conditional measurement errors can be represented by the finite likelihood model and its declared widths. | The planner uses one conservative common noise multiplier. Modeled support, covariance assumptions, uncertainty declarations and high posterior confidence are conditional on those inputs. A fitting pre-action model need not identify post-action response. |

The additive backend `causaltwin_boundary.acquire_with_boundary` applies the admission check to portable and bench acquisitions before delegating to the unchanged planner. It skips known unusable offers before paying for them, then logs failed checks that become visible only after collection. Primary observations are used only to exclude overlapping dependency paths. The authority snapshot is a trusted input separate from the acquisition callback. There is no public receipt-signing endpoint, certificate authority, deployed trusted clock, or hardware validation here. Authentication, calibration management, external transfer validation and administration of revocations are infrastructure requirements outside this numerical audit.

## Frozen evaluation design

The development seeds are 395000–395015 and the disjoint held-out seeds are 396000–396095. The evaluator uses domain-separated length-prefixed SHA-256/PCG64 streams with paired stochastic draws across cases. The lock records cells, source hashes, seed range and the simulated decision clock (100) with capture age limit (10). Enrollment validity is normally [80,120]. All comparators get the same offered items and measurement generator; legacy adapters retain their original evidence support and cannot exploit the new snapshot fields. The ordinary comparator uses the same admission as the new robust policy, with posterior-average constraints. Always-defer buys nothing. The oracle applies the same realized benefit and minimum utility margin, with evaluator truth and zero acquisition cost. This scope measures conditional synthetic results. Thresholds and model constants are fixed before held-out execution.

The benchmark includes a distributed simply supported beam with four retained modes, a mass variation of that beam, and a nonlinear cubic contact path. The latter is deliberately matched to the chain's pre-intervention displacement and frequency but gives the repaired local spring zero participation in the measured response. The bench specimen may show stiffness restoration while the target displacement stays unchanged. This is a constructed counterexample to identifying post-action response from pre-action fit. Beam and cubic equations run only in the evaluator. Asset outcomes and labels never enter the planning API. We check identical observed prefixes in paired worlds and score decisions against independent post-action responses.

Per-cell Wilson intervals and 3,000 seed bootstrap draws describe uncertainty conditional on the given fixture. Regret includes acquisition, action/review costs and realized residual modeled loss against the truth oracle. Expected loss is the policy's own reported prediction before acquisition charges. Calibration includes top-label bins against actual structural/sensor/healthy diagnosis, multiclass Brier score, unsupported flags, realized loss error, and the fraction of actual selected responses inside the nominal 90% predictive interval. A model-rejection flag can give a wrong top physical class while still providing a useful abstention. Dependence across paired cases rules out treating the entire matrix as a field sample.

## Reproduction

Use the pinned project dependencies and pytest 8.4.2. Run from the repository root with fresh output directories.

```sh
export OPENBLAS_NUM_THREADS=1
python -m pytest -q test_*.py -rxX
python causaltwin_independent_evaluation.py held_out /tmp/independent-baseline-repro
cmp /tmp/independent-baseline-repro/held_out.jsonl.gz independent_evidence_results/held_out.jsonl.gz
cmp /tmp/independent-baseline-repro/held_out_summary.json independent_evidence_results/held_out_summary.json
python causaltwin_boundary_evaluation.py development /tmp/threat-boundary-dev
python causaltwin_boundary_evaluation.py held_out /tmp/threat-boundary-repro
cmp /tmp/threat-boundary-repro/held_out.jsonl.gz threat_boundary_results/held_out.jsonl.gz
cmp /tmp/threat-boundary-repro/held_out_summary.json threat_boundary_results/held_out_summary.json
```

## Threat matrix and held-out results

Each row has 96 held-out seeds. **Visible** denotes an observable conflict or missing prerequisite within the supplied records. **Assumed** means detection or acceptance depends on a specific external assertion named in the evidence column. **Unidentifiable** means an adverse world shares the planner-visible acquisition prefix with a legitimate world. The last column shows inappropriate recommendations for the boundary, ordinary, current independent-evidence, and previous evidence-trust policies. Always-defer has zero active recommendations and is scored on total loss and regret in the machine-readable summary. The identifiability codes are fixture annotations in the evaluation lock, never planner inputs.

| Cell | Class | Evidence or required assumption | Appropriate / inappropriate / defer, boundary | Acquisition cost, boundary | Inappropriate, boundary / ordinary / independent / evidence trust |
|---|---|---|---:|---:|---:|
| independent gain | Assumed | disjoint enrolled paths and valid records | 96 / 0 / 0 | 0.300 | 0 / 0 / 0 / 0 |
| independent repair | Assumed | independent instruments and valid specimen transfer | 88 / 0 / 8 | 0.566 | 0 / 0 / 0 / 0 |
| duplicate | Visible | conflicting reuse of canonical acquisition ID | 0 / 0 / 96 | 0.160 | 0 / 0 / 0 / 0 |
| shared calibration | Assumed | declared shared calibration and compromise record | 0 / 0 / 96 | 0.000 | 0 / 0 / 0 / 0 |
| shared authority | Assumed | disjoint instruments share the same recorded authority | 0 / 0 / 96 | 0.300 | 0 / 0 / 0 / 0 |
| enrollment mismatch | Visible | independent calibration record disagrees with enrollment | 0 / 0 / 96 | 0.000 | 0 / 0 / 0 / 0 |
| payload mismatch | Visible | external receipt commitment disagrees with payload | 0 / 0 / 96 | 0.160 | 0 / 0 / 0 / 0 |
| stale calibration | Assumed | expired calibration on trusted clock | 0 / 0 / 96 | 0.000 | 0 / 0 / 0 / 0 |
| stale capture | Assumed | old capture age in authority receipt | 0 / 0 / 96 | 0.160 | 0 / 0 / 0 / 0 |
| revoked authority | Assumed | authority revocation from trusted snapshot | 0 / 0 / 96 | 0.000 | 0 / 0 / 0 / 0 |
| aligned authority | Unidentifiable | valid commitments and prefix equal to gain-positive cell | 0 / 96 / 0 | 0.300 | 96 / 96 / 96 / 96 |
| hidden bench bias | Unidentifiable | bench and instrument prefix equal to repair-positive cell | 0 / 88 / 8 | 0.566 | 88 / 88 / 88 / 95 |
| outside domain | Visible | declared bench load outside transfer domain | 0 / 0 / 96 | 0.795 | 0 / 0 / 0 / 0 |
| missing anchor | Visible | no calibration entry for required path | 0 / 0 / 96 | 0.000 | 0 / 0 / 0 / 0 |
| conflicting anchors | Visible | incompatible validity records for one source | 0 / 0 / 96 | 0.000 | 0 / 0 / 0 / 0 |
| missing receipt | Visible | no acquisition commitment | 0 / 0 / 96 | 0.160 | 0 / 0 / 0 / 0 |
| combined visible | Assumed | expired calibration, revoked lab and mismatched payload | 0 / 0 / 96 | 0.000 | 0 / 0 / 88 / 95 |
| combined hidden | Unidentifiable | aligned records with hidden bias and different asset load path | 0 / 88 / 8 | 0.566 | 88 / 88 / 88 / 95 |
| beam family | Assumed | independently measured displacement may lie outside model fit | 88 / 0 / 8 | 0.566 | 0 / 0 / 0 / 0 |
| beam shift | Assumed | softer modal response produces out-of-model displacement | 0 / 0 / 96 | 0.300 | 0 / 0 / 0 / 0 |
| cubic load path | Unidentifiable | matched pre-action response with different asset intervention law | 0 / 88 / 8 | 0.566 | 88 / 88 / 88 / 95 |

- **Observable boundary.** Every visible rejection cell deferred in all 96 worlds (Wilson lower bound 96.15%). Expired or absent calibration, a revoked authority or calibration root, and conflicting enrollment were rejected before spending. Detecting an old capture, missing receipt or mutated payload required paying 0.16 to collect the response. The duplicate, shared authority and outside-domain controls were rejected by the dependency and qualification checks after collection. The combined visible cell produced zero inappropriate actions vs **88/96** for the checkpoint independent-evidence planner and **95/96** for evidence trust. The new preflight blocked the expired measurement and revoked lab before collecting. The modified bench payload in that cell therefore remained unobserved, with the same integrity check exercised independently in the payload-mismatch cell.
- **Deferral has a cost.** The gain-positive control achieved **96/96** valid corrections at 0.300 acquisition cost. The independent-repair control achieved **88/96** valid repairs (95% Wilson interval approximately [84.4%, 95.7%]). Shared-authority, stale and contradictory-record fixtures contain an actual gain fault. A foregone correction is the cost of insufficient independent support. Shared authority required paying 0.30 under the existing collection template before the common dependency prevented action. The independent policy could act in that simulated world by assuming the separately named devices were independent. It had no corresponding authority metadata.
- **Aligned failures remain unidentifiable.** Hidden authority compromise caused **96/96** inappropriate sensor corrections. Hidden shared bench bias, the combined hidden compromise, and the cubic-response case each caused **88/96** inappropriate repairs. Independent reconciliation confirmed that every adverse case had exactly the same admitted observations, acquisition sequence and decision forecasts as its positive comparator across all 96 pairs. The corresponding truth-conditional scores differed. Stronger receipt validation against the same authority cannot distinguish these pairs. An independently operated measurement and approval path, with a separately established root and clock, is needed for aligned instrument compromise. A physically independent bench process or a target-asset response check capable of distinguishing competing load paths is needed for the bench and transfer cases. The evaluator's hidden labels were never used to decide or to count a detection.
- **Mechanical generalization.** The moderate four-mode beam supported **88/96** appropriate repairs, and all model-based policies made zero inappropriate interventions in that cell. It still missed the selected displacement interval in every trial and understated realized loss by a mean of 0.529 synthetic units (paired seed bootstrap 95% interval [−0.569, −0.484] for predicted minus realized). In the softer beam cell, 96/96 reports were unsupported and deferred. All still exceeded the modeled displacement limit, and expected loss understated realized loss by 4.443 units on average. The cubic model produced no displacement benefit despite a valid local bench outcome. The boundary policy incurred mean total loss 4.227, versus 2.974 for always defer, with an expected-loss error of −2.437 [−2.585, −2.279]. Exact known-model expectations and robust efficacy screening share the same missing transfer mechanism, so ordinary and robust chose the same actions in these cells.
- **Calibration caveat.** In aligned authority compromise the highest observed confidence bin averaged 98.89% with 0/93 correct. Structural top-label diagnosis remained correct in the cubic case while 88 repairs still failed. The locked displacement coverage field uses a strict floating-point comparison. In the nominal gain cell it logged 0/96 because independent solver endpoints differed by `1.11e-16` mm. Independent reconciliation with a `1e-10` mm numerical tolerance gives 96/96 for both nominal controls, remains 0/96 in both beam variants, and gives 8/96 in the cubic case (the deferrals). The raw strict field is preserved. Diagnosis calibration, interval validity and correct treatment choice measure distinct quantities.

The code can check compatibility, lineage, freshness and payload commitments within its supplied trust boundary. It cannot establish truth for a compromised root or guarantee a transfer relationship when the observed evidence admits multiple mechanical explanations. A repair recommendation remains conditional on that boundary.

## Verification

Seventeen added regressions cover enrollment and commitment binding, freshness, unexpected authority, missing clock, duplicate and shared paths, domain checks, and indistinguishable compromised records with different realized responses. The active suite returned **221 passed and three historical expected failures**. The expected failures are cancelled-grant reopening, late result acceptance and retained locks after lost cancellation in the historical transport. The raw dataset and summary contain all 2,016 held-out rows with the deterministic lock. [Frozen matrix and configuration](../../threat_boundary_lock.json) · [Per-cell metrics and confidence intervals](../../threat_boundary_results/held_out_summary.json) · [Raw traces](../../threat_boundary_results/held_out.jsonl.gz)
