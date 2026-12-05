"""Auditable simulator benchmark built from the bundled matched repair reading."""
from copy import deepcopy
from math import isfinite
from pathlib import Path

from ai01_planning import recommend
from ai01_replay import read_stream
from ai01_stream import Replay


def benchmark(target_mm, reference_mm, discrepancy_mm):
    for value, low, high in ((target_mm, .600, 1.100), (reference_mm, .650, 1.050), (discrepancy_mm, 0., .150)):
        if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
            raise ValueError("Use the input ranges shown in Planner lab.")
    with Path(__file__).with_name("ai01_held_out.jsonl").open(encoding="utf-8") as stream:
        initial, *batches = list(read_stream(stream))
    trial = next(batch for batch in batches if any(event["action"] == "structural_intervention" and event["dose"] == .5
                                                   for event in batch["interventions"]))

    def run(reference, gap, matched):
        opening = deepcopy(initial)
        reading = opening["readings"][0]
        reading["reference"]["mm"] = reference
        reading["primary"]["mm"] = reference + gap
        engine = Replay()
        engine.ingest(opening)
        evidence = engine.ingest(matched)
        return opening, evidence, recommend(engine.graph, engine.readings[opening["plan_from"]],
                                            reference_target_mm=target_mm)

    opening, evidence, decision = run(reference_mm, discrepancy_mm, trial)
    conditions = []
    for reference in (reference_mm, reference_mm + .020):
        for gap in (discrepancy_mm, discrepancy_mm + .040):
            _, _, result = run(reference, gap, trial)
            tested = next(option for option in result["alternatives"]
                          if option["action"] == "structural_intervention" and option["dose"] == .5)
            conditions.append(dict(reference_mm=reference, discrepancy_mm=gap,
                                   upper_mm=tested["reference_mm"]["high"], outcome=result["outcome"]))
    control = deepcopy(trial)
    event = control["interventions"][0]
    readings = {row["id"]: row for row in control["readings"]}
    for channel in ("reference", "primary"):
        decline = readings[event["target_before"]][channel]["mm"] - readings[event["target_after"]][channel]["mm"]
        readings[event["sham_after"]][channel]["mm"] = readings[event["sham_before"]][channel]["mm"] - decline
    _, control_evidence, control_decision = run(reference_mm, discrepancy_mm, control)
    return dict(
        source="ai01_held_out.jsonl", opening=opening, trial=trial, evidence=evidence, decision=decision,
        conditions=conditions, control=dict(trial=control, evidence=control_evidence, decision=control_decision),
    )
