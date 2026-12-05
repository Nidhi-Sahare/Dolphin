# SwarmMind atomic revocation and evidence acceptance

## Pre-change audit

The starting branch `experiment-lifecycle-owner-signatures` was clean at `3cee1e65211ab3b75989a01d37235e4e530b8483`. The `experiment-lifecycle-atomic-revocation` branch was created at that commit. The pre-change run of `OPENBLAS_NUM_THREADS=1 python -B -m unittest -v` completed 85 tests in 9.944 seconds, with 82 passes and three historical expected failures.

In `experiment_protocol.py`, `Investigator.accept` snapshots the envelope and calls `_binding` before opening `Snapshot.update`. The investigator uses the supplied `SignatureTrust` from `owner_signatures.py` to select a pinned public key and verify the Ed25519 signature. A successful verification can then pause at the pre-commit hook. The later `BEGIN IMMEDIATE` transaction checks the active operation, grant key ID, generation, evidence digest, and duplicate state, then writes the accepted evidence. It does not repeat trust lookup or compare the verified key fingerprint with a stored grant fingerprint. Replacing the trust map after the initial verification can therefore leave a result eligible to commit under the previous policy.

The owner key registry persists the selected private-key identity and blocks a stale signer after rotation. The owner journal supplies the grant, incarnation, and signed result. These are separate from the investigator's in-memory public trust map. Owner restart and durable reservation logic protect their own state. They cannot serialize changes to the investigator's trust policy with its evidence commit. The existing stress audit demonstrated this gap with HMAC verification. The Ed25519 checkpoint retained the same acceptance ordering. [Signature profile](OWNER_SIGNATURES.md) · [Prior concurrency audit](RECOVERY_AND_CONCURRENCY_REPORT.md)

## Local transactional policy

`AtomicInvestigator` in `atomic_revocation.py` is the isolated repair profile. It persists public enrollment, owner-level and key-level revocation, monotonic policy revision, investigator operations and slots, grant fingerprints, and accepted evidence in the same SQLite snapshot. Each change uses `BEGIN IMMEDIATE` and commits on one database connection. The profile has a distinct on-disk identity. Open it through `AtomicInvestigator`. Legacy investigator journals require an explicit migration design, and the legacy opener refuses the new profile.

Trusted local administration enrolls `PublicOwnerKey` records and commits revocation via `revoke_key(owner, key_id)` or `revoke_owner(owner)`. Revocation is permanent for that binding in this profile. An unknown key ID can be tombstoned before it arrives. The same enrolled public material cannot be relabeled to bypass a tombstone. The investigator contains only public keys. Key-rotation publishing and the owner execution journal remain separate responsibilities.

Ticket verification pins the fingerprint of the canonical enrolled public record. Grant verification occurs with access to the same policy snapshot and persists the matching fingerprint along with the grant and execute digest. On result acceptance, the investigator copies the envelope, then resolves current owner and key status, verifies the Ed25519 signature, checks exact operation and recipient, checks active slot and lease binding, and compares the current fingerprint against the recorded grant pin inside its evidence transaction. It checks incarnation, generation, grant and execute digests, and signed evidence identity and provenance. The commit appends one evidence record with the policy revision, grant digest, grant-key fingerprint, result digest and signed envelope. The posterior derives from committed evidence. Unknown, revoked, malformed, and mismatched candidates fail closed.

| SQLite commit order | Outcome |
|---|---|
| Revocation commits first | Reverification reads the revoked entry and rejects the result. A prior verification has no authority to apply evidence. |
| Evidence acceptance commits first | The evidence and policy revision that admitted it persist. Revocation stops later use of the key. It leaves previously committed evidence and the resulting posterior intact. |
| A write rolls back or dies before commit | Its policy or evidence mutation remains absent. A result sent again is checked against the then-current policy and active slot. |
| Concurrent duplicate delivery | Each transaction checks the active policy. Under a trusted key, the first append wins and identical later delivery is a duplicate. After revocation, even an exact replay is rejected and the prior entry remains. |

The local SQLite write lock establishes commit order. Delivery order, preverification time, and wall-clock timestamps do not establish precedence. The optional staging check is followed by full verification inside the definitive transaction. Enrollment of a replacement key keeps an older grant pinned to its original fingerprint. A previously sealed old-key result can still be accepted by its original live slot while that key remains trusted.

## Architecture and availability

An owner registry and an investigator journal can reside in separate stores. Their transactions cannot compose into a single commit. Revocation here means commitment in the investigator's own policy and evidence journal. A remote admin decision takes effect for that investigator once the revocation is authenticated and applied locally by its trusted administrator. This profile contains no revocation broadcast service and offers no simultaneous commit across investigators.

A shared investigator writer lock excludes concurrent administrative writes during verification and acceptance. This makes the guarantee local and adds SQLite contention and snapshot write amplification. No asynchronous policy cache is used. Losing availability of this journal, including a lock timeout, read error, invalid policy, or commit error, stops use of the local trust decision. Required updates raise an error and recovery opens the existing store. The application does not create a replacement or fall back to a stale trust map. If a caller loses its response at the commit boundary, reopen the journal and read the durable outcome. Revocation and replay are idempotent within the intact history.

On investigator restart, pending slots retire and committed evidence and revocations survive. The guarantee assumes an intact SQLite history and a trusted local administrator. Deliberately restoring an earlier investigator backup can remove both policy and evidence and falls outside that guarantee. Safe deployment with restores requires independent policy anchoring or an explicit fail-closed restore procedure. The existing owner-side rollback protection remains unchanged. This change does not establish formal verification, production PKI, sensor authenticity, or hardware-backed key custody.

## Adversarial validation

The preserved Ed25519 baseline accepted a result staged before the verifier trust map was emptied. The new tests distinguish that behavior from the repaired transaction. The recorded run used three seeds (4189, 20387, 73191) across three rounds of six schedules each. Actual SQLite writer attempts were observed from separate connections. All 26 forced acceptance-first orders appended exactly one revision-1 entry. All 15 forced revocation-first orders wrote no evidence. In 13 free races, eight committed evidence first and five committed revocation first. Future free-race winners can differ while still satisfying the same database invariants. Two simultaneous deliveries of one result committed a single entry.

Six real subprocess kills cover application and revocation before commit, after SQL write with a rollback journal present, and after commit. Uncommitted changes disappeared after recovery. A committed revocation survived restart. Already accepted evidence and its provenance survived every cut. The validation file records each schedule, its committed state, the process cuts and any failed schedule traces. It contains no private keys. [Machine-readable results](../../revocation_results/validation.json)

## Reproduction

Run from the repository root on Linux. Use a fresh output filename.

```sh
python -m pip install -r requirements-owner-signatures.txt
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v test_atomic_revocation
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
OPENBLAS_NUM_THREADS=1 python -B revocation_validation.py --output /tmp/swarmmind-revocation-new.json
```

### Recorded suite results

| Run | Tests | Passed | Historical expected failures | Unexpected failures |
|---|---:|---:|---:|---:|
| Owner-signature baseline | 85 | 82 | 3 | 0 |
| Atomic profile and preserved suites | 95 | 92 | 3 | 0 |

The final full run used the same unittest command and took 14.370 seconds. The three historical expected failures cover stale reservation reopening, late results after cancellation, and a lost cancellation retaining a lock. The durability and owner-signature tests passed. The recovery bundle contains tracked Git history and source. Protected key material and deployed investigator journals are separate.
