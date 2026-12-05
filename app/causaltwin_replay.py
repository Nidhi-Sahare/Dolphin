"""Read-only adapter from staged simulated observations to transfer decisions."""
from dataclasses import asdict
import json
from pathlib import Path

from causaltwin_boundary import Calibration, Receipt, TrustSnapshot, acquire_with_boundary
from causaltwin_independent import Acquisition, BenchOutcome, BenchProtocol, Instrument, Offer, OperatingPoint, TransferDomain
from causaltwin_transfer import PilotProtocol, TargetPilot, acquire_transfer
from causaltwin import DEFAULT_SETTINGS

PANELS = json.loads(Path(__file__).with_name("transfer_replay_fixtures.json").read_text(encoding="utf-8"))
PROTOCOL = BenchProtocol(("bench_A", "bench_B", "replicate-A"))
PILOT = PilotProtocol("bay-1")
POINT = OperatingPoint()
ACTIONS = {"defer": "Defer", "structural_intervention": "Restore spring stiffness",
           "sensor_correction": "Correct sensor gain"}


def scenarios():
    return {key: panel["label"] for key, panel in PANELS.items()}


def instrument(row):
    return Instrument(**{**row, "upstream": tuple(row["upstream"])})


def observation(entry):
    if entry is None:
        return None
    kind, data = entry
    if kind == "Acquisition":
        return Acquisition(**data)
    constructor, point = {"BenchOutcome": (BenchOutcome, "operating_point"),
                          "TargetPilot": (TargetPilot, "point")}[kind]
    return constructor(**{**data, point: OperatingPoint(**data[point])})


def calculate_replay(request):
    if not isinstance(request, dict) or set(request) != {"scenario", "stage"}:
        raise ValueError("scenario and stage are required")
    name, stage = request["scenario"], request["stage"]
    if not isinstance(name, str) or name not in PANELS:
        raise ValueError("unknown replay scenario")
    if stage not in ("initial", "target"):
        raise ValueError("unknown replay stage")
    return replay_panel(PANELS[name], request, replay_configuration())


def replay_configuration():
    return dict(episode="episode", operating_point=asdict(POINT), protocol=asdict(PROTOCOL),
                pilot=asdict(PILOT), budget=1.25)


def replay_panel(panel, request, configuration):
    """Run the staged planner with an explicit, serializable input snapshot."""
    stage = request["stage"]
    point = OperatingPoint(**configuration["operating_point"])
    protocol_fields = configuration["protocol"]
    protocol = BenchProtocol(**{
        **protocol_fields,
        "sources": tuple(protocol_fields["sources"]),
        "domain": TransferDomain(**{key: tuple(value) for key, value in protocol_fields["domain"].items()}),
    })
    pilot_protocol = PilotProtocol(**configuration["pilot"])
    primary = tuple(Acquisition(**row) for row in panel["primary"])
    pilot_source = next((row["source"] for row in panel["offers"] if row["key"] == "target_pilot"), None)
    pilot_entry = panel["replies"].get("target_pilot")
    pilot_acquisition = pilot_entry[1]["acquisition"] if pilot_entry is not None else None

    def context(include_target):
        offers = tuple(Offer(**row) for row in panel["offers"]
                       if include_target or row["key"] != "target_pilot")
        instruments = tuple(instrument(row) for row in panel["instruments"]
                            if include_target or row["source"] != pilot_source)
        anchors = tuple(Calibration(**{**row, "instrument": instrument(row["instrument"])})
                        for row in panel["calibration"]
                        if include_target or row["instrument"]["source"] != pilot_source)
        receipts = tuple(Receipt(**row) for row in panel["receipts"]
                         if include_target or row["acquisition"] != pilot_acquisition)
        snapshot = TrustSnapshot(anchors, receipts, panel["now"], panel["max_age"], frozenset(panel["revoked"]))
        return instruments, dict(snapshot=snapshot, offers=offers, episode=configuration["episode"], point=point,
                                 compromised=panel["blocked"], revoked=panel["withdrawn"],
                                 protocol=protocol, budget=configuration["budget"])

    def reply(offer):
        return observation(panel["replies"][offer.key])

    initial_instruments, initial_context = context(False)
    provisional = acquire_with_boundary(primary, initial_instruments, collect=reply, **initial_context)
    current_instruments, current_context = context(stage == "target")
    collected = {}

    def collect(offer):
        row = reply(offer)
        collected[offer.key] = row
        return row

    result = acquire_transfer(primary, current_instruments, collect=collect, pilot_protocol=pilot_protocol,
                              require_target=stage == "target", previous_action=configuration.get("previous_action"),
                              include_model_ranges=configuration.get("include_model_ranges", False),
                              **current_context)
    transfer = result["transfer"]
    option = provisional["analysis"]["alternatives"][provisional["decision"]]
    pilot = collected.get("target_pilot")
    pilot_provenance = None
    if pilot is not None:
        binding = next((item for item in current_context["snapshot"].calibrations
                        if item.instrument.source == pilot.source), None)
        receipts = [asdict(item) for item in current_context["snapshot"].receipts
                    if item.acquisition == pilot.acquisition]
        pilot_provenance = dict(instrument=asdict(binding.instrument) if binding else None, receipts=receipts)
    record = dict(
        version=1, inputs=request, scenario=panel["label"],
        initial=dict(decision=provisional["decision"], label=ACTIONS[provisional["decision"]],
                     diagnosis=provisional["diagnosis"], posterior=provisional["posterior"],
                     expected_loss=option["expected_loss_known_only"], acquisition_cost=provisional["acquisition_cost"],
                     evidence=provisional["evidence"], independent_channels=provisional["independent_channels"],
                     bench=provisional["qualification"]),
        target=dict(offered=stage == "target", observation=asdict(pilot) if pilot is not None else None,
                    provenance=pilot_provenance),
        decision=dict(action=result["decision"], label=ACTIONS[result["decision"]],
                      eligible=result["eligible"], reasons=result["reasons"], requests=result["requests"],
                      acquisition_cost=result["acquisition_cost"], **result["recommendation"]),
        transfer=transfer, evidence=result["evidence"], trust_rejections=result["trust_rejections"],
        purchases=result["purchases"],
        assumptions=dict(operating_point=asdict(point), protocol=asdict(protocol), pilot=asdict(pilot_protocol),
                         mechanics=result["analysis"]["mechanics"], utility=asdict(DEFAULT_SETTINGS),
                         reliability=result["analysis"]["settings"], synthetic=True, fixed_causal_model=True,
                         full_dose_safety_established=False),
    )
    if "modeled_displacement" in result:
        record["model_ranges"] = dict(result["modeled_displacement"], pilot_envelopes=transfer["compatibility"])
    return record
