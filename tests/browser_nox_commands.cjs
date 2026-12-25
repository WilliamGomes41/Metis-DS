const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base + path)).json();

async function exercise(name, page, owl, panel) {
  const {document:sid, ids} = await read('/browser-commands');
  page.setDefaultTimeout(20000);
  const url = base + '/annotations?document=' + sid;
  const checked = page.waitForResponse(r => r.url().includes('/annotations/check?'));
  await page.goto(url + '&annotation=' + ids.Controleer);
  assert.ok((await checked).ok());
  const rows = page.locator('#annotation-saved-list li[data-annotation-id]');
  await rows.nth(3).waitFor({state:'attached'});
  const notes = page.locator('#annotation-simple-notes li');
  await notes.first().waitFor({state:'attached'});
  const shot = width => page.screenshot({path:output + '/' + name + '-' + width + '.png'});
  const open = async () => {
    await owl.click();
    await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
  };
  await page.setViewportSize({width:1440,height:940});
  await open();
  const input = panel.locator('#nox-command');
  await input.waitFor();
  const status = panel.locator('.care-section:has(#nox-command) [role=status]');
  const requests = [];
  const opened = new URL(page.url()).searchParams.get('annotation');
  assert.equal(opened,ids.Controleer);
  const before = await read('/browser-domain-state');
  assert.equal((await read('/browser-commands')).modelCalls,0);
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (request.method() !== 'GET' || /search|suggest|check$/.test(path)) requests.push([path, request]);
  });
  const ask = async text => {
    await input.click();
    await input.fill(text);
    await input.press('Enter');
  };
  const wait = async pattern => {
    try { await status.filter({hasText:pattern}).waitFor({timeout:10000}); }
    catch (error) { console.error(await status.innerText(), requests.map(([path])=>path)); throw error; }
  };
  const current = page.locator('#annotation-saved-list [data-nox-current]');
  const notesText = await notes.allTextContents();
  assert.ok(notesText.length);
  const fragments = page.locator('[data-source-block] mark[data-current]');
  const quotes = ['Controleer de huid.', 'Alleen bij klachten.'];
  const command = 'Selecteer het volgende kennisobject';
  const findings = async () => {
    await ask('Wat ontbreekt?');
    await wait(/2 fragmenten/);
    assert.deepEqual(await status.locator('li').allTextContents(), notesText);
  };
  if (name === 'context') {
    const spans = () => page.evaluate(() => {
      let ranges;
      document.querySelector('[data-care-companion]').dispatchEvent(new CustomEvent('nox:editor',{
        detail:adapter=>{ranges=adapter.observe().spans;}
      }));
      return ranges;
    });
    const expected = await fragments.evaluateAll(marks => marks.map(mark => [
      mark.closest('[data-source-block]').dataset.sourceBlock, 0, Array.from(mark.textContent).length
    ]));
    assert.deepEqual(await fragments.allTextContents(), quotes);
    assert.deepEqual(await spans(),expected);
    await findings();
    assert.deepEqual(await spans(),expected);
    assert.deepEqual(await fragments.allTextContents(), quotes);
    assert.deepEqual(await notes.allTextContents(), notesText);
    assert.equal(requests.length, 2);
    const payload = requests[1][1].postDataJSON().command;
    assert.equal(payload.annotation_id, ids.Controleer);
    assert.ok(payload.selection_id && payload.revision === 1);
    assert.ok(quotes.every(q => !JSON.stringify(payload).includes(q)));
    await shot(1440);
    await page.setViewportSize({width:390,height:844});
    await findings();
    await shot(390);
    assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
  }
  if (name === 'navigate') {
    const row = key => rows.locator('a#saved-' + ids[key]);
    const mark = async key => {
      await ask(command);
      await wait(/Gemarkeerd/);
      assert.equal(await current.count(), 1);
      assert.equal(await current.getAttribute('data-annotation-id'), ids[key]);
      assert.match(await status.innerText(), /versie 1/);
    };
    assert.deepEqual(await rows.evaluateAll(nodes => nodes.map(n => n.dataset.annotationId)),
      [ids.Controleer,ids.Geef,ids.Bespreek,ids.Maak]);
    // The editor authorizes at document level. Simulate a disabled item within
    // this authorized list, as well as an injected row unknown to the editor.
    await row('Geef').evaluate(link => {
      link.setAttribute('aria-disabled','true');
      const fake = link.closest('li').cloneNode(true);
      fake.dataset.annotationId='private';
      fake.querySelector('a').removeAttribute('aria-disabled');
      link.closest('li').before(fake);
    });
    await mark('Bespreek');
    assert.doesNotMatch(await status.innerText(), /Geef|private/);
    await mark('Maak');
    await ask(command);
    await wait(/laatste kennisobject/);
    assert.equal(await current.getAttribute('data-annotation-id'),ids.Maak);
    await page.locator('[data-annotation-id=private]').evaluate(n=>n.remove());
    await row('Geef').evaluate(link=>link.removeAttribute('aria-disabled'));
    const sort = value => page.locator('[data-view='+value+']').click();
    await sort('type');
    await mark('Bespreek');
    const filter = value => page.locator('#annotation-filters [data-status='+value+']').click();
    await filter('draft');
    await mark('Maak');
    await filter('ready');
    await ask(command);
    await wait(/Bedoel je een bestaand kennisobject/);
    assert.equal(await current.count(),0);
    await filter('all');
    await sort('source');
    await mark('Geef');
    assert.deepEqual(await fragments.allTextContents(), quotes);
    assert.deepEqual(await notes.allTextContents(), notesText);
    assert.equal(new URL(page.url()).searchParams.get('annotation'), ids.Controleer);
    await panel.getByText('Bekijk markering').click();
    assert.equal(await current.getAttribute('data-annotation-id'), ids.Geef);
    assert.ok(await row('Geef').evaluate(n=>n===document.activeElement));
    await shot(1440);
    await open();
  }
  if (name === 'stale') {
    await input.fill(command);
    await page.evaluate(()=>history.pushState(null,'','?document=other'));
    await input.press('Enter');
    await wait(/gewijzigd/);
    assert.equal(requests.length,0);
    await page.evaluate(href=>history.replaceState(null,'',href),url+'&annotation='+ids.Controleer);
    // Pause a real authorized answer while the worker points elsewhere.
    let release;
    const delayed = new Promise(resolve=>{release=resolve;});
    await page.route('**/raad/opdrachten',async route=>{
      const response=await route.fetch();
      await delayed;
      await route.fulfill({response});
    });
    const pending=page.waitForRequest('**/raad/opdrachten');
    await ask(command);
    await pending;
    await page.locator('[data-source-block]').last().evaluate(n=>{
      n.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}));
      getSelection().selectAllChildren(n);
    });
    release();
    await wait(/gewijzigd/);
    assert.equal(await current.count(),0);
    await ask('Selecteer een kennisobject');
    await wait(/Bedoel je/);
    assert.equal(requests.length,2);
    await page.unroute('**/raad/opdrachten');
    // Isolate the same-document reset from the pagehide and close handlers.
    await ask(command);
    await wait(/Gemarkeerd/);
    assert.equal(await current.count(),1);
    await input.fill('Wat ontbreekt?');
    await page.locator('[data-care-companion]').evaluate(root=>root.dispatchEvent(new Event('nox:card-change')));
    assert.equal(await current.count(),0);
    assert.equal(await input.inputValue(),'');
    assert.equal(await status.innerText(),'');
    // Keep an authorized read in flight until the next real card has loaded.
    let resume, ready;
    const hold=new Promise(resolve=>{resume=resolve;});
    const received=new Promise(resolve=>{ready=resolve;});
    await page.route('**/raad/opdrachten',async route=>{
      const response=await route.fetch();
      assert.equal(response.status(),200);
      ready();
      await hold;
      await route.fulfill({response});
    });
    await ask(command);
    await received;
    const nextCard=page.waitForResponse(r=>r.url().includes('/annotations/check?') && r.url().includes(ids.Maak));
    assert.ok(await panel.isVisible());
    await rows.locator('a#saved-'+ids.Maak).press('Enter');
    assert.ok((await nextCard).ok());
    resume();
    await input.waitFor();
    assert.equal(new URL(page.url()).searchParams.get('annotation'), ids.Maak);
    assert.equal(await status.innerText(),'');
    assert.equal(await current.count(),0);
    assert.deepEqual(await fragments.allTextContents(),['Maak een afspraak.']);
    assert.equal(requests.filter(([path])=>path==='/annotations/check').length,1);
  }
  if (name === 'deny') {
    assert.equal(await page.locator('[data-source-block]').filter({hasText:command}).count(),1);
    await ask('Publiceer de kaart');
    await wait(/herken ik niet/);
    assert.equal(requests.length,0);
    await page.route('**/raad/opdrachten',route=>{
      const data=route.request().postDataJSON();
      data.command.tab_id='11111111-1111-4111-8111-111111111111';
      return route.continue({postData:JSON.stringify(data)});
    });
    const blocked=page.waitForResponse('**/raad/opdrachten');
    await ask(command);
    assert.equal((await blocked).status(),403);
    await wait(/niet beschikbaar/);
    assert.equal(await current.count(),0);
    const original=requests[0][1].postDataJSON();
    const headers={'X-Nox':'annotations',Origin:base};
    const post=async(path,data,client=page.request,h=headers)=>{
      // APIRequestContext omits Secure cookies over loopback HTTP. Use the
      // matching fixture account exclusively for requests to this local server.
      const cookie=(await client.storageState()).cookies.find(c=>c.name==='console_session');
      return client.post(base+'/raad/'+path,{data,headers:cookie ? {...h,Cookie:cookie.name+'='+cookie.value} : h});
    };
    for (const patch of [{action:'save'},{route:'/review'},{revision:'1'},{extra:'forbidden'}]) {
      assert.equal((await post('sessies',{...original,...patch})).status(),422);
    }
    assert.equal((await post('sessies',original,page.request,{...headers,Origin:'https://invalid.example'})).status(),403);
    const submit=async (client, command) => {
      const session=await post('sessies',command,client);
      if (!session.ok()) return session.status();
      return (await post('opdrachten',{command,...await session.json()},client)).status();
    };
    for (const patch of [{revision:2},{generation:0},{extraction_hash:'old'},{objects_revision:'old'}]) {
      assert.equal(await submit(page.request,{...original,...patch}),409);
    }
    const outsider=await page.context().browser().newContext();
    try {
      assert.equal(await submit(outsider.request,original),403);
      const manifest=await read('/browser-manifest');
      const login=await outsider.request.post(base+'/login',{maxRedirects:0,form:{username:manifest.reviewer,password:manifest.password}});
      assert.equal(login.status(),303);
      assert.equal((await post('sessies',original,outsider.request)).status(),200);
      assert.equal(await submit(outsider.request,original),403);
    } finally {await outsider.close();}
    await shot(1440);
  }
  if (name === 'local' || name === 'explicit' || name === 'navigate') {
    const count=requests.length;
    await panel.locator('[data-care-close]').click();
    const context=page.locator('#annotation-document-context');
    await context.locator('summary').click();
    await page.locator('[data-document-pick=population]').click();
    const source=page.locator('[data-source-block]').filter({hasText:command});
    await source.dblclick();
    const menu=page.locator('#annotation-selection-menu');
    await menu.waitFor();
    assert.equal(await panel.isVisible(),false);
    assert.equal(requests.length,count);
    await open();
    if (name === 'navigate') {
      await ask(command);
      await wait(/Bedoel je/);
      assert.equal(await current.count(),0);
    }
    if (name === 'explicit') {
      await ask('Gebruik dit');
      await wait(/Bedoel je/);
      await input.fill('Wat ontbreekt?');
      await page.locator('[data-source-block]').first().dblclick();
      await input.press('Enter');
      await wait(/gewijzigd/);
    }
    assert.equal(requests.length,count);
    if (name !== 'navigate') {
      await ask('Wat staat er nog open?');
      await wait(/1 fragment/);
      assert.deepEqual(await status.locator('li').allTextContents(), notesText);
      assert.equal(requests.length,count+2);
      assert.deepEqual(await fragments.allTextContents(),quotes);
      assert.equal(await current.count(),0);
      assert.ok(await menu.isVisible());
    }
  }
  assert.ok(requests.every(([path,req])=>['/raad/sessies','/raad/opdrachten'].includes(path) ||
    (name==='stale' && path==='/annotations/check' && req.method()==='GET')));
  assert.deepEqual(await read('/browser-domain-state'),before);
  assert.equal((await read('/browser-commands')).modelCalls,0);
}
module.exports = Object.fromEntries(['context','stale','deny','local','explicit','navigate']
  .map(name => [name, (...args) => exercise(name,...args)]));
