// Synthetic guideline only. No verbatim source examples from the clinical tests.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence} = require('./browser_evidence.cjs');
const tasks = require('./browser_annotation_tasks.cjs');

const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
const question = 'Kennisbevinding Wat is bekend over een verschijnsel, verband of effect?';
const pain = 'Bij volwassenen vermindert verpleging aan huis de pijn mogelijk meer dan gewone zorg.';
const sleep = 'Bij volwassenen verbetert de slaap mogelijk door verpleging aan huis.';
const gradePain = 'GRADE zeer laag', gradeSleep = 'GRADE hoog', strength = 'Sterk aanbevolen';
const study = 'In twee onderzoeken was het verschil in pijn klein.';
const judgement = 'Volgens de werkgroep blijft het effect op pijn onzeker.';
const instrument = 'Rotterdam Elderly Pain Observation Scale (REPOS)';
const score = 'Een REPOS-score boven 3 punten kan wijzen op pijn.';
const advice = 'Controleer de huid dagelijks.', definition = 'Het zorgplan is een overzicht van afspraken.';

async function openGuideline(page, width) {
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>Zorg thuis ' + width + '</h1>' +
    '<table><tr><th><p>Uitkomst</p></th><th><p>Bewijskracht</p></th></tr>' +
    '<tr><td><p>' + sleep + '</p></td><td><p>' + gradeSleep + '</p></td></tr>' +
    '<tr><td><p>' + pain + '</p></td><td><p>' + gradePain + '</p></td></tr></table>' +
    [strength, study, judgement, instrument, score, advice, definition].map(text => '<p>' + text + '</p>').join('') +
    '</body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'bevindingen.html', mimeType: 'text/html', buffer: Buffer.from(html),
  });
  const metadata = {title: 'Zorg thuis ' + width, date: '2026-12-03', version: '1', family: 'test'};
  for (const [field, value] of Object.entries(metadata)) await page.locator('[name=' + field + ']').fill(value);
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await page.locator('#ingest-submit').click();
  await page.waitForURL(url => url.pathname === '/annotations');
  const sid = new URL(page.url()).searchParams.get('document');
  await page.getByRole('button', {name:'Bron openen voor annotatie', exact:true}).click();
  await page.getByRole('button', {name:'Bevestig en ga annoteren', exact:true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await require('./browser_annotation_tasks.cjs').reviewGuideline(page);
  return sid;
}

async function check(page,width) {
  const calls=[], errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{
    const path=new URL(request.url()).pathname;
    if(request.method()==='POST' && ['/annotations/suggest','/annotations/application-proposal',
      '/annotations/document-context/search'].includes(path)) calls.push([path,request.postDataJSON().question]);
  });
  const providerCalls=async()=>await (await fetch(base+'/browser-test/suggestion-calls')).json();
  const before=await providerCalls();
  const sid=await openGuideline(page,width);
  const read=()=>page.evaluate(async id=>(await (await fetch('/annotations/api?document='+id)).json()).entries,sid);
  const choice=page.locator('#annotation-question'), menu=page.locator('#annotation-selection-menu');
  const ready=page.locator('#annotation-ready:enabled');
  const block=text=>page.locator('[data-source-block]').filter({hasText:text});
  const list=text=>page.locator('#annotation-saved-list li').filter({hasText:text});
  const row=role=>page.locator('#annotation-simple-rows dd[data-row='+role+']');
  const shot=async label=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:output+'/finding-'+width+'-'+label+'.png',fullPage:true});
  };
  const save=async text=>{
    await ready.click();
    await list(text).getByText('Gereed',{exact:true}).waitFor();
    await page.waitForURL(url=>!url.searchParams.has('annotation'));
    assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''),'');
  };
  const core=async text=>{
    await tasks.addAs(page,block(text),text,'core');
    await row('core').getByText(text,{exact:true}).waitFor();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
  };
  const evidence=async (text,code)=>{
    await tasks.selectText(page,block(text),text);
    await menu.waitFor();
    assert(await menu.locator('[data-add=strength_label]').isHidden());
    if(text===gradePain) {
      await menu.scrollIntoViewIfNeeded();
      await shot('selection');
      await menu.getByRole('button',{name:'Toepasselijkheid',exact:true}).click();
      assert.equal(await menu.locator('[data-task=K06]:visible').innerText(),'Klinische criteria');
      await page.keyboard.press('Escape');
    }
    if(code!=='K12') {
      await menu.getByRole('button',{name:'Onderbouwing',exact:true}).click();
      assert.deepEqual(await menu.locator('[data-task]:visible').evaluateAll(nodes=>
        Object.fromEntries(nodes.map(button=>[button.dataset.task,button.innerText]))),
        {K10:'Wetenschappelijke onderbouwing',K13:'Deskundigenoordeel'});
    }
    else assert.equal(await menu.locator('[data-task=K12]:visible').innerText(),'Bewijskracht');
    await menu.locator('[data-task='+code+']').click();
    await row(code==='K12'?'certainty':'evidence').getByText(text,{exact:true}).waitFor();
    await ready.waitFor();
  };
  const checkFinding=async (card,statement,links)=>{
    assert.equal(card.object_type,'factual_finding');
    assert.equal(card.status,'ready');
    assert(!card.recommendation_semantics && !card.recommendation_strength_label);
    for(const field of ['type_evidence_spans','factual_claim_span'])
      assert.deepEqual(card.field_evidence[field],{core:true});
    const expected=[...statement.map(text=>[text,'core',null]),...links.map(([text,task])=>[text,'evidence',task])];
    assert.equal(card.ranges.length,expected.length);
    for(const [text,role,task] of expected) {
      const id=await block(text).getAttribute('data-source-block');
      const span=card.ranges.find(anchor=>anchor.quote===text);
      assert(span,text);
      assert.deepEqual([span.block_id,span.start,span.end,span.role],[id,0,text.length,role]);
      if(task) {
        assert.deepEqual(span.tasks,[task]);
        assert.equal(span.evidence_function,'supported_by');
      }
    }
    assert.deepEqual(card.ranges.filter(a=>a.role==='core').map(a=>a.quote),statement);
  };

  // Each HTML table cell contains a paragraph, supported by the existing extractor.
  const source=await page.locator('[data-source-block]').allTextContents();
  assert.deepEqual(source.slice(source.indexOf(sleep),source.indexOf(strength)+1),[sleep,gradeSleep,pain,gradePain,strength]);
  assert(await choice.locator('input[value=factual_finding]').isEnabled());
  await choice.getByRole('radio',{name:question,exact:true}).check();
  assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''),'factual_finding');
  assert(await row('strength_label').isHidden());
  assert.deepEqual(await read(),[]);
  await shot('question');

  await block(pain).focus();
  await page.keyboard.press('Home');
  await page.keyboard.press('Shift+End');
  await menu.waitFor();
  assert.equal(await page.evaluate(()=>getSelection().toString()),pain);
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(()=>document.activeElement.dataset.add),'core');
  assert.deepEqual(calls,[]);
  await page.keyboard.press('Enter');
  await ready.waitFor();
  await evidence(gradePain,'K12');
  const [incompatible]=await Promise.all([
    page.waitForResponse(async response=>new URL(response.url()).pathname==='/annotations/check' &&
      response.ok() && (await response.json()).findings.some(item=>item.code==='annotation_task_incompatible')),
    choice.locator('input[value=recommendation]').click(),
  ]);
  await row('previous').getByText(gradePain,{exact:true}).waitFor();
  await row('core').getByText(pain,{exact:true}).waitFor();
  const {findings}=await incompatible.json();
  const reason=findings.find(item=>item.code==='annotation_task_incompatible');
  await page.locator('#annotation-simple-notes').getByText(reason.message,{exact:true}).waitFor();
  assert(await page.locator('#annotation-ready').isDisabled());
  await choice.locator('input[value=factual_finding]').click();
  await row('certainty').getByText(gradePain,{exact:true}).waitFor();
  await ready.waitFor();
  await evidence(study,'K10');
  await evidence(judgement,'K13');
  await save(pain);

  await choice.locator('input[value=factual_finding]').click();
  await core(sleep);
  await ready.waitFor();
  await evidence(gradeSleep,'K12');
  await save(sleep);

  await choice.locator('input[value=factual_finding]').click();
  await core(instrument);
  await core(score);
  await save(instrument);
  for(const [kind,text] of [['recommendation',advice],['definition',definition]]) {
    await choice.locator(`input[value=${kind}]`).click();
    await core(text);
    await save(text);
  }
  await page.reload();
  const cards=await read();
  const card=text=>cards.find(item=>item.ranges.some(span=>span.role==='core' && span.quote===text));
  assert.equal(cards.length,5);
  assert.notEqual(card(pain).annotation_id,card(sleep).annotation_id);
  assert.equal(card(instrument).annotation_id,card(score).annotation_id);
  await checkFinding(card(pain),[pain],[[gradePain,'K12'],[study,'K10'],[judgement,'K13']]);
  await checkFinding(card(sleep),[sleep],[[gradeSleep,'K12']]);
  await checkFinding(card(score),[instrument,score],[]);
  assert.equal(card(advice).object_type,'recommendation');
  assert.equal(card(definition).object_type,'definition');
  await list(pain).getByRole('link').click();
  await row('certainty').getByText(gradePain,{exact:true}).waitFor();
  assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''),'factual_finding');
  for(const text of [study,judgement]) await row('evidence').getByText(text,{exact:true}).waitFor();
  await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
  await page.waitForURL(url=>!url.searchParams.has('annotation'));
  await block(score).locator('mark[data-annotation]').click();
  await page.waitForURL(url=>url.searchParams.get('annotation')===card(score).annotation_id);
  for(const text of [instrument,score]) await row('core').getByText(text,{exact:true}).waitFor();
  assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''),'factual_finding');
  assert(await row('strength_label').isHidden());
  assert.deepEqual(await read(),cards);
  await shot('score');
  assert.deepEqual([...new Set(calls.map(([,kind])=>kind))].sort(),['definition','factual_finding','recommendation']);
  assert(calls.every(([path])=>path==='/annotations/suggest'));
  assert.deepEqual(await providerCalls(),before,'No model transport on this route, including after a change of question');
  assert.deepEqual(errors,[]);
}

const widths = process.argv[2] ? [Number(process.argv[2])] : [1440, 390];
withBrowserEvidence(chromium, {base, output, label:'finding-' + widths[0],
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE, headless:true}}, async ({newContext}) => {
  for (const width of widths) {
    const context = await newContext({viewport:{width, height:width === 390 ? 844 : 1000}}, true);
    const page = await context.newPage();
    try { await check(page, width); }
    catch (error) { await tasks.describeCard(page); throw error; }
  }
}).catch(error => { console.error(error); process.exit(1); });
