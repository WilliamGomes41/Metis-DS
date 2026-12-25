// #1257: a card in the retired storage format is converted by the ordinary save; no separate button.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const tasks=require('./browser_annotation_tasks.cjs');

(async()=>{
  const base=process.env.METIS_BROWSER_BASE,output=process.env.METIS_BROWSER_OUTPUT;
  const manifest=await(await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.goto(base+'/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url=>url.pathname!='/login'),page.locator('button[type=submit]').click()]);
    await page.goto(base+'/ingest');
    const statement='Controleer de huid dagelijks.';
    await page.locator('[name=file]').setInputFiles({name:'old.html',mimeType:'text/html',
      buffer:Buffer.from('<html><body><p>Het zorgplan is een overzicht van afspraken.</p><p>'+statement+'</p></body></html>')});
    for(const [name,value] of Object.entries({title:'Oud opslagformaat',version:'1',date:'2026-12-03',family:'test'}))
      await page.locator(`[name=${name}]`).fill(value);
    await page.locator('[name=class_]').selectOption('richtlijn');
    await page.locator('[name=review_option][value=uploader_sole]').check();
    await Promise.all([page.waitForURL(url=>url.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
    const sid=new URL(page.url()).searchParams.get('document');
    await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
    await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    await page.locator('#annotation-question').locator('input[value=recommendation]').click();
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),sid);

    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:statement}),statement,'core');
    await page.locator('#annotation-ready:enabled').click();
    await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    const card=(await read()).entries[0];
    assert.equal(card.status,'ready');

    // The stored head becomes a pre-042 version, as an old backup would carry it.
    const old=await page.evaluate(async body=>(await fetch('/browser-test/old-format',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json(),{snapshot_id:sid,annotation_id:card.annotation_id});
    assert.equal(old.revision,card.revision+1);
    await page.getByRole('button',{name:'Annoteren afronden en controleren',exact:true}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    const archived=page.locator('.annotation-check-saved');
    await archived.waitFor();
    const earlier=archived.getByRole('link',{name:'Eerdere annotatieversie',exact:true});
    await earlier.click();
    await page.locator('.annotation-document #annotation-controls .annotation-historical').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('overview'),'true');
    await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
    await earlier.waitFor();
    assert.equal(await page.locator('#annotation-controls').isVisible(),false);
    await page.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation:card.annotation_id}));
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await page.getByText('Deze annotatie heeft een oud opslagformaat.',{exact:false}).first().waitFor();

    // No separate button; the ordinary save is available and converts the card.
    assert.equal(await page.locator('#annotation-save-current-format').count(),0);
    assert.equal(await page.getByRole('button',{name:'Gecontroleerde selectie opnieuw opslaan',exact:true}).count(),0);
    const save=page.locator('#annotation-ready');
    await page.locator('#annotation-ready:enabled').waitFor();
    for(const width of [1440,390]) {
      await page.setViewportSize({width,height:1000});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await page.locator('#annotation-controls').screenshot({path:output+'/old-format-'+width+'.png'});
    }
    await page.setViewportSize({width:1440,height:1100});
    // Codex review #1261: when the check after the conversion fails, the card is converted but not reported done.
    let failCheck=true;
    await page.route('**/annotations/check**',route=>{
      if(failCheck) {failCheck=false;return route.fulfill({status:503,contentType:'application/json',body:'{"error":"unavailable"}'});}
      return route.continue();
    });
    await save.click();
    await page.getByText('Controle niet gelukt.',{exact:false}).first().waitFor();
    assert.equal(failCheck,false,'the check after the conversion was the one that failed');
    assert.equal(new URL(page.url()).searchParams.get('annotation'),card.annotation_id,'a failed check keeps the card open');
    assert.doesNotMatch(await page.locator('#annotation-status').textContent(), /^Opgeslagen\./);
    const midway=(await read()).entries.find(entry=>entry.annotation_id===card.annotation_id);
    assert.equal(midway.revision,old.revision+1,'the conversion itself was saved');
    assert.equal(midway.status,'draft','an unchecked conversion is stored as a draft, not as ready');
    // Codex review #1261: the draft survives a reload; the card is not ready until a check passes.
    await page.reload();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal((await read()).entries.find(entry=>entry.annotation_id===card.annotation_id).status,'draft');
    await page.unroute('**/annotations/check**');
    await page.locator('#annotation-ready:enabled').waitFor();
    await save.click();
    await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    await page.locator('#annotation-question:enabled:not(:has(:checked)) legend').waitFor();
    const converted=(await read()).entries.find(entry=>entry.annotation_id===card.annotation_id);
    assert.equal(converted.revision,old.revision+2,'the draft conversion, then ready after the check');
    assert.equal(converted.status,'ready');
    assert.equal(converted.historical_finding,undefined,'the old format is gone');
    assert.deepEqual(converted.ranges.map(range=>range.quote),[statement],'the selection is kept');
    assert.equal(await page.locator('#annotation-question').evaluate(group=>group.querySelector('input:checked')?.value || ''),'');
    await page.locator('#annotation-question').locator('input[value=definition]').click();
    // Codex review #1261 (P1): a withdrawn card in the old format is converted, but stays withdrawn.
    const other='Het zorgplan is een overzicht van afspraken.';
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:other}),other,'core');
    await page.locator('#annotation-ready:enabled').click();
    await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    const gone=(await read()).entries.find(entry=>entry.ranges.some(range=>range.quote===other));
    await page.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation:gone.annotation_id}));
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await page.getByRole('button',{name:'Kaart verwijderen',exact:true}).click();
    await page.getByRole('button',{name:'Verwijderen',exact:true}).click();
    await page.getByText('Weggehaald.',{exact:true}).waitFor();
    const withdrawn=(await read()).entries.find(entry=>entry.annotation_id===gone.annotation_id);
    assert.equal(withdrawn.status,'withdrawn');
    const oldWithdrawn=await page.evaluate(async body=>(await fetch('/browser-test/old-format',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json(),{snapshot_id:sid,annotation_id:gone.annotation_id});
    await page.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation:gone.annotation_id}));
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    const opened=await page.evaluate(id=>new URL(location.href).searchParams.get('annotation')===id,gone.annotation_id);
    assert.ok(opened,'the withdrawn old card opens from its history link');
    // Wait until the card is checked; then the ordinary save is offered and is the risk.
    await page.locator('#annotation-ready:enabled').waitFor({timeout:15000});
    await page.locator('#annotation-ready:enabled').click();
    await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    const after=(await read()).entries.find(entry=>entry.annotation_id===gone.annotation_id);
    assert.equal(after?.status ?? 'withdrawn','withdrawn','a withdrawn card is never revived');
    assert.ok(!after || after.revision>=oldWithdrawn.revision);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
