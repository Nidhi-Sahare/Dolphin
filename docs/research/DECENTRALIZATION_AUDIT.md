# Decentralization and authorization audit

The fixture builds all six agents, draws the shared scenario, precomputes measurements and chooses one investigator per run. Each agent gets copied prior and label arrays, a copied local offer, a receiver, and a sensor callback for its own value. The network has global routing, byte accounting and a payload trace. The legacy runner uses a single process-wide planner state and shared model arrays.

## Experiment lifecycle

| Stage | Investigator can access | Owner or other peers can access | Enforcement or gap |
|---|---|---|---|
| 1. Proposal creation | Its posterior, own offer and offers it has already received. The actual sensing plan is selected locally after discovery. | Each peer has its own scope and conditional measurement model, and an initially common prior. | An offer is a sensor descriptor. The current protocol has no exchanged complementary portfolio proposal, utility score, competing plan or counterproposal. |
| 2. Peer discovery | Fixed address list of six agents, its own scope and discovered scopes, received sender ID, mean vector and scale. It reconstructs offered bins. | A queried peer sees sender address and requested scopes (or an empty list), and can return its own sensor descriptor. | Only matching scope or an empty query elicits an offer. Received offers check claimed ID against routing source, vector length and positive scale. The model vector itself is disclosed to the requester. |
| 3. Reservation | Target owner, local slot token, constant deadline of 100, and any application `accept`. | Owner sees requester address, token, deadline and its one mutable reservation. Other peers receive no reservation update. | Conflicting unexpired grants are denied. The benchmark never advances the owner's clock. A lost accept or cancel can leave a grant installed. |
| 4. Ownership authorization | It can send a request after observing matching `accept`; local sensing bypasses remote reservation. | Owner validates the requester's routed address, slot token and expiry against its own reservation. | This is owner-local protocol authorization. There is no capability ACL and the sensor callback itself does not validate authorization. The registered send closure binds the source for ordinary calls. |
| 5. Execution | It executes its own callback locally or waits for the owner to execute the remote experiment. | Owner invokes its one sensor callback and caches the result by `(requester, token)`. The fixture can see all execution records. | Transport retries under one message ID dispatch once after acceptance. Fresh requests under the same grant reuse the cache. A different token can resample the same sensor; the fixture returns its same precomputed measurement. |
| 6. Result transmission | Receives owner, requester, token, value and sequence from a result frame, subject to delivery. | Only the owner produces the value through normal dispatch. The packet trace contains it and other payloads. | Result check requires a known sender, matching owner field and a remembered accept. It does not check request freshness, grant liveness or the result's requester field. Owner cancellation does not clear the investigator's remembered accept. |
| 7. Belief update | Matches accepted evidence to a known sensor model and updates its own posterior once per `(owner, token)`. | Other agents receive no posterior or evidence broadcast on this path. The fixture scores the diagnosis against truth. | No peer consensus or joint state convergence. Caches and evidence are run-local in-memory state. |

Implementation. [Agent protocol](../../local_diagnosis.py#L8) · [Fixture and planner](../../local_diagnosis.py#L56) · [Transport dispatch](../../transport.py#L18)

## Executable findings

| Test | Observed on the checkpoint |
|---|---|
| Request before reserve, wrong requester or mismatched token | Rejected. No execution. |
| First ACK lost, followed by retransmission and fresh request under the same grant | One execution and one posterior update. Transport suppresses repeated delivery under the same message ID. The execution cache handles the fresh request ID. |
| Request or grant at deadline with clock manually advanced | Rejected. No execution. This exercises the expiry check, while the runner itself never advances the clock. |
| Unavailable owner | No owner handler call, reservation, execution, or requester evidence; attempts still consume link budget until blocked. |
| Stale reservation delivered again after cancel | Reopens the reservation. There is no completed or cancelled token record at the owner. |
| Previously undelivered result arrives after cancel | Accepted and applied. In the fixture the posterior changes from `[0.5, 0.5]` to approximately `[0.378, 0.622]`. |
| Cancel dropped, then a new token is used | The old lock remains and the later reservation is rejected. The simulated owner clock does not advance to expiry. |

The suite ran **38 tests**, with **35 passes and three expected failures** reflecting the last three desired invariants. Running those three without their expected-failure markers produced three assertion failures at the target invariants. The existing 28 tests all passed. No application or transport behavior was changed to mask these outcomes. [Audit tests](../../test_transport_audit.py)

## Trust boundary

The guarantee is logical locality along normal calls in a trusted single Python process. Ordinary agents start with copied inputs, receive remote offers and results as serialized copies, and route remote requests to a particular owner's handler. The fixture already holds truth and all six measurements. Transport objects, agent attributes, handlers, callbacks, and packet payload logs are reachable to code in the same process. They are not isolated principals. Registration and serialization provide address binding and copy semantics in this simulator. They provide no OS-level isolation, adversarial authentication, confidential model exchange, durable delivery, or partition-safe authorization.

Redesign the reservation, request and result lifecycle before using it to make decentralization or fault-tolerance claims. Use explicit transaction state and generation checks, a progressing deterministic simulation clock, recovery after lost cancellation, and separate packet delivery and application receipts. [Audit recommendation](TRANSPORT_AUDIT.md#recommendation)
