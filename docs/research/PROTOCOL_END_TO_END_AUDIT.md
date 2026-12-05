# SwarmMind independent end-to-end protocol audit

**Starting checkpoint** 52af9bd5a7836933f0d245710acb250c14245f4b on experiment-lifecycle-atomic-revocation. The starting tree was clean. The audit branch is experiment-lifecycle-end-to-end-audit.

The subjects are the historical runner and an explicit composition of SignatureOwner, DurableOwner, ExecutionAuthority, and AtomicInvestigator. The harness carries selected messages through the actual Transport with an audit-only adapter. The bridge runner has no production wiring to those repaired roles. All evidence below comes from source inspection and fresh probes. Trace keys refer to the [recorded machine results](../../protocol_end_to_end_results/validation.json).

## Findings

1. **Joint restore defeated durable deduplication.** A valid owner-only restore latched quarantine and blocked the existing worker. Restoring the owner and execution authority together allowed two invocations of one operation. Another joint restore took incarnation and generation from 4/3 to 2/0 without quarantine. The authority must survive independently. [Witness and claim](../../experiment_durability.py#L77) · traces stores.owner_restore, stores.both_restore, counters
2. **Investigator rollback reversed a committed revocation.** Replacing the database with an earlier pending, trusted snapshot let the still-running investigator accept the old signed result. A normal restart with intact state retained revocation and retired pending work. Startup on an old snapshot retires that image's pending work, while no independent policy history detects the erased revocation. [Investigator startup](../../atomic_revocation.py#L40) · traces stores.investigator_restore, crashes.revoke_committed
3. **Key-registry rollback restored an older signing selection.** A new owner incarnation issued a fresh grant under the older key after its registry was restored. The investigator accepted because the key was still explicitly trusted. Ordinary rotation kept the older grant pinned. [Key selection](../../owner_signatures.py#L318) · traces registry, identity
4. **Transport confirmation can diverge from application outcome.** A completed callback with application response FORBIDDEN received an ACK. Dropping all owner ACKs returned false even though the owner executed and sealed once. Under a cap, the result incurred two retry-loop iterations and zero on-wire retransmissions, leaving the investigator with no evidence. The historical retry metric counts those blocked iterations. [Transport](../../transport.py#L18) · [Historical metric](../../local_diagnosis.py#L82) · trace transport
5. **All three historical defects still reproduce.** On intact journals the composed profile prevented stale reopening and late application to retired slots. Release after a lost cancellation depends on owner clock progress and a subsequent owner action. A stalled clock kept returning BUSY. In-flight uncertainty requires independent device quiescence. [Historical handler](../../local_diagnosis.py#L20) · [Lease refresh](../../experiment_protocol.py#L203) · traces historical, repaired, contention, crashes.device_started

## Execution and persistence path

| Stage | Authority and transaction | Failure and observation |
|---|---|---|
| Owner identity | Local administrator provisions key files and public registry. The owner validates active private material against the registry, and serialized key selection controls signing. [Key store](../../owner_signatures.py#L193) | Missing or inconsistent key material fails closed. A valid older registry can reinstate old selection. Trace registry. |
| Owner initialization and restart | SQLite validation checks layout and scope. The owner validates journal history, increments incarnation, closes open tickets/grants and recovers unresolved intent as uncertain before accepting requests. [Open checks](../../experiment_durability.py#L35) · [Boot](../../experiment_durability.py#L266) | Missing or inconsistent state blocks boot. Matching-witness corruption failed semantic generation validation. Traces stores, crashes. |
| Witness and rollback | The owner SQLite writer checks its prior state against the independent execution authority. The authority commits the proposed witness before the owner commits. Quarantine is persisted in the authority. [Witnessed write](../../experiment_durability.py#L131) | Owner-only restore and interrupted cross-store commits latch history quarantine. Joint restore defeated it. Traces stores, crashes.intent_sql, crashes.witness_ahead. |
| Investigator opens an operation | The local writer increments sequence, binds a slot and retires superseded waits. [Begin](../../experiment_protocol.py#L420) | Retired slots remained closed in seeded traces. |
| Ticket issuance | The owner checks the supplied routing principal, resource and permit. It signs and persists the operation-and-boot ticket under the owner writer. [Routing](../../experiment_protocol.py#L233) · [Ticket](../../experiment_protocol.py#L270) | Wrong sender or denied capability returns FORBIDDEN. Terminal tickets cannot issue a new grant. Traces identity and schedules. |
| Reservation and grant issuance | Investigator validates the ticket and pins the enrolled public fingerprint in its SQLite transaction. Owner checks the exact ticket, lease, device availability and resource contention, then signs and commits its grant, live operation and incremented generation. [Reserve](../../atomic_revocation.py#L153) · [Owner grant](../../experiment_protocol.py#L286) | A competing investigator gets BUSY. Stale reserve could not displace newer work. Traces contention and repaired. |
| Grant verification | The investigator writer verifies signature, ticket digest, boot, lease and ticket fingerprint. It commits the grant, fingerprint and execute digest as AWAIT_RESULT. [Grant](../../atomic_revocation.py#L167) | A retired slot refuses replay. Authentic wrong boot/generation and replacement-key results fail provenance. Traces schedules and identity. |
| Execute intent and actuation | The owner commits INTENT, then rechecks lease and authorization under a new owner writer held across the device call. The adapter commits the authority claim before dispatch. [Execute](../../experiment_protocol.py#L330) · [Claim](../../experiment_durability.py#L115) | An unsealed intent recovers as uncertain. No replay invoked again in intact-history cases. Process cuts distinguish zero/one claims and starts. Traces crashes and schedules. |
| Seal and signing | The owner verifies completion, signs result identity and provenance, commits SEALED and clears the live operation. [Seal](../../experiment_protocol.py#L379) · [Signer](../../owner_signatures.py#L353) | Commit replays the original result. A witness-ahead crash latches quarantine. Traces identity and crashes. |
| Delivery, retries and duplicates | Transport serializes and charges attempts, invokes a callback, records a message ID in RAM and then emits the ACK. Application idempotence is separate and durable within the tested profile. [Transport](../../transport.py#L7) | Callback completion and application outcome differ. Cap-blocked delivery has no evidence effect even when the owner executed. Traces transport and duplicates. |
| Evidence verification and revocation | The investigator writer reads its current policy, verifies Ed25519, compares the enrolled fingerprint to the grant pin, and checks slot, operation, incarnation, generation and digests. Revocation writes the same journal. [Trust](../../atomic_revocation.py#L134) · [Accept](../../atomic_revocation.py#L189) | The local result can be barred while an already authorized remote operation still executes. Traces identity, races and duplicates. |
| Evidence acceptance | One BEGIN IMMEDIATE transaction commits the accepted entry, policy revision and disposition. The posterior reads committed evidence. [Writer](../../experiment_protocol.py#L58) · [Append](../../atomic_revocation.py#L223) | Concurrent writers serialized and duplicate receipts appended once. Investigator backup restore defeats the historical policy. Traces races, duplicates and stores.investigator_restore. |
| Cancellation and retirement | Local retirement commits independently. Owner cancel requires the exact grant or ticket and changes only that operation. The owner writer serializes cancellation against execution. [Retire](../../experiment_protocol.py#L501) · [Cancel](../../experiment_protocol.py#L315) | Cancellation may lose to a sealed result. A retired investigator rejected it. Unused grants released before execution, or at expiry with clock progress. Traces cancellation, contention and repaired. |
| Restart and uncertainty | Owner incarnation changes with intact history and preserves durable seals. Investigator retires pending slots and preserves committed revocations/evidence. An uncertain device holds its resource until trusted quiescence. [Owner boot](../../experiment_durability.py#L295) · [Investigator boot](../../atomic_revocation.py#L40) · [Reconcile](../../experiment_protocol.py#L220) | In the killed-device case, pending work stayed blocked until the device trace recorded quiescence. New work could then obtain a grant. The original operation remained uncertain. Traces crashes.device_started and crashes.revoke_committed. |

## Threat model and trust boundaries

```mermaid
flowchart LR
    admin[Trusted local enrollment and revocation]
    inv[Investigator]
    invdb[(Policy, grants, and evidence journal)]
    scheduler[Audit scheduler and dispatch adapter]
    owner[Signed owner]
    keys[(Owner private key registry)]
    ownerdb[(Owner journal)]
    authority[(Independent witness and claim journal)]
    device[Exclusive simulated actuator path]
    admin --> invdb
    inv --> invdb
    inv <-->|Requests and signed replies| scheduler
    scheduler <-->|Trusted routing identity| owner
    owner --> keys
    owner --> ownerdb
    owner --> authority
    authority --> device
```

The tested roles decide from their own journals and the messages they receive. Each resource has a local authoritative owner. The harness is a trusted coordinator for provisioning, scenario construction, delivery, and time. The historical bridge runner initializes peers and sensor callbacks in one process. Authenticated ingress, OS-level separation, independent deployment failure domains, and exclusive hardware control were not demonstrated. The audit assumes trusted local enrollment and key custody, trustworthy device state, and intact journals except in explicit fault probes. Signatures establish attribution of protocol claims. Physical sensor authenticity and truth require separate evidence.

## Guarantee register

**VERIFIED** denotes an independently observed property within the stated boundary. **PARTIALLY VERIFIED** denotes a verified narrower case with additional conditions or missing coverage. **FAILED** denotes a reproduced counterexample to the broad claim. **NOT VERIFIED** denotes inadequate direct evidence.

| Claim | Status | Source and independent evidence | Limitation |
|---|---|---|---|
| Durability: startup rejects inconsistent state | VERIFIED | [History validation](../../experiment_durability.py#L177), stores.corrupt_schema and stores.corrupt_state_matching_witness | Tested schema and semantic generation faults. Other corrupt layouts were not exhaustively enumerated. |
| Durability: generation and incarnation never regress silently | FAILED | [Monotonic witness](../../experiment_durability.py#L107), counters | Continuous authority history enforces increases. A matched older pair reuses earlier counters. |
| Durability: restart keeps consumed work closed | PARTIALLY VERIFIED | [Claims](../../experiment_durability.py#L115), crashes and stores.both_restore | Holds if claim history survived. Coordinated restore erases consumption. |
| Durability: backup restore cannot duplicate invocation | FAILED | [Guard](../../experiment_durability.py#L158), stores.owner_restore and stores.both_restore | Owner-only restore blocked. Restoring both journals duplicated one invocation. |
| Durability: quarantine is enforced | VERIFIED | [Witness quarantine](../../experiment_durability.py#L77) · [Device availability](../../experiment_protocol.py#L228), stores.owner_restore and crashes.device_started | Applies to guarded entry points and a trusted device-state signal. |
| Identity: verifier receives no private material | VERIFIED | [Public verifier](../../owner_signatures.py#L134), identity.public_separate | Public-role API only. Shared OS-account or process access is outside this boundary. |
| Identity: each owner has a distinct signing identity | PARTIALLY VERIFIED | [Key provision](../../owner_signatures.py#L204), identity.public_different | Distinct fixture material observed. Deployment-wide identity issuance/custody unverified. |
| Identity: signatures cover security-relevant application fields | VERIFIED | [Signing](../../owner_signatures.py#L353), identity.tamper_verdicts | Result envelope scope. Request/status routing does not use the same authentication. |
| Identity: serialization deterministic and unambiguous | PARTIALLY VERIFIED | [Canonical JSON](../../owner_signatures.py#L43), identity.accepted_reordered | Reordering verified for decoded objects. Cross-language and arbitrary ingress parsing untested. |
| Identity: operation, identity, generation, incarnation, grant, evidence and payload substitution fail | VERIFIED | [Verification](../../owner_signatures.py#L173) · [Grant context](../../experiment_protocol.py#L554), identity.tamper_verdicts | Finite tests include genuine signatures with wrong boot or generation. |
| Identity: rotation preserves existing grant pins | VERIFIED | [Fingerprint match](../../atomic_revocation.py#L205), identity.tamper_verdicts.trusted_replacement_key | Current trusted enrollment cannot replace the earlier grant pin. |
| Identity: prior signing selection cannot silently reactivate | FAILED | [Registry selection](../../owner_signatures.py#L318), registry | Earlier selection worked in a higher incarnation while its key remained trusted. |
| Revocation: current trust checked at evidence commit | VERIFIED | [Acceptance writer](../../atomic_revocation.py#L198), races | One intact local policy and evidence history. |
| Revocation: real transaction order governs acceptance | VERIFIED | [SQLite writer](../../experiment_protocol.py#L58), races and crashes | Observed independent SQLite connections and committed rows. No cross-investigator ordering. |
| Revocation: evidence immutable | PARTIALLY VERIFIED | [Evidence append](../../atomic_revocation.py#L223), races, duplicates and crashes | Logical immutability through tested API. Storage replacement remains possible. |
| Revocation: policy updates preserve prior evidence | VERIFIED | [Revocation write](../../atomic_revocation.py#L104), races and duplicates | Continuous local journal. |
| Revocation: duplicates apply once | VERIFIED | [Deduplication](../../atomic_revocation.py#L209), duplicates and schedules | Local evidence/operation identity and intact history. |
| Revocation: commitment survives restore of an older backup | FAILED | [Policy journal](../../atomic_revocation.py#L40), stores.investigator_restore | Intact restart holds. Earlier valid image restored trust. |
| Lifecycle: stale grants and reservations leave retired work closed | VERIFIED | [Owner terminal handling](../../experiment_protocol.py#L286), contention and schedules | Intact histories and trusted routing. |
| Lifecycle: late result cannot update a retired investigator | VERIFIED | [Active state check](../../atomic_revocation.py#L202), cancellation and repaired | Retired committed slot within an intact journal. |
| Lifecycle: cancellation safely releases resources | PARTIALLY VERIFIED | [Cancel](../../experiment_protocol.py#L315), contention, cancellation and crashes.device_started | Cannot undo a synchronous actuation already admitted. Device clearance depends on the adapter. |
| Lifecycle: lost cancel cannot permanently block new work | PARTIALLY VERIFIED | [Refresh](../../experiment_protocol.py#L203), repaired | Requires advancing time, subsequent owner action, and eligible device. Stalled clock held reservation. |
| Lifecycle: crash recovery correct at every transition | PARTIALLY VERIFIED | [Intent and seal](../../experiment_protocol.py#L330), crashes | Eleven cuts. Key fsync/bootstrap fault coverage and power-loss behavior remain unverified. |
| Transport: ACK denotes application outcome | FAILED | [Callback and ACK](../../transport.py#L24), transport | Callback completion can accompany application denial. ACK loss can accompany execution. |
| Transport: retries bounded and correctly accounted | PARTIALLY VERIFIED | [Attempt loop](../../transport.py#L21) · [Runner count](../../local_diagnosis.py#L82), transport | Bounded attempts observed. Retry metric includes blocked iterations. |
| Transport: duplicate deliveries idempotent | PARTIALLY VERIFIED | [Seen IDs](../../transport.py#L24), transport and duplicates | RAM dedupes an ID within one instance. Fresh IDs rely on durable application state. |
| Transport: out-of-context messages cannot apply | PARTIALLY VERIFIED | [Routing](../../experiment_protocol.py#L233) · [Acceptance](../../atomic_revocation.py#L189), transport and identity | Application caught tested cases. Transport itself trusts callback routing and carries arbitrary payloads. |
| Transport: bandwidth/failure accurately reflected in execution and evidence | PARTIALLY VERIFIED | [Byte charging](../../transport.py#L11), transport | Accurate observed charged bytes. Missing result can coexist with an execution. Production integration accounting untested. |
| Decentralization: roles have no hidden shared mutable decision state | PARTIALLY VERIFIED | [Owner store](../../experiment_durability.py#L266) · [Investigator store](../../atomic_revocation.py#L40), contention | Separate journals in composed profile. Harness and historical runner retain centralized simulation setup and shared process. |
| Decentralization: authority enforced at actual boundary | PARTIALLY VERIFIED | [Guarded claim](../../experiment_durability.py#L115), crashes and transport | Guarded adapter path enforced. Compromise resistance and hardware exclusivity remain unverified. |
| Decentralization: investigator cannot invoke another owner's work without authorization | PARTIALLY VERIFIED | [Sender and permits](../../experiment_protocol.py#L233), identity and transport | Caller identity is a trusted adapter input. Local evidence revocation cannot retroactively cancel remote grants. |
| Decentralization: production ingress and actuator isolation | NOT VERIFIED | [Trusted routing](../../experiment_protocol.py#L233) · [Actuator wrapper](../../experiment_durability.py#L149) | No production deployment or hardware-controlled evidence in scope. |

## The three historical failures

| Failure | Legacy observation | Combined observation |
|---|---|---|
| Stale reservation reopened | Agent reserve–cancel–reserve reinstated the same lock. [Legacy reserve](../../local_diagnosis.py#L20) | Stale reserve and execute returned CANCELLED with zero old invocations. Newer generation ran once. Trace contention. |
| Late result accepted after cancellation | Owner reservation was already cleared. Replay moved posterior from [0.5, 0.5] to about [0.378, 0.622]. [Legacy result](../../local_diagnosis.py#L33) | Retired investigator returned INACTIVE and kept zero evidence, even when owner sealed first. Trace cancellation. |
| Lost cancellation retained a lock | Repeated new-token requests failed with clock still zero. Historical loop does not advance it. [Legacy loop](../../local_diagnosis.py#L56) | Stalled clock still held the grant. Advancing to expiry released it on the next request. Uncertain hardware follows separate reconciliation. Traces repaired and crashes.device_started. |

The legacy defects remain genuine behavior. The audit changed no production code or runner integration.

## Reproduction

Run from the repository root on Linux with the existing dependencies, including the pinned owner-signature dependency. Use a new output path.

```sh
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v test_protocol_end_to_end_audit
OPENBLAS_NUM_THREADS=1 python -B protocol_end_to_end_audit.py --output /tmp/swarmmind-e2e-audit-new.json
```

The harness records 36 permuted twelve-action schedules using seeds 317, 5449, and 83917, 12 thread races with separate SQLite writers, and 11 real SIGKILL cuts. It checks committed rows through independent SQLite reads and records rollback-journal recovery. Random fixture keys and free-race scheduling can change digests and winning order. The expected invariants and deliberate counterexamples are reproducible. This is bounded simulator evidence, with no formal verification or hardware/sensor safety claim.

### Recorded test counts

| Run | Tests | Passed | Historical expected failures | Unexpected failures |
|---|---:|---:|---:|---:|
| Fresh archive of starting checkpoint | 95 | 92 | 3 | 0 |
| Audit branch full suite | 102 | 99 | 3 | 0 |

The commands above reproduced the genuine legacy failures separately from the seven new passing audit tests. The standalone validation file contains no unexpected harness failures and records the counterexamples under named trace keys. A passing characterization test means it reproduced the stated behavior. It does not turn a counterexample into a verified guarantee.

**Integration assessment.** The bounded composed profile preserves local revocation ordering, stale-message fences and guarded execution when its histories remain intact. General integration remains unverified. Recovery across backups needs independent claim continuity, an investigator trust restore policy and a key-registry restore policy. Any production adapter needs explicit application dispositions, separate accounting for blocked sends versus retransmissions, authenticated routing and a progressing owner clock. No production changes were made as part of this assessment.
