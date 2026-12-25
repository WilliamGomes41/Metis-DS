const assert=require('node:assert/strict');
const {readFileSync,writeFileSync}=require('node:fs');
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence}=require('./browser_evidence.cjs');
const {openGuideline,reviewGuideline,selectText}=require('./browser_annotation_tasks.cjs');
const {METIS_BROWSER_BASE:base,METIS_BROWSER_OUTPUT:output}=process.env;
const core='Controleer de huid dagelijks.',next='Bespreek de bevindingen.',people='Bij volwassenen.';
const condition='Alleen bij jeuk.',exception='Behalve bij koorts.',evidence='Een studie vond minder huidletsel.';
const scope='Deze richtlijn geldt in verpleeghuizen.',context='Let op huidletsel.';
const scenario=[core,people,next,condition,exception,evidence,context,context].join('</p><p>');
const position=({start,end,role,tasks,quote})=>({start,end,role,tasks,quote});
async function open(newContext,width,title,source) {
  const page=await (await newContext({viewport:{width,height:width===390?844:940},hasTouch:width===390})).newPage();
  page.setDefaultTimeout(11000);
  const calls=[];
  page.on('request',req=>{
    if(req.url().endsWith('/annotations/application-proposal')) calls.push(req.postDataJSON().task);
  });
  const sid=await openGuideline(page,{population:'Huid',scope,exception:'Geen'},source,title);
  const block=text=>page.locator('[data-source-block]').filter({hasText:text}).first();
  const select=text=>selectText(page,block(text),text);
  const menu=page.locator('#annotation-selection-menu'),panel=page.locator('#annotation-controls');
  const rows=panel.locator('#annotation-simple-rows');
  const ready=panel.locator('#annotation-ready:enabled');
  const search=panel.getByRole('button',{name:'Zoek aanvullende informatie',exact:true});
  const read=()=>page.evaluate(async sid=>(await (await fetch('/annotations/api?document='+sid)).json()).entries,sid);
  await page.locator('[data-document-pick=scope]').click();
  await select(scope);await menu.locator('[data-document-add=scope]').click();
  await page.locator('[data-document-saved=scope]').waitFor();
  await reviewGuideline(page);
  const choice=panel.locator('#annotation-question input[value=recommendation]');
  if(width===390) await choice.tap();else await choice.press('Space');
  await select(core);
  return {page,sid,menu,panel,rows,ready,search,read,calls,select,block};
}

async function complex(newContext,width,result) {
  const {page,menu,panel,rows,ready,search,read,calls,select,block}=await open(newContext,width,'Smetten '+width,scenario);
  const check=(id,value)=>{result[id]=result[id]!==false && !!value;};
  check('AC50h',!await panel.locator('#annotation-extra-role,.annotation-applicability').count() &&
    !/Voeg informatie toe|Welke informatie wil je toevoegen/.test(await panel.innerText()));
  await ready.waitFor();
  check('AC50p',await search.count()===1 && await ready.innerText()==='Opslaan' &&
    await rows.getByRole('button',{name:/zoeken|zoek /i}).count()===1);
  const button=name=>menu.getByRole('button',{name,exact:true});
  const choose=async code=>{
    await button(code==='K10'?'Onderbouwing':'Toepasselijkheid').click();
    await menu.locator('[data-task='+code+']').click();
    await menu.waitFor({state:'hidden'});
  };
  await block(core).evaluate((first,other)=>{
    const selection=getSelection();
    selection.setBaseAndExtent(first,0,other,1);
    first.dispatchEvent(new KeyboardEvent('keyup',{key:'Shift',bubbles:true}));
  },await block(people).elementHandle());
  check('AC50i',(await rows.innerText()).includes(core) && await menu.isHidden());
  await select(people);
  check('AC50i',await page.evaluate(()=>getSelection().toString())===people && await button('Toepasselijkheid').isVisible());
  check('AC50i',await rows.locator('dd[data-row=core]').innerText().then(s=>s.includes(core) && !s.includes(people)));
  await menu.locator('[data-add=core]').focus();
  await page.keyboard.press('Escape');
  await menu.waitFor({state:'hidden'});
  check('AC50j',await block(people).evaluate(b=>b===document.activeElement) && (await rows.innerText()).includes(core));
  await ready.waitFor();
  await select(people);
  const labels=await menu.locator('button:visible').allTextContents();
  await button('Toepasselijkheid').click();
  const roles=await menu.locator('[data-task]:visible').allTextContents();
  check('AC50',['Uitspraak uitbreiden','Aanvullende context','Sterktelabel','Onderbouwing'].every(v=>labels.includes(v)) &&
    ['Specifieke doelgroep','Specifieke situatie','Voorwaarde','Uitzondering'].every(v=>roles.includes(v)));
  if(width===390) {
    const owl=await page.locator('[data-care-toggle]').boundingBox();
    const contents=await page.locator('.annotation-contents-toggle:visible').boundingBox();
    assert.ok(owl && contents && contents.x+contents.width<=owl.x);
  }
  await page.screenshot({path:output+'/bron-'+width+'.png'});
  await menu.locator('[data-task=K01]').click();
  for(const [text,code] of [[condition,'K04'],[exception,'K05'],[evidence,'K10']]) {
    await select(text);await choose(code);
  }
  await ready.waitFor();
  if(width===1440) await page.setViewportSize({width,height:2450});
  await panel.screenshot({path:output+'/kaart-'+width+'.png'});
  if(width===1440) await page.setViewportSize({width,height:940});
  const expected=[[core,'core'],[people,'population'],[condition,'condition'],[exception,'exception'],[evidence,'evidence']];
  for(const [quote,role] of expected) {
    const lines=rows.locator('dd[data-row='+role+'] .annotation-line').filter({hasText:quote});
    check('AC50l',await lines.count()===1 && await lines.locator('a').first().isVisible());
  }
  await ready.click();
  await page.getByText('Opgeslagen.',{exact:true}).waitFor();
  const [stored]=await read();
  check('AC50k',stored.status==='ready' && expected.every(([text,role])=>stored.ranges.some(r=>r.role===role && r.quote===text)));
  check('AC50q',calls.length===0);
  const reopen=async()=>{
    await page.locator('#annotation-saved-list a').filter({hasText:core.slice(0,18)}).first().click();
    await ready.waitFor();
  };
  await reopen();
  const same=page.locator('[data-source-block]').filter({hasText:context}).last();
  await selectText(page,same,context);
  await button('Aanvullende context').click();
  await ready.waitFor();
  await rows.locator('dd[data-row=context] a').first().click();
  check('AC50o',await same.evaluate(node=>[...(CSS.highlights.get('annotation-origin')||[])].some(r=>
    node.contains(r.startContainer) && r.toString()===node.textContent)));
  await rows.locator('dd[data-row=context] .annotation-sign').last().click();
  await ready.waitFor();
  check('AC50m',!await rows.locator('[data-row=context]').count());
  const saveAndReopen=async()=>{
    await ready.click();
    await page.getByText('Opgeslagen.',{exact:true}).waitFor();
    await page.reload();await reopen();
    return (await read())[0];
  };
  const old=stored.ranges.find(r=>r.role==='exception');
  const sameRange=a=>a.block_id===old.block_id && a.start===old.start && a.end===old.end;
  await select(exception);
  await button('Onderbouwing').click();
  await menu.locator('[data-task=K08]').click();
  await ready.waitFor();
  const paired=await saveAndReopen();
  const linked=rows.locator('.annotation-line:not(.annotation-proposal)');
  check('AC50h',!await linked.locator('button').filter({hasText:'+'}).count() &&
    !await linked.locator('[aria-haspopup=menu],[role=menu],[aria-label^="Ook gebruiken"]').count());
  const sibling=paired.ranges.find(r=>sameRange(r) && r.tasks?.includes('K08'));
  check('AC50h',sibling?.role==='evidence' && paired.ranges.filter(sameRange).length===2);
  assert.deepEqual(paired.ranges.filter(r=>r!==sibling),stored.ranges);
  await panel.screenshot({path:output+'/twee-labels-'+width+'.png'});
  await rows.locator('dd[data-row=exception] select').selectOption('context');
  await rows.locator('dd[data-row=context]').waitFor();
  const edited=await saveAndReopen();
  const match=edited.ranges.filter(sameRange);
  check('AC50n',match.length===2 && match.some(a=>a.quote===exception && a.role==='context') &&
    !await rows.locator('[data-row=exception]').count());
  assert.deepEqual(edited.ranges.filter(a=>!(sameRange(a) && a.role==='context')),paired.ranges.filter(a=>a.role!=='exception'));
  const line=rows.locator('dd[data-row=evidence] .annotation-line').filter({hasText:exception});
  await line.locator('button.annotation-sign').filter({hasText:'−'}).click();
  await ready.waitFor();
  const reduced=await saveAndReopen();
  assert.deepEqual(reduced.ranges,edited.ranges.filter(a=>!(sameRange(a) && a.role==='evidence')));
  assert.deepEqual(reduced.document_links,stored.document_links);
  check('AC50l',await rows.locator('dd[data-row=context] .annotation-line').filter({hasText:exception}).locator('a').count()===1);
  await page.route('**/annotations/application-proposal',route=>route.fulfill({status:504,json:{error:'timeout'}}));
  await search.click();await rows.getByText(/is mislukt/).first().waitFor();
  await ready.waitFor();
  check('AC50r',calls.length>0 && !calls.some(task=>['K01','K02','K03','K04','K10'].includes(task)));
  await select(next);await menu.locator('[data-add=core]').click();await ready.waitFor();
  await ready.click();await page.getByText('Opgeslagen.',{exact:true}).waitFor();
  check('AC50t',(await read())[0].ranges.some(a=>a.role==='core' && a.quote===next));
  await page.close();
}

async function equivalent(newContext,assisted,result) {
  const width=assisted?390:1440;
  const shared='Rationale: Doe dit alleen bij jeuk.';
  const {page,sid,menu,panel,rows,ready,search,read,calls,select}=await open(newContext,width,'Huidzorg '+width,core+'</p><p>'+shared);
  if(assisted) {
    assert.equal(calls.length,0);
    await search.tap();
    const proposal=rows.locator('dd[data-row=condition] .annotation-proposal').filter({hasText:shared});
    await proposal.waitFor();
    const before=(await read())[0];
    result.AC50s=await proposal.locator('a').isVisible() && (await proposal.innerText()).includes('Voorwaarde') &&
      !before.ranges.some(r=>r.quote===shared);
    await panel.screenshot({path:output+'/zoekvoorstel.png'});
    const rationale=rows.locator('dd[data-row=evidence] .annotation-proposal').filter({hasText:shared});
    await rationale.locator('[data-application=decline]').click();
    result.AC50s &&=!(await read())[0].ranges.some(r=>r.quote===shared);
    await proposal.locator('[data-application=accept]').click();
    await ready.waitFor();
    const previous=calls.length;
    await search.click();
    await ready.waitFor();
    result.AC50r &&=calls.length>previous && !calls.slice(previous).includes('K04') &&
      !await rationale.count() && !await proposal.count();
    result.AC50q &&=calls.includes('K04');
  } else {
    await select(shared);
    await menu.getByRole('button',{name:'Toepasselijkheid',exact:true}).click();
    await menu.locator('[data-task=K04]').click();
  }
  await ready.click();
  await page.getByText('Opgeslagen.',{exact:true}).waitFor();
  await page.reload();
  const [entry]=await read();
  if(!assisted) assert.deepEqual(calls,[]);
  const response=await page.request.post(base+'/browser-test/knowledge-build',{data:{snapshot_id:sid}});
  assert.equal(response.status(),200);
  const [built]=await response.json();
  assert.equal(built.annotation_id,entry.annotation_id);
  assert.equal(built.revision,entry.revision);
  assert.deepEqual(built.links,entry.document_links);
  assert.ok(built.links.length && built.context.every(c=>c.source_mapping &&
    entry.ranges.some(r=>r.role===c.annotation_role && r.quote===c.text && r.block_id===c.span.block_id && r.start===c.span.start && r.end===c.span.end)));
  writeFileSync(output+'/route-'+width+'.json',JSON.stringify({assisted,calls,entry,built}));
  await page.close();
  return {text:built.text,ranges:entry.ranges.map(position).sort((a,b)=>a.role.localeCompare(b.role)),
    context:built.context.map(c=>[c.annotation_role,c.tasks,c.text]).sort(),links:built.links.map(l=>[l.role,l.revision,l.start,l.end])};
}

// Source excerpt from the recorded Dutch guideline, without the PDF layout.
async function excerpt(newContext,width) {
  const page=await (await newContext({viewport:{width,height:width===390?844:940},hasTouch:width===390})).newPage();
  page.setDefaultTimeout(11000);
  const passage=JSON.parse(readFileSync('tests/fixtures/smetten-pdftotext-excerpts.json','utf8')).pages['41'];
  const statement=passage.split('\n').find(line=>line.startsWith('Pas minimaal 2 keer'));
  const label='Sterk – voor';
  assert.ok(passage.includes(statement+'\n'+label));
  const sid=await openGuideline(page,{population:'Huid',scope:'Huidplooien',exception:'Geen'},
    statement+'</p><p>'+label,'Smetten p. 41 · '+width);
  await reviewGuideline(page);
  await page.locator('#annotation-question input[value=recommendation]').check();
  for(const text of [statement,label])
    await selectText(page,page.locator('[data-source-block]').filter({hasText:text}).first(),text);
  const strength=page.locator('#annotation-selection-menu [data-add=strength_label]');
  if(width===390) await strength.tap();else await strength.click();
  await page.locator('#annotation-ready:enabled').click();
  await page.getByText('Opgeslagen.',{exact:true}).waitFor();
  const [saved]=await page.evaluate(async sid=>(await (await fetch('/annotations/api?document='+sid)).json()).entries,sid);
  assert.equal(saved.ranges.find(a=>a.role==='core').quote,statement);
  assert.equal(saved.recommendation_strength_label.quote,label);
  await page.close();
}

withBrowserEvidence(chromium,{base,output,label:'knowledge-source',
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true}},async({newContext})=>{
  const result={};
  for(const width of [1440,390]) await complex(newContext,width,result);
  for(const width of [1440,390]) await excerpt(newContext,width);
  const manual=await equivalent(newContext,false,result),assisted=await equivalent(newContext,true,result);
  assert.deepEqual(manual,assisted);
  result.AC50u=manual.text===core && manual.context.some(([role,tasks])=>role==='condition' && tasks.includes('K04'));
  writeFileSync(output+'/knowledge-source.json',JSON.stringify(result));
}).catch(error=>{console.error(error);process.exit(1);});
