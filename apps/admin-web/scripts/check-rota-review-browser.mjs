import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = "http://127.0.0.1:3100";
const output = "workforce-browser-artifacts";
const browser = await chromium.launch({headless:true});
const context = await browser.newContext({viewport:{width:1440,height:960},locale:"en-US"});
await context.addCookies([
  {name:"careos_access",value:process.env.WORKFORCE_BROWSER_SESSION,url:base,httpOnly:true},
  {name:"careos_locale",value:"en",url:base},
]);
const page = await context.newPage();
const errors=[];
page.on("pageerror",e=>errors.push(e.message));
const root = base + "/clients/" + process.env.ROTA_CLIENT;
const capture = name=>page.screenshot({path:output+"/rota-"+name+".png",fullPage:true});
const fit = async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
try {
  await page.goto(root);
  await page.locator("#rota-plan").selectOption(process.env.ROTA_PLAN);
  await page.locator("#window_start").fill(process.env.ROTA_START);
  await page.locator("#window_end").fill(process.env.ROTA_END);
  await page.locator("#duration_minutes").fill("60");
  await page.getByRole("button",{name:"Review recurring visits"}).click();
  await page.getByRole("heading",{name:"Rota generation review",level:1}).waitFor();
  await page.locator(".page-subtitle").filter({hasText:"America/Phoenix"}).waitFor();
  for(const state of ["new","cancelled","duration_changed"]){
    assert.equal(await page.locator('[data-rota-state="'+state+'"] strong').textContent(),"1");
  }
  await fit();
  await capture("desktop");
  await page.setViewportSize({width:390,height:844});
  await fit();
  await capture("mobile");
  await page.getByLabel("I reviewed the proposed window and understand that new visits will be unfilled.").check();
  await page.getByRole("button",{name:"Create reviewed visits (1)"}).click();
  await page.waitForURL(url=>url.pathname===new URL(root).pathname&&url.searchParams.get("generated")==="1");
  await page.locator("#window_start").fill(process.env.ROTA_START);
  await page.locator("#window_end").fill(process.env.ROTA_END);
  await page.locator("#duration_minutes").fill("60");
  await page.getByRole("button",{name:"Review recurring visits"}).click();
  await page.getByRole("heading",{name:"Rota generation review",level:1}).waitFor();
  assert.equal(await page.locator('[data-rota-state="new"] strong').textContent(),"0");
  assert.equal(await page.locator('[data-rota-state="existing"] strong').textContent(),"1");
  await page.getByText("No new visits to create in this window.",{exact:true}).waitFor();
  assert.equal(await page.getByRole("button",{name:/Create reviewed visits/}).count(),0);
  await capture("regenerated");
  assert.deepEqual(errors,[]);
} catch(error) {
  await capture("failure");
  throw error;
} finally {await browser.close();}
