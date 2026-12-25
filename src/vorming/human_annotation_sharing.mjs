/* Sharing is a command on saved cards. Only the server determines permissions,
   membership and the resulting revisions. The editor keeps the preview local. */
const reference=({annotation_id,revision})=>({annotation_id,revision});
const sameVersion=(a,b)=>a && b && a.annotation_id===b.annotation_id && a.revision===b.revision && a.index===b.index;
const matches=(actual,expected)=>Object.keys(expected).every(key=>actual?.[key]===expected[key]);
const changed='De opgeslagen kaarten zijn gewijzigd. Open de werkplek opnieuw en controleer je keuze.';
const titles={link:'Koppelen',replace:'Nieuwe versie opslaan',unlink:'Alleen hier ontkoppelen'};

function element(tag,parent,text) {
  const node=document.createElement(tag);
  if(text) node.textContent=text;
  parent.append(node);
  return node;
}

export function installSharing({el, action, passageLink, roleLabel, cardTasks, sameRole, current,
                                basis, read, flush, lock, refresh, focusSource, renderMenu, renderCard}) {
  const host=element('div',el('simple'));
  host.id='annotation-sharing';
  let disabled=true, cache=null, lastAnchor=null;
  const triggers=new Map();
  function restoreFocus() {
    const button=[...triggers].find(([a])=>lastAnchor && sameRole(a,lastAnchor))?.[1];
    (button || el('controls')).focus();
  }
  const note=element('p',host);
  note.setAttribute('role','status');
  const panel=element('div',host);
  panel.hidden=true;
  panel.id='annotation-sharing-options';
  let request=null, picking=null, writing=false;

  function close(message='') {
    request?.abort();
    request=null;
    if(picking) {picking=null;renderMenu();}
    panel.replaceChildren();
    if(!panel.hidden) {
      panel.hidden=true;
      renderCard();
    }
    note.textContent=message;
    note.hidden=!message;
  }
  close();

  function eligible(card,anchor) {
    return card.eligible_roles.includes(anchor.role) &&
      (anchor.tasks?.length || card.object_type===anchor.source_type) &&
      (anchor.tasks || []).every(task=>card.eligible_tasks.includes(task)) &&
      !card.shareable.some(other=>sameRole(other,anchor));
  }

  async function cards(pin,signal) {
    const all=[];
    let total;
    do {
      const page=await read('/annotations/saved-cards',{document:pin.snapshot_id,sharing:true,
        offset:all.length,objects_revision:pin.objects_revision},signal);
      if(!matches(page.basis,pin) || page.offset!==all.length || (total!==undefined && page.total!==total) ||
          (!page.entries.length && all.length<page.total)) throw Error(changed);
      total=page.total;
      all.push(...page.entries);
    } while(all.length<total);
    return all;
  }

  // Use the same versioned, permission-checked projection for availability and preview.
  function available() {
    if(!triggers.size || disabled || writing || current().status!=='ready') return;
    const pin=basis(), ref=reference(current());
    if(!cache || !matches(cache.pin,pin)) {
      cache?.controller.abort();
      const controller=new AbortController();
      const snapshot=cache={pin,controller};
      cards(pin,AbortSignal.any([controller.signal,AbortSignal.timeout(30000)])).then(all=>{
        if(cache!==snapshot || !matches(basis(),pin)) return;
        snapshot.all=all;
        available();
      }).catch(()=>{if(cache===snapshot) cache=null;});
    }
    const all=cache.all;
    const active=all?.find(card=>matches(card,ref));
    if(active?.status!=='ready') return;
    for(const [span,button] of triggers) {
      const anchor=active.shareable.find(a=>sameRole(a,span));
      if(!anchor || anchor.role==='evidence' && !anchor.tasks?.length) continue;
      button.hidden=!all.some(card=>card!==active && eligible(card,anchor));
    }
  }

  async function open(unlink,selectedAnchor,replace=false) {
    lastAnchor=unlink || selectedAnchor;
    close();
    panel.hidden=false;
    el('ready').disabled=true;
    const controller=new AbortController();
    request=controller;
    note.hidden=false;
    note.textContent='Opgeslagen kaarten ophalen…';
    try {
      await flush();
      const pin=basis();
      const all=await cards(pin,AbortSignal.any([controller.signal,AbortSignal.timeout(30000)]));
      if(controller.signal.aborted) return;
      const active=all.find(card=>matches(card,reference(current())));
      if(!active || !matches(basis(),pin)) throw Error(changed);
      note.hidden=true;
      if(unlink) {
        const anchor=active.shareable.find(a=>sameVersion(a.shared,unlink.shared));
        if(!anchor) throw Error(changed);
        show(active,anchor,'unlink');
        return;
      }
      if(selectedAnchor) {
        const anchor=active.shareable.find(a=>sameRole(a,selectedAnchor));
        if(!anchor || active.status!=='ready' || replace && !anchor.shared) throw Error(changed);
        if(replace) startReplacement(active,anchor);
        else show(active,anchor,'link');
        return;
      }
      const prompt=element('p',panel,'Kies een bevestigde passage.');
      let count=0;
      const shown=[];
      for(const source of [active,...all.filter(card=>card!==active)]) {
        if(source.status!=='ready') continue;
        // Historical proof without a chosen function can still be unlinked.
        // A new link or replacement needs the annotator's explicit label.
        const anchors=source.shareable.filter(a=>
          (a.role!=='evidence' || a.tasks?.length) &&
          (source===active || eligible(active,a) && !shown.some(ref=>sameVersion(ref,a.shared))));
        if(!anchors.length) continue;
        element('strong',element('p',panel),source===active ? 'Deze kaart' : source.excerpt);
        for(const anchor of anchors) {
          if(anchor.shared) shown.push(anchor.shared);
          const line=element('p',panel);
          const label=role(source,anchor);
          const sourceLink=passageLink(anchor,label);
          sourceLink.className='annotation-proposal-label';
          line.append(sourceLink,anchor.quote);
          const button=action(panel,source===active ? 'Delen' : 'Hier hergebruiken',()=>show(source,anchor,'link'));
          button.setAttribute('aria-label',button.textContent+' · '+label+' · '+anchor.quote);
          count++;
        }
      }
      if(!count) prompt.textContent='Er zijn nog geen passende passages. Sla eerst een kaart met de gewenste passage op.';
      action(panel,'Annuleren',cancel);
      reveal(prompt);

      function role(source,anchor) {
        const tasks=cardTasks[source.object_type];
        return anchor.tasks?.map(code=>tasks[code].label).join(' · ') || roleLabel(anchor.role);
      }

      function startReplacement(source,anchor) {
        picking={confirm:span=>show(source,anchor,'replace',span)};
        panel.replaceChildren();
        element('p',panel,'Selecteer in de bron de nieuwe passage voor alle gekoppelde kaarten.');
        action(panel,'Annuleren',cancel);
        focusSource();
      }

      function show(source,anchor,kind,replacement) {
        panel.replaceChildren();
        const title=element('p',panel);
        element('strong',title,role(source,anchor)).className='annotation-proposal-label';
        title.append(passageLink(anchor,anchor.quote));
        const sourceRef={...reference(source),index:anchor.index};
        const selected=new Set();
        if(kind==='unlink') selected.add(active);
        if(kind==='replace') {
          const next=element('p',panel);
          element('strong',next,'Nieuwe passage').className='annotation-proposal-label';
          next.append(replacement.quote);
          for(const card of all)
            if(card.shareable.some(a=>sameVersion(a.shared,anchor.shared))) selected.add(card);
        }
        let choices=0;
        if(kind==='link') {
          if(!anchor.shared) selected.add(source);
          if(source!==active) selected.add(active);
          else {
            for(const card of all.filter(card=>card!==active && eligible(card,anchor))) {
              if(!choices++) element('p',panel,'Kies de kaarten die deze passage ook krijgen.');
              const label=element('label',element('p',panel));
              const input=element('input',label);
              input.type='checkbox';
              label.append(' '+card.excerpt);
              input.addEventListener('change',()=>{
                if(input.checked) selected.add(card);
                else selected.delete(card);
                preview();
              });
            }
            if(!choices) element('p',panel,'Geen andere kaarten om te koppelen.');
          }
        }
        const impact=element('div',panel);
        impact.dataset.impact=kind;
        impact.setAttribute('aria-live','polite');
        const buttons=element('div',panel);
        buttons.className='annotation-application-actions';
        const save=action(buttons,titles[kind],()=>{
          if(writing || save.disabled) return;
          const body={snapshot_id:pin.snapshot_id,command_id:crypto.randomUUID(),basis:pin,
            action:kind,source:sourceRef,targets:Array.from(selected,reference)};
          if(replacement) body.replacement=replacement;
          submit(body);
        });
        action(buttons,'Annuleren',cancel);
        function preview() {
          impact.replaceChildren();
          save.disabled=selected.size<(!anchor.shared ? 2 : 1);
          if(save.disabled) return;
          element('strong',element('p',impact),selected.size===1 ? 'Deze kaart verandert' : 'Deze kaarten veranderen');
          const list=element('ul',impact);
          for(const card of selected) element('li',list,card.excerpt);
        }
        preview();
        reveal(title);
      }
    } catch(error) {
      if(!controller.signal.aborted) close(error.message || 'Probeer de kaarten opnieuw te openen.');
    }
  }

  function cancel() {
    close();
    restoreFocus();
  }
  function reveal(node) {
    node.tabIndex=-1;
    node.focus({preventScroll:true});
    node.scrollIntoView({block:'center',behavior:'instant'});
  }

  async function submit(body) {
    if(writing) return;
    if(!matches(basis(),body.basis)) {close(changed);return;}
    writing=true;
    lock(true);
    note.hidden=false;
    note.textContent='Wijziging opslaan…';
    let saved=false;
    try {
      const response=await fetch('/annotations/share',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
      if(!response.ok && response.status<500) {
        const {error}=await response.json().catch(()=>({}));
        note.textContent=error==='annotation_condition_required' ?
          'Een kaart zou de noodzakelijke voorwaarde verliezen. Koppel de voorwaarde op die kaart. Er is niets gewijzigd.' :
          error==='annotation_shared_field_invalid' ?
          'Een handmatig gekoppeld veld zou zijn bron verliezen. Controleer eerst die veldkoppeling.' :
          response.status===409 ? changed : response.status===422 ?
            'Controleer de gekozen passage en kaarten. Er is niets gewijzigd.' : 'Je hebt geen toegang tot deze kaarten.';
        // Preserve the attempted selection for comparison, never resubmit on a fresh basis.
        panel.querySelectorAll('input,button').forEach(control=>control.disabled=true);
        if(response.status===409) element('a',panel,'Opgeslagen versie bekijken').href=location.href;
        action(panel,'Sluiten',cancel);
        reveal(note);
        return;
      }
      if(!response.ok) throw Error();
      const result=await response.json();
      saved=true;
      const pin={...body.basis,generation:result.generation,
        objects_revision:result.entries.at(-1).objects_revision || body.basis.objects_revision};
      const signal=AbortSignal.timeout(30000);
      const [data,page]=await Promise.all([
        read('/annotations/api',{document:pin.snapshot_id},signal),
        read('/annotations/saved-cards',{document:pin.snapshot_id,sharing:true,offset:0,objects_revision:pin.objects_revision},signal),
      ]);
      // The full read uses the complete object revision. The editor can use a compact witness.
      const {objects_revision,...source}=pin;
      if(!matches(page.basis,pin) || !matches(data,source) ||
         result.entries.some(row=>!data.entries.some(item=>matches(item,reference(row))))) throw Error(changed);
      refresh(data,result.entries,pin);
      close('Wijziging opgeslagen.');
    } catch {
      panel.querySelectorAll('input,button').forEach(control=>control.disabled=true);
      note.textContent=saved ? 'Opgeslagen. De kaarten konden niet worden vernieuwd.' :
        'Geen bevestiging ontvangen. Probeer dezelfde wijziging opnieuw.';
      if(saved) element('a',panel,'Werkplek opnieuw openen').href=location.href;
      else action(panel,'Opnieuw proberen',()=>submit(body));
      reveal(note);
    } finally {
      writing=false;
      lock(false);
      if(panel.hidden) restoreFocus();
    }
  }

  return {
    beginRows() {triggers.clear();},
    attach(parent,anchor) {
      if(current().status!=='ready' || anchor.role==='core') return;
      const button=action(parent,'Ook toepassen op andere kennisobjecten',()=>open(null,anchor));
      button.hidden=true;
      button.setAttribute('aria-controls',panel.id);
      triggers.set(anchor,button);
      if(anchor.shared) action(parent,'Nieuwe versie aanwijzen',()=>open(null,anchor,true)).dataset.replaceShared='';
    },
    sync(visible,blocked) {
      host.hidden=!visible;
      disabled=!visible || blocked || !panel.hidden;
      for(const button of el('simple').querySelectorAll('[data-replace-shared]')) button.disabled=disabled || writing;
      available();
    },
    choose() {
      if(disabled || writing) return false;
      open();
      return true;
    },
    close,
    unlink:anchor=>open(anchor),
    get picking() {return !!picking;},
    get writing() {return writing;},
    get open() {return !panel.hidden;},
    cancel,
    replace(span) {
      const choice=picking;
      picking=null;
      renderMenu();
      choice.confirm(span);
    },
  };
}
