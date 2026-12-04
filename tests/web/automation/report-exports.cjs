const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");
const base = new URL(process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000");
const api = new URL(process.env.CROWDMIND_API_URL || "http://127.0.0.1:8000");

for (const address of [base, api]) {
  assert.match(address.origin, /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/);
}

async function download(page, format) {
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: `Download ${format.toUpperCase()}` }).click(),
  ]);
  assert.match(file.suggestedFilename(), new RegExp(`^crowd-mind-[a-f0-9-]{36}\\.${format}$`));
  return readFile(await file.path());
}

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 375, height: 900 }, acceptDownloads: true });
    await page.goto(base.href);
    for (const [field, value] of Object.entries({
      name: "Lunchbox Export", description: "A weekday lunch subscription for office teams",
      target_customer: "Office workers in Pune", price_inr: "1799",
    })) await page.locator(`[name=${field}]`).fill(value);
    const [admitted] = await Promise.all([
      page.waitForResponse((response) => response.url() === new URL("/simulate", api).href
        && response.request().method() === "POST"),
      page.getByRole("button", { name: "Run simulation" }).click(),
    ]);
    const { runId } = await admitted.json();
    await page.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal((await download(page, "pdf")).subarray(0, 5).toString(), "%PDF-");
    const csv = (await download(page, "csv")).toString("utf8");
    assert.match(csv, /persona_id,name,initial_vote,final_vote/);
    assert.equal(csv.trim().split("\r\n").length, 6);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);

    const response = await page.request.post(new URL(`/runs/${runId}/share`, api).href);
    assert.equal(response.status(), 201, "set a synthetic REPORT_SHARE_SECRET on the loopback mock");
    const share = new URL("/share", base);
    share.hash = (await response.json()).token;
    const publicPage = await browser.newPage();
    await publicPage.goto(share.href);
    await publicPage.getByRole("heading", { name: "Purchase intent" }).waitFor();
    assert.equal(await publicPage.getByRole("button", { name: /Download (PDF|CSV)/ }).count(), 0);
    console.log("Owner PDF and five-row CSV downloaded. Shared report has no downloads.");
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
