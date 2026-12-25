const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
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
    const first='Het zorgplan is een overzicht van afspraken.',second='Controleer de huid dagelijks.';
    await page.locator('[name=file]').setInputFiles({name:'saved.html',mimeType:'text/html',
      buffer:Buffer.from('<html><body><p>'+first+'</p><p>'+second+'</p></body></html>')});
    for(const [name,value] of Object.entries({title:'Opgeslagen werk terugvinden',version:'1',date:'2026-11-17',family:'test'}))
      await page.locator(`[name=${name}]`).fill(value);
    await page.locator('[name=class_]').selectOption('richtlijn');
    await page.locator('[name=review_option][value=uploader_sole]').check();
    await Promise.all([page.waitForURL(url=>url.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
    const sid=new URL(page.url()).searchParams.get('document');
    await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
  await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    assert.equal(await page.locator('#annotation-saved').count(),1,'the saved list must stay in the annotation workplace');
    const list=()=>page.locator('#annotation-saved-list li');
    const savedRow=text=>list().filter({hasText:text});
    const block=text=>page.locator('[data-source-block]').filter({hasText:text});
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),sid);
    const freshPage=()=>page.locator('#annotation-question:enabled:not(:has(:checked)) legend').waitFor();
    const save=async text=>{
      await page.locator('#annotation-question').locator(`input[value=${text===first?'definition':'recommendation'}]`).click();
      await tasks.addAs(page,block(text),text,'core');
      await page.locator('#annotation-ready:enabled').click();await freshPage();
      await savedRow(text).getByText('Gereed',{exact:true}).waitFor();
    };
    assert.equal(await list().count(),0);
    await page.getByText('Nog geen kennisobjecten opgeslagen',{exact:false}).waitFor();
    await save(first);await save(second);
    assert.equal(await list().count(),2);
    let persisted=await read();
    const firstId=persisted.entries.find(item=>item.ranges.some(range=>range.quote===first)).annotation_id;
    assert(persisted.entries.every(item=>item.status==='ready'));
    assert.equal(Object.keys(persisted.object_bindings).length,0,'saving alone must not build objects');
    await page.reload();await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await savedRow(second).getByRole('link').waitFor();
    assert.equal(await list().count(),2,'saved work survives a new page');
    await savedRow(first).getByRole('link').focus();await page.keyboard.press('Enter');
    await page.waitForURL(url=>url.searchParams.get('annotation')===firstId);
    await page.locator('#annotation-simple-rows dd[data-row=core]').getByText(first,{exact:true}).waitFor();
    assert.equal(await savedRow(first).getByRole('link').getAttribute('aria-current'),'true');
    const closeCard=page.getByRole('link',{name:'Sluit kaart',exact:true});
    assert(await closeCard.isVisible());
    await page.locator('#annotation-controls').screenshot({path:output+'/saved-card-close-desktop.png'});
    const writes=[];
    page.on('request',req=>{
      if(req.method()==='POST' && ['/annotations/api','/annotations/round','/annotations/finalize',
        '/annotations/coverage','/annotations/source'].includes(new URL(req.url()).pathname)) writes.push(req.url());
    });
    const beforeClose=await read();
    await closeCard.focus();await page.keyboard.press('Enter');
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    await freshPage();
    assert.equal(await savedRow(first).getByRole('link').evaluate(link=>link===document.activeElement),true);
    assert.deepEqual(writes,[],'leaving a clean card must not write or build');
    const afterClose=await read();
    assert.equal(afterClose.generation,beforeClose.generation);
    assert.deepEqual(afterClose.object_bindings,beforeClose.object_bindings);
    await page.goBack();
    await page.locator('#annotation-simple-rows dd[data-row=core]').getByText(first,{exact:true}).waitFor();
    assert.equal(new URL(page.url()).searchParams.get('annotation'),firstId);
    await page.goForward();await freshPage();
    const direct=base+'/annotations?'+new URLSearchParams({document:sid,annotation:firstId});
    await page.goto(direct);await closeCard.click();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    await freshPage();
    assert.equal(await block(first).evaluate(node=>node===document.activeElement),true);
    assert.equal(await page.evaluate(()=>getSelection().toString()),first,'the direct-link return restores the exact passage');
    const mark=block(first).locator('mark[data-annotation]').first();
    const marked=await mark.textContent();
    await mark.click();
    await page.waitForURL(url=>url.searchParams.get('annotation')===firstId);
    await closeCard.click();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    await page.waitForFunction(text=>getSelection().toString()===text,marked);
    assert.equal(await block(first).evaluate(node=>node===document.activeElement),true);
    assert.deepEqual(writes,[]);
    await savedRow(first).getByRole('link').click();
    await page.locator('#annotation-simple-rows dd[data-row=core]').getByText(first,{exact:true}).waitFor();

    await page.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
    // A failed update keeps the last committed version and prevents navigation through the list.
    await page.route('**/annotations/api',route=>route.request().method()==='POST' ? route.abort('failed') : route.continue());
    await tasks.addAs(page,block(second),second,'context');
    await page.locator('#annotation-status').filter({hasText:'Opslaan mislukt'}).waitFor();
    await savedRow(first).getByText('Wijzigingen nog niet opgeslagen; de opgeslagen versie is bewaard.',{exact:true}).waitFor();
    const oldUrl=page.url();
    await closeCard.click();
    assert.equal(page.url(),oldUrl,'an unconfirmed edit stays open, including its local ranges');
    assert.equal(await page.locator('#annotation-simple-rows dd[data-row=context]').getByText(second,{exact:true}).count(),1);
    await savedRow(second).getByRole('link').click();
    assert.equal(page.url(),oldUrl,'failed save must keep the active work open');
    persisted=await read();
    assert.equal(persisted.entries.find(item=>item.annotation_id===firstId).ranges.length,1);
    assert.equal(await list().count(),2);
    await page.unroute('**/annotations/api');
    page.once('dialog',dialog=>dialog.accept());
    await page.reload();await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await savedRow(first).getByText('Gereed',{exact:true}).waitFor();
    // Withdrawing a statement removes its row, then a new annotation can cover that same source.
    await page.locator('#annotation-simple-rows dd[data-row=core] button.annotation-sign').click();await freshPage();
    assert.equal(await list().count(),1);
    assert.equal((await read()).entries.find(item=>item.annotation_id===firstId).status,'withdrawn');
    await save(first);
    assert.equal(await page.locator('#annotation-finish').isVisible(),false,'one document-completion action is enough once the list is available');
    for(const width of [1440,1024,768,390]) {
      await page.setViewportSize({width,height:1100});
      await page.evaluate(()=>window.scrollTo(0,0));
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      for(const link of await page.locator('#annotation-saved-list a').all())
        assert((await link.boundingBox()).height>=44,'compact rows must retain touch targets');
      if([1440,390].includes(width)) await page.screenshot({path:output+'/saved-annotations-'+width+'.png',fullPage:true});
    }
    await page.locator('.annotation-instruction summary').click();
    await page.getByText('Wijs een eigen uitspraak aan:',{exact:false}).waitFor();
    await page.locator('.annotation-instruction summary').click();

    const order=page.locator('#annotation-order');
    await page.locator('[data-view=type]').click();
    const groups=page.locator('#annotation-saved-list h3');
    const headings=await groups.allTextContents();
    assert.ok(headings.length);
    await page.getByRole('button',{name:'Annoteren afronden en controleren',exact:true}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    const details=page.locator('#annotation-saved-list details');
    await details.nth(1).waitFor();
    assert.equal(await order.inputValue(),'type');
    assert.deepEqual(await groups.allTextContents(),headings);
    const before=await read();
    const requests=[];
    const record=request=>{
      if(new URL(request.url()).pathname.startsWith('/annotations/')) requests.push(request.url());
    };
    page.on('request',record);
    const a=details.filter({hasText:first}),b=details.filter({hasText:second});
    await a.locator('summary').click();
    await b.locator('summary').press('Enter');
    assert.equal(await page.locator('#annotation-saved-list details[open]').count(),2);
    await order.press('Home');
    assert.equal(await order.inputValue(),'source');
    assert.equal(await groups.count(),0);
    assert.deepEqual(await details.locator('summary').evaluateAll(nodes=>nodes.map(n=>n.textContent.split(' · ').pop())),[first,second]);
    await a.locator('summary').press('Space');
    assert.equal(await a.evaluate(node=>node.open),false);
    assert.equal(await b.evaluate(node=>node.open),true);
    await page.screenshot({path:output+'/selection-open.png',fullPage:true});
    page.off('request',record);
    assert.deepEqual(requests,[]);
    const after=await read();
    assert.equal(after.generation,before.generation);
    assert.deepEqual(after.entries,before.entries);
    assert.deepEqual(after.object_bindings,before.object_bindings);
    let builds=0;
    page.on('request',req=>{if(new URL(req.url()).pathname==='/annotations/finalize') builds++;});
    await page.getByRole('button',{name:'Ga door met bouwen',exact:true}).evaluate(button=>{button.click();button.click();});
    await page.waitForURL(url=>url.pathname==='/annotations/build');
    await page.locator('[data-build-state=running]').waitFor();
    assert.equal(builds,1);
    let fullSourceReads=0;
    page.on('request',request=>{
      if(request.method()==='GET' && new URL(request.url()).pathname==='/annotations/api') fullSourceReads+=1;
    });
    // Failed progress reads preserve the receipts and explicitly say freshness is unknown.
    let failPoll=true;
    await page.route('**/annotations/build/api?*',route=>{
      if(failPoll) {failPoll=false;return route.fulfill({status:503,contentType:'application/json',body:'{}'});}
      return route.continue();
    });
    await page.locator('#annotation-build-feedback').filter({hasText:'Verversen lukt tijdelijk niet'}).waitFor();
    assert.equal(fullSourceReads,0,'a progress tick must not reload the entire source and annotation set');
    await page.evaluate(()=>fetch('/browser-release-build',{method:'POST'}));
    await page.locator('[data-build-state=succeeded]').waitFor({timeout:20000});
    await page.goto(base+'/annotations?document='+sid);
    await savedRow(first).getByText('Beschikbaar voor Review',{exact:true}).waitFor({timeout:20000});
    await savedRow(second).getByText('Beschikbaar voor Review',{exact:true}).waitFor();
    assert.equal(Object.keys((await read()).object_bindings).length,2);
    await page.goto(base+'/annotations?document='+sid+'&overview=true');
    await page.locator('#annotation-saved-list .remove-card:disabled').nth(1).waitFor();
    assert.equal(await page.getByText('Dit kennisobject is al gebouwd.',{exact:true}).count(),2);
    await page.getByRole('link',{name:'Terug naar annoteren'}).click();
    await savedRow(first).getByRole('link').waitFor();
    await savedRow(first).getByRole('link').click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(await page.getByRole('button',{name:'Terug naar review',exact:true}).count(),0);
    assert(await closeCard.isVisible());
    await page.locator('#annotation-controls').screenshot({path:output+'/saved-card-close-mobile.png'});

    // The writer commits, but the client loses the receipt. Closing must keep the work available.
    const requestIds=[];
    page.on('request',req=>{
      if(req.method()==='POST' && new URL(req.url()).pathname==='/annotations/api') requestIds.push(req.postDataJSON().command_id);
    });
    let accepted;
    await page.route('**/annotations/api',async route=>{
      if(route.request().method()!=='POST') return route.continue();
      const response=await route.fetch();
      assert.equal(response.status(),200);
      accepted=await response.json();await route.abort('failed');
    });
    assert.equal(await page.locator('#annotation-question').evaluate(group=>group.querySelector('input:checked')?.value || ''),'definition');
    const kind=page.locator('#annotation-question');
    const changedKind='factual_finding';
    await kind.locator(`input[value=${changedKind}]`).click();
    await page.locator('#annotation-retry').waitFor();
    const unfinished=page.url();
    await closeCard.click();
    assert.equal(page.url(),unfinished);
    assert.equal(await kind.evaluate(group=>group.querySelector('input:checked')?.value || ''),changedKind);
    await page.unroute('**/annotations/api');
    await page.locator('#annotation-retry').click();
    await page.locator('#annotation-retry').waitFor({state:'hidden'});
    await closeCard.click();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    assert.equal((await read()).generation,accepted.generation,'the retry must reuse the acknowledged edit');
    assert.equal(requestIds.length,2);
    assert.equal(requestIds[0],requestIds[1]);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(output+'/saved-annotations.json',JSON.stringify({
      savedAcrossNextAndReload:true,keyboardReopen:true,failedSaveKeepsReceipt:true,
      withdrawal:true,documentCheck:true,runningBuild:true,failedPollPreservesBuildStatus:true,
      completedBuild:true,widths:[1440,390],errors
    },null,2));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
