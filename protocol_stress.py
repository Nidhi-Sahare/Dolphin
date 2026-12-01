"""Run isolated process-kill probes against the unchanged protocol prototype."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import selectors
import signal
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

import experiment_protocol as protocol
from test_experiment_protocol import Fixture


OWNER_CUTS = ('owner_boot', 'ticket', 'grant', 'before_intent', 'after_intent',
              'during_invocation', 'after_invocation', 'before_seal_commit', 'seal_hot_journal',
              'after_seal',
              'owner_cancel', 'owner_expire', 'reconcile')
INVESTIGATOR_CUTS = ('investigator_boot', 'begin', 'reserve', 'ready_execute', 'retire',
                     'before_apply_commit', 'apply_hot_journal', 'after_apply_commit')


class JournalDevice:
    """Fake actuator whose invocation marker survives the worker process."""

    def __init__(self, path):
        self.path = path

    def events(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()] if self.path.exists() else []

    def record(self, kind, eid):
        with self.path.open('ab') as stream:
            stream.write(protocol.wire([kind, eid]) + b'\n')
            stream.flush()
            os.fsync(stream.fileno())

    def quiescent(self):
        events = self.events()
        return not events or events[-1][0] != 'start'

    def invoke(self, op, *, fault=None):
        self.record('start', op.identity)
        protocol.crash(fault, 'during_invocation')
        self.record('complete', op.identity)
        return {'id': f'device:{op.identity}', 'value': 1}


def stop(boundary):
    print(json.dumps({'stopped': boundary, 'pid': os.getpid()}), flush=True)
    os.kill(os.getpid(), signal.SIGSTOP)
    raise RuntimeError('worker resumed unexpectedly')


def worker(root, cut):
    fx = Fixture(root)
    fx.owner.actuator = JournalDevice(root / 'device.jsonl')
    op, reserve, grant, execute = fx.ready()
    result = fx.send_owner(execute) if cut in ('before_apply_commit', 'apply_hot_journal', 'after_apply_commit') else None
    (root / 'operation.json').write_bytes(protocol.wire({
        'operation': execute['operation'], 'reserve': reserve, 'grant': grant, 'execute': execute,
    }))
    if cut == 'reconcile':
        try:
            fx.send_owner(execute, fault='after_intent')
        except protocol.InjectedCrash:
            pass
        fx.restart_owner()
        fx.owner.actuator = JournalDevice(root / 'device.jsonl')

    if cut == 'owner_expire':
        fx.owner_clock.advance(10)
    original_update = protocol.Snapshot.update
    original_crash = protocol.crash

    @contextmanager
    def stop_after_commit(store):
        with original_update(store) as state:
            yield state
        stop(cut)

    def stop_at_fault(fault, point):
        if fault == point:
            stop(point)
        original_crash(fault, point)

    def begin():
        return fx.investigator.begin('owner', 'sensor', 'run', 'second', spec='test/v1',
                                     capability='measure/v1', model='toy/v1', wait=30)

    if cut in ('ticket', 'grant', 'reserve', 'ready_execute'):
        next_op = begin()
        ticket_cmd = protocol.command('ticket', next_op)
        if cut != 'ticket':
            ticket = fx.send_owner(ticket_cmd)
        if cut in ('grant', 'ready_execute'):
            next_reserve = fx.investigator.reserve(next_op, ticket, 10)
            fx.owner.handle('researcher', fx.investigator.retire(op))
        if cut == 'ready_execute':
            next_grant = fx.send_owner(next_reserve)
        (root / 'second.json').write_bytes(protocol.wire({'eid': next_op.identity}))

    actions = {
        'owner_boot': lambda: fx.restart_owner(),
        'investigator_boot': lambda: fx.restart_investigator(),
        'begin': begin,
        'ticket': lambda: fx.send_owner(ticket_cmd),
        'grant': lambda: fx.send_owner(next_reserve),
        'reserve': lambda: fx.investigator.reserve(next_op, ticket, 10),
        'ready_execute': lambda: fx.investigator.grant(next_op, next_grant),
        'retire': lambda: fx.investigator.retire(op),
        'owner_cancel': lambda: fx.owner.handle('researcher', protocol.command('cancel', op, grant=grant)),
        'owner_expire': lambda: fx.owner.handle('researcher', protocol.command('status', op)),
        'reconcile': lambda: fx.owner.reconcile(),
    }
    if cut in ('seal_hot_journal', 'apply_hot_journal'):
        original_connect = sqlite3.connect
        target_phase = 'SEALED' if cut == 'seal_hot_journal' else 'ACCEPTED'

        class StopBeforeCommit(sqlite3.Connection):
            def commit(self):
                name = Path(self.execute('PRAGMA database_list').fetchone()[2])
                body = self.execute('SELECT body FROM state WHERE id=1').fetchone()[0]
                record = json.loads(body)['operations'].get(op.identity, {})
                if record.get('phase') == target_phase:
                    assert Path(str(name) + '-journal').stat().st_size > 0
                    stop(cut)
                return super().commit()

        def connect(*args, **kwargs):
            return original_connect(*args, factory=StopBeforeCommit, **kwargs)

        with patch.object(sqlite3, 'connect', connect):
            if cut == 'seal_hot_journal':
                fx.send_owner(execute)
            else:
                fx.investigator.accept(op, result)
    elif cut in actions:
        with patch.object(protocol.Snapshot, 'update', stop_after_commit):
            actions[cut]()
    else:
        with patch.object(protocol, 'crash', stop_at_fault):
            if cut.endswith('apply_commit'):
                fx.investigator.accept(op, result, fault=cut)
            else:
                fx.send_owner(execute, fault=cut)
    raise RuntimeError(f'cut not reached: {cut}')


def kill_at_cut(root, cut):
    child = subprocess.Popen([sys.executable, '-B', __file__, '--worker', str(root), cut],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            if not selector.select(timeout=10):
                raise TimeoutError(cut)
            line = child.stdout.readline()
        if not line:
            raise RuntimeError(child.stderr.read().decode())
        marker = json.loads(line)
        if marker != {'stopped': cut, 'pid': child.pid}:
            raise RuntimeError(str(marker))
        _, stopped = os.waitpid(child.pid, os.WUNTRACED)
        if not os.WIFSTOPPED(stopped) or os.WSTOPSIG(stopped) != signal.SIGSTOP:
            raise RuntimeError(f'worker did not stop at {cut}')
        child.kill()
        return child.wait(timeout=5)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        child.stdout.close()
        child.stderr.close()


def probe(root, cut):
    signal_status = kill_at_cut(root, cut)
    if signal_status != -signal.SIGKILL:
        raise AssertionError(signal_status)
    inputs = json.loads((root / 'operation.json').read_bytes())
    op = protocol.Operation(**inputs['operation'])
    key = protocol.Credential('owner', 'k1', b'simulation-test-secret-1')
    device = JournalDevice(root / 'device.jsonl')
    owner_db, investigator_db = root / 'owner.sqlite', root / 'investigator.sqlite'
    first_reads = {}
    snapshots = {}
    for role, path, identity in (
        ('owner', owner_db, ['owner', 'sensor']),
        ('investigator', investigator_db, ['researcher', 'installation']),
    ):
        journal = Path(str(path) + '-journal')
        journal_bytes = journal.stat().st_size if journal.exists() else 0
        start = perf_counter_ns()
        snapshots[role] = protocol.Snapshot(path, identity, {}).read()
        first_reads[role] = dict(ns=perf_counter_ns() - start, preopen_journal_bytes=journal_bytes)
    before_owner, before_investigator = snapshots['owner'], snapshots['investigator']
    if (root / 'second.json').exists():
        second = json.loads((root / 'second.json').read_bytes())['eid']
    else:
        second = None
    before_events = device.events()
    start = perf_counter_ns()
    owner = protocol.Owner(owner_db, key, 'sensor', protocol.Clock(), device, lambda op: True)
    owner_ns = perf_counter_ns() - start
    start = perf_counter_ns()
    investigator = protocol.Investigator(investigator_db, 'researcher', 'installation',
                                         protocol.Clock(), protocol.Trust(key))
    investigator_ns = perf_counter_ns() - start
    replay = owner.handle('researcher', inputs['execute'])
    post_owner = owner.store.read()
    phase = post_owner['operations'][op.identity]['phase']
    result = {
        'cut': cut, 'worker_exit': signal_status, 'owner_pre_phase': before_owner['operations'][op.identity]['phase'],
        'owner_phase': phase, 'owner_quarantine': post_owner['quarantine'] is not None,
        'investigator_pre_phase': before_investigator['operations'][op.identity]['phase'],
        'investigator_phase': investigator.store.read()['operations'][op.identity]['phase'],
        'investigator_posterior': investigator.posterior('run'), 'replay': replay.get('code', replay['kind']),
        'same_result': replay == before_owner['operations'][op.identity].get('result'),
        'device_before_replay': before_events, 'device_after_replay': device.events(),
        'device_idle': device.quiescent(), 'owner_boot_before': before_owner['boot'],
        'investigator_boot_before': before_investigator['boot'],
        'investigator_sequence_before': before_investigator['sequence'],
        'second_owner_pre': before_owner['operations'].get(second, {}).get('phase'),
        'second_investigator_pre': before_investigator['operations'].get(second, {}).get('phase'),
        'second_ticket_persisted': 'ticket' in before_investigator['operations'].get(second, {}),
        'owner_recovery_ns': owner_ns, 'investigator_recovery_ns': investigator_ns,
        'first_database_reads': first_reads,
    }
    if phase == 'UNCERTAIN' and post_owner['quarantine'] is not None:
        fresh = investigator.begin('owner', 'sensor', 'run', 'after-restart', spec='test/v1',
                                   capability='measure/v1', model='toy/v1', wait=30)
        ticket = owner.handle('researcher', protocol.command('ticket', fresh))
        reserve = investigator.reserve(fresh, ticket, 10)
        pre = owner.handle('researcher', reserve)['code']
        discharged = owner.reconcile()
        if not discharged and not device.quiescent():
            device.record('settled', op.identity)
        reconciled = owner.reconcile()
        after = owner.handle('researcher', reserve)['kind']
        final = owner.handle('researcher', inputs['execute'])['code']
        result['reconcile_trace'] = [pre, discharged, reconciled, after, final]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', nargs=2, metavar=('DIRECTORY', 'CUT'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.worker:
        path, cut = args.worker
        worker(Path(path), cut)
    elif args.output:
        from test_protocol_stress import run_observations
        with args.output.open('x') as stream:
            json.dump(run_observations(), stream, indent=2, sort_keys=True)
            stream.write('\n')
    else:
        parser.error('--output is required')


if __name__ == '__main__':
    main()
