// MET-312. Read real field answers and delay their delivery after JSON decoding.
// Only the first exception request fails at the HTTP boundary.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence} = require('./browser_evidence.cjs');
const tasks = require('./browser_annotation_tasks.cjs');
const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
const endpoint = '/annotations/application-proposal';
const core = 'Controleer de huid dagelijks.', setting = 'Setting: In de thuiszorg.';
const situation = 'Situatie: Tijdens de ochtendronde.', manual = 'Bij het eerste contact.';
const shared = 'Rationale: Doe dit alleen bij jeuk.', argument = 'Overweging: De kosten zijn laag.';
const exception = 'Behalve bij ernstig huidletsel.';
const finding = 'Verpleging aan huis vermindert mogelijk de pijn.';
const study = 'Twee onderzoeken ondersteunen deze bevinding over pijn.';
const certainty = 'De bewijskracht voor pijn is laag.';
const opinion = 'Volgens de werkgroep blijft het effect op pijn onzeker.';
const fieldLabels = [
  ['K10','evidence','Wetenschappelijke onderbouwing',study],
  ['K12','certainty','Bewijskracht',certainty],
  ['K13','evidence','Deskundigenoordeel',opinion],
];

async function openGuideline(page, width) {
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>Huidcontrole ' + width + '</h1>' +
    [core, setting, situation, shared, argument, manual, exception].map(text => '<p>' + text + '</p>').join('') +
    '<h2>Bevinding over pijn</h2>' +
    [finding, 'De bewijskracht voor slaap is hoog.', certainty, study, opinion, 'Sterk aanbevolen.']
      .map(text => '<p>' + text + '</p>').join('') +
    '</body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'velden.html', mimeType:'text/html', buffer:Buffer.from(html),
  });
  const metadata = {title:'Veldzoeken ' + width, date:'2026-12-03', version:'1', family:'test'};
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

async function check(page, width) {
  const errors = [], calls = [], counts = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if(path === endpoint) calls.push(request.postDataJSON());
    if(path === endpoint + '/answer') counts.push(request.postDataJSON());
  });
  const sid = await openGuideline(page, width);
  const cards = () => page.evaluate(async id => (await (await fetch('/annotations/api?document=' + id)).json()).entries, sid);
  const read = async () => (await cards())[0];
  const menu = page.locator('#annotation-selection-menu');
  const block = text => page.locator('[data-source-block]').filter({hasText:text});
  const ready = page.locator('#annotation-ready:enabled');
  const row = role => page.locator('#annotation-simple-rows dd[data-row=' + role + ']');
  const proposed = label => page.locator('#annotation-simple-rows .annotation-proposal').filter({hasText:'Voorstel van Metis · ' + label});
  const choose = label => menu.getByRole('button', {name:label, exact:true}).click();
  const shot = async name => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path:output + '/fields-' + width + '-' + name + '.png', fullPage:width === 390});
  };
  await page.locator('#annotation-question').locator('input[value=recommendation]').click();
  await tasks.addAs(page, block(core), core, 'core');
  await ready.waitFor();
  assert.deepEqual(calls, []);
  const first = width === 1440 ? 'K04' : 'K08', last = first === 'K04' ? 'K08' : 'K04';
  const labels = {K04:'Voorwaarde', K08:'Rationale'};
  await page.evaluate(({endpoint, last}) => {
    const decode = Response.prototype.json;
    window.releases = {};
    Response.prototype.json = async function (...args) {
      const result = await decode.apply(this, args);
      if (new URL(this.url).pathname === endpoint && ['K02','K03',last].includes(result.task))
        await new Promise(resolve => { window.releases[result.task] = resolve; });
      return result;
    };
  }, {endpoint, last});
  let failed = false;
  await page.route('**' + endpoint, route => {
    if (!failed && route.request().postDataJSON().task === 'K05') {
      failed = true;
      return route.fulfill({status:503, json:{error:'unavailable'}});
    }
    return route.fallback();
  });
  const fill = page.locator('#annotation-application-fill:enabled');
  await fill.click();
  await proposed(labels[first]).waitFor();
  await page.waitForFunction(() => Object.keys(window.releases).length === 3);
  assert.deepEqual(calls.map(c => c.task).sort(), ['K01','K02','K03','K04','K05','K06','K07','K08','K09','K10']);
  for (const call of calls) {
    assert.equal(call.question, 'recommendation');
    assert.deepEqual(Object.keys(call).sort(), ['annotation_id','basis','question','revision','snapshot_id','task']);
  }
  assert.equal((await read()).ranges.length, 1);
  assert.equal(await proposed(labels[last]).count(), 0);
  await row('application').getByText(/Geen eenduidige passage voor Overwegingen/).waitFor();
  const retry = row('application').getByRole('button', {name:'Uitzondering opnieuw zoeken'});
  await retry.evaluate(node => node.scrollIntoView({block:'center', behavior:'instant'}));
  await shot('independent');
  await retry.click();
  await row('application').getByText(/opnieuw zoeken/).waitFor({state:'hidden'});
  assert.deepEqual(calls.slice(10).map(c => c.task), ['K05']);
  await tasks.selectText(page, block(manual), manual);
  await choose('Toepasselijkheid');
  const group = menu.getByRole('group', {name:'Toepasselijkheid'});
  assert.deepEqual(await group.locator('button:visible').allInnerTexts(),
    ['Specifieke doelgroep','Setting','Specifieke situatie','Voorwaarde','Uitzondering','Klinische criteria']);
  await choose('Specifieke situatie');
  await page.waitForFunction(async id => (await (await fetch('/annotations/api?document=' + id)).json())
    .entries[0].ranges.some(a => a.tasks?.includes('K03')), sid);
  await page.evaluate(() => { window.releases.K03(); window.releases.K02(); });
  await proposed('Setting').waitFor();
  assert.equal(await proposed('Situatie').count(), 0);
  await proposed(labels[first]).locator('[data-application=decline]').click();
  await page.evaluate(last => window.releases[last](), last);
  await proposed(labels[last]).locator('[data-application=accept]').click();
  await proposed('Setting').locator('[data-application=accept]').click();
  await ready.waitFor();
  const linked = (await read()).ranges;
  assert.equal(linked.find(a => a.tasks?.includes('K03')).quote, manual);
  assert.equal(linked.find(a => a.tasks?.includes('K02')).quote, setting);
  assert(!linked.some(a => a.tasks?.includes(first)));
  assert.equal(linked.find(a => a.tasks?.includes(last)).quote, shared);
  assert(counts.some(answer => answer.tasks?.[first]?.declined === 1));
  assert(counts.some(answer => answer.tasks?.[last]?.accepted === 1));
  assert(!JSON.stringify(counts).includes('jeuk'));

  const linkedRow = row(last === 'K08' ? 'evidence' : 'condition');
  assert.equal(await linkedRow.locator('.annotation-line:not(.annotation-proposal) button').filter({hasText:'+'}).count(),0);
  await tasks.selectText(page, block(shared), shared);
  assert.equal(await page.evaluate(() => getSelection().toString()), shared);
  await choose('Onderbouwing');
  assert.deepEqual(await menu.getByRole('group', {name:'Onderbouwing'}).locator('button:visible').allInnerTexts(),
    ['Rationale','Overwegingen','Wetenschappelijke onderbouwing']);
  await shot('menu');
  await page.keyboard.press('Escape');
  assert(await menu.getByRole('button', {name:'Onderbouwing'}).evaluate(node => node === document.activeElement));
  assert.equal(await page.evaluate(() => getSelection().toString()), shared);
  await choose(first === 'K08' ? 'Onderbouwing' : 'Toepasselijkheid');
  await choose(labels[first]);
  await ready.waitFor();
  await tasks.selectText(page, block(exception), exception);
  await choose('Toepasselijkheid');
  await choose('Uitzondering');
  await ready.waitFor();
  await tasks.selectText(page, block(argument), argument);
  await choose('Onderbouwing');
  await choose('Overwegingen');
  await ready.waitFor();
  const before = calls.length;
  await fill.click();
  await ready.waitFor();
  assert.deepEqual(calls.slice(before).map(c => c.task).sort(), ['K01','K06','K07','K10']);
  await ready.click();
  await page.waitForURL(url => !url.searchParams.has('annotation'));
  await page.reload();
  await page.locator('#annotation-saved-list a').filter({hasText:core}).click();
  await row('evidence').getByText(argument, {exact:true}).waitFor();
  const persisted = await read();
  assert.equal(persisted.status, 'ready');
  const same = persisted.ranges.filter(a => a.quote === shared);
  assert.equal(same.length, 2);
  assert.deepEqual(same.map(a => [a.block_id,a.start,a.end]), Array(2).fill([await block(shared).getAttribute('data-source-block'),0,shared.length]));
  assert.deepEqual(same.find(a => a.role === 'condition').tasks, ['K04']);
  assert.deepEqual(same.find(a => a.role === 'evidence').tasks, ['K08']);
  assert.equal(same.find(a => a.role === 'evidence').evidence_function, 'explains');
  assert.equal(persisted.ranges.find(a => a.tasks?.includes('K05')).quote, exception);
  await row('evidence').evaluate(node => node.scrollIntoView({block:'center', behavior:'instant'}));
  await shot('reopened');

  // The finding must not inherit the advice, its strength or the other outcome's grade.
  await page.getByRole('link', {name:'Sluit kaart', exact:true}).click();
  await page.waitForURL(url => !url.searchParams.has('annotation'));
  await page.getByRole('button', {name:'Verder lezen', exact:true}).click();
  await block(finding).waitFor();
  const providerCalls = async () => (await fetch(base + '/browser-test/suggestion-calls')).json();
  const initialCalls = await providerCalls(), start = calls.length;
  await page.locator('#annotation-question').locator('input[value=factual_finding]').click();
  await tasks.addAs(page, block(finding), finding, 'core');
  await ready.waitFor();
  assert.equal(calls.length, start);
  const draft = await cards();
  assert.equal(draft.length, 2);
  assert.deepEqual(await providerCalls(), initialCalls);
  await fill.click();
  for (const [, target, label, quote] of fieldLabels) {
    await proposed(label).getByText(quote, {exact:true}).waitFor();
    assert.equal(await proposed(label).evaluate(node => node.closest('dd').dataset.row), target);
  }
  await row('application').getByText(/Metis zoekt nog/).waitFor({state:'hidden'});
  const requested = calls.slice(start);
  assert.deepEqual(requested.map(call => call.task).sort(), ['K01','K02','K03','K04','K05','K06','K10','K12','K13']);
  assert(requested.every(call => call.question === 'factual_finding'));
  assert.deepEqual((await providerCalls()).slice(initialCalls.length).sort(), ['annotation_K10','annotation_K12','annotation_K13']);
  assert.deepEqual(await cards(), draft);
  assert.equal(await page.locator('#annotation-simple-rows .annotation-proposal').count(), 3);
  assert.doesNotMatch(await page.locator('#annotation-simple-rows').innerText(), /\bK\d\d\b|Sterktelabel|Rationale|Overwegingen/);
  await page.locator('#annotation-simple-rows dt[data-row=certainty]').evaluate(node =>
    node.scrollIntoView({block:'start', behavior:'instant'}));
  await shot('finding');
  for (const [, , label] of fieldLabels) await proposed(label).locator('[data-application=accept]').click();
  await ready.waitFor();
  await row('certainty').getByRole('button', {name:'Bewijskracht weghalen: ' + certainty}).click();
  await ready.waitFor();
  const again = calls.length;
  await fill.click();
  await proposed('Bewijskracht').locator('[data-application=accept]').click();
  await ready.waitFor();
  assert.deepEqual(calls.slice(again).map(call => call.task).sort(), ['K01','K02','K03','K04','K05','K06','K12']);
  await ready.click();
  await page.waitForURL(url => !url.searchParams.has('annotation'));
  await page.reload();
  const restored = await cards();
  assert.equal(restored.length, 2);
  assert.deepEqual(restored.find(card => card.annotation_id === persisted.annotation_id), persisted);
  const second = restored.find(card => card.object_type === 'factual_finding');
  assert.equal(second.status, 'ready');
  assert.equal(second.ranges.length, 4);
  await page.locator('#annotation-saved-list a').filter({hasText:finding}).click();
  for (const [task, target, , quote] of fieldLabels) {
    await row(target).getByText(quote, {exact:true}).waitFor();
    const span = second.ranges.find(anchor => anchor.quote === quote);
    assert.deepEqual([span.role,span.tasks,span.evidence_function], ['evidence',[task],'supported_by']);
    assert.deepEqual([span.block_id,span.start,span.end], [await block(quote).getAttribute('data-source-block'),0,quote.length]);
  }
  assert.deepEqual(errors, []);
}

const widths = process.argv[2] ? [Number(process.argv[2])] : [1440,390];
withBrowserEvidence(chromium, {base, output, label:'fields-' + widths[0],
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE, headless:true}}, async ({newContext}) => {
  for (const width of widths) {
    const context = await newContext({viewport:{width,height:width === 390 ? 844 : 1000}}, true);
    const page = await context.newPage();
    try { await check(page, width); }
    catch (error) { await tasks.describeCard(page); throw error; }
  }
}).catch(error => { console.error(error); process.exit(1); });
