"""Replay an opt-in AI-01 JSONL stream and read its immutable decision snapshots."""
import argparse
from contextlib import closing
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path
import sqlite3

from ai01_planning import evaluate_dose, recommend
from ai01_stream import Replay


APPLICATION_ID = 0x41493031  # AI01, distinct from the demo store


def target_checks(graph, reading, decision):
    """Run the same planner at the neighboring hundredth-mm targets around a saved repair bound."""
    selection = decision["selection"]
    if not selection or selection["action"] != "structural_intervention":
        return []

    step = Decimal("0.01")
    bound = Decimal(str(selection["reference_mm"]["high"]))
    higher = bound.quantize(step, rounding=ROUND_CEILING)
    recorded_target = Decimal(str(decision["protocol"]["reference_target_mm"]))
    results = []
    for target in (higher, higher - step):
        if not 0 < target < recorded_target:
            continue
        alternate = recommend(graph, reading, reference_target_mm=float(target))
        checked = next(option for option in alternate["alternatives"]
                       if (option["action"], option["dose"]) == (selection["action"], selection["dose"]))
        results.append(dict(reference_target_mm=float(target), checked_option=checked,
                            outcome=alternate["outcome"], selection=alternate["selection"],
                            reason=alternate["reason"]))
    return results


def replay(batches):
    engine = Replay()
    earlier = []
    for batch in batches:
        record = engine.ingest(batch)
        source = batch["plan_from"]
        decision = recommend(engine.graph, engine.readings[source]) if source is not None else None
        rechecks = []
        for original_batch, original in earlier:
            choice = original["selection"]
            action, dose = choice["action"], choice["dose"]
            revisions = [row for row in record["revisions"] if (row["action"], row["dose"]) == (action, dose)]
            if revisions:
                reading = engine.readings[original["target_reading"]]
                rechecks.append(dict(
                    original_batch=original_batch, original_graph_version=original["graph_version"],
                    later_batch=record["batch_id"], later_graph_version=engine.graph.version,
                    target_reading=reading.id, target_time=reading.time, protocol=original["protocol"],
                    original_option=choice, checked_option=evaluate_dose(engine.graph, reading, action, dose),
                    revisions=revisions,
                ))
        if decision and decision["selection"] and decision["selection"]["action"] != "defer":
            earlier.append((record["batch_id"], decision))
        if decision is not None:
            checks = target_checks(engine.graph, engine.readings[source], decision)
            if checks:
                record["target_checks"] = checks
        yield dict(record, inputs=batch, decision=decision, rechecks=rechecks)


def read_stream(lines):
    for number, line in enumerate(lines, 1):
        if line.strip():
            try:
                yield json.loads(line)
            except ValueError as exc:
                raise ValueError(f"Invalid JSON on line {number}") from exc


def save_new(path, records):
    # Validate serialization before reserving a new path. Existing files are never opened for writes.
    bodies = [(json.dumps(record, allow_nan=False, sort_keys=True),) for record in records]
    path = Path(path).resolve()
    path.touch(exist_ok=False)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        db.execute("CREATE TABLE batches (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        for action in ("UPDATE", "DELETE"):
            db.execute(f"CREATE TRIGGER no_{action.lower()} BEFORE {action} ON batches "
                       "BEGIN SELECT RAISE(ABORT, 'AI-01 history is recorded as immutable snapshots'); END")
        db.executemany("INSERT INTO batches (body) VALUES (?)", bodies)


def history(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise ValueError("Not an AI-01 history database")
        return [json.loads(body) for (body,) in db.execute("SELECT body FROM batches ORDER BY id")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("replay", help="replay JSONL into a fresh experimental SQLite database")
    ingest.add_argument("stream", type=Path)
    ingest.add_argument("--db", type=Path, required=True)
    commands.add_parser("history", help="read recorded snapshots without running the planner").add_argument(
        "--db", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "replay":
            with args.stream.open(encoding="utf-8") as stream:
                records = list(replay(read_stream(stream)))
            if not records:
                raise ValueError("The stream must contain at least one batch")
            save_new(args.db, records)
        else:
            records = history(args.db)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(records, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
