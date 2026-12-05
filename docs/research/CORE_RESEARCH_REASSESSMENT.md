# SwarmMind core research reassessment

**Decision: CONDITIONAL GO for a new, falsifiable discovery mechanism.** Retire the current scope-flooding rule as a novelty claim. Keep it as a baseline. The physical archive shows that DCIC reconstructed the complete experiment set and selected exactly the same actions as full exchange. Some simulated nuisance-control combinations have genuine joint diagnostic value under the model. The current retrieval rule has no way to prioritize them or stop on their value.

Evidence is anchored at `92dce070b8bf4f324e58e2076e32c010b02e5fa5`. All archival results were read in place. The likelihood enumeration and strict-parity cap check below are new read-only analyses of existing code. They are exploratory and use no held-out evaluation.

## What actually runs

| Variant | Local information and access | Coordination and inference |
|---|---|---|
| Original parity | Every agent owns a subset of experiments, each with ID, owner, factor scope, noise rate and modality label. The investigator already has a common uniform Boolean state model and knows the parity likelihood form. Remote experiment descriptions and outcomes require messages. The simulator holds truth and enforces owner dispatch. | Agent zero sends queries starting at target bit 0, follows overlapping variable IDs, and adds descriptions to its candidate set. It exhaustively scores available bundles using expected reduction in binary 0–1 Bayes risk. Delivered observations multiply the posterior by the known noisy parity likelihood. The root is fixed in this code path. [Original engine](../../engine.py#L55) |
| Peer coalition and strict parity | Agents retain their owned and received descriptions. Ownership and IDs are shuffled. The strict generator plants a necessary parity chain with distractors disconnected from target variables. All peers share the same state representation. | Synchronous queries relay scope metadata. Peers propose local bundles. A simulator-level arbitration loop sorts scores, reserves, and selects a bundle. The optimized parity scorer uses the uniform-prior model and equivalent XOR masks. Greedy in this runner uses static singleton ranking. [Coalition runner](../../coalition.py#L32) · [Strict generator](../../strict.py#L5) · [Exact parity scorer](../../fastsearch.py#L6) |
| Binary bridge peer prototype | Per-sensor binary likelihood descriptions on a common enumerated hypothesis grid. The fixture samples diagnostic outcomes and holds truth. | Every nonlocal peer offers to every other peer. The scheduler ranks peer proposals, reserves a static bundle, then applies delivered binary results to one posterior. This predecessor does not implement selective causal discovery. [Binary bridge runner](../../integrated.py#L56) |
| Continuous physical archive | The rotating investigator's accessible candidate list grows from its own sensor and delivered offers. Offer packets contain scope, rounded mean vector and noise scale. The process already holds the full shared mean, noise, bin and hypothesis arrays, and selection/inference index those arrays. All agents use the same underlying model. | Scope overlap drives retrieval and communicated offers update the set of eligible sensors. The root optimizes one static bundle for DCIC/full, runs a separately named adaptive comparator, and updates binary damage belief from continuous Gaussian observations. The simulator pre-samples all six outcomes for the episode. [Physical runner](../../physical_validation.py#L40) |
| Agent-local transport variant | A common prior and label vector are copied to each agent. An agent holds its own likelihood descriptor and sensor callback. A remote mean and scale arrive via a serialized offer, from which the recipient rebuilds the planning bins. Trusted simulator code can still see the shared scenario. | A rotating root uses offers received so far. DCIC sends scope-filtered queries in one pass. The root chooses the plan, then updates its posterior using delivered results through the reserve/request protocol. [Agent-local runner](../../local_diagnosis.py#L56) |

An interface is a set of variable or cause labels. Intersection is a discovery heuristic. The code has no learned causal graph, interventional effect estimator, quantified causal interface, or negotiation that composes independently specified causal models. The supported algorithmic contribution is scope-guided description discovery followed by standard Bayesian subset selection in a trusted simulator. The persistence, signatures, and revocation work address protocol engineering and supply no evidence of algorithmic novelty. [Protocol audit](PROTOCOL_END_TO_END_AUDIT.md)

In the continuous model, let H be a scenario hypothesis, T the binary indicator of any damage, and q the posterior probability of damage. Bayes risk is min(q, 1−q, 0.2). Planned value V(S) is the prior risk minus expected posterior risk after discretized outcomes for bundle S. The bins come from a fixed linear grid spanning extrema with margin, despite the quantile wording in a source comment. Posterior updates use continuous Gaussian likelihoods, conditionally independent given H. The logged entropy reduction is for the full hidden state, including nuisance variables. It differs from information gain about T. [Physical model and objective](../../physical_validation.py#L12)

## What the archives support

| Historical benchmark family | Readout | Scope of evidence |
|---|---|---|
| Original parity summary | Pair and triple DCIC accuracy 85% and 75% on 20 seeds. Full exchange 80% and 70%. No-synergy control DCIC and local-only both 80%, with ~1,129 and 0 bytes respectively. | Scripted XOR and reused seeds. The original archive stored four byte-identical copies of this summary. [Original results](../../results.json) · [History](../../historical/README.md) |
| Peer coalition, 24 aggregate cells | At the default cap, peer triple/four reached zero mean planned regret on 10 seeds while full/greedy ran zero actions near 12,000 bytes. At the tighter cap the peer triple also ran zero actions. | Search and data-access behavior depend on disclosure and scheduling. [Coalition results](../../coalition_results.json) |
| Strict necessary parity, 24 aggregate cells | Peer pair/triple/four found an optimal bundle in all 20 seeds per cell in the corresponding no-loss cells. With 15% loss, peer triple optimal-bundle rate fell to 30%. Full/greedy executed zero actions at the default cap. | Hidden target parity is embedded by construction and distractors are disconnected. [Strict results](../../strict_results.json) |
| Binary bridge, 360 runs plus one demo | At zero loss, peer and local both 70% over 10 seeds. Mean bytes 33,902 versus 102. At 15% loss both remained 70% with two peer retries, with mean bytes 46,732.1 versus 132.4. | Different binary measurement model, sample sizes and policy from the continuous archive. [Binary results](../../integrated_results.json) · [Demo](../../integrated_demo.json) |
| Continuous bridge, 1,600 runs | Principal outcome below. The repair benchmark reproduced these rows byte-for-byte. | Twenty scenario seed IDs reused across ten regimes and eight policies. Same-seed cross-regime rows are dependent. [Physical rows](../../physical_results.jsonl) · [Reproduction command](../../repair_results/README.md) |
| Continuous network, 480 runs | DCIC-only variation. With no unavailable peer at 15% loss, zero retries yielded 35% correct and two retries 55%, with 5,805.4 and 7,671.5 mean bytes. At zero loss the corresponding two-retry accuracy was 55%. | This archive cannot establish a network-robust policy ranking. Availability flag draws one peer and can draw the root, which is left available. [Network rows](../../physical_network.jsonl) |
| Agent-local comparison, 120 pairs, plus 576 transport control runs | At 15% loss, integrated DCIC and full each scored 20% in ten balanced cases, with 11,429.9 and 11,317.5 mean bytes. At zero loss both scored 50%, with 10,603.1 vs 10,461.3 bytes. In the 120-row comparison, integrated aggregate accuracy fell from 38.3% to 16.7% under loss. | A transport study with unequal effective delivery and sensing opportunities. It does not improve the research claim. [Transport comparison](../../repair_results/transport_comparison.jsonl) · [Audited controls](../../audit_results/transport_audit.json) |

The protocol overhead, durability, key, revocation, and composed audit result files are infrastructure tests. The wire replay comparison in `protocol_stress_results/overhead.json` does not vary diagnostic selection. They remain separate from research benchmarks.

### Continuous bridge decision results

| Policy | Correct, including abstentions in denominator | Abstained | Mean decision loss | Mean attempted bytes | Mean executed actions |
|---|---:|---:|---:|---:|---:|
| Prior | 25.5% | 70.0% | 0.185 | 0 | 0 |
| Local | 35.5% | 59.5% | 0.169 | 0 | 0.53 |
| Random | 49.5% | 46.5% | 0.133 | 5,857.6 | 3.00 |
| Static greedy | 62.5% | 33.0% | 0.111 | 5,844.5 | 3.00 |
| Adaptive greedy | 62.0% | 33.5% | 0.112 | 5,845.3 | 3.00 |
| Full exchange | 62.5% | 33.0% | 0.111 | 5,838.3 | 2.90 |
| DCIC | 62.5% | 33.0% | 0.111 | 5,838.3 | 2.90 |
| Static oracle | 62.5% | 33.0% | 0.111 | 0 | 2.90 |

Each column uses 200 rows per policy. DCIC discovered all six experiments in 200/200 cases. Every DCIC row matched full exchange on every field except the policy name, including bytes. The static oracle matched DCIC after excluding mode and bytes. DCIC and adaptive greedy differed on paired decision loss in **one of 200** cases, an abstention difference of 0.2. No reliable adaptive advantage follows. The archive's oracle optimizes a static subset with five-bin prediction at full information, not an exact adaptive policy. [Raw rows](../../physical_results.jsonl) · [Source](../../physical_validation.py#L40)

### Why the physical comparison could not reveal a distinct policy

- **The retrieval gate saturates.** The overlap graph has 10 of 15 possible edges and diameter two. Frequency and strain touch all four declared causes. Root queries begin at damage. Either hub exposes temperature, calibration and drift, and the second scan picks up any candidates previously skipped. Full exchange uses the same offer loop and optimizer, and its query frontier also accumulates scopes. On the archived no-loss schedule it pays the same bytes. [Scopes and query loop](../../physical_validation.py#L25)
- **The strongest set already contains good singletons.** At the balanced prior, frequency, strain and independent displacement have V values 0.00478, 0.02000 and 0.02373. The optimal budget-three set uses all three for V = 0.04132, an increase of 0.01759 over the best singleton, but V minus sum of singletons is −0.00719. Nine regimes choose this set and the known-size shift chooses strain plus displacement. A budget of three readily covers these informative channels, and the objective contains no bonus for finding a selective coalition or saving communication.
- **Useful complementarity exists in the model.** Adding the calibration and drift checks to frequency raises V from 0.00478 to 0.00719 in the balanced case. Both checks have zero singleton damage value under the model. The triple's excess over the singleton sum is 0.00241. Its target mutual-information excess is 0.05106 bits. The same bundle is the maximal risk-excess bundle in nine regimes, with maximum excess 0.02593 in the sensor-heavy prior, where frequency itself is informative. A query specifically for nuisance resolution could find such a bundle. The current graph flood retrieves all offers regardless.
- **This is limited to a specific numerical definition.** Enumerating the 15 pairs and 20 triples in each regime with the existing five-bin V, none met the exploratory threshold of every singleton V ≤ 0.005 and joint V ≥ 0.02. Those thresholds are diagnostic probes, not validation criteria from the original study. This does not rule out useful complementarities under a different loss, posterior, physical scenario, or bins. Positive excess alone conflates nuisance resolution and decision thresholds. Require weak singleton target information, a material joint improvement, and loss/quantization sensitivity before using a coalition as scientific evidence.
- **The simulator establishes partial separability only within a known model.** Three damage-sensitive channels carry target information even at the balanced prior, while calibration/drift/temperature checks directly measure modeled nuisance variables. Six Gaussian outcomes are drawn from the same likelihood family used for inference. Damage magnitudes, topology, noise and root assignment are synthetic. The shift labeled OOD replaces the bridge size with a size supplied to both generator and inference, expanding the modeled grid from 128 to 232 hypotheses. It does not hold out a fault mechanism. No agent learns remote causal structure or supplies a genuinely different local causal theory. [Bridge equations](../../bridge.py#L11) · [Physical model](../../physical_validation.py#L12)
- **Byte cost is an exposure constraint.** The planner maximizes risk reduction after discovery. The cap and packet outcomes can block execution but are not included in the selection utility. Legacy ACK and integrated ACK semantics differ. The audit distinguishes blocked retry attempts and wire retransmissions. The integrated benchmark's drop in sensing under loss cannot be attributed to DCIC. [Transport audit](TRANSPORT_AUDIT.md) · [Fairness audit](BENCHMARK_FAIRNESS.md)

The new read-only strict-parity sensitivity check used `coalition.run` with `strict.generate` and seeds 9000–9007. At 12,000 bytes full exchange executed zero actions with mean planned regret 0.3645. Raising the cap to 100,000 restored its three actions and zero mean regret, equal to peer and static oracle. Peer mean bytes were 1,021.5 versus 19,302.3 for full exchange at the larger cap. Static greedy's planned regret stayed 0.3645 even with three actions. This separates a real routing economy on a planted sparse topology from the artificially starved full baseline. The eight-sample accuracy ordering was noisy and did not track expected regret.

### Reproduce the read-only checks

Run inside the repository. The physical summary compares paired archive rows, then enumerates the existing planning function.

```sh
OPENBLAS_NUM_THREADS=1 python -B - <<'PY'
import json
from itertools import combinations
from pathlib import Path
from statistics import mean
from physical_validation import REGIMES, model, value
import coalition, strict

rows = [json.loads(line) for line in Path('physical_results.jsonl').read_text().splitlines()]
get = lambda mode: [r for r in rows if r['mode'] == mode]
d, f = get('dcic'), get('full')
assert len(d) == len(f) == 200
assert all({**a, 'mode': 'full'} == b for a, b in zip(d, f))
print('All six discovered', sum(len(r['known']) == 6 for r in d))
for regime in REGIMES:
    _, p, _, _, y, _, bins = model(6 if regime == 'ood' else 4, regime)
    scores = {s: value(s, p, y, bins) for k in (1, 2, 3) for s in combinations(range(6), k)}
    excess = {s: v-sum(scores[(i,)] for i in s) for s,v in scores.items() if len(s)>1}
    top = max(excess, key=excess.get)
    weak = sum(max(scores[(i,)] for i in s) <= .005 and scores[s] >= .02 for s in excess)
    print(regime, max(scores, key=scores.get), top, excess[top], weak)
coalition.generate = strict.generate
for cap in (12000, 100000):
    for m in ('peer', 'full', 'greedy', 'oracle'):
        group = [coalition.run(i, mode=m, cap=cap) for i in range(9000, 9008)]
        print(cap, m, [mean(r[k] for r in group) for k in ('regret', 'actions', 'bytes')])
PY
```

For the target information check, build the same per-outcome hypothesis masses as in `physical_validation.value`, sum them separately by binary damage label, and compute mutual information from the resulting joint outcome-by-target table. All results use the code's native bins.

## Research decision

1. **Current DCIC distinction** Scope-gated retrieval differs operationally from full exchange in some sparse synthetic cases. Scope overlap and nonmyopic Bayesian selection already have close precedents. The current implementation does not establish a new causal-discovery method. [Prior art](PRIOR_ART_AND_BASELINES.md)
2. **Most promising mechanism** Prioritize bounded, query-conditioned disclosure across local model separators. Ask targeted peers what evidence could change a currently unresolved diagnostic contrast, including a nuisance-only experiment whose singleton target value is near zero. Use uncertainty-bearing local summaries and a stopping rule that charges disclosure and preserves sensing budget. Benchmark a matched ablation that disables conditional scoring while retaining the same metadata and packet costs. This is a candidate contribution, not a novelty claim.
3. **Observed physical weakness** Dense scope expansion reconstructed full exchange. The strongest joint bundle was already made of target-informative singles, and one paired loss event separated DCIC from adaptive greedy. There was no exclusive information or downstream selection distinction after discovery.
4. **Minimum falsifier** Use blinded sparse positive and sham worlds with a known distinct optimal finite coalition, an attainable oracle gap, and equal information and stage budgets. If the candidate cannot reach the prespecified meaningful benefit against strong budget-aware search, or it pays for sham coalitions above the declared limit, reject it under that regime. Imprecision is inconclusive. [Benchmark gates](BENCHMARK_SPECIFICATION.md)
5. **Build next if salvaged** Implement the generator, visibility-guarded policy adapter, exact tiny oracle, and strong baselines first. Only then implement query-conditioned disclosure and run the frozen gate. Bridge transfer and causal interventions are separately evaluated.
6. **Abandon if the gate fails** Drop scope expansion as the algorithmic core and the claim of causal coalition novelty. Reuse the synthetic fixtures, clear Bayesian baselines, logging, and isolated lifecycle work. Select the simpler budget-aware inference/policy as a fallback.

There is a basic observability limit. If exactly one of M remote experiments is a complement, all pre-query observations are exchangeable across candidates, and a query exposes only one candidate, at most b/M success is possible with b distinct queries under uniform placement. Demonstrating improvements requires useful but imperfect shared metadata, not hidden answer leakage. Measure the benefit as the metadata becomes less reliable.
