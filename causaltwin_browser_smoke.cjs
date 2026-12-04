/* Local headless browser check. Run against the demo server with Playwright installed. */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");
const fallback = process.env.CAUSALTWIN_NO_WEBGL === "1";
const graphicsArgs = fallback ? ["--disable-webgl"] : ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"];

async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.CAUSALTWIN_CHROMIUM || undefined, args: graphicsArgs,
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1260, height: 860 }, acceptDownloads: true, reducedMotion: "reduce" });
    const errors = [];
    const apiRequests = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => {
      if (new URL(request.url()).pathname.startsWith("/api/")) apiRequests.push(request.url());
    });
    if (!fallback) await page.addInitScript(() => {
      const gl = WebGLRenderingContext.prototype;
      const selectionLocations = new WeakSet();
      const getLocation = gl.getUniformLocation;
      const setValue = gl.uniform1f;
      gl.getUniformLocation = function (program, name) {
        const location = getLocation.call(this, program, name);
        if (name === "selection" && location) selectionLocations.add(location);
        return location;
      };
      gl.uniform1f = function (location, value) {
        if (selectionLocations.has(location)) window.meshSelection = value;
        return setValue.call(this, location, value);
      };
    });
    const target = process.argv[2] || "http://127.0.0.1:8765";
    const initialPlan = page.waitForResponse(response => new URL(response.url()).pathname === "/api/decision");
    await page.goto(new URL("/investigation", target).href);
    async function recommendation(expected) {
      await page.getByRole("heading", {name: expected, exact: true, level: 2}).waitFor();
      assert.equal(await page.locator("#decision").textContent(), expected);
    }
    await recommendation("Correct sensor gain");
    const report = (await (await initialPlan).json()).replay;
    assert(await page.getByText("Probability within the declared models. It does not account for errors in the model itself.",
      {exact: true}).isVisible());
    assert.deepEqual(await page.locator("#explanations progress").evaluateAll(items => items.map(item => item.value)),
      report.explanations.map(item => item.posterior));
    const studio = page.locator("#studio");
    const canvas = page.locator("canvas");
    const inspector = page.locator("#component-inspector");
    const marker = page.locator("[data-bay-marker]");
    const resetCamera = page.getByRole("button", {name: "Reset camera"});
    await marker.waitFor();
    assert.equal(await studio.getAttribute("data-renderer"), fallback ? "canvas" : "webgl");
    assert((await studio.boundingBox()).height > 720);

    const initialView = await marker.getAttribute("style");
    const bounds = await canvas.boundingBox();
    await page.mouse.move(bounds.x + bounds.width * .48, bounds.y + bounds.height * .32);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width * .58, bounds.y + bounds.height * .37, {steps: 6});
    await page.mouse.up();
    await page.waitForFunction((style) => document.querySelector("[data-bay-marker]").getAttribute("style") !== style, initialView);
    await resetCamera.click();
    const markerAt = (style) => document.querySelector("[data-bay-marker]").getAttribute("style") === style;
    await page.waitForFunction(markerAt, initialView);

    await page.getByRole("button", {name: "Pan", exact: true}).click();
    await page.mouse.move(bounds.x + bounds.width * .48, bounds.y + bounds.height * .32);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width * .53, bounds.y + bounds.height * .35, {steps: 5});
    await page.mouse.up();
    await page.waitForFunction((style) => document.querySelector("[data-bay-marker]").getAttribute("style") !== style, initialView);
    await resetCamera.click();
    await page.waitForFunction(markerAt, initialView);
    await page.getByRole("button", {name: "Orbit", exact: true}).click();

    await page.getByRole("button", {name: "Zoom in"}).click();
    await page.waitForFunction((style) => document.querySelector("[data-bay-marker]").getAttribute("style") !== style, initialView);
    await resetCamera.click();
    await page.waitForFunction(markerAt, initialView);

    const requestCount = apiRequests.length;
    const noEvidence = "No modeled evidence for this component";
    let picked = "";
    for (const [x, y] of [[.48,.54], [.45,.48], [.55,.49], [.6,.54], [.66,.48], [.55,.62]]) {
      const point = {x: bounds.x + bounds.width * x, y: bounds.y + bounds.height * y};
      await page.mouse.move(point.x,point.y);
      picked = await canvas.getAttribute("data-hit-component");
      if (picked) {
        await page.mouse.click(point.x,point.y);
        break;
      }
    }
    assert(picked, "Expected pointer picking to find a visible bridge component");
    assert.equal(await inspector.locator("[data-component-id]").textContent(), "Geometry ID " + picked);
    assert.equal(await inspector.locator("[data-inspector-content]").textContent(), noEvidence);
    if (!fallback) await page.waitForFunction(() => window.meshSelection > 1);

    const highlighted = new Set();
    let previous = fallback ? null : await page.evaluate(() => window.meshSelection);
    for (const [id, label] of [["DG-B-03","Diagonal truss member"], ["BR-PR-01-A","Bearing"], ["PR-01","Concrete pier assembly"]]) {
      const alreadySelected = await inspector.locator("[data-component-id]").textContent() === "Geometry ID " + id;
      await page.getByText("Components", {exact: true}).click();
      await page.getByLabel("Inspect an object").selectOption(id);
      assert.equal(await inspector.getByRole("heading", {name: label}).count(), 1);
      assert.equal(await inspector.locator("[data-component-id]").textContent(), "Geometry ID " + id);
      assert.equal(await inspector.locator("[data-inspector-content]").textContent(), noEvidence);
      assert.equal(await marker.getAttribute("aria-pressed"), "false");
      if (!fallback) {
        if (!alreadySelected) await page.waitForFunction((last) => window.meshSelection !== last, previous);
        previous = await page.evaluate(() => window.meshSelection);
        assert(previous > 1, "Expected a single non-bay mesh to be highlighted");
        highlighted.add(previous);
      }
    }
    if (!fallback) assert.equal(highlighted.size, 3);
    await page.getByText("Components", {exact: true}).click();
    await page.getByLabel("Inspect an object").selectOption("bay");
    assert.match(await inspector.textContent(), /Correct sensor gain/);
    if (!fallback) await page.waitForFunction(() => window.meshSelection === 1);
    assert.equal(apiRequests.length, requestCount, "Component inspection made an API request");

    await page.getByRole("button", {name: "Expand view"}).click();
    const expanded = await studio.boundingBox();
    assert.equal(expanded.y, 0);
    assert.equal(expanded.height, 860);
    await page.keyboard.press("Escape");
    assert(await page.getByRole("button", {name: "Expand view"}).isVisible());

    await page.locator("#scenario").selectOption("structural");
    await recommendation("Restore spring stiffness");
    assert.match(await inspector.textContent(), /Restore spring stiffness/);
    await page.getByText("Model assumptions", {exact: true}).click();
    await page.locator("#efficacy").fill("20");
    await page.getByRole("button", {name: "Recalculate"}).click();
    await recommendation("Defer and request evidence");
    assert.match(await page.locator("#reason").textContent(), /different actions/);
    assert.match(await inspector.textContent(), /Defer and request evidence/);
    await page.getByRole("button", {name: "Previous"}).click();
    assert.match(await page.locator("#step-number").textContent(), /After evidence/);
    await page.getByRole("button", {name: "Next"}).click();
    assert.match(await page.locator("#step-number").textContent(), /Decision/);
    const [download] = await Promise.all([
      page.waitForEvent("download"), page.getByRole("button", {name: "Download trace"}).click()
    ]);
    const trace = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.equal(trace.replay.decision, "defer");
    assert.equal(trace.inputs.efficacy, .20);
    assert.equal(trace.replay.alternatives.sensor_correction.predictions.clean_displacement_mm.delta.mean, 0);
    await page.locator("#scenario").selectOption("sensor");
    await recommendation("Correct sensor gain");
    const available = page.locator("#evidence input");
    const exclusion = page.waitForResponse((response) => response.url().endsWith("/api/decision") &&
      response.request().postDataJSON().hidden.includes("frequency"));
    await available.nth(0).uncheck();
    const updated = await (await exclusion).json();
    assert.equal(updated.replay.evidence[0].status, "unreliable");
    await inspector.getByText(/^unreliable ·/).waitFor();
    await page.waitForFunction(() => document.querySelector("#evidence input")?.checked === false &&
      !document.querySelector("#results").hidden);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await inspector.getByRole("link", {name: "Open full record"}).click();
    assert.equal(new URL(page.url()).hash, "#investigation-controls");
    await page.getByRole("link", {name: "Back to bridge"}).click();
    assert.equal(new URL(page.url()).hash, "#studio");
    assert.deepEqual(errors, []);
    console.log("Diagnosis passed: picking, component IDs, camera, expand/exit, inspector evidence, scenario changes, diagnosis replay, export and mobile record links.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
