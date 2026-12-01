# Protocol invariants and assumptions

These are proposed safety properties and conditional progress obligations. They are design claims to test and review. The design has no formal verification result.

## State and events

For resource `r`, `high[r]` is the durable highest issued fence and `live[r]` is the sole unexpired grant, if one exists. `Owner[R]` holds immutable operation binding, deadline, phase, execution disposition and an optional seal. A grant is live at an owner event precisely when R/G/B is current, phase permits the action, authorization is valid and owner-local `now < deadline`. An investigator's `Slot[s]` binds a diagnostic run, sensing slot, E/R/G/B, model and local deadline. Its durable evidence log supplies an ordered input to the posterior. Distinct owner and investigator event orders are local; network delivery supplies cross-agent causality.

Name the linearization points in test traces. `Grant`, `Intent`, `Cancel`, `Expire`, `Abort` and `Seal` are owner durability boundaries. `Dispatch` is admission through the controlled actuator path. `PhysicalStart` is a device event, observable in the reference test harness. `Retire` and `Apply` are investigator durability boundaries. A delivered packet alone establishes none of them. At an equal tick, expiry wins when the local clock has already reached the deadline. A cancel and a seal before expiry resolve in owner transition order. An apply and local retirement resolve in investigator transition order.

## Safety properties

| ID | Invariant | Enforcement and reliance |
|---|---|---|
| S1 | Once R is cancelled, expired, aborted or sealed, later commands cannot make it live. | Terminal disposition is durable and monotonic. Reserve cannot recreate known R. Closed admission namespaces reject first-seen old commands after safe compaction. Owner restart invalidates open grants. |
| S2 | A stale result cannot change the active posterior. | Every Apply requires a still-active slot for the exact E/R/G/B and model, an unexpired local wait, and a valid result seal for successful completion during the live owner lease. After local retirement or slot supersession there is no Apply. An owner-expired or owner-cancelled R never has a seal. A sealed historical result for a still-active exact waiter remains eligible after resource reuse. |
| S3 | Repeated delivery cannot cause repeated physical execution of E. | `count(Dispatch(E)) <= 1` in the conservative profile. State uses write-ahead intent, immutable binding, and no replay of uncertain work across restart. `count(PhysicalStart(E)) <= 1` additionally relies on an exclusive controlled actuator and at-most-one start per invocation. A stronger retry profile must prove equivalent device-enforced deduplication. |
| S4 | A delayed cancellation for an old reservation cannot invalidate a newer reservation. | Cancel affects only exact bound R and, when present, G/B. A pre-grant cancel is scoped to exact E/R and cannot target the resource's current unrelated reservation. `high[r]` never decreases and new grants receive higher G. |
| S5 | Resource authorization is exclusive and owner-enforced. | `count(live grants for r) <= 1`. Every Dispatch comes from the configured owner through a live matching grant, authorized requester, allowed experiment and enforced resource safety gate. This includes local investigator/owner operations. Authenticity and actuator exclusivity are assumptions, not consequences of a message format. |
| S6 | Every accepted observation has complete declared provenance and at most one effect. | Apply atomically appends verified evidence with all fields and references specified in the [provenance contract](PROTOCOL_DESIGN.md#result-acceptance-and-provenance). A conflicting sealed result digest for the same E or conflicting measurement-content digest for the same underlying measurement is rejected or quarantined. At most one contribution per E and per underlying measurement within the analysis stream. Replaying the log reconstructs the same posterior for the same ordered evidence and model revision. |
| S7 | A cancellation cannot report never started while the operation may have been dispatched. | A terminal `NEVER_STARTED` requires no admissible dispatch past or future for E. Once intent is durable, conservative recovery reports uncertainty unless authoritative device evidence proves absence of invocation and the old dispatch path is closed. Cancel and caller timeout do not imply physical rollback. |

Dedupe by measurement identity depends on truthful, stable source identities. An authenticated signed seal documents the owner decision and observation binding. It does not prove sensor calibration, truth of the measured quantity, or physical independence among distinct observations.

## Conditional progress

| ID | Property | Required assumptions and limit |
|---|---|---|
| L1 | A lost cancellation cannot leave an indefinite **reservation** lock. | The owner's fixed lease reaches expiry if its clock and transitions progress. Expire is serviced by timers or before the next owner action. Owner recovery aborts old grants. A separate device safety barrier may still prevent resource reuse indefinitely if hardware cannot establish quiescence. |
| L2 | A requester can stop waiting without receiving a cancellation receipt. | Local deadline or explicit retirement uses progressing local scheduling and durable writes, independent of the network. Pending slots on restart are retired in the initial profile. |
| L3 | Eligible work can complete when conditions stabilize. | Requires positive budgets, available owner/device, adequate delivery and scheduling time within finite admission, lease and wait windows, requester retry policy, and absence of persistent contention. This is an opportunity for progress; adaptive policies may still choose to stop. |

Safety properties S1–S7 are designed to tolerate unbounded packet delay, reordering, duplication and loss under the stated storage, authority and device assumptions. Progress L1–L3 has separate timing and availability assumptions. Waiting for ACKs or comparing remote wall clocks cannot turn unbounded asynchronous loss into guaranteed remote completion. See the [failure and restart model](FAILURE_MODEL.md).

## Review by transition

1. **Admit.** Validate one immutable binding, current ticket and owner authority, then serialize resource allocation and increase `high[r]`. Admission from a known terminal R is barred.
2. **Dispatch.** The owner validates the live fenced grant and authorization before durable intent and controlled admission. Replay can observe intent, result or uncertainty. It cannot admit a second start.
3. **Terminate.** Cancel, expiry, abort and seal choose one irrevocable terminal outcome. Cancel without a successful operation receipt does not block local requester retirement. The separate resource-safety gate handles any outstanding hardware work.
4. **Ingest.** The investigator's atomic slot and evidence check eliminates a race with retirement, expiry or replacement. Only a seal can authorize evidence. Old status and receipts cannot reopen a terminal state.
5. **Recover.** Durable counters, bindings, terminal records and accepted evidence survive reboot. Open boot-bound grants retire, and pending physical work is reconciled or quarantined before resource reuse.

This is a proof outline for design review and test-oracle development. It does not establish implementation correctness or cover device or storage behavior beyond the stated assumptions.
