"""Repaired-profile blocker regressions and bounded stress cases."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Barrier
import unittest

import experiment_protocol as legacy
import experiment_durability as durability
from durability_stress import CUTS, SEED, Fixture, crash_probe, schedules


def rollback_observation():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        _, _, _, execute = fx.ready()
        saved = Path(directory) / 'previous.sqlite'
        shutil.copyfile(fx.owner_db, saved)
        applied = fx.send(execute)
        op = legacy.Operation(**execute['operation'])
        with fx.authority.store.connect() as database:
            claims_before = json.loads(database.execute('SELECT body FROM state').fetchone()[0])['claims']
        shutil.copyfile(saved, fx.owner_db)
        observations = {}
        for name, action in (
            ('startup', lambda: fx.open_owner(authority=fx.open_authority())),
            ('old_worker', lambda: fx.send(execute)),
            ('actuator_boundary', lambda: fx.authority.dispatch(op, fx.owner.boot, fx.device)),
        ):
            try:
                action()
            except (durability.Quarantined, durability.StaleExecution) as error:
                observations[name] = {'exception': type(error).__name__, 'reason': str(error)}
            else:
                observations[name] = {'unexpected_success': True}
        return dict(initial=applied['kind'], observations=observations, starts=len(fx.device.invocations),
                    claims=len(claims_before),
                    quarantine_latched=bool(fx.authority.store.read()['quarantine']))


def corrupt_observation():
    traces = []
    for case in ('decrease_generation', 'missing_grant', 'bad_intent', 'incarnation_mismatch',
                 'missing_claim', 'ghost_live', 'extra_schema', 'bad_file'):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            op, _, _, execute = fx.ready()
            fx.send(execute)
            snapshot = fx.owner.store.read()
            claims = fx.authority.store.read()['claims']
            row = snapshot['operations'][op.identity]
            mutate = {
                'decrease_generation': lambda: snapshot.update(high=0),
                'missing_grant': lambda: row.pop('grant'),
                'bad_intent': lambda: row.update(execute_digest='broken'),
                'incarnation_mismatch': lambda: snapshot.update(boot=snapshot['boot'] + 1),
                'missing_claim': lambda: claims.pop(op.identity),
                'ghost_live': lambda: snapshot.update(live=op.identity),
            }
            if case in mutate:
                mutate[case]()
                with sqlite3.connect(fx.owner_db) as database:
                    database.execute('UPDATE state SET body=?', (legacy.wire(snapshot).decode(),))
                # Probe the semantic checker independent of the witness rejection.
                try:
                    durability.validate_history(snapshot, ['owner', 'sensor'], claims)
                except durability.Quarantined as error:
                    semantic = str(error)
                else:
                    semantic = None
                if case == 'missing_claim':
                    with fx.authority.store.update() as authority:
                        authority['claims'] = claims
            elif case == 'extra_schema':
                semantic = None
                with sqlite3.connect(fx.owner_db) as database:
                    database.execute('CREATE TABLE unexpected (id INTEGER)')
            else:
                semantic = None
                fx.owner_db.write_bytes(fx.owner_db.read_bytes()[:512])
            try:
                fx.open_owner()
            except durability.Quarantined as error:
                startup = str(error)
            else:
                startup = None
            traces.append(dict(case=case, startup=startup, semantic=semantic,
                               starts=len(fx.device.invocations)))
    return traces


def process_observations():
    rows = []
    for cut in CUTS:
        with tempfile.TemporaryDirectory() as directory:
            rows.append(crash_probe(Path(directory), cut))
    return rows



def concurrent_duplicate_observation():
    with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(8) as pool:
        fx = Fixture(directory)
        _, _, _, execute = fx.ready()
        gate = Barrier(8, timeout=5)

        def execute_again(_):
            gate.wait()
            reply = fx.send(execute)
            return reply.get('code', reply['kind'])

        replies = sorted(pool.map(execute_again, range(8)))
        return dict(replies=replies, claims=len(fx.authority.store.read()['claims']),
                    starts=len(fx.device.invocations))


def shared_rollback_boundary():
    """Confirm the local two-store model cannot detect rollback of both stores."""
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        _, _, _, execute = fx.ready()
        saved_owner = Path(directory) / 'old-owner.sqlite'
        saved_authority = Path(directory) / 'old-authority.sqlite'
        shutil.copyfile(fx.owner_db, saved_owner)
        shutil.copyfile(fx.authority_db, saved_authority)
        fx.send(execute)
        # Model a coordinated reset visible to an already-running worker.
        shutil.copyfile(saved_owner, fx.owner_db)
        shutil.copyfile(saved_authority, fx.authority_db)
        replay = fx.send(execute)
        return dict(replay=replay['kind'], starts=len(fx.device.invocations),
                    violates_independent_history_assumption=True)



def ordinary_restart():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        _, _, grant, execute = fx.ready()
        sealed = fx.send(execute)
        fx.owner = fx.open_owner(authority=fx.open_authority())
        replay = fx.send(execute)
        _, _, newer, _ = fx.ready('second')
        return dict(before=[grant['body']['boot'], grant['body']['generation']],
                    after=[newer['body']['boot'], newer['body']['generation']],
                    cached_result_unchanged=sealed == replay, starts=len(fx.device.invocations))


def observations():
    return dict(schema=1, baseline='b3cffd0bff466e3e46a3ef1f29afd98662004177',
                sqlite=sqlite3.sqlite_version, seed=SEED, rollback=rollback_observation(),
                normal_restart=ordinary_restart(),
                corrupt=corrupt_observation(), process=process_observations(), schedules=schedules(),
                concurrent_duplicates=concurrent_duplicate_observation(),
                coordinated_rollback_limit=shared_rollback_boundary())


class DurabilityTests(unittest.TestCase):
    def test_readable_inconsistent_owner_history_and_bad_schema_are_quarantined(self):
        rows = corrupt_observation()
        for row in rows:
            with self.subTest(case=row['case']):
                self.assertIsNotNone(row['startup'], row)
                self.assertEqual(row['starts'], 1, row)
                if row['case'] not in ('extra_schema', 'bad_file'):
                    self.assertIsNotNone(row['semantic'], row)

    def test_restored_snapshot_cannot_repeat_execution_at_startup_or_actuator(self):
        row = rollback_observation()
        self.assertEqual((row['initial'], row['starts'], row['claims']), ('result', 1, 1), row)
        self.assertTrue(row['quarantine_latched'], row)
        self.assertEqual({k: v['exception'] for k, v in row['observations'].items()},
                         {'startup': 'Quarantined', 'old_worker': 'Quarantined',
                          'actuator_boundary': 'StaleExecution'}, row)

    def test_intact_restart_preserves_generation_high_water_mark_and_seal(self):
        self.assertEqual(ordinary_restart(), {'before': [1, 1], 'after': [2, 2],
                                              'cached_result_unchanged': True, 'starts': 1})

    def test_concurrent_duplicates_claim_once(self):
        row = concurrent_duplicate_observation()
        self.assertEqual((row['starts'], row['claims']), (1, 1), row)
        self.assertIn('result', row['replies'], row)
        self.assertLessEqual(set(row['replies']), {'result', 'INTENT'}, row)

    def test_operator_declared_restore_latches_quarantine(self):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            _, _, _, execute = fx.ready()
            fx.authority.quarantine('declared restore of uncertain history')
            with self.assertRaisesRegex(durability.Quarantined, 'declared restore'):
                fx.send(execute)
            with self.assertRaisesRegex(durability.Quarantined, 'declared restore'):
                fx.open_owner(authority=fx.open_authority())
            self.assertEqual(fx.device.invocations, [])

    def test_rollback_of_both_stores_is_outside_guarantee(self):
        row = shared_rollback_boundary()
        self.assertEqual(row, {'replay': 'result', 'starts': 2,
                               'violates_independent_history_assumption': True})

    def test_missing_authority_is_never_recreated_on_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            fx.authority_db.unlink()
            with self.assertRaises(durability.Quarantined):
                fx.open_authority()
            with self.assertRaises(durability.Quarantined):
                fx.open_owner()
            self.assertFalse(fx.authority_db.exists())

    def test_actuator_claim_survives_process_kill_and_partial_cross_store_commit_quarantines(self):
        expected = {
            'owner_boot': ('ABORTED', 0, 0), 'ticket_commit': ('ABORTED', 0, 0),
            'grant_commit': ('CANCELLED', 0, 0), 'cancel_commit': ('CANCELLED', 0, 0),
            'expire_commit': ('EXPIRED', 0, 0), 'reconcile_commit': ('UNCERTAIN', 0, 0),
            'claim_sql_uncommitted': ('UNCERTAIN', 0, 0), 'seal_sql_uncommitted': ('QUARANTINED', 1, 1),
            'before_intent': ('ABORTED', 0, 0), 'after_intent': ('UNCERTAIN', 0, 0),
            'after_authority_claim': ('UNCERTAIN', 0, 1), 'during_invocation': ('UNCERTAIN', 1, 1),
            'after_invocation': ('UNCERTAIN', 1, 1), 'before_seal_commit': ('UNCERTAIN', 1, 1),
            'after_witness': ('QUARANTINED', 1, 1), 'after_seal': ('SEALED', 1, 1),
            'before_apply_commit': ('SEALED', 1, 1), 'after_apply_commit': ('SEALED', 1, 1),
        }
        for row in process_observations():
            cut = row['cut']
            with self.subTest(cut=cut):
                self.assertEqual((row['phase'], row['starts'], row['claim_count']), expected[cut], row)
                self.assertEqual(row['exit'], -9, row)
                self.assertFalse(row['replay_invoked'], row)
                self.assertEqual(row['history_quarantined'], row['phase'] == 'QUARANTINED', row)
                if cut in ('ticket_commit', 'grant_commit'):
                    self.assertEqual(row['follow_phase'], 'TICKET' if cut == 'ticket_commit' else 'GRANTED', row)
                if cut == 'during_invocation':
                    self.assertEqual(row['device_reconciliation'],
                                     ['QUARANTINED', False, True, 'grant', 'UNCERTAIN'], row)
                if cut == 'owner_boot':
                    self.assertEqual(row['boot_before_restart'], 2, row)
                if cut == 'reconcile_commit':
                    self.assertIsNone(row['quarantine_before_restart'], row)
                self.assertEqual(row['posterior'], .75 if cut == 'after_apply_commit' else .5, row)

    def test_seeded_old_message_reorder_and_duplicate_execution(self):
        for row in schedules():
            self.assertEqual((row['old_starts'], row['new_starts'], row['posterior']), (0, 1, .75), row)
            self.assertEqual(sorted(event[2] for event in row['events'] if event[1] == 'result'),
                             ['ACCEPTED', 'DUPLICATE'], row)
