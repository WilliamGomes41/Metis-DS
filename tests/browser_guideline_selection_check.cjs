const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
  const base=process.env.METIS_BROWSER_BASE, out=process.env.METIS_BROWSER_OUTPUT;
  const m=await (await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const context=await browser.newContext({viewport:{width:1440,height:1000}});
    const page=await context.newPage();
    page.setDefaultTimeout(9000);
    const errors=[], requests=[];
    page.on('pageerror',e=>{errors.push(e.message); console.error(e.message);});
    page.on('request',req=>{
      const url=new URL(req.url());
      if(url.pathname.startsWith('/annotations/')) requests.push([req.method(),url.pathname]);
    });
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),m.document);
    const open=base+'/annotations?document='+m.document;
    const rows=page.locator('#annotation-saved-list li[data-annotation-id]');
    const row=i=>page.locator('#annotation-saved-list [data-annotation-id="'+m.ids[i]+'"]');
    const order=page.locator('#annotation-order');
    const ids=()=>rows.evaluateAll(nodes=>nodes.map(n=>n.dataset.annotationId));
    const expected=m.statements.map((_,i)=>m.ids[i]);
    async function collect() {
      const result=await ids(), headings=page.locator('#annotation-saved-list h3');
      const heads=await headings.allTextContents();
      const next=page.locator('[data-delta="1"]');
      if(await next.isVisible()) {
        await next.click();
        result.push(...await ids());
        heads.push(...await headings.allTextContents());
        await page.locator('[data-delta="-1"]').click();
      }
      return {result,heads:[...new Set(heads)]};
    }
    async function grouped() {
      const {heads,result}=await collect();
      assert.deepEqual(heads,['Aanbeveling (38)','Begripsomschrijving (1)','Kennisbevinding (2)','Nog geen type (1)','Toelichting (1)']);
      assert.deepEqual(result,[...expected.filter((_,i)=>![2,3,39,40,41].includes(i)),
        ...[2,3,41,39,40].map(i=>m.ids[i])]);
    }
    await page.goto(base+'/login');
    await page.fill('[name=username]','annotator');
    await page.fill('[name=password]','fixture-only');
    await Promise.all([page.waitForURL(u=>u.pathname!='/login'),page.click('button[type=submit]')]);
    await page.goto(open+'&view=source');
    await rows.nth(39).waitFor();
    assert.deepEqual((await collect()).result,expected);
    await page.locator('[data-view=type]').press('Enter');
    await grouped();
    await page.locator('[data-view=source]').click();
    assert.deepEqual((await collect()).result,expected);
    await page.locator('[data-view=type]').click();
    await page.getByRole('link',{name:'Open selectieoverzicht'}).click();
    await require('./browser_finish_route.cjs').checkSourcePanel(page);
    await row(0).locator('summary').waitFor();
    await grouped();
    assert.equal(await order.inputValue(),'type');
    const before=await read();
    requests.length=0;
    await order.press('Home');
    const sourceOrder=await ids();
    const statements=await rows.locator('summary').allTextContents();
    assert.deepEqual(sourceOrder,expected);
    assert.deepEqual(await rows.locator('summary').evaluateAll(nodes=>nodes.map(n=>n.textContent.split(' · ').slice(1).join(' · '))),m.statements);
    assert.match(await page.locator('#annotation-saved-summary').textContent(),/43 kaarten/);
    assert.equal(await rows.locator('.remove-card').count(),43);
    assert.equal(await rows.locator('[data-open-card]').count(),43);
    await row(0).locator('summary').click();
    await row(1).locator('summary').press('Enter');
    const expanded=await rows.locator('details[open]').count();
    assert.equal(expanded,2);
    await order.selectOption('type');
    await grouped();
    assert.equal(await rows.locator('details[open]').count(),2);
    await row(0).locator('summary').press('Space');
    assert.equal(await row(1).locator('details[open]').count(),1);
    assert.equal(await rows.locator('details[open]').count(),1);
    const openAfterClose=await rows.locator('details[open]').count();
    for(const i of [0,2,3]) await row(i).locator('summary').click();
    const descriptions=[];
    for(const i of [0,1,2,3]) {
      const content=await row(i).locator('dl').innerText();
      descriptions.push(content);
      assert.equal(content.includes(m.condition),i<2);
      assert.equal(content.includes(m.exception),i===1);
      assert.equal(content.includes(m.why),i===0);
      assert.equal(content.includes(m.boundary),i===2);
      assert.match(content,/Bronblok/);
    }
    assert.equal(await page.locator('#annotation-controls').isVisible(),false);
    const reads=[...requests];
    const headings=await page.locator('#annotation-saved-list h3').allTextContents();
    assert.deepEqual(reads,[]);
    const after=await read();
    assert.deepEqual(after.entries,before.entries);
    assert.equal(after.generation,before.generation);
    assert.deepEqual(after.object_bindings,before.object_bindings);
    for(const width of [1440,390]) {
      await page.setViewportSize({width,height:960});
      await row(0).scrollIntoViewIfNeeded();
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await page.screenshot({path:out+'/selection-'+width+'.png'});
    }
    await page.setViewportSize({width:1440,height:1000});
    await row(1).locator('[data-open-card]').click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('annotation'),m.ids[1]);
    assert.match(await page.locator('#annotation-simple-rows').innerText(),/dag 01/);
    await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
    await row(1).locator('summary').waitFor();
    assert.equal((await read()).generation,before.generation);
    await page.waitForFunction(id=>document.activeElement.id==='saved-'+id,m.ids[1]);
    await page.screenshot({path:out+'/return.png'});
    await row(1).locator('.remove-card').click();
    await page.waitForFunction(()=>document.querySelector('#annotation-saved-summary')?.textContent.includes('42 kaarten'));
    await page.reload();
    await rows.nth(41).waitFor();
    assert.equal(await row(1).count(),0);
    assert.equal(await rows.count(),42);
    const withdrawn=await read();
    assert.equal(withdrawn.generation,before.generation+1);
    assert.deepEqual(withdrawn.entries.filter(e=>e.annotation_id!==m.ids[1]),before.entries.filter(e=>e.annotation_id!==m.ids[1]));
    assert.equal(withdrawn.entries.find(e=>e.annotation_id===m.ids[1]).status,'withdrawn');
    const tasks=require('./browser_annotation_tasks.cjs');
    const stale=await context.newPage();
    await stale.goto(open+'&overview=true');
    const oldRow=stale.locator('[data-annotation-id="'+m.ids[4]+'"]');
    await oldRow.locator('.remove-card').waitFor();
    await row(4).locator('[data-open-card]').click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await page.locator('#annotation-question').locator('input[value=factual_finding]').click();
    const extra='Losse tekst.';
    await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:extra}),extra,'core');
    await order.selectOption('source');
    await order.press('End');
    await page.locator('#annotation-simple-rows dd[data-row=core]').getByText(extra,{exact:true}).waitFor();
    await page.locator('#annotation-ready:enabled').click();
    await page.waitForFunction(id=>document.activeElement.id==='saved-'+id,m.ids[4]);
    assert.match(await row(4).locator('summary').innerText(),/Kennisbevinding .*dag 04.*Losse tekst/);
    const changed=await read();
    const card=changed.entries.find(e=>e.annotation_id===m.ids[4]);
    assert.equal(card.object_type,'factual_finding');
    assert.equal(card.status,'ready');
    assert.deepEqual(card.ranges.filter(a=>a.role==='core').map(a=>a.quote),[m.statements[4],extra]);
    assert.equal(await order.inputValue(),'type');
    await page.screenshot({path:out+'/changed.png'});
    const refused=stale.waitForResponse(r=>r.request().method()==='POST' && new URL(r.url()).pathname==='/annotations/api');
    await oldRow.locator('.remove-card').click();
    assert.equal((await refused).status(),409);
    await stale.getByRole('link',{name:'Open de actuele selectie'}).click();
    await oldRow.locator('summary').filter({hasText:extra}).waitFor();
    assert.deepEqual((await read()).entries,changed.entries);
    await stale.close();
    assert.deepEqual(errors,[]);
    const updated=await row(4).locator('summary').innerText();
    await page.getByRole('link',{name:'Terug naar annoteren'}).click();
    await rows.nth(39).waitFor();
    assert.equal(await page.locator('[data-view=type]').getAttribute('aria-pressed'),'true');
    const {heads:savedHeadings,result}=await collect();
    assert.equal(result.length,42);
    await page.screenshot({path:out+'/saved.png'});
    fs.writeFileSync(out+'/selection.json',JSON.stringify({expanded,openAfterClose,reads,descriptions,
      headings,savedHeadings,statements,updated,sourceOrder,expected,unchanged:after.generation,count:expected.length,remaining:result.length,
      generation:before.generation,after:withdrawn.generation,errors}));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
