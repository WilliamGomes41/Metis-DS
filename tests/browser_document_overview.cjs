const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {METIS_BROWSER_BASE:base,METIS_BROWSER_OUTPUT:out}=process.env;
const observed={};
const tasks=require('./browser_annotation_tasks.cjs');

async function small(page) {
  await page.goto(base+'/ingest');
  const phrases=['Controleer de huid dagelijks.','Bespreek het resultaat.','Noteer de uitkomst.'];
  await page.locator('[name=file]').setInputFiles({name:'klein.html',mimeType:'text/html',
    buffer:Buffer.from('<html><body>'+phrases.map(text=>'<p>'+text+'</p>').join('')+'</body></html>')});
  for(const [name,value] of Object.entries({title:'Kleine selectie',version:'1',date:'2026-11-17',family:'test'}))
    await page.locator('[name='+name+']').fill(value);
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await Promise.all([page.waitForURL(u=>u.pathname==='/annotations'),page.locator('#ingest-submit').click()]);
  await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).click();
  await page.getByRole('button',{name:'Bevestig en ga annoteren',exact:true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  const panel=page.locator('#annotation-saved');
  assert.equal(await panel.isVisible(),false);
  observed.stepOneVisible=await panel.isVisible();
  await tasks.reviewGuideline(page);
  const title=n=>'Kennisobjecten in dit document ('+n+')';
  const heading=n=>page.getByRole('region',{name:title(n),exact:true}).waitFor();
  await heading(0);
  observed.empty=await panel.locator('#annotation-saved-summary').innerText();
  await panel.getByText('Nog geen kennisobjecten opgeslagen',{exact:true}).waitFor();
  assert.equal(await panel.locator('button:visible,input:visible').count(),0);
  await page.screenshot({path:out+'/leeg.png'});
  const add=async text=>{
    await page.locator('#annotation-question input[value=recommendation]').click();
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:text}),text,'core');
    await page.locator('#annotation-ready:enabled').waitFor();
  };
  const save=async()=>{
    await page.locator('#annotation-ready:enabled').click();
    await page.locator('#annotation-question:enabled:not(:has(:checked)) legend').waitFor();
  };
  await add(phrases[1]);
  await heading(1);
  observed.singleControls=await panel.locator('button:visible,input:visible').count();
  assert.equal(await panel.locator('button:visible,input:visible').count(),0);
  await panel.getByText('Concept',{exact:true}).waitFor();
  await page.setViewportSize({width:390,height:900});
  await page.locator('#annotation-close-card').click();
  await heading(1);
  await page.locator('#annotation-question:enabled:not(:has(:checked)) legend').waitFor();
  await page.screenshot({path:out+'/een-concept.png',fullPage:true});
  await panel.getByRole('link').click();
  await page.locator('#annotation-ready:enabled').waitFor();
  await save();
  await panel.getByText('Gereed',{exact:true}).waitFor();
  await add(phrases[0]);
  await heading(2);
  assert.equal(await panel.locator('[data-view=type]').isVisible(),false);
  await panel.locator('[data-view=recent]').click();
  observed.singleType=await panel.locator('[data-view]:visible').allInnerTexts();
  await panel.locator('[data-status=draft]').click();
  assert.equal(await panel.locator('li').count(),1);
  await save();
  await panel.getByText('Geen kennisobjecten met deze filters').waitFor();
  await panel.locator('[data-status=all]').click();
  assert.equal(await panel.locator('li').count(),2);
  await add(phrases[2]);
  await heading(3);
  await page.locator('#annotation-discard-card').click();
  await page.locator('#annotation-discard-yes').click();
  await heading(2);
  assert.equal(await panel.getByText(phrases[2]).count(),0);
  observed.afterDelete=await panel.locator('li').count();
  await page.screenshot({path:out+'/twee.png'});
}

async function overview(page,m) {
  const url=base+'/annotations?document='+m.document+'&view=source';
  const rows=page.locator('#annotation-saved-list li[data-annotation-id]');
  const ids=()=>rows.evaluateAll(nodes=>nodes.map(n=>n.dataset.annotationId));
  const all=m.statements.map((_,i)=>m.ids[i]);
  const filter=name=>page.locator('#annotation-filters [data-status='+name+']');
  const view=name=>page.locator('#annotation-views [data-view='+name+']');
  const next=page.locator('[data-delta="1"]');
  const saved=page.locator('#annotation-saved');
  const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),m.document);
  const responses=[];
  page.on('response',async r=>{
    if(r.url().includes('/annotations/saved-cards?') && r.url().includes('selection=true'))
      responses.push(...(await r.json()).entries);
  });
  await page.goto(url);
  await rows.nth(39).waitFor();
  const before=await read();
  observed.title=await saved.locator('h2').innerText();
  observed.statuses=await saved.locator('button[data-status]').allInnerTexts();
  const count=status=>before.entries.filter(e=>e.status===status).length;
  assert.equal(count('draft')+count('ready'),43);
  assert.equal(await saved.locator(':scope > :visible').first().innerText(),'Kennisobjecten in dit document (43)');
  assert.equal(await page.locator('#annotation-order').count(),0);
  assert.equal(await view('source').getAttribute('aria-pressed'),'true');
  assert.deepEqual(await ids(),all.slice(0,40));
  await next.click();
  assert.deepEqual(await ids(),all.slice(40));
  await view('recent').press('Enter');
  assert.equal((await ids())[0],m.ids[42]);
  observed.latestSourceIndex=all.indexOf((await ids())[0]);
  assert.equal(await view('recent').getAttribute('aria-pressed'),'true');
  observed.pressed=await saved.locator('[data-view][aria-pressed=true]').allInnerTexts();
  await view('type').tap();
  const grouped=await ids();
  assert.equal(await saved.locator('h3').first().innerText(),'Aanbeveling (38)');
  assert.deepEqual(grouped.slice(0,38),all.filter((_,i)=>![2,3,39,40,41].includes(i)));
  await next.click();
  const groupedOrder=[...grouped,...await ids()];
  observed.unique=new Set(groupedOrder).size;
  observed.pages=[grouped.length,await rows.count()];
  assert.deepEqual([...groupedOrder].sort(),[...all].sort());
  await view('source').click();
  for(const [status,label] of [['ready','Gereed'],['draft','Concept']]) {
    const button=filter(status);
    assert.equal(await button.innerText(),label+' ('+count(status)+')');
    await button.click();
    assert.equal(await button.getAttribute('aria-pressed'),'true');
    assert.deepEqual(await ids(),all.filter(id=>before.entries.some(e=>e.annotation_id===id && e.status===status)).slice(0,40));
  }
  const row=rows.first();
  assert.equal(await row.locator('.annotation-saved-status').innerText(),'Concept');
  assert.match(await row.locator('.annotation-saved-detail').innerText(),/\S+ · Bronblok \d+/);
  assert.ok((await row.locator('a').innerText()).length>5);
  assert.doesNotMatch(await row.innerText(),/opgeslagen/i);
  observed.draft=await row.innerText();
  const open=page.getByLabel('Met openstaande punten');
  await open.check();
  const flagged=responses.filter(e=>e.status==='draft' && e.has_findings);
  observed.openDrafts=flagged.length;
  assert.ok(flagged.length && flagged.length<count('draft'));
  assert.deepEqual(await ids(),all.filter(id=>flagged.some(e=>e.annotation_id===id)).slice(0,40));
  // Check all combinations against stored versions, including an empty intersection.
  const stored=new Map(responses.map(e=>[e.annotation_id,e]));
  for(const onlyOpen of [true,false]) {
    await open.setChecked(onlyOpen);
    for(const status of ['ready','draft','all']) {
      await filter(status).click();
      const matches=all.filter(id=>(!onlyOpen || stored.get(id).has_findings) &&
        (status==='all' || stored.get(id).status===status));
      for(const mode of ['type','recent','source']) {
        await view(mode).click();
        const expected=[...matches];
        if(mode==='type') expected.sort((a,b)=>groupedOrder.indexOf(a)-groupedOrder.indexOf(b));
        if(mode==='recent') expected.sort((a,b)=>stored.get(b).modified_us-stored.get(a).modified_us);
        assert.deepEqual(await ids(),expected.slice(0,40),[mode,status,onlyOpen].join('/'));
      }
    }
  }
  await filter('all').click();
  assert.deepEqual(await ids(),all.slice(0,40));
  for(const width of [1440,390,320]) {
    observed[width]=await saved.evaluate(n=>n.getBoundingClientRect().top-n.previousElementSibling.getBoundingClientRect().bottom);
    await page.setViewportSize({width,height:950});
    await saved.scrollIntoViewIfNeeded();
    assert.ok(await saved.evaluate(panel=>{
      const card=panel.previousElementSibling;
      return card.matches('.annotation-current-card') && panel.getBoundingClientRect().top-card.getBoundingClientRect().bottom>=12 &&
        getComputedStyle(panel.parentElement).backgroundColor==='rgba(0, 0, 0, 0)' &&
        document.documentElement.scrollWidth<=innerWidth && panel.scrollWidth<=panel.clientWidth;
    }), 'Panelen op '+width);
    for(const button of await saved.locator('button:visible').all()) {
      assert.ok((await button.boundingBox()).height>=44);
      if(await button.isEnabled()) await button.click({trial:true,timeout:2500});
    }
    if(width===1440) {
      await page.setViewportSize({width,height:1460});
      await saved.scrollIntoViewIfNeeded();
    }
    await page.screenshot({path:out+'/overzicht-'+width+'.png',fullPage:true});
  }
  await page.setViewportSize({width:1440,height:950});
  await filter('draft').click();
  await view('type').click();
  await next.click();
  const target=rows.last(),id=await target.getAttribute('data-annotation-id');
  await target.locator('a').click();
  await page.waitForURL(u=>u.searchParams.get('annotation')===id);
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await page.locator('#saved-'+id+'[aria-current]').waitFor();
  const quote=m.statements[all.indexOf(id)];
  await page.locator('[data-source-block] mark[data-current]').filter({hasText:quote}).first().waitFor();
  const card=page.locator('#annotation-simple-rows'),text=await card.innerText();
  const context=page.locator('#annotation-document-context');
  const confirmed=await context.textContent();
  await page.locator('[data-source-block] mark[data-current]').filter({hasText:quote}).first().evaluate(n=>{
    const range=document.createRange();range.selectNodeContents(n);
    const selection=getSelection();selection.removeAllRanges();selection.addRange(range);
  });
  const selected=await page.evaluate(()=>getSelection().toString());
  assert.ok(selected.includes(quote));
  await view('recent').click();
  await filter('ready').click();
  assert.equal(await card.innerText(),text);
  assert.equal(await context.textContent(),confirmed);
  assert.equal(await page.evaluate(()=>getSelection().toString()),selected);
  observed.selection=await page.evaluate(()=>getSelection().toString());
  observed.quote=quote;
  assert.equal(new URL(page.url()).searchParams.get('annotation'),id);
  assert.deepEqual((await read()).entries,before.entries);
  await filter('draft').click();
  await view('type').click();
  await next.click();
  await page.locator('#annotation-close-card').click();
  await page.waitForFunction(key=>document.activeElement.id==='saved-'+key,id);
  assert.equal(await filter('draft').getAttribute('aria-pressed'),'true');
  assert.equal(await view('type').getAttribute('aria-pressed'),'true');
  assert.ok((await ids()).includes(id));
  observed.returnPage=await page.locator('#annotation-pages span').innerText();
  await page.screenshot({path:out+'/terug.png'});
  const finish=page.getByRole('button',{name:'Annoteren afronden en controleren'});
  assert.ok(await finish.evaluate(n=>!n.closest('#annotation-saved,.annotation-current-card')));
  await finish.click();
  await page.getByRole('heading',{name:'Annotatie afronden',exact:true}).waitFor();
  observed.checkCount=Number(await page.locator('.total b').innerText());
  const links=await page.locator('a[href*="annotation="]').evaluateAll(nodes=>
    nodes.map(node=>new URL(node.href).searchParams.get('annotation')));
  assert.deepEqual([...new Set(links)].sort(),[...all].sort());
  assert.equal(await page.locator('.statement').count(),41);
  assert.deepEqual((await read()).entries,before.entries);
  await page.screenshot({path:out+'/controle.png'});
  await page.route('**/annotations/saved-cards?*',async route=>{
    const response=await route.fetch(),json=await response.json();
    for(const e of json.entries) { delete e.has_findings; e.modified_us=1; }
    await route.fulfill({response,json});
  });
  await page.goto(url);
  await rows.first().waitFor();
  await filter('all').click();
  assert.equal(await open.isVisible(),false);
  await view('recent').click();
  assert.deepEqual(await ids(),all.slice(0,40));
}

(async()=>{
  const m=await (await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const page=await browser.newPage({hasTouch:true,viewport:{width:1440,height:950}});
    page.setDefaultTimeout(12000);
    const errors=[];
    page.on('pageerror',e=>{errors.push(e.message);console.error(e.message);});
    await page.goto(base+'/login');
    await page.fill('[name=username]',m.username || 'annotator');
    await page.fill('[name=password]',m.password || 'fixture-only');
    await Promise.all([page.waitForURL(u=>u.pathname!='/login'),page.click('button[type=submit]')]);
    try { if(m.ids) await overview(page,m); else await small(page); }
    catch(error) {
      console.error(await page.locator('#annotation-controls').innerText({timeout:2000}).then(s=>s.slice(0,500)).catch(()=>page.url()));
      throw error;
    }
    assert.deepEqual(errors,[]);
    fs.writeFileSync(out+'/observed.json',JSON.stringify(observed));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
