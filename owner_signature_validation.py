"""Record public-only lifecycle and security regression observations."""

import argparse
import json
from pathlib import Path
import sys

import cryptography

from test_owner_signatures import (
    lost_key_observation, process_restart_observation, rotation_observation, verdicts,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    with args.output.open('x') as stream:
        json.dump({
            'schema': 1,
            'baseline_commit': '2142bc40658cd71f7165bf7feb5cbcdba9402467',
            'python': sys.version.split()[0],
            'cryptography': cryptography.__version__,
            'verification': verdicts(),
            'rotation': rotation_observation(),
            'process_restart': process_restart_observation(),
            'key_loss': lost_key_observation(),
        }, stream, sort_keys=True, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
