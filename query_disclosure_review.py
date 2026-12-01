"""Independently reconcile the stored benchmark and report prespecified gate sensitivity."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path

from query_disclosure_benchmark import CANDIDATE, CELLS, CONFIG, POLICIES, trial
from query_disclosure_worlds import generate


def review(folder):
    summary = json.loads((folder / "summary.json").read_text())
    cell_map = {cell["id"]: cell for cell in CELLS}
    low, high = CONFIG["fit_splits"]["held_out_seed_range_inclusive"]
    sample = {("G01", low), ("G02", low + 17), ("F08", low + 3), ("S08", high), ("B02", high)}
    replay = {}
    for cell, seed in sorted(sample):
        rows, _ = trial((cell_map[cell], "held_out", seed, False))
        for row in rows:
            del row["runtime_ms"]
            replay[cell, seed, row["policy"]] = json.loads(json.dumps(row))
    counts = Counter()
    g01_roles = Counter()
    seen = set()
    with gzip.open(folder / "held_out.jsonl.gz", "rt") as file:
        for line in file:
            row = json.loads(line)
            cell = cell_map[row["cell"]]
            seed, policy = row["seed"], row["policy"]
            key = cell["id"], seed, policy
            assert low <= seed <= high and policy in POLICIES and key not in seen
            seen.add(key)
            counts[cell["id"], policy] += 1
            expected_loss = .2 if row["decision"] is None else int(row["decision"] != row["truth"])
            assert row["loss"] == expected_loss
            assert row["accuracy"] == int(row["decision"] == row["truth"])
            assert row["bytes"] == sum(value for metric, value in row["wire"].items() if metric.startswith("wire_"))
            assert row["bytes"] == row["discovery_bytes"] + row["execution_bytes"]
            assert 0 <= row["received"] <= row["actions"] <= row["dispatched"] <= cell["sensing_slots"]
            assert 0 <= row["elapsed_ms"] <= cell["deadline_ms"]
            if cell["wire_cap_bytes"] is not None:
                assert row["execution_bytes"] <= cell["execution_reserve_bytes"]
                assert row["discovery_bytes"] <= cell["wire_cap_bytes"] - cell["execution_reserve_bytes"]
            if "trace" in row:
                assert sum(event[-1] for event in row["trace"]["transport"]) == row["bytes"]
                assert len(row["trace"]["measured"]) == row["received"]
            if cell["id"] == "G01" and policy == CANDIDATE:
                world = generate(cell, "held_out", seed)
                role = next((str(i) for i, member in enumerate(world.gold)
                             if world.previews[member].owner == world.root), "neither")
                outcome = "found" if row["gold_found"] else "missed"
                g01_roles[f"{role}_{outcome}"] += 1
            if key in replay:
                del row["runtime_ms"]
                assert row == replay.pop(key), key
    assert not replay
    assert len(counts) == len(CELLS) * len(POLICIES)
    assert set(counts.values()) == {high-low+1}
    sensitivity = {}
    for name, cell in summary["cells"].items():
        candidate = cell["policies"][CANDIDATE]
        comparator = cell["policies"][cell["strongest"]]
        loss = cell["paired"]["loss"]["relative"]
        byte_cost = cell["paired"]["bytes"]["relative"]
        sensitivity[name] = dict(
            diagnostic_loss_improvement={str(amount): loss is not None and loss <= -amount
                                         for amount in (.02,.05,.10)},
            joint_noninferiority_and_byte_savings={
                f"{margin}/{savings}": loss is not None and byte_cost is not None
                and loss <= margin and byte_cost <= -savings
                for margin in (0,.01,.02) for savings in (.10,.20,.30)
            },
            absolute_improvement_at_least_0_02=cell["paired"]["loss"]["absolute"] <= -.02,
            candidate_mean_actions=candidate["actions"],
            control_mean_actions=comparator["actions"],
        )
    artifacts = ("validation.jsonl.gz", "held_out.jsonl.gz", "summary.json",
                 "failure_traces.jsonl.gz", "frozen.json")
    return dict(row_count=len(seen), distinct_cells=len(CELLS), distinct_policies=len(POLICIES),
                rows_per_cell_per_policy=high-low+1, replayed_worlds=sorted(sample), replayed_nonruntime_rows=len(sample)*len(POLICIES),
                checked=["loss, accuracy, cap, action horizon, deadline, wire counters, traced measurement count",
                         "exact paired schedule, no duplicate rows", "deterministic replay of selected cases"],
                sha256={name: sha256((folder / name).read_bytes()).hexdigest() for name in artifacts},
                g01_gold_by_investigator_role=dict(sorted(g01_roles.items())),
                practical_gate_sensitivity=sensitivity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(review(args.directory), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
