"""What-if comparison using direct displacement contrasts on the tested dose grid."""
from dataclasses import asdict

from ai01_stream import CANDIDATES, EQUIVALENCE_MM, GRID, SETUP, TARGET, Interval
from causaltwin import DEFAULT_SETTINGS, action_cost, loss


REFERENCE_TARGET_MM = .80
DISCREPANCY_TARGET_MM = .04
DISCREPANCY_LOSS_PER_MM = 12.
PROTOCOL = dict(
    target=TARGET, setup=dict(asdict(SETUP), frequency_hz=3.), doses=GRID, defer_dose=0.,
    base_costs={action: action_cost(action, DEFAULT_SETTINGS) for action in (*GRID, "defer")},
    reference_target_mm=REFERENCE_TARGET_MM, absolute_discrepancy_target_mm=DISCREPANCY_TARGET_MM,
    equivalence_mm=EQUIVALENCE_MM, discrepancy_loss_per_mm=DISCREPANCY_LOSS_PER_MM,
    measurement_units="mm", stiffness_estimate=None,
    graph_rule="Newest matched contrast per dose replaces earlier evidence. Passive readings never revise edges.",
    scope="One synthetic operating point, fixed 1000 N, 40 C, 3 Hz. Displacement-only observations.",
    response_rule="Use only measured effect bounds at the same tested dose. Transfer the additive effect to the target "
                  "reading under the same operating conditions. Hold the other quantity fixed under the declared "
                  "isolation margin and widen its forecast by that margin. No interpolation or extrapolation.",
    uncertainty_rule="Worst-case interval arithmetic, including the measurement bounds and the isolation margin. "
                     "The reference upper bound and both discrepancy extremes must meet their targets.",
    comparison_rule="Among tested doses, retain the smallest qualifying dose for each action. Compare those "
                    "candidates with qualifying Defer by minimum worst-case loss, then cost, action and dose. "
                    "Intervention cost is the existing base cost times dose. Physical loss uses the existing "
                    "displacement penalty. Add the declared penalty for the worst channel discrepancy.",
)


def forecast(action, dose, reference, discrepancy, *, reference_target_mm=REFERENCE_TARGET_MM):
    settings = DEFAULT_SETTINGS
    base_cost = action_cost(action, settings)
    cost = base_cost if action == "defer" else base_cost * dose
    gap = max(abs(discrepancy.low), abs(discrepancy.high))
    meets_reference = reference.high <= reference_target_mm
    meets_discrepancy = gap <= DISCREPANCY_TARGET_MM
    return dict(reference_mm=asdict(reference), discrepancy_mm=asdict(discrepancy), cost=cost,
                worst_loss=loss((reference.high, 0., 0., 1.), action, settings) - base_cost + cost
                           + DISCREPANCY_LOSS_PER_MM * gap,
                qualifies=meets_reference and meets_discrepancy,
                reason=("Both worst-case bounds meet their targets" if meets_reference and meets_discrepancy else
                        "Reference displacement upper bound exceeds the target" if not meets_reference else
                        "Worst-case channel discrepancy exceeds the target"))


def evaluate_dose(graph, reading, action, dose, *, reference_target_mm=REFERENCE_TARGET_MM):
    edge = graph.get(action, dose)
    option = dict(action=action, dose=dose, cost=action_cost(action, DEFAULT_SETTINGS) * dose,
                  edge_state=edge.state, effect_mm=asdict(edge.bounds) if edge.bounds else None,
                  evidence=[reading.id, *edge.evidence], qualifies=False, reason=edge.reason)
    if edge.state == "supported":
        margin = Interval(-EQUIVALENCE_MM, EQUIVALENCE_MM)
        if action == "sensor_correction":
            after = forecast(action, dose, reading.reference.minus(margin), reading.discrepancy.minus(edge.bounds),
                             reference_target_mm=reference_target_mm)
        else:
            after = forecast(action, dose, reading.reference.minus(edge.bounds), reading.discrepancy.minus(margin),
                             reference_target_mm=reference_target_mm)
        option.update(after)
    return option


def recommend(graph, reading, *, reference_target_mm=REFERENCE_TARGET_MM):
    result = dict(graph_version=graph.version, target_reading=reading.id, target_time=reading.time,
                  protocol={**PROTOCOL, "reference_target_mm": reference_target_mm}, alternatives=[])
    if reading.reference is None or reading.discrepancy is None:
        return dict(result, outcome="Cannot assess", selection=None,
                    reason="Both sensor channels are required in the planning reading")
    reference, discrepancy = reading.reference, reading.discrepancy
    baseline = dict(action="defer", dose=0., evidence=[reading.id],
                    **forecast("defer", 0., reference, discrepancy, reference_target_mm=reference_target_mm))
    alternatives = [baseline]
    first_by_action = {"defer": baseline} if baseline["qualifies"] else {}
    uncertain = False

    for action, dose in CANDIDATES:
        option = evaluate_dose(graph, reading, action, dose, reference_target_mm=reference_target_mm)
        if option["qualifies"]:
            first_by_action.setdefault(action, option)
        uncertain |= option["edge_state"] == "unresolved"
        alternatives.append(option)

    result["alternatives"] = alternatives
    if not first_by_action:
        if uncertain:
            return dict(result, outcome="Cannot assess", selection=None,
                        reason="No option qualifies on the available evidence and at least one tested dose remains unresolved")
        return dict(result, outcome="Defer", selection=baseline, reason="No tested intervention meets both worst-case targets")
    choice = min(first_by_action.values(), key=lambda row: (row["worst_loss"], row["cost"], row["action"], row["dose"]))
    outcome = {"defer": "Defer", "sensor_correction": "Correct sensor", "structural_intervention": "Repair"}
    reason = ("The unchanged reading meets both targets at the least worst-case loss" if choice["action"] == "defer"
              else "Lowest worst-case loss among options retained at the smallest qualifying tested dose per action")
    return dict(result, outcome=outcome[choice["action"]], selection=choice, reason=reason)
