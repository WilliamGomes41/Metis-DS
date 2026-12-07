const {chromium} = require(process.env.METIS_PLAYWRIGHT_MODULE);
const fs = require('fs');
(async () => {
  const browser = await chromium.launch({headless:true, executablePath:process.env.METIS_BROWSER_EXECUTABLE});
  const page = await browser.newPage({viewport:{width:1440,height:1000}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const base = process.env.METIS_BROWSER_BASE;
  const output = process.env.METIS_BROWSER_OUTPUT;
  const manifest = await (await page.request.get(base+'/browser-manifest')).json();
  await page.goto(base+'/login');
  await page.locator('[name=username]').fill('author');
  await page.locator('[name=password]').fill('fixture-only');
  await Promise.all([page.waitForURL(base+'/'), page.locator('button[type=submit]').click()]);
  await page.goto(base+'/source-selection');
  const expected = ['Mijn werk','Inleveren','Vorming','Review','Publicatie','Documenten'];
  const titles = await page.locator('nav.rooms a').allTextContents();
  if (JSON.stringify(titles.slice(0,expected.length))!==JSON.stringify(expected)) throw Error('workflow order '+JSON.stringify(titles));
  await page.screenshot({path:output+'/vorming.png',fullPage:true});
  await page.goto(base+'/ingest');
  await page.locator('[name=file]').setInputFiles({name:'fixture.html',mimeType:'text/html',
    buffer:Buffer.from('<html><body><p>Gebruik geen zalf.</p></body></html>')});
  await page.locator('[name=title]').fill('Source browser proof');
  await page.locator('[name=version]').fill('1');
  await page.locator('[name=date]').fill('2026-10-09');
  await page.locator('[name=family]').fill('fixture');
  await page.locator('[name=review_option][value=one_other]').check();
  await page.locator('[name=review_reviewers]').selectOption(manifest.reviewer);
  await Promise.all([page.waitForURL('**/annotations?**'), page.locator('#ingest-submit').click()]);
  const prose = new URL(page.url()).searchParams.get('document');
  const revision = await page.locator('form[action="/annotations/source"] [name=expected_revision]').inputValue();
  await page.getByRole('button',{name:'Bron openen voor annotatie',exact:true}).waitFor();
  if (await page.locator('form[action="/source-selection/start"]').count()) throw Error('receipt offers AI start');
  await page.screenshot({path:output+'/received.png',fullPage:true});
  await page.goto(base+'/source-selection?selected_document='+prose);
  const manualCard = page.locator(`[data-source-document="${prose}"]`);
  if (await manualCard.getByRole('link',{name:'Bekijk bewijs en downloads',exact:true}).count()) {
    throw Error('manual card still shows the diagnosis entry');
  }
  const cardDocument = await manualCard.locator('form[action="/annotations/source"] [name=document]').inputValue();
  await page.goto(base+'/');
  const personalLink = page.locator('[data-my-work-actions] a[href="/annotations?document='+encodeURIComponent(prose)+'"]');
  if (!await personalLink.isVisible()) await page.getByRole('button', {name: /^Zie meer/}).click();
  await personalLink.click();
  const personalDocument = await page.locator('form[action="/annotations/source"] [name=document]').inputValue();
  if (personalDocument !== cardDocument || cardDocument !== prose) throw Error('Vorming en Mijn werk openen een andere bron');
  await page.goto(base+'/inzicht/document?document='+encodeURIComponent(prose));
  await page.getByRole('heading',{name:'Bewijs en downloads',exact:true}).waitFor();
  const diagnosisURL = new URL(page.url());
  if (diagnosisURL.pathname!=='/tree' || diagnosisURL.searchParams.get('document')!==prose)
    throw Error('diagnosis lost selected source '+page.url());
  await page.getByText('Er is geen verwerkingspoging vastgelegd.', {exact: true}).waitFor();
  await page.getByRole('link',{name:'Blokkaderapport',exact:true}).click();
  await page.getByRole('heading',{name:'Blokkade en bewijs',exact:true}).waitFor();
  // Use the browser's authenticated fetch: its localhost Secure-cookie handling
  // differs from Playwright's standalone APIRequestContext over plain HTTP.
  const diagnostic = await page.evaluate(async sid => {
    const response = await fetch('/inzicht/document/blokkade?document='+encodeURIComponent(sid)+'&download=1');
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
      throw Error('diagnostic download did not return authenticated JSON: '+response.status+' '+new URL(response.url).pathname);
    }
    return response.json();
  }, prose);
  if (diagnostic.schema!=='blockage-report-v1' || diagnostic.context.snapshot_id!==prose || diagnostic.attempts.length!==0) throw Error('diagnostic changed or lost the received document');
  if (diagnostic.follow_up.some(a=>a.observed_conditions_met!==null || a.execution_authorized)) throw Error('unchecked diagnostic authorized work');
  await page.setViewportSize({width:390,height:844});
  await page.locator('details').last().evaluate(e=>{e.open=true;});
  if (await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth)) throw Error('blockage mobile overflow');
  await page.setViewportSize({width:1440,height:1000});
  await page.goto(base+'/source-selection?document='+prose);
  await page.reload();
  await manualCard.getByRole('button',{name:'Annoteren',exact:true}).waitFor();
  const refused = await page.evaluate(async ({sid,revision}) => (await fetch('/source-selection/start',{
    method:'POST',body:new URLSearchParams({document:sid,expected_revision:revision,command_id:'retired-start'})
  })).status,{sid:prose,revision});
  if (refused!==404) throw Error('guideline start returned '+refused);
  const sid = manifest.tree;
  await page.goto(base+'/source-selection?document='+sid);
  // #1191: a new decision tree opens annotation only; no AI start is offered on the card.
  const treeCard = page.locator(`[data-source-document="${sid}"]`);
  await treeCard.getByRole('button',{name:'Annoteren',exact:true}).waitFor();
  if (await page.getByRole('button',{name:'Starten',exact:true}).count()) throw Error('new decision tree still offers AI start');
  // Annoteren prepares the source in the background; its progress card is checked below.
  const treeRevision = await treeCard.locator('form[action="/annotations/source"] [name=expected_revision]').inputValue();
  const started = await page.evaluate(async ({sid,revision}) => (await fetch('/annotations/source',{
    method:'POST',body:new URLSearchParams({document:sid,expected_revision:revision,command_id:'prepare-tree'}),redirect:'manual'
  })).type,{sid,revision:treeRevision});
  if (started!=='opaqueredirect') throw Error('source preparation did not redirect: '+started);
  await page.goto(base+'/source-selection?document='+sid);
  const runningCard = page.locator(`[data-source-document="${sid}"][data-source-attempt]`);
  await runningCard.locator('[data-source-progress]').getByText(/Fase:|Wacht op een uitvoeringsplek/).waitFor({timeout:10000});
  const isProgress = response => new URL(response.url()).pathname === '/source-selection/progress' && response.ok();
  const pause = page.getByRole('button',{name:'Updates pauzeren',exact:true});
  await pause.click();
  await page.getByRole('button',{name:'Updates hervatten',exact:true}).waitFor();
  const loseConnection = route => route.abort();
  await page.route('**/source-selection/progress?**', loseConnection);
  await page.getByRole('link',{name:'Ververs status',exact:true}).click();
  await page.getByText('Bijwerken niet gelukt. Laatst gelezen om', {exact:false}).waitFor();
  await page.unroute('**/source-selection/progress?**', loseConnection);
  const result = page.waitForResponse(isProgress);
  await page.getByRole('link',{name:'Ververs status',exact:true}).click();
  const running = await (await result).json();
  if (running.rows.length !== 1 || running.rows[0].snapshot !== sid || !running.rows[0].running || running.rows[0].detail) {
    throw Error('The periodic read lost its active document or loaded a pending detail');
  }
  await page.getByRole('button',{name:'Updates hervatten',exact:true}).click();
  await page.setViewportSize({width:390,height:844});
  const picker = page.locator('#source-document');
  await picker.focus();
  if (await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth)) throw Error('progress mobile overflow');
  const before = await page.evaluate(()=>({timeOrigin:performance.timeOrigin, scroll:window.scrollY}));
  await page.screenshot({path:output+'/progress.png',fullPage:true});
  const finished = page.waitForResponse(async response => isProgress(response)
    && !(await response.json()).rows.some(row => row.running), {timeout:15000});
  if (!(await page.request.post(base+'/browser-release-tree')).ok()) throw Error('Could not release processing');
  await finished;
  for (let i = 0; i < 50 && (await (await page.request.get(base+'/browser-tree-state')).json()).state !== 'succeeded'; i++) {
    await page.waitForTimeout(100);
  }
  const after = await page.evaluate(()=>({timeOrigin:performance.timeOrigin, scroll:window.scrollY, focus:document.activeElement.id}));
  if (before.timeOrigin!==after.timeOrigin || before.scroll!==after.scroll || after.focus!=='source-document') {
    throw Error('Progress interrupted the selected document or picker '+JSON.stringify({before,after}));
  }
  await page.setViewportSize({width:1440,height:1000});
  await page.screenshot({path:output+'/formed.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.reload();
  if (await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth)) throw Error('mobile overflow');
  await page.screenshot({path:output+'/mobile.png',fullPage:true});
  if (!(await page.request.post(base+'/browser-annotate-tree')).ok()) throw Error('Could not annotate the tree');
  await page.goto(base+'/review?document='+sid);
  await page.waitForURL(url => url.pathname === '/review' || url.pathname === '/review/trajectory');
  const reviewURL = new URL(page.url());
  if (reviewURL.searchParams.get('document')!==sid) throw Error('review lost selected source '+page.url());
  console.log('BROWSER_REVIEW_URL='+page.url());
  if (reviewURL.pathname !== '/review/trajectory') throw Error('unassigned uploader bypassed review assignment');
  await page.getByRole('button',{name:/^Menu/}).click();
  await page.getByRole('button',{name:'Uitloggen',exact:true}).click();
  await page.goto(base+'/login');
  await page.locator('[name=username]').fill('reviewer');
  await page.locator('[name=password]').fill('fixture-only');
  await Promise.all([page.waitForURL(base+'/'), page.locator('button[type=submit]').click()]);
  await page.goto(base+'/review?document='+sid);
  await page.waitForURL(url => (url.pathname === '/review' || url.pathname === '/review/decision-graph') && url.searchParams.get('document')===sid);
  await page.getByRole('heading',{name:'Review',exact:true}).waitFor();
  await page.screenshot({path:output+'/review.png',fullPage:true});
  await page.goto(base+'/inzicht/document?document='+encodeURIComponent(sid));
  await page.getByRole('heading',{name:'Bewijs en downloads',exact:true}).waitFor();
  const attemptSearch = page.locator('#bewijs details').filter({hasText: 'Zoeken op verzoek-ID'}).first();
  await attemptSearch.locator('summary').focus();
  await page.keyboard.press('Enter');
  if (!await attemptSearch.evaluate(node=>node.open)) throw Error('attempt search disclosure did not open');
  await page.keyboard.press('Enter');
  if (await attemptSearch.evaluate(node=>node.open)) throw Error('attempt search disclosure did not close');
  fs.mkdirSync(output+'/diagnosis',{recursive:true});
  for (const width of [320,390,1280]) {
    await page.setViewportSize({width,height:1000});
    const layout=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth}));
    if (layout.scrollWidth>layout.width) throw Error('evidence layout failed: '+JSON.stringify(layout));
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.screenshot({path:output+'/diagnosis/'+width+'.png',fullPage:true});
  }
  if (errors.length) throw Error('script errors '+JSON.stringify(errors));
  fs.writeFileSync(output+'/browser-result.json',JSON.stringify({layout:titles,selected:sid,
    receiptDidNotStart:true,explicitStart:true,reviewOpened:true,unassignedUploaderDirectedToTrajectory:true,namedReviewerEnteredReview:true,
    blockageOpenedBeforeProcessing:true,blockageDownloadReadOnly:true,blockageMobileOverflow:false,mobileOverflow:false,
    progressFocusPreserved:true,progressManualWhilePaused:true,
    diagnosisViewports:[320,390,1280],diagnosisKeyboardDisclosure:true,pageErrors:errors},null,2));
  await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
