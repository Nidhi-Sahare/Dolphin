const $ = (id) => document.getElementById(id);
const repair = "structural_intervention";
const sensor = "sensor_correction";
const actionNames = { [repair]: "Repair", [sensor]: "Correct sensor", defer: "Defer" };
const doseCharts = {
  [repair]: { title: "Tested repair doses", quantity: "Modeled independent displacement (mm)",
    bounds: "reference_mm", target: "reference_target_mm" },
  [sensor]: { title: "Tested sensor correction doses", quantity: "Modeled sensor discrepancy (primary minus reference, mm)",
    bounds: "discrepancy_mm", target: "absolute_discrepancy_target_mm" },
};
const stateNames = { unresolved: "Unresolved", supported: "Supported", withdrawn: "Withdrawn", no_support: "No support" };
const fixed = (n, digits = 3) => Number.isFinite(n) ? n.toFixed(digits) : "Unavailable";
const interval = (bounds) => bounds ? fixed(bounds.low) + " to " + fixed(bounds.high) + " mm" : "Unavailable";
const measurement = (value) => value ? fixed(value.mm) + " ± " + fixed(value.bound_mm) + " mm" : "Unavailable";

function node(tag, text, className) {
  const result = document.createElement(tag);
  if (text != null) result.textContent = text;
  if (className) result.className = className;
  return result;
}

function button(text, callback) {
  const result = node("button", text);
  result.type = "button";
  result.addEventListener("click", callback);
  return result;
}

function readingRows(reading) {
  return [
    ["Recorded primary", measurement(reading?.primary)],
    ["Recorded independent reference", measurement(reading?.reference)],
  ];
}

function labeledLines(rows) {
  return rows.map(([label, value]) => node("p", label + " · " + value));
}

function disclosure(label, ...contents) {
  const details = node("details");
  details.append(node("summary", label), ...contents);
  return details;
}

function upperBound(option) {
  const upper = option?.reference_mm?.high;
  return Number.isFinite(upper) ? fixed(upper) + " mm" : "Unavailable";
}

function provenance(ids, readings, events) {
  const list = node("ul");
  for (const id of new Set(ids)) {
    const reading = readings.get(id);
    const event = events.get(id);
    const text = reading
      ? id + " · " + reading.unit + " · t=" + reading.time + " · " +
        readingRows(reading).map(([label, value]) => label + " " + value).join(" · ")
      : event ? id + " · " + actionNames[event.action] + " " + fixed(event.dose, 2) + " · t=" + event.time
      : id;
    list.append(node("li", text));
  }
  return list;
}

function comparisonTable(options) {
  const table = node("table");
  const header = table.createTHead().insertRow();
  for (const label of ["Action / dose", "Modeled reference (mm)", "Modeled gap (mm)", "Qualifies"]) {
    const th = node("th", label);
    th.scope = "col";
    header.append(th);
  }
  const body = table.createTBody();
  for (const option of options) {
    const row = body.insertRow();
    for (const value of [
      actionNames[option.action] + " " + fixed(option.dose, 2),
      interval(option.reference_mm), interval(option.discrepancy_mm), option.qualifies ? "Yes" : "No",
    ]) row.insertCell().textContent = value;
  }
  return table;
}

function doseOptions(decision, action) {
  return decision.alternatives.filter((option) => option.action === action);
}

function chartTargets(decision, action) {
  const target = decision.protocol?.[doseCharts[action].target];
  if (!Number.isFinite(target)) return [];
  return action === sensor ? [-target, target] : [target];
}

function chartScale(decisions, action) {
  const values = decisions.flatMap(({ decision }) => [
    ...chartTargets(decision, action),
    ...doseOptions(decision, action).flatMap(({ [doseCharts[action].bounds]: bounds }) => [bounds?.low, bounds?.high]),
  ]).filter(Number.isFinite);
  if (!values.length) return null;
  const low = Math.floor((Math.min(...values) - .01) * 20) / 20;
  const high = Math.ceil((Math.max(...values) + .01) * 20) / 20;
  return { low, high, position: (value) => 100 * (value - low) / (high - low) + "%" };
}

function renderDoseChart(decision, scale, action) {
  const metric = doseCharts[action];
  const thresholds = chartTargets(decision, action);
  const choices = decision.protocol?.doses?.[action] ?? [];
  const options = doseOptions(decision, action);
  $("dose-title").textContent = metric.title;
  $("dose-quantity").textContent = metric.quantity;
  const chart = $("dose-chart");
  chart.replaceChildren();
  if (!choices.length) {
    chart.append(node("p", "Tested doses unavailable"));
    return;
  }
  if (scale && thresholds.length) {
    const guide = node("div", null, "target-guide");
    for (const threshold of thresholds) {
      const target = node("div", null, "target-line");
      target.style.left = scale.position(threshold);
      const label = action === sensor
        ? (threshold < 0 ? "−" : "+") + fixed(Math.abs(threshold)) + " mm"
        : "Target " + fixed(threshold) + " mm";
      const text = node("span", label);
      if (action === sensor) text.prepend(node("span", "Target ", "sr"));
      target.append(text);
      guide.append(target);
    }
    chart.append(guide);
  } else {
    chart.append(node("p", "Target unavailable", "target-unavailable"));
  }
  chart.append(node("span", "Upper bound", "upper-heading"));
  for (const dose of choices) {
    const option = options.find((candidate) => candidate.dose === dose);
    const bounds = option?.[metric.bounds];
    const row = node("div", null, "dose-row");
    row.dataset.dose = dose;
    row.dataset.qualifies = String(option?.qualifies ?? false);
    const track = node("div", null, "dose-track");
    const summary = node("div", null, "dose-reading");
    if (scale && Number.isFinite(bounds?.low) && Number.isFinite(bounds?.high)) {
      const mark = node("span", null, "dose-interval");
      mark.style.left = scale.position(bounds.low);
      mark.style.right = "calc(100% - " + scale.position(bounds.high) + ")";
      mark.setAttribute("aria-hidden", "true");
      mark.title = interval(bounds);
      track.append(mark);
      const missed = action === sensor ? "Worst-case channel discrepancy exceeds the target"
        : "Reference displacement upper bound exceeds the target";
      const status = option.qualifies ? "Qualifies" : option.reason === missed ? "Misses target" : "Does not qualify";
      const upper = node("strong", fixed(bounds.high) + " mm");
      upper.prepend(node("span", "Modeled interval " + interval(bounds) + ". Upper bound ", "sr"));
      summary.append(upper, node("span", status));
    } else {
      summary.append(node("span", "Unavailable"));
    }
    row.append(node("strong", fixed(dose, 2), "dose-label"), track, summary);
    chart.append(row);
  }
  if (scale) {
    const axis = node("div", null, "dose-axis");
    axis.setAttribute("aria-hidden", "true");
    axis.append(node("span", fixed(scale.low, 2)), node("span", fixed(scale.high, 2)));
    chart.append(axis);
  }
}

function renderGraph(graph, inspect) {
  const relationships = new Map();
  for (const edge of graph.edges) {
    const key = JSON.stringify([edge.action, edge.quantity]);
    if (!relationships.has(key)) relationships.set(key, []);
    relationships.get(key).push(edge);
  }
  const groups = [...relationships.values()].map((edges) => {
    const { action, quantity } = edges[0];
    const label = actionNames[action] ?? action;
    const group = node("div", null, "graph-relationship");
    const links = node("div", null, "graph-links");
    for (const edge of edges) {
      const text = fixed(edge.dose, 2) + " · " + (stateNames[edge.state] ?? "Unavailable");
      const control = button(null, () => inspect(edge));
      control.className = "graph-edge";
      control.dataset.state = edge.state;
      control.dataset.action = edge.action;
      control.dataset.dose = edge.dose;
      control.setAttribute("aria-label", label + " to " + quantity + ", dose " + text);
      control.setAttribute("aria-haspopup", "dialog");
      control.append(node("span", text));
      links.append(control);
    }
    group.append(node("strong", label, "graph-node"), links, node("strong", quantity, "graph-node outcome-node"));
    return group;
  });
  $("causal-graph").replaceChildren(...(groups.length ? groups : [node("p", "Recorded links unavailable")]));
}

function decisionLabel(decision) {
  const choice = decision?.selection;
  if (choice?.qualifies && doseCharts[choice.action]) {
    return decision.outcome + " · dose " + fixed(choice.dose, 2);
  }
  return decision?.outcome ?? "No recommendation recorded";
}

function batchLabel(record, index) {
  const events = record.inputs.interventions;
  return events.length ? events.map(({ action, dose }) => actionNames[action] + " · " + fixed(dose, 2)).join(", ")
    : index === 0 ? "Initial evidence" : "New readings";
}

function renderBatch(record, prior, index) {
  const before = decisionLabel(prior?.decision);
  const after = decisionLabel(record.decision);
  const revisions = record.revisions.map(({ action, dose, from_state, state }) =>
    actionNames[action] + " " + fixed(dose, 2) + " link · " + stateNames[from_state] + " → " + stateNames[state]);
  $("batch-summary").replaceChildren(
    node("strong", "Batch " + (index + 1) + " · " + batchLabel(record, index)),
    node("span", revisions.join("; ") || "No link updated"),
    node("span", !prior ? "Initial recommendation · " + after : before === after
      ? "Recommendation unchanged · " + after : "Recommendation changed · " + before + " → " + after),
  );
}

function trialSvg(tag, attributes, label) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  if (label) element.textContent = label;
  return element;
}

function trialPlot(event, readings) {
  const discrepancy = event.action === sensor;
  const quantity = discrepancy ? "Primary minus reference (mm)" : "Independent displacement (mm)";
  const value = (id) => {
    const reading = readings.get(id);
    if (!Number.isFinite(reading?.reference?.mm)) return null;
    return discrepancy
      ? Number.isFinite(reading?.primary?.mm) ? reading.primary.mm - reading.reference.mm : null
      : reading.reference.mm;
  };
  const observed = [
    [value(event.target_before), value(event.target_after)],
    [value(event.sham_before), value(event.sham_after)],
  ];
  const container = node("div");
  container.append(node("p", quantity + " · Recorded readings", "axis-title"));
  if (!observed.flat().every(Number.isFinite)) {
    container.append(node("p", "Matched readings unavailable."));
    return container;
  }
  const values = observed.flat();
  const low = Math.floor((Math.min(...values) - .005) * 100) / 100;
  const high = Math.ceil((Math.max(...values) + .005) * 100) / 100;
  const y = (mm) => 10 + 66 * (high - mm) / (high - low);
  const plot = trialSvg("svg", { viewBox: "0 0 320 99", class: "trial-chart", "aria-hidden": "true" });
  plot.append(
    trialSvg("path", { d: "M55 10v66h235", class: "trial-axis" }),
    trialSvg("text", { x: 0, y: 16 }, fixed(high)),
    trialSvg("text", { x: 0, y: 80 }, fixed(low)),
    trialSvg("text", { x: 76, y: 95, "text-anchor": "middle" }, "Before"),
    trialSvg("text", { x: 266, y: 95, "text-anchor": "middle" }, "After"),
  );
  for (const [index, [before, after]] of observed.entries()) {
    const style = index ? "trial-sham" : "trial-intervention";
    plot.append(trialSvg("line", { x1: 76, x2: 266, y1: y(before), y2: y(after), class: style, "stroke-width": 2 }));
    for (const [x, mm] of [[76, before], [266, after]]) {
      plot.append(index ? trialSvg("rect", { x: x - 5, y: y(mm) - 5, width: 10, height: 10, class: style })
        : trialSvg("circle", { cx: x, cy: y(mm), r: 3, class: style }));
    }
  }
  const valuesKey = node("div", null, "trial-values");
  observed.forEach(([before, after], index) => valuesKey.append(node("p",
    (index ? "□ Sham" : "● Intervention") + " · " + fixed(before) + " → " + fixed(after) + " mm")));
  container.append(plot, valuesKey);
  return container;
}

let bridge;

function mountCase(records, caseId, caseLabel, run = null) {
  const decisions = records.filter((record) => record.decision);
  if (!decisions.length) throw new Error("No saved decisions are available in this history.");

  const readings = new Map(records.flatMap((record) => record.inputs.readings.map((row) => [row.id, row])));
  const events = new Map(records.flatMap((record) => record.inputs.interventions.map((row) => [row.id, row])));
  const first = decisions[0];
  const latest = decisions.at(-1);
  const matched = decisions.find(({ decision }) => decision.selection?.qualifies && doseCharts[decision.selection.action]);
  const replayStops = run ? decisions.map((record, index) => [record, batchLabel(record, index)]) : [
    [first, "Initial evidence"],
    [matched, "Matched trials"],
    [latest, "Later evidence"],
  ].filter(([record], index, stops) => record && stops.findIndex(([item]) => item === record) === index);
  const stopLabels = new Map(replayStops);
  const caseAction = matched?.decision.selection.action ?? (caseId === "sensor" ? sensor : repair);
  const scales = new Map();
  const receipt = $("receipt");
  let selected, openRecheck;

  function currentRecheck() {
    return records.flatMap((record) => (record.rechecks ?? [])
      .filter((check) => check.original_batch === selected.batch_id)
      .map((check) => ({ check, later: record.decision }))).at(-1);
  }

  function select(record) {
    selected = record;
    const { decision, graph } = record;
    const historical = record !== latest;
    $("decision-context").textContent = historical
      ? "Recorded decision · Latest decision: " + latest.decision.outcome : "Latest decision";
    const intervention = decision.selection?.qualifies && doseCharts[decision.selection.action] ? decision.selection : null;
    $("outcome").textContent = decisionLabel(decision);
    const doseName = intervention?.action === repair ? "repair" : "sensor correction";
    $("reason").textContent = intervention ? "This was the smallest tested " + doseName + " dose that met both modeled targets." : decision.reason;
    const index = replayStops.findIndex(([item]) => item === selected);
    $("advance").disabled = run ? run.records.length === run.total : index === replayStops.length - 1;
    $("advance").textContent = $("advance").disabled ? "Latest evidence reached"
      : run ? "Apply next evidence batch" : "Advance evidence →";
    for (const [i, stop] of [...$("stops").children].entries()) {
      if (i === index) stop.setAttribute("aria-current", "step");
      else stop.removeAttribute("aria-current");
    }
    const action = intervention?.action ?? caseAction;
    if (!scales.has(action)) scales.set(action, chartScale(decisions, action));
    renderDoseChart(decision, scales.get(action), action);
    renderGraph(graph, inspectEdge);
    const observed = record.revisions.at(-1);
    const overlay = $("bridge-snapshot");
    overlay.dataset.state = observed?.state ?? "unresolved";
    overlay.dataset.action = observed?.action ?? "";
    overlay.textContent = observed
      ? actionNames[observed.action] + " " + fixed(observed.dose, 2) + " · " + stateNames[observed.state]
      : "Study bay · Initial evidence";
    showBay();
    if (run) {
      renderBatch(record, decisions[index - 1], index);
      $("trial-plot").replaceChildren(...(record.inputs.interventions.length
        ? record.inputs.interventions.map((event) => trialPlot(event, readings))
        : [node("p", "No matched trial in this batch.", "axis-title")]));
    }
  }

  function inspectEdge(edge) {
    const detail = [
      node("p", stopLabels.get(selected) + " · " + stateNames[edge.state], "eyebrow"),
      node("h3", (actionNames[edge.action] ?? edge.action) + " → " + edge.quantity),
      node("p", "Tested dose · " + fixed(edge.dose, 2)),
      node("p", edge.reason),
      node("p", "Recorded matched effect · " + interval(edge.bounds)),
    ];
    if (edge.evidence.length) detail.push(provenance(edge.evidence, readings, events));
    $("link-detail").replaceChildren(...detail);
    $("link-evidence").showModal();
  }

  function showBay() {
    const id = selected.decision.target_reading;
    const rows = readingRows(readings.get(id));
    const heading = node("p", "Planning reading " + id);
    const note = node("p", "Synthetic case measurements. Sensor positions are unavailable.");
    if (bridge) bridge.updateBay([heading, bridge.bayReadings(rows), note], "Study bay");
    else document.querySelector("[data-inspector-content]").replaceChildren(heading, ...labeledLines(rows), note);
  }

  function targetCheckDetails(record) {
    if (!record.target_checks?.length) return [];
    const decision = record.decision;
    const original = decision.selection;
    const originalTarget = decision.protocol.reference_target_mm;
    const margin = originalTarget - original.reference_mm.high;
    const table = node("table", null, "target-check-table");
    const head = document.createElement("thead");
    const body = document.createElement("tbody");
    const headings = document.createElement("tr");
    for (const label of ["Target (mm)", "Saved dose bound", "Planner result"]) {
      const heading = node("th", label);
      heading.scope = "col";
      headings.append(heading);
    }
    head.append(headings);
    for (const check of record.target_checks) {
      const result = check.selection?.action && check.selection.action !== "defer"
        ? check.outcome + " · dose " + fixed(check.selection.dose, 2) : check.outcome;
      const row = document.createElement("tr");
      const target = node("th", fixed(check.reference_target_mm));
      target.scope = "row";
      const bound = node("td");
      bound.append(node("strong", upperBound(check.checked_option)),
        node("span", check.checked_option.qualifies ? "Qualifies" : "Misses target"));
      row.append(target, bound, node("td", result));
      body.append(row);
    }
    table.append(head, body);
    return [disclosure("What would change this decision?",
      node("p", "The modeled upper bound of " + upperBound(original) + " was " +
        fixed(margin) + " mm below the recorded " + fixed(originalTarget) + " mm target."),
      node("p", "These hypothetical checks keep the original evidence and both modeled bounds fixed. Only the displacement target changes."),
      table)];
  }

  function showReceipt() {
    openRecheck = null;
    const { decision } = selected;
    const { protocol, selection } = decision;
    const historical = selected !== latest;
    const active = selection && selection.action !== "defer";
    const available = currentRecheck();
    const superseded = historical && active && available && !available.check.checked_option.qualifies;
    const original = $("original-receipt");
    original.replaceChildren(
      node("p", (historical ? "Recorded decision" : "Latest decision") + " · " + stopLabels.get(selected), "eyebrow"),
      node("h2", decision.outcome + (active ? " · dose " + fixed(selection.dose, 2) : "")),
      node("p", caseLabel),
      ...(superseded ? [node("p", "Recommended at the time · Superseded by later evidence")] : []),
      ...(active ? labeledLines([["Modeled reference upper bound", upperBound(selection)]]) : []),
      ...(selection?.action === sensor ? labeledLines([["Modeled sensor discrepancy", interval(selection.discrepancy_mm)]]) : []),
      ...targetCheckDetails(selected),
      node("h3", "Recorded reason"), node("p", decision.reason),
      disclosure("Modeled results at tested doses", comparisonTable(decision.alternatives)),
      disclosure("Evidence references and readings",
        ...labeledLines([
          ["Evidence batch", selected.batch_id],
          ["Planning reading", decision.target_reading + " · t=" + decision.target_time],
          ...readingRows(readings.get(decision.target_reading)),
        ]),
        provenance([decision.target_reading, ...decision.alternatives.flatMap((option) => option.evidence)], readings, events)),
      disclosure("Operating conditions and decision rules",
        node("p", protocol?.scope ?? "Unavailable"),
        node("h3", "Uncertainty rule"), node("p", protocol?.uncertainty_rule ?? "Unavailable"),
        node("h3", "Comparison rule"), node("p", protocol?.comparison_rule ?? "Unavailable"),
        node("h3", "When a dose stops qualifying"),
        node("p", active
          ? "Dose " + fixed(selection.dose, 2) + " can stop qualifying if the modeled reference upper bound exceeds " +
            fixed(protocol.reference_target_mm) + " mm, either discrepancy extreme exceeds " +
            fixed(protocol.absolute_discrepancy_target_mm) + " mm in magnitude, or later matched evidence withdraws support for the link."
          : "The planner needs a supported tested dose whose worst-case bounds meet both targets to recommend that intervention.")),
      ...(historical && active && !available ? [node("p", "A same-dose recheck was not recorded for this decision.")] : []),
    );
    $("recheck").hidden = true;
    $("recheck-conclusion").hidden = true;
    $("recheck-open").hidden = !available;
    receipt.showModal();
    receipt.scrollTop = 0;
  }

  function showRecheck() {
    const entry = currentRecheck();
    if (!entry) return;
    const { check, later } = entry;
    openRecheck = entry;
    const option = check.checked_option;
    const protocol = check.protocol;
    const content = $("recheck");
    const conclusion = $("recheck-conclusion");
    const earlier = "Dose " + fixed(option.dose, 2) + (check.original_option.qualifies ? " qualified earlier." : " did not qualify earlier.");
    const support = option.edge_state === "withdrawn" ? "Later evidence withdrew support for the link." :
      option.qualifies ? "The dose still qualifies against both modeled targets." : "The dose no longer qualifies against both modeled targets.";
    const bound = !option.reference_mm && check.original_option.reference_mm
      ? "The modeled upper bound became unavailable." : "Later modeled upper bound: " + upperBound(option) + ".";
    const heading = node("h3", "Later recheck");
    heading.tabIndex = -1;
    const recommendation = node("div", null, "later-recommendation");
    recommendation.append(node("strong", "Later planner recommendation"),
      node("p", later ? later.outcome + " · " + later.reason : "Unavailable"));
    conclusion.replaceChildren(heading, node("p", [earlier, support, bound].join(" ")), recommendation);
    conclusion.hidden = false;
    content.replaceChildren(
      node("p", "Fixed-dose recheck", "eyebrow"),
      node("h2", actionNames[option.action] + " · dose " + fixed(option.dose, 2)),
      ...labeledLines([["Modeled reference upper bound", upperBound(option)]]),
      disclosure("Evidence behind the recheck",
        node("p", option.reason),
        ...labeledLines([
          ["Evidence batch that revised the link", check.later_batch],
          ["Recorded later matched effect", interval(option.effect_mm)],
        ]),
        ...check.revisions.map((revision) => node("p",
          stateNames[revision.from_state] + " → " + stateNames[revision.state])),
        provenance(check.revisions.flatMap((revision) => revision.evidence), readings, events)),
      disclosure("Fixed conditions and rules",
        ...labeledLines([
          ["Fixed planning reading", check.target_reading + " · t=" + check.target_time],
          ["Fixed reference target", "≤ " + fixed(protocol.reference_target_mm) + " mm"],
          ["Fixed absolute discrepancy target", "≤ " + fixed(protocol.absolute_discrepancy_target_mm) + " mm"],
        ]),
        node("p", protocol.scope), node("p", protocol.uncertainty_rule)),
    );
    content.hidden = false;
    $("recheck-open").hidden = true;
    receipt.scrollTop = 0;
    heading.focus({ preventScroll: true });
  }

  function exportReceipt() {
    const ids = new Set([selected.decision.target_reading,
      ...selected.decision.alternatives.flatMap((option) => option.evidence),
      ...(openRecheck?.check.revisions.flatMap((revision) => revision.evidence) ?? [])]);
    const blob = new Blob([JSON.stringify({
      title: "Dolphin · Decision receipt",
      investigation: caseId,
      original: selected,
      recorded_recheck: openRecheck?.check ?? null,
      later_planner_decision: openRecheck?.later ?? null,
      evidence_readings: [...readings.values()].filter((row) => ids.has(row.id)),
      evidence_interventions: [...events.values()].filter((row) => ids.has(row.id)),
    }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = node("a");
    link.href = url;
    link.download = "dolphin-decision-receipt-" + caseId + "-" + selected.batch_id + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $("trial-panel").hidden = $("batch-summary").hidden = !run;
  $("restart-run").hidden = !run;
  $("stops").setAttribute("aria-label", run ? "Computed decisions" : "Replay stops");
  $("stops").replaceChildren(...replayStops.map(([record, label], index) => {
    const stop = button(run ? "Batch " + (index + 1) + " · " + label : label, () => select(record));
    if (run) stop.append(node("small", decisionLabel(record.decision)));
    return stop;
  }));
  $("advance").onclick = (event) => {
    if (run) {
      if (event.detail <= 1) advanceRun(caseId, caseLabel, run);
      return;
    }
    const next = replayStops[replayStops.findIndex(([record]) => record === selected) + 1];
    if (next) select(next[0]);
  };
  $("receipt-open").onclick = showReceipt;
  $("recheck-open").onclick = showRecheck;
  $("receipt-export").onclick = exportReceipt;
  $("inspect-bay").onclick = () => {
    if (bridge) bridge.focusStudyBay();
    else {
      const inspector = document.querySelector(".inspector");
      inspector.hidden = false;
      $("component-title").textContent = "Study bay";
      showBay();
      inspector.querySelector("[data-close]").onclick = () => { inspector.hidden = true; };
    }
  };
  select(run ? latest : first);
  return showBay;
}

const picker = $("investigation");
const mode = $("evidence-mode");
const runs = new Map();
let rendererReady = false;
let busy = false;

function setBusy(value) {
  busy = value;
  picker.disabled = mode.disabled = $("restart-run").disabled = value;
}

async function applyBatch(caseId, run) {
  const batch = run.records.length;
  const response = await fetch("/api/investigate/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ case: caseId, run: run.id, batch }),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? "This batch could not be applied.");
  if (result.batch !== batch) throw new Error("Unexpected evidence batch.");
  run.records.push(result.record);
  run.total = result.total;
}

async function advanceRun(caseId, caseLabel, run) {
  if (busy || run.records.length === run.total) return;
  setBusy(true);
  $("advance").disabled = $("receipt-open").disabled = true;
  $("run-error").hidden = true;
  try {
    await applyBatch(caseId, run);
    mountCase(run.records, caseId, caseLabel, run);
  } catch (error) {
    $("run-error").textContent = error.message + " Apply the batch again to retry, or restart the run.";
    $("run-error").hidden = false;
    $("advance").disabled = false;
  } finally {
    $("receipt-open").disabled = false;
    setBusy(false);
  }
}

async function loadCase(restart = false) {
  if (busy) return;
  const caseId = picker.value;
  const label = picker.selectedOptions[0].textContent;
  setBusy(true);
  $("workspace").hidden = true;
  $("workspace").inert = true;
  $("load-status").textContent = "Opening investigation…";
  $("load-status").hidden = false;
  $("run-error").hidden = true;
  for (const dialog of [$("receipt"), $("link-evidence")]) dialog.close();
  for (const id of ["original-receipt", "recheck", "recheck-conclusion", "link-detail", "causal-graph"]) {
    $(id).replaceChildren();
  }
  bridge?.clearSelection();
  bridge?.updateBay([], "Study bay");
  document.querySelector(".inspector").hidden = true;
  document.querySelector("[data-inspector-content]").replaceChildren();
  try {
    let updateBay;
    if (mode.value === "run") {
      if (restart || !runs.has(caseId)) runs.set(caseId, { id: crypto.randomUUID(), records: [], total: null });
      const run = runs.get(caseId);
      if (!run.records.length) await applyBatch(caseId, run);
      updateBay = mountCase(run.records, caseId, label, run);
    } else {
      const response = await fetch("/api/investigate/replay?case=" + encodeURIComponent(caseId));
      if (!response.ok) throw new Error("Replay history is unavailable.");
      updateBay = mountCase(await response.json(), caseId, label);
    }
    $("workspace").hidden = false;
    if (!rendererReady) {
      try {
        bridge = await import("/bridge-scene.js");
        updateBay();
      } catch {
        document.querySelector(".drawing-fallback").hidden = false;
      }
      rendererReady = true;
    }
    $("workspace").inert = false;
    $("load-status").hidden = true;
  } catch (error) {
    $("load-status").textContent = error.message;
  } finally {
    setBusy(false);
  }
}

if (new URLSearchParams(location.search).get("mode") === "replay") mode.value = "replay";
picker.addEventListener("change", () => loadCase());
mode.addEventListener("change", () => loadCase());
$("restart-run").addEventListener("click", () => loadCase(true));
loadCase();
