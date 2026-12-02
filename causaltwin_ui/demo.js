"use strict";

const byId = (id) => document.getElementById(id);
const fmt = (value, digits = 3) => Number(value).toFixed(digits);
const percent = (p) => fmt(100 * p, 1) + "%";

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function list(items) {
  const parent = element("ul");
  items.forEach((item) => parent.append(element("li", item)));
  return parent;
}

function table(headers, rows) {
  const result = element("table");
  const head = result.createTHead().insertRow();
  headers.forEach((label) => {
    const header = element("th", label);
    header.scope = "col";
    head.append(header);
  });
  const body = result.createTBody();
  rows.forEach((values) => {
    const row = body.insertRow();
    values.forEach((value) => row.append(element("td", value)));
  });
  return result;
}

const settingsLabels = {
  sensor_cost: "Sensor correction cost", repair_cost: "Structural intervention cost", review_cost: "Review cost",
  structural_weight: "Loss per mm above target", sensor_weight: "Loss per unit of gain bias",
  displacement_target_mm: "Clean displacement target (mm)", displacement_limit_mm: "Displacement limit (mm)",
  max_violation_probability: "Maximum limit violation probability",
  max_worsening_probability: "Maximum worsening probability",
  minimum_repair_gain_mm: "Minimum clean displacement reduction (mm)",
  minimum_sensor_fault_probability: "Minimum sensor fault probability",
  minimum_loss_improvement: "Minimum expected advantage over defer",
  plausible_model_probability: "Plausible model probability cutoff",
  maximum_standardized_residual: "Maximum standardized residual", noise_scale: "Assumed noise multiplier"
};

let current;
let step = 0;
let hidden = new Set();
let pending = 0;

function renderEvidence(report) {
  byId("evidence").replaceChildren(...report.evidence.map((entry) => {
    const label = element("label", undefined, "measure");
    const check = element("input");
    check.type = "checkbox";
    check.checked = entry.status === "accepted";
    check.disabled = !check.checked && !hidden.has(entry.signal);
    check.addEventListener("change", () => {
      if (check.checked) hidden.delete(entry.signal);
      else hidden.add(entry.signal);
      recalculate();
    });
    const details = element("span", entry.name);
    details.append(element("small", entry.id + " · " + entry.source + " · " + entry.status));
    const reading = entry.value === null ? "—" : fmt(entry.value) + " " + entry.unit;
    label.append(check, details, element("strong", reading));
    return label;
  }));
}

function renderExplanations(report) {
  const content = report.explanations.map((entry, i) => {
    const row = element("div", undefined, "probability");
    const label = element("label", entry.label);
    const progress = element("progress");
    progress.id = "probability-" + i;
    progress.max = 1;
    progress.value = entry.posterior;
    label.htmlFor = progress.id;
    row.append(label, progress, element("span", percent(entry.posterior)));
    return row;
  });
  const sensor = report.explanations.filter((item) => item.gain !== 1);
  content.push(element("p", "Sensor gain fault probability " + percent(sensor.reduce((p, x) => p + x.posterior, 0)),
    "muted"));
  byId("explanations").replaceChildren(...content);
}

function predictionRows(predictions) {
  const names = {clean_displacement_mm: "Clean displacement (mm)", clean_frequency_hz: "Clean frequency (Hz)",
    frequency_readout_hz: "Sensor readout (Hz)", gain: "Sensor gain (ratio)"};
  return Object.entries(predictions).map(([key, value]) => [
    names[key], fmt(value.baseline.mean), fmt(value.counterfactual.mean),
    fmt(value.delta.mean), fmt(value.relative_percent.mean, 1) + "%",
    value.delta.interval90.map((end) => fmt(end)).join(" to ")
  ]);
}

function renderAlternatives(report) {
  const headings = ["Output", "Before", "After", "Δ", "Δ %", "90% Δ range"];
  byId("conditions").textContent = "At " + report.setup.load + " N, 3 Hz and " +
    report.setup.temperature + " °C. Ranges describe uncertainty across the declared models and fault states.";
  byId("alternatives").replaceChildren(...Object.entries(report.alternatives).map(([id, option]) => {
    const card = element("article", undefined, id === report.decision ? "action selected" : "action");
    card.append(element("h3", option.label),
      element("p", "Cost " + fmt(option.cost, 2) + " · Expected loss " + fmt(option.expected_loss, 2)),
      table(headings, predictionRows(option.predictions)));
    if (option.rejection_reasons.length) card.append(list(option.rejection_reasons));
    else card.append(element("p", id === "defer" ? "Leaves the bridge and sensor unchanged." : "Passes modeled decision constraints."));
    const details = element("details");
    details.append(element("summary", "Compare by model"));
    option.models.forEach((model) => {
      details.append(element("p", model.model + " · Weight " + percent(model.posterior_weight) +
        " · Limit violation " + percent(model.violation_probability) +
        " · Expected loss " + fmt(model.expected_loss, 2)),
      table(headings, predictionRows(model.predictions)));
    });
    card.append(details);
    return card;
  }));
}

function renderStep() {
  const report = current.replay;
  const count = report.trace.length;
  const panel = byId("step");
  const caption = step === count ? "Decision" : "After evidence " + report.trace[step].evidence_id;
  byId("step-number").textContent = (step + 1) + " of " + (count + 1) + " · " + caption;
  byId("previous").disabled = step === 0;
  byId("next").disabled = step >= count;
  if (step < count) {
    const update = report.trace[step];
    panel.replaceChildren(table(["Model / joint posterior", ...report.explanation_order],
      report.models.map((m, i) => [m.name, ...update.joint_posterior[i].map(percent)])));
    return;
  }
  panel.replaceChildren(table(["Model", "Preferred action"], Object.entries(report.model_preferences)
    .map(([name, action]) => [name, report.alternatives[action].label])));
}

function render() {
  const r = current.replay;
  const chosen = r.alternatives[r.decision];
  byId("decision").textContent = chosen.label;
  byId("expected").textContent = fmt(chosen.expected_loss, 2);
  if (!r.predictive_fit.passed) byId("reason").textContent = "The available evidence does not support action under the current models.";
  else if (r.model_disagreement) byId("reason").textContent = "Plausible models favor different actions. See which constraints each action passes.";
  else if (r.decision === "defer") byId("reason").textContent = "No intervention passes the evidence and expected-benefit checks.";
  else byId("reason").textContent = "Lowest expected loss among eligible choices given accepted evidence " +
      r.accepted_evidence_ids.join(", ") + ".";
  byId("requested").replaceChildren(...r.requested_evidence.map((name) => element("li", "Request " + name)));
  byId("settings-content").replaceChildren(
    table(["Model", "Stiffness multiplier", "Mass multiplier", "Repair efficacy"],
      r.models.map((m) => [m.name, m.stiffness, m.mass, percent(m.repair_efficacy)])),
    table(["Setting", "Value"], Object.entries(r.settings).map(([name, value]) => [settingsLabels[name], value])));
  renderEvidence(r);
  renderExplanations(r);
  renderAlternatives(r);
  step = r.trace.length;
  renderStep();
  byId("results").hidden = false;
}

async function recalculate() {
  const token = ++pending;
  byId("status").textContent = "Calculating…";
  byId("results").hidden = true;
  try {
    const response = await fetch("/api/decision", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({scenario: byId("scenario").value, hidden: Array.from(hidden),
        efficacy: Number(byId("efficacy").value) / 100, stiffness: Number(byId("stiffness").value),
        limit: Number(byId("limit").value)})
    });
    const content = await response.json();
    if (token !== pending) return;
    if (!response.ok) throw new Error(content.error);
    current = content;
    render();
    byId("status").textContent = "";
  } catch (error) {
    if (token === pending) byId("status").textContent = "Calculation unavailable. " + error.message;
  }
}

byId("controls").addEventListener("submit", (event) => { event.preventDefault(); recalculate(); });
byId("scenario").addEventListener("change", () => { hidden.clear(); recalculate(); });
byId("previous").addEventListener("click", () => { step--; renderStep(); });
byId("next").addEventListener("click", () => { step++; renderStep(); });
byId("download").addEventListener("click", () => {
  const link = element("a");
  link.download = "swarmmind-decision.json";
  link.href = URL.createObjectURL(new Blob([JSON.stringify(current, null, 2)], {type: "application/json"}));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
});

fetch("/api/scenarios").then((response) => {
  if (!response.ok) throw new Error("Could not load scenarios");
  return response.json();
}).then((items) => {
  Object.entries(items).forEach(([key, title]) => {
    const option = element("option", title);
    option.value = key;
    byId("scenario").append(option);
  });
  recalculate();
}).catch((error) => {
  byId("status").textContent = error.message;
});
