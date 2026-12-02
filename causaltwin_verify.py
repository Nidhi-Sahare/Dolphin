"""Independently reconcile the stored held-out negative controls and schedule."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path


def verify(results):
    lock = json.loads(Path(__file__).with_name("causaltwin_evaluation_lock.json").read_text())
    first, last = lock["held_out_seeds"]
    counts, audit = Counter(), Counter()
    seen = set()
    with gzip.open(results, "rt") as rows:
        for line in rows:
            row = json.loads(line)
            case, seed = row["case"], row["seed"]
            assert row["split"] == "held_out" and first <= seed <= last and case in lock["cases"]
            assert (case, seed) not in seen
            seen.add((case, seed))
            counts[case] += 1
            actual = row["actual"]
            baseline = actual["defer"]
            corrected = actual["sensor_correction"]
            audit["sensor_zero_clean_effect"] += all(
                corrected[key] == baseline[key] for key in ("clean_displacement_mm", "clean_frequency_hz"))
            audit["identity_zero_effect"] += actual["placebo"] == baseline
            audit["weakening_worsened_clean_displacement"] += (
                actual["weaken"]["clean_displacement_mm"] > baseline["clean_displacement_mm"])
            audit["placebo_rejected"] += not row["controls"]["placebo"]
            audit["weakening_rejected"] += not row["controls"]["weaken"]
            if row["hidden_world"]["damage"] == 0:
                assert actual["structural_intervention"] == baseline
                audit["nominal_repair_zero_effect_when_healthy"] += 1
    assert set(counts) == set(lock["cases"]) and set(counts.values()) == {last-first+1}
    for key, count in audit.items():
        if key != "nominal_repair_zero_effect_when_healthy":
            assert count == len(seen), key
    return {"rows_per_case": dict(counts), "checks": dict(audit)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    print(json.dumps(verify(parser.parse_args().results), indent=2))
