"""Separate evaluator with hidden worlds and an independent mechanical assembly."""
from collections import defaultdict
from dataclasses import asdict, dataclass
from hashlib import sha256
import gzip
import argparse
import json
from pathlib import Path

import numpy as np

from causaltwin import ACTIONS, DEFAULT_MODELS, DEFAULT_SETTINGS, METRICS, SIGNALS, Evidence, plan

DEVELOPMENT = range(354000, 354016)
HELD_OUT = range(355000, 355128)
CASES = ("healthy_sensor_fault", "damage_only", "sensor_only_gain", "simultaneous_faults",
         "identity_control", "harmful_control", "misleading_diagnosis", "changed_mechanics",
         "changed_noise", "incomplete_evidence", "ineffective_repair")
POLICIES = ("guarded_bayes", "nominal_bayes", "always_defer", "truth_oracle")


def source_fingerprints(names):
    tests = Path(__file__).resolve().parent
    fingerprints = {}
    for name in names:
        folder = tests if name.endswith("_evaluation.py") else tests.parent
        fingerprints[name] = sha256((folder / name).read_bytes()).hexdigest()
    return fingerprints


@dataclass(frozen=True)
class HiddenWorld:
    damage: float
    gain: float
    stiffness: float = 1.
    mass: float = 1.
    repair_efficacy: float = .92

    @property
    def core(self):
        return self.damage > 0, self.gain != 1


def sample_rng(split, seed, namespace):
    fields = [field.encode() for field in ("causaltwin-v1", split, str(seed), namespace)]
    digest = sha256(b"".join(len(field).to_bytes(4, "big") + field for field in fields)).digest()
    return np.random.Generator(np.random.PCG64(int.from_bytes(digest[:8], "big")))


def mechanics(damage, stiffness, mass):
    """Independent element assembly and real block solve at the declared setup."""
    element_stiffness = 2e6 * stiffness * .96 * np.array([1-damage, 1., 1., 1., 1.])
    k = np.zeros((4, 4))
    for left, spring in enumerate(element_stiffness):
        nodes = [i for i in (left-1, left) if 0 <= i < 4]
        for i in nodes:
            for j in nodes:
                k[i, j] += spring if i == j else -spring
    m = np.eye(4) * (1000 * mass)
    omega = 2 * np.pi * 3
    a, b = k - omega**2 * m, omega * (.02*m + .0005*k)
    force = np.array([1000., 0., 0., 0., 0., 0., 0., 0.])
    x = np.linalg.solve(np.block([[a, -b], [b, a]]), force)
    disp = float(np.hypot(x[0], x[4]) * 1000)
    freq = float(np.sqrt(np.linalg.eigvalsh(k / (1000*mass))[0]) / (2*np.pi))
    return disp, freq


def outcome(world, action):
    damage, gain = world.damage, world.gain
    if action == "sensor_correction":
        gain = 1.
    elif action == "structural_intervention":
        damage *= 1-world.repair_efficacy
    elif action == "weaken":
        damage += .15
    elif action not in ("defer", "placebo"):
        raise ValueError("unknown evaluated action")
    disp, freq = mechanics(damage, world.stiffness, world.mass)
    return dict(zip(METRICS, (disp, freq, freq*gain, gain)))


def sample(case, split, seed):
    # Explicit named stress fixtures, with common random numbers across cells.
    world = HiddenWorld(0., 1.)
    if case in ("damage_only", "simultaneous_faults", "changed_mechanics", "incomplete_evidence",
                "ineffective_repair", "misleading_diagnosis"):
        world = HiddenWorld(.25, 1.)
    if case in ("healthy_sensor_fault", "sensor_only_gain", "simultaneous_faults", "changed_noise"):
        world = HiddenWorld(world.damage, 1.20 if case == "sensor_only_gain" else 1.15)
    if case == "changed_mechanics":
        rng = sample_rng(split, seed, "mechanics")
        world = HiddenWorld(.25, 1., float(rng.uniform(.79,.88)), float(rng.uniform(1.06,1.15)), .72)
    if case == "ineffective_repair":
        world = HiddenWorld(.25, 1., repair_efficacy=.10)
    source = HiddenWorld(0., 1.15) if case == "misleading_diagnosis" else world
    nominal = outcome(source, "defer")
    means = [nominal["frequency_readout_hz"], nominal["clean_displacement_mm"], source.gain]
    noise = sample_rng(split, seed, "evidence_noise").normal(size=len(SIGNALS))
    panel = []
    for i, (signal, (_, _, _, sigma)) in enumerate(SIGNALS.items()):
        status, value = "accepted", means[i] + noise[i]*sigma*(2.6 if case == "changed_noise" else 1.)
        if signal == "reference" and case == "changed_noise":
            status = "unreliable"
        if case == "incomplete_evidence" and signal != "frequency":
            status, value = "missing", None
        if case == "incomplete_evidence" and signal == "frequency":
            status = "unreliable"
        panel.append(Evidence(signal, float(value) if value is not None else None, status))
    return world, tuple(panel)


def evaluate(case, split, seed):
    world, panel = sample(case, split, seed)
    cfg = DEFAULT_SETTINGS
    guarded = plan(panel, controls=True)
    nominal = plan(panel, models=DEFAULT_MODELS[:1])
    all_actions = (*ACTIONS, "placebo", "weaken")
    actual = {action: outcome(world, action) for action in all_actions}
    base = actual["defer"]["clean_displacement_mm"]
    costs = {"sensor_correction": cfg.sensor_cost, "structural_intervention": cfg.repair_cost,
             "defer": cfg.review_cost, "placebo": .05, "weaken": .05}
    scores = {}
    for action, result in actual.items():
        after = result["clean_displacement_mm"]
        improves_sensor = abs(result["gain"] - 1) < abs(world.gain - 1)
        useful = (improves_sensor if action == "sensor_correction" else
                  base-after >= cfg.minimum_repair_gain_mm and after <= cfg.displacement_limit_mm)
        cost = costs[action]
        objective = (cfg.structural_weight * max(after-cfg.displacement_target_mm, 0)
                     + cfg.sensor_weight * abs(result["gain"]-1) + cost)
        scores[action] = dict(cost=cost, loss=objective, useful=useful,
                              violation=bool(after > cfg.displacement_limit_mm),
                              worsening=bool(after > base+1e-9),
                              inappropriate=bool(action != "defer" and not useful))
    oracle_eligible = ["defer"] + [
        a for a in ACTIONS if a != "defer" and scores[a]["useful"] and
        scores["defer"]["loss"] - scores[a]["loss"] >= cfg.minimum_loss_improvement]
    oracle = min(oracle_eligible, key=lambda a: (scores[a]["loss"], scores[a]["cost"], a))
    decisions = dict(zip(POLICIES, (guarded["decision"], nominal["decision"], "defer", oracle)))
    predictions = {}
    for action in all_actions:
        predictions[action] = {}
        for metric in METRICS:
            observed = actual[action][metric] - actual["defer"][metric]
            prediction = guarded["alternatives"][action]["predictions"][metric]
            lo, hi = prediction["delta"]["interval90"]
            predictions[action][metric] = dict(
                baseline_error=prediction["baseline"]["mean"]-actual["defer"][metric],
                counterfactual_error=prediction["counterfactual"]["mean"]-actual[action][metric],
                delta_error=prediction["delta"]["mean"]-observed,
                delta_in_interval90=bool(lo-1e-10 <= observed <= hi+1e-10))
    ranked = max(guarded["explanations"], key=lambda x: x["posterior"])
    return dict(case=case, split=split, seed=seed, hidden_world=asdict(world), decisions=decisions,
                scores=scores, actual=actual, predictions=predictions,
                diagnosis_correct=bool((ranked["damage"] > 0, ranked["gain"] != 1) == world.core),
                fit=guarded["predictive_fit"]["passed"], model_disagreement=guarded["model_disagreement"],
                controls={a: guarded["alternatives"][a]["eligible"] for a in ("placebo", "weaken")},
                trace=guarded)


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["case"]].append(row)
    result = {}
    for case, subset in groups.items():
        metrics = {}
        for policy in POLICIES:
            choices = [row["decisions"][policy] for row in subset]
            chosen = [r["scores"][a] for a, r in zip(choices, subset)]
            n = len(subset)
            metrics[policy] = dict(
                decisions={a: choices.count(a) for a in ACTIONS},
                **{k: sum(r[k] for r in chosen)/n for k in ("loss", "cost", "violation", "worsening", "inappropriate")},
                active_violations=sum(a != "defer" and s["violation"] for a, s in zip(choices, chosen)),
                mean_loss_gap_vs_truth=float(np.mean([s["loss"]-r["scores"][r["decisions"]["truth_oracle"]]["loss"]
                                                       for s, r in zip(chosen, subset)])))
        errors = {}
        for action in ACTIONS:
            errors[action] = {}
            for metric in METRICS:
                predictions = [r["predictions"][action][metric] for r in subset]
                errors[action][metric] = {
                    field: float(np.mean([abs(p[field]) for p in predictions]))
                    for field in ("baseline_error", "counterfactual_error", "delta_error")}
                errors[action][metric]["delta_interval90_coverage"] = float(
                    np.mean([p["delta_in_interval90"] for p in predictions]))
        result[case] = dict(n=len(subset), diagnosis_accuracy=float(np.mean([r["diagnosis_correct"] for r in subset])),
                            fit_rate=float(np.mean([r["fit"] for r in subset])),
                            placebo_accepted=sum(r["controls"]["placebo"] for r in subset),
                            harmful_control_accepted=sum(r["controls"]["weaken"] for r in subset),
                            policies=metrics, prediction_mae=errors)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("development", "held_out"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    sources = ("bridge.py", "causaltwin.py", "causaltwin_evaluation.py")
    fingerprint = source_fingerprints(sources)
    if args.split == "held_out":
        lock = json.loads(Path(__file__).with_name("causaltwin_evaluation_lock.json").read_text())
        if lock["sha256"] != fingerprint:
            raise SystemExit("evaluator or planner differs from held-out lock")
        if lock["held_out_seeds"] != [HELD_OUT.start, HELD_OUT.stop-1] or lock["cases"] != list(CASES):
            raise SystemExit("held-out schedule differs from lock")
    path = args.directory / f"{args.split}.jsonl.gz"
    seeds = DEVELOPMENT if args.split == "development" else HELD_OUT
    rows = []
    with path.open("xb") as file, gzip.GzipFile(fileobj=file, mode="wb", mtime=0) as handle:
        for case in CASES:
            for seed in seeds:
                row = evaluate(case, args.split, seed)
                rows.append(row)
                handle.write((json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n").encode())
    summary = args.directory / f"{args.split}_summary.json"
    with summary.open("x") as handle:
        json.dump(dict(split=args.split, seeds=[seeds.start, seeds.stop-1], sha256=fingerprint, cases=summarize(rows)), handle,
                  indent=2, allow_nan=False)
        handle.write("\n")


if __name__ == "__main__":
    main()
