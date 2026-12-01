"""Observe the checkpoint transports without altering their protocol decisions."""

from collections import Counter, defaultdict
import json

from integrated import Network
from transport import Transport


class LegacyAuditNetwork(Network):
    """Recover the ACK path omitted from Network.events using actual RNG calls."""

    def __init__(self, *args):
        super().__init__(*args)
        self.audit_events = []
        self._message_id = 0

    def send(self, src, dst, kind, payload):
        self._message_id += 1
        before = len(self.events)
        used = self.bytes
        size = len(json.dumps([src, dst, kind, payload], separators=(',', ':')).encode())
        draws = []
        original_random = self.rng.random

        def record_random():
            value = original_random()
            draws.append(value)
            return value

        self.rng.random = record_random
        try:
            result = super().send(src, dst, kind, payload)
        finally:
            del self.rng.random

        samples = iter(draws)
        accepted = False
        for _, _, _, attempt, delivered in self.events[before:]:
            assert delivered == (next(samples) >= self.loss)
            used += size
            status = 'loss'
            if delivered:
                status = 'legacy_repeat' if accepted else 'accepted'
                accepted = True
            self._record(src, dst, kind, attempt, size, status)
            if not delivered:
                continue
            if used + 12 > self.cap:
                self._record(dst, src, 'ack', attempt, 0, 'budget')
                break
            used += 12
            acked = next(samples) >= self.loss
            self._record(dst, src, 'ack', attempt, 12, 'delivered' if acked else 'loss')
        else:
            attempts = len(self.events) - before
            confirmed = bool(attempts and self.audit_events[-1]['outcome'] == 'delivered')
            if not confirmed and attempts <= self.retries and used + size > self.cap:
                self._record(src, dst, kind, attempts, 0, 'budget')
        assert next(samples, None) is None and used == self.bytes
        return result

    def _record(self, src, dst, kind, attempt, charged, outcome):
        self.audit_events.append({
            'packet': dict(id=self._message_id, src=src, dst=dst, kind=kind, attempt=attempt),
            'charged': charged, 'outcome': outcome,
        })


class AuditTransport(Transport):
    """Label physical delivery, handler disposition, and deduplication separately."""

    def __init__(self, *args, drop=None, padding=0):
        super().__init__(*args, drop=drop)
        self.audit_events = []
        self.padding = padding

    def _packet(self, packet):
        duplicate = packet['id'] in self._seen
        wire = dict(packet, audit_padding='x' * self.padding) if self.padding else packet
        delivered = super()._packet(wire)
        event = self.events[-1]
        outcome = event['status']
        if delivered and packet['kind'] != 'ack':
            outcome = 'duplicate' if duplicate else 'accepted'
        self.audit_events.append({
            'packet': {key: packet[key] for key in ('id', 'src', 'dst', 'kind', 'attempt')},
            'charged': event['charged'], 'outcome': outcome,
        })
        return delivered

    def register(self, address, handler):
        def observe(packet):
            event = self.audit_events[-1]
            agent = getattr(handler, '__self__', None)
            reason = rejection_reason(agent, packet)
            result = None
            try:
                result = handler(packet)
            except (ValueError, KeyError, TypeError):
                event['outcome'] = 'rejected'
                raise
            if result is False:
                event['outcome'] = reason
            return result

        return super().register(address, observe)


def rejection_reason(agent, packet):
    if agent is None or not hasattr(agent, 'clock'):
        return 'rejected'
    kind, payload = packet['kind'], packet['payload']
    if kind == 'reserve' and isinstance(payload, list) and len(payload) == 2:
        token, expiry = payload
        if isinstance(expiry, (int, float)) and expiry <= agent.clock:
            return 'expired'
        if (agent.reservation and agent.reservation[2] > agent.clock
                and agent.reservation[:2] != (packet['src'], token)):
            return 'reservation_conflict'
    if kind == 'request' and agent.reservation:
        if agent.reservation[:2] == (packet['src'], payload) and agent.reservation[2] <= agent.clock:
            return 'expired'
    return 'rejected'


def profile(events, expected_bytes):
    counts = Counter(dict.fromkeys((
        'original_messages_attempted', 'original_messages_on_wire', 'messages_delivered',
        'acks_delivered', 'retransmissions_attempted', 'retransmissions_on_wire',
        'retransmissions_delivered', 'duplicates_suppressed', 'legacy_repeat_deliveries',
        'budget_blocked', 'expired', 'rejected', 'reservation_conflicts',
    ), 0))
    by_kind, by_outcome = Counter(), Counter()
    logical = defaultdict(set)
    logical_kind = {}
    useful = {'accepted', 'delivered'}
    failed = {'loss', 'unavailable', 'rejected', 'expired', 'reservation_conflict'}
    for event in events:
        packet, outcome, size = event['packet'], event['outcome'], event['charged']
        by_kind[packet['kind']] += size
        by_outcome[outcome] += size
        ack = packet['kind'] == 'ack'
        logical[packet['id']].add((ack, outcome))
        if not ack:
            logical_kind[packet['id']] = packet['kind']
        delivered = outcome not in {'budget', 'loss', 'unavailable'}
        if ack:
            counts['acks_delivered'] += delivered
        elif packet['attempt']:
            counts['retransmissions_attempted'] += 1
            counts['retransmissions_on_wire'] += outcome != 'budget'
            counts['retransmissions_delivered'] += delivered
        else:
            counts['original_messages_attempted'] += 1
            counts['original_messages_on_wire'] += outcome != 'budget'
        counts['messages_delivered'] += delivered and not ack
        counts['duplicates_suppressed'] += outcome == 'duplicate'
        counts['legacy_repeat_deliveries'] += outcome == 'legacy_repeat'
        counts['budget_blocked'] += outcome == 'budget'
        counts['expired'] += outcome == 'expired'
        counts['rejected'] += outcome in {'rejected', 'reservation_conflict'}
        counts['reservation_conflicts'] += outcome == 'reservation_conflict'

    by_logical_outcome = defaultdict(Counter)
    for message_id, outcomes in logical.items():
        if (True, 'delivered') in outcomes:
            disposition = 'ack_confirmed'
        elif (False, 'accepted') in outcomes:
            disposition = 'accepted_without_ack'
        else:
            disposition = 'never_accepted'
        by_logical_outcome[logical_kind[message_id]][disposition] += 1

    # Useful is transport-level progress, not causal value to the diagnosis.
    groups = {
        'useful': sum(by_outcome[k] for k in useful),
        'unsuccessful': sum(by_outcome[k] for k in failed),
        'duplicate_delivery': by_outcome['duplicate'] + by_outcome['legacy_repeat'],
    }
    assert sum(groups.values()) == sum(by_kind.values()) == expected_bytes
    return dict(counts=counts, bytes_by_type=by_kind, bytes_by_outcome=by_outcome,
                byte_groups=groups, logical_outcomes_by_type=dict(by_logical_outcome))
