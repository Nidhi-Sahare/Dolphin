/* Use a local Edge installation and a server with the four fresh cases below. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8765";
const noWebGL = process.env.CAUSALTWIN_NO_WEBGL === "1";
const cases = [
  ["bay-defer", "0.88", "0.0035", "Defer", "measured target response conflicts with mechanical models"],
  ["bay-unchanged", "0.8075", "0.0035", "Recommendation unchanged", "The synthetic pilot is compatible under the declared protocol and repair passes the modeled checks"],
  ["bay-invalid", "unreadable", "0.0035", "Cannot assess", "pilot after displacement must be a finite number"],
  ["bay-missing", "", "0.0035", "Cannot assess", "pilot after displacement is missing"],
];

async function checkLedger(browser, [name, reading, uncertainty, outcome, reason], index) {
  const viewport = [{width: 1366, height: 768}, {width: 1280, height: 720}, {width: 390, height: 844}][index % 3];
  const page = await browser.newPage({ viewport, reducedMotion: index === 0 ? "no-preference" : "reduce" });
  const errors = [];
  const requests = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => requests.push(request.url()));
  const hold = Promise.withResolvers();
  await page.route("**/api/decision-history/run", async (route) => {
    await hold.promise;
    await route.continue();
  });
  try {
    const url = `${base}/decision-history?case=${name}`;
    assert((await page.goto(url)).ok());
    const original = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Original decision" }) });
    const originalHTML = await original.evaluate((node) => node.outerHTML);
    const originalId = await original.getAttribute("id");
    const originalNode = await original.elementHandle();
    assert.equal(await original.locator("[data-outcome]").textContent(), "Repair");
    const fork = page.locator("[data-fork]");
    const scene = fork.locator("[data-fork-details]");
    const sceneOutcome = scene.locator("[data-fork-outcome]");
    assert.equal(await sceneOutcome.textContent(), "Repair");
    if (viewport.width < 1280) await fork.locator("[data-fork-viewport]").scrollIntoViewIfNeeded();
    await fork.locator(`[data-fork-viewport][data-renderer='${noWebGL ? "canvas" : "webgl"}']`).waitFor();
    await fork.locator(`[data-fork-viewport][data-drawn-stage="${originalId}"]`).waitFor();
    const chart = scene.getByRole("region", {name: "Modeled action ranges"});
    const initialPlot = await chart.innerText();
    assert.deepEqual(await chart.locator(".range-row b").allTextContents(), ["Repair", "Correct sensor", "Defer"]);
    assert.equal(await chart.locator(".range-bar:not([hidden])").count(), 3);
    assert.equal(await chart.locator(".pilot-rail").count(), 0);
    if (viewport.width >= 1280) {
      for (const item of [sceneOutcome, scene.locator(".fork-explanation"), chart]) {
        const box = await item.boundingBox();
        assert(box.y >= 0 && box.y + box.height <= viewport.height);
      }
      assert(await chart.locator(".range-row").evaluateAll(rows => rows.every(row => {
        const [label, track, value] = [...row.children].map(el => el.getBoundingClientRect());
        return label.right < track.left && track.right < value.left && row.scrollWidth <= row.clientWidth;
      })));
    }
    assert.equal(await scene.locator('[data-compatible="true"]').count(), 1);
    const boundaries = await page.getByRole("complementary", { name: "Claim boundaries" }).textContent();
    assert.match(boundaries, /The measurements are synthetic and the geometry is illustrative\. The causal model is fixed\. The evidence covers the pilot only\./);

    const beforeDraft = requests.length;
    await page.getByLabel("Inspect component").selectOption("BR-PR-01-A");
    await fork.locator('[data-component="BR-PR-01-A"]').waitFor();
    assert.match(await fork.locator("[data-bridge-note]").textContent(), /No modeled evidence for this component/);
    await page.getByLabel("Corrected reading").fill(reading);
    await page.getByLabel("Uncertainty per reading").fill(uncertainty);
    assert.equal(await chart.innerText(), initialPlot);
    assert.equal(requests.length, beforeDraft);
    await page.getByRole("button", { name: "Reassess", exact: true }).click();
    await page.getByText("Reassessment pending.", { exact: true }).waitFor();
    await page.locator(".ledger-delta caption", { hasText: "What changed" }).waitFor();
    await page.getByRole("heading", { name: "Successor decision" }).waitFor({ state: "detached" });
    assert.equal(await sceneOutcome.textContent(), "Reassessment pending");
    assert.equal(await chart.locator(".range-bar").count(), 0);
    assert.equal(await original.evaluate((node) => node.outerHTML), originalHTML);
    hold.resolve();

    const successor = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Successor decision" }) });
    await successor.getByText(outcome, { exact: true }).waitFor();
    assert.equal(await successor.locator("[data-reason]").textContent(), reason);
    assert.equal(await successor.locator(".planner-words p").first().textContent(), "In the planner's own words");
    assert.equal(await sceneOutcome.textContent(), outcome);
    assert.equal(await scene.locator("[data-fork-reason]").textContent(), reason);
    if (outcome === "Cannot assess") assert.equal(await scene.locator("[data-fork-reason]").textContent(), reason);
    if (outcome === "Defer") assert.equal(await scene.locator('[data-compatible="true"]').count(), 0);
    if (outcome === "Defer") assert.match(await page.locator("[data-successor]").textContent(), /0\.8066 → 0\.8800 mm/);
    assert.equal(await original.evaluate((node, initial) => node === initial, originalNode), true);
    assert.equal(await original.evaluate((node) => node.outerHTML), originalHTML);

    const afterRun = requests.length;
    const slider = fork.getByRole("slider", { name: "Recorded timeline" });
    await slider.focus();
    await slider.press("Home");
    assert.equal(await sceneOutcome.textContent(), "Repair");
    assert.equal(await fork.getAttribute("data-stage"), originalId);
    assert.equal(await chart.innerText(), initialPlot);
    assert.match(await scene.locator("[data-record-context]").textContent(), /Viewing earlier record.*Latest decision:/);
    await fork.locator('[data-component="bay"]').waitFor();
    await slider.press("End");
    assert.equal(await sceneOutcome.textContent(), outcome);
    await successor.getByRole("link", { name: /^Based on decision / }).click();
    assert.equal(new URL(page.url()).hash, `#${originalId}`);
    await page.getByRole("navigation", { name: "Select a record" }).getByRole("link", { name: "Corrected reading" }).click();
    assert.equal(new URL(page.url()).hash, "#correction-2");
    await fork.locator('[data-fork-details] [data-fork-outcome]', { hasText: "Correction recorded" }).waitFor();
    assert.equal(await sceneOutcome.textContent(), "Correction recorded");
    const finalId = await successor.getAttribute("id");
    await page.locator(`.ledger-index a[href="#${finalId}"]`).click();
    assert.equal(new URL(page.url()).hash, `#${finalId}`);
    assert.equal(requests.length, afterRun);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert(requests.every((url) => new URL(url).origin === new URL(base).origin));
    assert.deepEqual(errors, []);
  } finally {
    hold.resolve();
    await page.close();
  }
}

async function checkGraphicsFailure(browser) {
  const page = await browser.newPage();
  await page.addInitScript(() => {
    HTMLCanvasElement.prototype.getContext = () => { throw new Error("Graphics unavailable"); };
  });
  try {
    assert((await page.goto(`${base}/decision-history?case=bay-a`)).ok());
    await page.getByText("Bridge view unavailable. Recorded ranges remain visible.").waitFor();
    assert.equal(await page.locator(".range-bar:not([hidden])").count(), 3);
    assert.equal(await page.locator("[data-fork-outcome]").textContent(), "Repair");
    assert(await page.getByRole("button", { name: "Reassess" }).isEnabled());
    await page.getByRole("link", { name: "Original decision" }).click();
    assert(new URL(page.url()).hash.startsWith("#decision-"));
    await page.getByLabel("Corrected reading").fill("0.88");
    await page.getByRole("button", {name: "Reassess", exact: true}).click();
    await page.locator("[data-fork-outcome]", {hasText: "Defer"}).waitFor();
    assert.equal(await page.locator(".range-bar:not([hidden])").count(), 3);
  } finally {
    await page.close();
  }
}

async function checkHistoryFirst(browser) {
  const page = await browser.newPage();
  try {
    const navigation = page.getByRole("navigation", { name: "Main navigation" });
    const firstLink = navigation.getByRole("link").first();
    for (const path of ["/transfer", "/investigation"]) {
      assert((await page.goto(`${base}${path}`)).ok());
      assert.equal(await firstLink.textContent(), "Decision history");
    }
    await firstLink.click();
    await page.getByRole("heading", { name: "The Fork" }).waitFor();
    assert.equal(new URL(page.url()).pathname, "/");
    assert.equal(await firstLink.getAttribute("aria-current"), "page");
    assert(await page.getByRole("complementary", { name: "Claim boundaries" }).isVisible());
  } finally {
    await page.close();
  }
}

async function checkContextLoss(browser) {
  const page = await browser.newPage();
  try {
    assert((await page.goto(`${base}/decision-history?case=bay-a`)).ok());
    await page.locator('[data-fork-viewport][data-renderer="webgl"][data-drawn-stage]').waitFor();
    await page.locator('[data-fork-bridge]').dispatchEvent("webglcontextlost");
    await page.locator('[data-fork-viewport][data-renderer="canvas"][data-drawn-stage]').waitFor();
    assert.equal(await page.locator("[data-fork-outcome]").textContent(), "Repair");
  } finally {
    await page.close();
  }
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CAUSALTWIN_CHROMIUM || undefined,
    args: noWebGL ? ["--disable-webgl"] : ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"] });
  try {
    await checkHistoryFirst(browser);
    for (const [index, demo] of cases.entries()) await checkLedger(browser, demo, index);
    if (!noWebGL) await checkContextLoss(browser);
    await checkGraphicsFailure(browser);
    console.log(`Fork and ledger passed in Edge (${noWebGL ? "Canvas" : "WebGL"}): all four outcomes, pending, exact reasons, read-only scrubbing and graphics failure isolation.`);
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
