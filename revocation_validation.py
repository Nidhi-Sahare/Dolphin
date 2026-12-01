"""Record real process-kill and seeded revocation/evidence race observations."""

import argparse
import json
import os
from pathlib import Path
import selectors
import signal
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch

import atomic_revocation as atomic
from experiment_durability import open_checked
from experiment_protocol import Clock, Operation, digest, wire
from protocol_stress import stop
from test_owner_signatures import Fixture as SignatureFixture


BASELINE = '3cee1e65211ab3b75989a01d37235e4e530b8483'
CUTS = ('before_apply_commit', 'apply_sql_uncommitted', 'after_apply_commit',
        'before_revocation_commit', 'revoke_sql_uncommitted', 'after_revocation_commit')


class Fixture(SignatureFixture):
    def __init__(self, path):
        super().__init__(path)
        self.investigator.enroll(self.public)

    def open_investigator(self, trust=None, *, create=False):
        return atomic.AtomicInvestigator(self.investigator_db, 'researcher', 'installation',
                                         Clock(700), create=create)


def snapshot(investigator, op):
    state = investigator.store.read()
    return {
        'policy_revision': state['policy_revision'],
        'key_revoked_at': state['keys']['owner']['k1']['revoked_revision'],
        'phase': state['operations'][op.identity]['phase'],
        'grant_pin': state['operations'][op.identity]['grant_key_fingerprint'],
        'accepted': [
            {'eid': entry['envelope']['body']['eid'], 'policy_revision': entry['policy_revision'],
             'fingerprint': entry['grant_key_fingerprint'], 'digest': entry['result_digest']}
            for entry in state['evidence']
        ],
        'posterior': investigator.posterior('run'),
    }


def worker(path, cut):
    fixture = Fixture(path)
    committed, _, _, earlier = fixture.ready('committed')
    earlier_result = fixture.send(earlier)
    assert fixture.investigator.accept(committed, earlier_result) == 'ACCEPTED'
    pending, _, _, execute = fixture.ready('pending')
    result = fixture.send(execute)
    (path / 'inputs.json').write_bytes(wire({'operation': execute['operation'],
                                           'signed_result': result,
                                           'prior_evidence_digest': digest(earlier_result)}))

    def stop_at_hook(fault, boundary):
        if fault == boundary:
            stop(boundary)

    def action():
        if 'apply' in cut:
            return fixture.investigator.accept(pending, result, fault=cut)
        return fixture.investigator.revoke_key('owner', 'k1', fault=cut)

    if cut.endswith('sql_uncommitted'):
        original = sqlite3.connect

        class StopBeforeSqlCommit(sqlite3.Connection):
            def commit(self):
                row = self.execute('SELECT body FROM state WHERE id=1').fetchone()[0]
                state = json.loads(row)
                applied = state['operations'][pending.identity]['phase'] == 'ACCEPTED'
                revoked = state['keys']['owner']['k1']['revoked_revision'] is not None
                if ('apply' in cut and applied) or ('revoke' in cut and revoked):
                    assert Path(str(fixture.investigator_db) + '-journal').stat().st_size > 0
                    stop(cut)
                return super().commit()

        def connect(*args, **kwargs):
            return original(*args, factory=StopBeforeSqlCommit, **kwargs)

        with patch.object(sqlite3, 'connect', connect):
            action()
    else:
        with patch.object(atomic, 'crash', stop_at_hook):
            action()
    raise RuntimeError(f'fault boundary not reached: {cut}')


def _kill_at_cut(path, cut):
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
        _, stopped = os.waitpid(child.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(stopped) and os.WSTOPSIG(stopped) == signal.SIGSTOP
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
    code = _kill_at_cut(path, cut)
    supplied = json.loads((path / 'inputs.json').read_bytes())
    op = Operation(**supplied['operation'])
    journal = path / 'investigator.sqlite'
    rollback = Path(str(journal) + '-journal')
    journal_bytes = rollback.stat().st_size if rollback.exists() else 0
    before = open_checked(journal, [atomic.PROFILE, 'researcher', 'installation'], {},
                          create=False).read()
    investigator = atomic.AtomicInvestigator(journal, 'researcher', 'installation', Clock())
    replay = investigator.accept(op, supplied['signed_result'])
    after = snapshot(investigator, op)
    return {
        'cut': cut, 'exit': code, 'uncommitted_journal_bytes': journal_bytes,
        'before_restart_phase': before['operations'][op.identity]['phase'],
        'before_restart_evidence': len(before['evidence']),
        'before_restart_revision': before['policy_revision'], 'replay': replay,
        'earlier_evidence_preserved': (digest(before['evidence'][0]['envelope'])
                                       == digest(investigator.store.read()['evidence'][0]['envelope'])
                                       == supplied['prior_evidence_digest']),
        'after_restart': after,
    }


def crash_observations():
    rows = []
    for cut in CUTS:
        try:
            with tempfile.TemporaryDirectory() as root:
                rows.append(crash_probe(Path(root), cut))
        except Exception as error:
            rows.append({'cut': cut, 'error': f'{type(error).__name__}: {error}'})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', nargs=2, metavar=('DIRECTORY', 'CUT'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.worker:
        worker(Path(args.worker[0]), args.worker[1])
    elif args.output:
        from test_atomic_revocation import observations
        with args.output.open('x') as stream:
            data = observations()
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write('\n')
        if data['failures']:
            raise SystemExit(1)
    else:
        parser.error('--output is required')


if __name__ == '__main__':
    main()
