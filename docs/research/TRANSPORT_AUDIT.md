# SwarmMind transport audit

Audit base `80eefbb0ee125021c8a07b13a33ff2248577cea0`. The production runners, transport, and historical outputs are unchanged. The audit subclasses observe the existing runner calls. The checkpoint runs use the original random streams and settings. A separate intervention suite uses a paired packet-loss schedule.

## Reproduce

Use Python 3.12.14 and the pinned NumPy 2.3.5 for the recorded run. Output must be a new path. The runner checks the seed, mode, loss, correctness, abstention, cost, actions, byte totals, and observation counts against every archived row.

```sh
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
OPENBLAS_NUM_THREADS=1 python -B audit_benchmark.py --seeds 64 --output /tmp/swarmmind-audit-fresh.json
python -B audit_summary.py /tmp/swarmmind-audit-fresh.json
```

The [machine-readable result](../../audit_results/transport_audit.json) includes the 120 archived-condition comparisons, 576 controlled runs, seed-level sensing traces, per-message-type accounting, and paired summaries. The result excludes wall-clock timings. Two complete audit runs produced byte-identical JSON.

## Packet counts

Each column pools 60 runs across six policies and ten paired scenario seeds. Original and retransmission attempts include frames rejected by the byte cap. On-wire counts exclude those frames. Data delivery counts represent physical delivery and include duplicates and handler rejections. The combined block count includes data frames and ACKs. Application `accept` is a data message.

| Measurement | Legacy 0% | Legacy 15% | Integrated 0% | Integrated 15% |
|---|---:|---:|---:|---:|
| Original messages attempted | 742 | 742 | 1,105 | 927 |
| Original messages on wire | 742 | 742 | 1,087 | 777 |
| Data packets delivered | 742 | 842 | 1,087 | 888 |
| ACKs delivered | 742 | 727 | 1,079 | 729 |
| Retransmissions attempted | 0 | 259 | 52 | 614 |
| Retransmissions on wire | 0 | 259 | 0 | 245 |
| Retransmissions delivered | 0 | 234 | 0 | 235 |
| Duplicates suppressed by transport | 0 | 0 | 0 | 120 |
| Legacy repeat deliveries within a send | 0 | 100 | 0 | 0 |
| Budget blocks, data and ACK | 0 | 0 | 78 | 538 |
| Expired messages | 0 | 0 | 0 | 0 |
| Other handler rejections | 0 | 0 | 0 | 0 |
| Logical data messages accepted without ACK | 0 | 15 | 8 | 39 |
| Logical data messages never accepted | 0 | 0 | 18 | 159 |

Legacy repeat deliveries are repeat wire successes inside one send call. The legacy runner applies the Boolean result of the call once and has no receiver dispatch or transport deduplication.

At 15% loss, 369 of the integrated runner's 614 retry attempts were blocked before entering the wire. The 538 total blocks split into 150 first data attempts, 369 data retry attempts, and 19 ACKs. At zero loss, all 52 retry attempts were budget-blocked. The checkpoint runner's `retries` field combines these with actual wire retransmissions.

## Byte accounting

Useful bytes count first accepted data deliveries and delivered ACKs. This is a transport-level definition. An accepted message can still contribute no observation or diagnostic information. Duplicate data is separate because it can help recover an ACK. Unsuccessful bytes are charged frames dropped, directed to an unavailable destination, or rejected or expired at the handler. Budget blocks charge zero.

| Type or disposition | Legacy 0% | Legacy 15% | Integrated 0% | Integrated 15% |
|---|---:|---:|---:|---:|
| Query | 13,200 | 17,820 | 18,026 | 24,127 |
| Offer | 242,200 | 316,615 | 378,390 | 446,720 |
| Reserve | 0 | 0 | 8,712 | 6,768 |
| Accept | 0 | 0 | 7,865 | 5,330 |
| Request | 2,057 | 2,737 | 7,986 | 5,346 |
| Result | 4,459 | 6,081 | 16,802 | 11,528 |
| Cancel | 0 | 0 | 6,695 | 3,900 |
| ACK | 8,904 | 10,104 | 81,104 | 65,022 |
| **Total** | **270,820** | **353,357** | **525,580** | **568,741** |
| Useful | 270,820 | 270,640 | 525,580 | 440,384 |
| Unsuccessful | 0 | 53,292 | 0 | 64,906 |
| Duplicate data | 0 | 29,425 | 0 | 63,451 |

At 15% loss, offers consumed 78.5% of integrated traffic. The integrated offer sends full-precision means, while the legacy wire-size calculation uses rounded means and the runner reads the full-precision shared arrays. The integrated replay path also sends full data frames again to recover a lost ACK. This audit does not remove fields or change retry behavior.

## Why 66 integrated sensing executions disappeared

Both loss conditions entered the measurement routine 156 times, leaving the same 24 unused slots in local-only runs. At 15% loss, only 90 measurements reached execution, and all 90 delivered evidence. The trace classifies the remaining 66 by the first stage that prevented execution.

| Stage | Slots | Observed cause |
|---|---:|---|
| Reservation never reached owner | 44 | 40 blocked on all three attempts. In four slots one frame was lost and the next two were blocked. |
| Owner reserved but requester never saw application accept | 8 | All three accept attempts were budget-blocked. |
| Requester received accept but owner never saw request | 14 | 10 blocked on all attempts. In four slots one frame was lost and the next two were blocked. |

No failed slot at this checkpoint was attributed to handler rejection, expiry, or an executed measurement with a missing result. Integrated discovery still degraded, from 250 to 225 remote offers learned across the 60 runs. The paired intervention suite separately shows that missing result delivery can occur, including with ACK-only loss under the shared byte cap.

## Recommendation

**Redesign the protocol.** Keep the existing transport as a simulator and historical comparator. Specification and tests should define an owner transaction with an idempotent operation ID, bounded reservation lifetime, terminal cancellation, and result validity under retry and recovery. Separate physical delivery, handler disposition, and sender confirmation in the API. Then evaluate protocols with an explicit wire format, paired network conditions, and distinct sensing and communication budgets. Budget relief recovers executions in the controls, but it does not fix reservation replay, late result acceptance, or lost-cancel liveness. The results establish no DCIC superiority.
