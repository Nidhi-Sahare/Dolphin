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
