const assert = require("node:assert/strict");
const { chromium, firefox, webkit } = require("playwright");

const base = "http://127.0.0.1:3124";
const api = "http://127.0.0.1:8124";
const auth = "http://127.0.0.1:8125";
const headers = {
  "access-control-allow-origin": base,
  "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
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

async function checkViewport(browser, width, tabKey) {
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
    const runId = "8d61b76c-1458-47f2-8c3b-1497d3ab6c4d";
    const history = await mockRequest(page, api + "/runs?limit=8", 1, { json: { items: [{
      id: runId, idea_name: "Archived lunch report", status: "succeeded", created_at: "2026-09-01T00:00:00Z",
    }] } });
    const source = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
    await page.route(api + "/runs/" + runId, route => route.fulfill({ headers, json: {
      status: "succeeded", current_step: "done", progress: 100, result: {
        buyPercent: 100, confidence_range: { low_percent: 43, high_percent: 100 },
        customers: [{ name: "Tara", decision: "BUY", reason: "Convenient lunch delivery.",
          citation: { quote: null, video_url: source, is_fixture: false } }],
      },
    } }));
    const quota = await mockRequest(page, api + "/runs/quota", 1, {
      json: { limit: 3, remaining: 3, next_slot_in_seconds: null },
    });
    const logout = await mockRequest(page, auth + "/auth/v1/logout?scope=global", 0, { status: 204 });

    await page.goto(base, { waitUntil: "commit" });
    await checkRetry(page, page.getByRole("button", { name: "Retry loading history" }), history, 1,
      "Couldn’t load your run history.", "Archived lunch report");
    await checkRetry(page, page.getByRole("button", { name: "Check again" }), quota, 1,
      "We couldn’t check your allowance.", "3 of 3 left");
    await page.getByRole("button", { name: /^Archived lunch report/ }).click();
    const link = page.getByRole("link", { name: /^View on YouTube/ });
    await link.waitFor();
    assert.equal(await link.getAttribute("href"), source);
    assert.equal(await page.locator(".customer blockquote").count(), 0);

    let deletes = 0;
    await page.route(api + "/v1/runs/" + runId, route => {
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      assert.equal(route.request().method(), "DELETE");
      deletes += 1;
      return deletes === 1 ? route.fulfill({ status: 409, headers, json: { error: {
        code: "RUN_IN_PROGRESS", message: "This simulation is still running. Try deleting it again shortly.",
      } } }) : route.fulfill({ status: 204, headers });
    });
    await page.route(api + "/runs?limit=8", route => route.fulfill({ headers, json: { items: [] } }));
    const remove = page.getByRole("button", { name: "Delete Archived lunch report" });
    assert.equal(await remove.innerText(), "");
    assert.equal(await remove.locator("svg[aria-hidden=true]").count(), 1);
    const hitArea = await remove.boundingBox();
    assert.ok(hitArea.width >= 44 && hitArea.height >= 44);
    await remove.focus();
    await page.keyboard.press("Enter");
    const confirmation = page.getByRole("dialog", { name: "Delete this simulation?" });
    await confirmation.waitFor();
    const cancel = confirmation.getByRole("button", { name: "Cancel" });
    assert.equal(await cancel.evaluate(el => el === document.activeElement), true);
    await page.keyboard.press(tabKey);
    await page.keyboard.press(`Shift+${tabKey}`);
    assert.deepEqual(await cancel.evaluate(el => {
      const style = getComputedStyle(el);
      return [el === document.activeElement, style.outlineWidth, style.outlineStyle, style.outlineColor];
    }), [true, "2px", "solid", "rgb(84, 81, 106)"]);
    await page.keyboard.press("Escape");
    await confirmation.waitFor({ state: "hidden" });
    assert.equal(deletes, 0);
    await remove.click();
    const confirm = confirmation.getByRole("button", { name: "Delete simulation" });
    await confirm.click();
    await confirmation.getByRole("alert").waitFor();
    await confirm.click();
    await page.getByText("Your runs will appear here.").waitFor();
    assert.equal(deletes, 2);
    await page.getByText("3 of 3 left").waitFor();
    await checkRetry(page, page.getByRole("button", { name: /^Sign(ing)? out/ }), logout, 0,
      "Couldn’t sign out. Try again.", "Send code");
    await page.getByRole("link", { name: "Privacy", exact: true }).click();
    await page.getByRole("heading", { name: "How long we keep data" }).waitFor();
    await page.getByText(/We keep your runs and reports until you delete them\./).waitFor();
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
      // Safari uses Option-Tab to visit buttons with its default keyboard settings.
      const tabKey = name === "WebKit" ? "Alt+Tab" : "Tab";
      for (const width of [1280, 375]) await checkViewport(browser, width, tabKey);
      console.log(name, browser.version(), "passed keyboard retry, null citation, and delete checks at 1280 px and 375 px");
    } finally {
      await browser.close();
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
