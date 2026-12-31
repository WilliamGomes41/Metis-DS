// MET-310. Real document import, card, proposal routes, validation and PostgreSQL.
// Delay the delivery of one genuine answer after it has already been decoded.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence} = require('./browser_evidence.cjs');
const tasks = require('./browser_annotation_tasks.cjs');

const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
const question = 'Begripsomschrijving Wat wordt onder een begrip verstaan?';
const setting = 'Deze richtlijn geldt in verpleeghuizen en in de thuiszorg.';
const term = 'Huidletsel', meaning = 'Een beschadiging van de huid.';
const boundary = 'Onder huidletsel vallen uitsluitend open wonden.';
const context = 'Een open wond kan pijnlijk zijn.';
const complete = 'Het zorgplan is een overzicht van afspraken.', otherCondition = 'Alleen bij jeuk.';
const manual = 'Pijn duidt op een onaangename ervaring.';

async function openGuideline(page, width) {
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>Begrippen ' + width + '</h1>' +
    [setting, term, meaning, boundary, context, complete, otherCondition, manual].map(s => '<p>' + s + '</p>').join('') +
    '</body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'begrippen.html', mimeType: 'text/html', buffer: Buffer.from(html),
  });
  const metadata = {title: 'Begrippen ' + width, date: '2026-12-03', version: '1', family: 'test'};
  for (const [field, value] of Object.entries(metadata)) await page.locator('[name=' + field + ']').fill(value);
  await page.locator('[name=class_]').selectOption('richtlijn');
  await page.locator('[name=review_option][value=uploader_sole]').check();
  await page.locator('#ingest-submit').click();
  await page.waitForURL(url => url.pathname === '/annotations');
  const sid = new URL(page.url()).searchParams.get('document');
  await page.getByRole('button', {name:'Bron openen voor annotatie', exact:true}).click();
  await page.getByRole('button', {name:'Bevestig en ga annoteren', exact:true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  return sid;
}

async function holdApplicationAnswer(page) {
  await page.evaluate(() => {
    const decode = Response.prototype.json;
    const hold = new Promise(resolve => { window.releaseProposal = resolve; });
    Response.prototype.json = async function (...args) {
      const result = await decode.apply(this, args);
      if (new URL(this.url).pathname === '/annotations/application-proposal' && result.task === 'K04') {
        Response.prototype.json = decode;
        window.earlierProposals = result.proposals;
        await hold;
      }
      return result;
    };
  });
}

async function exercise(page, width) {
  const errors = [], calls = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && ['/annotations/suggest', '/annotations/application-proposal',
      '/annotations/document-context/search'].includes(path)) calls.push([path, request.postDataJSON().question]);
  });
  const sid = await openGuideline(page, width);
  const read = () => page.evaluate(async id => (await (await fetch('/annotations/api?document=' + id)).json()).entries, sid);
  const choice = page.locator('#annotation-question'), menu = page.locator('#annotation-selection-menu');
  const ready = page.locator('#annotation-ready:enabled'), fill = page.locator('#annotation-application-fill');
  const row = role => page.locator('#annotation-simple-rows dd[data-row=' + role + ']');
  const list = text => page.locator('#annotation-saved-list li').filter({hasText:text});
  const block = text => page.locator('[data-source-block]').filter({hasText:new RegExp('^'+text.replaceAll('.', '\\.')+'$')});
  const shot = async name => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.evaluate(() => window.scrollTo({top:0, behavior:'instant'}));
    await page.screenshot({path:output + '/definition-' + width + '-' + name + '.png', fullPage:true});
  };
  const save = async text => {
    await ready.click();
    await list(text).getByText('Gereed', {exact:true}).waitFor();
    await page.waitForURL(url => !url.searchParams.has('annotation'));
    assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), '');
  };
  const controls = page.locator('#annotation-simple-rows');
  const assertDefinition = async () => {
    assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), 'definition');
    assert(await row('strength_label').isHidden());
    assert(await row('evidence').isHidden());
    assert(await row('scope').isHidden());
    assert(await row('population').isHidden());
    await page.locator('#annotation-document-context summary').filter({hasText:'Bekijk documentinformatie'}).waitFor();
    assert.equal(await controls.locator('.annotation-proposal').count(), 0);
    assert.doesNotMatch(await controls.innerText(), /Sterktelabel|Bewijskracht|Onderbouwing|thuiszorg/);
    if(!await row('core').count()) {
      assert.equal(await controls.locator('dt').count(),0);
      assert.equal(await page.locator('#annotation-simple-heading').innerText(),'Selecteer de begripsomschrijving in de bron');
    } else {
      assert.equal(await controls.locator('#annotation-extra-role').count(),0);
      if(!await row('condition').count()) assert.equal(await controls.locator('dt[data-row=condition]').count(),0);
    }
  };

  // A confirmed setting stays pinned without a second manual choice.
  await page.locator('[data-document-pick=scope]').click();
  await tasks.selectText(page, block(setting), setting);
  await menu.locator('[data-document-add=scope]').click();
  await page.locator('[data-document-field=scope] [data-document-saved]').filter({hasText:setting}).waitFor();
  await tasks.reviewGuideline(page);
  assert(await choice.locator('input[value=definition]').isEnabled());
  await choice.getByRole('radio',{name:question,exact:true}).check();
  await assertDefinition();
  assert.deepEqual(calls, []);
  assert.deepEqual(await read(), []);
  await shot('question');

  const source = block(term);
  await source.focus();
  await page.keyboard.press('Home');
  await page.keyboard.press('Shift+End');
  await menu.waitFor();
  assert.equal(await page.evaluate(() => getSelection().toString()), term);
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.add), 'core');
  await page.keyboard.press('Escape');
  await menu.waitFor({state:'hidden'});
  assert(await source.evaluate(node => document.activeElement === node));
  await page.keyboard.press('Home');
  await source.scrollIntoViewIfNeeded();
  const bounds = await source.evaluate(node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    return {start:r.left + 1, end:r.right + 1, y:r.top + r.height / 2};
  });
  await page.mouse.move(bounds.start, bounds.y);
  await page.mouse.down();
  await page.mouse.move(bounds.end, bounds.y, {steps:10});
  await page.mouse.up();
  assert.equal(await page.evaluate(() => getSelection().toString()), term);
  await menu.waitFor();
  assert.deepEqual(calls, []);
  // The initial save and the derived fields can trigger separate checks.
  // Match the check that produced the visible note to the persisted draft.
  const checks = [];
  const collectCheck = response => {
    if (new URL(response.url()).pathname === '/annotations/check') checks.push(response);
  };
  page.on('response', collectCheck);
  await tasks.choose(page, 'core');
  const note = page.locator('#annotation-simple-notes').filter({hasText:'Voeg het begrip en de volledige omschrijving toe als Uitspraak.'});
  await note.waitFor();
  page.off('response', collectCheck);
  assert(await page.locator('#annotation-ready').isDisabled());
  assert(await fill.isHidden());
  const [draft] = await read();
  assert.equal(draft.status, 'draft');
  assert.equal(draft.object_type, 'definition');
  const results = await Promise.all(checks.map(response => response.json()));
  const incomplete = results.findLast(result => result.annotation_id === draft.annotation_id &&
    result.revision === draft.revision && result.basis.snapshot_id === sid);
  assert(incomplete, 'Missing check for the current definition draft');
  assert(incomplete.findings.some(f => f.code === 'annotation_definition_incomplete'));

  const termId = await source.getAttribute('data-source-block');
  const meaningId = await block(meaning).getAttribute('data-source-block');
  const extend = async () => {
    await tasks.selectText(page, block(meaning), meaning);
    await menu.waitFor();
    assert.deepEqual((await menu.locator('[data-add]:visible').evaluateAll(nodes => nodes.map(n => n.dataset.add))).sort(),
      ['condition', 'context', 'core']);
    await tasks.choose(page, 'core');
    await row('core').getByText(meaning, {exact:true}).waitFor();
    await ready.waitFor();
    const [item] = await read();
    assert.equal(item.annotation_id, draft.annotation_id);
    assert.deepEqual(item.ranges.filter(r => r.role === 'core').map(r => [r.block_id, r.start, r.end, r.quote]), [
      [termId, 0, term.length, term], [meaningId, 0, meaning.length, meaning],
    ]);
    assert.deepEqual(item.field_evidence.defined_term.span, {block_id:termId, start:0, end:term.length});
    assert.deepEqual(item.field_evidence.definiens_span.span, {block_id:meaningId, start:0, end:meaning.length});
    return item;
  };
  const beforeProposal = await extend();
  assert(calls.every(([path, kind]) => path === '/annotations/suggest' && kind === 'definition'));
  const boundaryId = await block(boundary).getAttribute('data-source-block');
  const proposal = page.waitForResponse(response => new URL(response.url()).pathname === '/annotations/application-proposal');
  await fill.click();
  assert.deepEqual((await (await proposal).json()).proposals.map(p => [p.task, p.role, p.quote, p.block_id, p.start, p.end]), [
    ['K11', 'condition', boundary, boundaryId, 0, boundary.length],
  ]);
  assert.deepEqual(await read(), [beforeProposal]);
  await row('condition').locator('[data-application=accept]').click();
  await ready.waitFor();
  await tasks.addAs(page, block(context), context, 'context');
  await ready.waitFor();
  await assertDefinition();
  assert(await fill.isHidden());
  const [combined] = await read();
  const local=card=>card.ranges.filter(r=>r.role!=='scope');
  const assertScope=card=>{
    const scopes=card.ranges.filter(r=>r.role==='scope');
    assert.deepEqual(scopes.map(r=>r.quote),[setting]);
    const {block_id,start,end}=scopes[0];
    assert.deepEqual(card.document_links,[{block_id,start,end,role:'scope',accepted:true,revision:2}]);
  };
  assertScope(combined);
  assert.deepEqual(local(combined).map(r => [r.role, r.quote]),
    [['core', term], ['core', meaning], ['condition', boundary], ['context', context]]);
  await shot('selection');
  await row('core').locator('.annotation-line').filter({hasText:meaning}).locator('button.annotation-sign').click();
  await note.waitFor();
  assert(await page.locator('#annotation-ready').isDisabled());
  assert.deepEqual((await extend()).ranges, combined.ranges);
  await save(term);
  const [saved] = await read();
  assert.equal(saved.annotation_id, draft.annotation_id);
  assert.equal(saved.status, 'ready');
  assert.equal(saved.object_type, 'definition');
  assert.deepEqual(saved.ranges, combined.ranges);
  assert(!saved.recommendation_semantics && !saved.recommendation_strength_label);

  const firstCalls = calls.splice(0);
  assert.deepEqual(firstCalls.filter(([path]) => path !== '/annotations/suggest'), [['/annotations/application-proposal', 'definition']]);
  assert(firstCalls.every(([,kind]) => kind === 'definition'));
  if (width === 1440) {
    // A previous question may answer after a change. The answer must be harmless even if fully decoded.
    await choice.locator('input[value=recommendation]').click();
    await tasks.addAs(page, block(complete), complete, 'core');
    await ready.waitFor();
    await holdApplicationAnswer(page);
    await fill.click();
    await page.waitForFunction(() => window.earlierProposals);
    assert.deepEqual(await page.evaluate(() => window.earlierProposals.map(p => [p.task, p.quote])), [['K04', otherCondition]]);
    await choice.locator('input[value=definition]').click();
    await page.evaluate(() => window.releaseProposal());
  } else {
    await choice.locator('input[value=definition]').click();
    await tasks.addAs(page, block(complete), complete, 'core');
  }
  await ready.waitFor();
  await assertDefinition();
  assert.equal(await controls.locator('[data-application=accept]').count(), 0);
  // De bevestigde setting sluit de twee taken voor dit toepassingsveld uit.
  assert.deepEqual(calls.filter(([path, kind]) => path !== '/annotations/suggest' || kind !== 'definition'),
    width === 1440 ? [['/annotations/suggest','recommendation'],
      ...Array.from({length:8}, () => ['/annotations/application-proposal','recommendation'])] : []);
  await save(complete);
  await page.reload();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  const cards = await read();
  assert.equal(cards.length, 2);
  const second = cards.find(c => c.annotation_id !== saved.annotation_id);
  assert.equal(second.status, 'ready');
  assert.equal(second.object_type, 'definition');
  assertScope(second);
  assert.deepEqual(local(second).map(r => [r.role,r.quote]), [['core',complete]]);
  const id = second.ranges[0].block_id;
  assert.deepEqual(second.field_evidence.defined_term.span, {block_id:id, start:0, end:'Het zorgplan'.length});
  assert.deepEqual(second.field_evidence.definiens_span.span, {block_id:id, start:complete.indexOf('een'), end:complete.length});

  const reopen = async () => {
    await page.waitForURL(url => url.searchParams.get('annotation') === saved.annotation_id);
    await row('core').getByText(meaning, {exact:true}).waitFor();
    await assertDefinition();
    for (const text of [term, meaning]) await block(text).locator('mark[data-current][data-role=core]').waitFor();
    assert.deepEqual((await read()).find(c => c.annotation_id === saved.annotation_id), saved);
  };
  await list(term).getByRole('link').click();
  await reopen();
  await page.getByRole('link',{name:'Sluit kaart', exact:true}).click();
  await page.waitForURL(url => !url.searchParams.has('annotation'));
  await block(term).locator('mark[data-annotation]').first().click();
  await reopen();
  await shot('reopened');
  await row('condition').locator('button.annotation-sign').click();
  await ready.waitFor();
  await tasks.selectText(page, block(boundary), boundary);
  await menu.locator('[data-add=condition]').click();
  await ready.waitFor();
  await save(term);
  const final = await read();
  assert.deepEqual(final.find(c => c.annotation_id === second.annotation_id), second);
  const updated = final.find(c => c.annotation_id === saved.annotation_id);
  assert.equal(updated.status, 'ready');
  // The manually reattached boundary follows the links that remained in place.
  const [first, secondPart, condition, extra] = local(saved);
  assertScope(updated);
  assert.deepEqual(local(updated), [first, secondPart, extra, condition]);

  // An unfamiliar phrasing needs two manual bindings inside the same statement.
  calls.length = 0;
  const passage = block(manual), blockId = await passage.getAttribute('data-source-block');
  await choice.locator('input[value=definition]').click();
  await tasks.addAs(page, passage, manual, 'core');
  await note.waitFor();
  assert(await page.locator('#annotation-ready').isDisabled());
  await tasks.selectText(page, passage, 'Pijn');
  await menu.waitFor();
  assert(await menu.locator('[data-add=defined_term]').isVisible());
  await tasks.choose(page, 'defined_term');
  await menu.waitFor({state:'hidden'});
  assert(await page.locator('#annotation-ready').isDisabled());
  await tasks.addAs(page, passage, 'een onaangename ervaring.', 'definiens_span');
  await ready.waitFor();
  await assertDefinition();
  await save(manual);
  await page.reload();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  const restored = await read();
  assert.equal(restored.length, 3);
  for (const card of final) assert.deepEqual(restored.find(c => c.annotation_id === card.annotation_id), card);
  const third = restored.find(c => c.ranges.some(r => r.block_id === blockId));
  assert.equal(third.status, 'ready');
  assert.equal(third.object_type, 'definition');
  assertScope(third);
  assert.deepEqual(local(third).map(r => [r.role, r.block_id, r.start, r.end, r.quote]),
    [['core', blockId, 0, manual.length, manual]]);
  assert.deepEqual(third.field_evidence.defined_term.span, {block_id:blockId, start:0, end:'Pijn'.length});
  assert.deepEqual(third.field_evidence.definiens_span.span, {block_id:blockId, start:manual.indexOf('een'), end:manual.length});
  assert(calls.every(([path, kind]) => path === '/annotations/suggest' && kind === 'definition'));
  assert.deepEqual(errors, []);
}

const widths = process.argv[2] ? [Number(process.argv[2])] : [1440, 390];
withBrowserEvidence(chromium, {base, output, label:'definition-' + widths[0],
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE, headless:true}}, async ({newContext}) => {
  for (const width of widths) {
    const context = await newContext({viewport:{width, height:width === 390 ? 844 : 1200}}, true);
    const page = await context.newPage();
    try { await exercise(page, width); }
    catch (error) { await tasks.describeCard(page); throw error; }
  }
}).catch(error => { console.error(error); process.exit(1); });
