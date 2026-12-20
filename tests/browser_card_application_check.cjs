// Articles retain the broad proposal route and the general kind selector.
// #1258: "Toepassing automatisch invullen" proposes rows on request; nothing is stored until the worker accepts.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const tasks=require('./browser_annotation_tasks.cjs');

(async()=>{
  const base=process.env.METIS_BROWSER_BASE,output=process.env.METIS_BROWSER_OUTPUT;
  const manifest=await(await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[],saves=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',request=>{
      const path=new URL(request.url()).pathname;
      if(request.method()!=='POST') return;
      if(path==='/annotations/api') saves.push(request.postDataJSON());
    });
    await page.goto(base+'/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url=>url.pathname!='/login'),page.locator('button[type=submit]').click()]);
    await page.goto(base+'/ingest');
    const core='Controleer de huid dagelijks.';
    await page.locator('[name=file]').setInputFiles({name:'toepassing.html',mimeType:'text/html',buffer:Buffer.from(
      '<html><body><p>'+core+'</p><p>Dit geldt voor patiënten in de thuiszorg.</p><p>Alleen bij jeuk.</p><p>Dit blijkt uit het onderzoek.</p></body></html>')});
    for(const [name,value] of Object.entries({title:'Toepassing invullen',version:'1',date:'2026-12-03',family:'test'}))
      await page.locator(`[name=${name}]`).fill(value);
    await page.locator('[name=class_]').selectOption('artikel');
    await page.locator('[name=review_option][value=uploader_sole]').check();
    await Promise.all([page.waitForURL(url=>url.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
    const sid=new URL(page.url()).searchParams.get('document');
    await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
    await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(await page.locator('#annotation-question').count(),0);
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),sid);
    const fill=page.getByRole('button',{name:'Toepassing automatisch invullen',exact:true});
    const row=key=>page.locator('#annotation-simple-rows dd[data-row='+key+']');
    const proposal=(key,text)=>row(key).locator('.annotation-proposal').filter({hasText:text});

    // Without a statement there is nothing to fill in.
    assert.equal(await fill.count(),0);
    // The worker selects the statement; the option appears next to the manual way.
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:core}),core,'core');
    await row('core').getByText(core,{exact:true}).waitFor();
    await fill.waitFor();
    await page.locator('#annotation-application-fill:enabled').waitFor({timeout:15000});

    // Metis proposes per row; an invented quote and the statement itself are never offered.
    await fill.click();
    await page.getByText('3 voorstellen van Metis.',{exact:false}).waitFor();
    const savesWithProposals=saves.length;
    await proposal('population','patiënten in de thuiszorg').waitFor();
    await proposal('condition','Alleen bij jeuk.').waitFor();
    await proposal('evidence','Dit blijkt uit het onderzoek.').waitFor();
    assert.equal(await page.locator('.annotation-proposal').filter({hasText:'Niet in de bron.'}).count(),0);
    assert.equal(await row('context').locator('.annotation-proposal').count(),0);
    let stored=(await read()).entries[0];
    assert.deepEqual(stored.ranges.map(range=>range.role),['core'],'a proposal is not stored');
    for(const width of [1440,390]) {
      await page.setViewportSize({width,height:1100});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'no horizontal scroll at '+width+'px');
      await page.locator('#annotation-controls').screenshot({path:output+'/application-'+width+'.png'});
    }
    await page.setViewportSize({width:1440,height:1100});
    assert.equal(saves.length,savesWithProposals,'showing proposals writes nothing');
    // Codex review #1263: open proposals are answered before the card can be finished.
    assert.equal(await page.locator('#annotation-ready').isDisabled(),true,'finishing waits for the answers');

    // Per row: decline one, accept one. Then accept the rest in one go.
    await proposal('evidence','Dit blijkt uit het onderzoek.').locator('[data-application=decline]').click();
    await proposal('population','patiënten in de thuiszorg').locator('[data-application=accept]').click();
    await row('population').locator('.annotation-line:not(.annotation-proposal)').filter({hasText:'patiënten in de thuiszorg'}).waitFor();
    const signal='annotation_application_answer_delivery_failed';
    function deliveryFailure(){
      return page.waitForEvent('console',{predicate:m=>m.type()==='warning' && m.text()===signal,timeout:5000});
    }
    const delivery='**/annotations/application-proposal/answer';
    await page.route(delivery,route=>route.fulfill({status:503}),{times:1});
    const unavailable=deliveryFailure();
    const answeredAll=page.waitForRequest(request=>new URL(request.url()).pathname==='/annotations/application-proposal/answer');
    await page.getByRole('button',{name:'Alles accepteren',exact:true}).click();
    await row('condition').locator('.annotation-line:not(.annotation-proposal)').filter({hasText:'Alleen bij jeuk.'}).waitFor();
    assert.equal(await page.locator('.annotation-proposal').count(),0);
    await page.locator('#annotation-ready:enabled').waitFor({timeout:15000});
    await page.waitForFunction(()=>!document.querySelector('#annotation-status')?.textContent.includes('nog niet opgeslagen'),undefined,{timeout:15000});
    await page.waitForFunction(async sid=>{
      const entry=(await (await fetch('/annotations/api?document='+sid)).json()).entries[0];
      return entry.ranges.length===3;
    },sid,{timeout:15000});
    stored=(await read()).entries[0];
    assert.deepEqual(stored.ranges.map(range=>range.role).sort(),['condition','core','population'],'only accepted rows are stored');
    assert.equal(stored.ranges.find(range=>range.role==='population').quote,'patiënten in de thuiszorg');
    await unavailable;
    assert.deepEqual((await answeredAll).postDataJSON(),{accepted:{population:1,condition:1},declined:{evidence:1}},'B5 counts per row');

    // Weigeren in one go leaves the card as it is.
    await page.locator('#annotation-application-fill:enabled').waitFor({timeout:15000});
    await fill.click();
    await page.getByText('1 voorstel van Metis.',{exact:false}).waitFor();
    await proposal('evidence','Dit blijkt uit het onderzoek.').waitFor();
    const before=(await read()).entries[0].revision;
    await page.route(delivery,route=>route.abort(),{times:1});
    const disconnected=deliveryFailure();
    const answeredNone=page.waitForRequest(request=>new URL(request.url()).pathname==='/annotations/application-proposal/answer');
    await page.getByRole('button',{name:'Weigeren',exact:true}).click();
    assert.equal(await page.locator('.annotation-proposal').count(),0);
    assert.equal((await read()).entries[0].revision,before,'declining writes nothing');
    await disconnected;
    assert.deepEqual((await answeredNone).postDataJSON(),{accepted:{},declined:{evidence:1}});
    // Codex review #1263: text linked by hand while a proposal is open is never added a second time.
    await page.locator('#annotation-application-fill:enabled').waitFor({timeout:15000});
    await fill.click();
    await page.getByText('1 voorstel van Metis.',{exact:false}).waitFor();
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:'Dit blijkt'}),'Dit blijkt uit het onderzoek.','context');
    await row('context').locator('.annotation-line:not(.annotation-proposal)').filter({hasText:'Dit blijkt uit het onderzoek.'}).waitFor();
    await proposal('evidence','Dit blijkt uit het onderzoek.').locator('[data-application=accept]').click();
    await page.getByText('Eén voorstel is niet overgenomen: die tekst staat al op de kaart.',{exact:true}).waitFor();
    assert.equal(await row('evidence').locator('.annotation-line:not(.annotation-proposal)').count(),0,'no second role for the same text');
    await row('context').locator('.annotation-line').filter({hasText:'Dit blijkt uit het onderzoek.'}).locator('button.annotation-sign').click();
    await page.waitForFunction(async sid=>{
      const entry=(await (await fetch('/annotations/api?document='+sid)).json()).entries[0];
      return !entry.ranges.some(r=>r.role==='context' || r.role==='evidence');
    },sid,{timeout:15000});
    // Codex review #1263 (P1): extending the statement drops proposals made for the old statement.
    await page.locator('#annotation-application-fill:enabled').waitFor({timeout:15000});
    await fill.click();
    await page.getByText('1 voorstel van Metis.',{exact:false}).waitFor();
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:'Dit geldt voor'}),'Dit geldt voor','core');
    await row('core').getByText('Dit geldt voor',{exact:true}).waitFor();
    assert.equal(await page.locator('.annotation-proposal').count(),0,'old proposals are gone after the statement changed');
    // Codex review #1263 (P2): accepting proposed evidence replaces an earlier 'not applicable'.
    await page.waitForFunction(()=>!document.querySelector('#annotation-status')?.textContent.includes('nog niet opgeslagen'),undefined,{timeout:15000});
    await page.waitForFunction(async sid=>(await (await fetch('/annotations/api?document='+sid)).json()).entries[0].ranges.filter(r=>r.role==='core').length===2,sid,{timeout:15000});
    const cardId=(await read()).entries[0].annotation_id;
    await page.evaluate(async body=>{await fetch('/browser-test/evidence-not-applicable',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});},{snapshot_id:sid,annotation_id:cardId});
    await page.goto(base+'/annotations?'+new URLSearchParams({document:sid,annotation:cardId}));
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await row('evidence').getByText('Vastgelegd als niet van toepassing.',{exact:true}).waitFor();
    await page.locator('#annotation-application-fill:enabled').waitFor({timeout:15000});
    await fill.click();
    // Wait for this save before reading back. A Promise in waitForFunction is itself truthy.
    const [savedEvidence]=await Promise.all([
      page.waitForResponse(response=>{
        const request=response.request();
        if(request.method()!=='POST' || new URL(request.url()).pathname!=='/annotations/api') return false;
        const body=request.postDataJSON();
        return body.annotation_id===cardId && body.selection.ranges.some(r=>r.role==='evidence');
      },{timeout:15000}),
      proposal('evidence','Dit blijkt uit het onderzoek.').locator('[data-application=accept]').click(),
    ]);
    assert.ok(savedEvidence.ok(),'evidence save accepted');
    const linked=(await read()).entries.find(item=>item.annotation_id===cardId);
    assert.equal(linked.revision,(await savedEvidence.json()).revision,'read the saved revision');
    assert.ok(linked.ranges.some(r=>r.role==='evidence'),'linked evidence is stored');
    assert.equal(linked.evidence_not_applicable,false,'linked evidence replaces not applicable');
    // The manual way stays: the selection menu still offers every row.
    await tasks.selectText(page,page.locator('[data-source-block]').filter({hasText:'Dit blijkt'}),'het onderzoek');
    await page.getByRole('button',{name:'Onderbouwing',exact:true}).waitFor();
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
