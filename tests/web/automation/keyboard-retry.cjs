const assert = require("node:assert/strict");
const { chromium, firefox, webkit } = require("playwright");

const base = "http://127.0.0.1:3124";
const api = "http://127.0.0.1:8124";
const auth = "http://127.0.0.1:8125";
const headers = {
  "access-control-allow-origin": base,
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "authorization, apikey, content-type, x-client-info, x-supabase-api-version",
};
const browsers = {
  Chrome: [chromium, { channel: "chromium" }],
  Firefox: [firefox, {}],
  WebKit: [webkit, {}],
  Edge: [chromium, { channel: "msedge" }],
};

async function mockRequest(page, url, initialFailures, success) {
  let requests = 0;
  let releaseFailure;
  const pendingFailure = new Promise(resolve => { releaseFailure = resolve; });
  await page.route(url, async route => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    requests += 1;
    if (requests <= initialFailures) return route.fulfill({ status: 503, headers, json: {} });
    if (requests === initialFailures + 1) {
      await pendingFailure;
      return route.fulfill({ status: 503, headers, json: {} });
    }
    return route.fulfill({ headers, ...success });
  });
  return { requests: () => requests, releaseFailure };
}

async function checkRetry(page, button, request, initialFailures, errorText, successText) {
  await button.waitFor();
  try {
    await button.focus();
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.activeElement?.getAttribute("aria-disabled") === "true");
    await page.keyboard.press("Space");
    request.releaseFailure();
    await page.getByText(errorText, { exact: true }).waitFor();
    assert.equal(await button.evaluate(el => el === document.activeElement), true);
    assert.equal(await button.getAttribute("aria-disabled"), "false");
    assert.equal(request.requests(), initialFailures + 1);

    await page.keyboard.press("Space");
    await page.getByText(successText, { exact: true }).waitFor();
    assert.equal(request.requests(), initialFailures + 2);
  } finally {
    request.releaseFailure();
  }
}

async function checkViewport(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  try {
    // Seed a browser-only session. All API and auth requests are intercepted.
    const user = { id: "keyboard-user", email: "keyboard@example.test", aud: "authenticated" };
    const expires_at = Math.floor(Date.now() / 1000) + 3600;
    const payload = Buffer.from(JSON.stringify({ sub: user.id, exp: expires_at })).toString("base64url");
    await page.addInitScript(session => {
      localStorage.setItem("sb-127-auth-token", JSON.stringify(session));
    }, { user, expires_at, access_token: `e30.${payload}.dGVzdA`, refresh_token: "test-refresh" });
    await page.route(api + "/health", route => route.fulfill({ headers, json: { status: "ok" } }));
    const history = await mockRequest(page, api + "/runs?limit=8", 1, { json: { items: [] } });
    const quota = await mockRequest(page, api + "/runs/quota", 1, {
      json: { limit: 3, remaining: 3, next_slot_in_seconds: null },
    });
    const logout = await mockRequest(page, auth + "/auth/v1/logout?scope=global", 0, { status: 204 });

    await page.goto(base, { waitUntil: "commit" });
    await checkRetry(page, page.getByRole("button", { name: "Retry loading history" }), history, 1,
      "Couldn’t load your run history.", "Your runs will appear here.");
    await checkRetry(page, page.getByRole("button", { name: "Check again" }), quota, 1,
      "We couldn’t check your allowance.", "3 of 3 left");
    await checkRetry(page, page.getByRole("button", { name: /^Sign(ing)? out/ }), logout, 0,
      "Couldn’t sign out. Try again.", "Send code");
  } finally {
    await page.close();
  }
}

(async () => {
  const supplied = process.argv.slice(2);
  for (const name of supplied.length ? supplied : Object.keys(browsers)) {
    const [engine, options] = browsers[name];
    const browser = await engine.launch(options);
    try {
      for (const width of [1280, 375]) await checkViewport(browser, width);
      console.log(name, browser.version(), "passed keyboard failure and retry at 1280 px and 375 px");
    } finally {
      await browser.close();
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
