"""Characterize transport guarantees and track unmet protocol invariants."""

import unittest

from local_diagnosis import Agent
from transport_audit import AuditTransport, LegacyAuditNetwork, profile


def fixture(*, unavailable=(), drop=None, cap=12000, retries=2):
    network = AuditTransport(17, 0, cap, retries, unavailable, drop=drop)
    records = []
    agents = []
    for owner in range(3):
        def execute(requester, token, owner=owner):
            record = dict(owner=owner, requester=requester, token=token, value=1.0)
            records.append(record)
            return record

        offer = dict(id=owner, mu=[0.0, 1.0], sigma=1.0, bins=[[.5, .5]],
                     scope=['damage'])
        agent = Agent(owner, [.5, .5], [0, 1], offer, execute)
        agent.send = network.register(owner, agent.receive)
        agents.append(agent)
    return network, agents, records


class AuthorizationAuditTests(unittest.TestCase):
    def test_request_without_matching_owner_grant_is_rejected(self):
        network, (requester, owner, other), records = fixture()
        self.assertFalse(requester.send(1, 'request', 7))
        self.assertTrue(requester.send(1, 'reserve', [7, 100]))
        self.assertFalse(other.send(1, 'request', 7))
        self.assertFalse(requester.send(1, 'request', 8))
        self.assertEqual(owner.reservation, (0, 7, 100))
        self.assertEqual(records, [])
        self.assertEqual(profile(network.audit_events, network.bytes)['counts']['rejected'], 3)

    def test_ack_loss_and_fresh_request_id_do_not_repeat_one_token(self):
        def drop(packet):
            return packet['kind'] == 'ack' and packet['src'] == 1 and packet['attempt'] == 0

        network, (requester, owner, _), records = fixture(drop=drop)
        requester.send(1, 'query', [])
        requester.send(1, 'reserve', [7, 100])
        self.assertTrue(requester.send(1, 'request', 7))
        self.assertTrue(requester.send(1, 'request', 7))
        self.assertEqual(len(records), 1)
        self.assertEqual(len(requester.evidence), 1)
        self.assertGreater(network.duplicates, 0)
        counts = profile(network.audit_events, network.bytes)['counts']
        self.assertEqual(counts['duplicates_suppressed'], network.duplicates)

    def test_expiry_rejects_request_when_clock_advances(self):
        network, (requester, owner, _), records = fixture()
        self.assertTrue(requester.send(1, 'reserve', [7, 2]))
        owner.clock = 2
        self.assertFalse(requester.send(1, 'request', 7))
        self.assertFalse(requester.send(1, 'reserve', [8, 2]))
        self.assertEqual(records, [])
        self.assertEqual(profile(network.audit_events, network.bytes)['counts']['expired'], 2)

    def test_unavailable_owner_never_dispatches_a_reserve_or_request(self):
        network, (requester, owner, _), records = fixture(unavailable=(1,))
        requester.measure(1, 7)
        self.assertFalse(requester.send(1, 'request', 7))
        self.assertIsNone(owner.reservation)
        self.assertEqual(requester.evidence, {})
        self.assertEqual(records, [])
        self.assertTrue(all(event['outcome'] == 'unavailable' for event in network.audit_events))

    @unittest.expectedFailure
    def test_delayed_reservation_cannot_reopen_cancelled_grant(self):
        _, (requester, owner, _), _ = fixture()
        requester.send(1, 'reserve', [7, 100])
        requester.send(1, 'cancel', 7)
        self.assertIsNone(owner.reservation)
        requester.send(1, 'reserve', [7, 100])
        self.assertIsNone(owner.reservation)

    @unittest.expectedFailure
    def test_late_result_after_cancellation_cannot_change_posterior(self):
        # Simulate a result that was lost in flight, then arrives after cancel.
        network, (requester, owner, _), records = fixture(
            drop=lambda packet: packet['kind'] == 'result')
        requester.send(1, 'query', [])
        requester.measure(1, 7)
        self.assertEqual(len(records), 1)
        self.assertIsNone(owner.reservation)
        self.assertEqual(requester.evidence, {})
        before = requester.p.copy()
        network.drop = None
        owner.send(0, 'result', records[0])
        self.assertEqual(requester.p.tolist(), before.tolist())
        self.assertEqual(requester.evidence, {})

    @unittest.expectedFailure
    def test_lost_cancel_does_not_keep_later_token_locked_forever(self):
        _, (requester, owner, _), _ = fixture(
            drop=lambda packet: packet['kind'] == 'cancel')
        requester.send(1, 'query', [])
        requester.measure(1, 7)
        self.assertIn((1, 7), requester.evidence)
        requester.measure(1, 8)
        self.assertIn((1, 8), requester.evidence)


class AccountingAuditTests(unittest.TestCase):
    def test_legacy_delivery_returns_true_even_when_ack_blocked(self):
        legacy = LegacyAuditNetwork(17, 0, 20, 2)
        self.assertTrue(legacy.send(0, 1, 'request', 7))
        report = profile(legacy.audit_events, legacy.bytes)
        self.assertEqual(report['counts']['messages_delivered'], 1)
        self.assertEqual(report['counts']['acks_delivered'], 0)
        self.assertEqual(report['counts']['budget_blocked'], 1)

    def test_integrated_handler_runs_even_if_ack_never_arrives(self):
        network = AuditTransport(17, 0, 12000, 2, (), drop=lambda p: p['kind'] == 'ack')
        send = network.register(0, lambda packet: None)
        received = []
        network.register(1, received.append)
        self.assertFalse(send(1, 'example', 7))
        self.assertEqual(len(received), 1)
        self.assertEqual(network.last_status, 'processed')
        report = profile(network.audit_events, network.bytes)
        self.assertEqual(report['counts']['messages_delivered'], 3)
        self.assertEqual(report['counts']['acks_delivered'], 0)
        self.assertEqual(report['counts']['duplicates_suppressed'], 2)

    def test_bandwidth_blocks_attempts_without_wire_retransmissions(self):
        network, (source, _, _), _ = fixture(cap=1)
        self.assertFalse(source.send(1, 'request', 1))
        report = profile(network.audit_events, network.bytes)
        self.assertEqual(report['counts']['original_messages_attempted'], 1)
        self.assertEqual(report['counts']['retransmissions_attempted'], 2)
        self.assertEqual(report['counts']['retransmissions_on_wire'], 0)
        self.assertEqual(report['counts']['budget_blocked'], 3)
        self.assertEqual(sum(report['byte_groups'].values()), 0)
