# Experiment lifecycle design review

Reviewed `PROTOCOL_DESIGN.md`, `FAILURE_MODEL.md`, `PROTOCOL_INVARIANTS.md`, and `PROTOCOL_EVALUATION_PLAN.md` at `5d38e6cf88c0e4328d59d9927b7f73d3c4945bde`. This addendum takes precedence for the conservative prototype. It leaves the historical protocol, audit failures and raw results intact.

## 1. Owner restart and lease recovery

A lease deadline is meaningful only in its issuing boot's clock domain. Restart must durably advance the incarnation and invalidate/reclassify open records in the same transaction, before the owner is reachable. Keep generation high-water marks and all closed operation/ticket records. An old ticket never creates a grant in the new boot, even if its deadline appears to be in the future. A grant without intent becomes `ABORTED` with `NEVER_STARTED`. It may have expired during downtime, but recovery records a boot abort because it has no trustworthy cross-boot elapsed time. New grants use a higher generation and their own clock.

Durable grant state and physical state have independent authority. A database with no open grant cannot establish quiescence. Block admission if the trusted local device cannot confirm idleness, including when the log shows no dispatch. Keep a durable quarantine until explicit local reconciliation confirms quiescence. Clearing this barrier allows a separately authorized acquisition; it never reopens E or proves a prior ambiguous action did not occur. The prototype uses a local device stub for this oracle. Storage rollback and independently active device controllers remain outside the model.

## 2. Execution intent and crash windows

| Window | Durable evidence on recovery | Retry and reuse |
|---|---|---|
| Before intent commits | Grant only | A same-boot retransmission may create the first intent if the grant is live. After reboot the grant aborts; a fresh operation requires a fresh grant. |
| Intent committed, invocation not yet observable | Intent only | Indistinguishable from a lost response after dispatch. Mark `UNCERTAIN` and quarantine, even if the test harness knows there was no invocation. |
| During invocation | Intent only | No redispatch. Quarantine until the device proves no pending work. |
| Device completed, result persistence did not commit | Intent only | No redispatch or reconstruction of a seal from volatile output. Reconcile quiescence separately. |
| Seal and result committed, transmission absent | Canonical sealed reply | Replay the stored envelope byte-for-byte, with its original boot, generation and key ID. No actuator call. |

The persisted intent is a prohibition against automatic retry after ambiguous work, rather than proof that the device started. Reserve/execute/cancel use separate application outcomes from delivery events. A worker rechecks the boot, generation, authorization and lease immediately before dispatch. The reference implementation serializes the local synchronous actuator call against owner commands and restart. Deployment with asynchronous/remote actuation needs an independently enforced device fence and a safe handoff. Issuing a fresh operation ID is not a retry strategy for ambiguous work.

## 3. Atomic result acceptance

Verify the authenticated envelope, then inside the investigator's write transaction re-read the live slot, local deadline, exact operation and grant/fence, and evidence deduplication state. Append evidence and change the slot together. Compute the illustrative posterior from the committed log. Cancellation and slot replacement use the same write boundary. A handler that observed an active slot before cancellation gets no authority from that read. Whichever transaction commits first decides retirement versus acceptance; if acceptance wins, later cancellation cannot undo it.

A valid seal from an old owner boot may remain eligible for its original waiting slot. A result for an earlier operation in a replaced slot cannot apply, even if authenticated. Deduplication uses the sealed result hash for an operation and a distinct canonical content digest for the underlying source-scoped measurement. Across two operation IDs, identical content for the same measurement contributes once in a diagnostic run; conflicting content is rejected. The result carries the original grant and execute digests so validation can bind it to the exact operation and execution request.

## 4. Authentication and evidence

The prototype uses canonical JSON and HMAC-SHA-256 with trusted, simulator-local key configuration. Bind the version, message kind, owner, recipient, key ID and full body. Pin the grant's key ID and boot in each investigator slot. An owner restart can introduce a new key ID for new work, while an explicitly retained historical verification key can still authenticate old sealed results. Removing an old key makes the associated envelopes unverifiable for pending acceptance; it does not rewrite already committed evidence. Provisioning, compromise response and third-party verification are outside this shared-secret model. A verifier entrusted with the same secret can also generate tags. Owner authentication attests to the reported protocol event and its binding, not to sensor identity at the hardware boundary, calibration, independence, or physical truth. Replayed authenticated packets still face state and evidence checks.

## Prototype transitions and scope

The isolated `experiment_protocol.py` module uses one SQLite database per role, `BEGIN IMMEDIATE` for state mutation, and `synchronous=FULL`. A new database requires explicit provisioning. Recovery opens an existing database and does not recreate a missing journal. Each committed mutation stores a full canonical JSON snapshot. The queue serializes application messages and lets the harness choose the next delivery or drop a packet. Requests rely on a trusted dispatcher for sender identity. Owner tickets, grants, and results are authenticated; status codes are simulator replies and the investigator does not use them as signed cancellation or no-start proofs.

| Owner transition | Condition or durable effect |
|---|---|
| Unseen → `TICKET` | Bind one ticket to E and issuing boot. Exact replay returns the original ticket; it never renews it. |
| `TICKET` → `GRANTED` | Authenticated requester, allowed operation, exact live ticket, idle resource. Increment the durable generation, record the fixed deadline, and install the live reservation. |
| `TICKET` → `CANCELLED` / `EXPIRED` / `ABORTED` | Matching pre-grant cancel, ticket deadline, or owner restart. |
| `GRANTED` → `INTENT` | Exact grant and authorization. Persist execution request digest before any device invocation. |
| `GRANTED` → `CANCELLED` / `EXPIRED` / `ABORTED` | Exact cancel, deadline, restart, clock fault, or resource admission failure. There is no execution intent. |
| `INTENT` → `SEALED` | Same-boot dispatch and observed completion while live. Persist the authenticated result and release the reservation together. |
| `INTENT` → `UNCERTAIN` | Restart, cancel, expiry, clock fault, device error, authorization loss or inability to seal. Release the lease and retain an independent resource quarantine. |
| Terminal → same terminal | Return the recorded disposition or canonical result. Reconciliation can clear resource quarantine after certified quiescence. It cannot reopen an operation. |

The investigator moves `AWAIT_GRANT → AWAIT_RESULT` after recording the authenticated grant and execution request digest. Either pending phase can become `RETIRED` on local cancellation, observed deadline, supersession or restart. Only `AWAIT_RESULT` can become `ACCEPTED` or `DUPLICATE_EVIDENCE`. Acceptance records evidence and slot disposition in one transaction. The binary demonstration posterior derives solely from the log and has no connection to diagnostic policy or accuracy tuning. Contradictory evidence is rejected without a posterior effect.

### Amendments to carry into a later implementation

- **Protocol design.** Treat `UNCERTAIN` as a terminal operation disposition distinct from the resource quarantine. Bind the result key ID, historical boot, grant hash, execute hash, and measurement-content hash. Use the atomic local slot transition as the acceptance boundary.
- **Failure model.** Describe closed boots as aborts rather than elapsed-time conclusions. Distinguish authoritative device quiescence from absence of durable intent. Restrict the prototype's synchronous dispatcher and HMAC trust model to simulation.
- **Invariants.** Define the no-repeat claim per operation and controlled invocation boundary. Quarantine clearance never certifies that a prior operation did not start. An accepted envelope authenticates the owner's assertion and integrity of the recorded evidence, not the truth of the value.
- **Evaluation plan.** Add distinct injection points before intent, after intent, during the device call, after completion, immediately before seal commit, and after seal commit. Exercise both sides of the investigator transaction. Separate scope-tested invariants from deployment and statistical claims.

### What was exercised

The prototype suite covers six owner crash injection points and two investigator commit boundaries, old-ticket and old-reservation replay across clock reset, physical/log disagreement and reconciliation, exact lease and acceptance boundaries, two competing investigators, requester authorization, wrong generations, HMAC tampering and key rotation. It reproduces all three historical audit faults as passing regressions and enumerates the unique delivery orders of one cancellation and two duplicate executions. The cancellation race test performs a read showing an active slot, then retires it before the result handler enters its write transaction. The latter refuses the result.

| Design invariant | Prototype evidence and limit |
|---|---|
| S1, S4 | Terminal replay stays closed and an older cancel leaves the newer grant in place in tested schedules. Requires durable state and a single authoritative database. |
| S2 | Retired, expired-local, replaced and wrong-generation results did not apply. A correctly sealed old-boot result can apply to its original still-active slot. |
| S3, S5 | Duplicate delivery and restart never repeated the simulated actuator call. Wrong requesters and revoked permissions were denied. Physical execution assumes a controlled driver without hidden retries and device-level exclusivity beyond this simulation. |
| S6 | Accepted evidence retains authenticated operation and measurement provenance and a linked grant and execution request. Replays and duplicate measurements had one posterior effect. Authentic hardware identity, calibration and external artifact retention were outside the tests. |
| S7 | Crash before durable intent can certify never started after boot abort. Every unsealed committed intent remains possibly started, including after quarantine is cleared. |
| L1–L3 | Exact-deadline expiry released an idle reservation on the next dispatch. Local retirement needed no reply. There are no background timers or guarantee of completion under stalled clocks, permanent loss, or indefinite device quarantine. |

These are bounded tests of a conservative reference profile. The prototype does not establish formal verification, crash-consistent behavior on every storage stack, physical sensing safety, key custody, owner failover, or guaranteed delivery. Rollback or independent actuator controllers can invalidate the assumptions. The simulator uses injected exceptions and database reopening rather than OS kills, power loss or a real device. Quarantine reconciliation and historical key retention are explicit trusted inputs. Full negotiated discovery, signed status receipts, network framing and a production authorization or key-rotation service remain outside the prototype. Simulator ticks are sampled at dispatch/seal/accept decisions; this is not a real-time guarantee about storage flush or actuator latency.

## Measured overhead

On the reference fixture, a successful experiment used six application messages. This includes the ticket request and reply. It omits transport headers, transport ACKs, dropped frames, retransmissions and cancellation. The normal path changes four owner snapshots (ticket, grant, intent, seal) and four investigator snapshots (begin, store ticket, record grant and execute digest, append evidence). SQLite may perform several physical writes per commit. The prototype rewrites its full snapshot and retains terminal state indefinitely, so write amplification and storage growth are expected.

| Fixture | Application bytes | Owner database bytes | Investigator database bytes | Owner / investigator JSON bytes |
|---|---:|---:|---:|---:|
| One accepted experiment | 3,836 | 8,192 | 8,192 | 2,284 / 2,950 |
| 32 accepted experiments | 123,204 | 139,264 | 184,320 | 69,294 / 91,015 |

First exchange by kind, combining the ticket request and reply under `ticket`: 753 ticket bytes, 775 reserve, 608 grant, 872 execute and 828 result. These are canonical JSON application bytes for the test fixture, not a matched comparison to the historical wire format. Database sizes include SQLite page allocation after normal exchange completion, not transient rollback-journal traffic.

```sh
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
python -B - <<'PY'
from tempfile import TemporaryDirectory
from test_experiment_protocol import Fixture
from experiment_protocol import wire

with TemporaryDirectory() as path:
    fixture = Fixture(path)
    for index in range(32):
        op, _, _, request = fixture.ready(f'slot-{index}')
        assert fixture.investigator.accept(op, fixture.send_owner(request)) == 'ACCEPTED'
        if index in (0, 31):
            print(index + 1, fixture.queue.bytes_by_kind)
            print(fixture.owner_db.stat().st_size, fixture.investigator_db.stat().st_size)
            print(len(wire(fixture.owner.store.read())), len(wire(fixture.investigator.store.read())))
PY
```
