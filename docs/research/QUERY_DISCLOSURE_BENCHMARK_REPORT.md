# SwarmMind query-conditioned disclosure benchmark

**NO-GO for query-conditioned disclosure as SwarmMind’s core discovery mechanism.** Retain this implementation and its benchmark as research artifacts. Use simpler discovery controls in this simulator. The direct-sensor result supports selective model disclosure when one good sensor suffices.

The task was to test whether a compact query about a diagnostic target can help an investigator acquire valuable peer-owned likelihoods at a lower cost. The original DCIC runner and its archives are preserved. The benchmark uses a new trusted simulator with logical agent-local model access and a rotating investigator.

## Run and analysis

The run used the unchanged 39 cells, the 128 validation seeds per cell for comparator selection, and the 512 held-out seeds per cell for scoring. All eleven practical policies saw the same exogenous world for each cell and seed. The relaxed centralized oracle was scored separately on tractable nominal cells. Python 3.12.14 and NumPy 2.3.5 ran with one BLAS thread per process and four workers on an AMD EPYC 9V74 host. Runtime includes per-policy processing, bookkeeping and scoring, and excludes world generation and oracle work. Elapsed network time is simulated and reported separately. RSS in the run manifest is the peak for a worker over its assigned episode jobs.

The validation comparator was frozen by mean loss, then mean bytes. Cell intervals describe paired candidate-minus-comparator differences. Primary-cell bounds use the prespecified simultaneous adjustment, while other cells are exploratory. Macro effects weight scenario families equally and cells equally within family. The same bootstrap seed indices are reused across variants and policies to preserve world-level dependence. A loss of 0.200 means all episodes abstained if the abstention rate is one. A zero comparator byte mean leaves relative byte effects undefined.

The scorecard applies the user's 5% relative loss reduction or 1% relative loss noninferiority with 20% fewer average wire bytes. The earlier absolute, gold-discovery, and sham-overhead thresholds remain visible. Sensitivity in the machine-readable verification artifact uses the fixed alternative thresholds. Lower mean loss and lower bytes are better. Accuracy includes abstentions in the denominator.

## Artifacts and reproduction

- [Implementation and reproduction instructions](QUERY_DISCLOSURE_IMPLEMENTATION.md)
- [Validation lock and selected controls](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/frozen.json)
- [Validation run manifest](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/validation_run.json)
- [Held-out run manifest](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/held_out_run.json)
- [Per-cell and per-policy aggregates, paired intervals, and macro results](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/summary.json)
- [All held-out seed rows](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/held_out.jsonl.gz)
- [Validation seed rows](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/validation.jsonl.gz)
- [Candidate failure and abstention traces](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/failure_traces.jsonl.gz)
- [Independent ledger checks, deterministic replays, and threshold sensitivity](https://github.com/Nidhi-Sahare/Dolphin/blob/06bc2f7d48f89f75027deee39b8e7d84d4b1b17f/query_disclosure_results/verification.json)

The active repository suite ran with `OPENBLAS_NUM_THREADS=1 python -m pytest -q test_*.py -rxX`. It had 125 passes and three expected failures in the archived transport-audit behavior reproduced by the active historical regression tests. The expected failures concern cancelled-reservation reopening, late posterior updates after cancellation, and a lost cancellation retaining a lock. The default recursive pytest collector also discovers a duplicate historical module name, so the command explicitly uses the active root suite. The new bench tests cover paired metadata, exact tiny risk, model access, malformed replies, data and ACK loss, duplicate suppression, caps, deadlines, aliasing, reconciliation, and seed reproducibility.

## Primary conclusions

- **G01, genuine complementarity.** The candidate had mean loss 0.1813 versus 0.1043 for budgeted full exchange, a 73.8% relative increase, despite using 33.9% fewer bytes. The simultaneous interval for the absolute increase was [0.0417, 0.1082]. Accuracy fell from 89.3% to 21.9%. Discovery was 129/512 (25.2%) versus 512/512 (100%) for full exchange and 377/512 (73.6%) for the same-summary ablation. The adjusted interval for candidate minus ablation was [−55.7, −41.2] percentage points. Usable pair completion was 128/512 for the candidate and 511/512 for full exchange. The nominal relaxed adaptive oracle risk was approximately 0.0954. Mean realized loss beyond that expected reference was approximately 0.0858 for the candidate and 0.0089 for full exchange. Bytes per correct diagnosis were about 2,943 versus 1,091.
- **G02, sham.** The candidate, local comparator, and full exchange all abstained on every seed at loss 0.2. The candidate produced zero false coalitions, with a simultaneous Wilson upper bound of 1.65%. It disclosed 3.29 unused models per seed versus 10.48 for full exchange. It still spent 728 mean bytes versus zero for local and 808 for full exchange. Empty or unusable replies charged 152 mean bytes. Median discovery was 719.5 bytes above the frozen local comparator, exceeding the 128.9-byte validation allowance for one exchange. G02 therefore passed the loss and false-coalition checks and failed the practical overhead check.
- **G03, direct-channel control.** The candidate and scope flooding made the same decisions on all 512 seeds, with mean loss 0.1094 and accuracy 89.1%. The candidate used 38.0% fewer bytes, with an adjusted reduction interval of [34.0%, 41.3%]. Both used one action. This cell met the point thresholds and adjusted communication check. The candidate also spent 9.7% fewer mean bytes than its same-summary ablation, indicating that much of the direct-case savings came from selective retrieval and stopping shared by both methods.

Across all 39 cells, none showed a point estimate of at least 5% lower loss against the frozen comparator. G03 alone satisfied the joint 1% loss and 20% byte criteria. Relaxing the diagnostic loss reduction threshold to 2% adds F03, F08, and S06 at the point-estimate level. F03 and S06 had more communication and intervals overlapping zero. F08 used an average of 211 bytes versus zero for its local comparator, and its 4.49% loss reduction had an unadjusted 95% interval from 0.20% to 8.59% reduction. Treat that result as exploratory across the matrix. The macro mean loss was 0.0325 higher, +23.2% relative, with an exploratory 95% absolute interval of [0.0214, 0.0425]. Macro bytes were 2.2% lower. Macro accuracy was 32.3 percentage points lower, with a greater reliance on abstention.

## Why the positive pair failed

In the candidate, discovery constructs one question at the start of the round. When the investigator starts without a relevant local factor, that question has no nuisance anchor. Discovering a factor such as `T XOR Z` does not refresh the question before the next peer receives it. A peer owning `Z` sees a question about `T` with no anchor and declines disclosure. The first factor cannot justify sensing on its own, so the loop stops before an updated question can be sent. A second round requires an initial action. This dependency is visible in `question_for`, `discover`, and the sensing loop.

In G01, the investigator owned neither planted factor in 382 worlds and found the pair in zero of them. It owned the target/interface factor in 58 worlds and found all 58. It owned the nuisance factor in 72 worlds and found the pair in 71. Inspect seed 220000 for a concrete replay. The investigator had no local factor, obtained factor 9 from owner 3, sent owner 7 a request covering factor 10 without adding the unresolved nuisance interface, and dispatched no action. It used 834 wire bytes and abstained. The byte savings came with the cost of missing both the complement and a committed diagnosis. With the known-model cap held fixed, the comparable full-exchange policy acquired the pair nearly every time.

The high-order positives reinforce the failure. The candidate found 14.5% of triple groups and 8.8% of order-four groups, while the frozen full exchange found all planted groups. On the agent scaling axis, candidate gold discovery fell from 22.9% at 8 agents to 6.4% at 32 and 3.5% at 64. At 64 agents, it spent 2,311 bytes per episode, versus 711 for scope flood. On S08, with 64 agents, 2,048 hypotheses, and 384 experiments, candidate p95 runtime was about 154 ms versus 17 ms for the frozen singleton-metadata control. It completed just 2.1% of gold groups. Scope, discovery page limits, and singleton-based shortlisting intersect with the planted mechanism at scale. These runs do not isolate their independent causal contributions.

Nominal bridge localization was 52.1% versus 57.8% for the singleton-metadata control. The absolute loss difference was +0.0082 [0.0008, 0.0160] at unadjusted 95% confidence. On B02, loss and localization tied with scope flood and the candidate spent 2.2% more bytes. The direct benefit did not generalize to this bridge transfer or the positive complementarity families. On E01, the simple anomaly alert detected 17.2% versus 58.8% for scope flood. On E02, a common flip of both parity channels cancels in the diagnostic XOR and does not create a rare symbol. Low alert sensitivity is consistent with that indistinguishability. E03 and E04 had zero candidate false alarms and complete abstention. In F10 and F11, the candidate still had higher loss after configured byte and action prices were added.

## Scope, discrepancies and interpretation

The benchmark is decentralized in model ownership, message-based disclosure, and owner-side execution. One investigator maintains the active posterior per episode, and a trusted process hosts the complete physical simulation and routes messages. The test establishes logical access limits. Agent independence from a shared hypothesis vocabulary, distributed consensus, and process isolation were outside this benchmark.

The implementation uses fixed-cardinality responses, sequential end-to-end transport, and a capped joint shortlist above 12 visible factors. It omits factor-graph optimization and recommendation fusion, exhaustive scale oracle regret, and continuous or refined-bin bridge sensitivity. It evaluates planted complementarity rather than enumerating all gold at scale. In positive cells, the raw false-coalition counter also flags a remaining proper subset when it is logged after an earlier action from a valid whole plan. For example, the near-100% value for full exchange in A01 reflects that accounting issue. Use the counter as defined for sham, and use complete-plan discovery and execution metrics for positives. The report preserves these raw counters and the frozen decision rules. No held-out policy tuning was performed.

The direct-channel result does not establish a contribution distinct from existing targeted acquisition and model-disclosure methods. There is no cross-condition evidence for adopting this mechanism as the project core or for claiming DCIC superiority. The most direct follow-up hypothesis would require re-querying on newly disclosed interfaces and a new, independently frozen comparison, including a stronger recommendation or factor-graph control. This run supplies the negative result and trace needed to justify retiring the current candidate from integration.

## All 39 held-out cells

Each row gives candidate and frozen baseline means, the candidate-minus-baseline loss interval, and actual transmitted bytes. The intervals in this table are unadjusted 95% summaries. Use the simultaneous bounds above for primary conclusions.

| Cell | Frozen comparator | Loss candidate / control | Paired loss difference and 95% CI | Bytes candidate / control |
|---|---|---:|---:|---:|
| G01 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 643.9 / 973.8 |
| G02 | `local_exact` | 0.2000 / 0.2000 | +0.0000 [+0.0000, +0.0000] | 728.1 / 0.0 |
| G03 | `scope_flood` | 0.1094 / 0.1094 | +0.0000 [+0.0000, +0.0000] | 348.0 / 561.7 |
| A01 | `budgeted_full_exchange` | 0.1926 / 0.1398 | +0.0527 [+0.0242, +0.0793] | 723.0 / 1064.8 |
| A02 | `budgeted_full_exchange` | 0.1980 / 0.1797 | +0.0184 [-0.0141, +0.0492] | 778.5 / 1167.2 |
| A03 | `budgeted_full_exchange` | 0.1949 / 0.1609 | +0.0340 [+0.0062, +0.0602] | 641.3 / 973.8 |
| A04 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 630.5 / 973.8 |
| A05 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 678.1 / 973.8 |
| C01 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 647.9 / 973.8 |
| C02 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 674.0 / 973.8 |
| C03 | `local_exact` | 0.2000 / 0.2000 | +0.0000 [+0.0000, +0.0000] | 728.1 / 0.0 |
| C04 | `local_exact` | 0.2000 / 0.2000 | +0.0000 [+0.0000, +0.0000] | 728.1 / 0.0 |
| D01 | `budgeted_full_exchange` | 0.1672 / 0.1043 | +0.0629 [+0.0418, +0.0820] | 578.8 / 974.2 |
| D02 | `scope_flood` | 0.1418 / 0.1043 | +0.0375 [+0.0203, +0.0535] | 506.4 / 788.6 |
| E01 | `scope_flood` | 0.1879 / 0.1750 | +0.0129 [-0.0016, +0.0262] | 610.3 / 553.5 |
| E02 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 613.9 / 976.5 |
| E03 | `local_exact` | 0.2000 / 0.2000 | +0.0000 [+0.0000, +0.0000] | 589.2 / 0.0 |
| E04 | `local_exact` | 0.2000 / 0.2000 | +0.0000 [+0.0000, +0.0000] | 715.6 / 0.0 |
| F01 | `budgeted_full_exchange` | 0.1813 / 0.1059 | +0.0754 [+0.0516, +0.0973] | 697.7 / 1076.1 |
| F02 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 733.0 / 1139.5 |
| F03 | `scope_flood` | 0.1844 / 0.1910 | -0.0066 [-0.0137, +0.0012] | 219.7 / 200.3 |
| F04 | `budgeted_full_exchange` | 0.1824 / 0.1320 | +0.0504 [+0.0297, +0.0695] | 554.9 / 813.1 |
| F05 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 630.5 / 973.8 |
| F06 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 630.5 / 973.8 |
| F07 | `singleton_metadata_query` | 0.1887 / 0.1898 | -0.0012 [-0.0098, +0.0066] | 306.2 / 326.9 |
| F08 | `local_exact` | 0.1910 / 0.2000 | -0.0090 [-0.0172, -0.0004] | 211.1 / 0.0 |
| F09 | `budgeted_full_exchange` | 0.1918 / 0.1734 | +0.0184 [+0.0047, +0.0309] | 564.6 / 760.9 |
| F10 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 630.5 / 973.8 |
| F11 | `budgeted_full_exchange` | 0.1813 / 0.1043 | +0.0770 [+0.0531, +0.0988] | 630.5 / 973.8 |
| S01 | `scope_flood` | 0.1738 / 0.1738 | +0.0000 [-0.0180, +0.0172] | 908.7 / 1006.4 |
| S02 | `scope_flood` | 0.1969 / 0.1176 | +0.0793 [+0.0547, +0.1023] | 1988.8 / 879.1 |
| S03 | `scope_flood` | 0.2008 / 0.1086 | +0.0922 [+0.0660, +0.1168] | 2310.5 / 710.6 |
| S04 | `scope_flood` | 0.1711 / 0.1469 | +0.0242 [+0.0031, +0.0441] | 848.8 / 813.9 |
| S05 | `scope_flood` | 0.1703 / 0.1359 | +0.0344 [+0.0121, +0.0547] | 825.5 / 721.0 |
| S06 | `singleton_metadata_query` | 0.1910 / 0.1980 | -0.0070 [-0.0184, +0.0047] | 1397.7 / 1349.9 |
| S07 | `singleton_metadata_query` | 0.2004 / 0.1996 | +0.0008 [-0.0020, +0.0047] | 1598.5 / 1348.6 |
| S08 | `singleton_metadata_query` | 0.1977 / 0.1992 | -0.0016 [-0.0051, +0.0027] | 2491.2 / 2539.7 |
| B01 | `singleton_metadata_query` | 0.1840 / 0.1758 | +0.0082 [+0.0008, +0.0160] | 6691.1 / 6758.2 |
| B02 | `scope_flood` | 0.1789 / 0.1789 | +0.0000 [+0.0000, +0.0000] | 6690.0 / 6543.8 |

The independent replay reconciled all 219,648 held-out policy rows, verified byte and action accounting, and reproduced all 55 non-runtime rows for five stored worlds. The validation run yielded 54,912 policy rows. Candidate traces cover 16,627 loss, abstention, false-coalition, or missed-completion episodes, including sham abstentions.
