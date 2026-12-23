const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE);
const assert=require('node:assert/strict'), fs=require('node:fs');
const {selectText,choose}=require(process.cwd()+'/tests/browser_annotation_tasks.cjs');
const base=process.env.METIS_BROWSER_BASE, plan=require('./plan.json');
const read=async (path,method='GET')=>{
  const r=await fetch(base+path,{method});assert.ok(r.ok,path+' '+r.status);return r.json();
};
const elapsed=t=>Math.round(performance.now()-t);
async function run(page,kind,line,start,end,quote,mode,order){
  const {sid,ids}=await read('/edit-start/'+kind,'POST');
  const state=()=>read('/edit-state/'+sid);
  const old=await state();
  const url=base+'/annotations?document='+sid;
  const question=page.locator('#annotation-question');
  const source=page.locator('[data-source-block]').filter({hasText:line});
  const owl=page.locator('[data-care-toggle]'), panel=page.locator('#care-panel');
  const status=panel.locator('.care-section:has(#nox-command) [role=status]');
  const command=async (text,match)=>{
    if(!await panel.isVisible())await owl.click();
    if(mode==='tekst'){
      const input=panel.locator('#nox-command');
      await input.fill(text);await input.press('Enter');
    }else{
      await panel.getByRole('button',{name:'Praat'}).click();
      await panel.getByText(/Luistert lokaal/).waitFor();
      await page.evaluate(text=>window.speak('Nox, '+text),text);
    }
    await status.filter({hasText:match}).waitFor();
  };
  const ready=async()=>{await page.waitForFunction(()=>window.loaded);await question.waitFor()};
  await page.goto(url);await ready();
  if(await panel.isVisible())await page.keyboard.press('Escape');
  await question.selectOption(kind);await source.click();
  const block=await source.getAttribute('data-source-block');
  const t=performance.now();
  if(mode==='hand')await selectText(page,source,quote);
  else {
    await command('Markeer de tweede zin',/Mogelijke uitspraak/);
    assert.equal(await status.locator('strong').innerText(),quote);
    await status.getByRole('button',{name:'Gebruik deze selectie'}).click();
  }
  await page.locator('#annotation-selection-menu').waitFor();
  assert.equal(await page.evaluate(()=>getSelection().toString()),quote);
  const select_ms=elapsed(t);
  if(mode!=='hand')assert.deepEqual(await state(),old);
  const derived=page.waitForResponse(r=>r.url().endsWith('/annotations/suggest'));
  const saved=page.waitForResponse(r=>r.url().endsWith('/annotations/api') && r.request().method()==='POST');
  await choose(page,'core');
  assert.ok((await saved).ok());
  await derived;
  await page.waitForFunction(()=>!document.querySelector('#annotation-editor-inputs').disabled);
  await page.waitForFunction(()=>document.querySelector('#annotation-status').textContent.includes('opgeslagen'));
  await page.waitForLoadState('networkidle');
  const after=await state();
  await page.reload();await ready();
  const current=await state();
  const total_ms=elapsed(t);
  assert.deepEqual(current,after);
  assert.equal(current.entries.length,2);
  assert.deepEqual(current.entries.find(a=>a.annotation_id===ids[0]),old.entries[0]);
  const target=current.entries.find(a=>a.annotation_id!==ids[0]);
  assert.equal(target.object_type,kind);
  assert.equal(target.ranges.length,1);
  const range=target.ranges[0];
  assert.equal(range.block_id,block);
  assert.deepEqual([range.start,range.end,range.quote,range.role],[start,end,quote,'core']);
  const meaning=JSON.stringify([target.status,target.field_evidence,target.recommendation_semantics,
    target.recommendation_strength_label,target.pending_range]).replaceAll(block,'SOURCE');
  const fingerprint=require('node:crypto').createHash('sha256').update(meaning).digest('hex');
  const go=async id=>page.waitForResponse(r=>r.url().includes('/annotations/check?')&&r.url().includes(id));
  const check=go(ids[0]);
  await page.goto(url+'&annotation='+ids[0]);await ready();await check;
  const row=page.locator('#saved-'+target.annotation_id);
  await row.waitFor({state:'attached'});
  const timer=performance.now();
  if(mode!=='hand'){
    await command('Selecteer het volgende kennisobject',/Gemarkeerd/);
    assert.equal(await page.locator('[data-nox-current]').getAttribute('data-annotation-id'),target.annotation_id);
    await panel.getByText('Bekijk markering').click();
    assert.ok(await row.evaluate(el=>el===document.activeElement));
  }
  const done=go(target.annotation_id);
  await row.press('Enter');assert.ok((await done).ok());
  assert.equal(new URL(page.url()).searchParams.get('annotation'),target.annotation_id);
  const nav_ms=elapsed(timer);
  assert.deepEqual(await state(),current);
  return {kind,mode,order,fingerprint,select_ms,total_ms,nav_ms,start:range.start,end:range.end,role:range.role,
    type:target.object_type,block_match:range.block_id===block,exact:range.quote===quote,
    revision:target.revision,writes:current.generation-old.generation,nav_match:true};
}
async function shared(page,mode){
  const {sid,ids}=await read('/edit-start/shared','POST');
  const state=()=>read('/edit-state/'+sid), before=await state();
  const link=page.locator('#saved-'+ids[1]), panel=page.locator('#care-panel');
  const url=base+'/annotations?document='+sid+'&annotation=';
  const checked=id=>page.waitForResponse(r=>r.url().includes('/annotations/check?')&&r.url().includes(id));
  const first=checked(ids[0]);
  await page.goto(url+ids[0]);await first;await link.waitFor({state:'attached'});
  if(await panel.isVisible())await page.keyboard.press('Escape');
  const t=performance.now();
  if(mode!=='hand'){
    await page.locator('[data-care-toggle]').click();
    if(mode==='tekst'){
      await panel.locator('#nox-command').fill('Selecteer het volgende kennisobject');
      await panel.locator('#nox-command').press('Enter');
    }else{
      await panel.getByRole('button',{name:'Praat'}).click();
      await panel.getByText(/Luistert lokaal/).waitFor();
      await page.evaluate(()=>speak('Nox, selecteer het volgende kennisobject'));
    }
    await panel.getByText('Bekijk markering').click();
    assert.ok(await link.evaluate(el=>el===document.activeElement));
  }
  const opened=checked(ids[1]);await link.press('Enter');assert.ok((await opened).ok());
  const nav_ms=elapsed(t);
  assert.deepEqual(await state(),before);
  const block=page.locator('[data-source-block]').filter({hasText:'Let op. Behalve bij jeuk.'});
  const save=()=>page.waitForResponse(r=>r.url().endsWith('/annotations/api') && r.request().method()==='POST');
  const selected=save();
  await selectText(page,block,'Behalve bij jeuk.');assert.ok((await selected).ok());
  const menu=page.locator('#annotation-selection-menu');
  await menu.getByRole('button',{name:'Toepassing',exact:true}).click();
  const assigned=save();await menu.locator('[data-task=K05]').click();assert.ok((await assigned).ok());
  await page.waitForLoadState('networkidle');
  const saved=await state();
  const check=checked(ids[1]);await page.reload();await check;
  assert.deepEqual(await state(),saved);
  const get=(s,id)=>s.entries.find(a=>a.annotation_id===id);
  for(const id of [ids[0],ids[2]])assert.deepEqual(get(saved,id),get(before,id));
  const shared=get(before,ids[1]).ranges.find(r=>r.role==='condition');
  assert.ok(shared.shared);
  const ranges=get(saved,ids[1]).ranges;
  assert.deepEqual(ranges.filter(r=>r.role==='condition'),[shared]);
  const ex=ranges.filter(r=>r.role==='exception');
  assert.equal(ex.length,1);
  const r=ex[0];
  assert.deepEqual([r.start,r.end,r.quote,r.block_id],[8,25,'Behalve bij jeuk.',await block.getAttribute('data-source-block')]);
  return {mode,nav_ms,start:r.start,end:r.end,role:r.role,others_unchanged:true,condition_unchanged:true};
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  const results=[];
  try{
    const ctx=await browser.newContext({viewport:{width:1440,height:940}});
    const page=await ctx.newPage();
    page.setDefaultTimeout(18000);
    const manifest=await read('/browser-manifest');
    await page.goto(base+'/login');
    await page.locator('[name=username]').fill(manifest.author);
    await page.locator('[name=password]').fill(manifest.password);
    await Promise.all([page.waitForURL(base+'/'),page.locator('button[type=submit]').click()]);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    const mock=fs.readFileSync('tests/browser_nox_handsfree.cjs','utf8').split('await page.addInitScript(()=>{')[1].split('  });\n  page.setDefaultTimeout')[0];
    await page.addInitScript({content:'(()=>{'+mock+'})();'});
    let calls=0;
    await ctx.route('**/*',route=>{
      const u=new URL(route.request().url());
      if(u.origin!==base||u.pathname==='/raad/transcriptie'){errors.push('external');return route.abort()}
      if(u.pathname==='/raad/opdrachten')calls++;
      return route.continue();
    });
    const extras=[];
    for(const mode of ['tekst','hand','spraak']){
      console.log('shared',mode);calls=0;
      const row=await shared(page,mode);
      assert.equal(calls,mode==='hand'?0:1);
      assert.deepEqual(errors,[]);
      extras.push(row);
      fs.writeFileSync(__dirname+'/shared.json',JSON.stringify(extras,null,2)+'\n');
    }
    for(const [kind,line,start,end,quote,modes] of plan.cases){
      for(const [i,mode] of modes.entries()){
        console.log(kind,mode);calls=0;
        const result=await run(page,kind,line,start,end,quote,mode,i+1);
        assert.deepEqual(errors,[]);
        assert.equal(calls,mode==='hand'?0:3);
        results.push({...result,calls});
        fs.writeFileSync(__dirname+'/final.json',JSON.stringify(results,null,2)+'\n');
      }
    }
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
