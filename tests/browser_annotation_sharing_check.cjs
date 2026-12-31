// Exercise the signed-in editor against the real annotation store.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence} = require('./browser_evidence.cjs');
const tasks = require('./browser_annotation_tasks.cjs');
const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
const A='Controleer de huid dagelijks.', B='Bespreek de bevindingen.', C='Gebruik geen zeep.';
const condition='Alleen bij jeuk.', exception='Behalve bij koorts.';
const reason='Dit voorkomt huidletsel.', replacement='Alleen bij aanhoudende jeuk.';
async function openGuideline(page, width) {
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>Huidcontrole ' + width + '</h1>' +
    [A, B, C, condition, exception, reason, replacement].map(text => '<p>' + text + '</p>').join('') +
    '</body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'advies.html', mimeType: 'text/html', buffer: Buffer.from(html),
  });
  const metadata = {title: 'Huidcontrole ' + width, date: '2026-12-03', version: '1', family: 'test'};
  for (const [field, value] of Object.entries(metadata)) await page.locator('[name=' + field + ']').fill(value);
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await page.locator('#ingest-submit').click();
  await page.waitForURL(url => url.pathname === '/annotations');
  const sid = new URL(page.url()).searchParams.get('document');
  await page.getByRole('button', {name: 'Bron openen voor annotatie', exact: true}).click();
  await page.getByRole('button', {name: 'Bevestig en ga annoteren', exact: true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
  return sid;
}

const outage=process.argv.includes('--identity-outage');
async function failSessionOnce(page, path) {
  await page.route('**/annotations/'+path, async route=>{
    const response=await route.fetch({headers:{cookie:'console_session=test-identity-outage'}});
    await route.fulfill({response});
  },{times:1});
}

async function check(page,width) {
  const commands=[], errors=[];
  page.on('pageerror', error=>errors.push(error.message));
  page.on('request', request=>{
    if(new URL(request.url()).pathname==='/annotations/share') commands.push(request.postDataJSON());
  });
  const sid=await openGuideline(page,width);
  if(outage) {
    await failSessionOnce(page,'source-search?*');
    const query=page.locator('#annotation-query');
    await query.fill('huid');
    const failed=page.waitForResponse('**/annotations/source-search?*');
    await query.press('Enter');
    assert.equal((await failed).status(),503);
    await page.locator('#annotation-search-status').filter({hasText:'Probeer opnieuw'}).waitFor();
    assert.equal(await query.inputValue(),'huid');
    await query.press('Enter');
    await page.locator('#annotation-search-results a').filter({hasText:A}).waitFor();
  }
  const read=()=>page.evaluate(async sid=>(await (await fetch('/annotations/api?document='+sid)).json()).entries,sid);
  const block=text=>page.locator('[data-source-block]').filter({hasText:text});
  const contextFields=()=>page.evaluate(async sid=>(await (await fetch('/annotations/document-context?document='+sid)).json()).fields,sid);
  const fields=await contextFields();
  const shareAction=page.getByRole('button',{name:'Ook toepassen op andere kennisobjecten',exact:true});
  const noGeneralAction=async()=>!await page.locator('#annotation-controls button').filter({hasText:/Passage delen of hergebruiken|Passage koppelen/}).count();
  const results={};
  results.AC50b=await noGeneralAction();
  const ready=page.locator('#annotation-ready:enabled');
  const list=text=>page.locator('#annotation-saved-list li').filter({hasText:text});
  const row=role=>page.locator('#annotation-simple-rows dd[data-row='+role+']');
  const shot=async name=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:output+'/sharing-'+width+'-'+name+'.png',fullPage:width===390});
  };
  async function create(core,links) {
    await page.locator('#annotation-question').locator('input[value=recommendation]').click();
    await tasks.addAs(page,block(core),core,'core');
    await ready.waitFor();
    results.AC50b &&=await noGeneralAction();
    results.AC50c=results.AC50c!==false && !await shareAction.count();
    for(const [text,role,task] of links) {
      const menu=page.locator('#annotation-selection-menu');
      await tasks.selectText(page,block(text),text);
      const field=menu.locator('[data-task='+task+']');
      await menu.getByRole('button',{name:role==='evidence' ? 'Onderbouwing' : 'Toepasselijkheid',exact:true}).click();
      await field.click();
      await row(role).getByText(text,{exact:true}).waitFor();
      await ready.waitFor();
    }
    await ready.click();
    await list(core).getByText('Gereed',{exact:true}).waitFor();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
  }
  await create(A,[[condition,'condition','K04'],[reason,'evidence','K08']]);
  await list(A).getByRole('link').click();
  await row('condition').getByText(condition,{exact:true}).waitFor();
  await ready.waitFor();
  results.AC50e=!(await shareAction.count());
  await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
  await page.waitForURL(url=>!url.searchParams.has('annotation'));
  await create(B,[[exception,'exception','K05']]);
  await create(C,[]);
  await page.reload();
  await list(A).getByRole('link').click();
  await row('condition').getByText(condition,{exact:true}).waitFor();
  await ready.waitFor();
  await row('evidence').evaluate(node=>node.scrollIntoView({block:'center',behavior:'instant'}));
  await shot('saved');
  const card=(entries,text)=>entries.find(item=>item.ranges.some(span=>span.role==='core' && span.quote===text));
  const linked=(entries,text,role)=>card(entries,text).ranges.find(span=>span.role===role);
  const original=await read();
  assert.equal(original.length,3);
  const host=page.locator('#annotation-sharing');
  const button=name=>host.getByRole('button',{name,exact:true});
  assert.equal(await page.getByRole('button',{name:/Passage delen of hergebruiken|Passage koppelen/}).count(),0);
  const preview=host.locator('[data-impact]');
  const checkImpact=async (...expected)=>assert.deepEqual(await preview.locator('li').allTextContents(),expected);
  const select=async text=>{
    const line=page.locator('#annotation-simple-rows .annotation-line').filter({hasText:text});
    const apply=line.getByRole('button',{name:'Ook toepassen op andere kennisobjecten',exact:true});
    await apply.waitFor();
    if(width===390) await apply.press('Enter');
    else await apply.click();
  };
  const saved=async()=>host.getByText('Wijziging opgeslagen.',{exact:true}).waitFor();
  results.AC50b &&=await noGeneralAction();
  await select(condition);
  assert(await button('Koppelen').isDisabled());
  results.AC50d=await host.getByRole('checkbox').count()===2 && (await host.innerText()).includes(condition);
  results.AC50e &&=await host.getByRole('checkbox',{name:A}).count()===0;
  results.AC50c &&=await row('core').getByRole('button',{name:'Ook toepassen op andere kennisobjecten'}).count()===0;
  await host.getByRole('checkbox',{name:B}).check();
  await host.getByRole('checkbox',{name:C}).check();
  await checkImpact(A,B,C);
  await host.getByRole('checkbox',{name:C}).uncheck();
  await checkImpact(A,B);
  await button('Annuleren').click();
  assert.deepEqual(await read(),original);
  assert.deepEqual(commands,[]);
  await select(condition);
  await host.getByRole('checkbox',{name:B}).check();
  await checkImpact(A,B);
  let failedShare;
  if(outage) {
    await failSessionOnce(page,'share');
    failedShare=page.waitForResponse('**/annotations/share');
  } else if(width===1440) {
    // Drop a genuine success after commit. The retry must replay the same command.
    await page.route('**/annotations/share',async route=>{
      const response=await route.fetch();
      assert.equal(response.status(),200);
      await route.abort();
    },{times:1});
  }
  await button('Koppelen').click();
  if(outage) {
    assert.equal((await failedShare).status(),503);
    await button('Opnieuw proberen').waitFor();
    assert(await host.getByRole('checkbox',{name:B}).isChecked());
    assert.deepEqual(await read(),original);
    assert.equal(commands.length,1);
  }
  if(outage || width===1440) await button('Opnieuw proberen').click();
  await saved();
  if(outage || width===1440) assert.deepEqual(commands[0],commands[1]);
  const first=await read();
  assert.deepEqual(linked(first,A,'condition').shared,linked(first,B,'condition').shared);
  assert(linked(first,B,'condition').shared);
  assert.deepEqual(card(first,C),card(original,C));
  if(outage) {
    assert.equal(commands.length,2);
    for(const text of [A,B]) assert.equal(card(first,text).revision,card(original,text).revision+1);
    assert.deepEqual(errors,[]);
    return;
  }
  await list(B).getByRole('link').click();
  await row('condition').getByText(/Gedeeld/).waitFor();
  await page.locator('#annotation-question').locator('input[value=definition]').click();
  assert.equal(await page.locator('#annotation-question').evaluate(group=>group.querySelector('input:checked')?.value || ''),'recommendation');
  await page.locator('#annotation-status').filter({hasText:'Ontkoppel eerst'}).waitFor();
  await list(A).getByRole('link').click();
  await select(reason);
  await host.getByRole('checkbox',{name:B}).check();
  await checkImpact(A,B);
  await button('Koppelen').click();
  await saved();
  await page.reload();
  await list(B).getByRole('link').click();
  await row('evidence').getByText(/Gedeeld/).waitFor();
  await row('exception').getByText(exception,{exact:true}).waitFor();
  const second=await read();
  assert.deepEqual(linked(second,A,'evidence').shared,linked(second,B,'evidence').shared);
  assert.equal(linked(second,B,'evidence').quote,reason);
  assert.deepEqual(linked(second,B,'evidence').tasks,['K08']);
  assert.deepEqual(linked(second,B,'condition').tasks,['K04']);
  assert.deepEqual(linked(second,B,'exception').tasks,['K05']);
  await row('condition').getByRole('button',{name:'Nieuwe versie aanwijzen'}).click();
  await host.getByText('Selecteer in de bron de nieuwe passage voor alle gekoppelde kaarten.').waitFor();
  await tasks.selectText(page,block(replacement),replacement);
  await page.getByRole('button',{name:'Als nieuwe versie gebruiken'}).click();
  await checkImpact(A,B);
  assert.deepEqual(await read(),second);
  await preview.evaluate(node=>node.scrollIntoView({block:'center',behavior:'instant'}));
  await shot('replace');
  await button('Nieuwe versie opslaan').click();
  await saved();
  await page.reload();
  await row('condition').getByText(replacement,{exact:true}).waitFor();
  const third=await read();
  assert.notDeepEqual(linked(third,A,'condition').shared,linked(first,A,'condition').shared);
  assert.deepEqual(linked(third,A,'condition').shared,linked(third,B,'condition').shared);
  assert.equal(linked(third,A,'condition').quote,replacement);
  assert.deepEqual(linked(third,B,'exception'),linked(original,B,'exception'));
  if(width===1440) {
    // An ordinary local edit keeps both pinned versions, even on a draft.
    await tasks.addAs(page,block(condition),condition,'context');
    await row('context').getByText(condition,{exact:true}).waitFor();
    await ready.waitFor();
    const draft=await read();
    assert.equal(card(draft,B).status,'draft');
    assert.deepEqual(linked(draft,B,'condition'),linked(third,B,'condition'));
    assert.deepEqual(linked(draft,B,'evidence'),linked(third,B,'evidence'));
  }
  await row('condition').getByRole('button',{name:/Alleen hier ontkoppelen/}).click();
  await button('Alleen hier ontkoppelen').waitFor();
  await checkImpact(B);
  await preview.evaluate(node=>node.scrollIntoView({block:'center',behavior:'instant'}));
  await shot('unlink');
  if(width===390) {
    // Exercise the refusal message before the real, optional unlink.
    const before=await read();
    await page.route('**/annotations/share',route=>route.fulfill({
      status:422,json:{error:'annotation_condition_required'}
    }),{times:1});
    await button('Alleen hier ontkoppelen').click();
    await host.getByText(/Een kaart zou de noodzakelijke voorwaarde verliezen/).waitFor();
    assert.deepEqual(await read(),before);
    await button('Sluiten').click();
    await row('condition').getByRole('button',{name:/Alleen hier ontkoppelen/}).click();
    await button('Alleen hier ontkoppelen').waitFor();
    await checkImpact(B);
  }
  await button('Alleen hier ontkoppelen').click();
  await saved();
  await page.reload();
  await row('exception').getByText(exception,{exact:true}).waitFor();
  assert.equal(await row('condition').getByText(replacement,{exact:true}).count(),0);
  const last=await read();
  assert.equal(linked(last,B,'condition'),undefined);
  if(width===1440) assert.equal(linked(last,B,'context').quote,condition);
  assert.deepEqual(card(last,A),card(third,A));
  assert.deepEqual(card(last,C),card(original,C));
  assert.deepEqual(linked(last,B,'exception'),linked(original,B,'exception'));
  assert.deepEqual(linked(last,B,'evidence'),linked(second,B,'evidence'));
  assert.deepEqual(errors,[]);
  results.AC50g=JSON.stringify(await contextFields())===JSON.stringify(fields) &&
    linked(last,A,'condition').quote===replacement && !linked(last,B,'condition') &&
    linked(first,A,'condition').block_id===linked(first,B,'condition').block_id;
  require('node:fs').writeFileSync(output+'/sharing-'+width+'.json',JSON.stringify(results));
}
const widths = outage ? [1440] : process.argv[2] ? [Number(process.argv[2])] : [1440, 390];
withBrowserEvidence(chromium, {base, output, label:'sharing-' + widths[0],
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE, headless:true}}, async ({newContext}) => {
  for (const width of widths) {
    const context = await newContext({viewport:{width, height:width === 390 ? 844 : 1000}}, true);
    const page = await context.newPage();
    try { await check(page, width); }
    catch (error) { await tasks.describeCard(page); throw error; }
  }
}).catch(error => { console.error(error); process.exit(1); });
