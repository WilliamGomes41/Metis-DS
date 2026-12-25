const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence}=require('./browser_evidence.cjs');
const {openGuideline,reviewGuideline,selectText}=require('./browser_annotation_tasks.cjs');
const {writeFileSync}=require('node:fs');
const {METIS_BROWSER_BASE:base,METIS_BROWSER_OUTPUT:output}=process.env;
const choices=[
  'Aanbeveling Wat wordt aanbevolen of afgeraden?',
  'Begripsomschrijving Wat wordt onder een begrip verstaan?',
  'Kennisbevinding Wat is bekend over een verschijnsel, verband of effect?',
];
const core='Controleer de huid dagelijks bij volwassenen.';
const definition='Het zorgplan is een overzicht van afspraken.';
const finding='Bij volwassenen vermindert verpleging aan huis de pijn mogelijk meer dan gewone zorg.';
const scope='Deze richtlijn geldt in verpleeghuizen.';
const exclusion='De richtlijn geldt niet bij acute brandwonden.';
const local='Behalve bij koorts.';
async function exercise({newContext}) {
  const page=await (await newContext({viewport:{width:1440,height:940}},true)).newPage();
  page.setDefaultTimeout(15000);
  const result={};
  const sid=await openGuideline(page,{population:'Huid',scope,exception:exclusion},
    [core+' '+local,definition,finding].join('</p><p>'),'Smetten');
  const block=text=>page.locator('[data-source-block]').filter({hasText:text}).first();
  const entries=()=>page.evaluate(async sid=>(await (await fetch('/annotations/api?document='+sid)).json()).entries,sid);
  const menu=page.locator('#annotation-selection-menu');
  const ready=page.locator('#annotation-ready:enabled');
  const read=()=>page.evaluate(async sid=>(await (await fetch('/annotations/document-context?document='+sid)).json()).fields,sid);
  const panel=page.locator('#annotation-controls');
  const first=page.locator('#annotation-document-next');
  const title=panel.getByRole('heading',{name:'Kennisobject voorbereiden'});
  const group=panel.getByRole('group',{name:'Wat wil je vastleggen?',exact:true});
  const radios=group.getByRole('radio');
  await first.waitFor();
  const before=await panel.boundingBox();
  for(const [role,text] of [['scope',scope],['exception',exclusion]]) {
    await page.locator('[data-document-pick='+role+']').click();
    await selectText(page,block(text),text);
    await menu.locator('[data-document-add='+role+']').click();
    await page.locator('[data-document-saved='+role+']').waitFor();
  }
  await reviewGuideline(page);
  await group.waitFor();
  const pinned=JSON.stringify(await read());
  result.AC40=await title.isVisible();
  const after=await panel.boundingBox();
  result.AC41=await first.isHidden() && before.x===after.x && before.y===after.y;
  await page.reload();
  await group.waitFor();
  result.AC61=await title.isVisible() && await first.isHidden();
  result.AC42=await panel.locator('#annotation-simple-rows dt:visible').count()===0
    && await panel.locator('input:visible,select:visible,button:visible').first().getAttribute('type')==='radio';
  result.AC42a=await panel.locator('select#annotation-question').count()===0 && !/centrale vraag/i.test(await panel.innerText());
  result.AC43=await radios.count()===3 && await group.locator(':checked').count()===0;
  const instruction=panel.locator('#annotation-simple-heading');
  const row=key=>panel.locator('dt[data-row='+key+']');
  for(const width of [1440,390]) {
    await page.setViewportSize({width,height:width===390?844:940});
    if(width===390) {await page.reload();await group.waitFor();}
    await panel.screenshot({path:output+'/step-two-'+width+'.png'});
    for(const keyboard of [false,true]) for(const i of [0,1,2]) {
      const radio=group.getByRole('radio',{name:choices[i],exact:true});
      await radio.waitFor();
      const record=(key,value)=>{result[key]=result[key]!==false && value;};
      record('AC42b',await radio.evaluate((node,i)=>node===node.closest('fieldset').elements[i],i)
        && await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      if(keyboard) await radio.press('Space');
      else await group.locator('label span').nth(i).click();
      record('AC42c',await radio.isChecked());
      record('AC43',await group.locator(':checked').count()===1);
      record('AC44',await instruction.isVisible() && await panel.locator('#annotation-simple-rows > *').count()===0);
      if(!keyboard) await panel.screenshot({path:output+'/gekozen-'+width+'-'+i+'.png'});
      record('AC45',!await row('strength_label').isVisible() && !/overgenomen|Toepasselijkheid/.test(await panel.innerText()));
      record('AC46',await instruction.innerText()==='Selecteer de '+choices[i].split(' ')[0].toLowerCase()+' in de bron');
    }
  }
  result.AC57=JSON.stringify(await read())===pinned;
  await radios.first().check();
  const action=panel.getByRole('button',{name:'Zoek aanvullende informatie',exact:true});
  const simple=panel.locator('#annotation-simple');
  await panel.screenshot({path:output+'/step-recommendation.png'});
  await selectText(page,block(core),core);
  await page.locator('#annotation-selection-menu').waitFor();
  result.AC47=await panel.locator('dd[data-row=core]').getByText(core,{exact:true}).isVisible();
  const share=panel.getByRole('button',{name:'Ook toepassen op andere kennisobjecten',exact:true});
  const noShare=async()=>!await share.count() && !await panel.getByRole('button',{name:/Passage delen of hergebruiken|Passage koppelen/}).count();
  result.AC50f=await noShare();
  await ready.waitFor();
  result.AC53=await ready.innerText()==='Opslaan' && await ready.evaluate(node=>node.classList.contains('btn-primary'));
  const saved=page.getByText('Opgeslagen.',{exact:true});
  const capture=async (stage,i)=>{
    for(const width of [1440,390]) {
      await page.setViewportSize({width,height:width===390?844:940});
      await panel.screenshot({path:output+'/'+stage+'-'+width+'-'+i+'.png'});
      if(stage!=='selectie') continue;
      await action.evaluate(node=>node.scrollIntoView({block:'center',behavior:'instant'}));
      await ready.scrollIntoViewIfNeeded();
      result.AC53 &&=await page.evaluate(()=>{
        const owl=document.querySelector('[data-care-toggle]').getBoundingClientRect();
        return owl.width>0 && [...document.querySelectorAll('.annotation-task-actions :is(a,button):not([hidden]), #annotation-application-fill')]
          .filter(b=>b.offsetWidth).every(b=>{
            const rect=b.getBoundingClientRect();
            return rect.top>=0 && rect.bottom<=innerHeight && rect.left>=0 && rect.right<=innerWidth &&
              (rect.bottom<=owl.top || rect.top>=owl.bottom || rect.right<=owl.left || rect.left>=owl.right);
          });
      });
      await page.screenshot({path:output+'/acties-'+width+'-'+i+'.png'});
    }
  };
  for(const [i,text] of [core,definition,finding].entries()) {
    if(i) {
      await radios.nth(i).check();
      await selectText(page,block(text),text);
    }
    await ready.waitFor();
    await capture('selectie',i);
    result.AC45 &&=await panel.locator('#annotation-simple-rows dt').count()===1 &&
      await simple.locator('dd[data-row=core] a').isVisible() && !/overgenomen|Toepasselijkheid/.test(await simple.innerText());
    result.AC46 &&=await instruction.isHidden();
    if(!i) {
      await menu.locator('[data-add=core]').click();
      await ready.waitFor();
      await page.waitForURL(url=>url.searchParams.has('annotation'));
      await page.reload();await ready.waitFor();
      result.AC54=await radios.first().isChecked() && (await simple.innerText()).includes(core);
      await page.route('**/annotations/api',async route=>{
        if(route.request().method()==='POST') await route.fulfill({status:503,json:{error:'unavailable'}});
        else await route.continue();
      });
      await ready.click();
      const retry=panel.locator('#annotation-retry');
      await retry.waitFor();
      result.AC54 &&=await radios.first().isChecked() && (await simple.innerText()).includes(core);
      await panel.screenshot({path:output+'/opslagfout.png'});
      await page.unroute('**/annotations/api');
      await retry.click();
      await retry.waitFor({state:'hidden'});
    }
    await ready.click();
    await saved.waitFor();
    await capture('opgeslagen',i);
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    result.AC54=result.AC54!==false && await radios.count()===3 && !await group.locator(':checked').count();
    result.AC55=result.AC55!==false && await first.isHidden() && await group.isVisible();
    result.AC56=result.AC56!==false && JSON.stringify(await read())===pinned;
  }
  // A resumed editor may have cards already. Do not let a slow context request skip inheritance.
  let resume, started;
  const responseGate=new Promise(resolve=>{resume=resolve;});
  const fetching=new Promise(resolve=>{started=resolve;});
  await page.route('**/annotations/document-context?*',async route=>{
    started();await responseGate;await route.continue();
  },{times:1});
  await page.reload({waitUntil:'domcontentloaded'});
  await fetching;
  const guarded=await radios.first().isDisabled() && await ready.count()===0;
  resume();
  await panel.locator('#annotation-editor-inputs:enabled').waitFor();
  const cards=await entries();
  const recommendation=cards.find(c=>c.object_type==='recommendation');
  result.AC48=guarded && cards.length===3 && cards.every(c=>c.status==='ready' && c.document_links.length===2 &&
    c.document_links.every(l=>l.accepted && l.revision===JSON.parse(pinned)[l.role].revision));
  result.AC49=recommendation.ranges.filter(a=>a.quote===core).length===1 && !recommendation.ranges.some(a=>a.role==='population');
  result.AC51=cards.every(c=>c.status==='ready' && !c.ranges.some(a=>a.role==='evidence')) && JSON.parse(pinned).population.absent;
  const open=async()=>{await page.locator('#annotation-saved-list a').filter({hasText:core.slice(0,20)}).click();
    await action.waitFor();await ready.waitFor();};
  await open();
  result.AC50f &&=await noShare() && recommendation.ranges.length===3;
  const summary=panel.getByText('Bekijk documentinformatie',{exact:true});
  await summary.click();
  const details=panel.locator('#annotation-document-context');
  result.AC63=await details.locator('[data-document-saved] a').count()===2 && await details.locator('button:visible,input:enabled').count()===0;
  await details.locator('[data-document-saved=exception] a').click();
  await block(exclusion).waitFor();
  await summary.click();
  const attach=async (text,code)=>{
    await selectText(page,block(text),text);
    await menu.getByRole('button',{name:'Toepasselijkheid',exact:true}).click();
    await menu.locator('[data-task='+code+']').click();
  };
  await selectText(page,block(exclusion),'bij acute brandwonden.');
  await menu.getByRole('button',{name:'Toepasselijkheid',exact:true}).click();
  await menu.locator('[data-task=K04]').click();
  const message=panel.getByText(/De toepassing en uitsluiting spreken elkaar tegen/);
  await message.waitFor();
  await panel.screenshot({path:output+'/conflict.png'});
  result.AC50a=await panel.locator('[data-document-saved=exception]').isVisible() && await panel.locator('dd[data-row=condition]').isVisible() && await page.locator('#annotation-ready').isDisabled();
  result.AC52=(await message.innerText()).includes('corrigeer');
  await panel.locator('dd[data-row=condition] button.annotation-sign').last().click();
  await ready.waitFor();
  await page.reload();await ready.waitFor();
  await attach(local,'K05');
  await ready.click();await saved.waitFor();await page.reload();await open();
  const current=async()=> (await entries()).find(c=>c.annotation_id===recommendation.annotation_id);
  const changed=await current();
  await panel.locator('dd[data-row=exception] a').first().click();
  await page.waitForFunction(text=>[...(CSS.highlights.get('annotation-origin') || [])].some(r=>r.toString()===text),local);
  result.AC59=changed.document_links.length===1 && changed.document_links[0].role==='scope' &&
    changed.ranges.some(a=>a.role==='exception' && a.quote===local);
  await panel.locator('dd[data-row=exception] button.annotation-sign').last().click();
  await ready.click();await saved.waitFor();
  const restored=await current();
  result.AC59 &&=restored.document_links.length===2 && restored.ranges.some(a=>a.quote===exclusion) &&
    JSON.stringify(await read())===pinned && (await entries()).every(c=>c.annotation_id===recommendation.annotation_id ||
      cards.find(old=>old.annotation_id===c.annotation_id).revision===c.revision);
  await open();
  await page.locator('#annotation-discard-card').click();
  await page.locator('#annotation-discard-yes').click();
  await page.waitForURL(url=>!url.searchParams.has('annotation'));
  result.AC58=JSON.stringify(await read())===pinned && ((await current())?.status ?? 'withdrawn')==='withdrawn';
  writeFileSync(output+'/knowledge-object.json',JSON.stringify(result));
}
withBrowserEvidence(chromium,{base,output,label:'knowledge-object',
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true}},exercise)
  .catch(error=>{console.error(error);process.exit(1);});
