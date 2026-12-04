// Run with the local Playwright installation and an existing AI-01 replay server.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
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
    const verifyState = async (outcome, link) => {
      assert.equal(await get("outcome").textContent(), outcome);
      assert.match(await get("link-state").textContent(), link);
    };
    const go = async () => {
      const initialRequests = requests.length;
      assert((await page.goto(base + "/ai01")).ok());
      await page.locator(`[data-bridge][data-renderer="${webgl ? "webgl" : "canvas"}"]`).waitFor();
      await page.locator("#workspace:not([inert])").waitFor();
      await page.waitForLoadState("networkidle");
      assert.equal(requests.slice(initialRequests).filter((url) => url.endsWith("/api/ai01/replay")).length, 1);
      return requests.length;
    };

    const baseline = await go();
    await verifyState("Cannot assess", /^Unresolved/);
    for (const id of ["outcome", "advance", "stops"]) {
      const box = await get(id).boundingBox();
      assert(box.y >= 0 && box.y + box.height < 720, id + " must be onscreen");
    }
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
    await page.getByRole("button", { name: "Close component inspector" }).click();
    await get("inspect-bay").press("Enter");
    assert.equal(await page.locator("[data-bay-marker]").getAttribute("aria-pressed"), "true");
    await page.getByRole("button", { name: "Close component inspector" }).click();

    await get("advance").click();
    await verifyState("Repair", /^Supported/);
    assert.match(await get("decision-context").textContent(), /v4.*Historical decision.*Latest: Defer/);
    assert.match(await get("target").textContent(), /0\.800 mm/);
    assert.match(await get("dose-summary").innerText(), /Upper bound · 0\.749 mm\s+Qualifies/);
    await page.getByRole("button", { name: "0.25", exact: true }).click();
    assert.match(await get("dose-summary").innerText(), /Upper bound · 0\.869 mm\s+Does not qualify/);
    assert.equal(await get("outcome").textContent(), "Repair");
    await page.getByRole("button", { name: "0.50", exact: true }).press("Space");
    assert.match(await get("dose-summary").innerText(), /Upper bound · 0\.749 mm/);
    await get("link").click();
    assert.match(await get("link-detail").innerText(), /independent displacement[\s\S]*intervention-40/);
    await get("advance").click();
    await verifyState("Defer", /^Withdrawn/);
    assert.match(await get("link-detail").innerText(), /intervention-50/);

    const repairStop = page.getByRole("button", { name: /Matched intervention evidence/ });
    await repairStop.press("Enter");
    await verifyState("Repair", /^Supported/);
    await get("receipt-open").press("Enter");
    const receipt = get("original-receipt");
    const before = await receipt.innerText();
    assert.match(before, /Recommended at the time · Superseded by later evidence/);
    assert.match(before, /Recorded reason\s+Lowest worst-case loss/);
    assert.match(before, /What could change this decision\?/);
    await get("recheck-open").click();
    assert.equal(await receipt.innerText(), before);
    const check = await get("recheck").innerText();
    assert.match(check, /Repair · dose 0\.50\s+Same dose no longer qualifies/);
    assert.match(check, /Graph · v4 → v5[\s\S]*batch-52[\s\S]*anchor[\s\S]*0\.800 mm/);
    assert.match(check, /Modeled independent displacement · Unavailable/);
    assert.match(check, /batch-52 · intervention-50/);
    assert.match(check, /Supported → Withdrawn[\s\S]*Later planner recommendation\s+Defer/);
    if (capture) await page.screenshot({ path: capture });
    const downloadStarted = page.waitForEvent("download");
    await get("receipt-export").click();
    const download = await downloadStarted;
    const exported = JSON.parse(await fs.readFile(await download.path(), "utf8"));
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
