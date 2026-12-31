// MET-309. Exercise the real card, authentication, source and PostgreSQL writes.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const {withBrowserEvidence} = require('./browser_evidence.cjs');
const tasks = require('./browser_annotation_tasks.cjs');

const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
const first = 'Controleer de huid dagelijks.', next = 'Bespreek de bevindingen.';
const against = 'Gebruik geen zeep.', strength = 'Sterk – tegen';
const population = 'Dit geldt voor patiënten in de thuiszorg.', condition = 'Alleen bij jeuk.';
const question = 'Aanbeveling Wat wordt aanbevolen of afgeraden?';

const evidence = [
  ['K08', 'Rationale', 'Vroege herkenning voorkomt schade.', 'explains'],
  ['K09', 'Overwegingen', 'De controle vraagt weinig tijd.', 'explains'],
  ['K10', 'Wetenschappelijke onderbouwing', 'Een studie vond minder huidletsel.', 'supported_by'],
];

async function upload(page, title, heading, passages) {
  await page.goto(base + '/ingest');
  const html = '<html><body><h1>' + heading + '</h1>' +
    passages.map(text => '<p>' + text + '</p>').join('') + '</body></html>';
  await page.locator('[name=file]').setInputFiles({
    name: 'advies.html', mimeType: 'text/html', buffer: Buffer.from(html),
  });
  const metadata = {title, date: '2026-12-03', version: '1', family: 'test'};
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

async function drag(page, block, text) {
  await block.scrollIntoViewIfNeeded();
  const [start, end] = await block.evaluate(node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    const rects = [...range.getClientRects()];
    return [rects[0], rects.at(-1)].map(r => ({left:r.left, right:r.right, y:r.top+r.height/2}));
  });
  await page.mouse.move(start.left + 1, start.y);
  await page.mouse.down();
  await page.mouse.move(end.right + 1, end.y, {steps: 12});
  await page.mouse.up();
  assert.equal(await page.evaluate(() => getSelection().toString()), text);
}

// Hold an already decoded response. Cancelling an in-flight request alone cannot
// prevent this obsolete result from reaching the original caller.
async function delayEarlierAnswer(page) {
  await page.evaluate(() => {
    const decode = Response.prototype.json;
    const hold = new Promise(resolve => { window.releaseAnswer = resolve; });
    Response.prototype.json = async function (...args) {
      const result = await decode.apply(this, args);
      if (new URL(this.url).pathname === '/annotations/suggest') {
        Response.prototype.json = decode;
        window.earlierType = result.object_type;
        await hold;
      }
      return result;
    };
  });
}

async function check(page, width) {
  const errors = [], requests = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', request => {
    if (request.method() !== 'POST') return;
    const path = new URL(request.url()).pathname;
    if (['/annotations/suggest', '/annotations/application-proposal', '/annotations/document-context/search'].includes(path))
      requests.push([path, request.postDataJSON().question]);
  });
  const account = await (await fetch(base + '/browser-manifest')).json();
  await page.goto(base + '/login');
  await page.locator('[name=username]').fill(account.username);
  await page.locator('[name=password]').fill(account.password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => url.pathname !== '/login');
  const sid = await upload(page, 'Advies ' + width, 'Huidzorg ' + width, [first, population, condition, next, against, strength]);
  const read = (documentId = sid) => page.evaluate(async id =>
    (await (await fetch('/annotations/api?document=' + id)).json()).entries, documentId);
  const choice = page.locator('#annotation-question'), menu = page.locator('#annotation-selection-menu');
  const block = text => page.locator('[data-source-block]').filter({hasText: text});
  const row = role => page.locator('#annotation-simple-rows dd[data-row=' + role + ']');
  const list = text => page.locator('#annotation-saved-list li').filter({hasText: text});
  const ready = page.locator('#annotation-ready:enabled');
  const shot = async name => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path: output + '/recommendation-' + width + '-' + name + '.png', fullPage:true});
  };
  const save = async text => {
    await ready.click();
    await list(text).getByText('Gereed', {exact:true}).waitFor();
    await page.waitForURL(url => !url.searchParams.has('annotation'));
    assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), '', 'The next statement needs its own question');
  };

  assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), '');
  assert.deepEqual(await choice.locator('input').evaluateAll(options =>
    options.map(option => [option.value, option.labels[0].innerText.replace(/\s+/g," "), option.disabled])), [
    ['recommendation', question, false],
    ['definition', 'Begripsomschrijving Wat wordt onder een begrip verstaan?', false],
    ['factual_finding', 'Kennisbevinding Wat is bekend over een verschijnsel, verband of effect?', false],
  ]);
  await tasks.selectText(page, block(first), first);
  assert(await choice.evaluate(node => node.querySelector("input") === document.activeElement));
  assert(await menu.isHidden());
  await choice.getByRole('radio',{name:question,exact:true}).check();
  assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), 'recommendation');
  assert.deepEqual(requests, []);
  assert.deepEqual(await read(), []);
  await shot('question');

  await block(first).focus();
  await page.keyboard.press('Home');
  await page.keyboard.press('Shift+End');
  await menu.waitFor();
  assert.equal(await page.evaluate(() => getSelection().toString()), first);
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.dataset.add), 'core');
  await page.keyboard.press('Escape');
  await menu.waitFor({state:'hidden'});
  assert(await block(first).evaluate(node => document.activeElement === node));
  await page.keyboard.press('Home');
  await drag(page, block(first), first);
  await menu.waitFor();
  assert(await menu.evaluate(node => {
    const bounds = node.getBoundingClientRect(), pane = document.querySelector('.annotation-document').getBoundingClientRect();
    const last = [...getSelection().getRangeAt(0).getClientRects()].at(-1);
    return bounds.left >= pane.left && bounds.right <= pane.right && bounds.top >= last.bottom && bounds.top <= last.bottom + 16;
  }));
  assert.deepEqual(requests, [], 'Selection alone must not trigger a model request');
  await shot('selection');
  await tasks.choose(page, 'core');
  await ready.waitFor();
  assert.equal(await page.locator('#annotation-simple-type-select').count(), 0);
  assert.deepEqual(requests, [['/annotations/suggest', 'recommendation']]);
  const taskIds = Array.from({length:10}, (_, i) => 'K' + String(i + 1).padStart(2, '0'));
  const answers = taskIds.map(task => page.waitForResponse(response =>
    new URL(response.url()).pathname === '/annotations/application-proposal' && response.request().postDataJSON().task === task));
  await page.locator('#annotation-application-fill:enabled').click();
  const result = await Promise.all(answers.map(async response => (await response).json()));
  assert.deepEqual(result.map(answer => answer.task), taskIds);
  assert.deepEqual(result.flatMap(answer => answer.proposals.map(p => [p.task, p.role, p.quote])), [
    ['K01', 'population', 'patiënten in de thuiszorg'], ['K04', 'condition', condition],
  ]);
  await row('condition').locator('[data-application=decline]').click();
  await row('population').locator('[data-application=accept]').click();
  await ready.waitFor();
  const [initial] = await read();
  const linked = initial.ranges.find(anchor => anchor.role === 'population');
  assert.equal(linked.quote, 'patiënten in de thuiszorg');
  assert(!initial.ranges.some(anchor => anchor.role === 'condition'));

  async function extend(fragment) {
    await block(fragment).focus();
    await page.keyboard.press('Home');
    await page.keyboard.press('Shift+End');
    await menu.waitFor();
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.dataset.add), 'core');
    await page.keyboard.press('Enter');
    await row('core').getByText(fragment, {exact:true}).waitFor();
    await ready.waitFor();
    const entries = await read();
    assert.equal(entries.length, 1);
    const [item] = entries;
    assert.equal(item.annotation_id, initial.annotation_id);
    assert.deepEqual(item.ranges.filter(r => r.role !== 'core'), [linked]);
    const spans = item.ranges.filter(r => r.role === 'core');
    assert.deepEqual(spans.map(r => r.quote), [first, next]);
    for (const span of spans)
      assert.deepEqual([span.block_id, span.start, span.end], [await block(span.quote).getAttribute('data-source-block'), 0, span.quote.length]);
    return item;
  }
  const combined = await extend(next);
  await row('core').locator('.annotation-line').filter({hasText:first}).locator('button.annotation-sign').click();
  await row('core').getByText(first, {exact:true}).waitFor({state:'detached'});
  await ready.waitFor();
  const [reduced] = await read();
  assert.equal(reduced.annotation_id, initial.annotation_id);
  assert.deepEqual(reduced.ranges, combined.ranges.filter(r => r.quote !== first));
  assert.equal(reduced.recommendation_semantics.direction, 'for');
  assert.deepEqual((await extend(first)).ranges, combined.ranges);
  await save(first);
  const [saved] = await read();
  assert.equal(saved.annotation_id, initial.annotation_id);
  assert.deepEqual(saved.ranges, combined.ranges);
  assert.equal(saved.recommendation_semantics.direction, 'for');
  assert.equal(saved.object_type, 'recommendation');
  assert.equal(saved.status, 'ready');
  const derive = ['/annotations/suggest', 'recommendation'];
  assert.deepEqual(requests, [derive, ...taskIds.map(() => ['/annotations/application-proposal', 'recommendation']), derive, derive, derive]);

  if (width === 1440) {
    await delayEarlierAnswer(page);
    await choice.locator('input[value=definition]').click();
    await tasks.addAs(page, block(against), against, 'core');
    await page.waitForFunction(() => window.earlierType === 'definition');
    await choice.locator('input[value=recommendation]').click();
    await page.evaluate(() => window.releaseAnswer());
  } else {
    await choice.locator('input[value=recommendation]').click();
    await tasks.addAs(page, block(against), against, 'core');
  }
  await ready.waitFor();
  assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), 'recommendation');
  await tasks.addAs(page, block(strength), strength, 'strength_label');
  await row('strength_label').getByText(strength, {exact:true}).waitFor();
  await save(against);
  await page.reload();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  const persisted = await read();
  assert.equal(persisted.length, 2);
  const negative = persisted.find(item => item.annotation_id !== saved.annotation_id);
  assert.equal(negative.object_type, 'recommendation');
  assert.equal(negative.recommendation_semantics.direction, 'against');
  assert.equal(negative.recommendation_strength_label.quote, strength);
  assert.deepEqual(negative.ranges.map(r => r.quote), [against]);

  const reopen = async () => {
    await page.waitForURL(url => url.searchParams.get('annotation') === saved.annotation_id);
    await row('core').getByText(next, {exact:true}).waitFor();
    assert.equal(await choice.evaluate(group=>group.querySelector('input:checked')?.value || ''), 'recommendation');
    for (const text of [first, next]) await block(text).locator('mark[data-current][data-role=core]').waitFor();
    assert.deepEqual((await read()).find(item => item.annotation_id === saved.annotation_id), saved);
  };
  await list(first).getByRole('link').click();
  await reopen();
  await page.getByRole('link', {name:'Sluit kaart', exact:true}).click();
  await page.waitForURL(url => !url.searchParams.has('annotation'));
  await block(first).locator('mark[data-annotation]').first().click();
  await reopen();
  await shot('reopened');

  if (width === 1440) {
    // Removing or replacing a population on another question must survive the round trip.
    const asRecommendation = async () => {
      const savedChange = page.waitForResponse(response =>
        response.request().method() === 'POST' && new URL(response.url()).pathname === '/annotations/api' &&
        response.request().postDataJSON().selection.object_type === 'recommendation');
      await choice.locator('input[value=recommendation]').click();
      assert((await savedChange).ok());
      const current = (await read()).find(item => item.annotation_id === saved.annotation_id);
      assert.equal(current.object_type, 'recommendation');
      assert.deepEqual(current.ranges.filter(r => r.role === 'core'), saved.ranges.filter(r => r.role === 'core'));
      return current;
    };
    const span = ({block_id, start, end}) => ({block_id, start, end});
    assert.deepEqual(saved.field_evidence.target_group_span.span, span(linked));
    await choice.locator('input[value=definition]').click();
    await page.locator('#annotation-editor-inputs:enabled').waitFor();
    await page.locator('#annotation-simple-notes').getByText(/Een eerdere koppeling past niet bij deze vraag/).waitFor();
    assert(await page.locator('#annotation-ready').isDisabled());
    const earlier = (await read()).find(item => item.annotation_id === saved.annotation_id);
    assert.equal(earlier.status, 'draft');
    assert.deepEqual(earlier.ranges.find(anchor => anchor.role === 'population'), linked);
    assert(!await row('population').getByText(linked.quote, {exact:true}).count());
    await row('previous').getByRole('button', {name:'Voor wie weghalen: ' + linked.quote, exact:true}).click();
    await row('previous').waitFor({state:'detached'});
    const removed = await asRecommendation();
    assert(!removed.ranges.some(r => r.role === 'population'));
    assert.equal(removed.field_evidence.target_group_span.span, null);
    await ready.waitFor();
    await choice.locator('input[value=factual_finding]').click();
    await ready.waitFor();
    await tasks.selectText(page, block(population), 'patiënten');
    await menu.getByRole('button', {name:'Toepasselijkheid', exact:true}).click();
    await menu.locator('[data-task=K01]').click();
    await ready.waitFor();
    const changed = await asRecommendation();
    const replacement = changed.ranges.find(r => r.role === 'population');
    assert.equal(replacement.quote, 'patiënten');
    assert.deepEqual(changed.field_evidence.target_group_span.span, span(replacement));
    await ready.waitFor();
  }
  // Keep the original source for comparison. Link evidence by hand on a new card.
  const other = await upload(page, 'Argumenten ' + width, 'Onderbouwing ' + width, [first, ...evidence.map(([, , text]) => text)]);
  await choice.locator('input[value=recommendation]').click();
  await tasks.addAs(page, block(first), first, 'core');
  await ready.waitFor();
  for (const [code, label, text, relation] of evidence) {
    await tasks.addAs(page, block(text), text, 'evidence');
    assert.deepEqual(await menu.locator('[data-task]:visible').allInnerTexts(), evidence.map(([, name]) => name));
    await menu.locator('[data-task=' + code + ']').click();
    await row('evidence').getByText(text, {exact:true}).waitFor();
    await ready.waitFor();
    const [entry] = await read(other);
    const anchor = entry.ranges.find(r => r.quote === text);
    assert.deepEqual([anchor.role, anchor.tasks, anchor.evidence_function], ['evidence', [code], relation]);
    await row('evidence').getByRole('button', {name:label + ' weghalen: ' + text, exact:true}).click();
    await ready.waitFor();
  }
  assert.deepEqual(requests.filter(([,kind]) => kind !== 'recommendation'),
    width === 1440 ? ['definition', 'definition', 'factual_finding'].map(kind => ['/annotations/suggest', kind]) : []);
  assert.deepEqual(errors, []);
}

const widths = process.argv[2] ? [Number(process.argv[2])] : [1440, 390];
withBrowserEvidence(chromium, {base, output, label:'recommendation-' + widths[0],
  launchOptions:{executablePath:process.env.METIS_BROWSER_EXECUTABLE, headless:true}}, async ({newContext}) => {
  for (const width of widths) {
    const context = await newContext({viewport:{width, height:width === 390 ? 844 : 1000}}, true);
    const page = await context.newPage();
    try { await check(page, width); }
    catch (error) { await tasks.describeCard(page); throw error; }
  }
}).catch(error => { console.error(error); process.exit(1); });
