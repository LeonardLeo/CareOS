import assert from "node:assert/strict";
import { chromium } from "playwright";
const base="http://127.0.0.1:3100";
const browser=await chromium.launch({headless:true});
const context=await browser.newContext({viewport:{width:1440,height:960},locale:"en-US"});
await context.addCookies([
  {name:"careos_access",value:process.env.WORKFORCE_BROWSER_SESSION,url:base,httpOnly:true},
  {name:"careos_locale",value:"en",url:base},
]);
const page=await context.newPage();
const errors=[];page.on("pageerror",e=>errors.push(e.message));
const shot=name=>page.screenshot({path:"workforce-browser-artifacts/rota-edit-"+name+".png",fullPage:true});
const fit=async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
try{
  const query=new URLSearchParams({plan:process.env.ROTA_PLAN,window_start:process.env.ROTA_START,window_end:process.env.ROTA_END});
  await page.goto(base+"/clients/"+process.env.ROTA_CLIENT+"/rota/edit?"+query);
  await page.getByRole("heading",{name:"Bulk rota editing",level:1}).waitFor();
  const open=page.locator('[data-edit-visit="'+process.env.ROTA_EDIT_VISIT+'"]');
  await open.getByRole("checkbox").check();
  assert.equal(await page.locator("[data-edit-visit] input[type=checkbox]:disabled").count(),2);
  await open.getByLabel("Action",{exact:true}).selectOption("move");
  await open.getByLabel(/Shift by minutes/).fill("120");
  await page.getByLabel("Reason for changes").fill("Synthetic browser rescheduling.");
  await fit();await shot("selection");
  await page.getByRole("button",{name:"Review selected visits (1/50)"}).click();
  await page.getByRole("heading",{name:"Review exact changes"}).waitFor();
  assert.equal(await page.getByRole("heading",{name:"Select visits to edit"}).count(),0);
  await page.getByRole("button",{name:"Edit selection"}).click();
  assert.equal(await open.getByRole("checkbox").isChecked(),true);
  assert.equal(await open.getByLabel(/Shift by minutes/).inputValue(),"120");
  assert.equal(await page.getByLabel("Reason for changes").inputValue(),"Synthetic browser rescheduling.");
  await page.getByRole("button",{name:"Review selected visits (1/50)"}).click();
  await page.getByRole("heading",{name:"Review exact changes"}).waitFor();
  await page.setViewportSize({width:390,height:844});
  await fit();await shot("review-mobile");
  await page.getByLabel(/I reviewed all changes/).check();
  await page.getByRole("button",{name:"Apply reviewed edits"}).click();
  await page.getByRole("heading",{name:"Edits recorded"}).waitFor();
  await page.getByRole("link",{name:"Inspect recorded receipt"}).click();
  await page.getByRole("heading",{name:"Recorded edit receipt"}).waitFor();
  await fit();await shot("receipt-mobile");
  await page.getByRole("link",{name:"Return to editor"}).click();
  await page.getByRole("link",{name:"Replace caregivers",exact:true}).click();
  const assigned=page.locator('[data-edit-visit="'+process.env.ROTA_REPLACE_VISIT+'"]');
  await assigned.getByRole("checkbox").check();
  await assigned.getByLabel("New caregiver").selectOption(process.env.ROTA_REPLACE_CAREGIVER);
  await page.getByLabel("Reason for changes").fill("Synthetic reviewed caregiver replacement.");
  await page.getByRole("button",{name:"Review selected visits (1/50)"}).click();
  await page.getByRole("heading",{name:"Review exact changes"}).waitFor();
  await page.getByLabel(/New caregivers must confirm/).check();
  await fit();await shot("caregiver-review-mobile");
  await page.getByRole("button",{name:"Apply reviewed edits"}).click();
  await page.getByRole("heading",{name:"Edits recorded"}).waitFor();
  await page.getByRole("link",{name:"Inspect recorded receipt"}).click();
  await page.getByRole("heading",{name:"Recorded edit receipt"}).waitFor();
  await fit();await shot("caregiver-receipt-mobile");
  assert.deepEqual(errors,[]);
}catch(e){await shot("failure");throw e;}finally{await browser.close();}
