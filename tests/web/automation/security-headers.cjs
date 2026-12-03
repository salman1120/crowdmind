const assert = require("node:assert/strict");
const { chromium, firefox, webkit } = require("playwright");

const base = process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000";
const engine = { chromium, firefox, webkit }[process.argv[2] || "chromium"];

(async () => {
  const browser = await engine.launch();
  try {
    const page = await browser.newPage();
    const violations = [];
    await page.exposeFunction("recordViolation", (directive) => violations.push(directive));
    await page.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (event) => {
        window.recordViolation(event.effectiveDirective);
      });
    });
    await page.route("https://challenges.cloudflare.com/**", (route) => route.fulfill({
      contentType: "application/javascript",
      body: 'window.turnstile = { render: (_, opts) => { opts.callback("test-token"); return "test"; }, remove() {} };',
    }));

    const responses = [];
    for (let i = 0; i < 2; i++) {
      const response = await page.goto(base);
      assert.equal(response.status(), 200);
      const headers = response.headers();
      const policy = headers["content-security-policy"];
      const scriptPolicy = policy.split("; ").find((entry) => entry.startsWith("script-src "));
      const nonce = scriptPolicy.match(/'nonce-([^']+)'/)[1];
      assert.doesNotMatch(scriptPolicy, /unsafe-inline|unsafe-eval/);
      assert.match(policy, /frame-ancestors 'none'/);
      assert.equal(headers["x-frame-options"], "DENY");
      assert.equal(headers["referrer-policy"], "no-referrer");
      const scripts = await page.locator("script:not([src])").evaluateAll((nodes) => nodes.map((node) => node.nonce));
      assert.ok(scripts.length > 0);
      assert.ok(scripts.every((value) => value === nonce));
      responses.push(nonce);
    }
    assert.notEqual(responses[0], responses[1]);
    await page.getByRole("button", { name: "Send code", exact: true }).and(page.locator(":enabled")).waitFor();
    await page.getByRole("link", { name: "Privacy" }).click();
    await page.waitForURL("**/privacy");
    assert.deepEqual(violations, []);
    console.log(`${process.argv[2] || "chromium"} production CSP, hydration, challenge script, and navigation passed`);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
