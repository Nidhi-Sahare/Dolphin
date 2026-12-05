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
    const replayUrl = (caseId) => "/api/investigate/replay?case=" + caseId;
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
      for (const id of ["investigation", "outcome", "advance", "stops", "causal-graph", "dose-chart"]) {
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
      const historyResponse = page.waitForResponse((response) => response.url().endsWith(replayUrl("repair")));
      assert((await page.goto(base + "/investigate?mode=replay")).ok());
      await page.locator(`[data-bridge][data-renderer="${webgl ? "webgl" : "canvas"}"]`).waitFor();
      await page.locator("#workspace:not([inert])").waitFor();
      await page.waitForLoadState("networkidle");
      assert.equal(requests.slice(initialRequests).filter((url) => url.endsWith(replayUrl("repair"))).length, 1);
      assert(requests.slice(initialRequests).every((url) => !url.includes("/ai01")));
      return { requests: requests.length, records: await (await historyResponse).json() };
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
    const bay = page.locator("[data-bay-marker]");
    const initialBay = await bay.boundingBox();
    const box = await bridge.boundingBox();
    await page.mouse.move(box.x + box.width * .27, box.y + box.height * .52);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * .36, box.y + box.height * .54, { steps: 3 });
    await page.mouse.up();
    await page.getByRole("button", { name: "Zoom in" }).click();
    await page.getByRole("button", { name: "Reset view" }).click();
    await page.waitForFunction(({ x, y }) => {
      const marker = document.querySelector("[data-bay-marker]").getBoundingClientRect();
      return Math.abs(marker.x - x) < 1 && Math.abs(marker.y - y) < 1;
    }, initialBay);
    await bay.click();
    assert.equal(await bay.getAttribute("aria-pressed"), "true");
    assert.match(await page.locator("[data-inspector-content]").innerText(), /Recorded independent reference\s+0\.928 ± 0\.001 mm/);
    await verifyProductCopy();
    await page.getByRole("button", { name: "Close component inspector" }).click();
    await get("inspect-bay").press("Enter");
    assert.equal(await page.locator("[data-bay-marker]").getAttribute("aria-pressed"), "true");
    await page.getByRole("button", { name: "Close component inspector" }).click();

    await get("advance").click();
    await verifyState("Repair · dose 0.50", /Supported$/);
    assert.equal(await get("reason").innerText(), "This was the smallest tested repair dose that met both modeled targets.");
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
    await verifyState("Repair · dose 0.50", /Supported$/);
    await get("receipt-open").press("Enter");
    const receipt = get("original-receipt");
    const before = await receipt.innerText();
    const savedRepair = baseline.records.find(({ decision }) => decision?.outcome === "Repair");
    assert.match(before, /Recorded decision · Matched trials/i);
    await verifyProductCopy();
    assert.match(before, /Recommended at the time · Superseded by later evidence/);
    assert.match(before, /Modeled reference upper bound · 0\.749 mm/);
    assert.equal(await receipt.locator("h3").first().locator("+ p").textContent(), savedRepair.decision.reason);
    assert.equal(await receipt.locator("details[open]").count(), 0);
    const targetChecks = receipt.getByText("What would change this decision?", { exact: true });
    const targetCheckTable = receipt.locator(".target-check-table");
    await targetChecks.press("Enter");
    assert.match(await targetCheckTable.locator("tbody tr").nth(0).innerText(), /0\.750\s+0\.749 mm\s+Qualifies\s+Repair · dose 0\.50/);
    assert.match(await targetCheckTable.locator("tbody tr").nth(1).innerText(), /0\.740\s+0\.749 mm\s+Misses target\s+Defer/);
    assert.equal(await get("recheck").isVisible(), false);
    await screenshot("edge-rc2-target-checks.png");
    await targetChecks.press("Enter");
    await get("recheck-open").press("Enter");
    assert.equal(await receipt.innerText(), before);
    const conclusion = get("recheck-conclusion");
    assert.match(await conclusion.innerText(), /Dose 0\.50 qualified earlier\. Later evidence withdrew support for the link\. The modeled upper bound became unavailable\./);
    assert((await conclusion.boundingBox()).y < (await receipt.boundingBox()).y);
    const recheck = get("recheck");
    const check = await recheck.innerText();
    assert.match(check, /Repair · dose 0\.50\s+Modeled reference upper bound · Unavailable/);
    await verifyProductCopy();
    assert.match(await conclusion.locator(".later-recommendation").innerText(), /Later planner recommendation\s+Defer/);
    assert.equal(await get("receipt").locator("details[open]").count(), 0);
    await screenshot("edge-receipt-and-recheck.png");
    await recheck.getByText("Evidence behind the recheck", { exact: true }).press("Enter");
    assert.match(await recheck.innerText(), /batch-52[\s\S]*Supported → Withdrawn[\s\S]*intervention-50/);
    await recheck.getByText("Fixed conditions and rules", { exact: true }).press("Enter");
    assert.match(await recheck.innerText(), /anchor[\s\S]*0\.800 mm/);
    const exportReceipt = async (caseId) => {
      const downloadStarted = page.waitForEvent("download");
      await get("receipt-export").click();
      const download = await downloadStarted;
      assert(download.suggestedFilename().startsWith("dolphin-decision-receipt-" + caseId + "-"));
      return JSON.parse(await fs.readFile(await download.path(), "utf8"));
    };
    const exported = await exportReceipt("repair");
    assert.equal(exported.title, "Dolphin · Decision receipt");
    assert.equal(exported.original.decision.graph_version, 4);
    assert.equal(exported.recorded_recheck.later_graph_version, 5);
    assert.equal(exported.original.decision.outcome, "Repair");
    assert.equal(exported.recorded_recheck.checked_option.dose, .5);
    assert.equal(exported.recorded_recheck.revisions[0].evidence[0], "intervention-50");
    assert.equal(exported.later_planner_decision.outcome, "Defer");
    assert.deepEqual(exported.original, savedRepair);
    const savedRecheck = baseline.records.at(-1).rechecks[0];
    assert.deepEqual(exported.recorded_recheck, savedRecheck);
    assert.equal(requests.length - baseline.requests, 0, JSON.stringify(requests.slice(baseline.requests)));

    const afterReload = await go();
    await repairStop.press("Enter");
    await get("receipt-open").press("Enter");
    assert.equal(await receipt.innerText(), before);
    await get("recheck-open").click();
    assert.equal(await recheck.innerText(), check);
    await page.keyboard.press("Escape");
    const verifyNoOverflow = async () => {
      assert.deepEqual(await page.evaluate(() => {
        const receipt = document.getElementById("receipt");
        return {
          pageOverflows: document.documentElement.scrollWidth > innerWidth,
          receiptOverflows: receipt.open && receipt.scrollWidth > receipt.clientWidth,
        };
      }), { pageOverflows: false, receiptOverflows: false });
    };
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 720 });
      await verifyNoOverflow();
      const claim = page.locator(".claim");
      assert.equal(await claim.evaluate((item) => getComputedStyle(item).position), "static");
      assert((await claim.boundingBox()).y > (await page.locator("[data-bridge]").boundingBox()).y);
      await get("receipt-open").press("Enter");
      await targetChecks.press("Enter");
      await verifyNoOverflow();
      assert(await targetCheckTable.isVisible());
      if (width === 320) {
        await targetCheckTable.evaluate((table) => table.scrollIntoView({ block: "center" }));
        const table = await targetCheckTable.boundingBox();
        const header = await page.locator("#receipt .receipt-header").boundingBox();
        const footer = await page.locator("#receipt .receipt-tools").boundingBox();
        assert(table.y >= header.y + header.height && table.y + table.height <= footer.y);
        await screenshot("edge-rc2-mobile-target-checks.png");
      }
      await targetChecks.press("Enter");
      await get("recheck-open").press("Enter");
      await verifyNoOverflow();
      assert((await recheck.boundingBox()).y >= (await receipt.boundingBox()).y + (await receipt.boundingBox()).height);
      if (width === 320) await screenshot("edge-mobile-receipt.png");
      for (const summary of await get("receipt").locator("summary").all()) await summary.press("Enter");
      assert.equal(await receipt.locator("table:not(.target-check-table)").isVisible(), true);
      assert(await targetCheckTable.isVisible());
      assert.match(await receipt.innerText(), /0\.739 to 0\.749 mm/);
      await verifyNoOverflow();
      await page.keyboard.press("Escape");
    }
    assert.equal(requests.length - afterReload.requests, 0, JSON.stringify(requests.slice(afterReload.requests)));

    await page.setViewportSize({ width: 1280, height: 720 });
    const switchTo = async (caseId) => {
      const beforeSwitch = requests.length;
      const loaded = page.waitForResponse((response) => response.url().endsWith(replayUrl(caseId)));
      await get("investigation").selectOption(caseId);
      const response = await loaded;
      assert(response.ok());
      await page.locator("#workspace:not([inert])").waitFor();
      await page.locator("#investigation:enabled").waitFor();
      assert.deepEqual(requests.slice(beforeSwitch), [base + replayUrl(caseId)]);
      assert.equal(await page.locator("dialog[open]").count(), 0);
      assert.equal(await page.locator(".inspector").isVisible(), false);
      assert.equal(await page.locator("[data-bay-marker]").getAttribute("aria-pressed"), "false");
      assert.equal(await receipt.textContent(), "");
      assert.equal(await get("link-detail").textContent(), "");
      return { requests: requests.length, records: await response.json() };
    };

    await get("inspect-bay").press("Enter");
    assert.match(await page.locator("[data-inspector-content]").innerText(), /0\.928 ± 0\.001 mm/);
    const sensorLoaded = await switchTo("sensor");
    await verifyState("Cannot assess", /Unresolved$/);
    await get("advance").press("Enter");
    await verifyState("Correct sensor · dose 1.00", /Unresolved$/);
    assert.match(await get("dose-quantity").innerText(), /sensor discrepancy.*mm/);
    assert.deepEqual(await page.locator(".target-line").allTextContents(), ["Target −0.040 mm", "Target +0.040 mm"]);
    assert.match(await page.locator('.dose-row[data-dose="0.5"]').innerText(), /0\.105 mm\s+Misses target/);
    const selectedDose = page.locator('.dose-row[data-dose="1"]');
    assert.match(await selectedDose.innerText(), /0\.015 mm\s+Qualifies/);
    assert.equal(await selectedDose.locator(".dose-interval").getAttribute("title"), "-0.005 to 0.015 mm");
    const sensorEdge = page.locator('.graph-edge[data-action="sensor_correction"][data-dose="1"]');
    assert.match(await sensorEdge.innerText(), /Supported/);
    await screenshot("edge-sensor-correction.png");
    await sensorEdge.press("Enter");
    assert.match(await get("link-detail").innerText(), /primary minus independent displacement[\s\S]*intervention-20/);
    await page.keyboard.press("Escape");
    await get("inspect-bay").press("Enter");
    assert.match(await page.locator("[data-inspector-content]").innerText(), /0\.706 ± 0\.001 mm/);
    await page.getByRole("button", { name: "Close component inspector" }).click();
    await get("receipt-open").press("Enter");
    assert.match(await receipt.innerText(), /Sensor correction[\s\S]*Modeled sensor discrepancy · -0\.005 to 0\.015 mm/);
    assert.equal(await targetChecks.count(), 0);
    assert.equal(await get("recheck-open").isVisible(), false);
    const sensorExport = await exportReceipt("sensor");
    assert.equal(sensorExport.investigation, "sensor");
    assert.deepEqual(sensorExport.original, sensorLoaded.records.find(({ decision }) => decision?.outcome === "Correct sensor"));
    assert.equal(sensorExport.recorded_recheck, null);
    await page.keyboard.press("Escape");
    await get("advance").press("Enter");
    await verifyState("Correct sensor · dose 1.00", /No support$/);
    assert.equal(requests.length, sensorLoaded.requests);

    const repairLoaded = await switchTo("repair");
    await verifyState("Cannot assess", /Unresolved$/);
    await repairStop.press("Enter");
    await get("receipt-open").press("Enter");
    assert.equal(await receipt.innerText(), before);
    await get("recheck-open").press("Enter");
    assert.deepEqual(await exportReceipt("repair"), exported);
    assert.equal(requests.length, repairLoaded.requests);
    assert.deepEqual(errors, []);
    console.log(graphics + ": both investigations, receipt export/reload, 0 requests between case loads");
  } finally {
    await browser.close();
  }
}

walkthrough().catch((error) => { console.error(error); process.exitCode = 1; });
