# SwarmMind experiment lifecycle protocol

**Proposed design.** This specification starts from audit commit `01d3acaa9405a16c14c6ba93698b56028258eda7`. The investigator selects an experiment using its own offers and posterior. The owner of each resource serializes authority over that resource. Investigators can coordinate with several owners independently. There is no global lock manager, planner, clock, or consensus step.

## Roles and identities

| Identifier | Scope and construction | Rule |
|---|---|---|
| `principal_id` | Stable owner or investigator identity authenticated by the deployment | An address alone confers no authority. The simulator may bind a principal to a trusted registered endpoint. |
| `E` experiment operation | `(investigator_id, durable_epoch, durable_sequence, owner_id, resource_id, spec_digest)` | Allocated and persisted before sending. One E specifies one intended acquisition and cannot be presented to a different owner or resource as the same operation. A retry reuses E. |
| `R` reservation | `(owner_id, resource_id, E)` | Derivable before grant, permitting cancellation before a grant arrives. One reservation per E in this version. A new experiment has a fresh E and R. |
| `G` fence | Durable, strictly increasing integer per owner and resource | Allocated atomically with a new grant, never recycled or reset on restart. Used with the full R. Within the owner's state, a higher G supersedes permission to operate the resource under an earlier G. |
| `B` boot identifier | Durable owner boot incarnation | New B on recovery. Open grants and admission tickets from earlier boots are invalid. Sealed results may remain verifiable across boots. |
| `measurement_id` | Stable source-scoped identifier for a physical acquisition or precomputed observation | Distinct from E. Multiple operations that expose the same underlying observation must preserve its identity so the inferencer can avoid counting it twice. |

Reusing an E with different bindings or parameters is a conflict. Retransmissions may have different transport IDs but use the same semantic operation and arguments. A replacement with a new E is a new authorization, never a transparent retry for an operation whose execution is uncertain. The planner may schedule a replacement for the same intended acquisition only after an authoritative `NEVER_STARTED` disposition. Otherwise a consciously authorized fresh acquisition must be recorded as a distinct decision, with device quiescence and evidence correlation considered.

## Messages

Messages use a versioned canonical encoding. Every application envelope carries `version, kind, sender, recipient, message_id, auth`. Operation messages also carry `E, R, spec_digest` and, once allocated, `G, B`. Replies bind the original operation and response type; request correlation IDs are diagnostic only. The authenticated envelope covers all fields, including provenance digests, membership or credential scope, and recipient when sharing is restricted. Production requires authenticated endpoints and verifiable owner attestations. The initial reference simulator can use trusted endpoint binding and integrity-checked receipts. A transport ACK confirms only its declared packet event and never constitutes a grant, commit, or cancel receipt.

| Message | Additional required fields and semantics |
|---|---|
| `DISCOVER` → `OFFER` | Discovery requests scopes and capabilities. Offer advertises owner, resource, scope, experiment/model/schema version, capability reference and a short-lived admission ticket bound to requester, resource, descriptor version and boot. It exposes only policy-approved model information. |
| `RESERVE` → `GRANT` / `DENY` | Request carries admission ticket, canonical experiment parameters or verified reference, and requested lease duration. Owner checks capability and ticket, clamps duration, then persists R, G, B, lease and binding. Grant carries admitted spec, actual duration, owner-local clock domain, grant/deadline metadata, and authenticated grant digest. Deny includes reason and, where appropriate, a retry hint or terminal disposition. A transient busy response creates no grant. |
| `EXECUTE` → `EXEC_STATUS` / `RESULT` | Execute carries R/G/B and grant digest. Owner checks live grant, authenticated requester and current authorization, persists intent, then invokes the local actuator at most once under E. Status can be pending, terminal, or unknown. Repeated execute can return prior status or canonical result; it cannot dispatch again. |
| `CANCEL` → `CANCEL_STATUS` | Cancel includes E/R and spec binding, and G/B if the requester has recorded a grant. A pre-grant cancel with no fence includes the admission ticket and may terminally retire only that exact E/R. Owner returns a durable disposition, with `NEVER_STARTED`, `MAY_HAVE_STARTED` or a sealed result reference. An ACK is neither proof of cancellation nor evidence that no acquisition occurred. |
| `STATUS` → `OP_STATUS` | Authorized participant queries exact E/R, optionally with known G/B and grant digest. Response includes immutable binding, current or terminal phase and execution disposition, and result digest or retained canonical result if allowed. `UNKNOWN` does not certify that no execution occurred. |
| `RESULT` / optional `RESULT_RECEIPT` | Result carries the owner-authenticated seal and provenance below, including the canonical measurement-content digest and a separate digest of the bound result envelope. Receipt names the evidence ID, result digest and accepted/duplicate/retired disposition. It may suppress retransmissions or aid archival; receipt loss cannot permit another execution. |

Identifiers and digests are canonical nonempty byte strings or typed tuples as defined above. Sequence numbers and fences are nonnegative arbitrary-width integers with no wraparound. Ticks and durations are nonnegative integers in the declared monotonic clock domain. Optional fields are explicitly tagged. Model, credential and schema references include versions; verdicts and reasons are enumerated. Reject unknown state-changing kinds and unsupported versions. The declared schema must bound parameter and payload sizes before authorization or storage. Exact encoding and cryptographic primitive choices are implementation decisions.

Malformed or unauthorized messages cannot mutate operation state. Commands use explicit state checks, never arrival order or transport sequence numbers. Unknown operations grant authority only through a valid `RESERVE`. An owner checks an already known operation's immutable binding and returns its existing disposition before considering creation. In particular, repeated reserve never extends a lease and repeated execute never creates a grant. For an unknown reservation, a valid pre-grant cancellation with its admission ticket records a terminal tombstone before returning success. If that ticket expired or belongs to a closed boot, no grant can be created from it. For a known grant, authenticate a pre-grant cancel against the recorded ticket digest even if the admission deadline has since passed. The admission deadline limits creation, while the grant deadline governs execution. The owner persists a single immutable admission binding per E/R, including the ticket digest, boot and deadline, before publishing the ticket. Repeat discovery for that E/R can return the original ticket or its closed disposition. It cannot mint a substitute or extend the deadline. The requester includes E/R and the spec digest when requesting a ticket. General discovery may advertise capabilities without minting tickets.

Closed R records, or an equivalent durable replay barrier, survive arbitrary message delay. With unbounded delay, a TTL on the record alone is insufficient. Admission tickets cannot be renewed under the same operation. An implementation that compacts state must durably prove that the exact operation's admission namespace is closed (including rejection of fresh ticket issuance for that E), retain G high-water marks, and preserve execution uncertainty and accepted-evidence deduplication. The initial profile retains full lifecycle records and does not rely on compaction for correctness. With bounded storage, refuse new admission when retention cannot be guaranteed. See [recovery and storage assumptions](FAILURE_MODEL.md).

## Owner state machine

`SEALED`, `CANCELLED`, `EXPIRED` and `ABORTED` are terminal outcomes for R. Each transition uses the owner's serialized durable state and its local monotonic clock. At `now >= deadline`, an unsealed grant is expired before processing a command or sealing a result. Lease duration is fixed at grant; there is no renewal path in this version.

```mermaid
stateDiagram-v2
    [*] --> Unseen
    Unseen --> Granted: valid reserve and resource idle
    Unseen --> Cancelled: valid pre-grant cancel
    Granted --> Intent: authorized execute recorded before trigger
    Granted --> Cancelled: matching cancel
    Granted --> Expired: owner deadline
    Granted --> Aborted: restart or authority revoked
    Intent --> Sealed: valid completion before deadline
    Intent --> Cancelled: matching cancel before result seal
    Intent --> Expired: owner deadline before seal
    Intent --> Aborted: restart or authority revoked
    Cancelled --> [*]
    Expired --> [*]
    Aborted --> [*]
    Sealed --> [*]
```

- Serialize grant allocation, lease decisions, status transitions and the initial actuator dispatch authorization. Grant state is durable before sending the grant. A grant response can be replayed only while still live; otherwise return current or terminal status. A worker must revalidate the live R/G/B and authorization at the actuator boundary. Cancel or expiry prevents a new dispatch for R. A device may start or finish previously admitted work after cancellation or expiry. The safety barrier remains in force until that work is resolved.
- An unsealed terminal transition releases the reservation lock. If a physical command might still run, an independent resource-safety barrier holds until the device provides certified quiescence or an operator safely re-establishes exclusive control. A fenced device, where supported, rejects commands using stale resource generations at its own boundary. A process-local check cannot fence a delayed hardware command on its own.
- Commit the authenticated result and terminal `SEALED` disposition atomically before publication. Seal binds one acquisition to E and includes the owner-local authorization and completion events. Late device output after cancel or expiry can remain in the audit log; it cannot acquire a valid seal.
- If cancel races with sealing, the owner serializes the two. If cancel wins, no seal can exist. If seal wins, the owner reports `ALREADY_SEALED`, and the investigator's separately retired wait remains retired. Cancellation must not roll back an observation already accepted by the investigator.

## Investigator state machine

The investigator persists experiment bindings and owner grant before sending execute. It accepts result or application status only for the recorded operation. Local `LocalDeadline` uses its own monotonic clock and is a wait policy rather than a conversion of the owner's lease. The investigator may shorten its wait. It cannot extend an owner grant.

```mermaid
stateDiagram-v2
    [*] --> AwaitGrant
    AwaitGrant --> AwaitResult: verified grant then durable execute intent
    AwaitGrant --> Retired: cancel or local deadline
    AwaitGrant --> Retired: restart without recoverable wait
    AwaitResult --> Accepted: verified sealed result before local deadline
    AwaitResult --> Retired: cancel or local deadline
    AwaitResult --> Retired: authoritative terminal failure or slot supersession
    AwaitResult --> Retired: restart without recoverable wait
    Accepted --> [*]
    Retired --> [*]
```

Cancellation locally retires the slot **before** sending `CANCEL`. The investigator does not wait for a receipt before rejecting later evidence. It may retry cancel or query status within finite communication budgets. On recovery it rebuilds its posterior from committed evidence. The baseline profile retires all unaccepted pending operations on investigator restart because it cannot reconstruct a previous monotonic deadline. It can still query owner status for accounting. A late grant or result cannot reopen a retired slot. Delayed busy replies, transport ACKs and other nonterminal status messages cannot retire a live slot or overwrite a recorded grant. Only local retirement or a verified terminal failure for the matching operation can retire it. Slot replacement and the observation commit use the same local transaction boundary, preventing a checked-but-stale result from racing the replacement.

## Result acceptance and provenance

Apply evidence only when the local wait remains active and unexpired, E/R/G/B match the recorded grant, the active diagnostic run and sensing slot still refer to that operation, and the authenticated owner seal proves valid completion while the owner grant was live. Validate requester, resource, experiment and model version, schema, units, capability reference, grant digest and result digest. Replays of a committed result digest acknowledge the existing disposition without changing belief. A different sealed operation carrying a previously applied measurement ID and the same canonical measurement-content digest is logged as duplicate evidence without another contribution. Conflicting content for that ID or conflicting sealed results for the same E are integrity failures. A result with a newer or older fence cannot silently replace the expected binding. Compare owner event ordering in the signed clock domain, never an owner timestamp to an investigator timestamp.

The state and meaning of a seal are stable. Once sealed, a result represents a completed operation, even if the owner subsequently grants the resource to another investigator. It may still be accepted by its original active waiter. A later resource grant by itself does not supersede another investigator's diagnostic slot. A result after that slot is retired or replaced is stale regardless of the owner's state. Attempting to reject every result based on the owner's instantaneous resource state at the receiver would require additional synchronization. See [failure model](FAILURE_MODEL.md).

Each accepted entry retains the diagnostic run and slot, E/R/G/B, principals, resource and permitted offer/capability version, canonical experiment and model references, measurement ID, schema/units, canonical measurement-content digest and data or immutable content reference, grant and execute digests, owner-local grant/deadline and completion ordering, owner seal and verified result digest, and local acceptance/log ordering with posterior/model revision. Referenced material must remain resolvable for the audit horizon. A device cannot prove its own physical correctness through this message chain. De-duplicate the evidence by E and measurement identity within the analysis stream. Log the accepted digest and evidence transactionally, then derive or replay posterior updates from the ordered log.

## Example timelines

| Timeline | Owner | Investigator |
|---|---|---|
| Cancel arrives before reserve | Persists terminal R from authorized pre-grant cancel. A delayed reserve returns a terminal disposition. | R is already retired; a delayed grant or result cannot change state. |
| Cancel packet is lost | Reservation expires locally. Delayed execute for its R/G is refused; the next grant uses a larger G when hardware is idle. | Retires immediately, can retry cancel or status, and never waits indefinitely for permission to abandon. |
| Result is sealed before cancel | Reports `ALREADY_SEALED`; the canonical result can be recovered for audit. | If already retired, rejects the result even if it arrives before the cancel receipt. If it committed evidence first, that prior update stands. |
| Owner crashes after durable intent, before outcome is known | Restarts under a new boot, closes the old grant, preserves the uncertain intent and queries the actuator if possible. | No result without a seal; timeout or restart retires the slot. It does not blindly retry as a fresh acquisition. |

## Alternatives

| Approach | Safety and liveness | Communication and fit |
|---|---|---|
| Lease alone | Releases unused grants with a progressing owner clock. Replay and stale in-flight commands need separate defenses. | Low message cost; useful for bounded reservation lifetime. |
| Generation fence alone | Delayed commands cannot use an older live resource authority when every enforcement boundary checks the fence. It supplies no timeout or delivery guarantee. | Token field and durable monotonic storage; a necessary layer. |
| Per-owner durable state machine | Serializes authorize/execute/seal/cancel and preserves replay barriers. Each resource depends on its owner remaining available or recovering safely. | Admission ticket exchange, grant, execute and result traffic, plus exception traffic. Fits one owner per sensor and avoids global coordination. |
| Two-phase prepare/commit across owners | Can coordinate a bundle under stronger logging and recovery assumptions. A prepared participant may block after coordinator failure or partition. Physical acquisitions cannot be rolled back. | Adds rounds and held resources. Consider only for a scientific requirement for atomic bundles and with an explicit blocking policy. |
| Decentralized negotiation | Can discover complementary plans and exchange counterproposals; by itself it cannot establish execution or cancellation safety. | Adds policy-dependent control traffic and convergence concerns. Layer it above owner authority later, with independently bounded grants and no hold-and-wait by default. |

**Recommendation.** Use a durable, owner-authoritative state machine with fixed local leases, authenticated generation fences, write-ahead execution intent and immutable result seals. Keep transport acknowledgements separate from application dispositions. The first profile trades recovery of ambiguous executions for at-most-once invocation and may discard valid results after local retirement. It adds durable writes and wire metadata, and permanently unavailable owners remain unavailable. In return, coordinator failure across other resources does not create a shared commit lock, and each active posterior has a clear admission rule. [Invariants](PROTOCOL_INVARIANTS.md) · [Evaluation](PROTOCOL_EVALUATION_PLAN.md)
