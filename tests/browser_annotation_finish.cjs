const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

(async()=>{
  const base=process.env.METIS_BROWSER_BASE, out=process.env.METIS_BROWSER_OUTPUT;
  const m=await (await fetch(base+'/browser-manifest')).json();
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  try {
    const page=await browser.newPage({viewport:{width:390,height:838},hasTouch:true,deviceScaleFactor:2});
    const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.setDefaultTimeout(5000);
    await page.goto(base+'/login');
    await page.fill('[name=username]','annotator');
    await page.fill('[name=password]','fixture-only');
    await Promise.all([page.waitForURL(u=>u.pathname!='/login'),page.click('button[type=submit]')]);
    const open=base+'/annotations?document='+m.document;
    const ref=base+'/reference';
    const shot=name=>page.screenshot({path:out+'/'+name+'.png',fullPage:true});
    const group=page.locator('#recommendation>summary');
    const rows=page.locator('#recommendation .statement:visible');
    const first=page.locator('#row-0>summary');
    const measures=()=>page.locator('h1,.title,h2,.group>summary,.total,.ready,.hint,.btn-primary,.back,.statement:visible>summary,.more,.detail:visible,dt:visible,.origin:visible,.actions:visible a').evaluateAll(nodes=>nodes.map(el=>{
      const {x,y,width,height}=el.getBoundingClientRect();
      return [el.className || el.tagName,...[x,y,width,height].map(Math.round)];
    }));
    await page.goto(ref);
    const closed=await measures();
    assert.equal(await page.locator('details[open]').count(),0);
    assert.deepEqual(await page.locator('.group>summary b,.total b').allTextContents(),['16','3','5','24']);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollHeight<=838));
    await shot('overzicht');
    await group.tap();
    assert.equal(await rows.count(),3);
    const expanded=await measures();
    await shot('uitspraken');
    await first.tap();
    const detail=await measures();
    assert.deepEqual(await page.locator('.detail:visible dt').allTextContents(),
      ['Specifieke doelgroep','Voorwaarde','Onderbouwing']);
    assert.deepEqual(await page.locator('.detail:visible dd').allTextContents(),
      ['Volwassenen','Bij aanhoudende jeuk.','Een studie vond minder huidletsel bij dagelijkse controle.']);
    assert.deepEqual(await page.locator('.ready').evaluate(el=>[getComputedStyle(el).backgroundColor,
      getComputedStyle(el).color,getComputedStyle(el).fontSize,getComputedStyle(el).fontWeight]),
      ['rgb(232, 247, 241)','rgb(18, 101, 78)','15px','600']);
    await shot('details');
    const report={closed,expanded,detail};
    assert.equal(await page.locator('.origin:visible').innerText(),'Pagina 4 · William · 12 december');
    await rows.nth(1).locator('summary').press('Enter');
    assert.equal(await page.locator('.detail:visible').count(),2);
    assert.equal(await rows.nth(1).locator('.origin').innerText(),'Jan · 13 december');
    assert.equal(await rows.nth(2).locator('.origin').count(),0);
    await first.press('Space');
    assert.equal(await page.locator('.detail:visible').count(),1);
    await page.getByText('Toon de overige 13 aanbevelingen').tap();
    assert.equal(await rows.count(),16);
    assert.deepEqual(await rows.evaluateAll(rr=>rr.map(r=>r.id)),Array.from({length:16},(_,i)=>'row-'+i));
    for(const n of [0,1,3,4]){
      await page.goto(ref+'?count='+n);
      assert.equal(await group.count(),Number(n>0));
      if(n) await group.click();
      assert.equal(await rows.count(),Math.min(n,3));
      const more=page.locator('#recommendation .more');
      assert.equal(await more.count(),Number(n>3));
      if(n===4){
        assert.equal(await more.innerText(),'Toon de overige 1 aanbeveling');
        await more.click();
        assert.equal(await rows.count(),4);
      }
    }
    await page.goto(ref+'?drafts=2');
    await shot('concepten');
    assert.match(await page.locator('.warning').innerText(),/Er zijn nog 2 concepten/);
    assert.equal(await page.locator('.repair').count(),2);
    assert.deepEqual(await page.locator('.repair small').allInnerTexts(),Array(2).fill('Vul de ontbrekende velden aan.'));
    for(const i of [0,1]) assert.equal(new URL(await page.locator('.repair').nth(i).getAttribute('href'),base).searchParams.get('annotation'),String(i));
    assert.equal(await page.locator('.btn-primary,.ready').count(),0);
    assert.equal(await page.locator('.total b').innerText(),'24');
    for(const width of [320,390,1440]){
      for(const zoom of [1,2]){
        await page.setViewportSize({width:width/zoom,height:838/zoom});
        await page.goto(ref);
        await group.press('Enter');
        await first.press('Space');
        assert.equal(await page.locator('.detail:visible').count(),1);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),width+'@'+zoom);
        if(width!==390 && zoom===1) await shot('detail-'+width);
        assert.equal(await page.locator('summary:focus').evaluate(n=>getComputedStyle(n).outlineWidth),'2px');
        await page.locator('.back').scrollIntoViewIfNeeded();
        await group.click();
        assert.equal(await rows.count(),0);
      }
    }
    await page.setViewportSize({width:390,height:838});
    for(const change of ['moved','removed']){
      await page.goto(ref);
      await group.click();
      await page.locator('#recommendation .more').click();
      await page.locator('#row-7>summary').click();
      await page.route('**/annotations?*',route=>route.fulfill({status:200,body:'Editor'}),{times:1});
      await page.locator('#row-7 .actions a').last().click();
      await page.goto(ref+'?'+change+'=true');
      if(change==='moved'){
        await page.locator('#definition[open] #row-7[open]').waitFor();
        assert.equal(await page.locator('#definition>summary b').innerText(),'4');
      }else{
        assert.equal(await page.locator('.total b').innerText(),'23');
        await page.locator('#row-8>summary:focus').waitFor();
      }
    }
    await page.goto(open+'&view=source');
    const read=()=>page.evaluate(async sid=>(await fetch('/annotations/api?document='+sid)).json(),m.document);
    const before=await read();
    const filter=page.locator('[data-status="draft"]');
    if(await filter.first().isVisible()) await filter.first().click();
    await page.getByRole('link',{name:/Open selectieoverzicht|Annoteren afronden en controleren/}).click();
    await page.locator('.total').waitFor();
    assert.equal(await page.locator('.total b').innerText(),'43');
    assert.equal(await page.locator('.statement').count(),41);
    assert.match(await page.locator('.warning').innerText(),/Buiten de drie typen meegeteld: 2/);
    await group.click();
    await page.locator('#recommendation .more').click();
    const row=page.locator('#row-'+m.ids[0]);
    await row.locator('summary').click();
    assert.match(await row.innerText(),/gedeeld/);
    assert.ok((await row.innerText()).includes(m.why));
    assert.equal(await page.getByRole('button',{name:/verwijderen|wijzigen/i}).count(),0);
    const after=await read();
    assert.deepEqual(after.entries,before.entries);
    assert.equal(after.generation,before.generation);
    const target=row.locator('.actions a');
    const finish=page.url();
    await target.first().click();
    await page.waitForFunction(()=>getSelection().toString().length>0);
    assert.equal(await page.evaluate(()=>getSelection().toString()),m.statements[0].split(' Bespreek')[0]);
    await page.goto(finish);
    await row.locator('.detail').waitFor();
    await row.scrollIntoViewIfNeeded();
    const priorTop=(await row.boundingBox()).y;
    await target.last().click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('annotation'),m.ids[0]);
    await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
    await row.locator('.detail').waitFor();
    assert.ok(Math.abs((await row.boundingBox()).y-priorTop)<4);
    assert.equal(await rows.count(),38);
    const repeated=await (await fetch(base+'/repeated')).json();
    await page.goto(base+'/annotations?document='+repeated.document+'&overview=true&finish=true');
    await group.click();
    await rows.first().locator('summary').click();
    await page.getByText('Bekijk in bron',{exact:true}).click();
    await page.waitForFunction(()=>getSelection().toString().length>0);
    const selection=await page.evaluate(()=>({
      text:getSelection().toString(),
      block:getSelection().anchorNode.parentElement.closest('[data-source-block]').id
    }));
    assert.equal(selection.text,repeated.text);
    assert.equal(selection.block,repeated.last);
    assert.notEqual(selection.block,repeated.first);
    await page.goBack();
    await rows.first().locator('.detail').waitFor();
    await group.click();
    assert.equal(await rows.count(),0);
    let confirmations=0;
    await page.route('**/annotations/finalize',async route=>{
      confirmations++;
      assert.ok(route.request().postData().includes('command_id'));
      await route.fulfill({status:204});
    });
    const confirm=page.getByRole('button',{name:'Annotatie afronden'});
    await Promise.all([page.waitForResponse('**/annotations/finalize'),confirm.dblclick()]);
    assert.ok(await confirm.isDisabled());
    assert.equal(confirmations,1);
    report.confirmations=confirmations;
    assert.deepEqual(errors,[]);
    report.total=43;
    report.generation=[before.generation,after.generation];
    fs.writeFileSync(out+'/finish.json',JSON.stringify(report,null,2));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
