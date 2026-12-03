"""Export observable inputs from three frozen transfer trials, offline only."""
from dataclasses import asdict
import json

from causaltwin_boundary_evaluation import OFFERS, make_case
from causaltwin_transfer_evaluation import CASES, augmented


def export():
    cases = {
        "consistent": ("Consistent target response", "benign_target"),
        "conflict": ("Bench and target disagreement", "hidden_bench_bias"),
        "unresolved": ("Unresolved target response", "imprecise_target"),
    }
    panels = {}
    for key, (label, case) in cases.items():
        base = make_case(CASES[case], "transfer-held_out", 406000)
        _, _, primary, _, _, blocked, revoked, _ = base
        instruments, replies, offers, snapshot = augmented(case, "held_out", 406000, base)
        panels[key] = dict(
            label=label, primary=[asdict(row) for row in primary],
            instruments=[asdict(row) for row in instruments],
            offers=[asdict(offer) for offer in OFFERS + offers],
            replies={key: [type(row).__name__, asdict(row)] if row is not None else None
                     for key, row in replies.items()},
            calibration=[asdict(row) for row in snapshot.calibrations],
            receipts=[asdict(row) for row in snapshot.receipts],
            now=snapshot.now, max_age=snapshot.max_age, revoked=sorted(snapshot.revoked),
            blocked=sorted(blocked), withdrawn=sorted(revoked),
        )
    return panels


if __name__ == "__main__":
    print(json.dumps(export(), ensure_ascii=False, allow_nan=False, indent=2))
