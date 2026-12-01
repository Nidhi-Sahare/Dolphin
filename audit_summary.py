"""Derive report tables from an audit benchmark JSON file."""

import argparse
from collections import Counter
import json
from pathlib import Path


def sum_maps(items):
    total = Counter()
    for item in items:
        total.update(item)
    return dict(total)


def summarize_checkpoint(rows):
    result = {}
    for loss in (0, 0.15):
        selected = [row for row in rows if row['loss'] == loss]
        result[loss] = sides = {}
        for side in ('legacy', 'integrated'):
            cases = [row[side] for row in selected]
            totals = {metric: sum(row[metric] for row in cases)
                      for metric in ('correct', 'abstain', 'actions', 'observations', 'bytes')}
            traffic = [row['traffic'] for row in cases]
            totals['traffic'] = {field: sum_maps(row[field] for row in traffic)
                                 for field in ('counts', 'byte_groups', 'bytes_by_type',
                                               'bytes_by_outcome')}
            totals['logical_outcomes'] = sum_maps(
                outcomes for row in traffic for outcomes in row['logical_outcomes_by_type'].values()
            )
            if side == 'integrated':
                totals['unfilled_slots'] = sum(row['unfilled_slots'] for row in cases)
                totals['discovered_owners'] = sum(len(row['discovered_owners']) for row in cases)
                slots = [slot for row in cases for slot in row['measurements']]
                totals['sensing_outcomes'] = dict(Counter(slot['outcome'] for slot in slots))
                failed_stages = {'reservation_not_accepted': 'reserve',
                                 'application_accept_missing': 'accept',
                                 'request_not_accepted': 'request'}
                patterns = Counter()
                for slot in slots:
                    outcome = slot['outcome']
                    if outcome in failed_stages:
                        stage = failed_stages[outcome]
                        pattern = ', '.join(f'{k}={v}' for k, v in sorted(slot['events'][stage].items()))
                        patterns[f'{stage}: {pattern}'] += 1
                totals['failed_sensing_stage_patterns'] = dict(patterns)
            sides[side] = totals
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    data = json.loads(args.results.read_text())
    print(json.dumps({
        'checkpoint': summarize_checkpoint(data['checkpoint_comparison']),
        'controls': data['control_contrasts'],
    }, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
