const $ = (id) => document.getElementById(id);
const number = (value, places = 3) => Number.isFinite(value) ? value.toFixed(places) : "Unavailable";
const names = { structural_intervention: "Repair", sensor_correction: "Sensor correction" };
const states = { unresolved: "Unresolved", supported: "Supported", no_support: "No support", withdrawn: "Withdrawn" };

function el(tag, value, className) {
  const item = document.createElement(tag);
  if (value != null) item.textContent = value;
  if (className) item.className = className;
  return item;
}

async function data(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error("The requested record is unavailable.");
  return response.json();
}

function decisionText(decision) {
  const selection = decision.selection;
  return selection?.action && selection.action !== "defer"
    ? decision.outcome + " · dose " + number(selection.dose, 2) : decision.outcome;
}

function batchText(record, index) {
  const revision = record.revisions.at(-1);
  return revision
    ? "Batch " + (index + 1) + " · " + names[revision.action] + " " + number(revision.dose, 2)
    : "Initial evidence";
}

async function overview() {
  const figure = document.querySelector(".overview-bridge");
  let canvas = figure.querySelector("canvas");
  const records = await data("/api/investigate/replay?case=repair");
  const stops = [records[0], records.find((record) => record.decision?.outcome === "Repair"), records.at(-1)]
    .filter((record, index, all) => record && all.indexOf(record) === index);
  const controls = stops.map((record) => {
    const button = el("button", record.decision.outcome);
    button.type = "button";
    button.onclick = () => select(record);
    return button;
  });
  function select(record) {
    const { decision } = record;
    controls.forEach((control, index) => {
      if (stops[index] === record) control.setAttribute("aria-current", "step");
      else control.removeAttribute("aria-current");
    });
    $("overview-result").replaceChildren(el("h3", decisionText(decision)), el("p", decision.reason));
  }
  $("overview-stops").append(...controls);
  select(stops[0]);

  try {
    const { createBayView } = await import("/bridge-scene.js");
    let draw;
    try {
      draw = createBayView(canvas, false);
    } catch {
      const fallback = canvas.cloneNode();
      canvas.replaceWith(fallback);
      canvas = fallback;
    }
    figure.dataset.renderer = draw ? "webgl" : "canvas";
    draw ||= createBayView(canvas, true);
    if (!draw) throw new Error("Bridge drawing unavailable.");
    new ResizeObserver(() => draw("bay")).observe(canvas);
    draw("bay");
  } catch {
    $("overview-drawing-message").hidden = false;
  }
}

function repairOption(decision) {
  return decision.alternatives.find((row) => row.action === "structural_intervention" && row.dose === .5);
}

let benchmarkRequest = 0;

async function updateBenchmark() {
  const request = ++benchmarkRequest;
  const target = $("benchmark-target").valueAsNumber;
  const payload = { target_mm: target, reference_mm: $("benchmark-reference").valueAsNumber,
    discrepancy_mm: $("benchmark-gap").valueAsNumber };
  try {
    const result = await data("/api/planner-lab", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (request !== benchmarkRequest) return;
    const decision = result.decision;
    const option = repairOption(decision);
    const bound = option.reference_mm?.high;
    const resultText = $("benchmark-result");
    resultText.dataset.qualifies = String(option.qualifies);
    resultText.replaceChildren(el("h3", decisionText(decision)),
      el("p", "Modeled upper bound " + number(bound) + " mm · Target " + number(target) + " mm"),
      el("p", option.reason, "axis-title"));
    const lower = Math.min(.784, bound - .005, target - .005);
    const upper = Math.max(.804, bound + .005, target + .005);
    const position = (value) => 100 * (value - lower) / (upper - lower) + "%";
    $("bench-bound").style.left = position(bound);
    $("bench-target").style.left = position(target);
    $("benchmark-data").textContent = JSON.stringify(result, null, 2);
    $("condition-grid").replaceChildren(...result.conditions.map((row) => {
      const cell = el("article", null, "condition-cell");
      cell.append(el("p", "Reference " + number(row.reference_mm) + " mm"),
        el("p", "Discrepancy " + number(row.discrepancy_mm) + " mm", "axis-title"),
        el("strong", row.outcome), el("p", "Bound " + number(row.upper_mm) + " mm", "axis-title"));
      return cell;
    }));
    const setup = decision.protocol.setup;
    $("condition-setup").textContent = "Fixed setup · " + setup.load + " N · " +
      setup.temperature + " °C · " + setup.frequency_hz + " Hz";
    const revision = result.control.evidence.revisions[0];
    $("sham-result").replaceChildren(el("strong", states[revision.state] + " · " + result.control.decision.outcome),
      el("p", "Matched displacement reduction: " + number(revision.bounds?.low) + " to " +
        number(revision.bounds?.high) + " mm.", "axis-title"));
  } catch (error) {
    if (request === benchmarkRequest) $("benchmark-result").textContent = error.message;
  }
}

function showFrozen(records) {
  $("lab-frozen").replaceChildren(...records.map((record, index) => {
    const row = el("div", null, "frozen-row");
    row.append(el("span", batchText(record, index)), el("strong", decisionText(record.decision)));
    return row;
  }));
}

function showLabHistory(records) {
  const repair = records.find(({ decision }) => decision?.outcome === "Repair");
  const later = records.find(({ rechecks }) => rechecks?.some((check) => check.original_batch === repair?.batch_id));
  const timeline = $("lab-timeline");
  const slider = $("lab-scrub");
  const active = $("lab-active");
  const receipt = $("lab-receipt-content");
  if (repair) {
    const original = repairOption(repair.decision);
    receipt.append(el("h3", decisionText(repair.decision)), el("p",
      "Recorded decision · Modeled upper bound " + number(original.reference_mm?.high) + " mm"),
    el("p", repair.decision.reason, "axis-title"));
    for (const hypothetical of repair.target_checks ?? []) {
      receipt.append(el("p", "Hypothetical target " + number(hypothetical.reference_target_mm) +
        " mm · " + hypothetical.outcome, "axis-title"));
    }
  }
  const stamp = el("p", "Support withdrawn", "withdrawal-stamp");
  const withdrawal = el("p", "Later evidence recheck · " + (later?.decision?.outcome ?? "Unavailable"));
  receipt.append(stamp, withdrawal);

  const items = records.map((record, index) => {
    const button = el("button", batchText(record, index));
    button.type = "button";
    button.append(el("small", decisionText(record.decision)));
    button.onclick = () => scrub(index);
    return button;
  });
  const select = (index) => {
    slider.value = index;
    items.forEach((item, i) => item.setAttribute("aria-pressed", String(index === i)));
    active.textContent = batchText(records[index], index) + " · " + decisionText(records[index].decision);
    stamp.hidden = withdrawal.hidden = !later || index < records.indexOf(later);
  };
  const scrub = (index) => {
    const top = items[index].offsetTop;
    timeline.scrollTo({ top, behavior: "instant" });
    select(index);
  };
  timeline.append(...items);
  slider.max = records.length - 1;
  slider.oninput = () => scrub(Number(slider.value));
  timeline.addEventListener("scroll", () => {
    const top = timeline.scrollTop;
    const closest = items.reduce((best, item, index) =>
      Math.abs(item.offsetTop - top) < Math.abs(items[best].offsetTop - top) ? index : best, 0);
    select(closest);
  }, { passive: true });
  select(0);
}

async function lab() {
  const form = $("benchmark-form");
  form.onsubmit = (event) => { event.preventDefault(); updateBenchmark(); };
  for (const button of document.querySelectorAll("[data-target]")) {
    button.onclick = () => { $("benchmark-target").value = button.dataset.target; form.requestSubmit(); };
  }
  updateBenchmark();
  const [repair, sensor] = await Promise.allSettled(["repair", "sensor"].map((name) =>
    data("/api/investigate/replay?case=" + name)));
  const records = { repair: repair.value ?? [], sensor: sensor.value ?? [] };
  const picker = $("lab-case");
  for (const option of picker.options) option.disabled = !records[option.value].length;
  picker.onchange = () => showFrozen(records[picker.value]);
  showFrozen(records.repair);
  if (records.repair.length) showLabHistory(records.repair);
  else $("lab-active").textContent = "Saved repair evidence is unavailable.";
}

if (document.body.dataset.page === "overview") {
  overview().catch((error) => { $("overview-result").textContent = error.message; });
} else {
  lab().catch((error) => { $("lab-active").textContent = error.message; });
}
