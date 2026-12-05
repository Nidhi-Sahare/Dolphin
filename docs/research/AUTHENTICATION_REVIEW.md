# SwarmMind authentication review

Reviewed the unchanged prototype at `bb266062df5e311966784e30d410e28ebef9dc94`. `Credential.sign` computes HMAC-SHA-256 over canonical JSON, and `Trust` selects a symmetric secret by the claimed owner and key ID. It checks the envelope kind and recipient and compares the tag. The investigator separately checks the operation, pinned grant and execution digest, boot, generation, ticks, and measurement digest. Ticket, grant, and result carry tags. Requests rely on an out-of-band trusted sender argument, and status replies are plain simulator objects. No independent agent authentication is performed on those requests or statuses.

## Observed trust boundary

| Probe | Result |
|---|---|
| Envelope made with an unprovisioned test key for the claimed owner | Rejected. No posterior effect. |
| Same valid-looking result from a fixture holding the provisioned verification secret, with no owner actuator invocation | Accepted. The toy posterior changed from 0.5 to 0.75 despite zero device starts. |
| Retained historical key after restart under a new owner key | The original sealed envelope was returned unchanged and accepted by its original live waiter. |
| Historical key removed before verification | Rejected. |
| Historical key removed after verification and before the evidence transaction | Accepted. The write transaction rechecks the slot and fence, but it does not revalidate the trust decision. |
| Requester's owner-side ACL revoked after the result was sealed | The requester could still commit the already obtained envelope. The prototype has no investigator-side policy that revokes previously authorized evidence. Treat this as a policy choice to specify explicitly. |

The shared secret authenticates a holder of that secret. Owner attribution within a fixture depends on trusted key custody and routing. An investigator receives verification material that is also signing material. The test uses the existing simulated credential and never contacts an external service. This scheme provides no independent attribution or non-repudiation. Replay constraints still matter when authentication is valid. An authenticated packet can be late, be for the wrong slot or generation, or describe reused evidence.

## Alternatives

| Scheme | Principal attribution and compromise | Evidence auditability and costs |
|---|---|---|
| Group/shared symmetric secret | Every holder can authenticate messages in the shared trust domain. If the same secret is reused across owners, all holders can represent any owner. | Cheap and convenient for simulator fixtures. A third party cannot distinguish signers within the group. |
| Pairwise symmetric secrets | Limits an outsider or a different peer from authenticating messages on that pair when keys are distinct. Both parties can produce the same tag. | Useful for transport authentication. Key provisioning and rotation scale with relevant pairs. The verifier cannot present a tag as independent evidence of owner authorship. |
| Owner-specific asymmetric signing | The verifier has a public key and cannot use it to sign. A private signing key must be bound to the owner principal and held exclusively by the owner or its signing service. | Supports transferable verification of a signed claim, subject to trustworthy issuance, revocation, custody, audit, and any timestamp policy. It cannot by itself establish legal non-repudiation, that a human made a decision, or that a measured value is true. |

For integration across a trust boundary, use vetted library support for owner-specific signatures, for example Ed25519 under an explicit key policy. Authenticate endpoint identities with an established transport or application mechanism. Bind owner, resource, recipient or sharing policy, operation, generation, boot, measurement digest, and evidence schema. Keep key identity separate from owner incarnation and use a stable record of authorized keys and retirement/revocation states. Define whether old signatures remain valid for already sealed observations, with separate policy for compromise and routine rotation. Serialize the current acceptance policy version with the evidence commit, so a result preverified under an obsolete policy cannot silently apply. Durable disposition receipts need their own authenticated schema.

A verified owner seal attests to the recorded protocol statement. Sensor-origin authenticity requires a separately trusted measurement path and, when needed, device-origin evidence that binds acquisition, device identity, freshness, calibration metadata, and the operation. Independent physical validation is beyond transport authentication. [Recorded probes](../../protocol_stress_results/stress.json)
