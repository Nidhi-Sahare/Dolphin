# SwarmMind recovery and concurrency audit

The implementation and its tests were inspected alongside the four design documents and the design review. The prototype remains pinned at `bb266062df5e311966784e30d410e28ebef9dc94`. This audit added test and measurement code only.

## Transition and persistence map

`Snapshot.update` obtains a fresh SQLite connection, starts `BEGIN IMMEDIATE`, reads one JSON row, writes a replacement only when state changed, and commits before the role returns a reply. The normal profile uses FULL synchronization and DELETE rollback journaling. New role provisioning creates the physical file, table, and initial row separately before boot. An interrupted or malformed initial database causes startup failure. The startup path does not validate cross-field invariants in otherwise readable records.

| Transition or event | Actual durable and external boundary |
|---|---|
| Owner startup / investigator startup | Each boot updates its one role database. Owner aborts open grants/tickets and quarantines an unresolved intent or a nonidle device. Investigator retires unaccepted waits. Sealed results and accepted evidence remain. Monotonic time origin can reset at constructor entry. |
| Investigator begins | Snapshot increments operation sequence, binds the slot, retires superseded pending work, and returns the new operation. |
| Owner issues a ticket | First request persists E and ticket before publication. Known ticket replay returns a prior disposition and never renews. |
| Investigator reserves | Verifies ticket, persists ticket and lease parameters locally, then returns the reserve message. |
| Owner grants | Refreshes the lease state, checks exact ticket and device availability, then atomically installs the grant and increments the resource fence before reply. |
| Investigator records grant | Checks the fixed binding and signed ticket/grant, then commits the expected execute digest and `AWAIT_RESULT` before returning execute. |
| Owner executes | First transaction commits `INTENT`. The second rechecks boot, lease, authorization and device idleness. It holds the SQLite write lock across the synchronous device call, then either commits `SEALED` or terminates with `UNCERTAIN`. A live retry observes intent or the canonical result. A process death between the two commits or inside the second transaction leaves durable intent. |
| Owner cancels / expires / aborts | Closes only the exact operation. A `TICKET` or `GRANTED` operation that never had intent can end with `NEVER_STARTED`. A live `INTENT` becomes terminal `UNCERTAIN` and separately quarantines the resource. Clock regressions latch an owner fault and close the live grant. |
| Owner reconciles | Requires no live grant and affirmative quiescence from the device stub. Clears only the resource barrier and leaves the operation terminal. |
| Investigator retires | Commits `RETIRED` before returning a cancel frame. Acceptance already committed cannot be undone by this call. |
| Investigator accepts | Validates a private envelope snapshot before acquiring the write lock. The transaction rechecks the current slot, exact boot/fence/binding, local deadline and evidence identity, then commits evidence with the resulting phase. Authentication policy is an exception to the recheck. |
| Repeat, status, and posterior | Terminal replays return recorded status or canonical results. Owner status can lazily apply expiry but is unsigned. Posterior reads committed evidence order without a new write. |

The implementation uses a derived operation identity in place of a separate explicit serialized R. It implements ticket issuance rather than peer model negotiation. Authenticated paths and provenance remain simulation-scoped. Revocation is checked before request dispatch and before owner seal through a callback, without a durable investigator revocation barrier. The clock stall model, trusted quiescence, and trusted storage assumptions still apply. A blocked synchronous device call can hold the database write lock and delay other transitions. The rollback-journal experiment does not cover power failure, torn sectors, device drivers, or durable hardware fences.

## Process termination

The harness starts a real subprocess, installs fault hooks without editing the prototype, waits until the child stops at the indicated boundary via SIGSTOP, sends SIGKILL, and reopens the role databases. The fake actuator journals start/completion to a separate fsynced file. It survives owner process termination. At two cuts the hook stops after a SQL update reached the active transaction and before SQLite commit, with a 4,616-byte rollback-journal file present. The first post-kill database read is timed separately from role boot.

| Cut | Observed recovery |
|---|---|
| Before intent | Owner boot aborts the grant and reports never started. No device event. |
| After intent, during invocation, after invocation, before seal commit, and after SQL update before seal commit | Owner recovers `UNCERTAIN`. Replay issues no new invocation whether the independent trace shows no start, a start alone, or a start and completion. |
| After seal before transmission | Durable result replay matches the original sealed envelope. Device events do not change. |
| Before evidence commit, including after SQL update before commit | The posterior remains 0.5. Restart retires unaccepted pending work. |
| After evidence commit before reply | The posterior remains 0.75 after restart. Evidence was applied once. |
| After boot, begin, ticket, reservation, grant, requester execute preparation, retirement, owner cancellation, expiry, or reconciliation commits | Persisted transition is visible on the next open. No old execution is resumed. |

All 21 observed terminations exited with SIGKILL. The uncertain-during-invocation case could not reconcile while the fake device's durable trace ended at start. After separately recording quiescence it could grant new work; replay of the original operation remained uncertain. The harness does not model a broken device that falsely reports quiescence.

## Concurrent schedules

Independent threads contend on actual SQLite connections. The result pre-verification and cancellation test runs retirement-first, acceptance-first, and a free race. Both forced orders matched the corresponding serial outcomes. When retirement won, there was no evidence update. When acceptance won, cancellation returned no outgoing command and the accepted observation remained. Two simultaneous investigators received one grant and one BUSY reply. Eight simultaneous duplicate executes produced one device invocation. A concurrent old cancel and old reserve both returned EXPIRED while the newer operation executed. Two resources under different owners accepted independent observations while the wrong owner refused a cross-routed reservation.

Twenty-four seeded message schedules replay old reserve, execute and cancel against the new operation. Initial conditions cycle through old cancellation, lease expiry with cancellation dropped, and owner restart. None of the observed schedules resurrected the old operation. These tested interleavings support S1–S5 and S7 under the prototype's assumptions; they are not an exhaustive proof. An owner clock held still returned BUSY repeatedly. A same-boot backward jump latched failure, and quarantine persisted across reboot until explicit reconciliation. Forward movement across a deadline expires access on the next action. There is no background expiry service.

## Storage fault counterexamples

- **Valid stale backup.** A restored earlier owner database reused incarnation 2 and generation 1. With the same provisioned key and simulated clock it reproduced the old ticket and grant. The same operation executed a second time. The test preserves the full discrepancy as a characterization of failure outside the prototype's intact-storage assumption. SQLite transaction durability alone provides no rollback detection.
- **Readable but inconsistent database.** An intact SQLite database with a decreased JSON generation high-water mark passed startup and reused a generation. Startup validates identity but does not reconcile counters with all retained grants.
- **Missing, truncated, malformed.** A missing file, truncated SQLite file, or non-JSON snapshot failed opening or recovery. The prototype did not reprovision those stores. These are fail-closed errors, not automatic repair.

Require semantic validation and a rollback policy before integration. To support restoration in the safety model, use an independently durable epoch or fence anchor plus an actuator boundary that rejects old authority. Until that exists, a restored or ambiguous store should not issue grants or allow device reuse. Enforce a clear exclusive ownership/startup contract. [Raw crash, race, and counterexample traces](../../protocol_stress_results/stress.json) · [Authentication findings](AUTHENTICATION_REVIEW.md)
