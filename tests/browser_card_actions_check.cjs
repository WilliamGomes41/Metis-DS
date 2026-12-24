// #1254/#1255: the worker selects the statement; the card closes with an icon.
// #1253 B1 (GO projectlead 2026-12-03): the card has no separate "Nieuwe annotatie" shortcut.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const tasks=require('./browser_annotation_tasks.cjs');

(async()=>{
  const base=process.env.METIS_BROWSER_BASE,output=process.env.METIS_BROWSER_OUTPUT;
  const manifest=await(await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[],offers=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',request=>{if(new URL(request.url()).pathname==='/annotations/passage-offer') offers.push(request.url());});
    await page.goto(base+'/login');
    await page.locator('[name=username]').fill(manifest.username);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(url=>url.pathname!='/login'),page.locator('button[type=submit]').click()]);
    await page.goto(base+'/ingest');
    const first='Het zorgplan is een overzicht van afspraken.',second='Controleer de huid dagelijks.';
    await page.locator('[name=file]').setInputFiles({name:'saved.html',mimeType:'text/html',
      buffer:Buffer.from('<html><body><p>'+first+'</p><p>'+second+'</p><p>Tijdens de ochtendronde.</p><p>Dit blijkt uit het onderzoek.</p></body></html>')});
    for(const [name,value] of Object.entries({title:'Kaartacties',version:'1',date:'2026-12-03',family:'test'}))
      await page.locator(`[name=${name}]`).fill(value);
    await page.locator('[name=class_]').selectOption('richtlijn');
    await page.locator('[name=review_option][value=uploader_sole]').check();
    await Promise.all([page.waitForURL(url=>url.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
    const sid=new URL(page.url()).searchParams.get('document');
    await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
    await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    await page.locator('#annotation-question').selectOption('recommendation');
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),sid);

    // F1: an empty card asks for the worker's own statement; Metis proposes none.
    await page.locator('#annotation-simple-heading').getByText('Selecteer de uitspraak in de bron',{exact:true}).waitFor();
    assert.equal(await page.locator('#annotation-offer, #annotation-take-offer, #annotation-skip-offer').count(),0);
    assert.equal(await page.getByRole('button',{name:'Overnemen',exact:true}).count(),0);
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:second}),second,'core');
    await page.locator('#annotation-simple-rows dd[data-row=core]').getByText(second,{exact:true}).waitFor();
    await page.locator('#annotation-ready:enabled').click();
    await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    await page.locator('#annotation-simple-heading').getByText('Kies eerst een centrale vraag',{exact:true}).waitFor();
    const saved=(await read()).entries;
    assert.equal(saved.length,1);
    assert.deepEqual(saved[0].ranges.map(range=>range.role),['core']);

    // F2: a saved card closes with an icon whose accessible name stays "Sluit kaart".
    await page.locator('#annotation-saved-list a').filter({hasText:second.slice(0,20)}).click();
    await page.waitForURL(url=>url.searchParams.get('annotation')===saved[0].annotation_id);
    const close=page.getByRole('link',{name:'Sluit kaart',exact:true});
    await close.waitFor();
    assert.equal((await close.innerText()).trim(),'','the close action shows an icon, not text');
    assert.equal(await close.locator('svg[aria-hidden=true]').count(),1);
    assert.equal(await close.getAttribute('title'),'Sluit kaart');
    assert.equal(await page.locator('#annotation-new-card').count(),0);
    assert.equal(await page.getByRole('link',{name:'Nieuwe annotatie',exact:true}).count(),0);
    for(const width of [1440,1024,768,375]) {
      await page.setViewportSize({width,height:900});
      const box=await close.boundingBox();
      assert.ok(box.width>=44 && box.height>=44,'touch target at '+width+'px');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'no horizontal scroll at '+width+'px');
      await close.scrollIntoViewIfNeeded();
      // The card actions are one row of one height: save, close and delete line up (#1253 follow-up).
      const boxes=await Promise.all(['#annotation-ready','#annotation-close-card','#annotation-discard-card']
        .map(selector=>page.locator(selector).boundingBox()));
      for(const box of boxes) {
        assert.ok(Math.abs(box.height-boxes[0].height)<=1,'equal height at '+width+'px');
        assert.ok(Math.abs(box.y-boxes[0].y)<=1,'one line at '+width+'px');
      }
      await page.locator('.annotation-task-actions').screenshot({path:output+'/card-actions-'+width+'.png'});
    }
    await close.focus();
    assert.notEqual(await close.evaluate(link=>getComputedStyle(link).outlineStyle),'none','keyboard focus is visible');
    await page.keyboard.press('Enter');
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    assert.deepEqual(offers,[],'opening, saving and closing never ask Metis for a statement');
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
