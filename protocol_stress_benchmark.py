"""Matched six-message replay and live-prototype benchmark using historical Transport."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median
import sqlite3
import sys
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

from experiment_protocol import command, wire
from test_experiment_protocol import Fixture
from transport import Transport


def storage_probe(paths):
    """Sample journal file sizes immediately before explicit SQLite commits."""
    original = sqlite3.connect
    counts = Counter()

    class ObservedConnection(sqlite3.Connection):
        def commit(self):
            name = self.execute('PRAGMA database_list').fetchone()[2]
            for suffix in ('-journal', '-wal'):
                path = Path(name + suffix)
                size = path.stat().st_size if path.exists() else 0
                key = suffix.removeprefix('-')
                counts[key + '_peak'] = max(counts[key + '_peak'], size)
                counts[key + '_sum_precommit'] += size
                if suffix == '-journal' and size:
                    counts['write_commits'] += 1
            return super().commit()

    def connect(*args, **kwargs):
        return original(*args, factory=ObservedConnection, **kwargs)

    with patch.object(sqlite3, 'connect', connect):
        for index in range(32):
            op, _, _, request = paths.ready(f'slot-{index}')
            reply = paths.send_owner(request)
            assert paths.investigator.accept(op, reply) == 'ACCEPTED'
            if index in (0, 31):
                yield {
                    'operations': index + 1, 'owner_main_bytes': paths.owner_db.stat().st_size,
                    'investigator_main_bytes': paths.investigator_db.stat().st_size,
                    'owner_snapshot_bytes': len(wire(paths.owner.store.read())),
                    'investigator_snapshot_bytes': len(wire(paths.investigator.store.read())),
                    **counts,
                }


def link(seed, rate):
    def drop(packet):
        lane = 'ack' if packet['kind'] == 'ack' else 'data'
        material = f'{seed}:{packet["id"]}:{lane}:{packet["attempt"]}'.encode()
        draw = int.from_bytes(hashlib.sha256(material).digest()[:8], 'big')
        return draw < rate * (1 << 64)

    network = Transport(seed=seed, cap=1_000_000, retries=2, drop=drop)
    delivered = []
    callbacks = {name: network.register(name, delivered.append)
                 for name in ('researcher', 'owner')}
    originals = Counter()

    def transfer(sender, receiver, message):
        originals[message['kind']] += len(wire(message))
        before = len(delivered)
        callbacks[sender](receiver, message['kind'], message)
        return delivered[-1]['payload'] if len(delivered) > before else None

    return network, transfer, originals


def live_messages(fixture):
    """Yield each application frame and receive its actually delivered payload."""
    investigator = fixture.investigator
    op = investigator.begin('owner', 'sensor', 'run', 'slot', spec='test/v1',
                            capability='measure/v1', model='toy/v1', wait=30)
    request = yield 'researcher', 'owner', command('ticket', op)
    response = yield 'owner', 'researcher', fixture.owner.handle('researcher', request)
    request = yield 'researcher', 'owner', investigator.reserve(op, response, 10)
    response = yield 'owner', 'researcher', fixture.owner.handle('researcher', request)
    request = yield 'researcher', 'owner', investigator.grant(op, response)
    response = yield 'owner', 'researcher', fixture.owner.handle('researcher', request)
    assert investigator.accept(op, response) == 'ACCEPTED'


def run_exchange(frames, transfer):
    current = next(frames)
    while current:
        delivered = transfer(*current)
        if delivered is None:
            return False
        try:
            current = frames.send(delivered)
        except StopIteration:
            return True


def collect_frames(fixture):
    messages = []

    def capture(*frame):
        messages.append(frame)
        return frame[-1]

    assert run_exchange(live_messages(fixture), capture)
    return messages


def replay_frames(messages):
    for frame in messages:
        yield frame


def measure(frames, seed, rate, with_device_count=None):
    network, transfer, originals = link(seed, rate)
    start = perf_counter_ns()
    completed = run_exchange(frames, transfer)
    processing = perf_counter_ns() - start
    counts = Counter()
    for event in network.events:
        packet = event['packet']
        size = event['charged']
        counts['wire_bytes'] += size
        if packet['kind'] == 'ack':
            counts['ack_bytes'] += size
            counts['ack_attempts'] += 1
            counts['ack_deliveries'] += event['status'] == 'delivered'
        else:
            payload_size = len(wire(packet['payload']))
            counts['data_payload_bytes'] += payload_size
            counts['data_framing_bytes'] += size - payload_size
            if packet['attempt']:
                counts['retry_data_bytes'] += size
                counts['retry_attempts'] += 1
    assert network.bytes == counts['wire_bytes']
    assert counts['wire_bytes'] == sum(counts[k] for k in ('data_payload_bytes', 'data_framing_bytes', 'ack_bytes'))
    return dict(completed=completed, processing_ns=processing, application_original_bytes=sum(originals.values()),
                application_by_kind=dict(originals),
                device_invocations=None if with_device_count is None else with_device_count(),
                **counts)


def benchmark(seeds):
    rates = (0.0, 0.15, 0.40)
    rows = []
    with tempfile.TemporaryDirectory() as directory:
        messages = collect_frames(Fixture(directory))
    for rate in rates:
        for seed in range(52100, 52100 + seeds):
            replay = measure(replay_frames(messages), seed, rate)
            with tempfile.TemporaryDirectory() as directory:
                fixture = Fixture(directory)
                live = measure(live_messages(fixture), seed, rate,
                               lambda: len(fixture.device.invocations))
            varying = {'processing_ns', 'device_invocations'}
            assert {k: v for k, v in live.items() if k not in varying} == {
                k: v for k, v in replay.items() if k not in varying}
            rows.append(dict(seed=seed, data_and_ack_loss=rate, historical_wire_replay=replay,
                             prototype_on_historical_wire=live,
                             paired_processing_ns_delta=live['processing_ns'] - replay['processing_ns']))
    with tempfile.TemporaryDirectory() as directory:
        growth = list(storage_probe(Fixture(directory)))
    summaries = {}
    for rate in rates:
        selected = [row for row in rows if row['data_and_ack_loss'] == rate]
        data = [row['prototype_on_historical_wire'] for row in selected]
        summaries[str(rate)] = {
            'completion_count': sum(r['completed'] for r in data),
            'mean_wire_bytes': sum(r.get('wire_bytes', 0) for r in data) / len(data),
            'mean_ack_bytes': sum(r.get('ack_bytes', 0) for r in data) / len(data),
            'mean_retry_data_bytes': sum(r.get('retry_data_bytes', 0) for r in data) / len(data),
            'mean_data_framing_bytes': sum(r.get('data_framing_bytes', 0) for r in data) / len(data),
            'median_processing_ns_historical_replay': median(r['historical_wire_replay']['processing_ns'] for r in selected),
            'median_processing_ns_prototype': median(r['processing_ns'] for r in data),
            'median_paired_processing_ns_delta': median(r['paired_processing_ns_delta'] for r in selected),
        }
    return {'schema': 1, 'python': sys.version.split()[0], 'sqlite': sqlite3.sqlite_version,
            'seeds_per_condition': seeds, 'historical_module': 'transport.Transport',
            'comparison': 'matched payload wire-only control vs live prototype over the same wire',
            'rows': rows, 'storage': growth, 'summary': summaries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seeds', type=int, default=32)
    args = parser.parse_args()
    if args.seeds <= 0:
        parser.error('--seeds must be positive')
    with args.output.open('x') as stream:
        json.dump(benchmark(args.seeds), stream, indent=2, sort_keys=True)
        stream.write('\n')


if __name__ == '__main__':
    main()
