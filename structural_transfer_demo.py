"""Opt-in replay of a synthetic target correction through the existing transfer planner."""
import argparse
from copy import deepcopy
import json
from math import isfinite
import sqlite3

from causaltwin_boundary import commitment
from causaltwin_replay import PANELS, observation, replay_configuration, replay_panel
from structural_evidence_store import StructuralEvidenceStore, TARGET


SCENARIO = "consistent"
KEEP_UNCERTAINTY = object()


def register(store, name, scope, stage="target"):
    panel = deepcopy(PANELS[SCENARIO])
    pilot = panel["replies"]["target_pilot"][1]
    receipts = [row for row in panel["receipts"] if row["acquisition"] == pilot["acquisition"]]
    if len(receipts) != 1:
        raise ValueError("the synthetic fixture must have exactly one pilot receipt")
    panel["receipts"].remove(receipts[0])
    observations = {f"primary:{i}": {"reading": row} for i, row in enumerate(panel["primary"])}
    panel["primary"] = [None] * len(panel["primary"])
    for key, row in panel["replies"].items():
        if row is not None:
            observations[f"reply:{key}"] = {"reading": row}
            panel["replies"][key] = None
    observations[TARGET]["receipt"] = receipts[0]
    store.add_case(name, scope, stage, panel, replay_configuration(), observations)
    return reassess(store, name)


def _inputs(job):
    case = job["case"]
    panel = job["template"]
    if case["stage"] == "initial":
        pilot_sources = {row["source"] for row in panel["offers"] if row["key"] == "target_pilot"}
        panel["offers"] = [row for row in panel["offers"] if row["key"] != "target_pilot"]
        panel["instruments"] = [row for row in panel["instruments"] if row["source"] not in pilot_sources]
        panel["calibration"] = [row for row in panel["calibration"] if row["instrument"]["source"] not in pilot_sources]
        panel["replies"].pop("target_pilot", None)
    versions = []
    for entry in job["versions"]:
        group, key = entry["slot"].split(":", 1)
        payload = entry["payload"]
        if group == "primary":
            panel["primary"][int(key)] = payload["reading"]
        else:
            panel["replies"][key] = payload["reading"]
        if "receipt" in payload:
            panel["receipts"].append(payload["receipt"])
        versions.append({key: entry[key] for key in ("id", "slot", "revision", "reason")})
    return dict(request={"scenario": SCENARIO, "stage": case["stage"]}, panel=panel,
                configuration=job["configuration"], evidence_versions=versions)


def _explanation(previous, inputs, result):
    action = result["decision"]["action"]
    if previous:
        old_action = json.loads(previous["result"])["decision"]["action"]
        old_versions = {entry["slot"]: entry["id"] for entry in
                        json.loads(previous["inputs"])["evidence_versions"]}
    else:
        old_action, old_versions = None, {}
    changes = [{**entry, "previous_id": old_versions.get(entry["slot"])}
               for entry in inputs["evidence_versions"]
               if previous and old_versions.get(entry["slot"]) != entry["id"]]
    return dict(previous_action=old_action, action=action,
                action_changed=(old_action != action) if previous else None,
                evidence_changes=changes, transfer_status=result["transfer"]["status"],
                transfer_reasons=result["transfer"]["reasons"],
                planner_reasons=result["decision"]["reasons"])


def reassess(store, name):
    job = store.begin_job(name)
    if job is None:
        return "no_pending_job"
    try:
        inputs = _inputs(job)
        inputs["configuration"]["include_model_ranges"] = True
        if job["previous"]:
            previous = json.loads(job["previous"]["result"])["decision"]
            if previous.get("outcome") != "Cannot assess":
                inputs["configuration"]["previous_action"] = previous["action"]
        result = replay_panel(inputs["panel"], inputs["request"], inputs["configuration"])
        explanation = _explanation(job["previous"], inputs, result)
    except Exception as exc:
        store.record_error(job, f"{type(exc).__name__}: {exc}")
        return "planner_error"
    if not store.publish(job, inputs, result, explanation):
        return "stale_snapshot"
    return "published"


def correct_displacement(store, name, after_mm, reason, *, uncertainty=KEEP_UNCERTAINTY):
    def change(payload):
        # This opt-in workflow is the authority for its synthetic fixture only.
        data = payload["reading"][1]
        error = data["displacement_error"] if uncertainty is KEEP_UNCERTAINTY else uncertainty
        data.update(after_mm=_json_number(after_mm), displacement_error=_json_number(error))
        receipt = payload["receipt"]
        receipt["digest"] = commitment(observation(payload["reading"]), receipt["captured_at"])
        return payload

    return store.correct_target(name, change, reason)


def _json_number(value):
    # A non-finite submission must survive persistence for the planner to reject it.
    if isinstance(value, float) and not isfinite(value):
        return str(value)
    return value


def _cli_number(value):
    try:
        return float(value)
    except ValueError:
        return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="path to a separate structural evidence SQLite database")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="evaluate and persist a synthetic baseline case")
    add.add_argument("case")
    add.add_argument("--scope", required=True, help="cases with this scope share the pilot")
    add.add_argument("--stage", choices=("initial", "target"), required=True)
    correct = commands.add_parser("correct", help="queue reassessment of an already revealed synthetic pilot")
    correct.add_argument("case")
    correct.add_argument("--after-mm", type=_cli_number)
    correct.add_argument("--uncertainty", type=_cli_number, default=KEEP_UNCERTAINTY,
                         help="displacement uncertainty per reading in mm")
    correct.add_argument("--reason", required=True)
    commands.add_parser("run", help="run one pending job for the named case").add_argument("case")
    commands.add_parser("show", help="read immutable decisions and current job status").add_argument("case")
    args = parser.parse_args()
    try:
        store = StructuralEvidenceStore(args.db, create=args.command == "add")
        outcome = None
        if args.command == "add":
            outcome = register(store, args.case, args.scope, args.stage)
        elif args.command == "correct":
            correct_displacement(store, args.case, args.after_mm, args.reason, uncertainty=args.uncertainty)
        elif args.command == "run":
            outcome = reassess(store, args.case)
        report = store.history(args.case)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    if outcome is not None:
        report["outcome"] = outcome
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(outcome == "planner_error")


if __name__ == "__main__":
    raise SystemExit(main())
