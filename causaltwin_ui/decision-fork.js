import {createBayView} from "/bridge-scene.js";

const lanes = [
  ["structural_intervention", "Repair", -9],
  ["sensor_correction", "Sensor corrected", -6],
  ["defer", "Defer", -3],
];
const heightFor = (millimeters) => 4.2 + 6 * millimeters;
const accent = "#efb581";

function annotations(context, project, data, width, height) {
  context.clearRect(0, 0, width, height);
  if (data.outcome === "Cannot assess") {
    const fog = context.createLinearGradient(0, 0, 0, height);
    fog.addColorStop(0, "#181917");
    fog.addColorStop(1, "#18191766");
    context.fillStyle = fog;
    context.fillRect(0, 0, width, height);
    return;
  }

  function path(points) {
    context.beginPath();
    points.map(project).forEach(([x, y], index) => index ? context.lineTo(x, y) : context.moveTo(x, y));
  }

  const near = 3.5;
  const labelHeight = heightFor(1.22);
  const muted = data.outcome === "Defer";
  context.font = "11px Segoe UI, sans-serif";
  context.textAlign = "center";
  for (const [action, label, x] of lanes) {
    const interval = data.intervals[action];
    if (!interval?.every(Number.isFinite)) continue;
    const [low, high] = interval.map(heightFor);
    const labelY = labelHeight + (action === "sensor_correction" ? .9 : 0);
    context.strokeStyle = muted ? "#efb58176" : accent;
    context.fillStyle = muted ? "#efb58120" : "#efb58162";
    context.lineWidth = 1.35;
    path([[x-.28, low, near], [x+.28, low, near], [x+.28, high, near], [x-.28, high, near]]);
    context.closePath();
    context.fill();
    context.stroke();
    context.setLineDash([2, 3]);
    path([[x, high, near], [x, labelY-.27, near]]);
    context.stroke();
    context.setLineDash([]);
    context.fillStyle = "#f3eee3";
    context.fillText(label, ...project([x, labelY, near]));
  }

  if (Number.isFinite(data.reading) && data.reading >= 0) {
    const x = .9;
    const y = heightFor(data.reading);
    const [px, py] = project([x, y, near]);
    if (py > 12 && py < height - 12) {
      context.strokeStyle = "#e2dcd0b0";
      context.setLineDash([2, 3]);
      path([[x, heightFor(0), near], [x, Math.max(y, labelHeight-.27), near]]);
      context.stroke();
      context.setLineDash([]);
      context.fillStyle = "#f3eee3";
      context.beginPath();
      context.moveTo(px, py-5);
      context.lineTo(px+5, py);
      context.lineTo(px, py+5);
      context.lineTo(px-5, py);
      context.closePath();
      context.fill();
      context.fillText("Pilot reading", ...project([x, labelHeight, near]));
    }
  }
}

function mountFork(root) {
  const viewport = root.querySelector("[data-fork-viewport]");
  const overlay = root.querySelector("[data-fork-overlay]");
  const unavailable = root.querySelector("[data-fork-unavailable]");
  const controls = root.querySelector("[data-fork-controls]");
  const slider = controls.querySelector("input");
  const position = root.querySelector("[data-fork-position]");
  const details = root.querySelector("[data-fork-details]");
  let canvas = root.querySelector("[data-fork-bridge]");
  let data, draw, frame, project, geometryKey, currentEntry;
  let records = [];
  let started = false;
  let useCanvas = false;

  function showUnavailable() {
    draw = null;
    delete viewport.dataset.drawnStage;
    viewport.dataset.renderer = "unavailable";
    unavailable.hidden = false;
  }

  function initialize() {
    try {
      draw = createBayView(canvas, useCanvas);
      if (!draw) throw new Error("No graphics context");
      viewport.dataset.renderer = useCanvas ? "canvas" : "webgl";
      canvas.addEventListener("webglcontextlost", fallback, {once: true});
    } catch {
      fallback();
    }
  }

  function fallback() {
    if (useCanvas) {
      showUnavailable();
      return;
    }
    useCanvas = true;
    delete viewport.dataset.drawnStage;
    const replacement = canvas.cloneNode();
    canvas.replaceWith(replacement);
    canvas = replacement;
    geometryKey = null;
    initialize();
    queueDraw();
  }

  function queueDraw() {
    if (!draw || frame) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      try {
        const width = viewport.clientWidth;
        const height = viewport.clientHeight;
        if (!width || !height || !data) return;
        const focus = data.outcome !== "Cannot assess";
        const key = `${width}/${height}/${focus}/${devicePixelRatio}`;
        if (geometryKey !== key) {
          project = draw(focus);
          geometryKey = key;
          overlay.width = canvas.width;
          overlay.height = canvas.height;
        }
        const context = overlay.getContext("2d");
        if (!context || !project) throw new Error("No annotation view");
        context.setTransform(overlay.width/width, 0, 0, overlay.height/height, 0, 0);
        annotations(context, project, data, width, height);
        viewport.dataset.drawnStage = root.dataset.stage;
      } catch {
        fallback();
      }
    });
  }

  function select(index) {
    const entry = records[index];
    if (!entry || entry === currentEntry) return;
    currentEntry = entry;
    const plate = entry.closest("article");
    data = JSON.parse(entry.dataset.forkRecord);
    details.replaceChildren(entry.content.cloneNode(true));
    slider.value = index;
    slider.setAttribute("aria-valuetext", plate.querySelector("h2").textContent + " · " + plate.querySelector("header span").textContent);
    position.textContent = slider.getAttribute("aria-valuetext");
    root.dataset.stage = plate.id;
    queueDraw();
  }

  function sync(preferLatest) {
    records = [...document.querySelectorAll("[data-fork-record]")];
    controls.hidden = !records.length;
    slider.max = Math.max(0, records.length-1);
    slider.disabled = records.length < 2;
    const index = preferLatest ? -1 : records.findIndex((entry) => `#${entry.closest("article").id}` === location.hash);
    select(index < 0 ? records.length-1 : index);
  }

  slider.addEventListener("input", () => {
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    select(Number(slider.value));
  });
  window.addEventListener("hashchange", () => sync(false));
  document.addEventListener("click", (event) => {
    const link = event.target.closest(".ledger-index a, .ledger-parent");
    if (link?.hash && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      const index = records.findIndex((entry) => `#${entry.closest("article").id}` === link.hash);
      select(index);
    }
  });
  document.addEventListener("ledger:records", () => sync(true));
  sync(false);

  const observer = new IntersectionObserver((entries) => {
    if (started || !entries.some((entry) => entry.isIntersecting)) return;
    started = true;
    observer.disconnect();
    initialize();
    new ResizeObserver(queueDraw).observe(viewport);
    queueDraw();
  });
  observer.observe(viewport);
}

const fork = document.querySelector("[data-fork]");
if (fork) {
  try {
    mountFork(fork);
  } catch {
    fork.querySelector("[data-fork-unavailable]").hidden = false;
  }
}
