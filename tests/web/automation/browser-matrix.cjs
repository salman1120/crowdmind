const assert = require("node:assert/strict");
const { chromium, firefox, webkit } = require("playwright");
const supplied = process.argv.slice(2);
const names = supplied.length ? supplied : ["Chrome", "Firefox", "WebKit", "Edge"];
const base = process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000";
const api = process.env.CROWDMIND_API_URL || "http://127.0.0.1:8000";
const browsers = {
  Chrome: [chromium, {channel:"chromium"}],
  Firefox: [firefox, {}],
  WebKit: [webkit, {}],
  Edge: [chromium, {channel:"msedge"}],
};
(async () => {
const hashes = [];
for (const [index, name] of names.entries()) {
  const [engine, options] = browsers[name];
  const browser = await engine.launch(options);
  try {
    const page = await browser.newPage({viewport: {width:375,height:900}});
    const errors = [];
    page.on("pageerror",error=>errors.push(error.message));
    await page.addInitScript(() => {
      AbortSignal.any = undefined;
      AbortSignal.timeout = undefined;
    });
    await page.goto(base);
    const status = page.locator(".service-status");
    const tooltip = status.locator(".status-tooltip");
    await status.locator("text=Service status, Operational").waitFor();
    assert.equal(await tooltip.isVisible(),false);
    await status.focus();
    await tooltip.waitFor();
    assert.equal(await tooltip.textContent(),"Operational");
    await status.blur();
    await status.hover();
    await tooltip.waitFor();
    const icon = page.locator('link[rel="icon"]');
    assert.equal(await icon.count(),1);
    const iconResponse = await page.request.get(new URL(await icon.getAttribute("href"),page.url()).href);
    assert.equal(iconResponse.status(),200);
    assert.equal(iconResponse.headers()["content-type"],"image/png");
    const inputs = {
      name: "Lunchbox Club",
      description: "A weekday lunch subscription for office teams",
      target_customer: "Office workers in Pune",
      price_inr: "1799.00",
    };
    for (const [field,value] of Object.entries(inputs)) {
      const input = page.locator(`[name="${field}"]`);
      assert.equal(await input.inputValue(),"");
      assert.equal(await input.getAttribute("placeholder"),value);
      assert.equal(await input.evaluate(el=>el.validity.valueMissing),true);
      await input.fill(value);
      assert.equal(await input.evaluate(el=>el.matches(":placeholder-shown")),false);
    }
    if (index < 3) {
      await page.getByRole("button",{name:"Run simulation"}).click();
      if (index > 0) await page.getByText("Report from cache").waitFor();
    } else {
      await page.getByRole("button",{name:/Lunchbox Club.*Complete/}).first().click();
    }
    await page.getByRole("heading",{name:"Purchase intent"}).waitFor();
    assert.equal(await page.locator(".customer").count(),5);
    assert.equal(await page.locator(".round").count(),2);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),375);
    assert.equal(await page.locator(".step-icon svg").count(),5);
    hashes.push((await page.locator(".report").textContent()).replace("Report from cache","").replace(/\s+/g," ").trim());
    assert.deepEqual(errors,[]);
    const failing = await browser.newPage();
    let release;
    const hold = new Promise(resolve=>release=resolve);
    await failing.route(api + "/health",async route=>{
      await hold;
      await route.fulfill({status:503,headers:{"access-control-allow-origin":new URL(base).origin},json:{status:"unavailable"}});
    });
    await failing.goto(base);
    const signal = failing.locator(".service-status");
    await signal.locator("text=Service status, Checking status").waitFor();
    release();
    await signal.locator("text=Service status, Unavailable").waitFor();
    console.log(name, browser.version(), "passed status states, icon, empty fields, report and mobile width");
  } finally {await browser.close();}
}
assert.equal(new Set(hashes).size,names.length ? 1 : 0);
})().catch(error=>{console.error(error);process.exit(1);});
