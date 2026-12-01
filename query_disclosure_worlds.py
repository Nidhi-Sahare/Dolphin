"""Private case generation, deterministic network and experiment harness."""
from collections import Counter, deque
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from itertools import combinations
import json
from math import ceil
from time import perf_counter_ns

import numpy as np

from physical_validation import model as bridge_model
from query_disclosure import (
    Factor, Model, Preview, adaptive_oracle, available, choose, encode,
    factors_from_reply, peer_reply, question_for, rank_peers, scope_of,
)


def rng_for(split, seed, family, namespace, *key):
    fields = map(lambda value: str(value).encode(), (1, split, seed, family, namespace, *key))
    digest = sha256(b"".join(len(field).to_bytes(4, "big") + field for field in fields)).digest()
    return np.random.Generator(np.random.PCG64(int.from_bytes(digest[:8], "big")))


def family_for(cell):
    name = cell["id"]
    if name in ("G01", "G02", "G03") or name.startswith(("A", "C", "D", "E", "F", "S")):
        return "synthetic"
    return "bridge"


def graph_for(count, topology, rng):
    graph = [set() for _ in range(count)]
    agents = rng.permutation(count).tolist()

    def join(left, right):
        graph[left].add(right)
        graph[right].add(left)

    if topology == "dense":
        return [set(agents) - {agent} for agent in range(count)]
    groups = (agents,) if topology == "sparse_connected" else (agents[:count//2], agents[count//2:])
    for group in groups:
        for left, right in zip(group, group[1:] + group[:1]):
            join(left, right)
    if topology == "sparse_connected":
        possibilities = [(left, right) for left in range(count) for right in range(left + 1, count)
                         if right not in graph[left]]
        for index in rng.choice(len(possibilities), ceil(count / 4), replace=False):
            join(*possibilities[index])
    return graph


def distances(graph, root, unavailable):
    hops = {root: 0}
    pending = deque([root])
    while pending:
        parent = pending.popleft()
        for neighbor in graph[parent] - unavailable - hops.keys():
            hops[neighbor] = hops[parent] + 1
            pending.append(neighbor)
    return hops


@lru_cache(maxsize=1)
def bridge_fixture():
    hs, prior, means, sigma, labels, scopes, bins = bridge_model(4, "balanced")
    vocabulary = ("damage", "temperature", "calibration", "drift")
    bodies = [("b", tuple(tuple(row) for row in np.round(table[:4], 10))) for table in bins]
    edges = [np.linspace(row.min()-2*s, row.max()+2*s, 6)[1:-1] for row, s in zip(means, sigma)]
    return hs, prior, means, sigma, labels.astype(bool), scopes, vocabulary, bodies, edges


@dataclass
class World:
    model: Model
    factors: dict
    previews: dict
    owners: tuple
    root: int
    routes: dict
    reachable: dict
    truth: int
    observations: dict
    gold: tuple
    unknown: bool
    locations: tuple | None


def generate(cell, split, seed):
    family = family_for(cell)

    def lane(namespace, *key):
        return rng_for(split, seed, family, namespace, *key)

    count, n, size = (cell[key] for key in ("agents", "hypotheses", "experiments"))
    ids = lane("graph_and_metadata", "ids").permutation(size).tolist()
    root = int(lane("ownership", "root").integers(count))
    graph = graph_for(count, cell["topology"], lane("graph_and_metadata", "graph"))
    routes = distances(graph, root, set())
    other = sorted(set(range(count)) - {root})
    missing = set(lane("availability").choice(other, cell["unavailable_agents"], replace=False).tolist())
    reachable = distances(graph, root, missing)
    name = cell["id"]
    factors = {}
    previews = {}
    observations = {}
    gold = ()
    unknown = name in ("E01", "E02")
    locations = None
    if family == "bridge":
        hs, prior, means, sigma, labels, scopes, vocabulary, bodies, edges = bridge_fixture()
        truth = int(lane("truth").choice(len(prior), p=prior))
        owners = lane("ownership", "bridge").permutation(count).tolist()
        noise = lane("acquisition", "measurements").normal(size=size)
        actual_mean = means[:, truth].copy()
        actual_sigma = sigma
        if name == "B02":
            actual_mean[:3] += np.array([.06, .11, -.09])
            actual_sigma = sigma * 1.5
        measurements = actual_mean + actual_sigma * noise
        for index, identifier in enumerate(ids):
            factors[identifier] = Factor(identifier, identifier, bodies[index])
            previews[identifier] = Preview(identifier, owners[index], tuple(vocabulary.index(term) for term in scopes[index]))
            observations[identifier] = int(np.searchsorted(edges[index], measurements[index]))
        locations = tuple(h[0] for h in hs)
        model = Model(prior, labels, np.arange(len(prior)), action_price=cell["per_action_cost"])
    else:
        states = np.arange(n)
        mask = np.fromiter((i.bit_count() % 2 for i in range(n)), dtype=np.int8)
        model = Model(np.full(n, 1/n), states & 1 == 1, states, mask, cell["per_action_cost"])
        truth = int(lane("truth").integers(n))
        rng = lane("graph_and_metadata", "nuisance")
        nuisance = [1 << int(bit) for bit in rng.permutation(np.arange(1, n.bit_length() - 1))]
        order = cell["complement_order"]
        chain = [1] + nuisance[:order-1]
        distractors = nuisance[order-1:] or nuisance
        planted = [left | right for left, right in zip(chain, chain[1:])] + [chain[-1]]
        actual = planted.copy()
        if name in ("G02", "C03", "C04"):
            actual[0] = distractors[0] | chain[1]
        if name == "G03":
            planted = actual = [1]
        rng = lane("ownership", "placement")
        owners = rng.integers(count, size=size).tolist()
        owners[:len(planted)] = rng.choice(count, len(planted), replace=False).tolist()
        if name == "E03":
            # Known outage removes a relevant sensor, selected independently of outcomes.
            owners[len(planted)-1] = next(iter(missing))
        noise = cell["parity_noise"]
        rng = lane("graph_and_metadata", "descriptors")
        descriptors = [int(rng.choice(distractors)) for _ in ids]
        corrupt = rng.permutation(size).tolist()[:round(size * cell["descriptor_corruption"])]
        prior_body = {}
        aliases = round((size-len(actual)) * cell["redundancy"])
        draws = lane("acquisition", "potential").random(size)
        for index, identifier in enumerate(ids):
            acquisition = identifier
            body_mask = actual[index] if index < len(actual) else descriptors[index]
            rate = .1 if name == "G03" and index == 0 else (
                (.49 if order == 4 else .2) if index >= len(actual) else noise
            )
            if name == "E04" and index == 0:
                rate = .18
            if len(actual) <= index < len(actual) + aliases:
                acquisition = ids[(index - len(actual)) % len(actual)]
                body_mask, rate = prior_body[acquisition]
            prior_body[identifier] = (body_mask, rate)
            descriptor = planted[index] if index < len(planted) else body_mask
            if index in corrupt and (index >= len(planted) or name not in ("G01", "G02")):
                if name == "A05":
                    descriptor = int(rng.choice(nuisance))
                else:
                    bits = descriptor.bit_count()
                    descriptor = sum(int(bit) for bit in rng.choice([1] + nuisance, bits, replace=False))
            if name == "A05":
                descriptor = descriptors[index]
            scope = tuple(bit for bit in range(n.bit_length() - 1) if descriptor & (1 << bit))
            factors[identifier] = Factor(identifier, acquisition, ("p", body_mask, rate))
            previews[identifier] = Preview(identifier, owners[index], scope)
            anomaly = .65 if name == "E01" and index == 0 else .002
            if acquisition == identifier:
                flip = bool(draws[index] < anomaly + (1 - anomaly) * rate)
                outcome = int(bool(mask[truth & body_mask]) ^ flip)
                if draws[index] < anomaly:
                    outcome = 2
                if name == "E02" and index < len(actual):
                    # Shared loading can flip each channel without producing out-of-support symbols.
                    outcome = outcome ^ int(draws[-1] < .45) if outcome != 2 else outcome
                observations[acquisition] = outcome
        if name not in ("G02", "G03", "C03", "C04"):
            gold = tuple(factors[i].acquisition for i in ids[:order])
    for array in (model.prior, model.labels, model.states, model.mask):
        if array is not None:
            array.flags.writeable = False
    by_owner = tuple({i: f for i, f in factors.items() if previews[i].owner == owner} for owner in range(count))
    return World(model, factors, previews, by_owner, root, routes, reachable, truth, observations,
                 gold, unknown, locations)


class Wire:
    """Sequential discovery/execution with deterministic, stage-partitioned budgets."""

    def __init__(self, world, cell, split, seed):
        self.root, self.routes, self.reachable = world.root, world.routes, world.reachable
        self.discovery_cap = None if cell["wire_cap_bytes"] is None else (
            cell["wire_cap_bytes"] - cell["execution_reserve_bytes"]
        )
        self.execution_cap = None if cell["wire_cap_bytes"] is None else cell["execution_reserve_bytes"]
        self.latency, self.deadline, self.retries = (cell[key] for key in ("latency_ms", "deadline_ms", "retries"))
        self.data_loss, self.ack_loss = cell["data_loss"], cell["ack_loss"]
        self.key = split, seed, family_for(cell)
        self.clock = 0
        self.discovery_deadline = max(0, self.deadline - 4 * self.latency)
        self.spent = Counter()
        self.stats = Counter()
        self.events = []

    def remaining(self, stage):
        cap = self.discovery_cap if stage == "discovery" else self.execution_cap
        return float("inf") if cap is None else cap - self.spent[stage]

    def _charged(self, stage, kind, size, status, peer, purpose, attempt):
        if size > self.remaining(stage):
            self.stats["blocked"] += 1
            self.events.append([kind, peer, purpose, attempt, "blocked", 0])
            return False
        self.spent[stage] += size
        self.stats["wire_" + kind] += size
        self.stats[status] += 1
        self.events.append([kind, peer, purpose, attempt, status, size])
        return True

    def send(self, peer, kind, purpose, payload, stage):
        if peer == self.root:
            return True
        if peer not in self.reachable:
            status = "unavailable" if peer in self.routes else "disconnected"
            self.stats[status] += 1
            self.events.append([kind, peer, purpose, 0, status, 0])
            return False
        reverse = kind in ("reply", "result")
        source, destination = (peer, self.root) if reverse else (self.root, peer)
        frame = encode([source, destination, kind, purpose, payload])
        ack = encode([destination, source, "ack", kind, purpose])
        delivered = False
        deadline = self.discovery_deadline if stage == "discovery" else self.deadline
        for attempt in range(self.retries + 1):
            if self.clock + self.latency > deadline:
                self.stats["expired"] += 1
                self.events.append([kind, peer, purpose, attempt, "expired", 0])
                break
            lost = self.data_loss > 0 and rng_for(*self.key, "data_lane", source, destination,
                                                  kind, purpose, attempt).random() < self.data_loss
            status = "data_lost" if lost else "duplicate" if delivered else "delivered"
            if not self._charged(stage, kind, len(frame), status, peer, purpose, attempt):
                break
            if attempt:
                self.stats["retransmissions"] += 1
            self.clock += self.latency
            if lost:
                self.clock = min(deadline, self.clock + self.latency)
                continue
            delivered = True
            if self.clock + self.latency > deadline:
                self.stats["expired"] += 1
                break
            lost_ack = self.ack_loss > 0 and rng_for(*self.key, "ack_lane", destination, source,
                                                     kind, purpose, attempt).random() < self.ack_loss
            if not self._charged(stage, "ack", len(ack), "ack_lost" if lost_ack else "ack_delivered",
                                 peer, kind + ":" + purpose, attempt):
                break
            self.clock += self.latency
            if not lost_ack:
                break
        return delivered


POLICIES = {
    "prior": ("local", "prior"),
    "local_exact": ("local", "joint"),
    "random_executable": ("full", "random"),
    "static_singleton": ("full", "static"),
    "adaptive_singleton": ("full", "adaptive"),
    "two_step_lookahead": ("full", "lookahead"),
    "budgeted_full_exchange": ("full", "joint"),
    "scope_flood": ("scope", "joint"),
    "singleton_metadata_query": ("single", "joint"),
    "candidate_without_conditioning": ("ablation", "joint"),
    "candidate_conditioned_disclosure": ("conditioned", "joint"),
}


def discover(world, wire, model, peer_models, mode, known, belief, slots, contact_log, stage):
    """Broker invokes peer logic only after a successfully delivered request."""
    previews = world.previews
    if mode == "local":
        return 0
    query = question_for(model, belief, known, previews, slots)
    frontier = {0}
    if mode == "scope":
        frontier.update(bit for i, f in known.items() for bit in scope_of(f, previews[i]))
    cap = 20 if mode in ("conditioned", "ablation", "single", "scope") else len(world.owners) - 1
    attempted = set()
    unnecessary = 0
    for _ in range(cap):
        if wire.remaining("discovery") < 40 or wire.clock >= wire.discovery_deadline:
            break
        ranked = rank_peers(previews, wire.routes, known, world.root, mode, query, frontier, attempted)
        if ranked is None:
            break
        peer, options = ranked
        attempted.add(peer)
        # Use one exact transport path and execution reserve for all controls.
        page_size = 12 if mode == "full" else 6
        offered_max = 2 if mode in ("conditioned", "ablation") else 1 if mode == "single" else page_size
        for offset in range(0, len(options), page_size):
            request = [preview.identifier for preview in options[offset:offset+page_size]]
            purpose = ".".join(map(str, request)) + f"/{stage}"
            summary = query.wire() if mode in ("conditioned", "ablation") else ()
            contact_log.append([peer, request, summary])
            if not wire.send(peer, "query", purpose, [request, summary], "discovery"):
                break
            own = world.owners[peer]
            if mode in ("conditioned", "ablation"):
                if peer not in peer_models:
                    peer_models[peer] = model.fork()
                reply = peer_reply(peer_models[peer], own, previews, request, query, mode == "conditioned")
            else:
                reply = [own[identifier] for identifier in request if identifier in own]
            # Packing is local and uses the same remaining budget information.
            payload = []
            for factor in reply[:offered_max]:
                item = factor.wire()
                needed = len(encode([peer, world.root, "reply", purpose, payload + [item]]))
                if needed <= wire.remaining("discovery"):
                    payload.append(item)
            before = wire.spent["discovery"]
            if wire.send(peer, "reply", purpose, payload, "discovery"):
                decoded = json.loads(encode(payload))
                received = factors_from_reply(decoded, request, previews, peer, model)
                if not received:
                    unnecessary += wire.spent["discovery"] - before
                known.update(received)
                frontier.update(bit for i, f in received.items() for bit in scope_of(f, previews[i]))
            if mode in ("conditioned", "ablation", "single"):
                break
        if mode in ("conditioned", "ablation"):
            # Stop discovery once its models support a material plan.
            evidence = available(known, set())
            _, score = choose(model, belief, evidence, slots, "joint", None)
            if score >= .025:
                break
    return unnecessary


def gold_metrics(world, cell):
    if not world.gold:
        return False, 0., 0., 0.
    model = world.model
    members = tuple(world.factors[i] for i in world.gold)
    prior = model.prior
    value = model.value(prior, members)
    proper = max(model.value(prior, group) for k in range(len(members))
                 for group in combinations(members, k))
    singleton = max(model.value(prior, (f,)) for f in members)
    mi = max(model.information(prior, (f,)) for f in members)
    executable = all(any(p.owner in world.reachable and world.factors[i].acquisition == member.acquisition
                         for i, p in world.previews.items()) for member in members)
    gold = (executable and len(members) <= cell["sensing_slots"] and
            len({world.previews[f.identifier].owner for f in members}) >= 2 and
            value >= .02 and value - proper >= .01 and singleton <= .005 and mi <= .02)
    return gold, value, value - proper, mi


def run_policy(world, cell, split, seed, policy, gold_feasible, detailed=False):
    start = perf_counter_ns()
    model = world.model.fork()
    peer_models = {}
    mode, strategy = POLICIES[policy]
    wire = Wire(world, cell, split, seed)
    belief = model.prior
    known = dict(world.owners[world.root])
    local_ids = set(known)
    slots = cell["sensing_slots"]
    dispatched, executed, observed, details, contacts = [], [], [], [], []
    planned_coalitions = []
    used = set()
    random = rng_for(split, seed, family_for(cell), "policy_randomness")
    initial_discovered = set()
    novelty = False
    unnecessary = 0
    plan = ()
    for turn in range(slots):
        if turn == 0 or (turn == 1 and novelty is False and mode in ("conditioned", "ablation") and not plan):
            unnecessary += discover(world, wire, model, peer_models, mode, known, belief, slots-turn, contacts, turn)
        if turn == 0:
            initial_discovered = {f.acquisition for f in known.values()}
        if not plan or strategy == "adaptive":
            plan, _ = choose(model, belief, available(known, used), slots-turn, strategy, random)
        if not plan or novelty or wire.clock >= wire.deadline:
            break
        if len(plan) > 1 and len({world.previews[f.identifier].owner for f in plan}) > 1:
            singles = [model.value(belief, (f,)) for f in plan]
            if max(singles) <= .005 and model.value(belief, plan) - sum(singles) >= .01:
                planned_coalitions.append([f.acquisition for f in plan])
        factor, *rest = plan
        plan = tuple(rest)
        used.add(factor.acquisition)
        identifier = factor.identifier
        peer = world.previews[identifier].owner
        purpose = str(identifier)
        dispatched.append(identifier)
        if not wire.send(peer, "execute", purpose, identifier, "execution"):
            continue
        if identifier not in world.owners[peer]:
            raise RuntimeError("owner execution mismatch")
        executed.append(identifier)
        outcome = world.observations[factor.acquisition]
        if wire.send(peer, "result", purpose, [identifier, outcome], "execution"):
            updated, probability = model.update(belief, factor, outcome)
            observed.append(identifier)
            details.append([identifier, outcome, float(probability)])
            belief = updated
            if probability < .01:
                novelty = True
    q = float(belief[model.labels].sum())
    decision = None if novelty or .2 - 1e-12 <= q <= .8 + 1e-12 else int(q > .5)
    actual = int(model.labels[world.truth])
    correct = int(decision == actual)
    loss = .2 if decision is None else 1-correct
    disclosure_ids = set(known) - local_ids
    delivered_factors = tuple(world.factors[i] for i in observed)
    joint_value = model.value(model.prior, delivered_factors)
    useful = set()
    for i in disclosure_ids.intersection(observed):
        others = tuple(f for f in delivered_factors if f.identifier != i)
        if joint_value - model.value(model.prior, others) >= .005:
            useful.add(i)
    wire_bytes = sum(wire.spent.values())
    gold = set(world.gold)
    found = gold_feasible and any(gold == set(group) for group in planned_coalitions) and gold <= initial_discovered
    complete = gold_feasible and gold <= {f.acquisition for f in delivered_factors}
    loc = None
    if world.locations is not None:
        probs = Counter()
        for address, prob in zip(world.locations, belief):
            probs[address] += prob
        loc = int(max(probs, key=probs.get) == world.locations[world.truth])
    truth_mass = q if actual else 1-q
    prior_mass = float(model.prior[model.labels == actual].sum())
    row = dict(policy=policy, loss=loss, accuracy=correct, localization=loc,
               unknown=int(novelty), actual_unknown=int(world.unknown), abstain=int(decision is None),
               target_log_gain=float(np.log2(max(1e-12, truth_mass) / prior_mass)),
               expected_target_mi=model.information(model.prior, delivered_factors),
               decision=decision, truth=actual, q=q, brier=(q-actual)**2, bytes=wire_bytes,
               discovery_bytes=wire.spent["discovery"], execution_bytes=wire.spent["execution"],
               unnecessary_bytes=unnecessary, actions=len(executed), dispatched=len(dispatched),
               received=len(observed), action_cost=len(executed)*cell["per_action_cost"],
               resource_cost=wire_bytes*cell["per_byte_cost"]+len(executed)*cell["per_action_cost"],
               priced_loss=loss+wire_bytes*cell["per_byte_cost"]+len(executed)*cell["per_action_cost"],
               disclosures=len(disclosure_ids), useful_disclosures=len(useful),
               unnecessary_disclosures=len(disclosure_ids)-len(useful), coalition=int(bool(planned_coalitions)),
               false_coalition=int(any(gold != set(group) or not gold_feasible for group in planned_coalitions)),
               gold_found=int(found), gold_complete=int(complete), discovery_contacts=len(contacts),
               elapsed_ms=wire.clock, value_evaluations=model.evaluations + sum(m.evaluations for m in peer_models.values()), wire=dict(wire.stats),
               runtime_ms=(perf_counter_ns()-start)/1e6)
    if detailed:
        row["trace"] = dict(transport=wire.events, contacts=contacts, measured=details,
                            dispatched=dispatched, executed=executed, announced=sorted(disclosure_ids),
                            useful=sorted(useful), coalitions=planned_coalitions)
    return row


def oracle_risk(world, cell):
    # Relaxed communication bound on tiny pairs, triples and nominal bridge.
    # A02 and scaled cases have no enumerated adaptive bound.
    if cell["sensing_slots"] > 3 or cell["experiments"] > 12 or world.unknown or cell["id"] == "B02":
        return None
    known = {i: f for i, f in world.factors.items() if world.previews[i].owner in world.reachable}
    return adaptive_oracle(world.model, world.model.prior, available(known, set()), cell["sensing_slots"])
