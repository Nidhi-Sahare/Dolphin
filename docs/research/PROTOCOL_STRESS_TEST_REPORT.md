# SwarmMind adversarial lifecycle validation

**Decision: requires targeted repairs before integration.** The unchanged prototype at `bb266062df5e311966784e30d410e28ebef9dc94` preserved its owner and investigator transitions in the observed loss, replay, crash, and concurrency tests with intact storage and trusted endpoints. Restoring a valid older database caused a repeated invocation. Readable inconsistent state reused a fence. A verifier could authenticate an owner-shaped result using its shared secret, and a result already preverified could commit after key removal.

| Invariant | Observed result and scope |
|---|---|
| S1. Terminal operations stay closed | No resurrection in 24 seeded schedules, including old wire messages crossing restart. Restoration of an older database removes the durable replay barrier and produces a counterexample. |
| S2. Stale evidence cannot affect the active posterior | Retirement, replacement, local expiry and incorrect generation checks held in tested schedules. The authentication policy was checked before the transaction, so immediate key revocation is weaker than local retirement. |
| S3. Duplicate delivery does not dispatch twice | Eight concurrent duplicates and replay after real process termination did not repeat execution with intact storage. The stale-backup trace records two invocations for the same E. |
| S4. Old cancellation cannot invalidate a newer grant | Concurrent and reordered old cancellation and reservation replay left the newer operation executable. Restore or semantic corruption can reuse fence values and invalidate global monotonicity. |
| S5. Dispatch comes from the authorized resource owner | Cross-owner requests and competing owner grants were rejected as expected under trusted routing. No production principal or actuator attribution is established. |
| S6. Evidence is attributable and contributes once | SQLite serialization and evidence deduplication held. The HMAC verification secret is also a signing secret, so verification alone cannot demonstrate that the physical owner produced an accepted envelope. |
| S7. Ambiguous work never reports never started | Durable intent without a seal recovered as uncertain and replay caused no new invocation. An earlier backup can remove the intent record the guarantee depends on. |
| L1–L3. Progress is conditional | Lease expiry at the next owner action releases an idle reservation; requester retirement needs no receipt. Stalled clock, interrupted transport, and a device that cannot establish quiescence can still stop progress. |

The nine new test methods characterize both passing properties and known failing safety/security claims. In particular, a passing rollback characterization means the test reproduced the violation. It is not evidence that restoration is safe. The full suite ran 67 tests with 64 passes and the three expected failures retained in the historical audit. The stress report includes 21 SIGKILL traces, 24 deterministic replay schedules with seed 42182, and real threaded races. Thread scheduling and latency measurements vary. No claim covers every interleaving, formal verification, hardware safety, or paired diagnostic accuracy. [Persistence and concurrency details](RECOVERY_AND_CONCURRENCY_REPORT.md) · [Authentication review](AUTHENTICATION_REVIEW.md)

## Matched transport and overhead

The matched workload uses the same six serialized application frames, agent addresses, loss draws, byte cap of 1,000,000, and two retransmissions after an initial attempt for each pair. The wire-only control replays prebuilt payloads through the existing `transport.Transport`. The live variant produces those payloads in the prototype and sends them through that same historical transport in a standalone benchmark. Neither changes the diagnosis runner. Both stop the exchange if a required data frame cannot reach the receiver. ACK loss may trigger transport retransmission; a received data frame can advance the application even when no ACK reaches the sender. Loss is sampled independently by lane and attempt using a hash of the seed, message ID, lane, and attempt. Rates apply to both lanes. The 32 seeds per condition are 52100–52131.

Wire counts matched per pair, which isolates the extra live application work for a fixed workload. These are not comparative performance figures for the old and new application protocols in a diagnosis benchmark. Application bytes count first requests and responses as submitted, while the wire total includes all charged data envelopes and ACKs. Retry bytes overlap the wire total.

| Loss per lane | Complete exchanges | Mean application B | Mean framing B | Mean ACK B | Mean retry attempts / B | Mean wire B | Median wire-only / live processing |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0% | 32/32 | 3,820 | 481 | 546 | 0 / 0 | 4,847 | 0.30 / 9.82 ms |
| 15% | 32/32 | 3,820 | 677 | 651 | 2.44 / 1,862.5 | 6,815 | 0.33 / 10.37 ms |
| 40% | 21/32 | 3,217 | 867 | 592 | 5.59 / 3,946.5 | 8,173 | 0.36 / 9.94 ms |

At 40% loss, incomplete exchanges reduce the number of original application frames. Latencies include the complete attempt or time to protocol stop under simulated delivery, with no modeled link RTT. They exclude test fixture provisioning. In the separate 21-cut process experiment, median owner and investigator boot transactions took 1.37 ms and 1.26 ms respectively after the first database read. The first-read medians were 0.32 ms and 0.20 ms. Those measurements exclude process launch, fault injection, and device reconciliation. Python 3.12.14, SQLite 3.53.1, Linux.

| Durable store sample | Owner DB | Investigator DB | Peak rollback journal observed at commit | Sum of pre-commit journal sizes | WAL |
|---|---:|---:|---:|---:|---:|
| 1 successful exchange | 8,192 B | 8,192 B | 4,616 B | 36,928 B (8 commits) | 0 B |
| 32 successful exchanges | 139,264 B | 184,320 B | 16,928 B | 4,148,888 B (256 commits) | 0 B |

The journal sizes are file sizes sampled immediately before commit, including rollback-journal allocation. The sum is not a physical write or fsync count. The prototype uses DELETE journaling, so no WAL was used. Wire-only replay has no persistence. Snapshot rewriting and indefinite retention cause growth and write amplification. [Per-seed benchmark and storage samples](../../protocol_stress_results/overhead.json)

## Reproduce

Run from the repository root on Linux. Output paths must be new. The recorded files are retained under `protocol_stress_results/`.

```sh
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
OPENBLAS_NUM_THREADS=1 python -B protocol_stress.py --output /tmp/swarmmind-stress-new.json
OPENBLAS_NUM_THREADS=1 python -B protocol_stress_benchmark.py --seeds 32 --output /tmp/swarmmind-overhead-new.json
```

Before integration, add startup semantic checks and enforce a rollback or restore policy with a trustworthy monotonic anchor if backups may be restored. Make result trust part of the acceptance transaction under an explicit rotation and revocation policy. Use owner-specific asymmetric signatures from a vetted library where verification crosses principal boundaries. Preserve authenticated terminal dispositions and keep the device quiescence boundary explicit. Re-run these cases against the repaired implementation before enabling integration.
