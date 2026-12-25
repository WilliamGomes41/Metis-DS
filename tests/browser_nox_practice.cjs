const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base + path)).json();

async function exercise(name,page,owl,panel) {
  const docs = await read('/browser-cards');
  page.setDefaultTimeout(15000);
  const practice = panel.locator('#nox-practice');
  const button = text => panel.getByRole('button',{name:text,exact:true});
  const open = async () => {
    if (!await panel.isVisible()) await owl.click();
    await panel.locator('[aria-busy=false]').waitFor({state:'attached'});
    await panel.locator('#nox-command').waitFor();
  };
  const enter = async () => {
    await panel.locator('#nox-command').fill('Live oefenen');
    await panel.locator('#nox-command').press('Enter');
    await practice.waitFor();
  };
  const shot = async label => {
    for (const width of [1440,390]) {
      await page.setViewportSize({width,height:width===390?844:940});
      await page.screenshot({path:output+'/'+label+'-'+width+'.png'});
      assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
    }
  };
  await page.addInitScript(()=>document.addEventListener('metis:annotation-cards-loaded',()=>{
    window.practiceCardsReady=true;
  }));
  const go = async (profile='richtlijn') => {
    await page.goto(base+'/annotations?document='+docs[profile]);
    if(profile==='richtlijn') await page.waitForFunction(()=>window.practiceCardsReady);
    await page.locator(profile==='richtlijn'?'#annotation-question:enabled':'#tree-units legend').first().waitFor();
  };
  const send = async text => {
    const input=practice.getByLabel('Oefenopdracht');
    await input.fill(text);
    await input.press('Enter');
  };
  const mark = practice.locator('mark');
  const card = practice.locator('.practice-card');
  const note = practice.getByRole('status');
  const choose = async () => {
    await button('Zoek een mogelijke uitspraak in deze alinea').click();
    await practice.getByRole('button',{name:/^Kies 2/}).click();
  };
  const unchanged = async () => page.evaluate(()=>({
    text:document.querySelector('main').innerText,
    fields:[...document.querySelectorAll('main input, main select, main textarea')].map(n=>[n.value,n.checked]),
    scroll:[scrollX,scrollY,...[...document.querySelectorAll('main *')].filter(n=>n.scrollTop || n.scrollLeft)
      .map(n=>[n.id,n.scrollTop,n.scrollLeft])],
    selection:[getSelection().toString(),getSelection().anchorOffset,getSelection().focusOffset]
  }));
  await page.setViewportSize({width:1440,height:940});
  if(name==='return') {
    for(const profile of ['richtlijn','beslisboom']) {
      await go(profile);
      const tree=profile==='beslisboom';
      if(tree) {
        await page.locator('#tree-units input:enabled').first().click();
        await page.getByText('Wijzigingen nog niet opgeslagen.').waitFor();
      } else await page.locator('#annotation-question').locator('input[value=factual_finding]').click();
      const checked=!tree && page.waitForResponse(r=>r.url().includes('/annotations/check?'));
      await page.locator(tree?'#tree-units legend':'[data-source-block]').last().dblclick();
      if(checked) {
        await checked;
        await page.locator('#annotation-saved-summary').filter({hasText:'1 annotatie opgeslagen'}).waitFor();
      }
      // Give the short fixture enough space to prove return away from the top.
      await page.evaluate(()=>{
        document.body.style.paddingBottom='110vh';
        window.scrollTo({top:80,behavior:'instant'});
      });
      const before=await unchanged();
      assert.equal(before.scroll[1],80);
      assert.ok(before.selection[0].trim());
      const saved=await read('/browser-domain-state');
      await page.evaluate(()=>{window.originalOwl=document.querySelector('[data-care-toggle]');});
      await open();
      await enter();
      await send('Zoek een mogelijke uitspraak in deze alinea');
      await send('Kies 2');
      assert.equal(await mark.innerText(),'Noteer de uitkomst.');
      await button('Annuleren').click();
      assert.equal(await mark.count(),0);
      await choose();
      await send('Neem de vorige zin mee');
      assert.equal(await mark.innerText(),'Controleer de huid. Noteer de uitkomst.');
      if(tree) await page.keyboard.press('Escape');
      else {
        await button('Stop met oefenen').click();
        await panel.locator('#nox-command').waitFor();
        await panel.locator('[data-care-close]').click();
      }
      await panel.waitFor({state:'hidden'});
      assert.equal(await practice.count(),0);
      assert.equal(await owl.count(),1);
      assert.ok(await owl.evaluate(n=>n===window.originalOwl && n.checkVisibility()));
      assert.deepEqual(await unchanged(),before);
      assert.deepEqual(await read('/browser-domain-state'),saved);
    }
    return;
  }
  if(name==='help_only_on_request') {
    // Reproduce a list that arrives after the question becomes interactive.
    await page.route('**/annotations/saved-cards?*',async route=>{
      const response=await route.fetch();
      await page.locator('#annotation-question:enabled').waitFor();
      await route.fulfill({response});
    },{times:1});
  }
  await go();
  const saved=await read('/browser-domain-state');
  if(name==='help_only_on_request') {
    await page.locator('#annotation-question').locator('input[value=definition]').click();
    const before=await unchanged();
    await open();
    assert.equal(await button('Live oefenen').count(),0);
    assert.equal(await practice.count(),0);
    await enter();
    await page.waitForTimeout(3800);
    assert.equal(await mark.count(),0);
    assert.match(await card.innerText(),/Uitspraak · Nog open/);
    await button('Afspelen').click();
    await mark.waitFor();
    await panel.locator('[data-care-close]').click();
    await open();
    await page.waitForTimeout(3800);
    assert.equal(await practice.count(),0);
    assert.doesNotMatch(await panel.innerText(),/Oefening|Controleer de huid|Ik markeer/);
    assert.deepEqual(await unchanged(),before);
    assert.deepEqual(await read('/browser-domain-state'),saved);
    return;
  }
  await open();
  if(name==='walkthrough') await shot('panel');
  if(name==='evidence') {
    await panel.screenshot({path:output+'/before.png'});
    await enter();
    await choose();
    await button('Overnemen als uitspraak').click();
    assert.match(await card.innerText(),/Uitspraak · Noteer de uitkomst/);
    await panel.screenshot({path:output+'/after.png'});
    assert.deepEqual(await read('/browser-domain-state'),saved);
    return;
  }
  const requests=[];
  page.on('request',req=>requests.push([req.method(),new URL(req.url()).pathname]));
  page.on('websocket',()=>requests.push('socket'));
  await enter();
  if(name==='walkthrough') {
    const cases=[
      ['Aanbeveling','Wat wordt aanbevolen of afgeraden?','Controleer de huid.','Voorwaarde','Doe dit bij roodheid.'],
      ['Begripsomschrijving','Wat wordt onder een begrip verstaan?','Oedeem is een ophoping van vocht.','Afbakening','Hier gaat het om oedeem aan het been.'],
      ['Kennisbevinding','Wat is bekend over een verschijnsel, verband of effect?','De pijn nam af.','Bewijskracht','De bewijskracht is laag.']
    ];
    for(const [type,question,core,field,extra] of cases) {
      await practice.getByLabel('Type oefenkaart').selectOption({label:type});
      assert.equal(await practice.locator('h3').innerText(),question);
      await button('Afspelen').click();
      await button('Pauze').click();
      await page.waitForTimeout(3700);
      assert.equal(await mark.innerText(),core);
      assert.match(await practice.innerText(),/Stap 1 van 4/);
      await button('Stap vooruit').click();
      assert.ok((await card.innerText()).includes('Uitspraak · '+core));
      assert.ok(!(await card.innerText()).includes(extra));
      await button('Stap vooruit').click();
      assert.ok((await card.innerText()).includes('Voorstel · '+extra));
      assert.ok((await card.innerText()).includes(field+' · Nog open'));
      if(type==='Aanbeveling') {
        await panel.evaluate(n=>{n.scrollTop=0;});
        await shot('example');
      }
      await button('Afspelen').click();
      assert.match(await practice.innerText(),/Stap 4 van 4/);
      assert.ok((await card.innerText()).includes(field+' · '+extra));
      assert.match(await card.innerText(),/Open punt/);
      await button('Opnieuw').click();
      assert.equal(await mark.count(),0);
      assert.doesNotMatch(await card.innerText(),/Voorstel|Open punt/);
      await button('Stap vooruit').click();
      await button('Overnemen als uitspraak').click();
      await button('Zoek '+field.toLowerCase()).click();
      assert.ok((await card.innerText()).includes('Voorstel · '+extra));
      await button('Voorstel overnemen').click();
      assert.ok((await card.innerText()).includes(field+' · '+extra));
    }
  } else if(name==='isolation') {
    await page.setViewportSize({width:390,height:667});
    assert.ok(await panel.locator('#nox-command').isHidden());
    await button('Afspelen').click();
    await practice.getByText('Stap 2 van 4',{exact:true}).waitFor();
    await button('Pauze').click();
    await send('Publiceer de kaart');
    assert.match(await note.innerText(),/Dat kan hier niet/);
    await choose();
    await button('Overnemen als uitspraak').click();
    await button('Zoek voorwaarde').click();
    await button('Voorstel overnemen').click();
    await panel.evaluate(n=>{n.scrollTop=n.scrollHeight;});
    const title=panel.getByText('Oefening • niets wordt opgeslagen',{exact:true});
    assert.ok(await title.evaluate(n=>n.getBoundingClientRect().top>=n.closest('[role=dialog]').getBoundingClientRect().top));
    assert.equal(await page.evaluate(()=>window.micStarts),0);
    // Shift+Tab past the close button must leave practice before a real control can act.
    await practice.getByLabel('Type oefenkaart').focus();
    await page.keyboard.press('Shift+Tab');
    assert.ok(await panel.locator('[data-care-close]').evaluate(n=>n===document.activeElement));
    await page.keyboard.press('Shift+Tab');
    assert.ok(await page.evaluate(()=>!document.activeElement.closest('[data-care-companion]')));
    assert.equal(await practice.count(),0);
    assert.equal(await panel.locator('#care-title').innerText(),'Nox');
    assert.deepEqual(requests,[]);
  } else if(name==='practice_selection') {
    await send('Volgend kennisobject');
    assert.match(await card.innerText(),/Bestaand kennisobject 1 van 2/);
    await send('Volgend kennisobject');
    const original=await card.innerText();
    assert.match(original,/Bestaand kennisobject 2 van 2/);
    await send('Zoek een mogelijke uitspraak in deze alinea');
    assert.equal(await practice.getByRole('button',{name:/^Kies /}).count(),2);
    await send('Kies 3');
    assert.match(await note.innerText(),/Dat kan hier niet/);
    assert.equal(await mark.count(),0);
    await panel.evaluate(n=>{n.scrollTop=0;});
    await shot('choices');
    await send('Kies 2');
    assert.equal(await mark.innerText(),'Noteer de uitkomst.');
    await button('Neem de vorige zin mee').click();
    assert.equal(await mark.innerText(),'Controleer de huid. Noteer de uitkomst.');
    await button('Alleen de tweede zin').click();
    assert.equal(await mark.innerText(),'Noteer de uitkomst.');
    await button('Annuleren').click();
    assert.equal(await card.innerText(),original);
    assert.equal(await mark.count(),0);
    const source=practice.locator('.practice-source');
    const select = async (start,end) => source.evaluate((n,[start,end])=>{
      const range=document.createRange();
      range.setStart(n.firstChild,start);
      range.setEnd(n.firstChild,end);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      n.dispatchEvent(new KeyboardEvent('keyup',{key:'Shift',bubbles:true}));
    },[start,end]);
    const second=(await source.innerText()).lastIndexOf('de ');
    await select(second,second+2);
    assert.equal(await mark.evaluate(n=>n.previousSibling.textContent.length),second);
    await button('Annuleren').click();
    await select(0,19);
    assert.equal(await mark.innerText(),'Controleer de huid.');
    await button('Overnemen als uitspraak').click();
    assert.match(await card.innerText(),/Oefenkaart\s+Uitspraak · Controleer de huid\./);
    assert.deepEqual(requests,[]);
  } else throw Error(name);
  assert.deepEqual(await read('/browser-domain-state'),saved);
}
module.exports=Object.fromEntries(["evidence","walkthrough","isolation","return","help_only_on_request","practice_selection"].map(name=>['practice_'+name,(...args)=>exercise(name,...args)]));
