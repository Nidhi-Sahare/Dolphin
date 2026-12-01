"""Adversarial observations against the pinned simulator, including known gaps."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import random
import shutil
import sqlite3
import sys
import tempfile
from threading import Barrier, Event
import unittest

from experiment_protocol import Clock, Credential, Investigator, Owner, SimulatedActuator, command, digest
from protocol_stress import INVESTIGATOR_CUTS, OWNER_CUTS, probe
from test_experiment_protocol import Fixture


SEED = 42182


def process_observations():
    observations = []
    for cut in OWNER_CUTS + INVESTIGATOR_CUTS:
        with tempfile.TemporaryDirectory() as directory:
            observations.append(probe(Path(directory), cut))
    return observations


def concurrent_races():
    traces = []
    for order in ('retire_first', 'accept_first', 'race'):
        with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(2) as pool:
            fx = Fixture(directory)
            op, _, _, execute = fx.ready()
            result = fx.send_owner(execute)
            barrier = Barrier(2, timeout=5)
            accepted, retired = Event(), Event()

            def accept():
                def interleave():
                    barrier.wait()
                    if order == 'retire_first' and not retired.wait(5):
                        raise TimeoutError(order)
                code = fx.investigator.accept(op, result, before_commit=interleave)
                accepted.set()
                return code

            def cancel():
                barrier.wait()
                if order == 'accept_first' and not accepted.wait(5):
                    raise TimeoutError(order)
                code = fx.investigator.retire(op)
                retired.set()
                return code is not None

            first, second = pool.submit(accept), pool.submit(cancel)
            traces.append(dict(order=order, accept=first.result(timeout=10),
                               cancel=second.result(timeout=10),
                               posterior=fx.investigator.posterior('run'),
                               phase=fx.investigator.store.read()['operations'][op.identity]['phase']))
    return traces


def duplicate_and_compete():
    with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(8) as pool:
        fx = Fixture(directory)
        first, first_reserve = fx.prepare()
        other = Investigator(Path(directory) / 'other.sqlite', 'other', 'installation',
                             Clock(), fx.trust, create=True)
        second = other.begin('owner', 'sensor', 'run', 'slot', spec='test/v1',
                             capability='measure/v1', model='toy/v1', wait=30)
        ticket = fx.owner.handle('other', command('ticket', second))
        second_reserve = other.reserve(second, ticket, 10)
        start = Barrier(2, timeout=5)

        def reserve(sender, request):
            start.wait()
            return fx.owner.handle(sender, request)

        a = pool.submit(reserve, 'researcher', first_reserve)
        b = pool.submit(reserve, 'other', second_reserve)
        replies = [a.result(timeout=10), b.result(timeout=10)]
        index = next(i for i, reply in enumerate(replies) if reply['kind'] == 'grant')
        inv, op = [(fx.investigator, first), (other, second)][index]
        execute = inv.grant(op, replies[index])
        barrier = Barrier(8, timeout=5)

        def duplicate(_):
            barrier.wait()
            response = fx.owner.handle(op.investigator, execute)
            return response.get('code', response['kind'])

        outcomes = sorted(pool.map(duplicate, range(8)))
        return {'competing_outcomes': sorted(r.get('code', r['kind']) for r in replies),
                'execute_replies': outcomes, 'invocations': len(fx.device.invocations)}


def concurrent_old_cancel():
    with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(3) as pool:
        fx = Fixture(directory)
        old, old_reserve, _, _ = fx.ready()
        cancel = fx.investigator.retire(old)
        fx.owner_clock.advance(10)
        fresh, _, _, execute = fx.ready()
        barrier = Barrier(3, timeout=5)

        def send(message):
            barrier.wait()
            reply = fx.owner.handle('researcher', message)
            return reply.get('code', reply['kind'])

        replies = list(pool.map(send, (cancel, old_reserve, execute)))
        return {'replies': replies, 'only_new_invoked': fx.device.invocations == [fresh.identity],
                'old_phase': fx.owner.store.read()['operations'][old.identity]['phase']}


def reorder_traces(seed=SEED, count=24):
    rng = random.Random(seed)
    traces = []
    for index in range(count):
        order = ['old_reserve', 'old_execute', 'old_cancel', 'new_execute', 'new_execute']
        rng.shuffle(order)
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            old, old_reserve, _, old_execute = fx.ready()
            old_cancel = fx.investigator.retire(old)
            # Some schedules lose the cancel and use expiry; others reach a new boot.
            condition = index % 3
            if condition == 0:
                fx.send_owner(old_cancel)
            elif condition == 1:
                fx.owner_clock.advance(10)
            else:
                fx.restart_owner()
            new, _, grant, new_execute = fx.ready()
            packets = dict(old_reserve=old_reserve, old_execute=old_execute, old_cancel=old_cancel,
                           new_execute=new_execute)
            events = []
            for name in order:
                fx.queue.send('researcher', 'owner', packets[name])
            while fx.queue.pending:
                sender, _, packet = fx.queue.take()
                reply = fx.owner.handle(sender, packet)
                events.append(reply.get('code', reply['kind']))
            rows = fx.owner.store.read()['operations']
            traces.append(dict(index=index, schedule=order, prerequisite=condition, replies=events,
                               old_phase=rows[old.identity]['phase'], new_phase=rows[new.identity]['phase'],
                               new_generation=grant['body']['generation'],
                               old_invocations=fx.device.invocations.count(old.identity),
                               new_invocations=fx.device.invocations.count(new.identity)))
    return traces


def rollback_observation():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        backup = Path(directory) / 'older.sqlite'
        shutil.copyfile(fx.owner_db, backup)
        fx.restart_owner()
        op, reserve, grant, execute = fx.ready()
        fx.send_owner(execute)
        before = fx.owner.store.read()
        shutil.copyfile(backup, fx.owner_db)
        fx.restart_owner()
        ticket = fx.send_owner(command('ticket', op))
        replayed_grant = fx.send_owner(reserve)
        result = fx.send_owner(execute)
        return dict(boot_before=before['boot'], boot_after=fx.owner.boot,
                    generation=grant['body']['generation'], same_ticket=ticket == reserve['ticket'],
                    same_grant=replayed_grant == grant, reply=result['kind'],
                    invocations=fx.device.invocations.count(op.identity))


def corrupt_observations():
    rows = []
    for kind in ('missing', 'truncated', 'bad_json', 'valid_json_bad_fence'):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            _, _, prior, execute = fx.ready()
            fx.send_owner(execute)
            if kind == 'missing':
                fx.owner_db.unlink()
            elif kind == 'truncated':
                fx.owner_db.write_bytes(fx.owner_db.read_bytes()[:512])
            elif kind == 'bad_json':
                with sqlite3.connect(fx.owner_db) as db:
                    db.execute("UPDATE state SET body='{'")
            else:
                with fx.owner.store.update() as state:
                    state['high'] = 0
            try:
                fx.restart_owner()
            except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
                rows.append(dict(case=kind, refused=type(error).__name__))
            else:
                _, _, new, _ = fx.ready('new')
                rows.append(dict(case=kind, boot=fx.owner.boot, prior=prior['body']['generation'],
                                 new=new['body']['generation']))
    return rows


def authentication_observations():
    results = {}
    for case in ('outsider', 'shared_verifier', 'revoked_before', 'revoked_inflight',
                 'requester_revoked_after_seal', 'rotation'):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            op, _, grant, execute = fx.ready()
            if case in ('outsider', 'shared_verifier'):
                # Local trust-boundary probe: compare unknown and already provisioned keys.
                body = dict(operation=execute['operation'], eid=op.identity,
                            boot=grant['body']['boot'], generation=grant['body']['generation'],
                            grant_digest=digest(grant), execute_digest=digest(execute),
                            dispatched=50, completed=50, measurement={'id': 'fixture-only', 'value': 1})
                body.update(content_digest=digest(body['measurement']))
                key = (Credential('owner', 'k1', b'unprovisioned-test-key') if case == 'outsider'
                       else fx.trust.keys[('owner', 'k1')])
                result = key.sign('result', 'researcher', body)
            else:
                result = fx.send_owner(execute)
            hook = None
            if case == 'revoked_before':
                fx.investigator.trust.keys.pop(('owner', 'k1'))
            elif case == 'revoked_inflight':
                hook = lambda: fx.investigator.trust.keys.pop(('owner', 'k1'))
            elif case == 'requester_revoked_after_seal':
                fx.allowed = False
            elif case == 'rotation':
                fx.restart_owner(fx.new_key)
                assert fx.send_owner(command('status', op)) == result
            verdict = fx.investigator.accept(op, result, before_commit=hook)
            results[case] = dict(verdict=verdict, starts=len(fx.device.invocations),
                                 posterior=fx.investigator.posterior('run'))
    return results


def clocks_and_resources():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        _, _, _, _ = fx.ready()
        _, reserve = fx.prepare('contender')
        stalled = [fx.send_owner(reserve)['code'] for _ in range(5)]
        fx.owner.clock = Clock()  # inject discontinuity within the same incarnation
        discontinuity = fx.send_owner(reserve)['code']
        fx.restart_owner()
        _, post_restart_request = fx.prepare('clock-restart')
        after_clock_restart = fx.send_owner(post_restart_request)['code']
        assert fx.owner.reconcile()

        alt_key = Credential('other-owner', 'k1', b'independent-test-owner')
        fx.investigator.trust.keys[(alt_key.owner, alt_key.key_id)] = alt_key
        alternate = Owner(Path(directory) / 'alt.sqlite', alt_key, 'second-sensor', Clock(),
                          SimulatedActuator(), lambda op: True, create=True)
        main, _, main_grant, main_execute = fx.ready('first-owner')
        op = fx.investigator.begin('other-owner', 'second-sensor', 'run', 'second-owner',
                                   spec='test/v1', capability='measure/v1', model='toy/v1', wait=30)
        ticket = alternate.handle('researcher', command('ticket', op))
        reserve_2 = fx.investigator.reserve(op, ticket, 10)
        against_wrong_owner = fx.send_owner(reserve_2)['code']
        grant = alternate.handle('researcher', reserve_2)
        execute = fx.investigator.grant(op, grant)
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(fx.owner.handle, 'researcher', main_execute)
            b = pool.submit(alternate.handle, 'researcher', execute)
            result_a, result_b = a.result(timeout=10), b.result(timeout=10)
        return dict(stalled=stalled, discontinuity=discontinuity, after_clock_restart=after_clock_restart,
                    wrong_owner=against_wrong_owner,
                    independent_generations=[main_grant['body']['generation'], grant['body']['generation']],
                    acceptance=[fx.investigator.accept(main, result_a), fx.investigator.accept(op, result_b)],
                    posterior=fx.investigator.posterior('run'))


def run_observations():
    return dict(schema=1, seed=SEED, python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
                subprocess=process_observations(), concurrent_races=concurrent_races(),
                duplicate_and_compete=duplicate_and_compete(), concurrent_old_cancel=concurrent_old_cancel(),
                message_schedules=reorder_traces(),
                rollback=rollback_observation(), corruption=corrupt_observations(),
                authentication=authentication_observations(), clocks_resources=clocks_and_resources())


class StressTests(unittest.TestCase):
    def test_real_sigkill_at_durable_and_external_action_boundaries(self):
        expected = {'before_intent': ('ABORTED', 0), 'after_intent': ('UNCERTAIN', 0),
                    'during_invocation': ('UNCERTAIN', 1), 'after_invocation': ('UNCERTAIN', 2),
                    'before_seal_commit': ('UNCERTAIN', 2), 'seal_hot_journal': ('UNCERTAIN', 2),
                    'after_seal': ('SEALED', 2)}
        by_cut = {}
        for row in process_observations():
            cut = row['cut']
            by_cut[cut] = row
            with self.subTest(cut=cut):
                self.assertEqual(row['worker_exit'], -9, row)
                self.assertEqual(row['device_before_replay'], row['device_after_replay'], row)
                if cut in expected:
                    phase, events = expected[cut]
                    self.assertEqual((row['owner_phase'], len(row['device_after_replay'])),
                                     (phase, events), row)
                    self.assertEqual(row['owner_quarantine'], phase == 'UNCERTAIN', row)
                if row['owner_quarantine']:
                    self.assertEqual(row['reconcile_trace'],
                                     ['QUARANTINED', cut != 'during_invocation', True, 'grant',
                                      'UNCERTAIN'], row)
                self.assertEqual(row['investigator_posterior'], .75 if cut == 'after_apply_commit' else .5, row)
        checks = {'ticket': ('second_owner_pre', 'TICKET'), 'grant': ('second_owner_pre', 'GRANTED'),
                  'reserve': ('second_ticket_persisted', True),
                  'ready_execute': ('second_investigator_pre', 'AWAIT_RESULT'),
                  'owner_boot': ('owner_boot_before', 2), 'investigator_boot': ('investigator_boot_before', 2),
                  'begin': ('investigator_sequence_before', 2), 'retire': ('investigator_pre_phase', 'RETIRED'),
                  'owner_cancel': ('owner_phase', 'CANCELLED'), 'owner_expire': ('owner_phase', 'EXPIRED'),
                  'reconcile': ('owner_quarantine', False), 'after_seal': ('same_result', True)}
        self.assertGreater(by_cut['seal_hot_journal']['first_database_reads']['owner']['preopen_journal_bytes'], 0)
        self.assertGreater(by_cut['apply_hot_journal']['first_database_reads']['investigator']['preopen_journal_bytes'], 0)
        for cut, (field, value) in checks.items():
            self.assertEqual(by_cut[cut][field], value, by_cut[cut])

    def test_concurrent_acceptance_and_retirement_linearize(self):
        for row in concurrent_races():
            applied = row['accept'] == 'ACCEPTED'
            self.assertEqual(row['phase'], 'ACCEPTED' if applied else 'RETIRED', row)
            self.assertEqual(row['posterior'], .75 if applied else .5, row)
            self.assertNotEqual(row['cancel'], applied, row)
            if row['order'] != 'race':
                self.assertEqual(applied, row['order'] == 'accept_first', row)

    def test_simultaneous_reservations_and_eight_duplicate_executes(self):
        result = duplicate_and_compete()
        self.assertEqual(result['competing_outcomes'], ['BUSY', 'grant'], result)
        self.assertEqual(result['invocations'], 1, result)
        self.assertIn('result', result['execute_replies'], result)
        self.assertLessEqual(set(result['execute_replies']), {'result', 'INTENT'}, result)

    def test_concurrent_old_cancel_and_reserve_cannot_cancel_new_execution(self):
        row = concurrent_old_cancel()
        self.assertEqual(row, {'replies': ['EXPIRED', 'EXPIRED', 'result'],
                               'only_new_invoked': True, 'old_phase': 'EXPIRED'})

    def test_seeded_replays_do_not_resurrect_grants(self):
        for row in reorder_traces():
            self.assertIn(row['old_phase'], ('EXPIRED', 'CANCELLED', 'ABORTED'), row)
            self.assertEqual((row['old_invocations'], row['new_invocations'], row['new_phase']),
                             (0, 1, 'SEALED'), row)

    def test_rollback_counterexample_is_visible(self):
        row = rollback_observation()
        self.assertTrue(row['same_grant'], row)
        self.assertEqual(row['invocations'], 2, row)  # known violation outside baseline storage assumptions

    def test_corrupt_storage_and_semantic_corruption_are_distinguished(self):
        rows = corrupt_observations()
        self.assertTrue(all('refused' in row for row in rows[:3]), rows)
        self.assertEqual(rows[-1]['new'], rows[-1]['prior'], rows)  # no authenticated high-water mark

    def test_authentication_limits_and_revocation_counterexample(self):
        rows = authentication_observations()
        self.assertEqual(rows['outsider']['verdict'], 'INVALID_AUTH_OR_BINDING', rows)
        self.assertEqual(rows['shared_verifier'], dict(verdict='ACCEPTED', starts=0, posterior=.75), rows)
        self.assertEqual(rows['revoked_before']['verdict'], 'INVALID_AUTH_OR_BINDING', rows)
        self.assertEqual(rows['revoked_inflight']['verdict'], 'ACCEPTED', rows)  # pre-check raced revocation
        self.assertEqual(rows['requester_revoked_after_seal']['verdict'], 'ACCEPTED', rows)
        self.assertEqual(rows['rotation']['verdict'], 'ACCEPTED', rows)

    def test_clock_progress_and_multiple_owners(self):
        results = clocks_and_resources()
        self.assertEqual(results['stalled'], ['BUSY'] * 5, results)
        self.assertEqual(results['discontinuity'], 'STALE_OWNER', results)
        self.assertEqual(results['after_clock_restart'], 'QUARANTINED', results)
        self.assertEqual(results['wrong_owner'], 'FORBIDDEN', results)
        self.assertEqual(results['acceptance'], ['ACCEPTED', 'ACCEPTED'], results)
        self.assertAlmostEqual(results['posterior'], .9)
