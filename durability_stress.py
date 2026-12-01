"""Reproduce process-kill and seeded evidence for the isolated repair profile."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import random
import selectors
import signal
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch

import experiment_protocol as legacy
import experiment_durability as durability
from protocol_stress import JournalDevice, stop


TRANSITION_CUTS = ('owner_boot', 'ticket_commit', 'grant_commit', 'cancel_commit',
                   'expire_commit', 'reconcile_commit')
CUTS = TRANSITION_CUTS + ('before_intent', 'after_intent', 'after_authority_claim', 'during_invocation',
        'after_invocation', 'before_seal_commit', 'after_witness', 'after_seal',
        'claim_sql_uncommitted', 'seal_sql_uncommitted',
        'before_apply_commit', 'after_apply_commit')
SEED = 58421


def fixture_credential():
    return legacy.Credential('owner', 'k1', b'simulation-test-secret-1')


class Fixture:
    def __init__(self, path, *, device=None):
        self.path = Path(path)
        self.owner_db = self.path / 'owner.sqlite'
        self.investigator_db = self.path / 'investigator.sqlite'
        self.authority_db = self.path / 'authority.sqlite'
        self.key = fixture_credential()
        self.device = device if device is not None else legacy.SimulatedActuator()
        self.authority = self.open_authority(create=True)
        self.owner = self.open_owner(create=True)
        self.investigator = self.open_investigator(create=True)

    def open_authority(self, *, create=False):
        return durability.ExecutionAuthority(self.authority_db, 'owner', 'sensor', create=create)

    def open_owner(self, *, create=False, key=None, authority=None):
        return durability.DurableOwner(self.owner_db, key or self.key, 'sensor', legacy.Clock(),
                                      self.device, lambda op: op.capability == 'measure/v1',
                                      authority or self.authority, create=create)

    def open_investigator(self, *, create=False):
        return legacy.Investigator(self.investigator_db, 'researcher', 'installation',
                                   legacy.Clock(100), legacy.Trust(self.key), create=create)

    def send(self, packet, *, fault=None):
        return self.owner.handle('researcher', packet, fault=fault)

    def prepare(self, slot='slot'):
        op = self.investigator.begin('owner', 'sensor', 'run', slot, spec='test/v1',
                                     capability='measure/v1', model='toy/v1', wait=30)
        ticket = self.send(legacy.command('ticket', op))
        return op, self.investigator.reserve(op, ticket, 10)

    def ready(self, slot='slot'):
        op, reserve = self.prepare(slot)
        grant = self.send(reserve)
        return op, reserve, grant, self.investigator.grant(op, grant)


def crash_worker(path, cut):
    fx = Fixture(path, device=JournalDevice(path / 'device.jsonl'))
    op, _, grant, execute = fx.ready()
    (path / 'execute.json').write_bytes(legacy.wire(execute))
    if cut.endswith('apply_commit'):
        result = fx.send(execute)
        (path / 'result.json').write_bytes(legacy.wire(result))

    def hook(fault, boundary):
        if fault == boundary:
            stop(boundary)

    if cut == 'reconcile_commit':
        try:
            fx.send(execute, fault='after_intent')
        except legacy.InjectedCrash:
            pass
        fx.owner = fx.open_owner()
    if cut == 'expire_commit':
        fx.owner.clock.advance(10)
    if cut in ('ticket_commit', 'grant_commit'):
        follow = fx.investigator.begin('owner', 'sensor', 'run', 'follow', spec='test/v1',
                                         capability='measure/v1', model='toy/v1', wait=30)
        ticket_command = legacy.command('ticket', follow)
        (path / 'follow.json').write_bytes(legacy.wire(follow.identity))
        if cut == 'grant_commit':
            ticket = fx.send(ticket_command)
            reserve = fx.investigator.reserve(follow, ticket, 10)
            fx.send(legacy.command('cancel', op, grant=grant))

    actions = {
        'owner_boot': fx.open_owner,
        'ticket_commit': lambda: fx.send(ticket_command),
        'grant_commit': lambda: fx.send(reserve),
        'cancel_commit': lambda: fx.send(legacy.command('cancel', op, grant=grant)),
        'expire_commit': lambda: fx.send(legacy.command('status', op)),
        'reconcile_commit': fx.owner.reconcile,
    }
    if cut in actions:
        original_update = durability.WitnessedSnapshot.update

        @contextmanager
        def stop_after_commit(store):
            with original_update(store) as state:
                yield state
            stop(cut)

        with patch.object(durability.WitnessedSnapshot, 'update', stop_after_commit):
            actions[cut]()

    if cut in ('claim_sql_uncommitted', 'seal_sql_uncommitted'):
        original_connect = sqlite3.connect

        class StopBeforeCommit(sqlite3.Connection):
            def commit(self):
                name = Path(self.execute('PRAGMA database_list').fetchone()[2])
                body = json.loads(self.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
                is_claim = name == fx.authority_db and op.identity in body['claims']
                is_seal = (name == fx.owner_db
                           and body['operations'][op.identity]['phase'] == 'SEALED')
                if (cut == 'claim_sql_uncommitted' and is_claim
                        or cut == 'seal_sql_uncommitted' and is_seal):
                    assert Path(str(name) + '-journal').stat().st_size > 0
                    stop(cut)
                return super().commit()

        def connect(*args, **kwargs):
            return original_connect(*args, factory=StopBeforeCommit, **kwargs)

        with patch.object(sqlite3, 'connect', connect):
            fx.send(execute)

    original = durability.ExecutionAuthority.advance

    def witness(self, previous, updated):
        original(self, previous, updated)
        if updated['operations'][op.identity]['phase'] == 'SEALED':
            stop('after_witness')

    with (patch.object(legacy, 'crash', hook), patch.object(durability, 'crash', hook),
          patch.object(durability.ExecutionAuthority, 'advance',
                       witness if cut == 'after_witness' else original)):
        if cut.endswith('apply_commit'):
            fx.investigator.accept(op, result, fault=cut)
        else:
            fx.send(execute, fault=cut)
    raise RuntimeError(f'fault not reached: {cut}')


def kill_worker(path, cut):
    child = subprocess.Popen([sys.executable, '-B', __file__, '--worker', str(path), cut],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            if not selector.select(timeout=10):
                raise TimeoutError(cut)
            line = child.stdout.readline()
        if not line:
            raise RuntimeError(child.stderr.read().decode())
        assert json.loads(line) == {'stopped': cut, 'pid': child.pid}
        _, status = os.waitpid(child.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGSTOP
        child.kill()
        code = child.wait(timeout=5)
        assert code == -signal.SIGKILL
        return code
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        child.stdout.close()
        child.stderr.close()


def crash_probe(path, cut):
    exit_code = kill_worker(path, cut)
    execute = json.loads((path / 'execute.json').read_bytes())
    op = legacy.Operation(**execute['operation'])
    key = fixture_credential()
    device = JournalDevice(path / 'device.jsonl')
    authority = durability.ExecutionAuthority(path / 'authority.sqlite', 'owner', 'sensor')
    before = device.events()
    raw = durability.open_checked(path / 'owner.sqlite', ['owner', 'sensor'], {}, create=False).read()
    follow = json.loads((path / 'follow.json').read_bytes()) if (path / 'follow.json').exists() else None
    failure = None
    replay = None
    try:
        owner = durability.DurableOwner(path / 'owner.sqlite', key, 'sensor', legacy.Clock(),
                                       device, lambda op: True, authority)
        response = owner.handle('researcher', execute)
        phase = owner.store.read()['operations'][op.identity]['phase']
        replay = response.get('code', response['kind'])
    except durability.Quarantined as error:
        phase, failure = 'QUARANTINED', str(error)
    investigator = legacy.Investigator(path / 'investigator.sqlite', 'researcher',
                                        'installation', legacy.Clock(), legacy.Trust(key))
    after = device.events()
    observation = dict(cut=cut, exit=exit_code, phase=phase, replay=replay, recovery_error=failure,
                       starts=sum(event[0] == 'start' for event in after), replay_invoked=before != after,
                       claim_count=len(authority.store.read()['claims']),
                       posterior=investigator.posterior('run'), boot_before_restart=raw['boot'],
                       quarantine_before_restart=raw['quarantine'],
                       follow_phase=raw['operations'].get(follow, {}).get('phase'),
                       history_quarantined=bool(authority.store.read()['quarantine']))
    if cut == 'during_invocation' and phase == 'UNCERTAIN':
        fresh = investigator.begin('owner', 'sensor', 'run', 'after-recovery', spec='test/v1',
                                   capability='measure/v1', model='toy/v1', wait=30)
        ticket = owner.handle('researcher', legacy.command('ticket', fresh))
        reserve = investigator.reserve(fresh, ticket, 10)
        blocked = owner.handle('researcher', reserve)['code']
        idle_before = owner.reconcile()
        device.record('settled', op.identity)
        cleared = owner.reconcile()
        granted = owner.handle('researcher', reserve)['kind']
        replay_after_clear = owner.handle('researcher', execute)['code']
        observation['device_reconciliation'] = [blocked, idle_before, cleared, granted,
                                                replay_after_clear]
    return observation


def schedules(seed=SEED, count=32):
    rng = random.Random(seed)
    traces = []
    for index in range(count):
        with tempfile.TemporaryDirectory() as directory:
            fx = Fixture(directory)
            old, reserve, _, execute = fx.ready()
            cancel = fx.investigator.retire(old)
            condition = index % 3
            if condition == 0:
                fx.send(cancel)
            elif condition == 1:
                fx.owner.clock.advance(10)
            else:
                fx.owner = fx.open_owner()
            new, _, _, run = fx.ready()
            packets = [('old_reserve', reserve), ('old_execute', execute), ('old_cancel', cancel),
                       ('new_execute', run), ('new_execute', run)]
            rng.shuffle(packets)
            events = []
            for name, message in packets:
                reply = fx.send(message)
                events.append([name, reply.get('code', reply['kind'])])
                if reply['kind'] == 'result':
                    events[-1].append(fx.investigator.accept(new, reply))
            traces.append(dict(index=index, condition=condition, events=events,
                               old_starts=fx.device.invocations.count(old.identity),
                               new_starts=fx.device.invocations.count(new.identity),
                               posterior=fx.investigator.posterior('run')))
    return traces


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', nargs=2)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.worker:
        crash_worker(Path(args.worker[0]), args.worker[1])
    elif args.output:
        from test_experiment_durability import observations
        with args.output.open('x') as stream:
            json.dump(observations(), stream, indent=2, sort_keys=True)
            stream.write('\n')
    else:
        parser.error('--output is required')


if __name__ == '__main__':
    main()
