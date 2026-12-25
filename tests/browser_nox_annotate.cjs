const assert = require('node:assert/strict');
const {selectText} = require('./browser_annotation_tasks.cjs');
const {METIS_BROWSER_BASE:base,METIS_BROWSER_OUTPUT:output} = process.env;
async function read(path,method='GET') {
  const response=await fetch(base+path,{method});
  assert.ok(response.ok,path+' '+response.status);
  return response.json();
}

async function exercise(name,page,owl,panel) {
  page.setDefaultTimeout(16000);
  await page.addInitScript(()=>document.addEventListener('metis:annotation-cards-loaded',()=>{window.cardsLoaded=true;}));
  const status=panel.locator('.care-section:has(#nox-command) [role=status]');
  const input=panel.locator('#nox-command');
  const question=page.locator('#annotation-question');
  const open=async()=>{
    if(!await panel.isVisible()) await owl.click();
    await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
  };
  const send=async text=>{
    await open();
    await input.fill(text);
    await input.press('Enter');
  };
  const wait=async pattern=>{
    try {await status.filter({hasText:pattern}).waitFor();}
    catch(error) {console.error(await status.innerText(),await page.locator('#annotation-status').textContent());throw error;}
  };
  const ask=async(text,pattern)=>{await send(text);await wait(pattern);};
  const button=text=>status.getByRole('button',{name:text,exact:true});
  const apply=async()=>{await button('Toepassen').click();await wait(/opgeslagen|afgewezen/i);};
  const shots=async label=>{
    for(const width of [390,1440]) {
      await page.setViewportSize({width,height:width===390?844:940});
      await status.scrollIntoViewIfNeeded();
      await page.screenshot({path:output+'/'+label+'-'+width+'.png'});
      assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
    }
  };
  let sid,id,texts,tree;
  const state=()=>read('/edit-state/'+sid);
  const card=async()=> (await state()).entries.find(e=>e.annotation_id===id);
  const block=i=>page.locator('[data-source-block]').filter({hasText:texts[i]});
  const loaded=async()=>{
    await page.waitForFunction(()=>window.cardsLoaded);
    await page.locator('#annotation-document-search').waitFor({state:'attached'});
  };
  const start=async(kind='recommendation')=>{
    let ids;
    ({sid,ids,texts,tree}=await read('/edit-start/'+kind,'POST'));
    id=ids[kind==='shared'?1:0];
    await page.setViewportSize({width:1440,height:940});
    const checked=id && page.waitForResponse(r=>r.url().includes('/annotations/check?')&&r.url().includes(id));
    await page.goto(base+'/annotations?document='+sid+(id?'&annotation='+id:''));
    await loaded();
    if(checked) await checked;
  };
  const select=async(i,text=texts[i])=>{
    await page.evaluate(()=>{window.cardsLoaded=false;});
    const saved=page.waitForResponse(r=>r.url().endsWith('/annotations/api')&&r.request().method()==='POST');
    await selectText(page,block(i),text);
    assert.ok((await saved).ok());
    await page.waitForFunction(()=>document.querySelector('#annotation-status').textContent.includes('opgeslagen'));
    await loaded();
  };
  const reload=async()=>{
    await page.reload();
    await loaded();
    return card();
  };
  const manual=async code=>{
    const checked=page.waitForResponse(r=>r.url().includes('/annotations/check?'));
    if(code==='K12') await page.locator('[data-task=K12]').click();
    else {
      if(code!=='K11') await page.locator('#annotation-selection-menu').getByRole('button',{name:/^Toepass(?:ing|elijkheid)$/}).click();
      await page.locator(code==='K11'?'[data-add=condition]':'[data-task='+code+']').click();
    }
    assert.ok((await checked).ok());
  };
  if(name==='parity') {
    for(const [kind,task,label] of [['recommendation','K05','Uitzondering'],['definition','K11','Afbakening'],
      ['factual_finding','K12','Bewijskracht']]) {
      const results=[];
      for(const mouse of [false,true]) {
        await start(kind);
        await select(4);
        const before=await state();
        if(mouse) await manual(task);
        else {
          if(task==='K05') {
            await ask('Voorwaarde',/K04/);
            await shots('preview');
          }
          await ask(task==='K05'?'Ik bedoel uitzondering':label,task);
          assert.equal(await status.locator('strong').innerText(),texts[4]);
          assert.deepEqual(await state(),before);
          await apply();
        }
        const saved=await reload();
        assert.equal(saved.revision,before.entries[0].revision+1);
        assert.equal((await state()).versions,before.versions+1);
        assert.equal(saved.ranges.length,2);
        const link=saved.ranges[1];
        assert.deepEqual(link.tasks,[task]);
        assert.equal(link.quote,texts[4]);
        assert.ok(link.relationship_id.includes(id));
        assert.equal(saved.pending_range,null);
        // Independently created documents have their own card and block IDs.
        let actual=JSON.stringify([saved.object_type,saved.status,saved.revision,saved.ranges,saved.field_evidence]).replaceAll(id,'CARD');
        for(const a of saved.ranges) {
          const index=texts.indexOf(a.quote);
          assert.equal(a.block_id,await block(index).getAttribute('data-source-block'));
          actual=actual.replaceAll(a.block_id,'BLOCK'+index);
        }
        results.push(JSON.parse(actual));
      }
      assert.deepEqual(results[0],results[1]);
    }
    return;
  }
  if(name==='once') {
    await start('shared');
    const untouched=await state();
    await send('Passage delen');
    await page.locator('#annotation-sharing-options').waitFor();
    await page.locator('#annotation-sharing-options').getByRole('button',{name:'Annuleren'}).click();
    await page.locator('#annotation-sharing-options').waitFor({state:'hidden'});
    assert.deepEqual(await state(),untouched);
    await select(4);
    const before=await state(),current=await card();
    const shared=current.ranges.find(a=>a.role==='condition');
    assert.ok(shared.shared);
    const calls=[],writes=[];
    page.on('request',r=>{if(r.method()==='POST') calls.push(new URL(r.url()).pathname);});
    await page.route('**/annotations/api',async route=>{
      const body=route.request().postDataJSON();
      writes.push(body);
      if(writes.length===1) {
        const first=await route.fetch(),duplicate=await route.fetch();
        assert.ok(first.ok() && duplicate.ok());
        assert.deepEqual(await duplicate.json(),await first.json());
      }
      await route.abort();
    });
    await ask('Uitzondering',/K05/);
    const readback=page.waitForRequest(r=>r.url().endsWith('/raad/opdrachten') && r.postDataJSON().receipt);
    await button('Toepassen').evaluate(b=>{b.click();b.click();});
    await wait(/opgeslagen/i);
    assert.equal((await readback).postDataJSON().command.request_id,writes[0].command_id);
    const saved=await reload(),after=await state();
    assert.equal(writes.length,1);
    assert.equal(after.versions,before.versions+1);
    assert.equal(after.generation,before.generation+1);
    assert.deepEqual(after.receipts.filter(r=>!before.receipts.some(b=>r.command_id===b.command_id)),
      [{command_id:writes[0].command_id,actor_id:before.author}]);
    assert.deepEqual(saved.ranges.filter(a=>a.role==='condition'),[shared]);
    assert.deepEqual(saved.ranges.filter(a=>a.role==='exception').map(a=>a.quote),[texts[4]]);
    for(const other of before.entries.filter(e=>e.annotation_id!==id)) {
      assert.deepEqual(after.entries.find(e=>e.annotation_id===other.annotation_id),other);
      assert.deepEqual(other.ranges.find(a=>a.role==='condition').shared,shared.shared);
    }
    // A dropped request has no receipt. Even a late second approval must not retry.
    await page.unroute('**/annotations/api');
    await select(6);
    const unchanged=await state();
    await page.route('**/annotations/api',async route=>{writes.push(route.request().postDataJSON());await route.abort();});
    await ask('Voor wie',/K01/);
    await button('Toepassen').click();
    await wait(/Uitkomst onbekend/);
    await shots('unknown');
    await ask('ja',/herken ik niet/);
    assert.equal(writes.length,2);
    assert.deepEqual(await state(),unchanged);
    assert.ok(!calls.some(path=>/build|publish|finalize|share/.test(path)));
    return;
  }
  if(name==='selection') {
    await start('linked');
    await select(5,'Vraag naar pijn.');
    const before=await state();
    const extend=async()=>{
      await ask('Neem de vorige zin mee',/Toepassen/);
      assert.equal(await status.locator('strong').innerText(),texts[5]);
      assert.equal(await page.evaluate(()=>[...CSS.highlights.get('nox-candidate')][0].toString()),texts[5]);
    };
    await extend();
    const revoked=page.waitForResponse(r=>r.url().endsWith('/raad/opdrachten') && r.request().postDataJSON().cancel);
    await button('Annuleren').click();
    await wait(/Geannuleerd/);
    const response=await revoked;
    assert.ok(response.ok());
    assert.equal(await page.evaluate(async payload=>{
      delete payload.cancel;
      return (await fetch('/raad/opdrachten',{method:'POST',
        headers:{'Content-Type':'application/json','X-Nox':'annotations'},body:JSON.stringify(payload)})).status;
    },response.request().postDataJSON()),403);
    assert.deepEqual(await state(),before);
    assert.ok(!await page.evaluate(()=>CSS.highlights.has('nox-candidate')));
    await extend();
    await apply();
    const saved=await reload();
    assert.deepEqual(saved.ranges.filter(a=>a.role==='core').map(a=>a.quote),[texts[0],texts[5]]);
    assert.deepEqual(saved.ranges.find(a=>a.role==='condition'),before.entries[0].ranges.find(a=>a.role==='condition'));
    return;
  }
  if(name==='preview_only') {
    await start('empty');
    const searches=[];
    page.on('request',r=>{
      if(new URL(r.url()).pathname==='/annotations/document-context/search') searches.push(r.postDataJSON().role);
    });
    await ask('Zoek doelgroep van de richtlijn',/Richtlijn · Doelpopulatie/);
    assert.deepEqual(searches,['population']);
    await ask('Kies aanbeveling',/Bevestig eerst de algemene documentinformatie/);
    assert.equal(await question.evaluate(group=>group.querySelector('input:checked')?.value || ''),'');
    assert.deepEqual((await state()).entries,[]);
    await panel.locator('[data-care-close]').click();
    await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
    await loaded();
    await ask('Kies aanbeveling',/Toepassen/);
    await button('Toepassen').click();
    await wait(/Vraag gekozen/);
    assert.equal(await question.evaluate(group=>group.querySelector('input:checked')?.value || ''),'recommendation');
    await panel.locator('[data-care-close]').click();
    await select(5);
    const before=await state();
    assert.equal(before.entries[0].pending_range.quote,texts[5]);
    await ask('Markeer de tweede zin',/Mogelijke uitspraak/);
    await button('Laat vervallen').click();
    await wait(/vervallen/);
    assert.deepEqual(await state(),before);
    await ask('Markeer de tweede zin',/Mogelijke uitspraak/);
    await button('Gebruik deze selectie').click();
    await panel.waitFor({state:'hidden'});
    await page.locator('#annotation-selection-menu').waitFor();
    assert.equal(await page.evaluate(()=>getSelection().toString()),'Vraag naar pijn.');
    assert.deepEqual(await state(),before);
    await ask('Uitspraak',/Toepassen/);
    assert.equal(await status.locator('strong').innerText(),'Vraag naar pijn.');
    assert.deepEqual(await state(),before);
    await apply();
    await reload();
    const {entries}=await state();
    assert.equal(entries.length,1);
    assert.deepEqual(entries[0].ranges.map(a=>[a.role,a.quote]),[['core','Vraag naar pijn.']]);
    return;
  }
  const searches=[];
  page.on('request',r=>{
    const path=new URL(r.url()).pathname;
    if(path==='/annotations/application-proposal') searches.push(r.postDataJSON().task);
    if(path==='/annotations/document-context/search') searches.push('document-'+r.postDataJSON().role);
  });
  const proposals=page.locator('#annotation-simple-rows .annotation-proposal:has([data-application])');
  if(name==='tasks') {
    await start('definition');
    await ask('Zoek sterktelabel',/niet beschikbaar/);
    await ask('Zoek afbakening',/Kaart · K11/);
    await start();
    await ask('Zoek doelgroep',/hele richtlijn/);
    await ask('Zoek doelgroep van de richtlijn',/Richtlijn · Doelpopulatie/);
    await ask('Zoek voor wie deze uitspraak geldt',/Kaart · K01/);
    await ask('Zoek bewijskracht',/niet beschikbaar/);
    await ask('Zoek sterktelabel',/Kaart · K07/);
    await start('factual_finding');
    await ask('Zoek afbakening',/niet beschikbaar/);
    await ask('Zoek sterktelabel',/niet beschikbaar/);
    await ask('Zoek bewijskracht',/Kaart · K12/);
    await ask('Zoek deskundigenoordeel',/Kaart · K13/);
    assert.deepEqual(searches,['K11','document-population','K01','K07','K12','K13']);
    const before=await state();
    assert.equal(await proposals.count(),2);
    await ask('Wijs bewijskracht af',/Afwijzen · K12/);
    await apply();
    assert.deepEqual(await state(),before);
    await ask('Neem deskundigenoordeel over',/Overnemen · K13/);
    await apply();
    const saved=await reload();
    assert.deepEqual(saved.ranges[0],before.entries[0].ranges[0]);
    assert.deepEqual(saved.ranges.slice(1).map(a=>[a.quote,a.tasks]),[[texts[6],['K13']]]);
    return;
  }
  if(name==='help_only_on_request') {
    await start();
    await select(3);
    await manual('K04');
    const before=await state();
    await open();
    assert.deepEqual(searches,[]);
    await ask('Zoek doelgroep op de kaart',/Kaart · K01/);
    assert.deepEqual(searches,['K01']);
    await ask('Neem de tweede over',/Overnemen · K01/);
    assert.equal(await status.locator('strong').innerText(),texts[7]);
    assert.deepEqual(await state(),before);
    await apply();
    const result=await reload();
    assert.deepEqual(result.ranges.slice(0,2),before.entries[0].ranges);
    assert.equal(result.ranges[2].quote,texts[7]);
    await page.goto(base+'/annotations?document='+tree);
    await page.locator('#tree-units').waitFor();
    const unchanged=await read('/browser-domain-state');
    await ask('Zoek doelgroep op de kaart',/herken ik niet/);
    await ask('Uitzondering',/herken ik niet/);
    assert.deepEqual(await read('/browser-domain-state'),unchanged);
    assert.deepEqual(searches,['K01']);
    return;
  }
  if(name==='stale') {
    await start();
    await ask('Zoek doelgroep op de kaart',/Kaart · K01/);
    await ask('Zoek bewijskracht',/niet beschikbaar/);
    await ask('Zoek rationale',/Kaart · K08/);
    const before=await state();
    await ask('Neem de tweede over',/Overnemen · K01/);
    const people=proposals.filter({hasText:'Voor wie'});
    await people.first().locator('[data-application=decline]').press('Enter');
    await button('Toepassen').click();
    await wait(/gewijzigd/);
    assert.deepEqual(await state(),before);
    await ask('Neem rationale over',/Overnemen · K08/);
    await apply();
    assert.ok((await card()).ranges.some(a=>a.tasks?.includes('K08')));
    await select(4);
    const preview=page.waitForRequest(r=>r.url().endsWith('/raad/opdrachten'));
    await ask('Uitzondering',/Toepassen/);
    const payload=(await preview).postDataJSON();
    assert.ok(!JSON.stringify(payload).includes(texts[4]));
    assert.deepEqual(await page.evaluate(async data=>{
      const post=async(path,body)=>(await fetch('/raad/'+path,{method:'POST',
        headers:{'Content-Type':'application/json','X-Nox':'annotations'},body:JSON.stringify(body)})).status;
      data.command.target.field='K04';
      const changed=await post('opdrachten',data);
      data.command.target.field='K11';
      return [changed,await post('sessies',data.command)];
    },payload),[403,422]);
    const unchanged=await state();
    try {
      await read('/browser-access/revoke','POST');
      await button('Toepassen').click();
      await wait(/niet beschikbaar/);
    } finally {await read('/browser-access/restore','POST');}
    assert.deepEqual(await state(),unchanged);
    await ask('Uitzondering',/Toepassen/);
    const other=await page.context().browser().newPage({storageState:await page.context().storageState()});
    await other.goto(page.url());
    // The question is already visible while /annotations/card-basis is pending.
    // Wait for the editor to install the selection handlers on this saved card.
    await other.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
    assert.equal(await other.locator('#annotation-question').evaluate(group=>group.querySelector('input:checked')?.value || ''),'recommendation');
    const saved=other.waitForResponse(r=>r.url().endsWith('/annotations/api') && r.request().method()==='POST');
    await selectText(other,other.locator('[data-source-block]').filter({hasText:texts[3]}),texts[3]);
    assert.ok((await saved).ok());
    await other.close();
    const newer=await state();
    assert.equal(newer.entries[0].revision,unchanged.entries[0].revision+1);
    await button('Toepassen').click();
    await wait(/gewijzigd/);
    assert.deepEqual(await state(),newer);
    return;
  }
  throw Error(name);
}
module.exports=Object.fromEntries(["parity","tasks","stale","once","selection","help_only_on_request","preview_only"].map(name=>['edit_'+name, (...args)=>exercise(name,...args)]));
