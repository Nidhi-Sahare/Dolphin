# Benchmark fairness

## What the checkpoint compares

The historical comparison runs `physical_validation.run` (“legacy”) and `local_diagnosis.run` (“integrated”). Both use the same bridge model, seed, balanced regime, six policy labels, root selection (`seed % 6`), three sensing slots, 12,000 simulated wire bytes, and two retries after the first transmission. Each seed generates the same truth and sensor outcomes. They use the same binary diagnosis thresholds and abstention cost. Their operational conditions differ as follows.

| Dimension | Legacy physical runner | Agent-local integrated runner |
|---|---|---|
| Loss exposure | Each on-wire data and ACK draw uses `random.Random(seed+991)`. | Same seed and marginal loss rate at the checkpoint. Nested replies can run before an outer ACK. Packet counts and ordering differ, so draw positions and logical exposures differ. Unavailable destinations consume bytes before any loss draw. |
| Delivery and confirmation | Application uses one Boolean per logical send. It returns true on any data success, including when all ACKs fail or the cap blocks an ACK. | Dispatch runs synchronously on first valid data delivery. Return value is true only on ACK delivery. Side effects can occur before a false return. The sensing path gates requests on application `accept`, separate from the transport ACK. |
| Communication budget | Serializes compact list frames and charges a fixed 12 bytes per ACK. Offer length models rounded means. | Serializes dictionaries with IDs and attempt numbers. ACKs have a full envelope. Offers send full means. The cap also funds reserve, accept, and cancel. Both caps are global to the run. |
| Retries | Up to three physical data attempts per call; can stop at the first budget block. DCIC discovery can make a second logical query for unknown peers. | Up to three attempts per message, including nested replies. Budget blocks consume retry-loop iterations. One integrated discovery pass. One rejected handler call ends the send. |
| Sensing opportunity | An eligible remote request returning true increments `done`; a separate successful result is required for observation. | Owner must install a grant, requester must see accept, and an authorized request must reach the owner. The action counter increments inside the owner callback. Local sensing is direct in both. |
| Information | The single runner holds all means, bins, truth and outcomes. The planner uses the `known` subset, then indexes global full-precision arrays, and oracle scoring uses all available experiments after diagnosis. | The investigator receives common priors and labels plus its own sensor model. Remote mean vectors and scales must pass through offers, and the receiver reconstructs bins. The fixture and packet log remain globally visible to trusted code. |
| Stopping | Fixed plans can be shorter than three. Adaptive excludes executed sensors, including ones whose result was lost. | Same slot count for both. Adaptive excludes observed sensors, so a lost result can lead to another execution using a new token. Neither runner replaces every failed slot or equalizes completed sensing across conditions. |
| Availability | Skips the chosen unavailable peer before discovery, using privileged fixture knowledge. | The transport charges failed packets to unavailable peers. If the seed picks the root as the unavailable peer, both runners discard the draw. |

Source paths and protocol entry points. [Legacy network](../../integrated.py#L26) · [Legacy runner](../../physical_validation.py#L40) · [Integrated transport](../../transport.py#L4) · [Agent-local runner](../../local_diagnosis.py#L56)

### Why legacy outcomes match across loss settings

`Network.send` accumulates `delivered |= ok` on each data attempt. ACK success returns immediately. ACK failure can trigger retries, but the final return is the accumulated data-delivery flag even if an ACK never arrives. The legacy runner adds an owner to `known` after both query and offer return true, counts an action after a true request, and updates belief after a true result.

All 742 logical sends in the 15% runs delivered data at least once, including 15 without a confirmed ACK. There were no budget blocks. The 0% condition delivered all 742 as well. Thus the same choices, sensing actions and beliefs followed on the same seeded outcomes. Extra data attempts and ACKs increased total bytes from 270,820 to 353,357 across 50 of the 60 matched cases. This is a property of these runs and of the stated return contract. A lost logical message or a binding cap could change the legacy outcomes.

| Loss setting | Legacy correct | Integrated correct | Legacy / integrated executions | Integrated byte overhead |
|---|---:|---:|---:|---:|
| 0% | 23/60 | 23/60 | 156 / 156 | +94.1% |
| 15% | 23/60 | 10/60 | 156 / 90 | +61.0% |

This is a comparison between protocol stacks under nominally equal budgets, with distinct wire formats and effective opportunities. The six policies reuse the same ten seeds. Treat these 120 paired rows as descriptive. [Transport breakdown](TRANSPORT_AUDIT.md)

## Paired controls

The intervention benchmark holds policy (`full`), physical fixture, regime, seed range (92,000–92,063), three sensing slots, and other defaults fixed while manipulating one control relative to its stated comparator. The 64 seed scenarios are the experimental units. Within a seed, packet randomness is keyed by source, destination, kind, occurrence, lane (data or ACK) and attempt. This couples shared logical messages, while a control can legitimately change which messages exist. The availability control uses a separate seeded draw among the five non-investigators, so every controlled scenario has exactly one unavailable peer. Interventions retain the diagnostic objective.

| Intervention | Comparator | Mean execution difference per seed [95% interval] | Mean observation difference per seed [95% interval] |
|---|---|---:|---:|
| 15% data loss only | Reliable, 12,000 B | −0.59 [−0.83, −0.39] | −0.83 [−1.09, −0.59] |
| 15% ACK loss only | Reliable, 12,000 B | −0.78 [−1.00, −0.56] | −0.94 [−1.19, −0.69] |
| 15% independently on each lane | Reliable, 12,000 B | −1.27 [−1.55, −1.00] | −1.34 [−1.61, −1.08] |
| Disable retries under both-lane loss | Both-lane loss, two retries | +0.14 [−0.19, +0.47] | +0.06 [−0.27, +0.39] |
| Raise cap to 24,000 B under both-lane loss | Both-lane loss, 12,000 B | +1.23 [+0.95, +1.50] | +1.30 [+1.03, +1.56] |
| Reduce cap to 6,500 B | Reliable, 12,000 B | −2.34 [−2.45, −2.23] | −2.34 [−2.45, −2.23] |
| Add 147 B per data or ACK frame | Reliable, 12,000 B | −2.03 [−2.28, −1.78] | −2.52 [−2.64, −2.39] |
| Seeded peer unavailability | Reliable, all peers available | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] |

The framing surcharge is measured serialized length of a 128-character padding field, including JSON overhead. It changes cap consumption while preserving what the application handler receives. The unavailability control preserves action counts but lowers correctness by 7.8 percentage points in this sample, consistent with selecting different sensors. The retry control illustrates an inconclusive action trade-off at this cap, while disabling retries reduces mean charged traffic by 2,953 bytes.

Intervals are percentile intervals from 5,000 paired seed resamples. They describe uncertainty under the synthetic seed distribution and the specified contrasts. They are unadjusted for multiple comparisons. One regime, one fixed policy for controls, independent lane losses and a single optional unavailable peer do not cover topology, correlated outage, deployment conditions, or policy ranking. [Reproduction and raw results](TRANSPORT_AUDIT.md#reproduce)
