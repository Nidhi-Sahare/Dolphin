const $ = (id) => document.getElementById(id);
const repair = "structural_intervention";
const actionNames = { [repair]: "Repair", sensor_correction: "Correct sensor", defer: "Defer" };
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

async function start() {
  const response = await fetch("/api/ai01/replay");
  if (!response.ok) throw new Error("Replay history is unavailable.");
  const records = await response.json();
  const decisions = records.filter((record) => record.decision);
  if (!decisions.length) throw new Error("No saved decisions are available in this history.");

  const readings = new Map(records.flatMap((record) => record.inputs.readings.map((row) => [row.id, row])));
  const events = new Map(records.flatMap((record) => record.inputs.interventions.map((row) => [row.id, row])));
  const first = decisions[0];
  const latest = decisions.at(-1);
  const repairRecord = decisions.find(({ decision }) => decision.selection?.action === repair);
  const replayStops = [
    [first, "Initial evidence"],
    [repairRecord, "Matched intervention evidence"],
    [latest, "Latest evidence"],
  ].filter(([record], index, stops) => record && stops.findIndex(([item]) => item === record) === index);
  const linkDose = repairRecord?.decision.selection.dose ??
    latest.graph.edges.filter((edge) => edge.action === repair).at(-1)?.dose;
  const receipt = $("receipt");
  let selected, dose, openRecheck;
  let bridge;

  function currentRecheck() {
    return records.flatMap((record) => (record.rechecks ?? [])
      .filter((check) => check.original_batch === selected.batch_id)
      .map((check) => ({ check, later: record.decision }))).at(-1);
  }

  function select(record) {
    selected = record;
    const { decision, graph } = record;
    const historical = record !== latest;
    $("decision-context").textContent = "Graph v" + graph.version + " · " +
      (historical ? "Historical decision · Latest: " + latest.decision.outcome : "Latest decision");
    $("outcome").textContent = decision.outcome;
    $("reason").textContent = decision.reason;
    const index = replayStops.findIndex(([item]) => item === selected);
    $("advance").disabled = index === replayStops.length - 1;
    $("advance").textContent = $("advance").disabled ? "Latest evidence reached" : "Advance evidence →";
    for (const [i, stop] of [...$("stops").children].entries()) {
      if (i === index) stop.setAttribute("aria-current", "step");
      else stop.removeAttribute("aria-current");
    }
    const threshold = fixed(decision.protocol?.reference_target_mm);
    $("target").textContent = "Modeled independent displacement target ≤ " + threshold + " mm.";
    const tested = decision.alternatives.filter((option) => option.action === repair);
    const choices = decision.protocol?.doses?.[repair] ?? [];
    dose = decision.selection?.action === repair ? decision.selection.dose : linkDose ?? choices[0];
    $("doses").replaceChildren(...choices.map((value) => {
      const candidate = button(fixed(value, 2), () => {
        dose = value;
        showDose(tested);
      });
      candidate.dataset.dose = value;
      return candidate;
    }));
    showDose(tested);
    showLink(graph);
    showBay();
  }

  function showDose(tested) {
    const option = tested.find((row) => row.dose === dose);
    for (const control of $("doses").children) {
      control.setAttribute("aria-pressed", String(Number(control.dataset.dose) === dose));
    }
    $("dose-summary").replaceChildren(
      node("p", "Modeled independent displacement", "eyebrow"),
      node("p", interval(option?.reference_mm), "measure"),
      node("p", "Upper bound · " + (option?.reference_mm ? fixed(option.reference_mm.high) + " mm" : "Unavailable"), "measure"),
      node("p", option ? (option.qualifies ? "Qualifies. " : "Does not qualify. ") + option.reason : "Dose result unavailable."),
    );
  }

  function showLink(graph) {
    const edge = graph.edges.find((candidate) => candidate.action === repair && candidate.dose === linkDose);
    $("link").dataset.state = edge?.state ?? "";
    $("link-state").textContent = (stateNames[edge?.state] ?? "Unavailable") +
      (edge ? " · dose " + fixed(edge.dose, 2) : "");
    const content = $("link-detail");
    const detail = [
      node("p", edge?.reason ?? "No link recorded for this dose."),
      node("p", "Outcome quantity · " + (edge?.quantity ?? "Unavailable")),
      node("p", "Recorded matched effect · " + interval(edge?.bounds)),
    ];
    if (edge?.evidence?.length) detail.push(provenance(edge.evidence, readings, events));
    content.replaceChildren(...detail);
  }

  function showBay() {
    const id = selected.decision.target_reading;
    const rows = readingRows(readings.get(id));
    const heading = node("p", "Planning reading " + id);
    const note = node("p", "Synthetic case measurements. Sensor positions are unavailable.");
    if (bridge) bridge.updateBay([heading, bridge.bayReadings(rows), note], "Study bay");
    else document.querySelector("[data-inspector-content]").replaceChildren(heading, ...labeledLines(rows), note);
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
      node("p", historical ? "Original receipt · Historical" : "Original receipt · Latest", "eyebrow"),
      node("h2", decision.outcome + (active ? " · dose " + fixed(selection.dose, 2) : "")),
      ...(superseded ? [node("p", "Recommended at the time · Superseded by later evidence")] : []),
      ...labeledLines([
        ["Graph", "v" + decision.graph_version],
        ["Evidence batch", selected.batch_id],
        ["Planning reading", decision.target_reading + " · t=" + decision.target_time],
        ...readingRows(readings.get(decision.target_reading)),
      ]),
      node("h3", "Recorded reason"), node("p", decision.reason),
      node("h3", "Modeled results at tested doses"), comparisonTable(decision.alternatives),
      node("h3", "Uncertainty rule"), node("p", protocol?.uncertainty_rule ?? "Unavailable"),
      node("h3", "What could change this decision?"),
      node("p", active
        ? "Dose " + fixed(selection.dose, 2) + " can stop qualifying if the modeled reference upper bound exceeds " +
          fixed(protocol.reference_target_mm) + " mm, either discrepancy extreme exceeds " +
          fixed(protocol.absolute_discrepancy_target_mm) + " mm in magnitude, or later matched evidence withdraws support for the link."
        : "The planner needs a supported tested dose whose worst-case bounds meet both targets to recommend that intervention."),
      node("h3", "Evidence references"),
      provenance([decision.target_reading, ...decision.alternatives.flatMap((option) => option.evidence)], readings, events),
      ...(historical && active && !available ? [node("p", "A same-dose recheck was not recorded for this decision.")] : []),
    );
    $("recheck").hidden = true;
    $("recheck-open").hidden = !available;
    receipt.showModal();
  }

  function showRecheck() {
    const entry = currentRecheck();
    if (!entry) return;
    const { check, later } = entry;
    openRecheck = entry;
    const option = check.checked_option;
    const protocol = check.protocol;
    const content = $("recheck");
    const details = node("details");
    details.append(
      node("summary", "Matched intervention and readings"),
      provenance(check.revisions.flatMap((revision) => revision.evidence), readings, events),
    );
    content.replaceChildren(
      node("p", "Recorded recheck · Later evidence", "eyebrow"),
      node("h2", actionNames[option.action] + " · dose " + fixed(option.dose, 2)),
      node("p", option.qualifies ? "Same dose still qualifies" : "Same dose no longer qualifies"),
      ...labeledLines([
        ["Graph", "v" + check.original_graph_version + " → v" + check.later_graph_version],
        ["Evidence batch that revised the link", check.later_batch + " · " +
          check.revisions.map((revision) => revision.evidence[0]).filter(Boolean).join(", ")],
        ["Fixed planning reading", check.target_reading + " · t=" + check.target_time],
        ["Fixed reference target", "≤ " + fixed(protocol.reference_target_mm) + " mm"],
        ["Fixed absolute discrepancy target", "≤ " + fixed(protocol.absolute_discrepancy_target_mm) + " mm"],
        ["Modeled independent displacement", interval(option.reference_mm)],
        ["Recorded later matched effect", interval(option.effect_mm)],
      ]),
      node("h3", "Recorded reason for this dose"), node("p", option.reason),
      node("h3", "Evidence that revised the link"),
      ...check.revisions.map((revision) => node("p",
        stateNames[revision.from_state] + " → " + stateNames[revision.state])),
      details,
      node("h3", "Later planner recommendation"),
      node("p", later ? later.outcome + " · " + later.reason : "Unavailable"),
      node("h3", "Fixed rules and operating point"),
      node("p", protocol.scope), node("p", protocol.uncertainty_rule),
    );
    content.hidden = false;
    content.querySelector("h2").tabIndex = -1;
    content.querySelector("h2").focus({ preventScroll: true });
  }

  function exportReceipt() {
    const ids = new Set([selected.decision.target_reading,
      ...selected.decision.alternatives.flatMap((option) => option.evidence),
      ...(openRecheck?.check.revisions.flatMap((revision) => revision.evidence) ?? [])]);
    const blob = new Blob([JSON.stringify({
      original: selected,
      recorded_recheck: openRecheck?.check ?? null,
      later_planner_decision: openRecheck?.later ?? null,
      evidence_readings: [...readings.values()].filter((row) => ids.has(row.id)),
      evidence_interventions: [...events.values()].filter((row) => ids.has(row.id)),
    }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = node("a");
    link.href = url;
    link.download = "swarmmind-receipt-" + selected.batch_id + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $("stops").replaceChildren(...replayStops.map(([record, label]) => {
    const stop = button(label, () => select(record));
    stop.prepend(node("span", "v" + record.graph.version + " "));
    return stop;
  }));
  $("advance").addEventListener("click", () => {
    const next = replayStops[replayStops.findIndex(([record]) => record === selected) + 1];
    if (next) select(next[0]);
  });
  $("link").addEventListener("click", () => {
    $("link-evidence").open = true;
    $("link-evidence").querySelector("summary").focus();
  });
  $("receipt-open").addEventListener("click", showReceipt);
  $("recheck-open").addEventListener("click", showRecheck);
  $("receipt-export").addEventListener("click", exportReceipt);
  select(first);
  $("workspace").inert = true;
  $("workspace").hidden = false;
  $("load-status").hidden = true;

  // All assets are requested during startup. Replay controls operate on the loaded snapshots.
  try {
    bridge = await import("/bridge-scene.js");
    showBay();
    $("inspect-bay").addEventListener("click", bridge.focusStudyBay);
  } catch {
    document.querySelector(".drawing-fallback").hidden = false;
    $("inspect-bay").addEventListener("click", () => {
      const inspector = document.querySelector(".inspector");
      inspector.hidden = false;
      $("component-title").textContent = "Study bay";
      showBay();
      inspector.querySelector("[data-close]").onclick = () => { inspector.hidden = true; };
    });
  } finally {
    $("workspace").inert = false;
  }
}

start().catch((error) => { $("load-status").textContent = error.message; });
