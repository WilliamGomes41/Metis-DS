const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base+path)).json();

async function exercise(name,page,owl,panel) {
  const {document:sid,blocks}=await read('/browser-source');
  await page.addInitScript(()=>{
    document.addEventListener('metis:annotation-cards-loaded',()=>window.loaded=true);
    window.tracks=[];
    window.starts=0;
    navigator.mediaDevices.getUserMedia=async ()=>{
      const track=Object.assign(new EventTarget(),{readyState:'live',stop(){this.readyState='ended'}});
      tracks.push(track);
      return {getTracks:()=>[track],getAudioTracks:()=>[track],get active(){return track.readyState==='live'}};
    };
    window.SpeechRecognition=class {
      static async available(options){return options.processLocally && options.langs[0]==='nl-NL'?'available':'unavailable'}
      get processLocally(){return this.local}
      set processLocally(value){this.local=value}
      start(track){
        if(!this.processLocally||this.lang!=='nl-NL'||track.readyState!=='live')throw Error('Not local');
        window.rec=this;
        window.starts++;
      }
      stop(){this.onend()}
      abort(){this.onend()}
    };
    window.speak=(transcript,final=true)=>{
      rec.onspeechstart();
      const result=Object.assign([{transcript}],{isFinal:final});
      rec.onresult({resultIndex:rec.index||0,results:[...Array(rec.index||0),result]});
      if(final)rec.index=(rec.index||0)+1;
    };
    speechSynthesis.speak=HTMLMediaElement.prototype.play=()=>{throw Error('Unexpected playback')};
  });
  page.setDefaultTimeout(15500);
  await page.goto(base+'/annotations?document='+sid);
  await page.waitForFunction(()=>window.loaded);
  await page.locator('#annotation-question').selectOption('recommendation');
  await page.locator('[data-source-block]').filter({hasText:blocks[0]}).click();
  await owl.click();
  const voice=panel.locator('.nox-speech');
  const status=panel.locator('.care-section:has(#nox-command) [role=status]');
  const requests=[];
  const before=await read('/browser-domain-state');
  page.on('request',req=>{
    if(req.method()!=='GET')requests.push(new URL(req.url()).pathname);
  });
  await voice.locator('summary').click();
  const hands=voice.getByRole('button',{name:'Handsfree'});
  assert.equal(await page.evaluate(()=>tracks.length),0);
  const start=async()=>{
    await hands.click();
    await voice.getByText(/Luistert lokaal/).waitFor();
  };
  const stopped=async()=>{
    await voice.getByText(/Microfoon uit/).waitFor();
    assert.ok(await page.evaluate(()=>tracks.every(t=>t.readyState==='ended')));
  };
  const say=text=>page.evaluate(t=>speak(t),text);
  const pair=['/raad/sessies','/raad/opdrachten'];
  await start();
  if(name==='handsfree'){
    await panel.screenshot({path:output+'/handsfree.png'});
    await say('Nox, markeer de tweede zin.');
    await status.getByText('Gebruik geen zeep bij jeuk.',{exact:true}).waitFor();
    await say('Nox neem de vorige zin mee');
    await status.locator('strong').filter({hasText:blocks[0]}).waitFor();
    await page.evaluate(()=>rec.onend());
    await page.waitForFunction(()=>starts===2);
    await say('Nox, selecteer het volgende kennisobject.');
    await status.getByText(/Bedoel je/).waitFor();
    await say('Nox, waarom kan ik niet opslaan?');
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    assert.deepEqual(requests,[...pair,...pair,...pair]);
    await say('Nox, pauzeer');
  }
  if(name==='wake'){
    await page.evaluate(()=>speak('Nox markeer de tweede zin',false));
    for(const text of ['Markeer de tweede zin','Ik zei Nox, markeer de tweede zin','Noks, kies 1','Nox',
        'Nox, dat is geen uitzondering','Nox, ja','Nox, toepassen','Nox, gebruik deze selectie','Nox, zoek doelgroep op de kaart'])
      await say(text);
    assert.deepEqual(requests,[]);
    await say('Nox, selecteer een kennisobject');
    await status.getByText(/Bedoel je/).waitFor();
    await say('Nox, pauzeer');
    await say('Nox, markeer de tweede zin');
    assert.deepEqual(requests,[]);
  }
  if(name==='pause'){
    await page.evaluate(()=>window.dispatchEvent(new Event('offline')));
    await stopped();
    await start();
    await page.evaluate(()=>document.querySelector('[data-care-companion]').dispatchEvent(new Event('nox:reset')));
    await stopped();
    await start();
    await page.route('**/raad/opdrachten',async route=>{
      await say('Nox, pauzeer');
      await route.abort().catch(()=>{});
    });
    await say('Nox markeer de tweede zin');
    await stopped();
    assert.deepEqual(requests,pair);
    assert.equal(await page.evaluate(()=>CSS.highlights.has('nox-candidate')),false);
  }
  if(name==='dictation'){
    await page.evaluate(()=>rec.onspeechstart());
    await page.locator('[data-source-block]').filter({hasText:blocks[1]}).click();
    await page.evaluate(()=>rec.onresult({resultIndex:0,results:[
      Object.assign([{transcript:'Nox, markeer de tweede zin'}],{isFinal:true})
    ]}));
    await stopped();
    assert.deepEqual(requests,[]);
    const hold=voice.getByRole('button',{name:'Houd ingedrukt'});
    await hold.focus();
    await page.keyboard.down('Space');
    await voice.getByText(/Neemt opdracht op/).waitFor();
    await say('Waarom kan ik niet opslaan?');
    await page.keyboard.up('Space');
    await stopped();
    assert.equal(await panel.locator('#nox-command').inputValue(),'Waarom kan ik niet opslaan?');
    assert.deepEqual(requests,[]);
    await panel.getByRole('button',{name:'Vraag',exact:true}).click();
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    assert.deepEqual(requests,pair);
    await voice.locator('summary').click();
    await page.evaluate(()=>SpeechRecognition.available=async()=>'unavailable');
    await voice.locator('summary').click();
    await voice.getByText(/niet beschikbaar/).waitFor();
    assert.ok(await hands.isDisabled());
  }
  if(name==='cycles'){
    for(let i=1;i<=5;i++){
      await page.evaluate(()=>rec.onend());
      await page.waitForFunction(n=>starts>n,i);
    }
    await say('Nox, waarom kan ik niet opslaan?');
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    await voice.getByRole('button',{name:'Stop luisteren'}).click();
    assert.deepEqual(requests,pair);
    assert.equal(await page.evaluate(()=>tracks.length),1);
    await page.setViewportSize({width:390,height:844});
    assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
    await panel.screenshot({path:output+'/mobile.png'});
  }
  await stopped();
  assert.deepEqual(await read('/browser-domain-state'),before);
}
module.exports=Object.fromEntries(['handsfree','wake','pause','cycles','dictation'].map(n=>[n,exercise.bind(null,n)]));
