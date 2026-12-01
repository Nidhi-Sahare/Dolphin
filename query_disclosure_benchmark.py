"""Reproduce, freeze and analyze the isolated paired benchmark."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import resource
import sys

import numpy as np

from query_disclosure_worlds import POLICIES, generate, gold_metrics, oracle_risk, rng_for, run_policy

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "dcic_benchmark_config.json").read_text())
CELLS = CONFIG["cells"]
CANDIDATE = "candidate_conditioned_disclosure"
ABLATION = "candidate_without_conditioning"
SOURCES = ("query_disclosure.py", "query_disclosure_worlds.py", "query_disclosure_benchmark.py",
           "dcic_benchmark_config.json", "DCIC_EXPERIMENT_MATRIX.csv")


def hashes():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES}


def trial(args):
    cell, split, seed, full_trace = args
    world = generate(cell, split, seed)
    feasible, gain, increment, singleton_mi = gold_metrics(world, cell)
    relaxed = oracle_risk(world, cell)
    rows = []
    for policy in POLICIES:
        row = run_policy(world, cell, split, seed, policy, feasible, detailed=True)
        if not full_trace and not (
            policy == CANDIDATE and (not row["accuracy"] or row["false_coalition"] or feasible and not row["gold_complete"])
        ):
            del row["trace"]
        row.update(cell=cell["id"], split=split, seed=seed, gold_feasible=int(feasible), gold_value=gain,
                   gold_increment=increment, gold_max_singleton_mi=singleton_mi, oracle_risk=relaxed)
        row["posterior_model_risk_gap"] = None if relaxed is None else min(row["q"], 1-row["q"], .2) - relaxed
        row["realized_loss_minus_expected_oracle"] = None if relaxed is None else row["loss"] - relaxed
        rows.append(row)
    return rows, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def run(args):
    output = args.directory
    output.mkdir(exist_ok=True, parents=True)
    if args.split == "held_out":
        lock = json.loads((output / "frozen.json").read_text())
        if lock["sha256"] != hashes():
            raise SystemExit("held-out requires the exact frozen sources")
    filename = args.split + ".jsonl.gz"
    if (output / filename).exists():
        raise SystemExit(f"{filename} exists; choose a fresh output directory")
    low, high = CONFIG["fit_splits"][args.split + "_seed_range_inclusive"]
    if args.seed is not None:
        if not low <= args.seed <= high:
            raise SystemExit("seed outside split")
        low = high = args.seed
    elif args.limit:
        high = min(high, low + args.limit - 1)
    cells = [cell for cell in CELLS if not args.cell or cell["id"] in args.cell]
    if not cells:
        raise SystemExit("no recognized cell")
    peak = 0
    with gzip.open(output / filename, "xt", compresslevel=5) as target, ProcessPoolExecutor(args.workers) as pool:
        for cell in cells:
            tasks = [(cell, args.split, seed, args.trace) for seed in range(low, high + 1)]
            for rows, rss in pool.map(trial, tasks, chunksize=8):
                peak = max(peak, rss)
                for row in rows:
                    target.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
            target.flush()
            print(f"{args.split} {cell['id']} {len(tasks)} worlds", flush=True)
    write_json(output / (args.split + "_run.json"), dict(split=args.split, low=low, high=high, workers=args.workers,
               cells=[cell["id"] for cell in cells], policy_ids=list(POLICIES), python=sys.version.split()[0],
               numpy=np.__version__, peak_worker_rss_kib=peak, sha256=hashes()))


def load(path):
    groups = defaultdict(lambda: defaultdict(list))
    with gzip.open(path, "rt") as handle:
        for line in handle:
            row = json.loads(line)
            groups[row["cell"]][row["policy"]].append(row)
    return groups


def values(rows, metric):
    return np.asarray([row[metric] for row in rows], dtype=float)


def average(rows, metric):
    present = [row[metric] for row in rows if row[metric] is not None]
    return float(np.mean(present)) if present else None


def freeze(args):
    directory = args.directory
    validation = load(directory / "validation.jsonl.gz")
    if (directory / "frozen.json").exists():
        raise SystemExit("freeze already exists")
    low, high = CONFIG["fit_splits"]["validation_seed_range_inclusive"]
    controls = {}
    exchange = {}
    for cell in CELLS:
        key = cell["id"]
        group = validation[key]
        for policy in POLICIES:
            if [row["seed"] for row in group[policy]] != list(range(low, high + 1)):
                raise SystemExit(f"incomplete validation for {key} {policy}")
        controls[key] = min((p for p in POLICIES if p not in (CANDIDATE, ABLATION)),
                            key=lambda name: (round(average(group[name], "loss"), 12),
                                              average(group[name], "bytes"), name))
        exchanges = []
        for row in group[CANDIDATE]:
            if row["discovery_contacts"]:
                exchanges.append(row["discovery_bytes"] / row["discovery_contacts"])
        exchange[key] = float(np.median(exchanges)) if exchanges else 0
    write_json(directory / "frozen.json", dict(controls=controls, exchange_bytes=exchange, sha256=hashes(),
               selection="Minimum validation mean loss, then minimum validation mean wire bytes, then policy ID",
               scoring="Candidate minus frozen control; practical thresholds and primary family in implementation document"))


METRICS = ("loss", "accuracy", "localization", "unknown", "actual_unknown", "abstain", "target_log_gain",
           "expected_target_mi", "brier", "bytes", "discovery_bytes", "execution_bytes", "unnecessary_bytes",
           "actions", "dispatched", "received", "action_cost", "resource_cost", "priced_loss", "disclosures",
           "useful_disclosures", "unnecessary_disclosures", "coalition", "false_coalition", "gold_found",
           "gold_complete", "discovery_contacts", "elapsed_ms", "value_evaluations", "runtime_ms", "oracle_risk",
           "posterior_model_risk_gap", "realized_loss_minus_expected_oracle")


def summarize(rows):
    result = {metric: average(rows, metric) for metric in METRICS}
    result["n"] = len(rows)
    result["loss_sd"] = float(values(rows, "loss").std(ddof=1))
    result["runtime_median_ms"], result["runtime_p95_ms"] = map(float, np.percentile(values(rows, "runtime_ms"), [50,95]))
    result["bytes_p95"], result["bytes_max"] = map(float, np.percentile(values(rows, "bytes"), [95,100]))
    result["worst_loss"] = max(row["loss"] for row in rows)
    byte_count, correct_count = sum(row["bytes"] for row in rows), sum(row["accuracy"] for row in rows)
    result["bytes_total"], result["correct_total"] = byte_count, correct_count
    result["bytes_per_correct"] = byte_count / correct_count if correct_count else None
    disclosure_count = sum(row["disclosures"] for row in rows)
    result["useful_disclosure_rate"] = sum(row["useful_disclosures"] for row in rows)/disclosure_count if disclosure_count else None
    result["unnecessary_disclosure_rate"] = 1-result["useful_disclosure_rate"] if disclosure_count else None
    gold_count = sum(row["gold_feasible"] for row in rows)
    result["gold_worlds"] = gold_count
    result["conditional_gold_discovery"] = sum(row["gold_found"] for row in rows)/gold_count if gold_count else None
    result["conditional_gold_completion"] = sum(row["gold_complete"] for row in rows)/gold_count if gold_count else None
    true_positive = sum(row["unknown"] and row["actual_unknown"] for row in rows)
    flagged = sum(row["unknown"] for row in rows)
    actual_unknown = sum(row["actual_unknown"] for row in rows)
    result["unknown_recall"] = true_positive/actual_unknown if actual_unknown else None
    result["unknown_precision"] = true_positive/flagged if flagged else None
    result["unknown_false_alarm"] = (flagged-true_positive)/(len(rows)-actual_unknown) if actual_unknown<len(rows) else None
    result["wire_totals"] = {key: sum(row["wire"].get(key, 0) for row in rows)
                            for key in sorted({key for row in rows for key in row["wire"]})}
    return result


def effects(base, candidate, indexes, alpha):
    effects = {}
    for metric in ("loss", "bytes", "accuracy", "actions", "gold_found", "false_coalition",
                   "unnecessary_disclosures", "unnecessary_bytes"):
        c, b = candidate[metric], base[metric]
        difference = c-b
        means = difference[indexes].mean(axis=-1)
        baseline = b[indexes].mean(axis=-1)
        low, high = np.quantile(means, [alpha/2, 1-alpha/2])
        valid = baseline != 0
        relative = means[valid] / baseline[valid]
        effects[metric] = dict(absolute=float(difference.mean()),
                               relative=float(difference.mean()/b.mean()) if b.mean() else None,
                               absolute_ci=[float(low), float(high)],
                               relative_ci=list(map(float, np.quantile(relative, [alpha/2, 1-alpha/2]))) if valid.all() else None,
                               confidence=1-alpha, paired_sd=float(difference.std(ddof=1)))
    return effects


def arrays(rows):
    return {metric: values(rows, metric) for metric in METRICS}


def analyze(args):
    folder = args.directory
    lock = json.loads((folder / "frozen.json").read_text())
    held = load(folder / "held_out.jsonl.gz")
    low, high = CONFIG["fit_splits"]["held_out_seed_range_inclusive"]
    n = high - low + 1
    resamples = CONFIG["statistics"]["paired_cluster_bootstrap_resamples"]
    indexes = rng_for("held_out", low, "all", "resampling").integers(n, size=(resamples,n), dtype=np.int32)
    results = {}
    family_rows = defaultdict(list)
    failure_counts = defaultdict(int)
    alpha = .05/15
    with gzip.open(folder / "failure_traces.jsonl.gz", "wt", compresslevel=5) as failure:
        for cell in CELLS:
            key = cell["id"]
            group = held[key]
            control = lock["controls"][key]
            for policy in POLICIES:
                rows = group[policy]
                if [row["seed"] for row in rows] != list(range(low, high+1)):
                    raise SystemExit(f"incomplete or unpaired held-out {key} {policy}")
            candidate = group[CANDIDATE]
            for row in candidate:
                if "trace" in row:
                    failure.write(json.dumps(row, separators=(",", ":")) + "\n")
                    failure_counts[key] += 1
            c, b, ablation = arrays(candidate), arrays(group[control]), arrays(group[ABLATION])
            family_rows[cell["family"]].append((c,b))
            result = dict(strongest=control, policies={name: summarize(group[name]) for name in POLICIES},
                          paired=effects(b,c,indexes,.05), ablation=effects(ablation,c,indexes,.05))
            if key in CONFIG["primary_cells"]:
                # Entire explored family: 3 primary cells x 5 prespecified effect endpoints, including false coalitions.
                result["simultaneous"] = {}
                for metric, reference in (("loss", b), ("bytes", b), ("accuracy", b), ("gold_found", ablation)):
                    one = effects(reference,c,indexes,alpha)[metric]
                    result["simultaneous"][metric] = one
                false_count = int(c["false_coalition"].sum())
                # Wilson score upper bound avoids zero-event percentile degeneracy.
                from statistics import NormalDist
                z = NormalDist().inv_cdf(1 - alpha/2)
                p = false_count/n
                result["false_coalition_wilson_upper"] = float((p + z*z/(2*n) + z*np.sqrt(
                    p*(1-p)/n + z*z/(4*n*n)))/(1+z*z/n))
            results[key] = result
    family = {}
    for key, comparisons in family_rows.items():
        c = {m: np.mean([pair[0][m] for pair in comparisons], axis=0) for m in METRICS}
        b = {m: np.mean([pair[1][m] for pair in comparisons], axis=0) for m in METRICS}
        family[key] = dict(effects=effects(b,c,indexes,.05), cells=len(comparisons))
    comparisons = [item for items in family_rows.values() for item in
                   [({m: np.mean([pair[0][m] for pair in items], axis=0) for m in METRICS},
                      {m: np.mean([pair[1][m] for pair in items], axis=0) for m in METRICS})]]
    macro = effects({m: np.mean([pair[1][m] for pair in comparisons], axis=0) for m in METRICS},
                    {m: np.mean([pair[0][m] for pair in comparisons], axis=0) for m in METRICS},indexes,.05)
    write_json(folder / "summary.json", dict(worlds_per_cell=n, cells=results, family=family, macro=macro,
               weighting="Equal cells within each family; equal families in macro; seed clusters across cells",
               resamples=resamples, failure_traces=dict(failure_counts)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "freeze", "analyze"):
        command = commands.add_parser(name)
        command.add_argument("directory", type=Path)
        if name == "run":
            command.add_argument("split", choices=("development", "validation", "held_out"))
            command.add_argument("--workers", type=int, default=4)
            command.add_argument("--cell", action="append")
            command.add_argument("--limit", type=int)
            command.add_argument("--seed", type=int)
            command.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    {"run": run, "freeze": freeze, "analyze": analyze}[args.command](args)


if __name__ == "__main__":
    main()
