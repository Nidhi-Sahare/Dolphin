// Run with the local Playwright installation and an existing AI-01 replay server.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require("playwright");

async function walkthrough() {
  const [base, graphics, capture] = process.argv.slice(2);
  const webgl = graphics === "webgl";
  const browser = await chromium.launch({
    executablePath: process.env.CAUSALTWIN_CHROMIUM,
    args: graphics === "canvas" ? ["--disable-webgl"] : ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1280, height: 720 }, reducedMotion: "reduce", acceptDownloads: true,
    });
    page.setDefaultTimeout(7000);
    if (graphics === "failure") await page.addInitScript(() => {
      const getContext = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
        if (kind.startsWith("webgl")) throw new Error("Simulated graphics initialization error");
        return getContext.call(this, kind, ...args);
      };
    });
    const requests = [];
    const errors = [];
    page.on("request", (request) => requests.push(request.url()));
    page.on("pageerror", (error) => errors.push(error.message));
    const get = (id) => page.locator("#" + id);
    const repairEdge = page.locator('.graph-edge[data-action="structural_intervention"][data-dose="0.5"]');
    const smallDose = page.locator('.dose-row[data-dose="0.25"]');
    const largeDose = page.locator('.dose-row[data-dose="0.5"]');
    const releaseLabels = /\b(?:swarmmind|spectov|hackathon|ai[-‑ ]?(?:01|track)|experimental replay|default demo|v\d+|graph version|build version|[0-9a-f]{7,40})\b/i;
    const verifyProductCopy = async () => {
      assert.equal(await page.title(), "Dolphin · Bridge investigation");
      assert.equal(await page.locator('meta[name="description"]').getAttribute("content"), "Causal decision support for bridges");
      assert.equal(await page.locator(".masthead strong").innerText(), "Dolphin");
      assert.doesNotMatch(await page.locator("body").innerText(), releaseLabels);
      const labels = await page.locator("[aria-label], [title]").evaluateAll((elements) =>
        elements.flatMap((element) => [element.getAttribute("aria-label"), element.getAttribute("title")]).filter(Boolean));
      assert.doesNotMatch(labels.join("\n"), releaseLabels);
    };
    const verifyState = async (outcome, link) => {
      await verifyProductCopy();
      assert.equal(await get("outcome").textContent(), outcome);
      assert.match(await repairEdge.textContent(), link);
      assert.equal(await page.locator(".graph-edge").count(), 4);
      const claim = await page.locator(".claim").boundingBox();
      for (const id of ["outcome", "advance", "stops", "causal-graph", "dose-chart"]) {
        const box = await get(id).boundingBox();
        assert(box.y >= 0 && box.y + box.height < claim.y, id + " must be onscreen above the claim strip");
      }
      assert.equal(await page.evaluate(() => scrollY), 0);
      assert.equal(await page.locator("dialog[open]").count(), 0);
    };
    const screenshot = async (name) => {
      if (capture) await page.screenshot({ path: path.join(capture, name) });
    };
    const go = async () => {
      const initialRequests = requests.length;
      assert((await page.goto(base + "/investigate")).ok());
      await page.locator(`[data-bridge][data-renderer="${webgl ? "webgl" : "canvas"}"]`).waitFor();
      await page.locator("#workspace:not([inert])").waitFor();
      await page.waitForLoadState("networkidle");
      assert.equal(requests.slice(initialRequests).filter((url) => url.endsWith("/api/investigate/replay")).length, 1);
      assert(requests.slice(initialRequests).every((url) => !url.includes("/ai01")));
      return requests.length;
    };

    const baseline = await go();
    await verifyState("Cannot assess", /Unresolved$/);
    assert.deepEqual(await get("stops").getByRole("button").allTextContents(), ["Initial evidence", "Matched trials", "Later evidence"]);
    assert.equal(await page.locator(".dose-interval").count(), 0);
    for (const row of [smallDose, largeDose]) assert.match(await row.innerText(), /Unavailable/);
    await screenshot("edge-v0.png");
    await repairEdge.press("Enter");
    assert.match(await get("link-detail").innerText(), /Initial evidence · Unresolved/i);
    await verifyProductCopy();
    await page.keyboard.press("Escape");
    const bridge = page.locator("[data-bridge] canvas");
    const box = await bridge.boundingBox();
    await page.mouse.move(box.x + box.width * .27, box.y + box.height * .52);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * .36, box.y + box.height * .54, { steps: 3 });
    await page.mouse.up();
    await page.getByRole("button", { name: "Zoom in" }).click();
    await page.getByRole("button", { name: "Reset view" }).click();
    await page.locator("[data-bay-marker]").click();
    assert.equal(await page.locator("[data-bay-marker]").getAttribute("aria-pressed"), "true");
    assert.match(await page.locator("[data-inspector-content]").innerText(), /Recorded independent reference\s+0\.928 ± 0\.001 mm/);
    await verifyProductCopy();
    await page.getByRole("button", { name: "Close component inspector" }).click();
    await get("inspect-bay").press("Enter");
    assert.equal(await page.locator("[data-bay-marker]").getAttribute("aria-pressed"), "true");
    await page.getByRole("button", { name: "Close component inspector" }).click();

    await get("advance").click();
    await verifyState("Repair", /Supported$/);
    assert.equal(await get("decision-context").textContent(), "Recorded decision · Latest decision: Defer");
    const target = page.locator(".target-line");
    assert.equal(await target.innerText(), "Target 0.800 mm");
    assert.match(await smallDose.innerText(), /0\.869 mm\s+Misses target/);
    assert.match(await largeDose.innerText(), /0\.749 mm\s+Qualifies/);
    const line = await target.boundingBox();
    const small = await smallDose.locator(".dose-interval").boundingBox();
    const large = await largeDose.locator(".dose-interval").boundingBox();
    assert(large.x + large.width < line.x && line.x < small.x);
    assert(line.y < small.y && line.y + line.height > large.y + large.height);
    await screenshot("edge-v4.png");
    await repairEdge.press("Enter");
    assert.match(await get("link-detail").innerText(), /independent displacement[\s\S]*intervention-40/);
    assert.match(await get("link-detail").innerText(), /Matched trials · Supported/i);
    await verifyProductCopy();
    await page.getByRole("button", { name: "Close link evidence" }).click();
    await get("advance").click();
    await verifyState("Defer", /Withdrawn$/);
    assert.match(await smallDose.innerText(), /0\.869 mm\s+Misses target/);
    assert.match(await largeDose.innerText(), /Unavailable/);
    assert.equal(await largeDose.locator(".dose-interval").count(), 0);
    await screenshot("edge-v5.png");
    await repairEdge.click();
    assert.match(await get("link-detail").innerText(), /intervention-50/);
    assert.match(await get("link-detail").innerText(), /Later evidence · Withdrawn/i);
    await verifyProductCopy();
    await page.keyboard.press("Escape");

    const repairStop = page.getByRole("button", { name: "Matched trials" });
    await repairStop.press("Enter");
    await verifyState("Repair", /Supported$/);
    await get("receipt-open").press("Enter");
    const receipt = get("original-receipt");
    const before = await receipt.innerText();
    assert.match(before, /Recorded decision · Matched trials/i);
    await verifyProductCopy();
    assert.match(before, /Recommended at the time · Superseded by later evidence/);
    assert.match(before, /Recorded reason\s+Lowest worst-case loss/);
    assert.match(before, /What could change this decision\?/);
    await get("recheck-open").click();
    assert.equal(await receipt.innerText(), before);
    const check = await get("recheck").innerText();
    assert.match(check, /Repair · dose 0\.50\s+Same dose no longer qualifies/);
    assert.match(check, /Later recheck[\s\S]*batch-52[\s\S]*anchor[\s\S]*0\.800 mm/i);
    await verifyProductCopy();
    assert.match(check, /Modeled independent displacement · Unavailable/);
    assert.match(check, /batch-52 · intervention-50/);
    assert.match(check, /Supported → Withdrawn[\s\S]*Later planner recommendation\s+Defer/);
    await screenshot("edge-receipt-and-recheck.png");
    const downloadStarted = page.waitForEvent("download");
    await get("receipt-export").click();
    const download = await downloadStarted;
    const exported = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.match(download.suggestedFilename(), /^dolphin-decision-receipt-/);
    assert.equal(exported.title, "Dolphin · Decision receipt");
    assert.equal(exported.original.decision.graph_version, 4);
    assert.equal(exported.recorded_recheck.later_graph_version, 5);
    assert.equal(exported.original.decision.outcome, "Repair");
    assert.equal(exported.recorded_recheck.checked_option.dose, .5);
    assert.equal(exported.recorded_recheck.revisions[0].evidence[0], "intervention-50");
    assert.equal(exported.later_planner_decision.outcome, "Defer");
    assert.equal(requests.length - baseline, 0, JSON.stringify(requests.slice(baseline)));

    const afterReload = await go();
    await repairStop.press("Enter");
    await get("receipt-open").press("Enter");
    assert.equal(await receipt.innerText(), before);
    await get("recheck-open").click();
    assert.equal(await get("recheck").innerText(), check);
    assert.equal(requests.length - afterReload, 0, JSON.stringify(requests.slice(afterReload)));
    assert.deepEqual(errors, []);
    console.log(graphics + ": walkthrough, receipt export/reload, 0 interaction requests");
  } finally {
    await browser.close();
  }
}

walkthrough().catch((error) => { console.error(error); process.exitCode = 1; });
