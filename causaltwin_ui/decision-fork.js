import {createBayView} from "/bridge-scene.js";

const lanes = [
  ["structural_intervention", "Repair", -10],
  ["sensor_correction", "Sensor corrected", -7],
  ["defer", "Defer", -4],
];
const heightFor = (millimeters) => 4.2 + 6 * millimeters;
const accent = "#efb581";

function annotations(context, project, data, width, height, reading, draft) {
  context.clearRect(0, 0, width, height);
  if (data.outcome === "Cannot assess") {
    const fog = context.createLinearGradient(0, 0, 0, height);
    fog.addColorStop(0, "#101a28ee");
    fog.addColorStop(1, "#0b101654");
    context.fillStyle = fog;
    context.fillRect(0, 0, width, height);
    if (!draft) return;
  }

  function path(points) {
    context.beginPath();
    points.map(project).forEach(([x, y], index) => index ? context.lineTo(x, y) : context.moveTo(x, y));
  }

  const near = 3.5;
  const labelHeight = heightFor(1.22);
  const muted = data.outcome === "Defer";
  const [bayX, bayY] = project([-6, 6.6, near]);
  if (data.outcome !== "Cannot assess") {
    const glow = context.createRadialGradient(bayX, bayY, 2, bayX, bayY, 64);
    glow.addColorStop(0, "#6387a638");
    glow.addColorStop(1, "#6387a600");
    context.globalCompositeOperation = "lighter";
    context.fillStyle = glow;
    context.fillRect(bayX-64, bayY-64, 128, 128);
    context.globalCompositeOperation = "source-over";
  }
  context.font = `${width < 520 ? 9 : 11}px Cascadia Mono, Consolas, monospace`;
  context.textAlign = "center";
  const visibleLanes = data.outcome === "Cannot assess" ? [] : lanes;
  for (const [action, label, x] of visibleLanes) {
    const interval = data.intervals[action];
    if (!interval?.every(Number.isFinite)) continue;
    const [low, high] = interval.map(heightFor);
    const labelY = labelHeight + (action === "sensor_correction" ? .9 : 0);
    const selected = !muted && action === data.action;
    context.strokeStyle = muted ? "#90b3cf59" : selected ? "#b9d3ea" : "#819db6";
    context.fillStyle = muted ? "#99bad41e" : selected ? "#a2caeb77" : "#8aaed138";
    context.lineWidth = 1.35;
    path([[x-.43, low, near], [x+.43, low, near], [x+.43, high, near], [x-.43, high, near]]);
    context.closePath();
    context.fill();
    context.stroke();
    context.setLineDash([2, 3]);
    path([[x, high, near], [x, labelY-.27, near]]);
    context.stroke();
    context.setLineDash([]);
    context.fillStyle = "#d4e0eb";
    context.fillText(width < 580 && action === "sensor_correction" ? "Sensor" : label, ...project([x, labelY, near]));
  }

  function bracket(x, low, high) {
    path([[x-.19, low, near], [x+.19, low, near], [x, low, near], [x, high, near],
      [x-.19, high, near], [x+.19, high, near]]);
    context.stroke();
  }

  if (data.outcome !== "Cannot assess") {
    for (const [index, envelope] of (data.envelopes || []).entries()) {
      if (width < 520) break;
      context.strokeStyle = muted ? "#90b3cf63" : "#97aec5";
      context.setLineDash(envelope.compatible ? [] : [2, 3]);
      bracket(2 + .55*index, ...envelope.before.map(heightFor));
      bracket(5 + .55*index, ...envelope.reduction.map(heightFor));
    }
    context.setLineDash([]);
    if (data.envelopes?.length && width >= 520) {
      context.fillStyle = "#d4e0eb";
      context.fillText("Pilot before", ...project([2.25, labelHeight+.95, near]));
      context.fillText("Reduction", ...project([5.25, heightFor(.34), near]));
    }
  }

  function marker(value, uncertainty, isDraft) {
    if (!Number.isFinite(value) || value < 0) return;
    const x = -.6;
    const y = heightFor(value);
    const [px, py] = project([x, y, near]);
    if (py > 12 && py < height - 12) {
      if (!isDraft) {
        context.strokeStyle = "#9aacbd85";
        path([[x, heightFor(0), near], [x, Math.max(y, labelHeight-.27), near]]);
        context.stroke();
      }
      context.strokeStyle = isDraft ? "#efb581a0" : accent;
      context.setLineDash(isDraft ? [3, 2] : []);
      if (Number.isFinite(uncertainty) && uncertainty >= 0 && uncertainty < 1) {
        bracket(x, heightFor(value-uncertainty), heightFor(value+uncertainty));
      }
      context.setLineDash([]);
      context.fillStyle = accent;
      context.beginPath();
      context.moveTo(px, py-5);
      context.lineTo(px+5, py);
      context.lineTo(px, py+5);
      context.lineTo(px-5, py);
      context.closePath();
      if (isDraft) {
        context.stroke();
        context.fillText("Draft", px + 26, py + 12);
      } else {
        context.fill();
        context.fillText("Pilot reading", ...project([x, labelHeight, near]));
      }
    }
  }
  if (data.outcome !== "Cannot assess") marker(reading, data.uncertainty, false);
  if (draft) marker(draft.value, draft.uncertainty, true);
}

function mountFork(root) {
  const viewport = root.querySelector("[data-fork-viewport]");
  const overlay = root.querySelector("[data-fork-overlay]");
  const unavailable = root.querySelector("[data-fork-unavailable]");
  const controls = root.querySelector("[data-fork-controls]");
  const slider = controls.querySelector("input");
  const position = root.querySelector("[data-fork-position]");
  const details = root.querySelector("[data-fork-details]");
  const posterOutcome = root.querySelector("[data-poster-outcome]");
  const posterReason = root.querySelector("[data-poster-reason]");
  const motionPreference = matchMedia("(prefers-reduced-motion: reduce)");
  const correction = document.querySelector("#after-mm");
  const uncertainty = document.querySelector("#uncertainty");
  let canvas = root.querySelector("[data-fork-bridge]");
  let data, draw, frame, project, geometryKey, currentEntry;
  let records = [];
  let started = false;
  let useCanvas = false;
  let transition, draft, reduced = false;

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
    frame = requestAnimationFrame((time) => {
      frame = null;
      try {
        const start = performance.now();
        const width = viewport.clientWidth;
        const height = viewport.clientHeight;
        if (!width || !height || !data) return;
        const focus = data.outcome !== "Cannot assess";
        const step = transition ? Math.min(1, (time-transition.start)/360) : 1;
        const eased = 1 - (1-Math.max(0, step)) ** 3;
        const approach = transition ? transition.approach+(data.approach-transition.approach)*eased : data.approach;
        const key = `${width}/${height}/${focus}/${devicePixelRatio}/${approach}/${reduced}`;
        if (geometryKey !== key) {
          project = draw(focus, approach, reduced);
          geometryKey = key;
          overlay.width = canvas.width;
          overlay.height = canvas.height;
        }
        const context = overlay.getContext("2d");
        if (!context || !project) throw new Error("No annotation view");
        context.setTransform(overlay.width/width, 0, 0, overlay.height/height, 0, 0);
        const reading = transition && Number.isFinite(data.reading) && Number.isFinite(transition.reading)
          ? transition.reading + (data.reading-transition.reading)*eased : data.reading;
        annotations(context, project, data, width, height, reading, draft);
        if (transition && step < 1) {
          if (performance.now()-start > 24) {
            reduced = true;
            transition = null;
          }
          queueDraw();
        } else {
          transition = null;
          viewport.dataset.drawnStage = root.dataset.stage;
        }
      } catch {
        fallback();
      }
    });
  }

  function select(index, animate = false) {
    const entry = records[index];
    if (!entry) return;
    const plate = entry.closest("article");
    for (const link of root.querySelectorAll(".ledger-index a")) {
      if (link.hash === `#${plate.id}`) link.setAttribute("aria-current", "step");
      else link.removeAttribute("aria-current");
    }
    if (entry === currentEntry) return;
    currentEntry = entry;
    const previous = data;
    data = JSON.parse(entry.dataset.forkRecord);
    data.approach = index > 0 ? 1 : 0;
    const changed = previous && (previous.approach !== data.approach || previous.reading !== data.reading);
    transition = animate && changed && !motionPreference.matches && !reduced
      ? {start: performance.now(), reading: previous.reading, approach: previous.approach} : null;
    draft = null;
    details.replaceChildren(entry.content.cloneNode(true));
    posterOutcome.textContent = details.querySelector("[data-fork-outcome]").textContent;
    posterReason.textContent = data.reason || "";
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
    select(index < 0 ? records.length-1 : index, preferLatest);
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
      if (link.closest(".ledger-index") && index >= 0) {
        event.preventDefault();
        if (link.hash !== location.hash) history.pushState(null, "", link.hash);
      }
      select(index);
    }
  });
  document.addEventListener("ledger:records", () => sync(true));
  function preview() {
    const value = correction.value.trim() ? Number(correction.value) : NaN;
    draft = Number.isFinite(value) ? {value, uncertainty: uncertainty.value.trim() ? Number(uncertainty.value) : NaN} : null;
    queueDraw();
  }
  correction?.addEventListener("input", preview);
  uncertainty?.addEventListener("input", preview);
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
