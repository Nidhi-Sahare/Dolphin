"""Signed lifecycle tests with real owner journals and public-only verifiers."""

import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from experiment_durability import ExecutionAuthority
from experiment_protocol import Clock, Credential, Investigator, SimulatedActuator, Trust, command, digest
from owner_signatures import (
    KeyUnavailable, OwnerKeyStore, PublicOwnerKey, SignatureOwner, SignatureTrust,
    canonical_bytes, decode_json,
)


class Fixture:
    def __init__(self, path):
        self.root = Path(path)
        self.key_path = self.root / 'owner-keys'
        self.owner_db = self.root / 'owner.sqlite'
        self.investigator_db = self.root / 'investigator.sqlite'
        self.authority_db = self.root / 'authority.sqlite'
        self.keys = OwnerKeyStore.provision(self.key_path, 'owner', 'k1')
        self.public = self.keys.public_key()
        self.trust = SignatureTrust(PublicOwnerKey.from_record(
            decode_json(canonical_bytes(self.public.export()))))
        self.authority = ExecutionAuthority(self.authority_db, 'owner', 'sensor', create=True)
        self.device = SimulatedActuator()
        self.owner = self.open_owner(create=True)
        self.investigator = self.open_investigator(self.trust, create=True)

    def open_owner(self, *, create=False):
        return SignatureOwner(self.owner_db, OwnerKeyStore(self.key_path, 'owner'), 'sensor',
                              Clock(50), self.device, lambda op: True, self.authority, create=create)

    def open_investigator(self, trust, *, create=False):
        return Investigator(self.investigator_db, 'researcher', 'installation',
                            Clock(700), trust, create=create)

    def send(self, packet):
        return self.owner.handle('researcher', packet)

    def ready(self, slot='slot'):
        op = self.investigator.begin('owner', 'sensor', 'run', slot, spec='measure/v1',
                                     capability='measure/v1', model='toy/v1', wait=30)
        ticket = self.send(command('ticket', op))
        reserve = self.investigator.reserve(op, ticket, 10)
        grant = self.send(reserve)
        execute = self.investigator.grant(op, grant)
        return op, ticket, grant, execute

    def result(self):
        op, _, grant, execute = self.ready()
        return op, grant, execute, self.send(execute)

    def sign_fixture_payload(self, payload):
        # Trusted owner fixture for checking a well-signed but semantically wrong message.
        private = Ed25519PrivateKey.from_private_bytes((self.key_path / 'key-k1.key').read_bytes())
        payload = {key: value for key, value in payload.items() if key != 'signature'}
        return dict(payload, signature=private.sign(canonical_bytes(payload)).hex())


def verdicts():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        op, grant, execute, result = fx.result()
        other = OwnerKeyStore.provision(fx.root / 'other-keys', 'other', 'k1')
        trust = SignatureTrust(fx.public, other.public_key())
        fx.investigator.trust = trust
        raw_forgery = {key: value for key, value in result.items() if key != 'signature'}
        # The verifier has 32 public bytes, which provide no signing power for the pinned key.
        fake_private = Ed25519PrivateKey.from_private_bytes(fx.public.raw)
        forged = dict(raw_forgery, signature=fake_private.sign(canonical_bytes(raw_forgery)).hex())
        other_private = Ed25519PrivateKey.from_private_bytes((other.root / 'key-k1.key').read_bytes())
        crossed = dict(raw_forgery, signature=other_private.sign(canonical_bytes(raw_forgery)).hex())
        legacy = Credential('owner', 'k1', b'fixture-only legacy secret')
        hmac_result = legacy.sign('result', 'researcher', result['body'])
        cases = {
            'public_only_forgery': forged,
            'other_owner_signing_under_claimed_identity': crossed,
            'legacy_hmac': hmac_result,
        }
        for field, val in (('eid', 'wrong'), ('evidence_id', 'wrong'), ('boot', 95), ('generation', 95)):
            altered = copy.deepcopy(result)
            altered['body'][field] = val
            cases[f'{field}_tampering'] = altered
        altered = copy.deepcopy(result)
        altered['body']['measurement']['value'] = 0
        altered['body']['content_digest'] = digest(altered['body']['measurement'])
        cases['payload_tampering'] = altered
        cases['owner_id_tampering'] = dict(result, owner='other')
        cases['malformed_signature'] = dict(result, signature='gg' * 64)
        cases['unsigned_extra_field'] = dict(result, tag='mixed-profile')
        semantic_boot = copy.deepcopy(result)
        semantic_boot['body']['boot'] = grant['body']['boot'] + 1
        cases['correctly_signed_wrong_incarnation'] = fx.sign_fixture_payload(semantic_boot)
        semantic_generation = copy.deepcopy(result)
        semantic_generation['body']['generation'] = grant['body']['generation'] + 1
        cases['correctly_signed_wrong_generation'] = fx.sign_fixture_payload(semantic_generation)
        semantic_operation = copy.deepcopy(result)
        semantic_operation['body']['operation']['spec'] = 'another-experiment'
        cases['correctly_signed_wrong_experiment'] = fx.sign_fixture_payload(semantic_operation)
        semantic_id = copy.deepcopy(result)
        semantic_id['body']['evidence_id'] = 'wrong'
        cases['correctly_signed_wrong_evidence_id'] = fx.sign_fixture_payload(semantic_id)
        missing_payload_field = copy.deepcopy(result)
        del missing_payload_field['body']['execute_digest']
        cases['correctly_signed_incomplete_result'] = fx.sign_fixture_payload(missing_payload_field)
        rows = {label: fx.investigator.accept(op, envelope) for label, envelope in cases.items()}
        negative_posterior = fx.investigator.posterior('run')
        posterior_before = fx.investigator.posterior('run')
        reordered = dict(reversed(list(result.items())))
        reordered['body'] = dict(reversed(list(result['body'].items())))
        accepted = fx.investigator.accept(op, reordered)
        replay = fx.investigator.accept(op, result)
        return {
            'verdicts': rows, 'negative_posterior_unchanged': negative_posterior == .5,
            'public_only_bytes': len(fx.public.raw), 'hmac_profile_verifies_its_envelope': (
                Trust(legacy).verifies(hmac_result, 'result', 'owner', 'researcher')),
            'signature_profile_rejects_hmac': (
                not trust.verifies(hmac_result, 'result', 'owner', 'researcher')),
            'public_verifier_validates': trust.verifies(result, 'result', 'owner', 'researcher'),
            'accepted_after_reordering': accepted, 'replay': replay,
            'posterior_before': posterior_before, 'posterior_after': fx.investigator.posterior('run'),
            'device_starts': len(fx.device.invocations),
            'journal_replay_matches': fx.send(execute) == result,
        }


def rotation_observation():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        op, old_grant, execute, result = fx.result()
        backup_public = fx.public.export()
        new_key = fx.keys.rotate('k2')
        try:
            fx.send(execute)
        except KeyUnavailable:
            stale_worker_blocked = True
        else:
            stale_worker_blocked = False
        fx.owner = fx.open_owner()
        historical = fx.send(execute)
        enrolled = SignatureTrust(PublicOwnerKey.from_record(backup_public), new_key)
        fx.investigator.trust = SignatureTrust(new_key)
        omitted_old = fx.investigator.accept(op, historical)
        fx.investigator.trust = enrolled
        substituted = fx.keys.credential().sign('result', 'researcher', historical['body'])
        new_key_old_grant = fx.investigator.accept(op, substituted)
        accepted_old = fx.investigator.accept(op, historical)
        new, _, new_grant, new_execute = fx.ready('rotated')
        new_result = fx.send(new_execute)
        fx.investigator.trust = SignatureTrust(fx.public)
        unknown_new = fx.investigator.accept(new, new_result)
        fx.investigator.trust = enrolled
        accepted_new = fx.investigator.accept(new, new_result)
        return dict(stale_worker_blocked=stale_worker_blocked, old_boot=old_grant['body']['boot'],
                    new_boot=new_grant['body']['boot'], old_key=historical['key_id'],
                    new_key=new_result['key_id'], old_result_unchanged=historical == result,
                    public_material_changed=fx.public.raw != new_key.raw,
                    unknown_old=omitted_old, accepted_old=accepted_old, unknown_new=unknown_new,
                    accepted_new=accepted_new, starts=len(fx.device.invocations),
                    new_key_old_grant=new_key_old_grant)


def process_restart_observation():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        op, grant, execute, result = fx.result()
        request = {'execute': execute, 'result': result, 'public': fx.public.export()}
        child = subprocess.run([sys.executable, '-B', '-c', """
from pathlib import Path
import json
import sys

from experiment_durability import ExecutionAuthority
from experiment_protocol import Clock, SimulatedActuator
from owner_signatures import OwnerKeyStore, PublicOwnerKey, SignatureOwner, SignatureTrust

root = Path(sys.argv[1])
request = json.load(sys.stdin)
keys = OwnerKeyStore(root / 'owner-keys', 'owner')
public = PublicOwnerKey.from_record(request['public'])
store = ExecutionAuthority(root / 'authority.sqlite', 'owner', 'sensor')
device = SimulatedActuator()
owner = SignatureOwner(root / 'owner.sqlite', keys, 'sensor', Clock(0), device,
                       lambda op: True, store)
result = owner.handle('researcher', request['execute'])
print(json.dumps(dict(boot=owner.boot, public_unchanged=keys.public_key() == public,
                      result_unchanged=result == request['result'],
                      verifies=SignatureTrust(public).verifies(result, 'result', 'owner', 'researcher'),
                      child_starts=len(device.invocations))))
""", str(fx.root)], input=json.dumps(request), capture_output=True, text=True, check=True,
                               timeout=12)
        trace = json.loads(child.stdout)
        trace['previous_boot'] = grant['body']['boot']
        trace['original_waiter'] = fx.investigator.accept(op, result)
        persisted = fx.open_investigator(fx.trust)
        trace['posterior_after_investigator_restart'] = persisted.posterior('run')
        return trace


def lost_key_observation():
    with tempfile.TemporaryDirectory() as directory:
        fx = Fixture(directory)
        op, _, _, execute = fx.ready()
        private_file = fx.key_path / 'key-k1.key'
        backup = private_file.read_bytes()
        private_file.unlink()
        blocked = []
        for label, action in (('start', fx.open_owner), ('execute', lambda: fx.send(execute)),
                              ('rotate', lambda: fx.keys.rotate('k2'))):
            try:
                action()
            except KeyUnavailable:
                blocked.append(label)
        boot_before_restore = fx.owner.store.read()['boot']
        missing_persisted = not private_file.exists()
        fd = os.open(private_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(backup)
        fx.owner = fx.open_owner()
        reply = fx.send(execute)
        return dict(blocked=blocked, key_never_regenerated=missing_persisted,
                    same_public_key=fx.keys.public_key() == fx.public,
                    boot_before_restore=boot_before_restore, boot=fx.owner.boot,
                    stale_execute=reply['code'], starts=len(fx.device.invocations),
                    posterior=fx.investigator.posterior('run'))


class OwnerSignatureTests(unittest.TestCase):
    def test_legitimate_result_negative_signatures_and_profile_separation(self):
        row = verdicts()
        self.assertTrue(row['hmac_profile_verifies_its_envelope'], row)
        self.assertTrue(row['signature_profile_rejects_hmac'], row)
        self.assertTrue(row['negative_posterior_unchanged'], row)
        self.assertTrue(row['public_verifier_validates'], row)
        self.assertTrue(row['journal_replay_matches'], row)
        for case, verdict in row['verdicts'].items():
            expected = ('INVALID_PROVENANCE' if case in ('correctly_signed_wrong_incarnation',
                                                          'correctly_signed_wrong_generation')
                        else 'INVALID_AUTH_OR_BINDING')
            self.assertEqual(verdict, expected, case)
        self.assertEqual((row['accepted_after_reordering'], row['replay']), ('ACCEPTED', 'DUPLICATE'))
        self.assertEqual((row['posterior_before'], row['posterior_after'], row['device_starts']),
                         (.5, .75, 1))

    def test_public_key_export_and_verifier_have_no_signing_material(self):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            self.assertEqual(set(fx.public.export()), {'algorithm', 'owner', 'key_id', 'public_key'})
            self.assertEqual(tuple(fx.trust.keys.values()), (fx.public,))
            self.assertFalse(hasattr(fx.public, 'sign'))
            self.assertFalse(hasattr(fx.public, 'secret'))
            with self.assertRaises(ValueError):
                SignatureTrust(fx.public, PublicOwnerKey('other', 'k1', fx.public.raw))
            with self.assertRaises(TypeError):
                SignatureTrust(Credential('owner', 'k1', b'old fixture secret'))
            with sqlite3.connect(fx.investigator_db) as database:
                snapshot, = database.execute('SELECT body FROM state WHERE id=1').fetchone()
            self.assertNotIn((fx.key_path / 'key-k1.key').read_bytes().hex(), snapshot)

    def test_canonical_serialization_rejects_ambiguous_inputs(self):
        self.assertEqual(canonical_bytes({'z': [1], 'é': 'value'}),
                         canonical_bytes({'é': 'value', 'z': [1]}))
        for raw in (b'{"a":1, "a":2}', b'{"value":1.0}', b'{"x":NaN}', b'{"x":"\\ud800"}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                decode_json(raw)
        with self.assertRaises(ValueError):
            canonical_bytes({1: 'integer', '1': 'string'})

    def test_unknown_and_rotated_keys_and_historical_seal(self):
        row = rotation_observation()
        self.assertTrue(all(row[key] for key in ('stale_worker_blocked', 'old_result_unchanged',
                                                  'public_material_changed')), row)
        self.assertEqual((row['old_key'], row['new_key']), ('k1', 'k2'))
        self.assertEqual(row['new_boot'], row['old_boot'] + 1)
        self.assertEqual(row['unknown_old'], 'INVALID_AUTH_OR_BINDING')
        self.assertEqual(row['unknown_new'], 'INVALID_AUTH_OR_BINDING')
        self.assertEqual(row['new_key_old_grant'], 'INVALID_PROVENANCE')
        self.assertEqual((row['accepted_old'], row['accepted_new']), ('ACCEPTED', 'ACCEPTED'))
        self.assertEqual(row['starts'], 2)

    def test_separate_process_reopens_same_identity_and_replays_seal(self):
        row = process_restart_observation()
        self.assertTrue(row['public_unchanged'] and row['result_unchanged'] and row['verifies'], row)
        self.assertEqual(row['boot'], row['previous_boot'] + 1)
        self.assertEqual((row['child_starts'], row['original_waiter'],
                          row['posterior_after_investigator_restart']), (0, 'ACCEPTED', .75))

    def test_missing_private_key_fails_closed_and_exact_backup_restores(self):
        row = lost_key_observation()
        self.assertEqual(row['blocked'], ['start', 'execute', 'rotate'])
        self.assertTrue(row['key_never_regenerated'] and row['same_public_key'], row)
        self.assertEqual((row['boot_before_restore'], row['boot'], row['stale_execute'],
                          row['starts'], row['posterior']), (1, 2, 'ABORTED', 0, .5))

    def test_provision_and_rotation_refuse_existing_ids_and_mismatched_private_files(self):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            with self.assertRaises(KeyUnavailable):
                OwnerKeyStore.provision(fx.key_path, 'owner', 'k1')
            with self.assertRaises(KeyUnavailable):
                fx.keys.rotate('k1')
            with self.assertRaises(KeyUnavailable):
                OwnerKeyStore(fx.key_path, 'wrong-owner').credential()
            path = fx.key_path / 'key-k1.key'
            path.write_bytes(Ed25519PrivateKey.generate().private_bytes_raw())
            with self.assertRaisesRegex(KeyUnavailable, 'does not match'):
                fx.open_owner()
            self.assertEqual(fx.owner.store.read()['boot'], 1)

    def test_unsafe_private_file_permissions_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            (fx.key_path / 'key-k1.key').chmod(0o644)
            with self.assertRaisesRegex(KeyUnavailable, 'permissions'):
                fx.open_owner()

    def test_key_loss_during_invocation_leaves_consumed_uncertain_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            op, _, _, execute = fx.ready()
            private = fx.key_path / 'key-k1.key'
            backup = fx.key_path / 'held.key'
            invocation = fx.device.invoke

            def lose_after_entry(*args, **kwargs):
                measurement = invocation(*args, **kwargs)
                private.rename(backup)
                return measurement

            fx.device.invoke = lose_after_entry
            with self.assertRaises(KeyUnavailable):
                fx.send(execute)
            self.assertIn(op.identity, fx.authority.store.read()['claims'])
            self.assertEqual(fx.owner.store.read()['operations'][op.identity]['phase'], 'INTENT')
            self.assertEqual(fx.investigator.posterior('run'), .5)
            backup.rename(private)
            fx.owner = fx.open_owner()
            self.assertEqual(fx.send(execute)['code'], 'UNCERTAIN')
            self.assertEqual(fx.device.invocations, [op.identity])
