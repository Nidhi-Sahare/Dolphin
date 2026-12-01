"""Independent audit harness for the combined simulated lifecycle. Linux for crash cuts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import random
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier, Event
from unittest.mock import patch

import atomic_revocation as atomic
import experiment_durability as durability
import experiment_protocol as lifecycle
from local_diagnosis import Agent
from owner_signatures import OwnerKeyStore, PublicOwnerKey, SignatureOwner, SignatureTrust
from transport import Transport


CHECKPOINT = '52af9bd5a7836933f0d245710acb250c14245f4b'
SEEDS = (317, 5449, 83917)
SCHEDULES_PER_SEED = 12
WRITER_CUTS = ('intent_sql', 'intent_committed', 'claim_sql', 'claim_committed', 'device_started',
               'witness_ahead', 'seal_committed', 'accept_sql', 'revoke_sql', 'accept_committed',
               'revoke_committed')


def read_store(path):
    """Independent committed-state inspection, without the application's loader."""
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    db = sqlite3.connect(uri, uri=True, isolation_level=None)
    try:
        return json.loads(db.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
    finally:
        db.close()


def recover_store(path):
    # A write-capable initial open lets SQLite recover any hot rollback journal.
    uri = Path(path).resolve().as_uri() + '?mode=rw'
    db = sqlite3.connect(uri, uri=True, isolation_level=None)
    try:
        assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
    finally:
        db.close()
    return read_store(path)


class ProbeDevice:
    """Simulated physical state with an fsynced event trace independent of the owner journal."""

    def __init__(self, path, *, kill_during_start=False):
        self.path = path
        self.kill_during_start = kill_during_start

    @property
    def events(self):
        return [json.loads(row) for row in self.path.read_text().splitlines()] if self.path.exists() else []

    @property
    def starts(self):
        return [eid for event, eid in self.events if event == 'start']

    def record(self, event, eid):
        with self.path.open('ab') as stream:
            stream.write(lifecycle.wire([event, eid]) + b'\n')
            stream.flush()
            os.fsync(stream.fileno())

    def quiescent(self):
        return not self.events or self.events[-1][0] != 'start'

    def invoke(self, op, *, fault=None):
        assert self.quiescent()
        self.record('start', op.identity)
        if self.kill_during_start:
            kill_self('device_started')
        self.record('complete', op.identity)
        return {'id': f'observation:{op.identity}', 'value': 1}


class Fixture:
    """Provisions real roles through their public APIs, with no inherited test fixtures."""

    def __init__(self, path):
        self.root = Path(path)
        self.owner_path = self.root / 'owner.sqlite'
        self.authority_path = self.root / 'authority.sqlite'
        self.investigator_path = self.root / 'investigator.sqlite'
        self.owner_keys = self.root / 'owner-keys'
        self.keys = OwnerKeyStore.provision(self.owner_keys, 'owner', 'alpha')
        self.device = ProbeDevice(self.root / 'device.log')
        self.owner_clock, self.investigator_clock = lifecycle.Clock(10), lifecycle.Clock(20)
        self.authority = self.open_authority(create=True)
        self.owner = self.open_owner(create=True)
        self.inv = self.open_investigator(create=True)
        self.inv.enroll(PublicOwnerKey.from_record(self.keys.public_key().export()))

    def open_authority(self, *, create=False):
        return durability.ExecutionAuthority(self.authority_path, 'owner', 'sensor', create=create)

    def open_owner(self, *, create=False):
        return SignatureOwner(self.owner_path, self.keys, 'sensor', self.owner_clock, self.device,
                              lambda op: op.capability == 'measure/v1', self.authority, create=create)

    def open_investigator(self, *, create=False):
        return atomic.AtomicInvestigator(self.investigator_path, 'investigator', 'install',
                                         self.investigator_clock, create=create)

    def start(self, slot='slot', *, capability='measure/v1'):
        return self.inv.begin('owner', 'sensor', 'run', slot, spec='measure/v1',
                              capability=capability, model='toy/v1', wait=30)

    def send(self, request, sender='investigator', **options):
        return self.owner.handle(sender, request, **options)

    def ready(self, slot='slot'):
        op = self.start(slot)
        ticket = self.send(lifecycle.command('ticket', op))
        reserve = self.inv.reserve(op, ticket, 10)
        grant = self.send(reserve)
        execute = self.inv.grant(op, grant)
        assert execute
        return op, ticket, reserve, grant, execute

    def committed(self, op):
        owner, authority, inv = map(read_store, (self.owner_path, self.authority_path, self.investigator_path))
        return dict(owner=owner['operations'][op.identity]['phase'], owner_boot=owner['boot'],
                    high=owner['high'], live=owner['live'], owner_hold=owner['quarantine'],
                    authority_hold=authority['quarantine'], claims=len(authority['claims']),
                    investigator=inv['operations'][op.identity]['phase'],
                    policy=inv['policy_revision'], key_revoked=inv['keys']['owner']['alpha']['revoked_revision'],
                    evidence=[entry['result_digest'] for entry in inv['evidence']],
                    starts=self.device.starts.count(op.identity))


def code(reply):
    return reply.get('code', reply['kind'])


def historical_failures():
    def setup(drop=None):
        roles = []
        for i in (0, 1):
            offer = dict(id=i, mu=[0, 1], sigma=1, bins=[[.5, .5]], scope=['sensor'])
            roles.append(Agent(i, [.5, .5], [0, 1], offer,
                               lambda requester, token: dict(owner=1, requester=requester,
                                                              token=token, value=1.0)))
        wire = Transport(cap=50000, drop=drop)
        for role in roles:
            role.send = wire.register(role.id, role.receive)
        roles[0].send(1, 'query', [])
        return roles

    a, b = setup()
    a.send(1, 'reserve', [1, 100])
    a.send(1, 'cancel', 1)
    a.send(1, 'reserve', [1, 100])
    reopened = b.reservation == (0, 1, 100)

    a, b = setup(lambda packet: packet['kind'] == 'result')
    a.measure(1, 1)
    prior = a.p.tolist()
    cancelled = b.reservation is None
    wire = Transport(cap=50000)
    wire.register(0, a.receive)
    resend = wire.register(1, b.receive)
    resend(0, 'result', b.executions[(0, 1)])
    late = {'cancelled': cancelled, 'before': prior, 'after': a.p.tolist(),
            'accepted': (1, 1) in a.evidence}

    a, b = setup(lambda packet: packet['kind'] == 'cancel')
    a.measure(1, 1)
    for _ in range(5):
        a.measure(1, 2)
    stuck = {'time': b.clock, 'reservation': list(b.reservation), 'new_work_executed': (0, 2) in b.executions}
    return dict(stale_reservation_reopened=reopened, late_result=late, lost_cancel=stuck)


def repaired_failures(root):
    fx = Fixture(root)
    old, _, stale_reserve, stale_grant, old_execute = fx.ready('old')
    result = fx.send(old_execute)
    local_cancel = fx.inv.retire(old)
    cancelled = fx.send(local_cancel)
    _, _, _, _, delayed = fx.ready('next')
    fresh = fx.inv.begin('owner', 'sensor', 'run', 'fresh', spec='measure/v1',
                        capability='measure/v1', model='toy/v1', wait=30)
    ticket = fx.send(lifecycle.command('ticket', fresh))
    reserve = fx.inv.reserve(fresh, ticket, 10)
    stalled = [code(fx.send(reserve)) for _ in range(4)]
    fx.owner_clock.advance(10)
    replacement = fx.send(reserve)
    after = fx.send(stale_reserve)
    current = read_store(fx.owner_path)
    return dict(cancelled_sealed=code(cancelled), late_result=fx.inv.accept(old, result),
                retired_evidence=len(read_store(fx.investigator_path)['evidence']),
                stalled=stalled, after_advance=code(replacement),
                stale_reserve=code(after), stale_grant_stored=read_store(fx.owner_path)['operations'][old.identity]['grant'] == stale_grant,
                expired_execute=code(fx.send(delayed)), replacement_remains=current['live'] == fresh.identity)


def identity_cases(root):
    fx = Fixture(root)
    op, _, _, grant, execute = fx.ready()
    wrong_sender = code(fx.send(execute, sender='another-investigator'))
    denied = code(fx.send(lifecycle.command('ticket', fx.start('blocked', capability='forbidden'))))
    sealed = fx.send(execute)
    before = read_store(fx.investigator_path)
    variants = {}
    for field, replacement in (('eid', 'bad-id'), ('generation', 99), ('boot', 77),
                               ('evidence_id', 'bad-evidence'), ('grant_digest', 'bad-grant')):
        changed = copy.deepcopy(sealed)
        changed['body'][field] = replacement
        variants[field] = fx.inv.accept(op, changed)
    changed = copy.deepcopy(sealed)
    changed['body']['measurement']['value'] = 0
    variants['payload'] = fx.inv.accept(op, changed)
    variants['owner'] = fx.inv.accept(op, dict(sealed, owner='different'))
    second_keys = OwnerKeyStore.provision(fx.root / 'other-keys', 'different', 'alpha')
    variants['unknown_key'] = fx.inv.accept(op, dict(sealed, key_id='unregistered'))
    for field in ('boot', 'generation'):
        authenticated_wrong_fence = fx.keys.credential().sign(
            'result', 'investigator', dict(sealed['body'], **{field: grant['body'][field] + 1}))
        variants[f'authentic_wrong_{field}'] = fx.inv.accept(op, authenticated_wrong_fence)
    negative_unchanged = read_store(fx.investigator_path)['evidence'] == before['evidence']
    rotated = fx.keys.rotate('beta')
    fx.inv.enroll(rotated)
    fx.owner = fx.open_owner()
    alternate = fx.keys.credential().sign('result', 'investigator', sealed['body'])
    variants['trusted_replacement_key'] = fx.inv.accept(op, alternate)
    historical = fx.send(execute)
    ordered = dict(reversed(tuple(historical.items())))
    ordered['body'] = dict(reversed(tuple(historical['body'].items())))
    good = fx.inv.accept(op, ordered)
    verifier = SignatureTrust(fx.keys.public_key('alpha'))
    return dict(wrong_sender=wrong_sender, denied_capability=denied, tamper_verdicts=variants,
                no_negative_evidence=negative_unchanged, historical_unchanged=sealed == historical,
                accepted_reordered=good, public_separate=not hasattr(next(iter(verifier.keys.values())), 'sign'),
                public_different=second_keys.public_key().raw != fx.keys.public_key('alpha').raw,
                replay=fx.inv.accept(op, historical), committed=fx.committed(op))


def store_cases(root):
    rows = {}
    for kind in ('corrupt_schema', 'corrupt_state', 'corrupt_state_matching_witness',
                 'owner_restore', 'both_restore',
                 'investigator_restore', 'authority_missing', 'investigator_missing', 'owner_missing'):
        folder = root / kind
        folder.mkdir()
        fx = Fixture(folder)
        op, _, _, _, execute = fx.ready()
        owner_before = fx.owner_path.read_bytes()
        authority_before = fx.authority_path.read_bytes()
        investigator_before = fx.investigator_path.read_bytes()
        result = fx.send(execute)
        row = {}
        try:
            if kind == 'corrupt_schema':
                with sqlite3.connect(fx.owner_path) as db:
                    db.execute('CREATE TABLE extra (id INTEGER)')
                fx.open_owner()
            elif kind in ('corrupt_state', 'corrupt_state_matching_witness'):
                current = read_store(fx.owner_path)
                current['high'] = 0
                with sqlite3.connect(fx.owner_path) as db:
                    db.execute('UPDATE state SET body=? WHERE id=1', (lifecycle.wire(current).decode(),))
                if kind == 'corrupt_state_matching_witness':
                    # Isolate semantic validation from the separate digest check.
                    with sqlite3.connect(fx.authority_path) as db:
                        journal = json.loads(db.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
                        journal['head'] = lifecycle.digest(current)
                        db.execute('UPDATE state SET body=? WHERE id=1', (lifecycle.wire(journal).decode(),))
                fx.open_owner()
            elif kind in ('owner_restore', 'both_restore'):
                fx.owner_path.write_bytes(owner_before)
                if kind == 'both_restore':
                    fx.authority_path.write_bytes(authority_before)
                    row['replayed'] = code(fx.send(execute))
                else:
                    fx.open_owner()
            elif kind == 'investigator_restore':
                fx.inv.revoke_key('owner', 'alpha')
                row['revocation_was_committed'] = read_store(fx.investigator_path)['policy_revision'] == 2
                fx.investigator_path.write_bytes(investigator_before)
                row['restored_replay'] = fx.inv.accept(op, result)
                row['restored_evidence'] = len(read_store(fx.investigator_path)['evidence'])
            elif kind == 'authority_missing':
                fx.authority_path.unlink()
                fx.open_authority()
            elif kind == 'investigator_missing':
                fx.investigator_path.unlink()
                fx.inv.accept(op, result)
            else:
                fx.owner_path.unlink()
                fx.open_owner()
        except (durability.Quarantined, atomic.PolicyUnavailable) as error:
            row.update(refused=type(error).__name__, reason=str(error))
        if kind == 'owner_restore':
            try:
                fx.send(execute)
            except durability.Quarantined:
                row['old_actor_blocked'] = True
            else:
                row['old_actor_blocked'] = False
        if fx.authority_path.exists():
            row['authority_latched'] = read_store(fx.authority_path)['quarantine'] is not None
        row['starts'] = fx.device.starts.count(op.identity)
        rows[kind] = row
    return rows


def transport_cases(root):
    fx = Fixture(root)
    op, _, _, _, execute = fx.ready()
    replies = []
    wire = Transport(seed=501, cap=30000, retries=2,
                     drop=lambda p: p['kind'] == 'ack' and p['src'] == 'owner' and p['dst'] == 'investigator')

    def owner_receive(packet):
        replies.append(fx.send(packet['payload'], sender=packet['src']))
        # Processing here means the callback completed. Application status is separate.
        return True

    owner_tx = wire.register('owner', owner_receive)
    receipts = []
    investigator_tx = wire.register('investigator',
                                    lambda p: receipts.append(fx.inv.accept(op, p['payload'])))
    intruder_tx = wire.register('intruder', lambda p: None)
    wrong_ok = intruder_tx('owner', 'execute', execute)
    wrong_reply = code(replies.pop())
    after_wrong = len(fx.device.starts)
    confirm = investigator_tx('owner', 'execute', execute)
    observed_status = wire.last_status
    owner_replies = len(replies)
    result = replies[-1]
    first_id = wire.events[-1]['packet']['id']
    request_events = [e for e in wire.events if e['packet']['id'] == first_id]
    counts = {
        'delivered_retries': sum(e['status'] == 'delivered' and e['packet']['kind'] == 'execute'
                                 and e['packet']['attempt'] > 0 for e in request_events),
        'lost_acks': sum(e['status'] == 'loss' and e['packet']['kind'] == 'ack' for e in request_events),
    }
    wire.cap = wire.bytes
    cap_events_start = len(wire.events)
    result_blocked = not owner_tx('investigator', 'result', result)
    cap_events = wire.events[cap_events_start:]
    no_evidence = not read_store(fx.investigator_path)['evidence']
    wire.cap += 30000
    result_delivery = owner_tx('investigator', 'result', result)
    wire.unavailable.add('owner')
    unavailable_start = len(wire.events)
    owner_unavailable = not investigator_tx('owner', 'execute', execute)
    unavailable_events = wire.events[unavailable_start:]
    return dict(wrong_sender_application=wrong_reply, wrong_sender_confirmed=wrong_ok,
                wrong_sender_starts=after_wrong, execute_confirmed=confirm,
                transport_status=observed_status, owner_replies=owner_replies,
                duplicate_frames=wire.duplicates, **counts, result_blocked=result_blocked,
                cap_counted_as_retry= sum(e['packet']['attempt'] > 0 for e in cap_events),
                cap_actual_wire_retries=sum(e['charged'] > 0 and e['packet']['attempt'] > 0
                                            for e in cap_events),
                cap_zero_charged=all(e['status'] == 'budget' and e['charged'] == 0 for e in cap_events),
                evidence_absent_until_delivery=no_evidence, result_delivery=result_delivery,
                receipts=receipts, unavailable=owner_unavailable,
                unavailable_attempts=[e['status'] for e in unavailable_events],
                bytes_reconciled=wire.bytes == sum(e['charged'] for e in wire.events),
                state=fx.committed(op))


def revoke_race(root, order):
    fx = Fixture(root)
    op, _, _, _, execute = fx.ready()
    result = fx.send(execute)
    revision_event, stage_event, attempted_writer = Event(), Event(), Event()
    gate = Barrier(2, timeout=5)
    original = durability.ExistingSnapshot.connect
    from threading import current_thread

    @contextmanager
    def observed_connect(store):
        with original(store) as db:
            if current_thread().name == 'revoker_0':
                db.set_trace_callback(lambda sql: attempted_writer.set() if sql == 'BEGIN IMMEDIATE' else None)
            yield db

    def stage():
        stage_event.set()
        if order == 'revoke-first':
            assert revision_event.wait(5)
        elif order == 'free':
            gate.wait()

    def hold(_fault, boundary):
        if order == 'accept-first' and boundary == 'before_apply_commit':
            stage_event.set()
            assert attempted_writer.wait(5)
            assert not revision_event.is_set()

    def revoke():
        assert stage_event.wait(5)
        if order == 'free':
            gate.wait()
        revision = fx.inv.revoke_key('owner', 'alpha')
        revision_event.set()
        return revision

    with (ThreadPoolExecutor(1) as accepting, ThreadPoolExecutor(1, thread_name_prefix='revoker') as revokers,
          patch.object(durability.ExistingSnapshot, 'connect', observed_connect),
          patch.object(atomic, 'crash', hold)):
        accepted = accepting.submit(fx.inv.accept, op, result,
                                    before_commit=None if order == 'accept-first' else stage)
        revoked = revokers.submit(revoke)
        verdict, policy = accepted.result(timeout=9), revoked.result(timeout=9)
    state = read_store(fx.investigator_path)
    evidence = copy.deepcopy(state['evidence'])
    reheard = fx.inv.accept(op, result)
    return dict(order=order, acceptance=verdict, revoke_revision=policy,
                observed_write_attempt=attempted_writer.is_set(),
                accepted_revisions=[entry['policy_revision'] for entry in evidence],
                replay_after_revocation=reheard,
                immutable=read_store(fx.investigator_path)['evidence'] == evidence, committed=fx.committed(op))


def cancellation_race(root):
    fx = Fixture(root)
    op, _, stale_reserve, _, execute = fx.ready()
    entered, allow_completion = Event(), Event()
    device_call = fx.device.invoke

    def delayed(*args, **kwargs):
        entered.set()
        assert allow_completion.wait(5)
        return device_call(*args, **kwargs)

    fx.device.invoke = delayed
    with ThreadPoolExecutor(2) as pool:
        execution = pool.submit(fx.send, execute)
        try:
            assert entered.wait(5)
            cancel = fx.inv.retire(op)
            cancelling = pool.submit(fx.send, cancel)
        finally:
            allow_completion.set()
        result = execution.result(timeout=8)
        cancellation = cancelling.result(timeout=8)
    return dict(result=code(result), cancel=code(cancellation), stale_reserve=code(fx.send(stale_reserve)),
                investigator=fx.inv.accept(op, result), committed=fx.committed(op))


def contention(root):
    fx = Fixture(root)
    old, _, reserve, old_grant, execute = fx.ready()
    # A distinct investigator with a separate trust and operation journal.
    other = atomic.AtomicInvestigator(fx.root / 'second.sqlite', 'second', 'install', lifecycle.Clock(),
                                      create=True)
    other.enroll(fx.keys.public_key())
    op = other.begin('owner', 'sensor', 'run', 'slot', spec='measure/v1', capability='measure/v1',
                     model='toy/v1', wait=30)
    ticket = fx.send(lifecycle.command('ticket', op), sender='second')
    request = other.reserve(op, ticket, 10)
    blocked = code(fx.send(request, sender='second'))
    valid_cancel = fx.inv.retire(old)
    cancel_result = code(fx.send(valid_cancel))
    stale = code(fx.send(reserve))
    late_execute = code(fx.send(execute))
    new_grant = fx.send(request, sender='second')
    new_execute = other.grant(op, new_grant)
    result = fx.send(new_execute, sender='second')
    return dict(blocked=blocked, cancel=cancel_result, stale=stale, late_execute=late_execute,
                old_generation=old_grant['body']['generation'], new_generation=new_grant['body']['generation'],
                old_starts=fx.device.starts.count(old.identity), new_starts=fx.device.starts.count(op.identity),
                accepted=other.accept(op, result))


def counter_rollback(root):
    fx = Fixture(root)
    base_owner, base_authority = fx.owner_path.read_bytes(), fx.authority_path.read_bytes()
    for index in range(3):
        _, _, _, _, execute = fx.ready(f'advance-{index}')
        fx.send(execute)
        fx.owner = fx.open_owner()
    advanced = read_store(fx.owner_path)
    fx.owner_path.write_bytes(base_owner)
    fx.authority_path.write_bytes(base_authority)
    fx.owner = fx.open_owner()
    restored = read_store(fx.owner_path)
    return dict(original_boot=advanced['boot'], original_high=advanced['high'],
                recovered_boot=restored['boot'], recovered_high=restored['high'],
                quarantine=read_store(fx.authority_path)['quarantine'])


def registry_restore(root):
    fx = Fixture(root)
    old_registry = (fx.owner_keys / 'registry.json').read_bytes()
    fx.keys.rotate('beta')
    fx.inv.enroll(fx.keys.public_key())
    fx.owner = fx.open_owner()
    op, _, _, grant, execute = fx.ready('rotated')
    accepted = fx.inv.accept(op, fx.send(execute))
    (fx.owner_keys / 'registry.json').write_bytes(old_registry)
    fx.owner = fx.open_owner()
    newer, _, _, new_grant, fresh_execute = fx.ready('after-key-restore')
    return dict(rotated=grant['key_id'], restored=new_grant['key_id'], boot_advanced=new_grant['body']['boot'] > grant['body']['boot'],
                before=accepted, after=fx.inv.accept(newer, fx.send(fresh_execute)),
                previous_key_still_trusted=read_store(fx.investigator_path)['keys']['owner']['alpha']['revoked_revision'] is None)


def duplicates_and_local_revocation(root):
    fx = Fixture(root)
    op, _, _, _, execute = fx.ready('duplicate')
    result = fx.send(execute)
    gate = Barrier(2, timeout=5)
    with ThreadPoolExecutor(2) as pool:
        outcomes = [pool.submit(fx.inv.accept, op, result, before_commit=gate.wait) for _ in range(2)]
        verdicts = sorted(future.result(timeout=8) for future in outcomes)
    phase = fx.committed(op)
    pending, _, _, _, now_revoked = fx.ready('local-revocation')
    fx.inv.revoke_key('owner', 'alpha')
    remote = fx.send(now_revoked)
    local = fx.inv.accept(pending, remote)
    return dict(duplicate_verdicts=verdicts, after_duplicates=phase, remote_after_revoke=code(remote),
                local_after_revoke=local, after_revocation=fx.committed(pending))


def state_sequence(root, actions):
    fx = Fixture(root)
    op, _, reserve, grant, execute = fx.ready()
    pending_result, cancel = None, None
    rows, inconsistencies = [], []
    start = fx.committed(op)
    for step, action in enumerate(actions):
        before = fx.committed(op)
        verdict = None
        if action == 'execute':
            reply = fx.send(execute)
            verdict = code(reply)
            if verdict == 'result':
                pending_result = reply
        elif action == 'deliver' and pending_result:
            verdict = fx.inv.accept(op, pending_result)
        elif action == 'retire':
            cancel = fx.inv.retire(op) or cancel
        elif action == 'cancel' and cancel:
            verdict = code(fx.send(cancel))
        elif action == 'reserve-replay':
            verdict = code(fx.send(reserve))
        elif action == 'grant-replay':
            verdict = 'execute' if fx.inv.grant(op, grant) else 'refused'
        elif action == 'owner-restart':
            fx.owner_clock = lifecycle.Clock()
            fx.owner = fx.open_owner()
        elif action == 'investigator-restart':
            fx.investigator_clock = lifecycle.Clock()
            fx.inv = fx.open_investigator()
        elif action == 'elapse':
            fx.owner_clock.advance(10)
        elif action == 'revoke':
            verdict = fx.inv.revoke_key('owner', 'alpha')
        after = fx.committed(op)
        problem = []
        if after['starts'] > 1 or after['claims'] < after['starts']:
            problem.append('duplicate or unclaimed execution')
        if tuple(after['evidence'][:len(before['evidence'])]) != tuple(before['evidence']) or len(after['evidence']) > 1:
            problem.append('evidence was overwritten or repeated')
        if len(after['evidence']) > len(before['evidence']) and (
                action != 'deliver' or before['investigator'] != 'AWAIT_RESULT' or before['key_revoked'] is not None
                or before['owner'] != 'SEALED'):
            problem.append('evidence appended outside valid transition')
        if after['high'] < before['high'] or after['owner_boot'] < before['owner_boot'] or after['policy'] < before['policy']:
            problem.append('intact history regressed')
        if before['investigator'] == 'RETIRED' and after['investigator'] != 'RETIRED':
            problem.append('retired investigator slot reopened')
        if before['owner'] in {'SEALED', 'CANCELLED', 'EXPIRED', 'ABORTED', 'UNCERTAIN'} and after['owner'] != before['owner']:
            problem.append('terminal reservation reopened')
        if problem:
            inconsistencies.append(dict(step=step, action=action, errors=problem, before=before, after=after))
        rows.append(dict(action=action, verdict=verdict, after=after))
    return dict(initial=start, trace=rows, failures=inconsistencies)


def kill_self(cut):
    print(json.dumps({'cut': cut}), flush=True)
    os.kill(os.getpid(), signal.SIGKILL)
    raise RuntimeError('SIGKILL did not terminate worker')


def crash_worker(root, cut):
    fx = Fixture(root)
    evidence_cut = cut.startswith(('accept', 'revoke'))
    if evidence_cut:
        previous, _, _, _, earlier = fx.ready('earlier')
        assert fx.inv.accept(previous, fx.send(earlier)) == 'ACCEPTED'
    op, _, _, _, execute = fx.ready()
    (root / 'request.json').write_bytes(lifecycle.wire(execute))
    if evidence_cut:
        result = fx.send(execute)
        (root / 'result.json').write_bytes(lifecycle.wire(result))
    fx.device.kill_during_start = cut == 'device_started'

    def at_transition(_fault, boundary):
        matches = {'intent_committed': 'after_intent', 'claim_committed': 'after_authority_claim',
                   'seal_committed': 'after_seal', 'accept_committed': 'after_apply_commit',
                   'revoke_committed': 'after_revocation_commit'}
        if matches.get(cut) == boundary:
            kill_self(cut)

    original_advance = durability.ExecutionAuthority.advance

    def ahead(authority, previous, updated):
        original_advance(authority, previous, updated)
        if cut == 'witness_ahead' and updated['operations'][op.identity]['phase'] == 'SEALED':
            kill_self(cut)

    original_connect = sqlite3.connect

    class ObserveCommit(sqlite3.Connection):
        def commit(self):
            name = Path(self.execute('PRAGMA database_list').fetchone()[2])
            raw = self.execute('SELECT body FROM state WHERE id=1').fetchone()[0]
            state = json.loads(raw)
            database = {'intent_sql': fx.owner_path, 'claim_sql': fx.authority_path,
                        'accept_sql': fx.investigator_path, 'revoke_sql': fx.investigator_path}[cut]
            if name == database:
                if cut == 'intent_sql':
                    reached = state['operations'][op.identity]['phase'] == 'INTENT'
                elif cut == 'claim_sql':
                    reached = op.identity in state['claims']
                elif cut == 'accept_sql':
                    reached = state['operations'][op.identity]['phase'] == 'ACCEPTED'
                else:
                    reached = state['keys']['owner']['alpha']['revoked_revision'] is not None
                if reached:
                    assert Path(str(name) + '-journal').stat().st_size > 0
                    kill_self(cut)
            return super().commit()

    def connect(*args, **kwargs):
        return original_connect(*args, factory=ObserveCommit, **kwargs) if cut.endswith('_sql') else original_connect(*args, **kwargs)

    with (patch.object(lifecycle, 'crash', at_transition), patch.object(durability, 'crash', at_transition),
          patch.object(atomic, 'crash', at_transition), patch.object(sqlite3, 'connect', connect),
          patch.object(durability.ExecutionAuthority, 'advance', ahead)):
        if cut.startswith('accept'):
            fx.inv.accept(op, result)
        elif cut.startswith('revoke'):
            fx.inv.revoke_key('owner', 'alpha')
        else:
            fx.send(execute)
    raise RuntimeError(f'worker missed cut {cut}')


def crash_case(root, cut):
    worker = subprocess.run([sys.executable, '-B', __file__, '--worker', str(root), cut],
                            capture_output=True, text=True, timeout=12)
    if worker.returncode != -signal.SIGKILL or json.loads(worker.stdout) != {'cut': cut}:
        raise RuntimeError(f'wrong worker outcome: {worker.returncode} {worker.stderr} {worker.stdout}')
    execute = json.loads((root / 'request.json').read_bytes())
    op = lifecycle.Operation(**execute['operation'])
    device = ProbeDevice(root / 'device.log')
    before_device = device.events
    owner_path, authority_path = root / 'owner.sqlite', root / 'authority.sqlite'
    inv_path = root / 'investigator.sqlite'
    journals = [Path(str(path) + '-journal') for path in (owner_path, authority_path, inv_path)]
    pending_bytes = [path.stat().st_size if path.exists() else 0 for path in journals]
    owner_before, authority_before, inv_before = map(recover_store, (owner_path, authority_path, inv_path))
    keys = OwnerKeyStore(root / 'owner-keys', 'owner')
    authority = durability.ExecutionAuthority(authority_path, 'owner', 'sensor')
    try:
        owner = SignatureOwner(owner_path, keys, 'sensor', lifecycle.Clock(), device,
                               lambda op: True, authority)
        replay = code(owner.handle('investigator', execute))
    except durability.Quarantined:
        replay = 'HISTORY_QUARANTINE'
    inv = atomic.AtomicInvestigator(inv_path, 'investigator', 'install', lifecycle.Clock())
    result_file = root / 'result.json'
    evidence_replay = inv.accept(op, json.loads(result_file.read_bytes())) if result_file.exists() else None
    owner_after, authority_after, inv_after = map(read_store, (owner_path, authority_path, inv_path))
    observation = dict(cut=cut, exit=worker.returncode, pending_journal_bytes=pending_bytes,
                owner_before=owner_before['operations'][op.identity]['phase'],
                owner_after=owner_after['operations'][op.identity]['phase'],
                owner_replay=replay, claimed_before=len(authority_before['claims']),
                claimed_after=len(authority_after['claims']),
                owner_hold=owner_after['quarantine'], authority_hold=authority_after['quarantine'],
                starts=device.starts.count(op.identity), replay_started=before_device != device.events,
                evidence_before=len(inv_before['evidence']), evidence_after=len(inv_after['evidence']),
                evidence_replay=evidence_replay, unchanged_evidence=inv_after['evidence'] == inv_before['evidence'],
                revocation_before=inv_before['keys']['owner']['alpha']['revoked_revision'],
                revocation_after=inv_after['keys']['owner']['alpha']['revoked_revision'],
                investigator_after=inv_after['operations'][op.identity]['phase'])
    if cut == 'device_started' and replay == 'UNCERTAIN':
        fresh = inv.begin('owner', 'sensor', 'run', 'after-restart', spec='measure/v1',
                          capability='measure/v1', model='toy/v1', wait=30)
        ticket = owner.handle('investigator', lifecycle.command('ticket', fresh))
        reserve = inv.reserve(fresh, ticket, 10)
        held = code(owner.handle('investigator', reserve))
        premature = owner.reconcile()
        device.record('settled', op.identity)
        cleared = owner.reconcile()
        granted = code(owner.handle('investigator', reserve))
        observation['reconciliation'] = [held, premature, cleared, granted,
                                         code(owner.handle('investigator', execute))]
    return observation


def summarize_checks(data):
    """Independent acceptance criteria for expected controls and observed counterexamples."""
    errors = []
    for row in data['schedules']:
        if row.get('error') or row['failures']:
            errors.append(dict(case='seeded-sequence', trace=row))
    expected_crashes = {
        'intent_sql': ('GRANTED', 'HISTORY_QUARANTINE', 0, 0, 0, None),
        'intent_committed': ('INTENT', 'UNCERTAIN', 0, 0, 0, None),
        'claim_sql': ('INTENT', 'UNCERTAIN', 0, 0, 0, None),
        'claim_committed': ('INTENT', 'UNCERTAIN', 1, 0, 0, None),
        'device_started': ('INTENT', 'UNCERTAIN', 1, 1, 0, None),
        'witness_ahead': ('INTENT', 'HISTORY_QUARANTINE', 1, 1, 0, None),
        'seal_committed': ('SEALED', 'result', 1, 1, 0, None),
        'accept_sql': ('SEALED', 'result', 2, 1, 1, None),
        'revoke_sql': ('SEALED', 'result', 2, 1, 1, None),
        'accept_committed': ('SEALED', 'result', 2, 1, 2, None),
        'revoke_committed': ('SEALED', 'result', 2, 1, 1, 2),
    }
    for row in data['crashes']:
        if 'error' in row:
            errors.append(dict(case='crash', trace=row))
            continue
        observed = tuple(row[field] for field in ('owner_before', 'owner_replay', 'claimed_before',
                                                  'starts', 'evidence_before', 'revocation_before'))
        if (observed != expected_crashes[row['cut']] or row['replay_started']
                or not row['unchanged_evidence'] or row['revocation_before'] != row['revocation_after']
                or row['cut'].endswith('_sql') and not any(row['pending_journal_bytes'])
                or row['cut'] == 'device_started' and row.get('reconciliation')
                != ['QUARANTINED', False, True, 'grant', 'UNCERTAIN']):
            errors.append(dict(case='crash', trace=row, expected=expected_crashes[row['cut']]))
    for row in data['races']:
        if 'error' in row:
            errors.append(dict(case='race', trace=row))
            continue
        accepted = row['acceptance'] == 'ACCEPTED'
        valid = (row['observed_write_attempt'] and row['revoke_revision'] == row['committed']['key_revoked'] == 2
                 and row['accepted_revisions'] == ([1] if accepted else [])
                 and row['replay_after_revocation'] == 'INVALID_AUTH_OR_BINDING'
                 and row['immutable'] and row['committed']['starts'] == 1
                 and (row['order'] == 'free' or accepted == (row['order'] == 'accept-first')))
        if not valid:
            errors.append(dict(case='race', trace=row))
    return errors


def observations():
    result = dict(schema=1, checkpoint=CHECKPOINT, python=sys.version.split()[0],
                  sqlite=sqlite3.sqlite_version, seeds=SEEDS)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        def probe(name, action):
            folder = root / name
            folder.mkdir()
            try:
                return action(folder)
            except Exception as error:
                return dict(error=f'{type(error).__name__}: {error}')

        result.update(historical=historical_failures(), repaired=probe('repaired', repaired_failures),
                      identity=probe('identity', identity_cases), stores=probe('stores', store_cases),
                      transport=probe('transport', transport_cases), cancellation=probe('cancel', cancellation_race),
                      contention=probe('contention', contention), registry=probe('registry', registry_restore),
                      duplicates=probe('duplicates', duplicates_and_local_revocation),
                      counters=probe('counters', counter_rollback))
        result['schedules'] = schedules = []
        universe = ['execute', 'execute', 'deliver', 'deliver', 'retire', 'cancel', 'reserve-replay',
                    'grant-replay', 'owner-restart', 'investigator-restart', 'elapse', 'revoke']
        for seed in SEEDS:
            rng = random.Random(seed)
            for index in range(SCHEDULES_PER_SEED):
                actions = universe.copy()
                rng.shuffle(actions)
                trace = probe(f'schedule-{seed}-{index}', lambda path: state_sequence(path, actions))
                schedules.append(dict(seed=seed, index=index, actions=actions, **trace))
        result['races'] = [dict(order=order, **{k: v for k, v in probe(
            f'race-{index}', lambda path: revoke_race(path, order)).items() if k != 'order'})
            for index, order in enumerate(('revoke-first', 'accept-first', 'free') * 4)]
        result['crashes'] = [dict(cut=cut, **{k: v for k, v in probe(
            f'crash-{cut}', lambda path: crash_case(path, cut)).items() if k != 'cut'})
            for cut in WRITER_CUTS]
    result['confirmed_counterexamples'] = {
        'coordinated_owner_authority_restore': 'stores.both_restore',
        'coordinated_counter_regression': 'counters',
        'restored_investigator_policy': 'stores.investigator_restore',
        'restored_owner_key_selection': 'registry',
        'legacy_stale_reservation_late_result_lost_cancel': 'historical',
        'transport_processing_is_not_application_acceptance': 'transport',
    }
    result['unexpected_failures'] = summarize_checks(result)
    result['unexpected_failures'] += [
        dict(case=name, trace=observed) for name, observed in result.items()
        if isinstance(observed, dict) and 'error' in observed
    ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', nargs=2)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.worker:
        crash_worker(Path(args.worker[0]), args.worker[1])
    elif args.output:
        with args.output.open('x') as stream:
            records = observations()
            json.dump(records, stream, indent=2, sort_keys=True)
            stream.write('\n')
        if records['unexpected_failures']:
            raise SystemExit(1)
    else:
        parser.error('--output is required')


if __name__ == '__main__':
    main()
