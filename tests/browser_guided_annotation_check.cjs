const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');const fs=require('node:fs');
const tasks=require('./browser_annotation_tasks.cjs');
// #1067: the step form is retired. The card keeps the guarantees the guided form proved:
// a failed save keeps the work and retries exactly, another tab's newer save is never overwritten,
// and a new login resumes the saved work.
(async()=>{
 const base=process.env.METIS_BROWSER_BASE,output=process.env.METIS_BROWSER_OUTPUT;
 const manifest=await(await fetch(base+'/browser-manifest')).json();
 const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true});
 try{
  let context=await browser.newContext({viewport:{width:1440,height:1000}});
  let page=await context.newPage();const errors=[];globalThis.metisProofPage=page;
  async function login(){
   page.on('pageerror',e=>errors.push(e.message));
   await page.goto(base+'/login');await page.locator('[name=username]').fill(manifest.username);await page.locator('[name=password]').fill(manifest.password);
   await Promise.all([page.waitForURL(u=>u.pathname!='/login'),page.locator('button[type=submit]').click()]);
  }
  await login();
  await page.goto(base+'/ingest');
  const later='Gebruik een schone doek.';
  const statement='De huid wordt dagelijks gecontroleerd.',support='Onderzoek beschrijft dit verband.',extra='Bij volwassenen in de thuiszorg.';
  await page.locator('[name=file]').setInputFiles({name:'card.html',mimeType:'text/html',buffer:Buffer.from('<html><body><p>'+statement+'</p><p>'+support+'</p><p>'+extra+'</p><p>'+later+'</p></body></html>')});
  for(const [name,value] of Object.entries({title:'Kaart veerkracht',version:'1',date:'2026-11-13',family:'test'}))await page.locator(`[name=${name}]`).fill(value);
  await page.locator('[name=class_]').selectOption('richtlijn');await page.locator('[name=review_option][value=uploader_sole]').check();
  await Promise.all([page.waitForURL(u=>u.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
  const sid=new URL(page.url()).searchParams.get('document');
  await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
  await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
  await page.locator('#annotation-question').locator('input[value=factual_finding]').click();
  const block=text=>page.locator('[data-source-block]').filter({hasText:text.slice(0,20)});
  const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),sid);
  const row=key=>page.locator('#annotation-simple-rows dd[data-row='+key+']');
  // Wait for what is stored, not for a status text (polled from Node: the page forbids eval).
  const stored=async test=>{for(let i=0;i<60;i++){const entry=(await read()).entries[0]||{};if(test(entry)) return;await page.waitForTimeout(250);}
    throw new Error('stored state never matched');};
  assert.equal(await page.locator('#annotation-steps').isVisible(),false);
  await tasks.addAs(page,block(statement),statement,'core');
  await page.locator('#annotation-ready:enabled').waitFor();
  await stored(entry=>entry.object_type==='factual_finding' && entry.ranges?.some(a=>a.role==='core'));
  const annotation=new URL(page.url()).searchParams.get('annotation');
  // 1. A failed save keeps the edit visible, offers a retry and keeps the page from closing.
  await page.route('**/annotations/api',route=>route.request().method()==='POST' ? route.abort() : route.continue());
  await tasks.addAs(page,block(support),support,'evidence');
  await page.locator('#annotation-evidence-choices [data-task=K10]').click();
  await page.locator('#annotation-retry').waitFor();
  await row('evidence').getByText(support,{exact:true}).waitFor();
  assert.match(await page.locator('#annotation-status').innerText(),/^Opslaan mislukt\. /);
  assert.doesNotMatch(await page.locator('#annotation-status').innerText(),/Failed to fetch/);
  assert.equal((await read()).entries[0].ranges.some(a=>a.role==='evidence'),false);
  await page.screenshot({path:output+'/guided-failure-desktop.png',fullPage:true});
  const retry=page.locator('#annotation-retry'), message=page.locator('#annotation-status');
  await page.unroute('**/annotations/api');
  const writes=[];
  const initial=(await read()).generation;
  await page.route('**/annotations/api',async route=>{
    writes.push(route.request().postDataJSON());
    if(writes.length===1) return route.fulfill({status:422,json:{message:'Controleer de selectie.'}});
    if(writes.length===2) {
      const response=await route.fetch();
      assert.ok(response.ok());
      return route.abort(); // Only the reply is lost. The database already advanced.
    }
    return route.continue();
  });
  await retry.click();
  await retry.waitFor();
  assert.equal(await message.innerText(),'Opslaan mislukt. Controleer de selectie.');
  assert.equal((await read()).generation,initial);
  await retry.click();
  await retry.waitFor();
  const failure=await message.innerText();
  assert.match(failure,/Geen verbinding/);
  assert.notEqual(writes[1].command_id,writes[0].command_id,'a rejected request has no uncertain receipt to replay');
  assert.equal((await read()).generation,initial+1);
  await tasks.addAs(page,block(later),later,'context');
  await row('context').getByText(later,{exact:true}).waitFor();
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:900});
    assert.equal(await message.innerText(),failure);
    assert.ok(await message.isVisible() && await retry.isVisible());
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:output+'/guided-retry-'+width+'.png',fullPage:true});
  }
  assert.equal(writes.length,2);
  await retry.click();
  await stored(entry=>entry.ranges?.some(a=>a.quote===later));
  assert.deepEqual(writes[2],writes[1]);
  assert.equal(writes.length,4);
  assert.notEqual(writes[3].command_id,writes[2].command_id);
  assert.equal((await read()).generation,initial+2);
  assert.equal((await read()).entries[0].ranges.filter(a=>a.role==='evidence' && a.quote===support).length,1);
  await retry.waitFor({state:'hidden'});
  await page.unroute('**/annotations/api');
  await page.setViewportSize({width:1440,height:1000});
  // 2. Another tab saves later; this tab's older edit is refused, never written over it.
  const other=await context.newPage();
  await other.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation}));
  await other.locator('#annotation-editor-inputs:enabled').waitFor();
  await tasks.addAs(other,other.locator('[data-source-block]').filter({hasText:extra.slice(0,20)}),extra,'context');
  await other.waitForFunction(()=>document.getElementById('annotation-status').textContent==='Concept opgeslagen.');
  await other.close();
  await page.locator('#annotation-simple-rows dd[data-row=evidence] .annotation-line').filter({hasText:support}).locator('button.annotation-sign').filter({hasText:'−'}).click();
  await page.locator('#annotation-save-conflict').waitFor();
  const localWork=page.locator('#annotation-local-work');
  await page.locator('#annotation-save-conflict summary').click();
  assert.ok((await localWork.innerText()).includes(later));
  await page.screenshot({path:output+'/guided-before-edit-desktop.png',fullPage:true});
  await row('context').locator('.annotation-line').filter({hasText:later}).locator('button.annotation-sign').click();
  assert.equal((await localWork.innerText()).includes(later),false,'comparison follows edits after the conflict');
  assert.ok((await localWork.innerText()).includes(statement));
  assert.equal(await retry.isVisible(),false,'a stale version needs comparison, not replay');
  let entry=(await read()).entries[0];
  assert.equal(entry.ranges.some(a=>a.quote===extra),true,'the other tab’s save stays');
  assert.equal(entry.ranges.some(a=>a.quote===support),true,'the refused edit did not overwrite anything');
  await page.screenshot({path:output+'/guided-conflict-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.ok(await localWork.isVisible());
  await page.screenshot({path:output+'/guided-conflict-mobile.png',fullPage:true});
  await page.setViewportSize({width:1440,height:1000});
  // 3. Reopening shows the stored version; finishing then succeeds, and a new login resumes it.
  await page.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation}));
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await row('context').getByText(extra,{exact:true}).waitFor();
  await row('context').getByText(later,{exact:true}).waitFor();
  await page.locator('#annotation-ready:enabled').click();
  await page.locator('#annotation-question:enabled:not(:has(:checked)) legend').waitFor();
  assert.equal((await read()).entries[0].status,'ready');
  await page.screenshot({path:output+'/guided-ready-desktop.png',fullPage:true});
  await context.close();
  context=await browser.newContext({viewport:{width:390,height:844}});page=await context.newPage();globalThis.metisProofPage=page;await login();
  await page.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation}));
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await row('core').getByText(statement,{exact:true}).waitFor();
  assert.equal((await read()).entries[0].status,'ready');
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.ok(await page.locator('.annotation-document').evaluate(node=>node.getBoundingClientRect().height)>120,'Source reader must remain visible on mobile');
  await page.screenshot({path:output+'/guided-resumed-mobile.png',fullPage:true});
  await page.setViewportSize({width:1440,height:1000});
  await page.screenshot({path:output+'/guided-resumed-desktop.png',fullPage:true});
  assert.deepEqual(errors,[]);
  fs.writeFileSync(output+'/guided-result.json',JSON.stringify({annotation,retry:true,olderEditRefused:true,resumed:true,errors}));
 }catch(error){await tasks.describeCard(globalThis.metisProofPage);throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
