const tasks=require('./browser_annotation_tasks.cjs');
const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');
(async () => {
  const base = process.env.METIS_BROWSER_BASE, output = process.env.METIS_BROWSER_OUTPUT;
  fs.mkdirSync(output, {recursive:true});
  const m = await (await fetch(base+'/browser-manifest')).json();
  const browser = await chromium.launch({executablePath:process.env.METIS_BROWSER_EXECUTABLE, headless:true});
  const context = await browser.newContext({viewport:{width:1440,height:1000}});
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base+'/login');
  await page.locator('[name=username]').fill(m.username);
  await page.locator('[name=password]').fill(m.password);
  await Promise.all([page.waitForURL(u => u.pathname!='/login'), page.locator('button[type=submit]').click()]);
  const originalReview={document:m.document,object:m.object,q:'zorg',page:'2',queue_page:'2'};
  await page.goto(base+'/review?'+new URLSearchParams(originalReview));
  assert.equal(await page.locator('[data-ko-assessment-form]').count(),0,'The exact saved judgment must not be asked again');
  await page.screenshot({path:output+'/review-before-desktop.png',fullPage:true});
  // #1064: one entry from the review card into the same card the worker used.
  assert.equal(await page.getByRole('link',{name:/Bronselectie corrigeren|Andere plek kiezen|Oorspronkelijke annotatie/}).count(),0);
  await page.getByRole('link', {name:'Aanpassen in de kaart', exact:true}).click();
  assert.equal(new URL(page.url()).searchParams.get('annotation'),m.annotation);
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
  await page.waitForURL(url=>url.pathname==='/review');
  for(const [key,value] of Object.entries(originalReview)) assert.equal(new URL(page.url()).searchParams.get(key),value);
  await page.getByRole('link',{name:'Aanpassen in de kaart',exact:true}).click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  const question=page.locator('#annotation-question');
  const previousKind=question.locator('input[value=explanation]');
  assert.equal(await question.evaluate(group=>group.querySelector('input:checked')?.value || ''),'explanation');
  assert.equal(await previousKind.locator('..').textContent(),'Bestaande kaart · Toelichting');
  assert(await previousKind.isDisabled());
  assert.equal(await page.locator('#annotation-simple-type-select').count(),0);
  const row = key => page.locator('#annotation-simple-rows dd[data-row='+key+']');
  const workplaceRoute=page.locator('.annotation-workspace-intro nav.ko-route');
  await row('core').getByText('De kwetsbare huid verklaart de pijn.',{exact:true}).waitFor();
  assert.equal(await workplaceRoute.getAttribute('data-route'),'review');
  // An unchanged object has no separate save or rebuild action.
  assert.equal(await page.locator('#annotation-current-object').isVisible(),false);
  assert.equal(await page.locator('#annotation-rebuild').count(),0);
  assert.deepEqual(await page.locator('.annotation-task-actions button:visible').allInnerTexts(),[]);
  await page.screenshot({path:output+'/annotation-original-desktop.png',fullPage:true});
  const save = page.getByRole('button', {name:'Aanpassing opslaan',exact:true});
  const finish = page.getByRole('button', {name:'Ga door met bouwen',exact:true});
  async function saveInDocumentCheck() {
    await save.click();
    await page.waitForFunction(() => document.activeElement.id==='annotation-document-check-title');
    await finish.waitFor();
    assert.equal(await finish.count(), 1);
    assert.equal(await page.locator('.annotation-workspace-intro .ko-route').getAttribute('data-route'),'check');
    await page.locator('#annotation-saved-list summary').first().waitFor();
    await page.locator('#annotation-saved-list').getByText('Aanpassing opgeslagen', {exact:true}).waitFor();
    assert.equal(await page.getByRole('link',{name:/Opbouw bekijken|Opgeslagen bouwopdracht bekijken/}).count(),0);
  }
  async function startBuild() {
    await Promise.all([page.waitForURL(u => u.pathname==='/annotations/build'), finish.click()]);
    return new URL(page.url()).searchParams.get('attempt');
  }
  await page.setViewportSize({width:390,height:844});
  // The reviewer turns the context sentence into evidence: '−' on Aanvullende context, then Onderbouwing in the menu.
  const moved='De beoordeling betreft volwassenen.';
  const correction=page.waitForResponse(response=>{
    const request=response.request();
    return request.method()==='POST' && new URL(response.url()).pathname==='/annotations/api' &&
      request.postDataJSON().annotation_id===m.annotation;
  });
  await row('context').locator('.annotation-line').filter({hasText:moved}).locator('button.annotation-sign').click();
  assert.equal((await correction).status(),200);
  await page.locator('#annotation-status').getByText('Aanpassing opgeslagen.',{exact:true}).waitFor();
  assert.equal(await workplaceRoute.getAttribute('data-route'),'annotate');
  await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:'De beoordeling'}),moved,'evidence');
  await row('evidence').getByText(moved,{exact:true}).waitFor();
  // Editing existing relationships preserves the historical kind on this card alone.
  await saveInDocumentCheck();
  await page.locator('#annotation-saved-list a').first().click();
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  await page.getByRole('link',{name:'Sluit kaart',exact:true}).click();
  await page.waitForURL(url=>url.searchParams.get('overview')==='true' && !url.searchParams.has('annotation'));
  await finish.waitFor();
  // Documentcontrole keeps the empty editor hidden until the next selection.
  await page.locator('#annotation-editor-inputs:enabled').waitFor({state:'attached'});
  assert.equal(await question.evaluate(group=>group.querySelector('input:checked')?.value || ''),'');
  assert.equal(await previousKind.count(),0);
  await page.screenshot({path:output+'/annotation-pending-mobile.png',fullPage:true});
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  const stoppedAttempt = await startBuild();
  assert.ok(stoppedAttempt);
  await page.locator('[data-build-state=failed]').waitFor();
  await page.locator('[data-build-step="2"][data-step-state="stopped"]').waitFor();
  const recover = page.getByRole('link',{name:'Open dezelfde kaart in Vorming',exact:true});
  const recoveryHref = await recover.getAttribute('href');
  assert.equal(new URL(recoveryHref,base).searchParams.get('annotation'),m.annotation);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  await page.screenshot({path:output+'/correction-recovery-mobile.png',fullPage:true});
  await page.setViewportSize({width:1440,height:1000});
  await page.screenshot({path:output+'/correction-recovery-desktop.png',fullPage:true});
  await page.goto(base+'/review?'+new URLSearchParams(originalReview));
  const blocked = page.locator('[data-ko-build-recovery]');
  assert.match(await blocked.innerText(),/Wijs de noodzakelijke betekenisvelden/);
  assert.equal(await page.locator('[data-ko-assessment-form]').getAttribute('data-can-approve'),'false');
  assert.equal(await page.getByRole('button',{name:'Goedkeuren en opslaan',exact:true}).isDisabled(),true);
  const blockedLink = await page.getByRole('link',{name:'Aanpassen in de kaart',exact:true}).getAttribute('href');
  assert.equal(new URL(blockedLink,base).searchParams.get('recovery'),stoppedAttempt);
  await page.goto(base+'/');
  const work = page.getByRole('link',{name:/Open dezelfde kaart in Vorming/});
  assert.equal(await work.getAttribute('href'),recoveryHref);
  await work.click();
  assert.equal(new URL(page.url()).searchParams.get('annotation'),m.annotation);
  await page.locator('#annotation-controls [data-build-recovery]').waitFor();
  // The server renders the recovery notice before the editor handles the overview link.
  await page.locator('#annotation-editor-inputs:enabled').waitFor();
  assert.equal(await page.locator('#annotation-discard-card').isVisible(),false);
  await page.getByRole('link',{name:'Open selectieoverzicht',exact:true}).click();
  await require('./browser_finish_route.cjs').checkSourcePanel(page);
  const mobileAttempt = await startBuild();
  assert.ok(mobileAttempt && mobileAttempt !== stoppedAttempt);
  await page.locator('[data-build-state=succeeded]').waitFor();
  const reviewAgain = page.getByRole('link',{name:'Open dezelfde kaart in Review',exact:true});
  assert.equal(new URL(await reviewAgain.getAttribute('href'),base).searchParams.get('object'),m.object);
  await reviewAgain.click();
  await page.setViewportSize({width:1440,height:1000});
  await page.waitForSelector('[data-full-knowledge-passage]');
  const current = await page.locator('[data-full-knowledge-passage]').getAttribute('data-reviewed-version');
  assert.notEqual(current,m.version);
  assert.equal(await page.locator('[data-full-knowledge-passage]').innerText(),'De kwetsbare huid verklaart de pijn.');
  assert.match(await page.locator('.ko-type').innerText(),/^Toelichting/,'the existing kind survives the correction');
  assert.match(await page.locator('body').innerText(),/Onderzoek beschrijft dit verband/);
  assert.match(await page.locator('body').innerText(),/De beoordeling betreft volwassenen/);
  assert.match(await page.locator('.ko-progress').innerText(),new RegExp(current.replaceAll('.','\\.')));
  assert.match(await page.locator('.ko-progress').innerText(),new RegExp('opnieuw gebouwd na correctie van versie '+m.version.replaceAll('.','\\.')));
  assert.equal(await page.locator('[name=evidence_not_applicable]').count(),0,'Literal linked evidence must not require an NVT workaround');
  assert.equal(await page.locator('nav.ko-route [aria-current=step]').innerText(),'Review');
  assert.match(await page.locator('nav.ko-route .ko-route-next').innerText(),/^Hierna: na goedkeuren /);
  await page.screenshot({path:output+'/review-corrected-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:output+'/review-corrected-mobile.png',fullPage:true});
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  for (const question of ['applicable','complete','placed_correctly'])
    await page.locator(`[name=${question}][value=yes]`).check();
  const dashboard = await browser.newPage({viewport:{width:1440,height:900}});
  dashboard.on('pageerror', error => errors.push(error.message));
  await dashboard.goto(base+'/login');
  await dashboard.locator('[name=username]').fill(m.username);
  await dashboard.locator('[name=password]').fill(m.password);
  await Promise.all([dashboard.waitForURL(base+'/'), dashboard.locator('button[type=submit]').click()]);
  const reviewMetric = dashboard.locator('[data-my-work-metric=review]');
  const total = Number(await reviewMetric.locator('[data-my-work-count]').textContent());
  assert.ok(total > 0);
  assert.equal(await reviewMetric.getAttribute('href'), '/review');
  const attention = dashboard.getByRole('region',{name:'Vraagt jouw aandacht'});
  const task = attention.locator('a').filter({hasText:'Menselijke opbouw'});
  await task.waitFor();
  await dashboard.screenshot({path:output+'/mijn-werk-review-desktop.png',fullPage:true});
  await dashboard.setViewportSize({width:390,height:844});
  assert.ok(await dashboard.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  await dashboard.screenshot({path:output+'/mijn-werk-review-mobile.png',fullPage:true});
  await dashboard.clock.install();
  await Promise.all([page.waitForNavigation({waitUntil:'domcontentloaded'}),
    page.locator('[name=review_action][value=approve]').click()]);
  await dashboard.bringToFront();
  await dashboard.clock.fastForward(15000);
  await dashboard.waitForFunction(value =>
    document.querySelector('[data-my-work-metric=review] [data-my-work-count]').textContent === value, String(total-1));
  await task.waitFor({state:'detached'});
  await dashboard.close();
  assert.equal(await page.locator('[data-review-receipt]').count(),1);
  assert.equal(await page.locator('[data-ko-assessment-form]').count(),0);
  await page.goto(base+'/review?'+new URLSearchParams({document:m.document,object:m.object}));
  assert.equal(await page.locator('[data-ko-assessment-form]').count(),0);
  const desktopPrevious = await page.locator('[data-full-knowledge-passage]').getAttribute('data-reviewed-version');

  await page.setViewportSize({width:1440,height:1000});
  await page.getByRole('link', {name:'Aanpassen in de kaart', exact:true}).click();
  assert.equal(new URL(page.url()).searchParams.get('annotation'),m.annotation);
  await page.locator('#annotation-question:enabled').waitFor();
  assert.equal(await question.evaluate(group=>group.querySelector('input:checked')?.value || ''),'explanation');
  assert(await previousKind.isDisabled());
  await row('evidence').locator('.annotation-line').filter({hasText:moved}).locator('button.annotation-sign').click();
  await tasks.addAs(page,page.locator('[data-source-block]').filter({hasText:'De beoordeling'}),moved,'context');
  await row('context').getByText(moved,{exact:true}).waitFor();
  await saveInDocumentCheck();
  const desktopAttempt = await startBuild();
  assert.ok(desktopAttempt && desktopAttempt!==mobileAttempt);
  await page.locator('[data-build-state=succeeded]').waitFor();
  await page.goto(base+'/review?'+new URLSearchParams({document:m.document,object:m.object}));
  assert.notEqual(await page.locator('[data-full-knowledge-passage]').getAttribute('data-reviewed-version'),desktopPrevious);
  assert.match(await page.locator('.ko-progress').innerText(),new RegExp('opnieuw gebouwd na correctie van versie '+desktopPrevious.replaceAll('.','\\.')));

  const recommendation = await browser.newPage({viewport:{width:1440,height:1000}});
  recommendation.on('pageerror', error => errors.push(error.message));
  await recommendation.goto(base+'/login');
  await recommendation.locator('[name=username]').fill('richting');
  await recommendation.locator('[name=password]').fill('human-semantics-secret');
  await Promise.all([recommendation.waitForURL(u => u.pathname!='/login'),
    recommendation.locator('button[type=submit]').click()]);
  await recommendation.goto(base+'/review?'+new URLSearchParams({
    document:m.recommendation_document,object:m.recommendation_object}));
  const semantics=recommendation.locator('[data-ko-semantics-choice]');
  const action=semantics.getByRole('combobox',{name:'Keuze'});
  await semantics.getByText('Voorstel van Metis: Afraden · Zwak',{exact:true}).waitFor();
  assert.equal(await action.inputValue(),'skip');
  assert.equal(await semantics.getByRole('combobox',{name:'Richting',exact:true}).isVisible(),false);
  await semantics.scrollIntoViewIfNeeded();
  await recommendation.screenshot({path:output+'/review-recommendation-desktop.png'});
  await recommendation.setViewportSize({width:390,height:844});
  await action.focus();await recommendation.keyboard.press('End');
  assert.equal(await action.inputValue(),'decline');
  assert.equal(await semantics.getByRole('combobox',{name:'Richting',exact:true}).inputValue(),'');
  await semantics.scrollIntoViewIfNeeded();
  await recommendation.screenshot({path:output+'/review-recommendation-mobile.png'});
  assert.ok(await recommendation.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await action.selectOption('skip');
  await recommendation.locator('[name=evidence_not_applicable]').check();
  for(const question of ['applicable','complete','placed_correctly'])
    await recommendation.locator(`[name=${question}][value=yes]`).check();
  await Promise.all([recommendation.waitForNavigation({waitUntil:'domcontentloaded'}),
    recommendation.locator('[name=review_action][value=approve]').click()]);
  assert.equal(await recommendation.locator('[data-review-receipt]').count(),1);
  assert.deepEqual(errors,[]);
  fs.writeFileSync(output+'/human-review-result.json',JSON.stringify({annotation:m.annotation,object:m.object,previous:m.version,current,screenshots:10}));
  await browser.close();
})().catch(error => {console.error(error);process.exit(1);});
