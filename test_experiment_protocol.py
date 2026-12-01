import itertools
from pathlib import Path
import tempfile
import unittest

from experiment_protocol import (
    Clock, Credential, InjectedCrash, Investigator, MessageQueue, Owner,
    SimulatedActuator, Trust, command, digest, wire,
)


class Fixture:
    def __init__(self, path):
        self.owner_db = Path(path) / 'owner.sqlite'
        self.investigator_db = Path(path) / 'investigator.sqlite'
        self.old_key = Credential('owner', 'k1', b'simulation-test-secret-1')
        self.new_key = Credential('owner', 'k2', b'simulation-test-secret-2')
        self.trust = Trust(self.old_key, self.new_key)
        self.device = SimulatedActuator()
        self.allowed = True
        self.queue = MessageQueue()
        self.owner_clock = Clock(50)
        self.investigator_clock = Clock(700)
        self.owner = self.make_owner(self.old_key, create=True)
        self.investigator = self.make_investigator(create=True)

    def make_owner(self, credential, *, create=False):
        return Owner(self.owner_db, credential, 'sensor', self.owner_clock, self.device,
                     lambda op: self.allowed and op.capability == 'measure/v1', create=create)

    def make_investigator(self, *, create=False):
        return Investigator(self.investigator_db, 'researcher', 'installation',
                            self.investigator_clock, self.trust, create=create)

    def restart_owner(self, key=None):
        self.owner_clock = Clock()
        self.owner = self.make_owner(key or self.old_key)

    def restart_investigator(self):
        self.investigator_clock = Clock()
        self.investigator = self.make_investigator()

    def send_owner(self, message, *, fault=None):
        self.queue.send('researcher', 'owner', message)
        sender, _, queued = self.queue.take(-1)
        reply = self.owner.handle(sender, queued, fault=fault)
        self.queue.send('owner', 'researcher', reply)
        return self.queue.take(-1)[2]

    def prepare(self, slot='slot', *, wait=30):
        op = self.investigator.begin('owner', 'sensor', 'run', slot, spec='test/v1',
                                     capability='measure/v1', model='toy/v1', wait=wait)
        ticket = self.send_owner(command('ticket', op))
        reserve = self.investigator.reserve(op, ticket, 10)
        return op, reserve

    def ready(self, slot='slot', *, wait=30):
        op, reserve = self.prepare(slot, wait=wait)
        grant = self.send_owner(reserve)
        execute = self.investigator.grant(op, grant)
        return op, reserve, grant, execute


class CrashAndRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fx = Fixture(self.temp.name)

    def test_all_owner_crash_windows(self):
        cases = {
            'before_intent': ('ABORTED', 0, 0, False),
            'after_intent': ('UNCERTAIN', 0, 0, True),
            'during_invocation': ('UNCERTAIN', 1, 0, True),
            'after_invocation': ('UNCERTAIN', 1, 1, True),
            'before_seal_commit': ('UNCERTAIN', 1, 1, True),
            'after_seal': ('SEALED', 1, 1, False),
        }
        for boundary, (phase, invocations, completions, quarantine) in cases.items():
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as path:
                fx = Fixture(path)
                op, reserve, grant, execute = fx.ready()
                with self.assertRaisesRegex(InjectedCrash, boundary):
                    fx.send_owner(execute, fault=boundary)
                before = fx.owner.store.read()['operations'][op.identity]
                fx.restart_owner(fx.new_key)
                state = fx.owner.store.read()
                self.assertEqual(state['boot'], 2)
                self.assertEqual(state['high'], grant['body']['generation'])
                self.assertEqual(state['operations'][op.identity]['phase'], phase)
                self.assertEqual(bool(state['quarantine']), quarantine)
                self.assertIsNone(state['live'])
                repeated = fx.send_owner(execute)
                if phase == 'SEALED':
                    self.assertEqual(wire(repeated), wire(before['result']))
                    self.assertEqual(repeated['key_id'], 'k1')
                    self.assertEqual(fx.investigator.accept(op, repeated), 'ACCEPTED')
                else:
                    self.assertEqual(repeated['code'], phase)
                    self.assertEqual(repeated['execution'],
                                     'MAY_HAVE_STARTED' if quarantine else 'NEVER_STARTED')
                self.assertEqual(fx.send_owner(reserve)['code'], phase)
                self.assertEqual(len(fx.device.invocations), invocations)
                self.assertEqual(len(fx.device.completions), completions)
                if quarantine:
                    replacement, request = fx.prepare('other')
                    self.assertEqual(fx.send_owner(request)['code'], 'QUARANTINED')
                    if boundary == 'during_invocation':
                        self.assertFalse(fx.owner.reconcile())
                        fx.device.busy = False  # independent harness certifies quiescence
                    self.assertTrue(fx.owner.reconcile())
                    new_grant = fx.send_owner(request)
                    self.assertEqual(new_grant['body']['eid'], replacement.identity)
                    self.assertGreater(new_grant['body']['generation'], grant['body']['generation'])
                    self.assertEqual(fx.send_owner(execute)['code'], 'UNCERTAIN')

    def test_retransmission_before_durable_intent_can_start_same_boot(self):
        op, _, _, execute = self.fx.ready()
        with self.assertRaises(InjectedCrash):
            self.fx.send_owner(execute, fault='before_intent')
        self.assertEqual(self.fx.device.invocations, [])
        result = self.fx.send_owner(execute)
        self.assertEqual(self.fx.device.invocations, [op.identity])
        self.assertEqual(self.fx.send_owner(execute), result)

    def test_reset_downtime_ticket_and_reservation_replay(self):
        fx = self.fx
        _, reserve, old_grant, execute = fx.ready()
        _, old_ticket_request = fx.prepare('only-ticket')
        previous_owner = fx.owner
        # No owner transition observes elapsed time before the restart.
        fx.owner_clock.advance(100)
        fx.restart_owner()
        self.assertEqual(fx.owner_clock.now, 0)
        self.assertEqual(fx.send_owner(reserve)['code'], 'ABORTED')
        self.assertEqual(fx.send_owner(execute)['code'], 'ABORTED')
        self.assertEqual(fx.send_owner(old_ticket_request)['code'], 'ABORTED')
        _, _, new_grant, _ = fx.ready('replacement')
        self.assertGreater(new_grant['body']['generation'], old_grant['body']['generation'])
        self.assertNotEqual(new_grant['body']['boot'], old_grant['body']['boot'])
        self.assertEqual(previous_owner.handle('researcher', execute)['code'], 'STALE_OWNER')
        self.assertEqual(fx.device.invocations, [])

    def test_physical_state_can_disagree_with_clean_journal(self):
        fx = self.fx
        fx.device.busy = True
        fx.restart_owner()
        _, request = fx.prepare()
        self.assertEqual(fx.owner.store.read()['quarantine'], 'device_not_idle')
        self.assertEqual(fx.send_owner(request)['code'], 'QUARANTINED')
        self.assertFalse(fx.owner.reconcile())
        fx.device.busy = False
        self.assertTrue(fx.owner.reconcile())
        self.assertEqual(fx.send_owner(request)['kind'], 'grant')

    def test_investigator_crash_on_both_sides_of_evidence_transaction(self):
        for boundary, expected in (('before_apply_commit', .5), ('after_apply_commit', .75)):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as path:
                fx = Fixture(path)
                op, _, _, execute = fx.ready()
                result = fx.send_owner(execute)
                with self.assertRaisesRegex(InjectedCrash, boundary):
                    fx.investigator.accept(op, result, fault=boundary)
                fx.restart_investigator()
                self.assertEqual(fx.investigator.posterior('run'), expected)
                self.assertEqual(fx.investigator.accept(op, result),
                                 'INACTIVE' if expected == .5 else 'DUPLICATE')
                self.assertEqual(fx.investigator.posterior('run'), expected)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fx = Fixture(self.temp.name)

    def test_a1_delayed_reserve_and_cancel_cannot_reopen_or_replace_grant(self):
        fx = self.fx
        op, reserve, grant, execute = fx.ready()
        cancel = fx.investigator.retire(op)
        fx.queue.send('researcher', 'owner', reserve)
        self.assertEqual(fx.send_owner(cancel)['code'], 'CANCELLED')
        other, _, new_grant, _ = fx.ready('other')
        sender, _, delayed = fx.queue.take()
        self.assertEqual(fx.owner.handle(sender, delayed)['code'], 'CANCELLED')
        self.assertEqual(fx.send_owner(cancel)['code'], 'CANCELLED')
        self.assertEqual(fx.send_owner(execute)['code'], 'CANCELLED')
        self.assertEqual(fx.owner.store.read()['live'], other.identity)
        self.assertGreater(new_grant['body']['generation'], grant['body']['generation'])
        self.assertEqual(fx.device.invocations, [])

    def test_pregrant_cancel_beats_reordered_reserve(self):
        op, reserve = self.fx.prepare()
        cancel = self.fx.investigator.retire(op)
        self.assertEqual(self.fx.send_owner(cancel)['code'], 'CANCELLED')
        self.assertEqual(self.fx.send_owner(reserve)['code'], 'CANCELLED')

    def test_a2_delayed_result_after_cancel_cannot_change_posterior(self):
        fx = self.fx
        op, _, _, execute = fx.ready()
        result = fx.send_owner(execute)
        fx.queue.send('owner', 'researcher', result)
        cancel = fx.investigator.retire(op)
        self.assertEqual(fx.send_owner(cancel)['code'], 'SEALED')
        _, _, delayed = fx.queue.take()
        self.assertEqual(fx.investigator.accept(op, delayed), 'INACTIVE')
        self.assertEqual(fx.investigator.posterior('run'), .5)

    def test_race_preverified_result_rechecks_state_after_cancel(self):
        fx = self.fx
        op, _, _, execute = fx.ready()
        result = fx.send_owner(execute)

        def interleave():
            self.assertEqual(fx.investigator.store.read()['operations'][op.identity]['phase'],
                             'AWAIT_RESULT')
            self.assertIsNotNone(fx.investigator.retire(op))

        self.assertEqual(fx.investigator.accept(op, result, before_commit=interleave), 'INACTIVE')
        self.assertEqual(fx.investigator.posterior('run'), .5)

    def test_accept_wins_race_and_replay_has_no_second_effect(self):
        fx = self.fx
        op, _, _, execute = fx.ready()
        result = fx.send_owner(execute)
        self.assertEqual(fx.investigator.accept(op, result), 'ACCEPTED')
        self.assertIsNone(fx.investigator.retire(op))
        self.assertEqual(fx.investigator.accept(op, fx.send_owner(execute)), 'DUPLICATE')
        self.assertEqual(fx.investigator.posterior('run'), .75)
        self.assertEqual(fx.device.invocations, [op.identity])

    def test_a3_lost_cancel_releases_idle_grant_at_exact_deadline(self):
        fx = self.fx
        op, _, grant, execute = fx.ready()
        # Drop cancellation and all delivery/receipt information.
        fx.queue.send('researcher', 'owner', fx.investigator.retire(op))
        fx.queue.take()
        other, reserve = fx.prepare('other')
        self.assertEqual(fx.send_owner(reserve)['code'], 'BUSY')
        fx.owner_clock.advance(9)
        self.assertEqual(fx.send_owner(reserve)['code'], 'BUSY')
        fx.owner_clock.advance(1)
        replacement = fx.send_owner(reserve)
        self.assertEqual(replacement['body']['eid'], other.identity)
        self.assertGreater(replacement['body']['generation'], grant['body']['generation'])
        self.assertEqual(fx.send_owner(execute)['code'], 'EXPIRED')
        self.assertEqual(fx.device.invocations, [])

    def test_completion_at_owner_deadline_cannot_be_sealed(self):
        fx = self.fx
        op, _, _, execute = fx.ready()
        invoke = fx.device.invoke

        def complete_at_deadline(*args, **kwargs):
            result = invoke(*args, **kwargs)
            fx.owner_clock.advance(10)
            return result

        fx.device.invoke = complete_at_deadline
        reply = fx.send_owner(execute)
        self.assertEqual(reply['code'], 'UNCERTAIN')
        self.assertEqual(reply['reason'], 'deadline')
        self.assertEqual(fx.device.completions, [op.identity])
        self.assertIsNone(fx.owner.store.read()['live'])
        self.assertTrue(fx.owner.reconcile())
        self.assertEqual(fx.send_owner(execute)['code'], 'UNCERTAIN')
        self.assertEqual(fx.investigator.posterior('run'), .5)

    def test_result_generation_and_local_deadline_are_both_checked(self):
        fx = self.fx
        op, _, _, execute = fx.ready(wait=10)
        result = fx.send_owner(execute)
        for offset in (-1, 1):
            body = dict(result['body'], generation=result['body']['generation'] + offset)
            wrong = fx.old_key.sign('result', 'researcher', body)
            self.assertEqual(fx.investigator.accept(op, wrong), 'INVALID_PROVENANCE')
        fx.investigator_clock.advance(10)
        self.assertEqual(fx.investigator.accept(op, result), 'INACTIVE')
        self.assertEqual(fx.investigator.posterior('run'), .5)

    def test_authenticated_old_result_does_not_enter_replaced_slot(self):
        fx = self.fx
        first, _, _, execute = fx.ready()
        old_result = fx.send_owner(execute)
        second, _, _, execute = fx.ready()  # same run and slot, new operation
        new_result = fx.send_owner(execute)
        self.assertEqual(fx.investigator.accept(first, old_result), 'INACTIVE')
        self.assertEqual(fx.investigator.accept(second, new_result), 'ACCEPTED')
        self.assertEqual(fx.investigator.posterior('run'), .75)

    def test_competing_investigators_cannot_hold_two_live_grants(self):
        fx = self.fx
        first, _, grant, _ = fx.ready()
        second = Investigator(fx.investigator_db.with_name('other.sqlite'), 'other',
                              'installation', Clock(), fx.trust, create=True)
        op = second.begin('owner', 'sensor', 'run', 'slot', spec='test/v1',
                          capability='measure/v1', model='toy/v1', wait=30)
        ticket = fx.owner.handle('other', command('ticket', op))
        reserve = second.reserve(op, ticket, 10)
        self.assertEqual(fx.owner.handle('other', reserve)['code'], 'BUSY')
        self.assertEqual(fx.owner.store.read()['live'], first.identity)
        fx.owner_clock.advance(10)
        replacement = fx.owner.handle('other', reserve)
        self.assertEqual(replacement['body']['generation'], grant['body']['generation'] + 1)
        self.assertEqual(fx.owner.store.read()['live'], op.identity)

    def test_requester_and_current_authorization_gate_execution(self):
        fx = self.fx
        op, _, _, execute = fx.ready()
        self.assertEqual(fx.owner.handle('other', execute)['code'], 'FORBIDDEN')
        fx.allowed = False
        self.assertEqual(fx.send_owner(execute)['code'], 'FORBIDDEN')
        self.assertEqual(fx.device.invocations, [])
        self.assertEqual(fx.send_owner(fx.investigator.retire(op))['code'], 'CANCELLED')

    def test_authentication_rotation_and_tampered_result(self):
        fx = self.fx
        op, _, grant, execute = fx.ready()
        result = fx.send_owner(execute)
        tampered = dict(result, body=dict(result['body'], execute_digest='different'))
        self.assertEqual(fx.investigator.accept(op, tampered), 'INVALID_AUTH_OR_BINDING')
        wrong_key = fx.new_key.sign('result', 'researcher', result['body'])
        self.assertEqual(fx.investigator.accept(op, wrong_key), 'INVALID_PROVENANCE')
        fx.restart_owner(fx.new_key)
        self.assertEqual(fx.send_owner(command('status', op)), result)
        fx.investigator.trust = Trust(fx.new_key)
        self.assertEqual(fx.investigator.accept(op, result), 'INVALID_AUTH_OR_BINDING')
        fx.investigator.trust = fx.trust
        self.assertEqual(fx.investigator.accept(op, result), 'ACCEPTED')
        new_op, _, new_grant, _ = fx.ready('other')
        self.assertEqual(new_grant['key_id'], 'k2')
        self.assertEqual(new_grant['body']['eid'], new_op.identity)
        self.assertNotEqual(grant['body']['boot'], new_grant['body']['boot'])
        entry = fx.investigator.store.read()['evidence'][0]
        self.assertEqual(entry['result_digest'], digest(result))
        self.assertEqual(entry['envelope']['body']['grant_digest'], digest(grant))

    def test_verified_result_is_snapshotted_before_interleaving(self):
        fx = self.fx
        op, _, _, execute = fx.ready()
        result = fx.send_owner(execute)

        def mutate_caller_object():
            measurement = result['body']['measurement']
            measurement['value'] = 0
            result['body']['content_digest'] = digest(measurement)

        self.assertEqual(fx.investigator.accept(op, result, before_commit=mutate_caller_object),
                         'ACCEPTED')
        self.assertEqual(fx.investigator.posterior('run'), .75)

    def test_same_measurement_is_not_counted_twice_and_conflicts_are_rejected(self):
        fx = self.fx
        fx.device.measurement = {'id': 'static', 'value': 1}
        for slot, expect in (('first', 'ACCEPTED'), ('second', 'DUPLICATE'), ('third', 'CONFLICT')):
            with self.subTest(slot=slot):
                op, _, _, execute = fx.ready(slot)
                if slot == 'third':
                    fx.device.measurement = {'id': 'static', 'value': 0}
                self.assertEqual(fx.investigator.accept(op, fx.send_owner(execute)), expect)
        self.assertEqual(fx.investigator.posterior('run'), .75)

    def test_all_orders_of_cancel_and_duplicate_execute(self):
        for order in sorted(set(itertools.permutations(('cancel', 'execute', 'execute')))):
            with self.subTest(order=order), tempfile.TemporaryDirectory() as path:
                fx = Fixture(path)
                op, _, _, execute = fx.ready()
                messages = {'execute': execute, 'cancel': fx.investigator.retire(op)}
                for kind in order:
                    fx.queue.send('researcher', 'owner', messages[kind])
                while fx.queue.pending:
                    sender, _, packet = fx.queue.take()
                    reply = fx.owner.handle(sender, packet)
                    if reply['kind'] == 'result':
                        self.assertEqual(fx.investigator.accept(op, reply), 'INACTIVE')
                self.assertEqual(len(fx.device.invocations), int(order[0] == 'execute'))
                self.assertEqual(fx.investigator.posterior('run'), .5)
