"""Run archived-condition reproduction and paired transport interventions."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
from unittest.mock import patch

import numpy as np

import local_diagnosis
import physical_validation
from transport_audit import AuditTransport, LegacyAuditNetwork, profile


MODES = ('local', 'random', 'greedy', 'adaptive', 'full', 'dcic')
SCENARIOS = {
    'reliable': {},
    'data_loss': {'data': 0.15},
    'ack_loss': {'ack': 0.15},
    'both_loss': {'data': 0.15, 'ack': 0.15},
    'both_loss_no_retry': {'data': 0.15, 'ack': 0.15, 'retries': 0},
    'both_loss_generous_cap': {'data': 0.15, 'ack': 0.15, 'cap': 24000},
    'reliable_lower_cap': {'cap': 6500},
    'reliable_padding': {'padding': 128},
    'reliable_one_unavailable': {'unavailable': True},
}
OUTCOMES = ('correct', 'abstain', 'cost', 'actions', 'bytes')
METRICS = OUTCOMES + ('observations',)


class PairedDrops:
    """Couple extant logical messages, rather than shifting a shared RNG stream."""

    def __init__(self, seed, data, ack):
        self.seed = seed
        self.rates = {'data': data, 'ack': ack}
        self.occurrences = Counter()
        self.identities = {}

    def __call__(self, packet):
        message_id = packet['id']
        lane = 'ack' if packet['kind'] == 'ack' else 'data'
        if message_id not in self.identities:
            key = tuple(packet[k] for k in ('src', 'dst', 'kind'))
            self.identities[message_id] = key + (self.occurrences[key],)
            self.occurrences[key] += 1
        key = (self.seed, self.identities[message_id], lane, packet['attempt'])
        draw = int.from_bytes(hashlib.sha256(repr(key).encode()).digest()[:8], 'big')
        return draw < self.rates[lane] * (1 << 64)


def run_legacy(seed, mode, loss):
    def make_network(*args):
        nonlocal network
        network = LegacyAuditNetwork(*args)
        return network

    network = None
    with patch.object(physical_validation, 'Network', make_network):
        result = physical_validation.run(seed, 'balanced', mode, loss)
    return compact_result(result, profile(network.audit_events, network.bytes))


def compact_result(result, traffic):
    return {
        **{key: result[key] for key in OUTCOMES},
        'observations': (len(result['received']) if isinstance(result['received'], list)
                         else result['received']),
        'traffic': traffic,
    }


def run_integrated(seed, mode, loss=0, settings=None):
    settings = settings or {}
    drop = PairedDrops(seed, settings.get('data', 0), settings.get('ack', 0)) if settings else None
    network = None
    measurements = []
    original_measure = local_diagnosis.Agent.measure

    def make_network(network_seed, loss, cap, retries, unavailable):
        nonlocal network
        if settings.get('unavailable'):
            peers = [peer for peer in range(6) if peer != seed % 6]
            pick = np.random.default_rng(seed + 177).integers(len(peers))
            unavailable = (peers[pick],)
        network = AuditTransport(network_seed, loss, cap, retries, unavailable,
                                 drop=drop, padding=settings.get('padding', 0))
        return network

    def measure(agent, owner, token):
        start = len(network.audit_events)
        original_measure(agent, owner, token)
        event_outcomes = {}
        for event in network.audit_events[start:]:
            packet = event['packet']
            stage = packet['kind']
            if stage == 'ack':
                # ACKs share the ID of their original message.
                stage = stages[packet['id']] + '_ack'
            else:
                stages[packet['id']] = stage
            event_outcomes.setdefault(stage, Counter())[event['outcome']] += 1
        measurements.append({
            'owner': owner, 'requester': agent.id, 'token': token,
            'observed': (owner, token) in agent.evidence,
            'events': event_outcomes,
        })

    stages = {}
    with (patch.object(local_diagnosis, 'Transport', make_network),
          patch.object(local_diagnosis.Agent, 'measure', measure)):
        result = local_diagnosis.run(
            seed, 'balanced', mode, loss, retries=settings.get('retries', 2),
            cap=settings.get('cap', 12000),
        )
    executed = {(record['owner'], record['requester'], record['token'])
                for record in result['executions']}
    for row in measurements:
        row['executed'] = (row['owner'], row['requester'], row['token']) in executed
        row['outcome'] = measure_outcome(row)
    assert sum(row['executed'] for row in measurements) == result['actions']
    assert sum(row['observed'] for row in measurements) == result['received']
    return {
        **compact_result(result, profile(network.audit_events, network.bytes)),
        'measurements': measurements, 'unfilled_slots': 3 - len(measurements),
        'discovered_owners': sorted({event['packet']['src'] for event in network.audit_events
                                     if event['packet']['kind'] == 'offer'
                                     and event['outcome'] == 'accepted'}),
        'unavailable_owners': sorted(network.unavailable),
    }


def measure_outcome(row):
    if row['observed']:
        return 'executed_and_observed'
    events = row['events']
    if row['executed']:
        return 'executed_result_missing'
    if 'request' in events:
        return 'request_not_accepted'
    if 'accept' in events:
        return 'application_accept_missing'
    return 'reservation_not_accepted'


def paired_summary(controls, name, baseline):
    before, after = controls[baseline], controls[name]
    assert [r['seed'] for r in before] == [r['seed'] for r in after]
    rng = np.random.default_rng(2137)
    samples = rng.integers(len(after), size=(5000, len(after)))
    result = {}
    for metric in METRICS:
        left = np.array([row['result'][metric] for row in before], dtype=float)
        right = np.array([row['result'][metric] for row in after], dtype=float)
        delta = right - left
        estimates = delta[samples].mean(axis=1)
        result[metric] = {
            'baseline_mean': float(left.mean()), 'scenario_mean': float(right.mean()),
            'paired_mean_difference': float(delta.mean()),
            'paired_seed_bootstrap_95': [float(x) for x in np.quantile(estimates, [.025, .975])],
        }
    return result


def verify_against_archive(checkpoint):
    archive = Path(__file__).resolve().parent / 'repair_results' / 'transport_comparison.jsonl'
    rows = [json.loads(line) for line in archive.read_text().splitlines()]
    assert len(checkpoint) == len(rows)
    for observed, expected in zip(checkpoint, rows):
        for side, source in (('legacy', 'old'), ('integrated', 'new')):
            data = expected[source]
            for key in ('seed', 'mode', 'loss'):
                assert observed[key] == data[key]
            assert all(observed[side][field] == data[field] for field in OUTCOMES)
            received = data['received']
            assert observed[side]['observations'] == (len(received) if isinstance(received, list)
                                                       else received)
    return {'matched_rows': len(rows), 'matched_fields_per_runner': list(METRICS),
            'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new JSON file')
    parser.add_argument('--seeds', type=int, default=64, help='number of independent control seeds')
    args = parser.parse_args()
    if args.seeds < 2:
        parser.error('--seeds must be at least 2')
    with args.output.open('x') as output:
        checkpoint = [
            {'seed': seed, 'mode': mode, 'loss': loss,
             'legacy': run_legacy(seed, mode, loss),
             'integrated': run_integrated(seed, mode, loss)}
            for loss in (0, 0.15) for mode in MODES for seed in range(81000, 81010)
        ]
        # Use later, disjoint scenario seeds and one fixed diagnostic policy.
        controls = {
            name: [{'seed': seed, 'result': run_integrated(seed, 'full', settings=settings)}
                   for seed in range(92000, 92000 + args.seeds)]
            for name, settings in SCENARIOS.items()
        }
        retry_and_cap = {'both_loss_no_retry', 'both_loss_generous_cap'}
        contrasts = {
            name: paired_summary(controls, name, 'both_loss' if name in retry_and_cap
                                 else 'reliable')
            for name in SCENARIOS if name != 'reliable'
        }
        json.dump({
            'schema_version': 1,
            'checkpoint': '80eefbb0ee125021c8a07b13a33ff2248577cea0',
            'runtime': {'python': platform.python_version(), 'numpy': np.__version__},
            'defaults': {'regime': 'balanced', 'cap': 12000, 'retries_after_initial': 2,
                         'sensing_slots': 3, 'control_policy': 'full',
                         'control_scenarios': SCENARIOS},
            'archived_comparison': verify_against_archive(checkpoint),
            'checkpoint_comparison': checkpoint, 'controlled_runs': controls,
            'control_contrasts': contrasts,
        }, output, separators=(',', ':'), sort_keys=True, allow_nan=False)
        output.write('\n')


if __name__ == '__main__':
    main()
