const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const enabled = process.argv[2] === "enabled";
const base = new URL(process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000");
assert.match(base.origin, /^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d+)?$/);
const secrets = ["private-idea", "private-csv", "private-auth", "founder@example.test", "private-user-id"];

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    const envelopes = [];
    await page.route("https://sentry.example.test/**", async (route) => {
      const body = route.request().postData();
      if (body) envelopes.push(body);
      await route.fulfill({ status: 200, headers: { "Access-Control-Allow-Origin": "*" }, body: "{}" });
    });
    const response = await page.goto(base.href);
    const policy = response.headers()["content-security-policy"];
    if (policy) assert.equal(policy.includes("https://sentry.example.test"), enabled);
    await page.evaluate((privateValues) => {
      const error = new Error(privateValues.join(" "));
      window.dispatchEvent(new ErrorEvent("error", { error, message: error.message }));
    }, secrets);
    if (enabled) {
      await page.waitForTimeout(600);
      const event = envelopes.flatMap((body) => body.trim().split("\n"))
        .map((line) => JSON.parse(line)).find((entry) => entry.message === "UNCAUGHT_ERROR");
      assert.ok(event, "Sentry error envelope was emitted");
      assert.match(event.release, /^[a-f0-9]{40}$/);
      assert.equal(event.tags.release, event.release);
      assert.equal(event.tags.error_code, "UNCAUGHT_ERROR");
      for (const secret of secrets) assert.ok(envelopes.every((body) => !body.includes(secret)));
    } else {
      await page.waitForTimeout(600);
      assert.deepEqual(envelopes, []);
    }
    console.log(`Browser Sentry ${enabled ? "enabled and scrubbed" : "disabled"} check passed`);
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
