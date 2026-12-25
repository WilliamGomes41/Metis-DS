const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base+path)).json();

async function exercise(name,page,owl,panel) {
  const snapshot = await read('/browser-source');
  const {document:sid,blocks,tree} = snapshot;
  const url = base+'/annotations?document='+sid;
  page.setDefaultTimeout(18000);
  await page.setViewportSize({width:1440,height:940});
  await page.addInitScript(()=>document.addEventListener('metis:annotation-cards-loaded',()=>{ window.cardsLoaded=true; }));
  await page.goto(url);
  await page.waitForFunction(()=>window.cardsLoaded);
  const question = page.locator('#annotation-question');
  const block = index => page.locator('[data-source-block]').filter({hasText:blocks[index]});
  await question.locator('input[value=recommendation]').click();
  await block(0).click();
  const open = async()=>{
    if(!await panel.isVisible()) await owl.click();
    await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
  };
  await open();
  const input = panel.locator('#nox-command');
  const status = panel.locator('.care-section:has(#nox-command) [role=status]');
  const shot = async width=>{
    await page.setViewportSize({width,height:width===390?844:940});
    await page.screenshot({path:output+'/'+name+'-'+width+'.png'});
    assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
  };
  const before = await read('/browser-domain-state');
  const requests = [];
  const record = request=>{
    const path = new URL(request.url()).pathname;
    if(request.method()!=='GET'||/search|suggest|formation|application-proposal/.test(path)) {
      requests.push(path);
      if(path.startsWith('/raad/')) {
        const payload = request.postData();
        for (const marker of ['zeep','Oedeem','andere alinea',tree]) assert.ok(!payload.includes(marker));
      }
    }
  };
  page.on('request',record);
  const send = async text=>{
    await input.fill(text);
    await input.press('Enter');
  };
  const wait = async pattern=>{
    try {await status.filter({hasText:pattern}).waitFor({timeout:9000});}
    catch(error) {console.error(await status.innerText(),requests);throw error;}
    return status.innerText();
  };
  const ask = async (text,pattern)=>{await send(text);return wait(pattern);};
  const highlight = () => page.evaluate(()=>{
    const ranges=CSS.highlights.get('nox-candidate');
    if(!ranges) return null;
    const [range]=ranges;
    const node=range.startContainer.parentElement.closest('[data-source-block]');
    const prefix=document.createRange();
    prefix.selectNodeContents(node);
    prefix.setEnd(range.startContainer,range.startOffset);
    const start=Array.from(prefix.toString()).length;
    return [ranges.size,node.id,start,start+Array.from(range.toString()).length,range.toString()];
  });
  const marked = async (index,quote)=>{
    const start=Array.from(blocks[index].slice(0,blocks[index].indexOf(quote))).length;
    const end=start+Array.from(quote).length;
    assert.deepEqual(await highlight(),[1,await block(index).getAttribute('id'),start,end,quote]);
    assert.equal(await status.locator('strong').innerText(),quote);
    assert.ok((await status.innerText()).includes('tekens '+(start+1)+'–'+end));
    assert.ok((await status.innerText()).includes(await block(index).getAttribute('title')));
  };
  const point = async (index,type)=>{
    if(await panel.isVisible()) await panel.locator('[data-care-close]').click();
    if(type) await question.locator(`input[value=${type}]`).click();
    await block(index).click();
    await open();
  };
  const second = 'Markeer de tweede zin';
  const possible = /Mogelijke uitspraak/;
  if(name==='request') {
    await ask('Selecteer een kennisobject',/bestaand kennisobject of een mogelijke uitspraak/);
    assert.deepEqual(requests,[]);
    await panel.locator('[data-care-close]').click();
    const manual=(await read('/browser-cards')).richtlijn;
    await page.goto(base+'/annotations?document='+manual);
    await question.locator('input[value=factual_finding]').click();
    const checked=page.waitForResponse('**/annotations/check?*');
    await page.locator('[data-source-block]').last().dblclick();
    await checked;
    await page.locator('#annotation-saved-summary').filter({hasText:'1 annotatie opgeslagen'}).waitFor();
    assert.ok(requests.length && requests.every(path=>path==='/annotations/api'),requests.join());
    const saved=await read('/browser-domain-state');
    const selection=()=>page.evaluate(()=>getSelection().toString());
    const quote=await selection();
    assert.ok(quote);
    requests.length=0;
    await open();
    await ask('Selecteer een kennisobject',/mogelijke uitspraak/);
    assert.equal(await selection(),quote);
    assert.deepEqual(requests,[]);
    await ask('Markeer de zin met “verband”',/Geen betrouwbare treffer/);
    assert.equal(await selection(),quote);
    await ask('Markeer de eerste zin',/Mogelijke uitspraak/);
    assert.equal(await status.locator('strong').innerText(),quote);
    await ask('Laat vervallen',/Voorvertoning vervallen/);
    assert.equal(await selection(),quote);
    assert.deepEqual(requests,['/raad/sessies','/raad/opdrachten','/raad/sessies','/raad/opdrachten']);
    assert.deepEqual(await read('/browser-domain-state'),saved);
    assert.deepEqual(await read('/browser-source'),snapshot);
    return;
  }
  if(name==='bounded') {
    // Preselected literal ranges include a negation, a definition and uncertainty.
    for(const [index,type,quote] of [[0,'recommendation','Gebruik geen zeep bij jeuk.'],
      [1,'definition','Oedeem is een ophoping van vocht.'],[2,'factual_finding','De pijn neemt mogelijk af.']]) {
      if(index) await point(index,type);
      await ask(second,possible);
      await marked(index,quote);
      assert.equal(await question.evaluate(group=>group.querySelector('input:checked')?.value || ''),type);
      if(!index) {
        await shot(1440);
        await shot(390);
        await page.setViewportSize({width:1440,height:940});
      }
    }
    assert.equal(requests.length,6);
    await panel.locator('[data-care-close]').click();
    await block(5).locator('mark[data-annotation]').waitFor({state:'attached'});
    await block(5).focus();
    await open();
    await ask('Markeer de eerste zin',/Geen betrouwbare treffer/);
    assert.equal(await highlight(),null);
  }
  if(name==='multiple') {
    await point(3);
    await ask('Markeer de zin met “controleer”',/Kies één passage/);
    assert.equal(await highlight(),null);
    const options=status.getByRole('button');
    assert.equal(await options.count(),2);
    for(const fragment of ['Controleer de huid;','controleer de wond.','tekens 1–19','tekens 21–39'])
      assert.ok((await status.innerText()).includes(fragment),await status.innerText());
    await shot(1440);
    await options.nth(1).click();
    await wait(possible);
    await marked(3,'controleer de wond.');
    await ask('Markeer de zin met “verband”',/Geen betrouwbare treffer/);
    assert.equal(await highlight(),null);
    const count=requests.length;
    await ask('Selecteer alle kennisobjecten',/één alinea/);
    assert.equal(requests.length,count);
    await point(4);
    await ask('Markeer de zin met “zeep”',possible);
    await ask('Neem de vorige zin mee',/tekens 1–/);
    await marked(4,'Alleen bij jeuk. Gebruik geen zeep.');
  }
  if(name==='refine') {
    await point(4);
    const text=await ask(second,possible);
    assert.ok(text.includes('Alleen bij jeuk.') && text.includes('Behalve bij allergie.'));
    await ask('Neem de vorige zin mee',/tekens 1–/);
    await marked(4,'Alleen bij jeuk. Gebruik geen zeep.');
    await ask('Alleen de tweede zin',possible);
    await marked(4,'Gebruik geen zeep.');
    await ask('Laat vervallen',/Voorvertoning vervallen/);
    assert.equal(await highlight(),null);
    await ask('Markeer de eerste zin',possible);
    await ask('Neem de vorige zin mee',/nieuw bereik/);
    await shot(390);
    await ask('Laat vervallen',/Voorvertoning vervallen/);
    assert.equal(await highlight(),null);
  }
  if(name==='handoff') {
    await ask(second,possible);
    await status.getByRole('button',{name:'Gebruik deze selectie'}).click();
    await panel.waitFor({state:'hidden'});
    const menu=page.locator('#annotation-selection-menu');
    await menu.waitFor();
    assert.equal(await highlight(),null);
    assert.equal(await page.evaluate(()=>getSelection().toString()),'Gebruik geen zeep bij jeuk.');
    assert.ok(await menu.locator('[data-add=core]').isVisible());
    await shot(1440);
    assert.deepEqual(requests,['/raad/sessies','/raad/opdrachten','/raad/sessies','/raad/opdrachten']);
    assert.deepEqual(await read('/browser-source'),snapshot);
    assert.deepEqual(await read('/browser-domain-state'),before);
    await page.reload();
    await page.waitForFunction(()=>window.cardsLoaded);
    await question.waitFor();
    assert.ok(await menu.isHidden());
  }
  if(name==='isolation') {
    const delay = async mutate=>{
      let release, ready;
      const gate=new Promise(resolve=>{release=resolve;});
      const sent=new Promise(resolve=>{ready=resolve;});
      await page.route('**/raad/opdrachten',async route=>{
        const reply=await route.fetch();
        assert.equal(reply.status(),200);
        ready();
        await gate;
        await route.fulfill({response:reply});
      },{times:1});
      await send(second);
      await sent;
      await mutate();
      release();
      await wait(/gewijzigd|lege kaart/);
      assert.equal(await highlight(),null);
    };
    // Hand the already decoded answer back after leaving the tab. Aborting
    // fetch alone cannot prevent an obsolete highlight in this case.
    await page.evaluate(()=>{
      const original=window.fetch;
      window.fetch=async (url,options)=>{
        const response=await original(url,options);
        if(url==='/raad/opdrachten' && response.ok) {
          window.fetch=original;
          const body=await response.json();
          response.json=()=>new Promise(resolve=>window.releaseOld=()=>resolve(body));
        }
        return response;
      };
    });
    await send(second);
    await page.waitForFunction(()=>!!window.releaseOld);
    await page.evaluate(()=>{
      Object.defineProperty(document,'hidden',{value:true,configurable:true});
      document.dispatchEvent(new Event('visibilitychange'));
      delete document.hidden;
      window.releaseOld();
      return new Promise(requestAnimationFrame);
    });
    assert.equal(await status.innerText(),'');
    assert.equal(await highlight(),null);
    assert.deepEqual(await read('/browser-source'),snapshot);
    await delay(()=>question.locator('input[value=definition]').click());
    await delay(()=>block(2).click());
    await delay(()=>block(2).evaluate(node=>node.textContent='Bron gewijzigd.'));
    // A card switch cancels the request even when its server response was already approved.
    await point(0);
    let release, ready;
    const gate=new Promise(resolve=>{release=resolve;});
    const pending=new Promise(resolve=>{ready=resolve;});
    await page.route('**/raad/opdrachten',async route=>{
      const response=await route.fetch();
      ready();
      await gate;
      await route.fulfill({response});
    },{times:1});
    await send(second);
    await pending;
    const card=snapshot.entries[0].annotation_id;
    const checked=page.waitForResponse(r=>r.url().includes('/annotations/check?') && r.url().includes(card));
    await page.locator('#saved-'+card).press('Enter');
    assert.ok((await checked).ok());
    release();
    await input.waitFor();
    assert.equal(new URL(page.url()).searchParams.get('annotation'),card);
    assert.equal(await status.innerText(),'');
    assert.equal(await highlight(),null);
    await panel.locator('[data-care-close]').click();
    await page.goto(base+'/annotations?document='+tree);
    await page.locator('#tree-units').waitFor();
    await open();
    const count=requests.length;
    await ask(second,/herken ik niet/);
    assert.equal(requests.length,count);
    await panel.locator('[data-care-close]').click();
    await page.goto(url);
    await page.waitForFunction(()=>window.cardsLoaded);
    await point(0,'recommendation');
    await ask(second,possible);
    // Keep the session alive, remove the authorization between permit and use.
    // Hold the real command after the browser has consumed its session response.
    // Revoke access before the command reaches the server, without replaying the session.
    let command;
    await page.route('**/raad/opdrachten',async route=>{
      command=route.request().postDataJSON().command;
      assert.deepEqual(await (await fetch(base+'/browser-access/revoke',{method:'POST'})).json(),['publisher']);
      await route.continue();
    },{times:1});
    try {
      const [session,denied]=await Promise.all([
        page.waitForResponse('**/raad/sessies'),
        page.waitForResponse('**/raad/opdrachten'),
        send('Gebruik deze selectie'),
      ]);
      assert.equal(session.status(),200);
      assert.equal(denied.status(),403);
      await wait(/niet beschikbaar/);
      assert.equal(await highlight(),null);
      assert.ok(await page.locator('#annotation-selection-menu').isHidden());
      assert.equal(await page.evaluate(async command=>(await fetch('/raad/sessies',{
        method:'POST',headers:{'Content-Type':'application/json','X-Nox':'annotations'},body:JSON.stringify(command)
      })).status,command),200);
    } finally {await fetch(base+'/browser-access/restore',{method:'POST'});}
    assert.deepEqual(await read('/browser-source'),snapshot);
    assert.ok(requests.every(path=>['/raad/sessies','/raad/opdrachten'].includes(path)),requests.join());
    // A real manual selection owns its ordinary draft. Delay the earlier read until the save finishes.
    const writes=page.waitForResponse(r=>r.url().endsWith('/annotations/api') && r.request().method()==='POST');
    await delay(async()=>{
      await block(0).dblclick();
      assert.ok((await writes).ok());
    });
    const after=await read('/browser-source');
    assert.equal(after.entries.length,2);
    assert.deepEqual(after.entries.find(item=>item.annotation_id===card),snapshot.entries[0]);
    const manual=after.entries.find(item=>item.annotation_id!==card);
    assert.equal(manual.revision,1);
    assert.deepEqual(manual.ranges,[]);
    assert.equal(manual.pending_range.quote,await page.evaluate(()=>getSelection().toString()));
    assert.deepEqual(after.calls,[]);
    assert.equal(requests.filter(path=>path==='/annotations/api').length,1);
    return;
  }
  assert.ok(requests.every(path=>['/raad/sessies','/raad/opdrachten'].includes(path)),requests.join());
  assert.deepEqual(await read('/browser-source'),snapshot);
  assert.deepEqual(await read('/browser-domain-state'),before);
}
module.exports=Object.fromEntries(['request','bounded','multiple','refine','handoff','isolation'].map(name=>[name,exercise.bind(null,name)]));
