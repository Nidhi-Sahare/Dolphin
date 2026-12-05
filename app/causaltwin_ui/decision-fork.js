import {createBayView} from "/bridge-scene.js";

function mount(root) {
  const viewport = root.querySelector("[data-fork-viewport]");
  const unavailable = root.querySelector("[data-fork-unavailable]");
  const details = root.querySelector("[data-fork-details]");
  const timeline = root.querySelector("[data-fork-controls]");
  const slider = timeline.querySelector("input");
  const position = root.querySelector("[data-fork-position]");
  const picker = root.querySelector("[data-bridge-component]");
  const note = root.querySelector("[data-bridge-note]");
  let canvas = root.querySelector("[data-fork-bridge]");
  let render, frame, selected;
  let records = [];
  let fallback = false;

  function inspect(id) {
    picker.value = id;
    note.textContent = id === "bay"
      ? "Study bay · Recorded evidence shown in the chart and ledger."
      : id + " · No modeled evidence for this component";
    queueDraw();
  }

  function start() {
    try {
      const component = picker.value || "bay";
      render = createBayView(canvas, fallback);
      if (!render) throw new Error("No graphics context");
      viewport.dataset.renderer = fallback ? "canvas" : "webgl";
      picker.replaceChildren(...render.components.map(({id, type}) =>
        new Option(id === "bay" ? "Study bay" : id + " · " + type, id)));
      picker.closest("label").hidden = false;
      inspect(component);
      if (!fallback) canvas.addEventListener("webglcontextlost", recover, {once: true});
    } catch {
      recover();
    }
  }

  function recover() {
    if (frame) cancelAnimationFrame(frame);
    frame = null;
    render = null;
    delete viewport.dataset.drawnStage;
    if (fallback) {
      viewport.dataset.renderer = "unavailable";
      unavailable.hidden = false;
      picker.closest("label").hidden = true;
      return;
    }
    fallback = true;
    const replacement = canvas.cloneNode();
    canvas.replaceWith(replacement);
    canvas = replacement;
    start();
  }

  function queueDraw() {
    if (!render || frame) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      try {
        if (render(picker.value || "bay")) {
          viewport.dataset.drawnStage = root.dataset.stage;
          viewport.dataset.component = picker.value;
        }
      } catch {
        recover();
      }
    });
  }

  function drawChart() {
    const chart = details.querySelector("[data-axis-low]");
    const low = Number(chart.dataset.axisLow);
    const width = Number(chart.dataset.axisHigh) - low;
    for (const bar of chart.querySelectorAll("[data-low]")) {
      bar.style.left = (100 * (Number(bar.dataset.low) - low) / width) + "%";
      bar.style.width = (100 * (Number(bar.dataset.high) - Number(bar.dataset.low)) / width) + "%";
      bar.hidden = false;
    }
  }

  function select(index) {
    const entry = records[index];
    if (!entry) return;
    const plate = entry.closest("article");
    const latest = records.at(-1);
    const latestDecision = records.findLast(item => item.closest("article").id.startsWith("decision-"));
    const latestName = latestDecision?.content.querySelector("[data-fork-outcome]").textContent;
    const latestId = latestDecision?.closest("article").id.slice("decision-".length);
    const title = plate.querySelector("h2").textContent;
    const label = title + " · " + plate.querySelector("header span").textContent;
    for (const link of root.querySelectorAll(".ledger-index a")) {
      if (link.hash === "#" + plate.id) link.setAttribute("aria-current", "step");
      else link.removeAttribute("aria-current");
    }
    if (entry !== selected) {
      selected = entry;
      details.replaceChildren(entry.content.cloneNode(true));
      root.dataset.stage = plate.id;
      drawChart();
      inspect("bay");
    }
    const context = details.querySelector("[data-record-context]");
    context.textContent = entry === latestDecision && entry === latest
      ? "Latest decision · #" + latestId
      : entry === latest ? label + " · Latest published decision: " + (latestName || "Unavailable")
      : "Viewing earlier record · " + label + " · Latest decision: " + (latestName || "Unavailable") +
        (latestId ? " (#" + latestId + ")" : "");
    slider.value = index;
    slider.setAttribute("aria-valuetext", label);
    position.textContent = label;
  }

  function find(hash) {
    return records.findIndex(item => "#" + item.closest("article").id === hash);
  }

  function sync(latest = false) {
    records = [...document.querySelectorAll("[data-fork-record]")];
    timeline.hidden = !records.length;
    slider.max = Math.max(0, records.length - 1);
    slider.disabled = records.length < 2;
    const index = latest ? -1 : find(location.hash);
    select(index < 0 ? records.length - 1 : index);
  }

  picker.addEventListener("change", () => inspect(picker.value));
  slider.addEventListener("input", () => {
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    select(Number(slider.value));
  });
  document.addEventListener("click", event => {
    const link = event.target.closest(".ledger-index a, .ledger-parent");
    if (!link?.hash || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const index = find(link.hash);
    if (index < 0) return;
    if (link.closest(".ledger-index")) {
      event.preventDefault();
      if (link.hash !== location.hash) history.pushState(null, "", link.hash);
    }
    select(index);
  });
  window.addEventListener("hashchange", () => sync());
  document.addEventListener("ledger:records", () => sync(true));
  sync();

  const observer = new IntersectionObserver(entries => {
    if (!entries.some(entry => entry.isIntersecting)) return;
    observer.disconnect();
    start();
    new ResizeObserver(queueDraw).observe(viewport);
  });
  observer.observe(viewport);
}

const root = document.querySelector("[data-fork]");
if (root) mount(root);
