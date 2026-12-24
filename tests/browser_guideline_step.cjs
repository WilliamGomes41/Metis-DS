// MET-401. A synthetic Smetten source with no document-wide exclusions.
const {chromium}=require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence}=require('./browser_evidence.cjs');
const {openGuideline,selectText}=require('./browser_annotation_tasks.cjs');
const {writeFileSync}=require('node:fs');
const base=process.env.METIS_BROWSER_BASE,output=process.env.METIS_BROWSER_OUTPUT;
const source={
  population:'Deze richtlijn geldt voor patiënten met smetten.',
  scope:'Deze richtlijn geldt in verpleeghuizen en in de thuiszorg.',
  exception:'Controleer dagelijks de huid.',
};

async function exercise({newContext}) {
  const page=await (await newContext({viewport:{width:1440,height:900}},true)).newPage();
  const result={}, calls=[];
  const sid=await openGuideline(page,source,'Leg de waarneming vast.','Smetten');
  const field=role=>page.locator('[data-document-field='+role+']');
  const next=page.locator('#annotation-document-next');
  const read=()=>page.evaluate(async sid=>(await fetch('/annotations/document-context?document='+sid)).json(),sid);
  await next.waitFor();
  result.AC27=await page.getByRole('heading',{name:'Selecteer algemene documentinformatie'}).isVisible();
  result.AC28=await page.locator('[data-document-field]:visible').count()===3;
  result.AC29=await page.locator(':is(#annotation-question-row,#annotation-simple,#annotation-saved,#annotation-order,#annotation-document-check-host):visible').count()===0;
  result.AC30=await page.locator('[data-document-search]:enabled:visible').count()===3;
  result.AC32=await page.locator('[data-document-pick]:enabled:visible').count()===3;
  result.AC36=await next.innerText()==='Ga verder met annoteren' && await next.isDisabled();
  await page.setViewportSize({width:390,height:844});
  const targets=page.locator('#annotation-document-context :is(button,.annotation-absence):visible');
  const box=field('exception').getByRole('checkbox',{name:/Niet vermeld in de bron/});
  const label=field('exception').locator('label.annotation-absence');
  await label.click();
  await field('exception').locator('[data-document-absent]:enabled:checked').waitFor();
  await page.reload();
  await next.waitFor();
  result.AC34=await box.isChecked() && (await read()).fields.exception.absent===true;
  await page.locator('#annotation-controls').screenshot({path:output+'/step-checked.png'});
  await box.press('Space');
  await field('exception').locator('[data-document-absent]:enabled:not(:checked)').waitFor();
  result.AC34 &&=!(await read()).fields.exception.absent;
  const emptyRevision=(await read()).fields.exception.revision;
  result.AC28 &&=await targets.evaluateAll(nodes=>nodes.every(n=>n.offsetHeight>=44 && n.offsetWidth>=44))
    && await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth);
  await page.setViewportSize({width:1440,height:900});
  // Exercise each independent search and the corresponding source-selection menu.
  const path='**/annotations/document-context/search';
  const individual=[];
  await page.route(path,route=>{
    individual.push(route.request().postDataJSON().role);
    return route.fulfill({status:503,json:{}});
  });
  for(const [role,text] of Object.entries(source)) {
    await field(role).locator('[data-document-search]').click();
    await field(role).getByText(/Zoeken mislukt/).waitFor();
    await field(role).locator('[data-document-pick]').click();
    await selectText(page,page.locator('[data-source-block]').filter({hasText:text}),text);
    const choices=page.locator('[data-document-add]:visible');
    await choices.first().waitFor();
    result.AC32 &&=await choices.count()===1 && await choices.first().getAttribute('data-document-add')===role;
    await field(role).locator('[data-document-pick]').click();
  }
  result.AC30 &&=individual.join(',')===Object.keys(source).join(',');
  await page.unroute(path);
  await page.reload();
  await next.waitFor();
  const positions=()=>page.locator('label.annotation-absence').evaluateAll(nodes=>nodes.map(n=>n.offsetTop).join(','));
  const before=await positions();
  let resume;
  const pending=new Promise(resolve=>{resume=resolve;});
  let release,started;
  const waiting=new Promise(resolve=>{started=resolve;}), hold=new Promise(resolve=>{release=resolve;});
  await page.route('**/annotations/document-context/search',async route=>{
    const {role}=route.request().postDataJSON();
    calls.push(role);
    await pending;
    if(role!=='exception') return route.continue();
    const count=calls.filter(r=>r===role).length;
    if(count===1) return route.fulfill({status:503,json:{}});
    const response=await route.fetch();
    if(count===3) {started();await hold;}
    return route.fulfill({response});
  });
  const exception=field('exception'), retry=exception.locator('[data-document-search]');
  await page.locator('#annotation-document-search').click();
  try {
    await page.locator('[data-document-search]:disabled').nth(2).waitFor();
    result.AC28 &&=before===await positions();
  } finally {resume();}
  await exception.getByText(/Zoeken mislukt/).waitFor();
  for(const role of ['population','scope']) {
    await field(role).locator('[data-document-accept]').first().click();
    await field(role).locator('[data-document-saved]').waitFor();
  }
  result.AC31=calls.slice().sort().join(',')==='exception,population,scope';
  result.AC35=(await read()).fields.exception.revision===emptyRevision && !await box.isChecked() && await next.isDisabled();
  result.AC38=(await page.locator('#annotation-document-feedback').innerText()).includes('Algemene uitsluitingen');
  const pane=page.locator('#annotation-document-fields');
  const top=await next.evaluate(n=>n.getBoundingClientRect().top);
  await pane.evaluate(n=>{n.scrollTop=n.scrollHeight;});
  result.AC36 &&=await pane.evaluate(n=>n.scrollTop>0) && await next.evaluate((n,y)=>{
    const r=n.getBoundingClientRect();
    return r.top===y && r.bottom<=innerHeight && document.elementFromPoint(r.left+r.width/2,r.top+20)===n;
  },top);
  await retry.click();
  await exception.getByText('Geen passage gevonden.').waitFor();
  result.AC34 &&=await next.isDisabled() && (await read()).fields.exception.revision===emptyRevision && !await box.isChecked();
  const population=field('population');
  await population.locator('[data-document-saved] button').click();
  await population.locator('[data-document-search]:enabled').waitFor();
  await population.locator('[data-document-pick]').click();
  await selectText(page,page.locator('[data-source-block]').filter({hasText:source.population}),source.population);
  await page.locator('[data-document-add=population]').click();
  await population.locator('[data-document-saved]').waitFor();
  result.AC33=(await read()).fields.population.revision===3;
  try {
    await retry.click();
    await waiting;
    await box.check();
    await page.locator('#annotation-document-next:enabled').waitFor();
    const draft=await read();
    result.AC34 &&=draft.fields.exception.absent===true;
    result.AC37=await next.evaluate(n=>n.classList.contains('btn-primary'));
    await page.route('**/annotations/document-context/confirm',r=>r.fulfill({status:503,json:{}}),{times:1});
    await next.click();
    await page.getByText(/Bevestiging niet ontvangen/).waitFor();
    result.AC37 &&=await page.locator('#annotation-question').isHidden();
    await next.click();
    await page.locator('#annotation-question').waitFor();
    const confirmed=await read();
    result.AC39=Object.values(confirmed.fields).every(f=>f.confirmed) && confirmed.fields.exception.absent
      && confirmed.basis.extraction_hash===draft.basis.extraction_hash;
    await page.reload();
    await page.locator('#annotation-question').waitFor();
    await page.locator('#annotation-document-context summary').click();
    result.AC34 &&=await box.isChecked() && await box.isDisabled();
    result.AC60=JSON.stringify((await read()).fields)===JSON.stringify(confirmed.fields);
    release();
    await page.unrouteAll({behavior:'wait'});
    result.AC62=JSON.stringify((await read()).fields)===JSON.stringify(confirmed.fields);
  } finally {release();}
  writeFileSync(output+'/guideline.json',JSON.stringify(result));
}
withBrowserEvidence(chromium,{base,output,label:'guideline-step',
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE,headless:true}},exercise)
  .catch(error=>{console.error(error);process.exit(1);});
