# SwarmMind durability and rollback repair

The isolated durability profile starts from `b3cffd0bff466e3e46a3ef1f29afd98662004177`. `experiment_durability.py` reuses the experiment owner's existing lifecycle and adds a guarded execution path. The baseline implementation, authentication and cryptographic code, network authorization, investigator, bridge diagnosis runner, and historical results retain their original behavior.

## Startup and quarantine

1. Open the owner store in read/write-existing mode on recovery. Verify SQLite integrity, exact table schema, the single canonical state row, and owner/resource identity. A missing store is an error. Fresh provisioning is explicit and requires a fresh authority; existing baseline databases lack an independent history witness.
2. Under the owner SQLite write transaction, compare the entire owner snapshot and live intent with the separate authority's witness. Validate owner incarnation history and its generation watermarks, grant generation coverage, phase transitions, ticket/grant/operation bindings, lease intervals, live reservation uniqueness, execution intent and authority claims, and sealed result bindings. Each retained grant's generation belongs to its issuing incarnation. A valid restart advances the boot while retaining the generation high-water mark.
3. Fail closed on unknown or contradictory history. Reject startup or further owner transactions and latch the reason in the authority when usable. Database or authority failure never triggers counter repair or new provisioning. A declared restoration of uncertain history can be latched through the trusted authority API. The profile has no API to clear history quarantine.
4. Keep device uncertainty separate. Clean recovery of an unsealed intent retires that operation as uncertain. The existing local device reconciliation path can allow new work after trusted quiescence. It cannot clear the history latch or permit the same consumed operation to execute again.

## Execution authority and the restore boundary

On each owner mutation, the authority commits a witness to the resulting owner state and its live execution intent. SQLite then commits the owner snapshot. A crash after the witness commits and before owner commit leaves divergent journals, so startup quarantines. There is no automatic reconciliation of this two-store commit gap.

Before invoking the simulated actuator, the guarded path requires matching witnessed intent for the operation and owner boot. The authority durably consumes the operation ID and rejects a previously consumed ID. The device is invoked only after that claim commits. An interruption between claim and invocation can leave zero invocations and one consumed operation. This profile prioritizes at-most-once adapter invocation over completing every admitted operation.

| Restore or enforcement case | Result and assumption |
|---|---|
| Owner database restored, authority intact | Witness mismatch prevents startup and stale-worker transactions. The independent claim also rejects the consumed operation at the guarded actuator boundary. |
| Owner and authority both silently restored | The two stores can present a mutually consistent earlier history. The regression fixture demonstrates two invocations for one operation in this case. A counter or digest inside the restored history cannot distinguish it from the original state. |
| Authority missing or history explicitly uncertain | Recovery refuses service. For a declared restore when the authority can be written, the operator can latch quarantine before returning the resource to service. |
| Device or gateway durably owns operation IDs | Can enforce deduplication across owner rollback if its retained operation history and authoritative device path survive independently. The implementation uses a separate SQLite journal as a simulator model of this boundary. |

A single rollbackable SQLite database can detect internal inconsistencies, enforce ordinary transaction atomicity, and deduplicate retries while its history remains intact. It cannot detect every internally consistent restore or prevent replay using an erased execution record. An independently retained witness or equivalent monotonic authority is needed to detect that restore. An independent execution ledger or actuator-owned ID is needed to enforce deduplication at the dispatch boundary. A standalone monotonic counter can fence epochs, while per-operation claims are still needed to reject repeated IDs. The sandbox places both SQLite files locally to test the model; real enforcement requires a separate failure domain and an exclusive path through the authority. The tests establish no exactly-once physical execution or hardware safety.

## Validation

The new tests cover corrupt and malformed SQLite state, readable contradictory records, generation regression, incarnation mismatch, owner-only restore, duplicate claims, and history and device quarantine. They exercise 18 actual process kills across relevant persistence boundaries, including uncommitted SQL mutations in the authority and owner stores, and use a separately fsynced simulated device trace. The 32 seeded schedules replay cancelled, expired or old-boot traffic under seed 58421. The coordinated-restore trace is an intentional counterexample outside the independent-history assumption.

Run from the repository root on Linux. Choose a new output path for each run.

```sh
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v test_experiment_durability
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
OPENBLAS_NUM_THREADS=1 python -B durability_stress.py --output /tmp/swarmmind-durability-new.json
```

The checked-in results contain the corruption cases, individual process cuts, replay schedules and rollback traces. [Machine-readable results](../../durability_results/validation.json)
