const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { chromium, firefox, webkit } = require("playwright");
const recordings = require("../../../src/web/data/demo-runs.json");

const base = process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000";
const channel = process.env.CROWDMIND_BROWSER_CHANNEL;
const engineName = process.argv[2] || "chromium";
const engine = { chromium, firefox, webkit }[engineName];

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
    assert.equal(await options.getByRole("radio").count(), Object.keys(recordings).length);
    const pick = (title) => options.getByText(title, { exact: true }).click();
    assert.equal(await page.getByText(/Recorded from a real live run on/).count(), 0);
    const footer = page.getByRole("navigation", { name: "Footer" });
    const privacy = footer.getByRole("link", { name: "Privacy" });
    const status = footer.getByRole("link", { name: "Status" });
    assert.equal(await privacy.getAttribute("href"), "/privacy");
    assert.equal(await status.getAttribute("href"), "/status");
    const privacyBox = await privacy.boundingBox();
    const statusBox = await status.boundingBox();
    assert.ok(privacyBox && statusBox && statusBox.x - privacyBox.x - privacyBox.width >= 12);
    const recordedValue = page.locator(".demo-inputs dd").filter({ hasText: recordings.tiffin.idea.target_customer });
    await recordedValue.click();
    assert.equal(await recordedValue.evaluate((value) => getComputedStyle(value).cursor), "default");
    assert.equal(await recordedValue.evaluate((value) => value.contains(document.activeElement)), false);
    assert.equal(await page.getByRole("textbox").count(), 0);
    const run = page.getByRole("button", { name: "Run simulation" });
    const formNotice = page.getByRole("note", { name: "Simulation accuracy" });
    await formNotice.waitFor();
    assert.equal(await formNotice.getAttribute("aria-live"), null);
    assert.equal(await formNotice.getByRole("link", { name: "About accuracy" }).getAttribute("href"), "/status#accuracy");
    await run.click();
    await page.getByText(/Queued, 3 of 5/).waitFor();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal(await page.locator(".report > :first-child").getAttribute("role"), "note");
    await page.getByText("This range reflects uncertainty within the simulated panel. Real customers may respond differently.").waitFor();
    assert.equal(await page.locator(".customer").count(), 5);
    assert.equal(await page.locator(".big-percent").textContent(), `${recordings.tiffin.result.buyPercent}%`);
    await page.getByText("The revised price fits 4 of 5 simulated budgets").waitFor();
    await page.getByText(/0 of 12 comments mention Pune. Use these excerpts as category feedback/).waitFor();
    assert.deepEqual(await page.locator(".customer .quote a").evaluateAll((links) => links.map((link) => link.href)),
      recordings.tiffin.result.customers.map((customer) => customer.citation.video_url));
    for (const [format, signature] of [["PDF", /^%PDF-/], ["CSV", /^\uFEFFpersona_id,name,/]]) {
      const pendingDownload = page.waitForEvent("download");
      await page.getByRole("button", { name: `Download ${format}` }).click();
      const download = await pendingDownload;
      assert.match(await readFile(await download.path(), "utf8"), signature);
    }
    await page.getByRole("button", { name: "Share report" }).click();
    const publicUrl = await page.getByLabel("Public demo link").inputValue();
    assert.equal(new URL(publicUrl).searchParams.get("report"), "tiffin");
    await page.getByRole("heading", { name: "Panel debate" }).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);

    if (recordings.tiffin.revised) {
      await page.getByRole("button", { name: "Test this offer" }).click();
      await page.getByRole("heading", { name: "Offer comparison" }).waitFor();
    }
    await pick("Premium fitness app");
    await run.click();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal(await page.locator(".big-percent").textContent(), `${recordings["fitness-low-intent"].result.buyPercent}%`);

    await pick("US fitness subscription");
    await page.getByText("Price (USD)", { exact: true }).waitFor();
    assert.equal(await page.getByText(/Price \(INR/).count(), 0);
    await run.click();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    const us = recordings["fitness-us"].result;
    assert.equal(await page.locator(".offer-price").textContent(), `$${us.report.better_offer.price_usd}`);
    assert.deepEqual(await page.locator(".customer .quote a").evaluateAll((links) => links.map((link) => link.href)),
      us.customers.map((customer) => customer.citation.video_url));
    await page.getByRole("button", { name: "Share report" }).click();
    assert.equal(new URL(await page.getByLabel("Public demo link").inputValue()).searchParams.get("report"), "fitness-us");

    await pick("Fitness run timeout");
    await run.click();
    await page.getByRole("alert").getByText(recordings["fitness-failure"].error.message).waitFor();
    await pick("Fitness app with CSV");
    await page.getByText(/Sample CSV · fitness-feedback.csv/).click();
    await page.getByText(/Short sessions fit my mornings,2026/).waitFor();
    await run.click();
    const privateEvidence = page.locator(".quote").filter({ hasText: "Your data" });
    await privateEvidence.first().waitFor();
    assert.equal(await privateEvidence.locator("a").count(), 0);
    assert.equal(await page.locator("input[type=file]").count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    await pick("Emergency fund tutorial");
    const lessonText = page.locator(".demo-inputs dd").first();
    await lessonText.click();
    assert.equal(await lessonText.evaluate((value) => value.contains(document.activeElement)), false);
    assert.equal(await page.getByRole("textbox").count(), 0);
    await page.getByRole("button", { name: "Run learner panel" }).click();
    await page.getByRole("heading", { name: "Comprehension" }).waitFor();
    const history = page.getByRole("region", { name: "Run history" });
    const expectedHistory = Object.keys(recordings).length + Number(Boolean(recordings.tiffin.revised));
    assert.equal(await history.getByRole("listitem").count(), expectedHistory);
    await history.getByRole("button", { name: "Office lunch delivery, complete" }).click();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    await history.getByRole("button", { name: "Remove Premium fitness app from history" }).click();
    assert.equal(await history.getByRole("listitem").count(), expectedHistory - 1);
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

async function checkPublicPages(browser, width) {
  const context = await browser.newContext({ viewport: { width, height: 900 } });
  try {
    const page = await context.newPage();
    await page.route((url) => url.pathname === "/status", (route) => {
      if (route.request().isNavigationRequest()) return route.continue();
      return route.fulfill({
        headers: { "access-control-allow-origin": "*" },
        json: {
          api_health: "ok", version: "preview", live_mode: true, active_runs: 0,
          max_active_runs: 5, runs_today_utc: 0, live_admissions_remaining: 15,
          workers_ai_configured: true, gemini_configured: true, gemini_healthy: true,
          models: [{ model: "openai/gpt-oss-120b", daily_token_percent: 28.6 }],
        },
      });
    });
    const footer = page.getByRole("navigation", { name: "Footer" });
    async function checkWidth() {
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    }
    await page.goto(base + "/");
    const demo = page.getByRole("link", { name: /Try the demo/ });
    await demo.waitFor();
    assert.equal(await page.locator('a[href="/demo"]').count(), 1);
    const signIn = page.getByText("Sign in with email", { exact: true });
    if (await signIn.count()) {
      assert.ok((await demo.boundingBox()).y < (await signIn.boundingBox()).y);
    }
    await checkWidth();
    await footer.getByRole("link", { name: "Status" }).click();
    await page.getByRole("heading", { name: "API operational" }).waitFor();
    await page.getByText("28.6% of free limit").waitFor();
    await page.getByRole("heading", { name: "About accuracy" }).waitFor();
    assert.equal(await footer.getByRole("link", { name: "Project comparison" }).getAttribute("href"),
      "https://github.com/salman1120/crowdmind/blob/main/docs/comparison.md");
    assert.ok(await page.locator("footer").evaluate((element) => element.getBoundingClientRect().bottom >= window.innerHeight - 1));
    await checkWidth();
    await footer.getByRole("link", { name: "Privacy" }).click();
    await page.getByRole("heading", { name: "Privacy", exact: true }).waitFor();
    await page.getByRole("navigation", { name: "On this page" }).getByRole("link", { name: "Delete a simulation" }).click();
    assert.equal(new URL(page.url()).hash, "#deletion");
    await checkWidth();
    console.log(`Signed-out entry, Privacy, Status and footer passed at ${width}px.`);
  } finally {
    await context.close();
  }
}

(async () => {
  assert.ok(engine, `Unknown browser engine: ${engineName}`);
  const browser = await engine.launch(channel ? { channel } : {});
  try {
    await Promise.all([1440, 390].map(async (width) => {
      await checkPublicPages(browser, width);
      await checkDemo(browser, width);
    }));
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
