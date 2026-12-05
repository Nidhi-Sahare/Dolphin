"""Compute one bundled evidence batch at a time in isolated local sessions."""
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Iterator
from uuid import UUID

from ai01_replay import read_stream, replay


@dataclass
class EvidenceRun:
    case: str
    steps: Iterator[dict]
    total: int
    records: list[dict] = field(default_factory=list)


class EvidenceRuns:
    def __init__(self, *, sensor=False):
        self.fixtures = {"repair": Path(__file__).with_name("ai01_held_out.jsonl")}
        if sensor:
            self.fixtures["sensor"] = Path(__file__).with_name("ai01_sensor_case.jsonl")
        self.runs = {}
        self.lock = Lock()

    def advance(self, case, run_id, index):
        if not isinstance(case, str) or case not in self.fixtures or type(index) is not int or index < 0:
            raise ValueError("Supply a bundled investigation and a nonnegative batch index.")
        if not isinstance(run_id, str) or len(run_id) != 36 or str(UUID(run_id, version=4)) != run_id:
            raise ValueError("Supply a valid run ID.")
        with self.lock:
            run = self.runs.get(run_id)
            if run is None:
                if index != 0:
                    raise LookupError("Start a fresh run before applying another batch.")
                with self.fixtures[case].open(encoding="utf-8") as source:
                    batches = list(read_stream(source))
                run = EvidenceRun(case, replay(batches), len(batches))
            if run.case != case or index > len(run.records) or index >= run.total:
                raise LookupError("This batch is out of order or belongs to another investigation.")
            if index == len(run.records):
                run.records.append(next(run.steps))
                self.runs[run_id] = run
            return {"batch": index, "total": run.total, "record": run.records[index]}
