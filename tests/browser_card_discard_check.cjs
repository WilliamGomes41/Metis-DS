// #1256: the trash asks once in the card, then withdraws the card through the ordinary save.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const tasks=require('./browser_annotation_tasks.cjs');

(async()=>{
  const base=process.env.METIS_BROWSER_BASE,output=process.env.METIS_BROWSER_OUTPUT;
  const manifest=await(await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[],writes=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',request=>{
      if(request.method()==='POST' && new URL(request.url()).pathname==='/annotations/api') writes.push(request.postDataJSON());
    });
    await page.goto(base+'/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url=>url.pathname!='/login'),page.locator('button[type=submit]').click()]);
    await page.goto(base+'/ingest');
    const first='Het zorgplan is een overzicht van afspraken.',second='Controleer de huid dagelijks.';
    await page.locator('[name=file]').setInputFiles({name:'discard.html',mimeType:'text/html',
      buffer:Buffer.from('<html><body><p>'+first+'</p><p>'+second+'</p><p>Tijdens de ochtendronde.</p></body></html>')});
    for(const [name,value] of Object.entries({title:'Kaart verwijderen',version:'1',date:'2026-12-03',family:'test'}))
      await page.locator(`[name=${name}]`).fill(value);
    await page.locator('[name=class_]').selectOption('richtlijn');
    await page.locator('[name=review_option][value=uploader_sole]').check();
    await Promise.all([page.waitForURL(url=>url.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
    const sid=new URL(page.url()).searchParams.get('document');
    await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
    await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),sid);
    const trash=page.getByRole('button',{name:'Kaart verwijderen',exact:true});
    const confirm=page.getByRole('group',{name:/^Kaart verwijderen\?/});

    // An empty card has nothing to delete.
    assert.equal(await trash.count(),0);

    // Save two cards; open the first one from the saved list.
    for(const text of [first,second]) {
      await page.locator('#annotation-question').selectOption(text===first?'definition':'recommendation');
      await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:text}),text,'core');
      await page.locator('#annotation-ready:enabled').click();
      await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    }
    const saved=(await read()).entries;
    assert.equal(saved.length,2);
    const target=saved.find(entry=>entry.ranges.some(range=>range.quote===first));
    await page.locator('#annotation-saved-list a').filter({hasText:first.slice(0,20)}).click();
    await page.waitForURL(url=>url.searchParams.get('annotation')===target.annotation_id);
    await trash.waitFor();
    assert.equal((await trash.innerText()).trim(),'','the trash is an icon');
    assert.equal(await trash.getAttribute('title'),'Kaart verwijderen');

    // Cancelling, by button or Escape, writes nothing and returns focus to the trash.
    const before=writes.length;
    await trash.click();
    await confirm.waitFor();
    assert.equal(await page.evaluate(()=>document.activeElement.id),'annotation-discard-no','the safe answer has the focus');
    assert.equal(await page.getByRole('link',{name:'Sluit kaart',exact:true}).isVisible(),false);
    for(const width of [1440,1024,768,375]) {
      await page.setViewportSize({width,height:900});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'no horizontal scroll at '+width+'px');
      for(const button of [page.locator('#annotation-discard-yes'),page.locator('#annotation-discard-no')]) {
        const box=await button.boundingBox();
        assert.ok(box.height>=44,'touch target at '+width+'px');
      }
      await page.locator('.annotation-task-actions').screenshot({path:output+'/discard-confirm-'+width+'.png'});
    }
    await page.setViewportSize({width:1440,height:1100});
    await page.keyboard.press('Escape');
    await confirm.waitFor({state:'hidden'});
    await page.waitForFunction(()=>document.activeElement.id==='annotation-discard-card');
    // Escape still cancels after Tab moved the focus out of the question.
    await trash.click();
    await confirm.waitFor();
    await page.keyboard.press('Tab');await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.getElementById('annotation-discard-confirm').contains(document.activeElement)),false);
    await page.keyboard.press('Escape');
    await confirm.waitFor({state:'hidden'});
    await trash.click();
    await page.getByRole('button',{name:'Annuleren',exact:true}).click();
    await confirm.waitFor({state:'hidden'});
    assert.equal(writes.length,before,'cancelling never writes');
    assert.equal((await read()).entries.filter(entry=>entry.status!=='withdrawn').length,2);

    // Confirming withdraws exactly this card through the ordinary save.
    await trash.click();
    await page.getByRole('button',{name:'Verwijderen',exact:true}).click();
    await page.getByText('Weggehaald.',{exact:true}).waitFor();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    const withdraw=writes.slice(before);
    assert.equal(withdraw.length,1,'one save withdraws the card');
    assert.equal(withdraw[0].annotation_id,target.annotation_id);
    assert.equal(withdraw[0].selection.status,'withdrawn');
    const after=await read();
    assert.equal(after.entries.find(entry=>entry.annotation_id===target.annotation_id)?.status ?? 'withdrawn','withdrawn');
    assert.equal(await page.locator('#annotation-saved-list a').filter({hasText:first.slice(0,20)}).count(),0);
    await page.reload();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await page.locator('#annotation-question').selectOption('factual_finding');
    // The saved list loads after the page; wait for the card that stays before counting the removed one.
    await page.locator('#annotation-saved-list a').filter({hasText:second.slice(0,20)}).waitFor();
    assert.equal(await page.locator('#annotation-saved-list a').filter({hasText:first.slice(0,20)}).count(),0,'the deletion survives a new page');

    // A selection alone is already kept as a draft; the trash withdraws that draft too.
    const morning='Tijdens de ochtendronde.';
    await tasks.selectText(page,page.locator('[data-source-block]').filter({hasText:morning}),morning);
    await trash.waitFor();
    await trash.click();
    await page.getByRole('button',{name:'Verwijderen',exact:true}).click();
    await page.locator('#annotation-simple-heading').getByText('Kies eerst een centrale vraag',{exact:true}).waitFor();
    await page.waitForFunction(()=>!document.querySelector('#annotation-discard-card:not([hidden])'));
    const live=(await read()).entries.filter(entry=>entry.status!=='withdrawn');
    assert.ok(live.every(entry=>![...(entry.ranges||[]),...(entry.pending_range ? [entry.pending_range] : [])]
      .some(range=>range.quote===morning)),'no live card keeps the deleted selection');
    assert.equal(live.length,1);
    // Codex review #1260: a withdrawal whose save fails still clears the card once the retry succeeds.
    const remaining=(await read()).entries.find(entry=>entry.status!=='withdrawn');
    await page.locator('#annotation-saved-list a').filter({hasText:second.slice(0,20)}).click();
    await page.waitForURL(url=>url.searchParams.get('annotation')===remaining.annotation_id);
    let failOnce=true;
    await page.route('**/annotations/api',route=>{
      if(failOnce && route.request().method()==='POST') {failOnce=false;return route.abort('connectionreset');}
      return route.continue();
    });
    await trash.click();
    await page.getByRole('button',{name:'Verwijderen',exact:true}).click();
    const retry=page.getByRole('button',{name:'Opslaan opnieuw proberen',exact:true});
    await retry.waitFor();
    // Codex review #1260: after the answer only the retry remains; no question that seems to cancel it.
    assert.equal(await confirm.isVisible(),false,'the answered question is gone');
    assert.equal(await page.getByRole('button',{name:'Annuleren',exact:true}).isVisible(),false);
    assert.equal((await read()).entries.find(entry=>entry.annotation_id===remaining.annotation_id).status==='withdrawn',false,
      'the failed save changed nothing');
    await page.unroute('**/annotations/api');
    await retry.click();
    await page.getByText('Weggehaald.',{exact:true}).waitFor();
    await page.locator('#annotation-simple-heading').getByText('Kies eerst een centrale vraag',{exact:true}).waitFor();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    assert.equal(await trash.count(),0,'the cleared card has nothing to delete');
    assert.equal((await read()).entries.filter(entry=>entry.status!=='withdrawn').length,0);
    // Codex review #1260 (P1): the first save of a new card is stored, but its answer is lost. The trash must
    // resolve that save (replaying the same command) and withdraw the stored draft, not only clear the screen.
    await page.locator('#annotation-question').selectOption('definition');
    const lost='Het zorgplan is een overzicht van afspraken.';
    let dropAnswer=true;
    await page.route('**/annotations/api',async route=>{
      if(dropAnswer && route.request().method()==='POST') {
        dropAnswer=false;
        await route.fetch();                       // the kernel stores the draft ...
        return route.abort('connectionreset');      // ... but the browser never hears the answer
      }
      return route.continue();
    });
    const sent=writes.length;
    await tasks.selectText(page,page.locator('[data-source-block]').filter({hasText:lost}),lost);
    await page.getByRole('button',{name:'Opslaan opnieuw proberen',exact:true}).waitFor();
    const stored=(await read()).entries.filter(entry=>entry.status!=='withdrawn');
    assert.equal(stored.length,1,'the lost answer hid a stored draft');
    await page.unroute('**/annotations/api');
    await trash.click();
    await page.getByRole('button',{name:'Verwijderen',exact:true}).click();
    await page.getByText('Weggehaald.',{exact:true}).waitFor();
    assert.equal((await read()).entries.filter(entry=>entry.status!=='withdrawn').length,0,'the stored draft is withdrawn');
    const replayed=writes.slice(sent);
    assert.equal(replayed[0].command_id,replayed[1].command_id,'the unknown save is replayed with the same command');
    assert.equal(replayed.at(-1).selection.status,'withdrawn');
    assert.equal(await page.getByRole('button',{name:'Opslaan opnieuw proberen',exact:true}).isVisible(),false);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
