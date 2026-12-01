"""Policy-facing messages and decision rules for the isolated benchmark."""
from dataclasses import dataclass
from itertools import combinations
import json

import numpy as np


def encode(payload):
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True)
class Preview:
    identifier: int
    owner: int
    scope: tuple[int, ...]


@dataclass(frozen=True)
class Query:
    question: tuple[int, ...]
    anchors: tuple[int, ...]
    mass: int

    def wire(self):
        return [self.question, self.anchors, self.mass]


@dataclass(frozen=True)
class Factor:
    identifier: int
    acquisition: int
    body: tuple

    def wire(self):
        return [self.identifier, self.acquisition, self.body]


class Model:
    """Public hypothesis vocabulary; likelihoods are decoded from received content."""

    def __init__(self, prior, labels, states, mask=None, action_price=0):
        self.prior = prior
        self.labels = labels
        self.states = states
        self.mask = mask
        self.action_price = action_price
        self.cache = {}
        self.evaluations = 0

    def fork(self):
        """Each agent gets an empty likelihood cache and the common read-only arrays."""
        return Model(self.prior, self.labels, self.states, self.mask, self.action_price)

    def likelihood(self, factor):
        if factor.body in self.cache:
            return self.cache[factor.body]
        kind, *parameters = factor.body
        if kind == "p" and self.mask is not None:
            mask, noise = parameters
            if type(mask) is not int or not 0 < mask < len(self.prior) or not 0 < noise < .5:
                raise ValueError("invalid parity likelihood")
            # Third outcome allows a nominally rare instrument anomaly.
            parity = self.mask[self.states & mask]
            p1 = noise + (1 - 2 * noise) * parity
            likelihood = np.array([.998 * (1 - p1), .998 * p1, np.full(len(p1), .002)])
        elif kind == "b" and self.mask is None:
            if len(parameters) != 1:
                raise ValueError("invalid finite likelihood")
            table = np.asarray(parameters[0], dtype=float)
            if table.shape != (4, len(self.prior)):
                raise ValueError("invalid finite likelihood dimensions")
            likelihood = np.vstack([table, 1 - table.sum(axis=0)])
            if not np.isfinite(likelihood).all() or (likelihood < -1e-8).any():
                raise ValueError("invalid likelihood probabilities")
            likelihood = np.maximum(likelihood, 0)
        else:
            raise ValueError("unknown likelihood")
        self.cache[factor.body] = likelihood
        return likelihood

    def risk(self, belief):
        positive = belief[..., self.labels].sum(axis=-1)
        return np.minimum(np.minimum(positive, belief.sum(axis=-1) - positive), .2 * belief.sum(axis=-1))

    def joint(self, belief, factors):
        used = set()
        masses = belief[None, :]
        for factor in factors:
            if factor.acquisition not in used:
                likelihood = self.likelihood(factor)
                masses = (masses[:, None, :] * likelihood).reshape(-1, len(belief))
                used.add(factor.acquisition)
        return masses

    def value(self, belief, factors):
        self.evaluations += 1
        masses = self.joint(belief, factors)
        return float(self.risk(belief) - self.risk(masses).sum())

    def information(self, belief, factors):
        joint = self.joint(belief, factors)
        mass = joint.sum(axis=-1)
        positive = joint[:, self.labels].sum(axis=-1)
        result = 0.
        for class_mass in (positive, mass - positive):
            total = class_mass.sum()
            valid = class_mass > 0
            if total:
                result += float(np.sum(class_mass[valid] * np.log2(class_mass[valid] / (mass[valid] * total))))
        return result

    def update(self, belief, factor, outcome):
        likelihood = self.likelihood(factor)
        if type(outcome) is not int or not 0 <= outcome < len(likelihood):
            raise ValueError("invalid measurement outcome")
        unnormalized = belief * likelihood[outcome]
        probability = unnormalized.sum()
        return (unnormalized / probability if probability > 0 else belief), probability


def factors_from_reply(payload, requested, previews, owner, model):
    """Validate source, inventory identity, format and bounds before use."""
    received = {}
    if not isinstance(payload, list):
        return received

    def freeze(value):
        return tuple(freeze(item) for item in value) if isinstance(value, list) else value

    for record in payload:
        try:
            identifier, acquisition, body = record
            if type(identifier) is not int or type(acquisition) is not int or acquisition < 0:
                continue
            if identifier not in requested or previews[identifier].owner != owner or identifier in received:
                continue
            factor = Factor(identifier, acquisition, freeze(body))
            model.likelihood(factor)
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        received[identifier] = factor
    return received


def question_for(model, belief, known, previews, remaining):
    """Communicate target class balance and one unresolved local interface."""
    target = 0
    mass = round(float(belief[model.labels].sum()) * 16)
    anchors = sorted(known.values(), key=lambda f: (-model.value(belief, (f,)), f.identifier))
    anchor = next((factor for factor in anchors if factor.body[0] == "p" and factor.body[1] & 1), None)
    if anchor is None and anchors:
        anchor = anchors[0]
    interface = ()
    if anchor is not None:
        if anchor.body[0] == "p":
            interface = tuple(bit for bit in range(1, len(belief).bit_length() - 1) if anchor.body[1] & (1 << bit))
        else:
            interface = tuple(i for i in previews[anchor.identifier].scope if i != target)
    if remaining <= 1:
        interface = ()
    return Query((target,), interface, mass)


def peer_reply(model, own, previews, request, query, conditioned):
    """A peer sees only its factors, common vocabulary, and the delivered query."""
    factors = [own[identifier] for identifier in request if identifier in own]
    if not conditioned:
        return sorted(factors, key=lambda factor: (-model.value(model.prior, (factor,)), factor.identifier))
    mass = query.mass / 16
    p = model.prior
    positive = p[model.labels].sum()
    class_weight = np.where(model.labels, mass / positive, (1 - mass) / (1 - positive))
    belief = p * class_weight
    relevance = set(query.question + query.anchors)

    def score(factor):
        if factor.body[0] == "p":
            mask = factor.body[1]
            scope = {bit for bit in relevance if mask & (1 << bit)}
            if mask == 1:
                return 4. + model.value(belief, (factor,))
            if query.anchors and mask == sum(1 << bit for bit in query.anchors):
                return 3. + (.5 - factor.body[2])
            return float(len(scope)) * (.5 - factor.body[2])
        overlap = relevance.intersection(previews[factor.identifier].scope)
        return model.value(belief, (factor,)) + .01 * len(overlap)

    ranked = sorted(((score(factor), factor.identifier, factor) for factor in factors),
                    key=lambda item: (-item[0], item[1]))
    return [factor for score, _, factor in ranked if score > 1e-10]


def available(known, consumed):
    """Collapse alternative handles for the same physical acquisition."""
    unique = {}
    for factor in sorted(known.values(), key=lambda factor: factor.identifier):
        if factor.acquisition not in consumed:
            unique.setdefault(factor.acquisition, factor)
    return tuple(unique.values())


def choose(model, belief, factors, slots, strategy, rng):
    if not factors or not slots or strategy == "prior":
        return (), 0.
    if strategy == "random":
        return tuple(factors[i] for i in rng.permutation(len(factors))[:slots]), 0.
    singles = {factor: model.value(belief, (factor,)) for factor in factors}
    ranked = sorted(factors, key=lambda factor: (-round(singles[factor], 12), factor.identifier))
    if strategy in ("static", "adaptive"):
        selected = tuple(factor for factor in ranked[:slots if strategy == "static" else 1]
                         if singles[factor] > model.action_price + 1e-10)
        return selected, 0.
    depth = min(slots, 2) if strategy == "lookahead" else slots
    pool = ranked
    if len(pool) > 12:
        # Compare the same deterministic shortlist across every joint policy.
        pool = pool[:12]
    best = ()
    best_score = 0.
    for size in range(1, min(depth, len(pool)) + 1):
        for group in combinations(pool, size):
            gain = singles[group[0]] if size == 1 else model.value(belief, group)
            score = gain - size * model.action_price
            if score > best_score + 1e-10:
                best, best_score = group, score
    return best, best_score


def adaptive_oracle(model, belief, factors, slots):
    """Exact relaxed finite Bellman recursion on a deduplicated inventory."""
    def minimize(masses, remaining, depth):
        best = model.risk(masses)
        if depth and remaining:
            for index, factor in enumerate(remaining):
                children = masses[:, None, :] * model.likelihood(factor)
                descendants = remaining[:index] + remaining[index + 1:]
                continuation = minimize(children.reshape(-1, len(belief)), descendants, depth - 1)
                best = np.minimum(best, continuation.reshape(len(masses), -1).sum(axis=1))
        return best

    return float(minimize(belief[None, :], factors, slots)[0])


def scope_of(factor, preview):
    if factor.body[0] == "p":
        mask = factor.body[1]
        return tuple(bit for bit in range(mask.bit_length()) if mask & (1 << bit))
    return preview.scope


def rank_peers(previews, routes, known, root, mode, query, frontier, attempted):
    """Rank peers using only the investigator's public metadata and exclusions."""
    def priority(preview):
        scope = set(preview.scope)
        if mode == "full":
            return 0
        if mode == "scope":
            return len(frontier & scope)
        if mode == "single":
            return 2 * int(0 in scope) - .1 * len(scope)
        overlap = len(scope.intersection(query.anchors))
        return 3 * int(scope == {0}) + 2 * overlap + int(0 in scope)

    by_owner = {}
    for preview in previews.values():
        if (preview.identifier in known or preview.owner == root or preview.owner not in routes or
                preview.owner in attempted or mode == "scope" and not frontier.intersection(preview.scope)):
            continue
        by_owner.setdefault(preview.owner, []).append(preview)
    choices = []
    for owner, options in by_owner.items():
        ordered = sorted(options, key=lambda preview: (-priority(preview), preview.identifier))
        choices.append((-priority(ordered[0]), routes[owner], ordered[0].identifier, owner, ordered))
    if not choices:
        return None
    _, _, _, owner, options = min(choices)
    return owner, options
