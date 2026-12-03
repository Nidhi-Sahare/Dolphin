import {updateBay, bayReadings} from "/bridge-scene.js";

const byId = (id) => document.getElementById(id);
const scenario = byId("transfer-scenario");
const check = byId("target-check");
const reset = byId("transfer-reset");
const download = byId("transfer-download");
const status = byId("transfer-status");
const timeline = byId("investigation");
const retry = byId("transfer-retry");
const number = (value, places = 3) => value.toFixed(places);
const percent = (value) => number(value * 100, 1) + "%";
const text = (id, content) => { byId(id).textContent = content; };
let report = null;
let busy = false;
let retryStage = "initial";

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

  byId("bench-bound").replaceChildren(
    node("strong", initial.bench ? percent(initial.bench.low) + " to " + percent(initial.bench.high) : "Unqualified"),
    node("span", "Bench repair efficacy bound"),
  );

  const attempted = transfer.purchases.some((purchase) => purchase.key === "target_pilot");
  text("target-state", !target.offered ? "Reveal the recorded pilot to test whether the bench result applies to this bay."
    : target.observation ? "The recorded pilot measured the bay before and after a simulated partial repair."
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
        (admitted ? "The source, dependencies and receipt passed the provenance checks." : "The record failed the provenance checks."),
      [row.asset, row.record, row.acquisition, row.source, instrument?.provenance, ...receipts].filter(Boolean).join(" · "),
      admitted?.dependencies || (instrument ? [instrument.sensor, instrument.calibration, ...instrument.upstream] : [])
    ));
  }

  const assessment = {
    supported_under_protocol: "The measured response agrees with a plausible model, and the bench and pilot support a repair under the declared assumptions.",
    defer: "The available evidence does not establish transfer.",
    not_required: "The provisional action did not require a repair transfer check.",
  };
  const range = ([low, high]) => percent(low) + " to " + percent(high);
  const combined = transfer.interval ? " Combined efficacy bound " + range(transfer.interval) + "." : "";
  const explanation = !target.offered && transfer.status === "defer"
    ? "The bench estimates repair efficacy. The planner still needs evidence from this bay."
    : (assessment[transfer.status] || transfer.status);
  text("transfer-assessment", explanation + combined);
  renderComparison(target, transfer);
  list("transfer-reasons", transfer.reasons);
  const point = assumptions.operating_point;
  text("transfer-assumptions", "Sensor correction changes the reading without changing the structure. Spring repair changes stiffness and can change the physical displacement. " +
    "The replay assumes the pilot scales proportionally to full dose at " + point.load + " N, " +
    point.temperature + " °C and " + point.frequency + " Hz, with a " +
    number(assumptions.pilot.transfer_allowance * 100, 1) + " percentage-point transfer allowance. A compatible pilot cannot rule out a different full-dose response.");
  list("transfer-compatibility", transfer.compatibility.map((item) => item.model + " · " +
    (item.compatible ? "compatible" : "incompatible") + " · modeled reduction " +
    item.reduction.map((value) => number(value)).join(" to ") + " mm"));

  text("provisional-action", initial.label);
  text("verdict-caption", target.offered ? "Final · after target check" : "Current · before target check");
  text("final-action", decision.label);
  byId("final-action").closest(".decision-comparison").dataset.state = decision.action;
  text("transfer-outcome", decision.action === "defer" ? "04 / Decision deferred" : "04 / Intervention supported");
  const reasons = Object.entries(decision.reasons)
    .filter(([action]) => action === initial.decision || action === decision.action)
    .flatMap(([, entries]) => entries)
    .filter((reason) => !transfer.reasons.includes(reason));
  list("decision-reasons", [...new Set(reasons)]);
  list("decision-requests", decision.requests.filter((item) => !transfer.reasons.includes(item))
    .map((item) => "Evidence requested · " + item));
  text("decision-change", decision.action === initial.decision
    ? "The planner kept the provisional recommendation."
    : !target.offered && decision.action === "defer"
      ? "The planner deferred the provisional repair until target evidence is available."
      : "The planner’s reassessment changed the recommendation.");
  text("decision-cost", "Acquisition cost " + number(decision.acquisition_cost, 2) + " synthetic units" +
    (target.offered ? " · " + number(decision.acquisition_cost - initial.acquisition_cost, 2) + " added by the check" : ""));
  const targetReading = target.observation;
  const rows = [
    ["Bench efficacy bound", initial.bench ? range([initial.bench.low, initial.bench.high]) : "Unqualified"],
  ];
  if (targetReading) {
    rows.push(
      ["Target displacement", number(targetReading.before_mm) + " → " + number(targetReading.after_mm) + " mm",
        "± " + number(targetReading.displacement_error) + " mm per reading · " + targetReading.acquisition],
      ["Normalized target stiffness", number(targetReading.before_k) + " → " + number(targetReading.after_k),
        "± " + number(targetReading.stiffness_error, 4) + " per reading"],
    );
  }
  const reasonList = node("ul", "");
  reasonList.append(...transfer.reasons.map((reason) => node("li", reason)));
  const bay = [
    node("p", record.scenario),
    node("h3", "Bay diagnosis"),
    node("p", byId("transfer-diagnosis").textContent),
    node("h3", "Bench and target evidence"),
    bayReadings(rows),
  ];
  if (!targetReading) bay.push(node("p", byId("target-state").textContent));
  bay.push(node("h3", "Planner decision"), node("strong", decision.label), node("p", explanation + combined), reasonList);
  updateBay(bay, targetReading?.asset || assumptions.pilot.asset);
  timeline.hidden = false;
}

function renderComparison(target, transfer) {
  const container = byId("target-comparison");
  container.replaceChildren();
  if (!target.observation) return;
  const row = target.observation;
  const table = node("table", "");
  table.className = "comparison-table";
  const headings = table.createTHead().insertRow();
  for (const label of ["Target displacement", "Reading", "Bound per reading"]) {
    const heading = node("th", label);
    heading.scope = "col";
    headings.append(heading);
  }
  const body = table.createTBody();
  for (const [label, value] of [["Before pilot", row.before_mm], ["After pilot", row.after_mm]]) {
    const reading = body.insertRow();
    const heading = node("th", label);
    heading.scope = "row";
    reading.append(heading, node("td", number(value) + " mm"), node("td", "± " + number(row.displacement_error) + " mm"));
  }
  container.append(table);
  if (transfer.compatibility.length) {
    const compatible = transfer.compatibility.filter((item) => item.compatible);
    container.append(node("p", compatible.length
      ? "Compatible mechanical models · " + compatible.map((item) => item.model).join(", ")
      : "No checked mechanical model matches the target response."));
  }
}

function controls() {
  check.disabled = busy || !report || report.inputs.stage === "target" || report.inputs.scenario !== scenario.value;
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
  retryStage = stage;
  busy = true;
  controls();
  timeline.setAttribute("aria-busy", "true");
  status.dataset.error = "false";
  status.dataset.settled = "false";
  retry.hidden = true;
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
    status.dataset.settled = "true";
  } catch (error) {
    status.dataset.error = "true";
    retry.hidden = false;
    status.textContent = "Replay unavailable. " + (report
      ? "The previous result is still displayed. Retry to load the requested stage."
      : "Retry to load the selected replay.");
  } finally {
    busy = false;
    timeline.removeAttribute("aria-busy");
    controls();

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

async function loadScenarios() {
  retry.hidden = true;
  status.dataset.error = "false";
  status.textContent = "Loading replay scenarios…";
  try {
    const options = await getJSON("/api/transfer-scenarios");
    for (const [key, label] of Object.entries(options)) scenario.add(new Option(label, key));
    await run("initial");
  } catch {
    status.dataset.error = "true";
    status.textContent = "Replay scenarios unavailable. Retry to reconnect to the local planner.";
    retry.hidden = false;
  }
}

retry.addEventListener("click", () => scenario.options.length ? run(retryStage) : loadScenarios());
loadScenarios();
