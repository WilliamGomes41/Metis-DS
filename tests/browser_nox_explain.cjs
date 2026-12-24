const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base + path)).json();

async function exercise(name,page,owl,panel) {
  const {document:sid,ids} = await read('/browser-commands');
  const tree = await read('/browser-tree');
  const isTree = name==='tree';
  const reset = mode => fetch(base+'/browser-index/'+mode,{method:'POST'});
  await reset('current');
  page.setDefaultTimeout(18000);
  await page.setViewportSize({width:1440,height:940});
  const url = base+'/annotations?document='+sid+'&annotation=';
  const notes = page.locator('#annotation-simple-notes li');
  let checkedCard;
  async function openCard(id) {
    // The editor can briefly show the retry button in the same list as the findings.
    const checked = page.waitForResponse(response=>{
      const target = new URL(response.url());
      return target.pathname==='/annotations/check' && target.searchParams.get('document')===sid &&
        target.searchParams.get('annotation')===id;
    });
    await page.goto(url+id);
    const response = await checked;
    assert.ok(response.ok());
    const result = await response.json();
    if(id===ids.Controleer) {
      const {findings} = result;
      const required = findings.find(item=>item.code==='annotation_fields_required');
      assert.ok(required);
      await notes.filter({hasText:required.message}).first().waitFor({state:'attached'});
    }
    assert.equal(result.annotation_id,id);
    assert.ok(Number.isInteger(result.revision));
    checkedCard = result;
  }
  const waitForCard = (id,revision,timeout=8000) => page.waitForFunction(({sid,id,revision})=>{
    const data = JSON.parse(document.querySelector('#annotation-data').textContent);
    const active = document.querySelector('#annotation-saved-list a[aria-current=true]');
    return data.snapshot_id===sid && data.entries.some(e=>e.annotation_id===id && e.revision===revision)
      && active?.closest('li').dataset.annotationId===id && active.checkVisibility()
      && document.querySelector('#annotation-controls').checkVisibility();
  }, {sid,id,revision}, {timeout});
  if(name==='bound_card') {
    const rows = page.locator('#annotation-saved-list li[data-annotation-id]');
    await openCard(ids.Geef);
    const previous = checkedCard;
    await waitForCard(ids.Geef,previous.revision);
    const count = await rows.count();
    assert.equal(count,Object.keys(ids).length);
    await assert.rejects(waitForCard(ids.Controleer,previous.revision,300),{name:'TimeoutError'});
    await assert.rejects(waitForCard(ids.Geef,previous.revision+1,300),{name:'TimeoutError'});

    let release;
    const gate = new Promise(resolve=>{release=resolve;});
    await page.route('**/annotations/saved-cards?*',async route=>{
      const response = await route.fetch();
      await gate;
      await route.fulfill({response});
    },{times:1});
    const pending = page.waitForRequest('**/annotations/saved-cards?*');
    try {
      await Promise.all([pending,openCard(ids.Controleer)]);
      await page.locator('#annotation-question:enabled').waitFor();
      await assert.rejects(waitForCard(ids.Controleer,checkedCard.revision,300),{name:'TimeoutError'});
    } finally { release(); }
    await waitForCard(checkedCard.annotation_id,checkedCard.revision);
    assert.equal(await rows.count(),count);
    return;
  }
  if(isTree) await page.goto(base+'/annotations?document='+tree.document);
  else await openCard(ids.Controleer);
  await owl.click();
  await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
  const input = panel.locator('#nox-command');
  const status = panel.locator('.care-section:has(#nox-command) [role=status]');
  await input.waitFor();
  const before = await read('/browser-domain-state');
  const requests = [];
  page.on('request', request=>{
    const path = new URL(request.url()).pathname;
    if(request.method()!=='GET'||/search|suggest|formation/.test(path)||
       path==='/annotations/check' && !['domain','unknown'].includes(name)) requests.push(path);
  });
  // The card check and the saved list load independently. Both are part of
  // the editor's identity, including after switching reviewer or card.
  const ask = async (text,expected) => {
    if(!isTree) await waitForCard(checkedCard.annotation_id,checkedCard.revision);
    await input.fill(text);
    await input.press('Enter');
    try {await status.filter({hasText:expected}).waitFor({timeout:8000});}
    catch(error) {console.error(await status.innerText(),requests);throw error;}
    return status.innerText();
  };
  const why = 'Waarom kan ik niet opslaan?';
  const type = 'Waarom is dit een aanbeveling?';
  const version = 'Metis '+tree.version;
  const shot = async width => {
    await page.setViewportSize({width,height:width===390?844:940});
    await page.screenshot({path:output+'/'+name+'-'+width+'.png'});
    assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
  };
  if(name==='version' || name==='focus') {
    const text = await ask(why,version);
    assert.ok(text.includes('selectieoverzicht') && text.includes('Richtlijnkaart'));
    assert.match(text,/noodzakelijke betekenisvelden/);
    assert.deepEqual(await status.locator('li').allTextContents(),await notes.allTextContents());
    assert.ok(await page.locator('#annotation-simple-heading').isHidden());
    assert.equal(await page.locator('[data-care-companion]').getAttribute('data-commit'),tree.commit);
    const controls = page.locator('#annotation-controls');
    for(const width of [1440,390]) {
      if(width===390) {
        await owl.click();
        await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
        await ask(why,version);
      }
      await shot(width);
      const link = status.getByRole('link',{name:'Bekijk de kaartvelden'});
      if(name==='focus') {
        const hidden = page.locator('#annotation-simple-heading');
        const title = await controls.locator('h2').first().textContent();
        await hidden.evaluate((node,text)=>{node.textContent=text;},title);
        assert.equal(await hidden.textContent(),title);
        assert.ok(await hidden.isHidden());
      }
      if(width===1440) await link.click();
      else {
        await link.focus();
        assert.ok(await link.evaluate(node=>node===document.activeElement && node.checkVisibility()));
        await page.keyboard.press('Enter');
      }
      await panel.waitFor({state:'hidden'});
      assert.ok(await controls.evaluate(node=>node===document.activeElement && node.checkVisibility() &&
        node.getBoundingClientRect().top<innerHeight && node.getBoundingClientRect().bottom>0));
      await page.screenshot({path:output+'/fields-'+width+'.png'});
    }
  }
  if(isTree) {
    assert.equal(await status.innerText(),'');
    assert.equal(tree.graph.units.length,2);
    assert.deepEqual(tree.graph.connections,[]);
    const text = await ask('Waarom ontbreekt de pijl?',/Richting onzeker/);
    assert.equal(await ask('Teken de pijl',/Richting onzeker/),text);
    assert.equal(text.replace(/\s+/g,' '),'Geen verbindingen vastgelegd. Je wijst zelf de pijl aan bij ‘Verbinding aanwijzen’. Richting onzeker');
    assert.deepEqual(tree.calls,[]);
    assert.deepEqual(await read('/browser-tree'),tree);
    assert.equal(await page.locator('#tree-edges li').count(),0);
    assert.equal(await page.locator('#tree-units fieldset').count(),2);
    assert.deepEqual(requests,['/raad/sessies','/raad/opdrachten','/raad/sessies','/raad/opdrachten']);
    await shot(1440);
  }
  if(name==='unknown') {
    await reset('old');
    const text = await ask(why,/Reden onbekend/);
    assert.ok(!text.includes(version) && !text.includes('Bron ·'));
    await shot(390);
    await reset('current');
    await page.route('**/annotations/check?*',async route=>{
      const response = await route.fetch();
      await route.fulfill({response,json:{...await response.json(),findings:[]}});
    });
    const checked = page.waitForResponse('**/annotations/check?*');
    await page.reload();
    await checked;
    await input.waitFor();
    assert.doesNotMatch(await ask(why,/Reden onbekend/),/Bron ·|betekenisvelden/);
  }
  if(name==='domain') {
    const text = await ask(type,version);
    for(const part of ['Geregistreerd type · Aanbeveling','beoordeel je zelf','overweegt of nalaat',
      'Controleer de huid dagelijks','alleen context','Protocol B. Richtlijn','Aanbeveling (2 en 4)',
      'Alles over Metis','Soort kennisobject','Uitspraak']) assert.ok(text.includes(part),text);
    await shot(1440);
    await reset('example');
    const unknown = await ask(type,/Reden onbekend/);
    assert.match(unknown,/Geregistreerd type · Aanbeveling/);
    assert.doesNotMatch(unknown,/Verouderd|iedere context|Protocol|Controleer de huid dagelijks/);
    await reset('current');
    await openCard(ids.Geef);
    assert.match(await ask(type,version),/Geregistreerd type · Kennisbevinding/);
  }
  if(name==='route') {
    const view = panel.locator('[data-nox-view]');
    await ask('Controleer dit document',/Welke controle/);
    assert.deepEqual(requests,[]);
    await ask('Wat staat er nog open?',/Open punten/);
    assert.deepEqual(await status.locator('li').allTextContents(),await notes.allTextContents());
    assert.equal(await view.evaluate(el=>el.contains(document.activeElement)),false);
    const viewQuestion = () => ask('Controleer de weergave van dit document',/Weergavecontrole van dit document/);
    await viewQuestion();
    assert.match(await view.innerText(),/Alleen een toegewezen reviewer/);
    assert.equal(await view.locator('form').count(),0);
    assert.deepEqual(requests,['/raad/sessies','/raad/opdrachten','/raad/sessies','/raad/opdrachten']);
    await page.context().clearCookies();
    await page.goto(base+'/login');
    await page.locator('[name=username]').fill('named');
    await page.locator('[name=password]').fill((await read('/browser-manifest')).password);
    await Promise.all([page.waitForURL(base+'/'),page.locator('button[type=submit]').click()]);
    assert.equal(requests.pop(),'/login');
    await openCard(ids.Controleer);
    assert.equal(requests.pop(),'/annotations/check');
    if(!await panel.isVisible()) await owl.click();
    await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
    await viewQuestion();
    assert.ok(await view.locator('button[type=submit]').evaluate(el=>el===document.activeElement));
    assert.equal(await view.locator('input[name=document]').inputValue(),sid);
    assert.equal(await view.locator('form').getAttribute('action'),'/inzicht/document/weergavecontrole');
    assert.deepEqual(requests.slice(4),['/raad/sessies','/raad/opdrachten']);
  }
  if(name==='privacy') {
    await reset('comment');
    const permit = page.waitForResponse('**/raad/opdrachten');
    const text = await ask(type,/Reden onbekend/);
    const response = await permit;
    assert.doesNotMatch(text+await response.text(),/geheim|internal|\.py|diagnosti|start een taak/);
    const {command} = response.request().postDataJSON();
    await reset('current');
    const denied = async (client,data)=>{
      const cookie=(await client.storageState()).cookies.find(c=>c.name==='console_session');
      const headers={'X-Nox':'annotations',Origin:base,Cookie:cookie.name+'='+cookie.value};
      const ticket = await client.post(base+'/raad/sessies',{headers,data});
      assert.ok(ticket.ok());
      const reply = await client.post(base+'/raad/opdrachten',{headers,data:{command:data,...await ticket.json()}});
      assert.equal(reply.status(),403);
      assert.deepEqual(await reply.json(),{});
    };
    await denied(page.request,{...command,snapshot_id:tree.document});
    for(const username of ['reviewer','publisher-only']) {
      const outsider=await page.context().browser().newContext();
      try {
        const manifest=await read('/browser-manifest');
        const login=await outsider.request.post(base+'/login',{maxRedirects:0,form:{username,password:manifest.password}});
        assert.equal(login.status(),303);
        await denied(outsider.request,command);
      } finally {await outsider.close();}
    }
    assert.deepEqual(requests,['/raad/sessies','/raad/opdrachten']);
  }
  assert.ok(requests.every(path=>['/raad/sessies','/raad/opdrachten'].includes(path)),requests.join());
  assert.equal((await read('/browser-commands')).modelCalls,0);
  assert.deepEqual(await read('/browser-domain-state'),before);
}
module.exports = Object.fromEntries(['bound_card','focus','version','unknown','privacy','route','tree','domain'].map(name=>[name,exercise.bind(null,name)]));
