"""Assertions against independent end-to-end observations, without patching production files."""
import unittest

from protocol_end_to_end_audit import SEEDS, SCHEDULES_PER_SEED, WRITER_CUTS, observations


class ProtocolEndToEndAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.audit = observations()

    def test_historical_issues_and_repaired_lifecycle_are_distinct(self):
        old = self.audit['historical']
        self.assertTrue(old['stale_reservation_reopened'])
        self.assertTrue(old['late_result']['cancelled'] and old['late_result']['accepted'], old)
        self.assertNotEqual(old['late_result']['before'], old['late_result']['after'])
        self.assertEqual(old['lost_cancel']['time'], 0)
        self.assertFalse(old['lost_cancel']['new_work_executed'])
        new = self.audit['repaired']
        self.assertEqual(new['late_result'], 'INACTIVE', new)
        self.assertEqual(new['retired_evidence'], 0)
        self.assertEqual(new['stalled'], ['BUSY'] * 4)
        self.assertEqual(new['after_advance'], 'grant')
        self.assertEqual(new['expired_execute'], 'EXPIRED')
        self.assertTrue(new['replacement_remains'])
        contention = self.audit['contention']
        self.assertEqual((contention['blocked'], contention['stale'], contention['late_execute']),
                         ('BUSY', 'CANCELLED', 'CANCELLED'), contention)
        self.assertEqual((contention['old_starts'], contention['new_starts']), (0, 1))

    def test_signature_verification_and_authentic_stale_fences(self):
        row = self.audit['identity']
        self.assertEqual((row['wrong_sender'], row['denied_capability']), ('FORBIDDEN', 'FORBIDDEN'), row)
        self.assertTrue(row['public_separate'] and row['public_different'])
        self.assertTrue(row['no_negative_evidence'] and row['historical_unchanged'])
        for name, verdict in row['tamper_verdicts'].items():
            expected = 'INVALID_PROVENANCE' if name in {
                'trusted_replacement_key', 'authentic_wrong_boot', 'authentic_wrong_generation'
            } else 'INVALID_AUTH_OR_BINDING'
            self.assertEqual(verdict, expected, name)
        self.assertEqual((row['accepted_reordered'], row['replay']), ('ACCEPTED', 'DUPLICATE'))
        self.assertEqual(len(row['committed']['evidence']), 1)
        self.assertEqual(row['committed']['starts'], 1)

    def test_live_store_reconciliation_and_restore_counterexamples(self):
        rows = self.audit['stores']
        for name in ('corrupt_schema', 'corrupt_state', 'corrupt_state_matching_witness',
                     'owner_restore', 'authority_missing', 'owner_missing'):
            self.assertEqual(rows[name]['refused'], 'Quarantined', rows[name])
            self.assertEqual(rows[name]['starts'], 1, rows[name])
        self.assertIn('generation outside', rows['corrupt_state_matching_witness']['reason'])
        self.assertTrue(rows['owner_restore']['authority_latched'])
        self.assertTrue(rows['owner_restore']['old_actor_blocked'])
        self.assertEqual(rows['investigator_missing']['refused'], 'PolicyUnavailable')
        self.assertEqual(rows['both_restore']['starts'], 2, rows['both_restore'])
        self.assertEqual(rows['investigator_restore']['restored_replay'], 'ACCEPTED')
        self.assertTrue(rows['investigator_restore']['revocation_was_committed'])
        registry = self.audit['registry']
        self.assertEqual((registry['rotated'], registry['restored'], registry['after']),
                         ('beta', 'alpha', 'ACCEPTED'), registry)
        self.assertTrue(registry['boot_advanced'])
        counters = self.audit['counters']
        self.assertLess(counters['recovered_boot'], counters['original_boot'], counters)
        self.assertLess(counters['recovered_high'], counters['original_high'], counters)
        self.assertIsNone(counters['quarantine'])

    def test_transport_confirmation_is_separate_from_execution_and_receipt(self):
        row = self.audit['transport']
        self.assertTrue(row['wrong_sender_confirmed'], row)
        self.assertEqual(row['wrong_sender_application'], 'FORBIDDEN')
        self.assertEqual(row['wrong_sender_starts'], 0)
        self.assertFalse(row['execute_confirmed'])
        self.assertEqual(row['transport_status'], 'processed')
        self.assertEqual((row['owner_replies'], row['delivered_retries'], row['duplicate_frames'], row['lost_acks']),
                         (1, 2, 2, 3))
        self.assertTrue(row['result_blocked'] and row['cap_zero_charged'] and row['evidence_absent_until_delivery'])
        self.assertEqual((row['cap_counted_as_retry'], row['cap_actual_wire_retries']), (2, 0))
        self.assertEqual(row['receipts'], ['ACCEPTED'])
        self.assertEqual(row['unavailable_attempts'], ['unavailable'] * 3)
        self.assertTrue(row['bytes_reconciled'])

    def test_cancellation_racing_with_inflight_execution(self):
        row = self.audit['cancellation']
        self.assertEqual((row['result'], row['cancel'], row['investigator']), ('result', 'SEALED', 'INACTIVE'), row)
        self.assertEqual((row['committed']['starts'], row['committed']['claims']), (1, 1))
        self.assertIsNone(row['committed']['live'])
        self.assertEqual(row['committed']['evidence'], [])

    def test_revocation_is_local_and_concurrent_duplicates_apply_once(self):
        row = self.audit['duplicates']
        self.assertEqual(row['duplicate_verdicts'], ['ACCEPTED', 'DUPLICATE'], row)
        self.assertEqual(len(row['after_duplicates']['evidence']), 1)
        self.assertEqual((row['remote_after_revoke'], row['local_after_revoke']),
                         ('result', 'INVALID_AUTH_OR_BINDING'))
        self.assertEqual(row['after_duplicates']['evidence'], row['after_revocation']['evidence'])
        self.assertEqual(row['after_revocation']['starts'], 1)

    def test_seeded_transitions_revocation_threads_and_real_crashes(self):
        self.assertFalse(self.audit['unexpected_failures'], self.audit['unexpected_failures'])
        self.assertEqual(len(self.audit['schedules']), len(SEEDS) * SCHEDULES_PER_SEED)
        self.assertEqual(len(self.audit['races']), 12)
        self.assertEqual({row['cut'] for row in self.audit['crashes']}, set(WRITER_CUTS))
        for order in ('accept-first', 'revoke-first'):
            rows = [r for r in self.audit['races'] if r['order'] == order]
            self.assertEqual(len(rows), 4)
            for row in rows:
                self.assertTrue(row['immutable'])
                self.assertEqual(len(row['committed']['evidence']), int(order == 'accept-first'))
        self.assertEqual([r['exit'] for r in self.audit['crashes']], [-9] * len(WRITER_CUTS))
