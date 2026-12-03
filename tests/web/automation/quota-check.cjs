const { chromium, firefox, webkit } = require("playwright");
const assert = require("node:assert/strict");
const base = process.env.CROWDMIND_WEB_URL || "http://127.0.0.1:3000";
const api = process.env.CROWDMIND_API_URL || "http://127.0.0.1:8000";
const allow = {"access-control-allow-origin":new URL(base).origin};
async function fill(page) {
  for (const [field,value] of Object.entries({name:"Lunchbox Club",description:"A weekday lunch subscription for office teams",target_customer:"Office workers in Pune",price_inr:"1799.00"})) await page.locator(`[name=${field}]`).fill(value);
}
const run = page => page.locator("form:not([hidden]) button.run-button");
const quota = page => page.locator("#run-allowance");
const dialog = page => page.getByRole("dialog");
async function realQuota() {
  const browser = await chromium.launch({channel:"msedge"});
  try {
    const page = await browser.newPage({viewport:{width:375,height:950}});
    await page.goto(base);
    await quota(page).getByText("3 of 3 left").waitFor();
    await fill(page);
    for (const remaining of [2,1]) {
      await page.locator("[name=price_inr]").fill(`1799.0${remaining}`);
      await run(page).click();
      await quota(page).getByText(`${remaining} of 3 left`).waitFor();
      await page.getByRole("heading",{name:"Purchase intent"}).waitFor();
    }
    await page.locator("[name=price_inr]").fill("1799.00");
    await run(page).click();
    await dialog(page).getByText("Use your last available run?").waitFor();
    assert.match(await dialog(page).innerText(),/in about .* min/);
    assert.equal(await page.evaluate(()=>document.activeElement.textContent),"Keep editing");
    await page.keyboard.press("Escape");
    await dialog(page).waitFor({state:"hidden"});
    assert.equal(await page.locator("[name=name]").inputValue(),"Lunchbox Club");
    assert.equal((await (await page.request.get(api+"/runs/quota")).json()).remaining,1);
    await run(page).click();
    await dialog(page).getByRole("button",{name:"Run simulation"}).click();
    await quota(page).getByText("0 of 3 left").waitFor();
    await page.getByRole("timer").waitFor();
    await page.getByRole("heading",{name:"Purchase intent"}).waitFor();
    assert.equal(await run(page).isDisabled(),true);
    await page.getByRole("button",{name:"Check for saved report"}).click();
    await page.getByText("Report from cache").waitFor();
    assert.equal((await (await page.request.get(api+"/runs/quota")).json()).remaining,0);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),375);
    await page.reload();
    await quota(page).getByText("0 of 3 left").waitFor();
    assert.equal(await run(page).isDisabled(),true);
    console.log("Edge: three admissions, cancel, confirmation, countdown, disabled submit and reload passed");
  } finally {await browser.close();}
}
async function cooldown(engine, label, options) {
  const browser = await engine.launch(options);
  try {
    const page = await browser.newPage({viewport:{width:375,height:950}});
    let expired = false;
    await page.route(api+"/runs/quota", r=>r.fulfill({headers:allow,json:expired ?
      {limit:3,remaining:2,next_slot_in_seconds:1800} : {limit:3,remaining:1,next_slot_in_seconds:60}}));
    await page.route(api+"/simulate?cache_only=true", r=>r.fulfill({
      status:404,headers:allow,json:{error:{code:"CACHE_MISS",message:"No saved report"}},
    }));
    await page.route(api+"/simulate", r=>{
      expired=true;
      return r.fulfill({status:429,headers:allow,json:{error:{code:"USER_RATE_LIMIT",retry_after_seconds:2,message:"Limited"}}});
    });
    await page.goto(base);
    await quota(page).getByText("1 of 3 left").waitFor();
    await fill(page);
    await run(page).click();
    await dialog(page).getByRole("button",{name:"Run simulation"}).click();
    await page.getByRole("timer").waitFor();
    assert.equal(await run(page).isDisabled(),true);
    await quota(page).getByText("2 of 3 left").waitFor();
    assert.equal(await run(page).isEnabled(),true);
    assert.equal(await page.locator("[name=name]").inputValue(),"Lunchbox Club");
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),375);
    console.log(label+": last-run dialog, 429 cooldown and automatic unlock passed");
  } finally {await browser.close();}
}
(async()=>{
  await realQuota();
  for (const browser of [[chromium,"Chrome",{channel:"chromium"}],[firefox,"Firefox",{}],[webkit,"WebKit",{}]]) await cooldown(...browser);
})().catch(e=>{console.error(e);process.exit(1);});
