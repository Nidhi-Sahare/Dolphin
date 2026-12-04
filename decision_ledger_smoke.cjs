/* Use a local Edge installation and a server with the four fresh cases below. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8765";
const cases = [
  ["bay-defer", "0.88", "0.0035", "Defer", "measured target response conflicts with mechanical models"],
  ["bay-unchanged", "0.8075", "0.0035", "Recommendation unchanged", "The synthetic pilot is compatible under the declared protocol and repair passes the modeled checks"],
  ["bay-invalid", "unreadable", "0.0035", "Cannot assess", "pilot after displacement must be a finite number"],
  ["bay-missing", "", "0.0035", "Cannot assess", "pilot after displacement is missing"],
];

async function checkLedger(browser, [name, reading, uncertainty, outcome, reason], index) {
  const viewport = index % 2 ? { width: 390, height: 844 } : { width: 1280, height: 850 };
  const page = await browser.newPage({ viewport, reducedMotion: "reduce" });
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
    assert.equal(await page.locator("canvas").count(), 0);
    assert.deepEqual(await page.getByRole("complementary", { name: "Claim boundaries" }).getByRole("listitem").allTextContents(),
      ["Synthetic measurements", "Illustrative geometry", "Fixed causal model", "Pilot evidence only"]);

    await page.getByLabel("Corrected reading").fill(reading);
    await page.getByLabel("Uncertainty per reading").fill(uncertainty);
    await page.getByRole("button", { name: "Reassess", exact: true }).click();
    await page.getByText("Reassessment pending.", { exact: true }).waitFor();
    await page.getByText("Evidence delta", { exact: true }).waitFor();
    await page.getByRole("heading", { name: "Successor decision" }).waitFor({ state: "detached" });
    assert.equal(await original.evaluate((node) => node.outerHTML), originalHTML);
    hold.resolve();

    const successor = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Successor decision" }) });
    await successor.getByText(outcome, { exact: true }).waitFor();
    assert.equal(await successor.locator("[data-reason]").textContent(), reason);
    assert.equal(await original.evaluate((node, initial) => node === initial, originalNode), true);
    assert.equal(await original.evaluate((node) => node.outerHTML), originalHTML);

    const afterRun = requests.length;
    await successor.getByRole("link", { name: /^Based on decision / }).click();
    assert.equal(new URL(page.url()).hash, `#${originalId}`);
    await page.getByRole("navigation", { name: "Select a record" }).getByRole("link", { name: "Correction 2" }).click();
    assert.equal(new URL(page.url()).hash, "#correction-2");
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

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CAUSALTWIN_CHROMIUM || undefined,
    args: process.env.CAUSALTWIN_NO_WEBGL === "1" ? ["--disable-webgl"] : [] });
  try {
    for (const [index, demo] of cases.entries()) await checkLedger(browser, demo, index);
    console.log("Ledger passed in Edge: all four outcomes, pending, exact reasons, original record and read-only selection.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
