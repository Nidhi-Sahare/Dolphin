"use strict";

const byId = (id) => document.getElementById(id);
const scenario = byId("transfer-scenario");
const check = byId("target-check");
const reset = byId("transfer-reset");
const download = byId("transfer-download");
const status = byId("transfer-status");
const timeline = byId("investigation");
const number = (value, places = 3) => value.toFixed(places);
const percent = (value) => number(value * 100, 1) + "%";
const text = (id, content) => { byId(id).textContent = content; };
let report = null;
let busy = false;

const channels = {
  frequency: ["Primary frequency", "Hz"],
  reference: ["Primary displacement", "mm"],
  gain_check: ["Primary gain check", ""],
  audit_reference: ["Independent displacement", "mm"],
  audit_gain: ["Independent gain check", ""],
  audit_offset: ["Independent offset", "Hz"],
};
const diagnoses = {
  healthy: "Healthy",
  structural: "Structural stiffness loss",
  sensor: "Sensor fault",
  simultaneous: "Structural loss with sensor fault",
  unsupported: "Model unsupported",
  insufficient_evidence: "Insufficient evidence",
};

function node(tag, content) {
  const item = document.createElement(tag);
  item.textContent = content;
  return item;
}

function list(id, entries) {
  byId(id).replaceChildren(...entries.map((entry) => node("li", entry)));
}

function evidenceRow(title, reading, note, identity, dependencies) {
  const card = node("article", "");
  card.append(node("strong", title), node("p", reading), node("small", note));
  const details = node("details", "");
  details.append(node("summary", "Provenance and dependencies"), node("p", identity));
  if (dependencies.length) details.append(node("p", dependencies.join(" · ")));
  card.append(details);
  return card;
}

function initialEvidence(row, initial) {
  const [label, unit] = channels[row.channel] || ["Bench restoration test", ""];
  const reading = row.channel
    ? number(row.value) + " ± " + number(row.sigma) + (unit ? " " + unit : "")
    : "Normalized stiffness " + number(row.before_k) + " → " + number(row.after_k) +
      " (± " + number(row.error_bound) + " per reading)";
  let role = row.accepted ? "Admitted" : row.reason;
  if (row.accepted && row.channel) {
    role = initial.independent_channels.includes(row.channel) ? "Used for diagnosis" : "Recorded context";
  }
  return evidenceRow(label, reading, role, row.record + " · " + row.acquisition + " · " +
    row.source + (row.provenance ? " · " + row.provenance : ""), row.dependencies);
}

function render(record) {
  const { initial, target, transfer, decision, assumptions } = record;
  const support = Object.hasOwn(initial.posterior, initial.diagnosis)
    ? " · " + percent(initial.posterior[initial.diagnosis]) + " modeled probability" : "";
  text("transfer-diagnosis", (diagnoses[initial.diagnosis] || initial.diagnosis) + support);
  byId("initial-evidence").replaceChildren(...initial.evidence.map((row) => initialEvidence(row, initial)));

  const attempted = transfer.purchases.some((purchase) => purchase.key === "target_pilot");
  text("target-state", !target.offered ? "The target pilot is held back. Run the check to introduce its reading."
    : target.observation ? "The target check returned a simulated measurement."
    : attempted ? "The target check returned no measurement."
    : "The planner did not collect the offered target reading.");
  const targetContainer = byId("target-evidence");
  targetContainer.replaceChildren();
  if (target.observation) {
    const row = target.observation;
    const admitted = transfer.evidence.find((item) => item.acquisition === row.acquisition);
    const instrument = target.provenance.instrument;
    const receipts = target.provenance.receipts.map((item) => item.authority + " at t=" + item.captured_at);
    targetContainer.append(evidenceRow(
      percent(row.fraction) + " restoration pilot",
      "Displacement " + number(row.before_mm) + " → " + number(row.after_mm) + " mm (± " +
        number(row.displacement_error) + " mm per reading)",
      "Normalized stiffness " + number(row.before_k) + " → " + number(row.after_k) + " (± " +
        number(row.stiffness_error, 4) + "). " +
        (admitted ? "Passed provenance intake." : "Did not pass provenance intake."),
      [row.asset, row.record, row.acquisition, row.source, instrument?.provenance, ...receipts].filter(Boolean).join(" · "),
      admitted?.dependencies || (instrument ? [instrument.sensor, instrument.calibration, ...instrument.upstream] : [])
    ));
  }

  const assessment = {
    supported_under_protocol: "The target response is compatible with the modeled repair. The planner supports transfer under the declared protocol.",
    defer: "The available evidence does not establish transfer.",
    not_required: "The provisional action did not require a repair transfer check.",
  };
  const range = ([low, high]) => percent(low) + " to " + percent(high);
  const bench = initial.bench ? " Bench efficacy bound " + range([initial.bench.low, initial.bench.high]) + "." : "";
  const combined = transfer.interval ? " Combined efficacy bound " + range(transfer.interval) + "." : "";
  text("transfer-assessment", (assessment[transfer.status] || transfer.status) + bench + combined);
  list("transfer-reasons", transfer.reasons);
  const point = assumptions.operating_point;
  text("transfer-assumptions", "The model treats spring repair as a stiffness change and sensor correction as a change in the reading. " +
    "The replay assumes the pilot scales proportionally to full dose at " + point.load + " N, " +
    point.temperature + " °C and " + point.frequency + " Hz, with a " +
    number(assumptions.pilot.transfer_allowance * 100, 1) + " percentage-point transfer allowance. A compatible pilot cannot rule out a different full-dose response.");
  list("transfer-compatibility", transfer.compatibility.map((item) => item.model + " · " +
    (item.compatible ? "compatible" : "incompatible") + " · modeled reduction " +
    item.reduction.map((value) => number(value)).join(" to ") + " mm"));

  text("provisional-action", initial.label);
  text("verdict-caption", target.offered ? "Final · after target check" : "Current · before target check");
  text("final-action", decision.label);
  text("decision-change", decision.action === initial.decision
    ? "The planner retained the provisional action."
    : "The planner changed the provisional action to " + decision.label.toLowerCase() + ".");
  text("decision-cost", "Acquisition cost " + number(decision.acquisition_cost, 2) + " synthetic units" +
    (target.offered ? " · " + number(decision.acquisition_cost - initial.acquisition_cost, 2) + " added by the check" : ""));
  timeline.hidden = false;
}

function controls() {
  check.disabled = busy || !report || report.inputs.stage === "target";
  reset.disabled = busy || !scenario.value;
  download.disabled = busy || !report;
  scenario.disabled = busy || !scenario.options.length;
}

async function getJSON(url, options = {}) {
  const response = await fetch(url, { ...options, signal: AbortSignal.timeout(10000) });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "The replay service returned an error.");
  return body;
}

async function run(stage) {
  const inputs = { scenario: scenario.value, stage };
  if (stage === "initial") {
    report = null;
    timeline.hidden = true;
  }
  busy = true;
  controls();
  timeline.setAttribute("aria-busy", "true");
  status.dataset.error = "false";
  status.textContent = stage === "target" ? "Checking target evidence with the planner…" : "Loading initial evidence…";
  try {
    const result = await getJSON("/api/transfer-replay", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(inputs),
    });
    if (result.version !== 1 || result.inputs.scenario !== inputs.scenario || result.inputs.stage !== stage) {
      throw new Error("The response did not match the requested stage.");
    }
    render(result);
    report = result;
    status.textContent = stage === "target" ? "Reassessment complete." : "Initial evidence ready.";
  } catch (error) {
    if (report) render(report);
    status.dataset.error = "true";
    status.textContent = "Replay unavailable. " + (report
      ? "The previous result is still displayed. Retry the target check."
      : "Select a replay or use Reset replay to retry.");
  } finally {
    busy = false;
    timeline.removeAttribute("aria-busy");
    controls();
    if (stage === "target" && report?.inputs.stage === "target") {
      byId("final-action").setAttribute("tabindex", "-1");
      byId("final-action").focus();
    }
  }
}

check.addEventListener("click", () => run("target"));
reset.addEventListener("click", () => run("initial"));
scenario.addEventListener("change", () => run("initial"));
download.addEventListener("click", () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + "\n"], { type: "application/json" }));
  const link = node("a", "");
  link.href = url;
  link.download = "swarmmind-transfer-" + report.inputs.scenario + "-" + report.inputs.stage + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

getJSON("/api/transfer-scenarios").then((options) => {
  for (const [key, label] of Object.entries(options)) scenario.add(new Option(label, key));
  return run("initial");
}).catch(() => {
  status.dataset.error = "true";
  status.textContent = "Replay scenarios unavailable. Reload this page to retry.";
});
