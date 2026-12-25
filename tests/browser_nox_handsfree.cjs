const assert = require('node:assert/strict');
const {METIS_BROWSER_BASE:base, METIS_BROWSER_OUTPUT:output} = process.env;
const read = async path => (await fetch(base+path)).json();

async function exercise(name,page,owl,panel) {
  const object=name==='spokenObject';
  const {document:sid,blocks,ids}=await read(object?'/browser-commands':'/browser-source');
  await page.addInitScript(()=>{
    document.addEventListener('metis:annotation-cards-loaded',()=>window.loaded=true);
    window.tracks=[];
    window.starts=0;
    navigator.mediaDevices.getUserMedia=async ()=>{
      if(window.deny)throw new DOMException('Denied','NotAllowedError');
      const track=Object.assign(new EventTarget(),{readyState:'live',stop(){
        this.readyState='ended';
        sessionStorage.setItem('nox-track-stop',this.readyState);
      }});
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
    // Chromium can send many result events after just one speechstart.
    window.speak=(transcript,final=true)=>{
      if(!rec.speaking){
        rec.speaking=true;
        rec.onspeechstart();
      }
      const result=Object.assign([{transcript}],{isFinal:final});
      rec.onresult({resultIndex:rec.index||0,results:[...Array(rec.index||0),result]});
      if(final)rec.index=(rec.index||0)+1;
    };
    speechSynthesis.speak=HTMLMediaElement.prototype.play=()=>{throw Error('Unexpected playback')};
  });
  page.setDefaultTimeout(15500);
  async function prepared(){
    if(object){
      await page.locator('#annotation-saved-list li[data-annotation-id]').nth(3).waitFor({state:'attached'});
      await page.locator('#annotation-simple-notes li').first().waitFor({state:'attached'});
    }else{
      await page.waitForFunction(()=>window.loaded);
      await page.locator('#annotation-question').locator('input[value=recommendation]').click();
      await page.locator('[data-source-block]').filter({hasText:blocks[0]}).click();
    }
  }
  await page.goto(base+'/annotations?document='+sid+(object?'&annotation='+ids.Controleer:''));
  await prepared();
  await owl.click();
  const voice=panel.locator('.nox-speech');
  await voice.waitFor();
  const status=panel.locator('.care-section:has(#nox-command) [role=status]');
  const requests=[],actions=[];
  const before=await read('/browser-domain-state');
  page.on('request',req=>{
    const path=new URL(req.url()).pathname;
    if(req.method()!=='GET'||/search|suggest/.test(path))requests.push(path);
    if(path==='/raad/opdrachten')actions.push(req.postDataJSON().command.action);
  });
  const hands=voice.getByRole('button',{name:'Praat'});
  assert.equal(await page.evaluate(()=>tracks.length),0);
  const stop=voice.getByRole('button',{name:'Stop',exact:true});
  assert.deepEqual(await voice.locator('button').allTextContents(),['Praat','Stop']);
  assert.ok(await stop.isDisabled());
  assert.doesNotMatch(await panel.innerText(),/Volg mij|Live oefenen|10 seconden|Houd ingedrukt|Meer opdrachten/);
  assert.ok(await panel.getByPlaceholder('Vraag iets aan Nox…').isVisible());
  if(name==='handsfree'){
    const input=panel.locator('#nox-command');
    const send=panel.getByRole('button',{name:'Verstuur tekst'});
    assert.ok(await send.isDisabled());
    await panel.screenshot({path:output+'/idle.png'});
    for(const width of [320,390,1440]){
      await page.setViewportSize({width,height:width===1440?940:667});
      assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth && n.scrollHeight<=n.clientHeight));
      const field=await input.boundingBox(), mic=await hands.boundingBox(), end=await stop.boundingBox();
      assert.ok(field.height>=120 && field.y+field.height<=mic.y && mic.y===end.y);
      assert.ok(mic.x+mic.width<end.x && end.y+end.height<=page.viewportSize().height);
      if(width===390)await panel.screenshot({path:output+'/mobile-idle.png'});
    }
    await input.fill('Waarom kan ik');
    await input.press('Shift+Enter');
    await input.pressSequentially('niet opslaan?');
    assert.equal(await input.inputValue(),'Waarom kan ik\nniet opslaan?');
    assert.ok(await send.isEnabled());
    await input.fill('');
    assert.deepEqual(requests,[]);
  }
  const start=async()=>{
    await hands.click();
    await panel.getByText(/Luistert lokaal/).waitFor();
  };
  const stopped=async()=>{
    await panel.locator('.nox-mic-indicator').waitFor({state:'hidden'});
    assert.ok(await stop.isDisabled());
    assert.ok(await hands.isEnabled());
    assert.ok(await page.evaluate(()=>tracks.every(t=>t.readyState==='ended')));
  };
  const say=text=>page.evaluate(t=>speak(t),text);
  const pair=['/raad/sessies','/raad/opdrachten'];
  await start();
  const type=async text=>{
    const input=panel.locator('#nox-command');
    await input.fill(text);
    await input.press('Enter');
  };
  if(name==='silentVoice'){
    const audio=[];
    page.on('response',response=>{
      if(response.headers()['content-type']?.startsWith('audio/')) audio.push(response.url());
    });
    await say('Nox, waarom kan ik niet opslaan?');
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    await say('Nox, pauzeer');
    await stopped();
    await start();
    await stop.click();
    await stopped();
    assert.equal(await page.locator('audio,video').count(),0);
    assert.deepEqual(audio,[]);
    assert.deepEqual(requests,pair);
  }
  if(name==='stopTracks'){
    const other=await page.context().newPage();
    await other.goto(base+'/browser-manifest');
    await page.bringToFront();
    assert.equal(await other.evaluate(()=>navigator.locks.request('metis-nox-microphone',
      {ifAvailable:true},lock=>Boolean(lock))),false);
    await other.close();
    await page.evaluate(()=>{
      Object.defineProperty(document,'hidden',{value:true,configurable:true});
      document.dispatchEvent(new Event('visibilitychange'));
      delete document.hidden;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await stopped();
    assert.equal(await page.evaluate(()=>starts),1);
    await page.evaluate(()=>window.deny=true);
    await hands.click();
    await panel.getByText(/Geen microfoontoegang/).waitFor();
    await stopped();
    await page.evaluate(()=>window.deny=false);
    for(const event of ['offline','nox:reset']){
      await start();
      await page.evaluate(e=>(e==='offline'?window:document.querySelector('[data-care-companion]'))
        .dispatchEvent(new Event(e)),event);
      await stopped();
    }
    await start();
    await say('Nox, pauzeer');
    await stopped();
    await start();
    await page.evaluate(()=>sessionStorage.removeItem('nox-track-stop'));
    await page.reload();
    await page.waitForFunction(()=>window.loaded);
    assert.equal(await page.evaluate(()=>sessionStorage.getItem('nox-track-stop')),'ended');
    assert.equal(await page.evaluate(()=>starts),0);
    if(!await panel.isVisible())await owl.click();
    await start();
    await page.evaluate(()=>{
      sessionStorage.removeItem('nox-track-stop');
      document.querySelector('form[action="/logout"]').requestSubmit();
    });
    await page.waitForURL(/\/login/);
    assert.equal(await page.evaluate(()=>sessionStorage.getItem('nox-track-stop')),'ended');
    assert.equal(await page.evaluate(()=>starts),0);
    return;
  }
  if(name==='helpOnly'||name==='nextTurn'||name==='intent'){
    const question='Waarom kan ik niet opslaan?';
    await say('Gebruik geen zeep bij jeuk.');
    await page.evaluate(()=>speak('Nox, waarom kan ik niet opslaan',false));
    if(name==='nextTurn'){
      await say('Dat is geen uitzondering.');
      await page.waitForTimeout(3000);
    }
    assert.deepEqual(requests,[]);
    await say('Nox, '+question);
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    const answer=await status.innerText();
    await page.evaluate(()=>{
      rec.onspeechstart();
      rec.onresult({resultIndex:0,results:[Object.assign([{transcript:'Nox, waarom kan ik niet opslaan?'}],{isFinal:true})]});
    });
    await say('Nox, ja');
    await say('Nox, toepassen');
    assert.deepEqual(requests,pair);
    await say('Nox, pauzeer');
    if(name==='intent'){
      await type(question);
      await status.getByText(/Actuele kaartcontrole/).waitFor();
      assert.equal(await status.innerText(),answer);
      assert.deepEqual(requests,[...pair,...pair]);
    }
  }
  if(name==='spokenRange'||name==='spokenObject'){
    const compare=async(spoken)=>{
      const result=[];
      const steps=object ? [['Selecteer het volgende kennisobject',/Gemarkeerd/],
        ['Waarom kan ik niet opslaan?',/Actuele kaartcontrole/]] :
        [['Markeer de tweede zin',/tekens 31–57/],['Neem de vorige zin mee',/tekens 1–57/],
         ['Selecteer een kennisobject',/Bedoel je/],['Dat is geen uitzondering',spoken?/Geen veilige opdracht/:/herken ik niet/]];
      for(const [text,pattern] of steps){
        const index=requests.length;
        if(spoken)await say('Nox, '+text);
        else await type(text);
        await status.filter({hasText:pattern}).waitFor();
        const snapshot=await page.evaluate(()=>{
          const range=CSS.highlights.get('nox-candidate')?.values().next().value;
          return {
            target:document.querySelector('#annotation-saved-list [data-nox-current]')?.dataset.annotationId,
            range:range && [range.startContainer.parentElement.closest('[data-source-block]').id,
              range.startOffset,range.endOffset,range.toString()],
            buttons:Array.from(document.querySelectorAll('.care-section:has(#nox-command) [role=status] button'),b=>b.textContent)
          };
        });
        if(object)assert.equal(snapshot.target,ids.Geef);
        if(pattern.source.startsWith('tekens'))assert.equal(snapshot.range[3],text.startsWith('Markeer')?'Gebruik geen zeep bij jeuk.':blocks[0]);
        const paths=requests.slice(index);
        assert.deepEqual(paths,object||pattern.source.startsWith('tekens')?pair:[]);
        result.push({...snapshot,paths,action:paths.length?actions.at(-1):null});
      }
      return result;
    };
    const spoken=await compare(true);
    await say('Nox, pauzeer');
    await stopped();
    await page.reload();
    await prepared();
    if(!await panel.isVisible())await owl.click();
    await panel.locator('#nox-command').waitFor();
    assert.deepEqual(await compare(false),spoken);
    assert.equal(await page.evaluate(()=>starts),0);
  }
  if(name==='handsfree'){
    await panel.screenshot({path:output+'/handsfree.png'});
    await say('Gewone achtergrondspraak.');
    assert.deepEqual(requests,[]);
    await say('Nox, markeer de tweede zin.');
    await status.getByText('Gebruik geen zeep bij jeuk.',{exact:true}).waitFor();
    await say('Nox neem de vorige zin mee');
    await status.locator('strong').filter({hasText:blocks[0]}).waitFor();
    assert.equal(await page.evaluate(()=>starts),1);
    assert.deepEqual(requests,[...pair,...pair]);
    // Deliver two new finals in the same event, then replay that event.
    await page.evaluate(()=>{
      const index=rec.index;
      const finals=['Nox, markeer de tweede zin','Nox, neem de vorige zin mee']
        .map(transcript=>Object.assign([{transcript}],{isFinal:true}));
      const event={resultIndex:index,results:[...Array(index),...finals]};
      rec.onresult(event);
      rec.onresult(event);
      rec.index+=finals.length;
    });
    await page.waitForFunction(()=>document.querySelector('.nox-mic-indicator').textContent==='Luistert lokaal');
    await status.locator('strong').filter({hasText:blocks[0]}).waitFor();
    assert.deepEqual(requests,[...pair,...pair,...pair,...pair]);
    await page.evaluate(()=>rec.onend());
    await page.waitForFunction(()=>starts===2);
    await page.waitForTimeout(3000);
    assert.equal(await page.evaluate(()=>tracks.length),1);
    await say('Nox, selecteer het volgende kennisobject.');
    await status.getByText(/Bedoel je/).waitFor();
    await say('Nox, waarom kan ik niet opslaan?');
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    assert.deepEqual(requests,[...pair,...pair,...pair,...pair,...pair]);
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
    const count=await page.evaluate(()=>tracks.length);
    await page.evaluate(()=>SpeechRecognition.available=async()=>'unavailable');
    await hands.click();
    await panel.getByText(/niet beschikbaar/).waitFor();
    await stopped();
    assert.equal(await page.evaluate(()=>tracks.length),count);
    assert.ok(await panel.locator('#nox-command').isEditable());
    assert.deepEqual(requests,[]);
  }
  if(name==='pause'){
    await page.evaluate(()=>window.dispatchEvent(new Event('offline')));
    await stopped();
    await start();
    await page.evaluate(()=>document.querySelector('[data-care-companion]').dispatchEvent(new Event('nox:reset')));
    await stopped();
    await start();
    await page.evaluate(()=>window.dispatchEvent(new Event('popstate')));
    await stopped();
    // Delay a successful reply after reading its body, so aborting the network
    // alone cannot keep an obsolete command from affecting the editor.
    await page.evaluate(()=>{
      const fetchNow=window.fetch;
      window.fetch=async (url,options)=>{
        const response=await fetchNow(url,options);
        if(url==='/raad/opdrachten' && response.ok){
          const payload=await response.json();
          response.json=()=>new Promise(resolve=>window.releaseReply=()=>resolve(payload));
        }
        return response;
      };
    });
    await start();
    await say('Nox markeer de tweede zin');
    await page.waitForFunction(()=>!!window.releaseReply);
    await say('Nox, waarom kan ik niet opslaan?');
    await say('Nox, pauzeer');
    await stopped();
    await page.evaluate(()=>releaseReply());
    await page.evaluate(()=>new Promise(requestAnimationFrame));
    assert.deepEqual(requests,pair);
    assert.equal(await page.evaluate(()=>CSS.highlights.has('nox-candidate')),false);
    await start();
    await stop.click();
    await stopped();
    await page.route('**/session/status',route=>route.fulfill({json:{remaining_seconds:0}}));
    await start();
    await panel.getByText('Controleer je sessie.').waitFor({timeout:25000});
    await stopped();
    await say('Nox markeer de tweede zin');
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
    await start();
    await say('Achtergrondspraak zonder opdracht.');
    await page.locator('[data-source-block]').filter({hasText:blocks[0]}).click();
    await say('Nox, markeer de tweede zin');
    await stopped();
    assert.deepEqual(requests,[]);
    const input=panel.locator('#nox-command');
    await start();
    await input.fill('Waarom kan ik niet opslaan?');
    await stopped();
    await panel.screenshot({path:output+'/draft.png'});
    assert.equal(await input.inputValue(),'Waarom kan ik niet opslaan?');
    assert.deepEqual(requests,[]);
    await panel.getByRole('button',{name:'Verstuur tekst'}).click();
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    assert.deepEqual(requests,pair);
    await panel.screenshot({path:output+'/answer.png'});
    await page.evaluate(()=>SpeechRecognition.available=async()=>'unavailable');
    await hands.click();
    await panel.getByText(/niet beschikbaar/).waitFor();
    await stopped();
    assert.ok(await input.isEditable());
  }
  if(name==='cycles'){
    for(let i=1;i<=5;i++){
      await page.evaluate(()=>rec.onend());
      await page.waitForFunction(n=>starts>n,i);
    }
    await say('Nox, waarom kan ik niet opslaan?');
    await status.getByText(/Actuele kaartcontrole/).waitFor();
    await stop.click();
    assert.deepEqual(requests,pair);
    assert.equal(await page.evaluate(()=>tracks.length),1);
    await page.setViewportSize({width:390,height:844});
    assert.ok(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth));
    await panel.screenshot({path:output+'/mobile.png'});
  }
  await stopped();
  assert.deepEqual(await read('/browser-domain-state'),before);
}
module.exports=Object.fromEntries(['handsfree','wake','pause','cycles','dictation',
  'silentVoice','stopTracks','helpOnly','intent','nextTurn','spokenRange','spokenObject'].map(n=>[n,exercise.bind(null,n)]));
