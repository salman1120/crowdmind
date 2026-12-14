const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");

const base = process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000";
const channel = process.env.CROWDMIND_BROWSER_CHANNEL;

async function checkDemo(browser, width) {
  const context = await browser.newContext({ viewport: { width, height: 900 } });
  try {
    const page = await context.newPage();
    const requests = [];
    const errors = [];
    await page.addInitScript(() => {
      window.demoNetworkAttempts = [];
      const note = (kind, url) => window.demoNetworkAttempts.push([kind, String(url)]);
      const fetchOriginal = window.fetch;
      window.fetch = (...args) => { note("fetch", args[0]); return fetchOriginal(...args); };
      const open = XMLHttpRequest.prototype.open;
      XMLHttpRequest.prototype.open = function (...args) {
        note("xhr", args[1]);
        return open.apply(this, args);
      };
    });
    page.on("request", (request) => {
      if (new URL(request.url()).origin !== new URL(base).origin ||
          ["fetch", "xhr", "websocket"].includes(request.resourceType())) requests.push(request.url());
    });
    page.on("pageerror", (error) => errors.push(error.message));
    const response = await page.goto(base + "/demo");
    assert.equal(response.status(), 200);
    assert.match(response.headers()["content-security-policy"] || "", /connect-src 'none'/);
    const options = page.getByRole("group", { name: "Recorded scenarios" });
    await options.getByText("Office lunch delivery").waitFor();
    assert.equal(await options.getByRole("radio").count(), 5);
    const pick = (title) => options.getByText(title, { exact: true }).click();
    await page.getByText("Demo — a recorded example. Sign in to run your own idea live.").waitFor();
    assert.equal(await page.getByLabel("Idea name").evaluate((input) => input.readOnly), true);
    const run = page.getByRole("button", { name: "Run simulation" });
    await run.click();
    await page.getByText(/Queued, 3 of 5/).waitFor();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal(await page.locator(".customer").count(), 5);
    assert.equal(await page.locator(".big-percent").textContent(), "40%");
    assert.equal(await page.getByRole("link", { name: /iBites/ }).getAttribute("href"), "https://ibites.in/daily-meal-subscription");
    for (const [format, signature] of [["PDF", /^%PDF-/], ["CSV", /^\uFEFFpersona_id,name,/]]) {
      const pendingDownload = page.waitForEvent("download");
      await page.getByRole("button", { name: `Download ${format}` }).click();
      const download = await pendingDownload;
      assert.match(await readFile(await download.path(), "utf8"), signature);
    }
    await page.getByRole("button", { name: "Share report" }).click();
    const publicUrl = await page.getByLabel("Public demo link").inputValue();
    assert.equal(new URL(publicUrl).searchParams.get("report"), "tiffin");
    assert.equal(await page.locator(".quote a").count(), 0);
    await page.getByRole("heading", { name: "Panel debate" }).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);

    await page.getByRole("button", { name: "Test this offer" }).click();
    await page.getByRole("heading", { name: "Offer comparison" }).waitFor();
    await pick("Premium fitness app");
    await run.click();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal(await page.locator(".big-percent").textContent(), "0%");

    await pick("Fitness research failure");
    await run.click();
    await page.getByRole("alert").getByText(/Not enough relevant comments/).waitFor();
    await pick("Fitness app with CSV");
    await page.getByText(/Sample CSV · fitness-feedback.csv/).click();
    await page.getByText(/Short sessions fit my mornings,2026/).waitFor();
    await run.click();
    await page.getByText("Your data", { exact: true }).first().waitFor();
    assert.equal(await page.locator("input[type=file]").count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    await pick("Emergency fund tutorial");
    await page.getByRole("button", { name: "Run learner panel" }).click();
    await page.getByRole("heading", { name: "Comprehension" }).waitFor();
    const history = page.getByRole("region", { name: "Run history" });
    assert.equal(await history.getByRole("listitem").count(), 6);
    await history.getByRole("button", { name: /Office lunch delivery, revised offer, complete/ }).click();
    await page.getByRole("heading", { name: "Offer comparison" }).waitFor();
    await history.getByRole("button", { name: "Remove Premium fitness app from history" }).click();
    assert.equal(await history.getByRole("listitem").count(), 5);
    assert.deepEqual(await page.evaluate(() => window.demoNetworkAttempts), []);
    assert.deepEqual(requests, []);
    assert.deepEqual(errors, []);
    await page.goto(publicUrl);
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal(await history.getByRole("listitem").count(), 0);
    assert.deepEqual(await page.evaluate(() => window.demoNetworkAttempts), []);
    assert.deepEqual(requests, []);
    console.log(`Demo passed at ${width}px with zero requests to the API or other services.`);
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch(channel ? { channel } : {});
  try {
    await Promise.all([1440, 390].map((width) => checkDemo(browser, width)));
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
