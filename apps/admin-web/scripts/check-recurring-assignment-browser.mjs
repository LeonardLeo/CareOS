import assert from "node:assert/strict";
import { chromium } from "playwright";
const base="http://127.0.0.1:3100";
const output="workforce-browser-artifacts";
const browser=await chromium.launch({headless:true});
const context=await browser.newContext({viewport:{width:1440,height:960},locale:"en-US"});
await context.addCookies([
  {name:"careos_access",value:process.env.WORKFORCE_BROWSER_SESSION,url:base,httpOnly:true},
  {name:"careos_locale",value:"en",url:base},
]);
const page=await context.newPage();
const root=base+"/clients/"+process.env.ROTA_CLIENT+"/rota/assignments";
const query=new URLSearchParams({plan:process.env.ROTA_PLAN,window_start:process.env.ROTA_START,window_end:process.env.ROTA_END});
const shot=name=>page.screenshot({path:output+"/recurring-assignment-"+name+".png",fullPage:true});
const fit=async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
const errors=[];page.on("pageerror",e=>errors.push(e.message));
try{
  await page.goto(root+"?"+query);
  await page.getByRole("heading",{name:"Recurring caregiver preferences",level:1}).waitFor();
  await page.locator(".page-subtitle").filter({hasText:"America/Phoenix"}).waitFor();
  await page.locator("#template-start").fill(process.env.ROTA_START);
  await page.locator("#template-end").fill(process.env.ROTA_END);
  for(let weekday=0;weekday<7;weekday++)await page.locator("#weekday-"+weekday).selectOption(process.env.ROTA_CAREGIVER);
  await page.getByLabel("Reason for this preference version").fill("Synthetic weekly continuity preference.");
  await fit();await shot("template-editor");
  await page.getByRole("button",{name:"Save new preference version"}).click();
  await page.getByText("Preference version saved",{exact:true}).waitFor();
  await page.locator('[data-assignment-state="unknown_availability"]').waitFor();
  assert.equal(await page.locator('[data-assignment-count="eligible"] strong').textContent(),"1");
  assert.equal(await page.locator('[data-assignment-count="skipped"] strong').textContent(),"2");
  await fit();await shot("review-desktop");
  await page.setViewportSize({width:390,height:844});
  await fit();await shot("review-mobile");
  await page.getByLabel("I reviewed the exceptions. Only eligible unfilled visits will be assigned; caregiver confirmation remains separate.").check();
  await page.getByRole("button",{name:"Assign eligible visits (1)"}).click();
  await page.getByText("Eligible visits assigned: 1",{exact:true}).waitFor();
  assert.equal(await page.locator('[data-assignment-count="eligible"] strong').textContent(),"0");
  await page.getByRole("link",{name:"Inspect batch receipt"}).click();
  await page.getByRole("heading",{name:"Assignment batch receipt",exact:true}).waitFor();
  await fit();await shot("batch-receipt-mobile");
  await page.getByRole("link",{name:"Preference version history"}).click();
  await page.getByRole("heading",{name:"Preference version history",level:1}).waitFor();
  assert.equal(await page.locator("[data-assignment-count]").count(),0);
  await fit();await shot("history-mobile");
  assert.deepEqual(errors,[]);
}catch(e){await shot("failure");throw e;}finally{await browser.close();}
