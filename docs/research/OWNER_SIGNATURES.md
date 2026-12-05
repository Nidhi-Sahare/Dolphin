# SwarmMind owner signatures

## Pre-change audit

Starting point `2142bc40658cd71f7165bf7feb5cbcdba9402467` on `experiment-lifecycle-durability`, with a clean working tree. The new branch is `experiment-lifecycle-owner-signatures`. The pre-change command `OPENBLAS_NUM_THREADS=1 python -B -m unittest -v` finished with 76 tests, 73 passes, and three historical expected failures (11.136 seconds).

The original `Credential.sign` computes HMAC-SHA-256 over canonical JSON. Owners call it for ticket, grant, and result envelopes. A result is constructed after owner-side execution, then sealed in the owner journal. `Trust` maps a claimed owner and key ID to the same symmetric secret held by its signer and uses it to verify tags. The investigator checks the envelope, then uses the reservation, execution digest, active slot, and evidence identity to decide whether to update its posterior. The durability profile receives the same credential interface and inherits the message paths.

Any baseline verifier holding the shared secret can create a matching owner tag. The audit demonstrated acceptance of one such fixture result with zero owner device starts. Routing trusts the simulator-supplied sender for requests. Verifier provisioning and private-key custody are separate trust inputs. Owner grants and evidence checks constrain replay and slot binding independently of the authenticator. See the [prior authentication review](AUTHENTICATION_REVIEW.md).

## Signed profile

`owner_signatures.py` adds an opt-in `SignatureOwner` over the existing `DurableOwner`. The investigator uses its existing constructor and result-acceptance path with a `SignatureTrust` verifier. Use a fresh isolated profile for evaluation. Existing HMAC evidence retains its original format and trust semantics.

Tickets, grants, and results use Ed25519 from the maintained Python `cryptography` library. Signing tickets and grants retains the existing investigator rule that a result must use the key pinned by its grant. The signed v2 envelope contains version, algorithm, kind, principal, key ID, recipient, and full body. Result bodies include the operation ID, immutable experiment operation (including the resource, slot, specification, capability, model, schema, and units), owner incarnation, reservation generation, grant and execute digests, owner-local dispatch/completion ticks, measurement ID and value, and measurement digest. The added evidence ID identifies an acquisition by owner, resource, and measurement ID. The existing investigator still checks the exact pending grant, generation, incarnation, slot, local deadline, and deduplication state.

Signer and verifier use the same sorted, compact UTF-8 JSON encoding over a restricted value domain. Object keys are strings. Values can be objects, lists, strings, integers, booleans, or null. Floating-point values and invalid Unicode are rejected. The standalone JSON decoder used for key exchange rejects duplicate members. The verifier requires the exact v2 envelope and body field sets and a canonical lowercase hexadecimal signature. Changing field order leaves the canonical bytes unchanged. The verifier works on the decoded application object and does not replace the transport's parser or packet format. HMAC envelopes fail the signed profile's version and schema checks.

## Key lifecycle

1. Explicitly provision a new owner-only directory with `OwnerKeyStore.provision(path, owner, key_id)`. The library generates Ed25519 key material. Owner directories use mode 0700 and private key files use mode 0600. Keep the key directory outside tracked source trees and back it up under the owner's custody.
2. Export only `keys.public_key().export()` to the investigator. Authenticate the out-of-band owner-to-key binding before supplying `SignatureTrust(PublicOwnerKey.from_record(record))`. Granting trust is an administrative choice. The public record contains the algorithm, owner, key ID, and public bytes. The trust object does not receive a private key file or a signing credential. Unknown bindings are rejected.
3. Start an owner with the registered key. Restart loads the existing private file, verifies that its derived public key matches the registry, and advances the existing durable owner incarnation. With intact durability state, the original sealed envelope remains byte-for-byte replayable without invoking the device again.
4. For routine rotation, call `keys.rotate(new_key_id)` using an unused ID, distribute the new public record, restart the owner, and retain the old public key only if historical evidence remains trusted. Selection and signing serialize on the owner directory lock. A worker pinned to the old selection cannot make a new signature after rotation commits. A signature produced before rotation remains attributable to the old key. Restart opens a new incarnation. Changing the enrolled key cannot override a key pinned by an existing grant.
5. If the active key is missing, malformed, mismatched, or unsafe to read, the owner raises `KeyUnavailable`. Opening an owner or attempting routine rotation does not generate replacement material after loss. Keep the owner offline, restore the exact private file from protected backup with mode 0600, confirm its public fingerprint against a trusted copy, then reopen. If the original key is unrecoverable, keep the owner offline pending an explicitly authorized identity replacement and updated public enrollment. The profile has no automatic replacement after loss. An interrupted provisioning or rotation may leave an unpublished key file. The exclusive create rule refuses to overwrite it, so an administrator must inspect it before retrying.

Preflight blocks new requests when the selected key is unavailable. If loss occurs after a device call has already been admitted but before a signature can be produced, the operation remains unsealed and consumed. The existing durability profile recovers it as uncertain and suppresses another invocation.

## Threat model

| Covered by this profile | Assumptions and limits |
|---|---|
| A verifier with public material can check owner signatures. Another owner, a public-only verifier, and a sender using a legacy HMAC key cannot produce a signature that verifies under the pinned Ed25519 key. | Trusted public enrollment and exclusive private-key custody are required. Private seeds are local files protected by OS permissions and the owner directory. There is no hardware-backed storage. Code sharing the owner's OS account or process may be able to reach those files. |
| Canonical signatures bind the protocol claim to experiment, owner, recipient, grant, and evidence. The existing investigator checks active state and replay separately. | A signature establishes that the private-key holder signed a claim. Sensor origin, calibration, independence, and physical truth require separate evidence. A malicious owner with its key can sign false assertions. |
| Old sealed results can be verified using a deliberately retained historical key. | Rotation is separate from revocation. The trust set is supplied by the caller, and the historical precheck and evidence-commit boundary is unchanged. Atomic revocation, protected key custody, production PKI, and rollback protection for the separate key registry are outside this change. |

## Reproduction

Run from the repository root on Linux. The recorded runtime used Python 3.12.14 and `cryptography` 50.0.0. Choose a new output path for each run.

```sh
python -m pip install -r requirements-owner-signatures.txt
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v test_owner_signatures
OPENBLAS_NUM_THREADS=1 python -B -m unittest -v
OPENBLAS_NUM_THREADS=1 python -B owner_signature_validation.py --output /tmp/swarmmind-owner-signatures-new.json
```

The independent-process verification and owner restart checks, binding/tampering outcomes, rotation, and loss traces appear in the machine-readable file. No private-key data is recorded there. [Validation traces](../../owner_signature_results/validation.json)

### Recorded suite results

| Checkpoint | Tests | Passed | Historical expected failures | Unexpected failures |
|---|---:|---:|---:|---:|
| Durability baseline | 76 | 73 | 3 | 0 |
| Signed profile with preserved suites | 85 | 82 | 3 | 0 |

Both full runs used `OPENBLAS_NUM_THREADS=1 python -B -m unittest -v`. The nine added tests include 16 negative envelope cases in the machine-readable probe. The signed-profile run took 9.735 seconds. The same three historical tests marked expected failure cover delayed reservation reopening, late result application after cancellation, and a lost cancellation retaining a lock.

The recovery bundle contains Git history and source only. Keep the enrolled public records and any protected owner private-key backups independently. A restored repository cannot recreate a lost signing identity.
