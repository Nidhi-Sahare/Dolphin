"""Batch evidence and bounded intervention contrasts for an opt-in synthetic bay."""
from dataclasses import asdict, dataclass
from math import isfinite

from causaltwin import Setup


TARGET = "synthetic-bay"
SETUP = Setup()
GRID = {"sensor_correction": (.5, 1.), "structural_intervention": (.25, .5)}
EQUIVALENCE_MM = .020
CANDIDATES = tuple((action, dose) for action, doses in GRID.items() for dose in doses)
QUANTITIES = {"sensor_correction": "primary minus independent displacement",
              "structural_intervention": "independent displacement"}


def fields(record, expected):
    if not isinstance(record, dict) or record.keys() != set(expected.split()):
        raise ValueError(f"expected fields: {expected}")


def identifier(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected a nonempty identifier")
    return value


def timestamp(value):
    if type(value) is not int or value < 0:
        raise ValueError("timestamps must be nonnegative integer ticks")
    return value


@dataclass(frozen=True)
class Interval:
    low: float
    high: float

    @classmethod
    def reading(cls, record):
        fields(record, "mm bound_mm")
        value, bound = record["mm"], record["bound_mm"]
        if not all(type(n) in (int, float) and 0 <= n <= 100 and isfinite(n) for n in (value, bound)):
            raise ValueError("readings and declared bounds must be finite nonnegative millimeters")
        return cls(value - bound, value + bound)

    def minus(self, other):
        return Interval(self.low - other.high, self.high - other.low)

    def within(self, margin):
        return -margin <= self.low <= self.high <= margin


@dataclass(frozen=True)
class Reading:
    """Time-aligned primary and independent reference channels from one unit."""

    id: str
    time: int
    unit: str
    primary: Interval | None
    reference: Interval | None

    @classmethod
    def parse(cls, row):
        fields(row, "id time unit primary reference")
        return cls(identifier(row["id"]), timestamp(row["time"]), identifier(row["unit"]),
                   Interval.reading(row["primary"]) if row["primary"] is not None else None,
                   Interval.reading(row["reference"]) if row["reference"] is not None else None)

    @property
    def discrepancy(self):
        if self.primary is not None and self.reference is not None:
            return self.primary.minus(self.reference)
        return None


@dataclass(frozen=True)
class Edge:
    state: str = "unresolved"
    bounds: Interval | None = None
    evidence: tuple[str, ...] = ()
    reason: str = "No matched intervention evidence"
    time: int = -1


@dataclass(frozen=True)
class Graph:
    version: int = 0
    edges: tuple[Edge, ...] = (Edge(),) * len(CANDIDATES)

    def get(self, action, dose):
        return self.edges[CANDIDATES.index((action, dose))]

    def revise(self, action, dose, effect, evidence, reason, when):
        index = CANDIDATES.index((action, dose))
        old = self.edges[index]
        if when <= old.time:
            raise ValueError("a dose revision must use a newer intervention than its current edge")
        state = "unresolved"
        if effect is not None:
            if effect.low > EQUIVALENCE_MM:
                state, reason = "supported", "Matched reduction exceeds the equivalence margin"
            elif effect.high <= EQUIVALENCE_MM:
                state = "withdrawn" if old.state in ("supported", "withdrawn") else "no_support"
                reason = "The new matched contrast does not reach the effect margin"
            else:
                reason = "The matched bound crosses the effect margin"
        edge = Edge(state, effect, evidence, reason, when)
        revision = Graph(self.version + 1, self.edges[:index] + (edge,) + self.edges[index + 1:])
        return revision, dict(version=revision.version, action=action, dose=dose, from_state=old.state, **asdict(edge))

    def snapshot(self):
        return dict(version=self.version, edges=[dict(action=action, dose=dose, quantity=QUANTITIES[action], **asdict(edge))
                                                  for (action, dose), edge in zip(CANDIDATES, self.edges)])


def contrast(action, rows):
    if any(row.reference is None or row.discrepancy is None for row in rows):
        return None, "Both sensor channels are required on the matched target and sham readings"
    before, after, sham_before, sham_after = rows
    if not before.reference.minus(sham_before.reference).within(EQUIVALENCE_MM):
        return None, "Target and sham reference baselines do not match within the declared margin"
    if not before.discrepancy.minus(sham_before.discrepancy).within(EQUIVALENCE_MM):
        return None, "Target and sham sensor discrepancy baselines do not match within the declared margin"

    physical = before.reference.minus(after.reference).minus(sham_before.reference.minus(sham_after.reference))
    sensor = before.discrepancy.minus(after.discrepancy).minus(sham_before.discrepancy.minus(sham_after.discrepancy))
    if action == "sensor_correction":
        if not physical.within(EQUIVALENCE_MM):
            return None, "The reference contrast does not isolate sensor correction from physical displacement"
        return sensor, ""
    if not sensor.within(EQUIVALENCE_MM):
        return None, "The channel discrepancy contrast does not isolate the structural intervention"
    return physical, ""


class Replay:
    def __init__(self):
        self.graph = Graph()
        self.readings = {}
        self.last_time = -1
        self.batch_ids = set()
        self.event_ids = set()
        self.used_readings = set()

    def ingest(self, batch):
        fields(batch, "id time readings interventions plan_from")
        name, now = identifier(batch["id"]), timestamp(batch["time"])
        if name in self.batch_ids or now <= self.last_time:
            raise ValueError("batch IDs must be unique and batch timestamps strictly increasing")
        if not isinstance(batch["readings"], list) or not isinstance(batch["interventions"], list):
            raise ValueError("readings and interventions must be lists")
        readings = self.readings.copy()
        graph, revisions, passive = self.graph, [], []
        event_ids, used = self.event_ids.copy(), self.used_readings.copy()
        for raw in batch["readings"]:
            row = Reading.parse(raw)
            if row.id in readings or row.id in event_ids or not self.last_time < row.time <= now:
                raise ValueError("readings must be new and arrive in their timestamp window")
            readings[row.id] = row
            if row.discrepancy is not None:
                passive.append(dict(reading=row.id, primary_minus_reference_mm=asdict(row.discrepancy)))

        for event in batch["interventions"]:
            fields(event, "id time action dose target_before target_after sham_before sham_after")
            name_id, when = identifier(event["id"]), timestamp(event["time"])
            action, dose = event["action"], event["dose"]
            ids = tuple(identifier(event[key]) for key in ("target_before", "target_after", "sham_before", "sham_after"))
            if (name_id in event_ids or name_id in readings or type(dose) not in (int, float) or (action, dose) not in CANDIDATES
                    or len(set(ids)) != 4 or not set(ids) <= readings.keys() or used.intersection(ids)):
                raise ValueError("expected a new intervention at a tested dose with four distinct unused readings")
            rows = tuple(readings[key] for key in ids)
            before, after, sham_before, sham_after = rows
            if not (before.unit == after.unit == TARGET and sham_before.unit == sham_after.unit != TARGET
                    and before.time == sham_before.time < when < after.time == sham_after.time <= now):
                raise ValueError("interventions require a time-matched target and separate sham pair")
            effect, detail = contrast(action, rows)
            graph, revision = graph.revise(action, dose, effect, (name_id, *ids), detail, when)
            revisions.append(revision)
            event_ids.add(name_id)
            used.update(ids)

        target = batch["plan_from"]
        if target is not None and (identifier(target) not in readings or readings[target].unit != TARGET):
            raise ValueError("plan_from must name a received target reading")

        self.graph, self.readings, self.event_ids, self.used_readings = graph, readings, event_ids, used
        self.batch_ids.add(name)
        self.last_time = now
        return dict(batch_id=name, time=now, passive=passive, revisions=revisions, graph=graph.snapshot())
