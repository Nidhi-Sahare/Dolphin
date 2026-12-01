"""Verify committed SQLite state for revocation, evidence, and protected grants."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import random
import tempfile
from threading import Barrier, Event, local
import unittest
from unittest.mock import patch

import atomic_revocation as atomic
from experiment_durability import ExistingSnapshot
from owner_signatures import PublicOwnerKey, SignatureTrust
from revocation_validation import BASELINE, CUTS, Fixture, crash_observations, snapshot
from test_owner_signatures import Fixture as SignatureFixture


SEEDS = (4189, 20387, 73191)
ROUNDS = 3
SCHEDULES_PER_ROUND = 6


def baseline_stale_precheck():
    with tempfile.TemporaryDirectory() as root:
        fx = SignatureFixture(root)
        op, _, _, result = fx.result()
        seen = []

        def change_trust():
            fx.investigator.trust = SignatureTrust()
            seen.append(fx.investigator.trust.verifies(result, 'result', 'owner', 'researcher'))

        verdict = fx.investigator.accept(op, result, before_commit=change_trust)
        return dict(verified_after_policy_change=seen == [True], verdict=verdict,
                    evidence=len(fx.investigator.store.read()['evidence']),
                    posterior=fx.investigator.posterior('run'))


def ordered_cases():
    rows = {}
    for order in ('revoke_first', 'accept_first'):
        with tempfile.TemporaryDirectory() as root:
            fx = Fixture(root)
            op, _, _, result = fx.result()
            investigator = fx.investigator
            if order == 'revoke_first':
                revision = investigator.revoke_key('owner', 'k1')
                verdict = investigator.accept(op, result)
                immutable = not investigator.store.read()['evidence']
            else:
                verdict = investigator.accept(op, result)
                before = investigator.store.read()['evidence']
                revision = investigator.revoke_key('owner', 'k1')
                immutable = before == investigator.store.read()['evidence']
            forged = dict(result, signature='00' * 64)
            rows[order] = {
                'initial_verdict': verdict, 'revoke_revision': revision,
                'post_revocation_replay': investigator.accept(op, result),
                'invalid_signature_with_revoked_key': investigator.accept(op, forged),
                'evidence_unchanged_by_revocation': immutable,
                'state': snapshot(investigator, op),
            }
    return rows


def replay_and_duplicate():
    with tempfile.TemporaryDirectory() as root, ThreadPoolExecutor(2) as pool:
        fx = Fixture(root)
        op, _, _, result = fx.result()
        gate = Barrier(2, timeout=5)

        def accept():
            return fx.investigator.accept(op, result, before_commit=gate.wait)

        attempts = [pool.submit(accept), pool.submit(accept)]
        verdicts = sorted(item.result(timeout=10) for item in attempts)
        before = fx.investigator.store.read()['evidence']
        twice = fx.investigator.accept(op, result)
        fx.investigator.revoke_key('owner', 'k1')
        replay = fx.investigator.accept(op, result)
        after = fx.investigator.store.read()['evidence']
        return dict(concurrent=verdicts, replay_while_trusted=twice, replay_after_revoke=replay,
                    evidence_immutable=before == after, state=snapshot(fx.investigator, op))


def staged_race(order):
    with tempfile.TemporaryDirectory() as root, ThreadPoolExecutor(2) as pool:
        fx = Fixture(root)
        op, _, _, result = fx.result()
        investigator = fx.investigator
        staged, revoked, sqlite_attempt = Event(), Event(), Event()
        free_gate = Barrier(2, timeout=5)
        role = local()
        original = ExistingSnapshot.connect

        @contextmanager
        def traced_connect(store):
            with original(store) as connection:
                if getattr(role, 'revoker', False):
                    connection.set_trace_callback(
                        lambda sql: sqlite_attempt.set() if sql == 'BEGIN IMMEDIATE' else None)
                yield connection

        def stage():
            staged.set()
            if order == 'revoke_first':
                assert revoked.wait(5), 'revocation did not commit before acceptance'
            elif order == 'free':
                free_gate.wait()

        def hold_acceptance(_fault, boundary):
            if order == 'accept_first' and boundary == 'before_apply_commit':
                staged.set()
                assert sqlite_attempt.wait(5), 'revocation never attempted a SQLite writer'
                assert not revoked.is_set(), 'revocation committed under the acceptance lock'

        def revoke():
            assert staged.wait(5), 'acceptance did not reach the intended boundary'
            if order == 'free':
                free_gate.wait()
            role.revoker = True
            revision = investigator.revoke_key('owner', 'k1')
            revoked.set()
            return revision

        precheck = None if order == 'accept_first' else stage
        with (patch.object(ExistingSnapshot, 'connect', traced_connect),
              patch.object(atomic, 'crash', hold_acceptance)):
            first = pool.submit(investigator.accept, op, result, before_commit=precheck)
            second = pool.submit(revoke)
            verdict, revision = first.result(timeout=12), second.result(timeout=12)
        return dict(schedule=order, verdict=verdict, revoke_revision=revision,
                    actual_revocation_writer_attempt=sqlite_attempt.is_set(),
                    state=snapshot(investigator, op))


def rotation_case():
    with tempfile.TemporaryDirectory() as root:
        fx = Fixture(root)
        old, ticket, grant, execute = fx.ready()
        original = fx.send(execute)
        before = fx.investigator.store.read()['operations'][old.identity]
        replacement = fx.keys.rotate('k2')
        fx.investigator.enroll(replacement)
        fx.owner = fx.open_owner()
        wrongly_replaced = fx.keys.credential().sign('result', 'researcher', original['body'])
        substituted = fx.investigator.accept(old, wrongly_replaced)
        historical = fx.investigator.accept(old, fx.send(execute))
        new, _, new_grant, new_request = fx.ready('new')
        accepted_new = fx.investigator.accept(new, fx.send(new_request))
        after = fx.investigator.store.read()
        return {
            'old_key': grant['key_id'], 'new_key': new_grant['key_id'],
            'old_boot': ticket['body']['boot'], 'new_boot': new_grant['body']['boot'],
            'substituted': substituted, 'retained_old': historical, 'new': accepted_new,
            'old_pin_unchanged': (before['grant_key_fingerprint']
                                  == after['operations'][old.identity]['grant_key_fingerprint']),
            'pins': [after['operations'][o.identity]['grant_key_fingerprint'] for o in (old, new)],
            'committed': snapshot(fx.investigator, new),
        }


def restart_case():
    with tempfile.TemporaryDirectory() as root:
        fx = Fixture(root)
        first, _, _, first_result = fx.result()
        fx.investigator.accept(first, first_result)
        pending, _, _, execute = fx.ready('pending')
        result = fx.send(execute)
        fx.investigator.revoke_key('owner', 'k1')
        committed = fx.investigator.store.read()
        reopened = fx.open_investigator()
        state = reopened.store.read()
        return {
            'retired_pending': state['operations'][pending.identity]['phase'],
            'accepted_phase_preserved': state['operations'][first.identity]['phase'],
            'preserved_evidence': state['evidence'] == committed['evidence'],
            'pending_replay': reopened.accept(pending, result),
            'old_evidence_replay': reopened.accept(first, first_result),
            'committed': snapshot(reopened, pending),
        }


def seeded_schedules():
    for seed in SEEDS:
        schedule = random.Random(seed)
        for repeat in range(ROUNDS):
            for index in range(SCHEDULES_PER_ROUND):
                order = schedule.choice(('revoke_first', 'accept_first', 'free'))
                try:
                    trace = staged_race(order)
                except Exception as error:
                    trace = dict(schedule=order, error=f'{type(error).__name__}: {error}')
                yield dict(seed=seed, repeat=repeat, index=index, **trace)


def race_valid(row):
    if 'error' in row:
        return False
    state = row['state']
    accepted = row['verdict'] == 'ACCEPTED'
    expected_verdict = 'ACCEPTED' if accepted else 'INVALID_AUTH_OR_BINDING'
    return (
        row['verdict'] == expected_verdict
        and row['actual_revocation_writer_attempt']
        and row['revoke_revision'] == state['key_revoked_at'] == state['policy_revision'] == 2
        and len(state['accepted']) == int(accepted)
        and state['posterior'] == (.75 if accepted else .5)
        and state['phase'] == ('ACCEPTED' if accepted else 'AWAIT_RESULT')
        and all(entry['policy_revision'] == 1 and entry['fingerprint'] == state['grant_pin']
                for entry in state['accepted'])
        and (row['schedule'] == 'free' or accepted == (row['schedule'] == 'accept_first'))
    )


def cut_valid(row):
    if 'error' in row:
        return False
    applied = row['cut'] == 'after_apply_commit'
    revoked = row['cut'] == 'after_revocation_commit'
    recovered = row['after_restart']
    return (
        row['exit'] == -9 and row['earlier_evidence_preserved']
        and row['before_restart_phase'] == ('ACCEPTED' if applied else 'AWAIT_RESULT')
        and row['before_restart_evidence'] == (2 if applied else 1)
        and row['before_restart_revision'] == (2 if revoked else 1)
        and recovered['key_revoked_at'] == (2 if revoked else None)
        and recovered['phase'] == ('ACCEPTED' if applied else 'RETIRED')
        and row['replay'] == ('DUPLICATE' if applied else 'INVALID_AUTH_OR_BINDING' if revoked else 'INACTIVE')
        and len(recovered['accepted']) == (2 if applied else 1)
        and abs(recovered['posterior'] - (.9 if applied else .75)) < 1e-12
        and all(entry['policy_revision'] == 1 for entry in recovered['accepted'])
        and (not row['cut'].endswith('sql_uncommitted') or row['uncommitted_journal_bytes'] > 0)
    )


def observations():
    races = list(seeded_schedules())
    cuts = crash_observations()
    return {
        'schema': 1, 'baseline': BASELINE, 'seeds': SEEDS, 'rounds': ROUNDS,
        'schedules_per_round': SCHEDULES_PER_ROUND, 'races': races, 'process_cuts': cuts,
        'baseline_stale_precheck': baseline_stale_precheck(),
        'ordered': ordered_cases(), 'duplicate': replay_and_duplicate(),
        'rotation': rotation_case(), 'restart': restart_case(),
        'failures': [row for row in races if not race_valid(row)]
                    + [row for row in cuts if not cut_valid(row)],
    }


class AtomicRevocationTests(unittest.TestCase):
    def test_baseline_ed25519_stale_precheck_is_reproduced(self):
        self.assertEqual(baseline_stale_precheck(), {
            'verified_after_policy_change': False, 'verdict': 'ACCEPTED',
            'evidence': 1, 'posterior': .75,
        })

    def test_commit_order_and_invalid_signature_after_revocation(self):
        rows = ordered_cases()
        self.assertEqual(rows['revoke_first']['initial_verdict'], 'INVALID_AUTH_OR_BINDING')
        self.assertEqual(rows['accept_first']['initial_verdict'], 'ACCEPTED')
        for order, row in rows.items():
            with self.subTest(order=order):
                self.assertTrue(row['evidence_unchanged_by_revocation'], row)
                self.assertEqual(row['post_revocation_replay'], 'INVALID_AUTH_OR_BINDING')
                self.assertEqual(row['invalid_signature_with_revoked_key'], 'INVALID_AUTH_OR_BINDING')
                self.assertEqual(row['state']['policy_revision'], row['revoke_revision'])
                self.assertEqual(len(row['state']['accepted']), int(order == 'accept_first'))
                self.assertEqual(row['state']['posterior'], .75 if order == 'accept_first' else .5)

    def test_concurrent_acceptance_of_same_evidence_and_later_replay(self):
        row = replay_and_duplicate()
        self.assertEqual(row['concurrent'], ['ACCEPTED', 'DUPLICATE'], row)
        self.assertEqual(row['replay_while_trusted'], 'DUPLICATE')
        self.assertEqual(row['replay_after_revoke'], 'INVALID_AUTH_OR_BINDING')
        self.assertTrue(row['evidence_immutable'])
        self.assertEqual(len(row['state']['accepted']), 1)
        self.assertEqual(row['state']['posterior'], .75)

    def test_seeded_sql_writer_order_revalidates_the_staged_signature(self):
        rows = list(seeded_schedules())
        self.assertEqual(len(rows), len(SEEDS) * ROUNDS * SCHEDULES_PER_ROUND)
        self.assertEqual({row['schedule'] for row in rows}, {'revoke_first', 'accept_first', 'free'})
        for row in rows:
            with self.subTest(seed=row['seed'], repeat=row['repeat'], index=row['index']):
                self.assertTrue(race_valid(row), row)

    def test_real_process_termination_during_acceptance_and_revocation(self):
        rows = crash_observations()
        self.assertEqual({row['cut'] for row in rows}, set(CUTS))
        for row in rows:
            with self.subTest(cut=row['cut']):
                self.assertTrue(cut_valid(row), row)

    def test_rotation_does_not_replace_grant_fingerprint(self):
        row = rotation_case()
        self.assertEqual(row['substituted'], 'INVALID_PROVENANCE', row)
        self.assertEqual((row['retained_old'], row['new']), ('ACCEPTED', 'ACCEPTED'))
        self.assertEqual(row['new_boot'], row['old_boot'] + 1, row)
        self.assertNotEqual(*row['pins'])
        self.assertTrue(row['old_pin_unchanged'])
        self.assertEqual(len(row['committed']['accepted']), 2)
        self.assertEqual([entry['fingerprint'] for entry in row['committed']['accepted']], row['pins'])

    def test_revocation_and_prior_evidence_survive_recovery(self):
        row = restart_case()
        self.assertEqual((row['retired_pending'], row['accepted_phase_preserved']), ('RETIRED', 'ACCEPTED'))
        self.assertTrue(row['preserved_evidence'])
        self.assertEqual((row['pending_replay'], row['old_evidence_replay']),
                         ('INVALID_AUTH_OR_BINDING', 'INVALID_AUTH_OR_BINDING'))
        self.assertEqual(row['committed']['posterior'], .75)
        self.assertEqual(row['committed']['key_revoked_at'], 2)

    def test_policy_owner_revocation_and_tombstones_prevent_reenrollment(self):
        with tempfile.TemporaryDirectory() as root:
            fx = Fixture(root)
            op, _, _, result = fx.result()
            with self.assertRaises(atomic.PolicyUnavailable):
                fx.investigator.enroll(PublicOwnerKey('other', 'key', fx.public.raw))
            self.assertEqual(fx.investigator.revoke_key('owner', 'unknown'), 2)
            self.assertEqual(fx.investigator.revoke_key('owner', 'unknown'), 2)
            unknown = fx.keys.rotate('unknown')
            with self.assertRaises(atomic.PolicyUnavailable):
                fx.investigator.enroll(unknown)
            self.assertEqual(fx.investigator.revoke_owner('owner'), 3)
            self.assertEqual(fx.investigator.accept(op, result), 'INVALID_AUTH_OR_BINDING')
            fresh = fx.keys.rotate('fresh')
            with self.assertRaises(atomic.PolicyUnavailable):
                fx.investigator.enroll(fresh)
            self.assertEqual(fx.investigator.store.read()['owner_revocations'], {'owner': 3})

    def test_unknown_and_legacy_trust_stores_fail_closed(self):
        from experiment_protocol import Clock, Investigator, Trust

        with tempfile.TemporaryDirectory() as root:
            fx = Fixture(root)
            op, _, _, result = fx.result()
            # Public key IDs are not grants to enroll an unknown key.
            self.assertEqual(fx.investigator.accept(op, dict(result, key_id='unknown')),
                             'INVALID_AUTH_OR_BINDING')
            original = fx.root / 'legacy.sqlite'
            Investigator(original, 'researcher', 'installation', Clock(), Trust(), create=True)
            before = original.read_bytes()
            with self.assertRaises(atomic.PolicyUnavailable):
                atomic.AtomicInvestigator(original, 'researcher', 'installation', Clock())
            self.assertEqual(original.read_bytes(), before)
            atomic_before = fx.investigator_db.read_bytes()
            with self.assertRaisesRegex(ValueError, 'store identity mismatch'):
                Investigator(fx.investigator_db, 'researcher', 'installation', Clock(), Trust())
            self.assertEqual(fx.investigator_db.read_bytes(), atomic_before)

    def test_unavailable_policy_journal_cannot_be_recreated_or_bypassed(self):
        with tempfile.TemporaryDirectory() as root:
            fx = Fixture(root)
            op, _, _, result = fx.result()
            backup = fx.root / 'isolated.sqlite'
            fx.investigator_db.rename(backup)
            persisted = backup.read_bytes()
            with self.assertRaises(atomic.PolicyUnavailable):
                fx.investigator.accept(op, result)
            with self.assertRaises(atomic.PolicyUnavailable):
                fx.investigator.revoke_key('owner', 'k1')
            with self.assertRaises(atomic.PolicyUnavailable):
                fx.open_investigator()
            self.assertFalse(fx.investigator_db.exists())
            self.assertEqual(backup.read_bytes(), persisted)
