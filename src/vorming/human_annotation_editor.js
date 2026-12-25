/* Source references only. Canonical text and object identity belong to the kernel. */
import {bindRange,setRangeTasks} from '/annotations/binding.mjs';
import {installSharing} from '/annotations/sharing.mjs';
// #1060 slice 5: the card is the only way to annotate. The worker selects source text and chooses, in the menu
// next to the selection, where it goes: the statement, what belongs to it, or its evidence. '−' in the card
// removes. Metis derives the meaning; the reviewer confirms it. (Besluit William 2026-11-15: one way to add.)
(async () => {
  'use strict';
  const state = JSON.parse(document.getElementById('annotation-data').textContent);
  const el = id => document.getElementById('annotation-' + id);
  // Record only a click on the corresponding document in this tab. The first
  // confirmed save carries the sample, so opening and closing need no telemetry POST.
  let clickTime = null, opening = null, readyMs = null, firstSelectionMs = null, timingSent = false;
  try {
    const savedClick = sessionStorage.getItem('metis-annotation-click');
    sessionStorage.removeItem('metis-annotation-click');
    const click = savedClick && JSON.parse(savedClick);
    const age = click ? performance.timeOrigin - click.time : -1;
    if (click && ['prepared','preparing','fresh'].includes(click.opening) && click.path === location.pathname + location.search && Number.isFinite(age) && age >= -5 && age < 600000) {
      clickTime = click.time;
      opening = click.opening;
    }
  } catch (_) { /* An unavailable clock or session store does not affect the editor. */ }
  const elapsedFromClick = () => Math.max(0, Math.round(performance.timeOrigin + performance.now() - clickTime));

  const sourceElements = new Map([...document.querySelectorAll('[data-source-block]')].map(node => [node.dataset.sourceBlock,node]));
  const sourceText = new Map((state.anchor_blocks || []).map(block => [block.block_id,block.text]));
  for (const [id,node] of sourceElements) sourceText.set(id,node.textContent);
  state.cardSummaries = new Map();
  const requested = new URLSearchParams(window.location.search).get('annotation');
  // A save from the previous page can commit after the HTML was rendered.
  // Verify the saved card before registering any editing handlers.
  if (requested) {
    try {
      const url = '/annotations/card-basis?' + new URLSearchParams({document: state.snapshot_id,annotation: requested,objects_revision:state.objects_revision});
      const response = await fetch(url, {cache: 'no-store'});
      if (!response.ok) throw new Error();
      const latest = await response.json();
      const revision = state.entries.find(item => item.annotation_id === requested)?.revision;
      if (['generation', 'working_revision_id', 'objects_revision', 'extraction_hash', 'normalization']
          .some(key => latest[key] !== state[key]) || latest.revision !== (revision ?? 0)) {
        location.reload();
        return;
      }
    } catch {
      const retry = document.createElement('a');
      retry.href = location.href;
      retry.textContent = 'Open de annotatie opnieuw';
      el('initializing').replaceChildren('De opgeslagen versie kon niet worden gecontroleerd. ', retry);
      return;
    }
  }
  const fieldContract = state.field_contract;
  const documentCheckHost = el('document-check-host');
  const controls = el('controls');
  const historicalOnly = controls.hasAttribute('data-annotation-history-only');
  const workplace = controls.closest('.annotation-workplace');
  const inDocumentCheck = () => workplace.dataset.annotationMode === 'controle';
  function focusDocumentCheck() {
    const heading=el('document-check-title');
    if(!heading) return;
    heading.focus({preventScroll:true});
    heading.scrollIntoView({block:'center',behavior:'instant'});
    // A late refresh can still change the layout above the heading.
    // Keep the focused heading in view until the person acts, at most briefly.
    const keep=()=>{
      const current=el('document-check-title');
      if(!current || document.activeElement!==current) return;
      const box=current.getBoundingClientRect();
      if(box.top<0 || box.bottom>innerHeight) current.scrollIntoView({block:'center',behavior:'instant'});
    };
    const observer=new ResizeObserver(keep);
    observer.observe(document.body);
    const events=['pointerdown','keydown','wheel','touchstart'];
    const stop=()=>{observer.disconnect();events.forEach(type=>removeEventListener(type,stop,true));};
    events.forEach(type=>addEventListener(type,stop,true));
    setTimeout(stop,2000);
  }
  const clone = value => JSON.parse(JSON.stringify(value));
  const APPLICATION_ROLES = [
    ['population', 'Voor wie?'],
    ['scope', 'In welke situatie?'],
    ['condition', 'Onder welke voorwaarde?'],
  ];
  const applicationRoles = new Set(APPLICATION_ROLES.map(([role])=>role));
  const EXTRA_ROLES = [
    ['exception', 'Uitzondering'],
    ['context', 'Aanvullende context'],
    ['evidence', 'Onderbouwing'],
    ['strength_label', 'Sterktelabel'],
  ];
  const ROLE_LABELS = Object.fromEntries([
    ['core', 'Uitspraak'], ...APPLICATION_ROLES, ...EXTRA_ROLES,
  ]);
  const HELP = {
    core: ['Wijs aan wat de bron vaststelt, uitlegt of aanbeveelt.'],
    type: ['Het soort zegt wat voor uitspraak dit is, bijvoorbeeld een aanbeveling of een definitie. Metis stelt het voor; de reviewer controleert het.'],
    population: ['Wijs de personen of groep aan over wie de uitspraak gaat. Dit mag een deel van de uitspraak zijn.'],
    scope: ['Wijs de zorgomgeving of werksituatie aan waarvoor de uitspraak geldt.'],
    condition: ['Wijs aan wat het geval moet zijn voordat de uitspraak geldt.'],
    exception: ['Wijs aan in welk geval iets anders geldt en wat de bron voor dat geval zegt, als ze dat vermeldt.'],
    context: ['Wijs aan wat nodig is om de uitspraak te begrijpen of uit te voeren, bijvoorbeeld een lijst, definitie of tabelkop.'],
    strength_label: ['Wijs alleen de sterkteaanduiding aan die direct bij deze aanbeveling staat.'],
    criteria: ['Wijs de klinische kenmerken aan die bij deze bevinding horen. Houd de aanhef en de bijbehorende lijst bij elkaar.'],
    certainty: ['Wijs de bewijskracht bij deze uitkomstmaat aan. Controleer in een tabel de rij en de kolom. Een sterktelabel bij een advies hoort hier niet.'],
    evidence: ['Wijs de redenen of het bewijs voor de uitspraak aan. Een onderzoeksvraag of oproep tot vervolgonderzoek geeft op zichzelf geen onderbouwing.'],
  };
  const DEFINITION_HELP = {
    core: ['Wijs het begrip en de volledige omschrijving aan. Staan ze apart? Voeg elk deel in leesvolgorde toe aan Uitspraak.'],
    condition: ['Wijs de kenmerken of criteria aan die bepalen wat wel of niet onder dit begrip valt.'],
    context: ['Wijs tekst aan die je nodig hebt om deze omschrijving te begrijpen, zoals een lijstinleiding.'],
  };
  const FINDING_HELP = {
    core: ['Wijs de volledige bevinding aan. Neem de groep, vergelijking, uitkomst en onzekerheid over zoals ze in de bron staan.',
      'Dient de tekst alleen als reden voor een aanbeveling? Koppel hem dan als onderbouwing bij die aanbeveling.'],
    evidence: ['Kies Wetenschappelijke onderbouwing voor onderzoeksresultaten of Deskundigenoordeel voor een oordeel van experts. Wijs de bewijskracht apart aan.'],
  };
  const helpOpen=new Set();
  const savedRows=new Map();
  const savedBindings=state.object_bindings || {},buildPhase=state.current_build;
  // Signals a worker can act on, shown in the row they are about.
  const leaning=new Set(['supported_object_missing','condition_target_missing','exception_target_missing','annotation_relation_target_missing','no_independent_claim']);
  const broken=new Set(['incomplete_sentence','recommendation_core_incomplete']);
  const LOST_SELECTION='Wijs één bereik binnen een tekstblok aan. Voeg een volgende alinea afzonderlijk toe.';

  // The card's state. Nothing here is a form field: the kernel stores what flush() sends.
  let entry, selected=null, dirty=0, committed=0, timer, running=null, retryRequest=null, retryVersion=0, saveIssue=null;
  let readAfterSelection=false;
  let selectingFromSource=false, lostSelection='';
  let check=null, checking=false, finalizing=false, saving=false, deriving=false;
  let confirmingDiscard=false, discarding=false;
  // #1258: Metis' proposal for the Toepassing rows, only on request. Nothing is stored until the worker accepts it.
  const APP_ROLES=new Set(['population','scope','condition','exception','context','evidence']);
  let appProposals=[], appRequest=null, appNote='', appAnswers={accepted:{},declined:{}};
  const documentPanel=el('document-context');
  // Only guideline cards have a question. The question steers requests, never the saved source text.
  const question=el('question');
  function showQuestion(value) {
    for(const input of question.elements) input.checked=input.value===value;
  }
  const focusQuestion=()=>question.querySelector('input:enabled')?.focus();
  const findingTasks=state.card_tasks?.factual_finding;
  const finding=()=>entry?.object_type==='factual_finding' && !!findingTasks;
  const questionTasks=()=>state.card_tasks?.[entry.object_type];
  const vocabulary=Object.assign({},...Object.values(state.card_tasks || {}));
  const fieldSearches=new Map();
  // Repeated searches on this statement respect the annotator's earlier decisions.
  const rejectedFields=new Set();
  const proposalKey=p=>JSON.stringify([p.task,p.block_id,p.start,p.end]);
  const searching=()=>[...fieldSearches.values()].some(field=>field.controller);
  const questionRequest=()=>question ? {question:entry.object_type} : {};
  const definitionTask=()=>questionTasks()?.K11;
  const roleLabel=role=>role==='condition' && definitionTask() ? definitionTask().label : ROLE_LABELS[role] || ROLE_LABELS.context;
  // Additional context is always available by hand, even without a search task.
  const supportsRole=role=>role==='context' || !questionTasks() || Object.values(questionTasks()).some(task=>task.role===role);
  const hasDefinition=()=>entry.field_evidence?.defined_term?.span && entry.field_evidence?.definiens_span?.span;
  const needsBoundary=()=>hasDefinition() && !entry.field_evidence.condition_span?.span &&
    !entry.field_evidence.condition_span?.core && !entry.ranges.some(span=>span.role==='condition');
  const needsQuestion=()=>question && !entry.object_type && !entry.disposition;
  // In Documentcontrole a drag first reveals the hidden card. Nothing is saved before the choice.
  let checkSelection=null;
  const documentLabels={population:'Doelpopulatie',scope:'Setting',exception:'Algemene uitsluitingen'};
  const documentFields=new Map();
  let contextLoaded=!documentPanel || historicalOnly;
  let confirmedContext=false;
  const inherited=anchor=>entry.document_links?.some(link=>link.accepted && sameRole(link,anchor));
  const currentContext=anchor=>entry.document_links?.some(link=>link.accepted &&
    link.revision===documentFields.get(anchor.role)?.revision && sameRole(link,anchor));
  const guidedCard=()=>confirmedContext && !!questionTasks() && !entry.disposition;

  // Pin exact confirmed source ranges in the ordinary card command. Specific
  // evidence replaces only its role. Earlier decisions on old cards stay pinned.
  function reconcileContext() {
    if(!confirmedContext || !questionTasks() || entry.disposition || !hasCore() || built()) return;
    for(const {role,revision,ranges} of documentFields.values()) {
      if(!ranges.length) continue;
      const existing=entry.ranges.filter(a=>a.role===role);
      const local=existing.filter(a=>!inherited(a));
      const links=(entry.document_links || []).filter(link=>link.role===role);
      if(links.some(link=>link.revision!==revision || !link.accepted)) continue;
      if(local.length) {
        for(const span of existing.filter(inherited)) {
          entry.ranges.splice(entry.ranges.indexOf(span),1);
          clearDependentFields(span);
        }
        if(links.length) entry.document_links=entry.document_links.filter(link=>link.role!==role);
        continue;
      }
      for(const span of ranges) {
        if(existing.some(a=>sameRole(a,span))) continue;
        const {block_id,start,end}=span;
        entry.ranges.push({...span,relationship_id:linkId(span),evidence_function:null});
        (entry.document_links ||= []).push({block_id,start,end,role,revision,accepted:true});
      }
    }
  }
  let firstStep=controls.hasAttribute('data-document-step');
  let confirming=false;
  let selectingDocument=false,documentSelection=null;
  const sameSpan=(a,b)=>a.block_id===b.block_id && a.start===b.start && a.end===b.end;
  const sameRole=(a,b)=>a.role===b.role && sameSpan(a,b);
  const contains=(outer,inner)=>outer.block_id===inner.block_id && outer.start<=inner.start && outer.end>=inner.end;
  // Keep the original reading order if a removed statement fragment is selected again on this card.
  const rangeOrder=new Map();
  function rememberOrder() {
    for(const span of entry.ranges) {
      const key=linkId(span);
      if(!rangeOrder.has(key)) rangeOrder.set(key,rangeOrder.size);
    }
  }
  // A selection made while Metis reads waits in 'queued'. The menu stands at the selection; 'menuClosed' says the
  // worker closed it for this selection.
  // #1060 slice 4: a proposal is answered with + or −, never by ignoring it; 'asked' says saving met an open one.
  let handoff=null;
  let queued=null, asked=false, menuClosed=false;
  // Besluit William 2026-11-14: switching the kind back restores Metis' proposal for that kind, for this statement.
  const kindMemory={};

  // #1067: the kind row stays mounted while it is shown. Moving or re-inserting the control would drop its focus and
  // close an open choice, so the other rows are rebuilt around it.
  const kindBox=document.createElement('div'),kindSelect=document.createElement('select');
  if(!question) {
    const label=document.createElement('label');
    kindBox.id='annotation-simple-type';kindBox.className='annotation-type-row';
    kindSelect.id='annotation-simple-type-select';label.htmlFor=kindSelect.id;label.className='sr-only';label.textContent='Soort uitspraak';
    kindSelect.add(new Option('Kies het soort',''));
    for(const kind of state.kinds) kindSelect.add(new Option(kind.label,kind.value));
    kindSelect.addEventListener('change',()=>{setKind(kindSelect.value);});
    kindBox.append(label,kindSelect);
  }
  const typeDt=document.createElement('dt'),typeDd=document.createElement('dd');
  typeDt.dataset.row=typeDd.dataset.row='type';

  const hasCore = () => entry.ranges.some(a => a.role==='core');
  const built = () => state.object_bindings?.[entry.annotation_id];
  const checkIsCurrent = () => check && dirty===committed && check.annotation_id===entry.annotation_id &&
    check.revision===entry.revision && check.basis.snapshot_id===state.snapshot_id &&
    check.basis.working_revision_id===state.working_revision_id && check.basis.normalization===state.normalization &&
    check.basis.generation===state.generation &&
    check.basis.extraction_hash===state.extraction_hash && check.basis.objects_revision===state.objects_revision;
  const openProposals = () => checkIsCurrent() ? check.proposals || [] : [];
  const linkId = a => a.relationship_id || 'link-v1:'+JSON.stringify([entry.annotation_id,a.role,a.block_id,a.start,a.end]);
  const literal = span => {
    const text=sourceText.get(span.block_id);
    // A confirmed document passage may be outside all loaded reading windows.
    return text === undefined ? span.quote || entry.ranges.find(a=>sameSpan(a,span))?.quote || '' :
      Array.from(text).slice(span.start,span.end).join('');
  };
  const status = text => { el('status').textContent = saveIssue ? 'Opslaan mislukt. '+saveIssue.message : text; };
  // A built object is not in the document check any more: its card speaks of the object, not the phase.
  const loadedStatus = () => built() ? (built().pending ? 'Aanpassing opgeslagen, nog niet opnieuw gebouwd.' : 'Opgebouwd kennisobject.') :
    entry.revision ? entry.status==='ready' ? 'Klaar voor documentcontrole en opgeslagen.' : 'Concept opgeslagen.' : 'Nieuwe annotatie. Nog niets opgeslagen.';
  const parameters = new URLSearchParams(location.search);
  let lastSource = null, leaving = false, meaningRequest = null;
  function anchorId(hash) {
    try {return decodeURIComponent(hash.slice(1));} catch {return '';}
  }
  function sourcePosition() {
    if(lastSource) return lastSource;
    const hashBlock=anchorId(location.hash);
    const requestedBlock=parameters.get('block');
    if(sourceElements.has(hashBlock) && hashBlock!==requestedBlock) return {block_id:hashBlock};
    if(requestedBlock) return {block_id:requestedBlock, start:parameters.get('start'), end:parameters.get('end')};
    return entry?.pending_range || entry?.ranges.find(range=>range.role==='core') || {block_id:sourceElements.keys().next().value};
  }
  function place(url, source) {
    if(!source?.block_id) return;
    url.searchParams.set('block',source.block_id);
    for(const key of ['start','end']) {
      if(source[key]!=null && /^\d+$/.test(String(source[key]))) url.searchParams.set(key,source[key]);
      else url.searchParams.delete(key);
    }
  }
  function readerUrl(source=sourcePosition(), focus='') {
    const url=new URL('/annotations',location.origin);
    url.searchParams.set('document',state.snapshot_id);
    url.searchParams.set('view','source');
    place(url,source);
    url.hash=focus || source?.block_id || '';
    return url;
  }
  function cardReturn() {
    if(entry?.annotation_id===requested && state.card_return) return new URL(state.card_return,location.origin);
    const url=readerUrl();
    if(inDocumentCheck()) url.searchParams.set('overview','true');
    return url;
  }
  function cardUrl(id,back,focus) {
    const url=new URL('/annotations',location.origin);
    url.searchParams.set('document',state.snapshot_id);
    url.searchParams.set('annotation',id);
    if(back.searchParams.get('overview')==='true') url.searchParams.set('overview','true');
    place(url,focus);
    url.searchParams.set('back',back.pathname+back.search+back.hash);
    url.hash='annotation-controls';
    return url;
  }
  async function leaveFor(destination) {
    if(leaving || saving || finalizing || withdrawing) return;
    leaving=true;
    meaningRequest?.abort();
    if(queued) {const pending=queued;queued=null;captureSelection(pending,true);}
    try {
      await flush();
      location.assign(destination);
    } catch(error) {
      leaving=false;
      renderCard();
      status(error.message+' Je werk blijft op deze kaart.');
    }
  }
  function ordinaryClick(event) {
    return event.button===0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
  }
  function documentCheckUrl() {
    const url=new URL(location.href);
    if(state.selection_types && !inDocumentCheck()) {
      const finish=readerUrl();
      finish.searchParams.set('overview','true');
      finish.searchParams.set('finish','true');
      finish.hash='';
      return finish;
    }
    url.searchParams.set('overview','true');
    place(url,sourcePosition());
    url.hash='annotation-document-check-title';
    return url;
  }
  function setEntryUrl(id) {
    const url=new URL(location.href);
    if(id) url.searchParams.set('annotation',id);
    else {url.searchParams.delete('annotation');url.searchParams.delete('back');}
    history.replaceState(history.state,'',url);
    const checkLink=documentCheckHost.querySelector('[data-open-document-check], [data-reload-document-check]');
    if(checkLink) checkLink.href=documentCheckUrl();
  }

  // The meaning parts a kind has: the kernel binds exactly these, and a kind keeps no others.
  function relevantFields(kind) {
    const relevant=new Set(['subject_span','predicate_span',...(fieldContract.type_fields[kind] || [])]);
    if(kind==='recommendation' || kind==='factual_finding')
      for(const field of ['actor_span','target_group_span','scope_span','condition_span']) relevant.add(field);
    if(kind==='definition' && entry.ranges.some(span=>span.role==='condition')) relevant.add('condition_span');
    return relevant;
  }
  function resetFields() {
    entry.field_evidence ||= Object.fromEntries(fieldContract.fields.map(f => [f,{span:null,missing_reason:'uncertain'}]));
    for(const field of Object.values(fieldContract.type_core_fields))
      if(entry.field_evidence[field]?.core) entry.field_evidence[field]={span:null,missing_reason:'uncertain'};
    // Parts of another kind would be stored and built unseen; switching back restores them from kindMemory only.
    const relevant=relevantFields(entry.object_type);
    for(const field of fieldContract.fields)
      if(field!=='type_evidence_spans' && !relevant.has(field)) entry.field_evidence[field]={span:null,missing_reason:'uncertain'};
    entry.field_evidence.type_evidence_spans={core:true};
    const core=fieldContract.type_core_fields[entry.object_type];
    if(core) entry.field_evidence[core]={core:true};
    if(entry.object_type!=='recommendation') {
      entry.recommendation_semantics=null;
      delete entry.recommendation_strength_label;
    }
  }
  // A meaning reference that lay only inside a removed range no longer has a source.
  function clearDependentFields(removed) {
    // The field a role binds stays only while a range of that same role still covers it.
    const owned=fieldContract.context_bindings?.[removed.role];
    for(const [field,evidence] of Object.entries(entry.field_evidence || {})) {
      if(!evidence.span || !contains(removed,evidence.span)) continue;
      const keepers=field===owned ? entry.ranges.filter(range=>range.role===removed.role) : entry.ranges;
      if(!keepers.some(range=>contains(range,evidence.span)))
        entry.field_evidence[field]={span:null,missing_reason:'uncertain'};
    }
  }
  // A proposal or remembered type owns its core fields. Context can have changed independently.
  function keepLinkedFields(fields) {
    for(const [role,field] of Object.entries(fieldContract.context_bindings)) {
      if(fields[field]?.core) continue;
      const current=entry.field_evidence[field]?.span,previous=fields[field]?.span;
      const owns=span=>span.role===role;
      if((!definitionTask() || supportsRole(role)) && current && entry.ranges.some(span=>owns(span) && sameSpan(span,current)))
        fields[field]=clone(entry.field_evidence[field]);
      else if(previous && !entry.ranges.some(span=>(owns(span) || span.role==='core') && contains(span,previous)))
        fields[field]={span:null,missing_reason:'uncertain'};
    }
    return fields;
  }

  // Bind the selected source range using its existing annotation role.
  function bindAs(role,task,keepSelection=false) {
    try {
      // What the card links belongs; '−' simply removes it. Evidence supports the statement.
      entry=bindRange(entry,selected,{role,task,vocabulary,evidenceFunction:'supported_by'},fieldContract).entry;
      if(task) clearFieldSearch(task);
      if(role==='evidence') entry.evidence_not_applicable=false;
      if(role===definitionTask()?.role) clearApplicationProposals();
      // #1258: proposals belong to the statement they were made for; a changed statement drops them.
      if(role==='core') {
        rejectedFields.clear();
        if(questionTasks()) {
          if(rangeOrder.has(linkId(entry.ranges.at(-1)))) {
            rememberOrder();
            entry.ranges.sort((a,b)=>rangeOrder.get(linkId(a))-rangeOrder.get(linkId(b)));
          }
          entry.recommendation_semantics=null;
        }
        resetFields();clearApplicationProposals();
      }
    } catch(error) {status(error.message);return;}
    if(!keepSelection) window.getSelection().removeAllRanges();
    selected=null;entry.pending_range=null;lostSelection='';
    change();render();
  }
  // A manual binding identifies words inside the statement. It must not
  // append the same text as another fragment or become a context link.
  function canBindDefinition(field,span) {
    if(!definitionTask() || selectingDocument || !span || entry.disposition) return false;
    const fields=entry.field_evidence;
    if(!fields || (hasDefinition() && fields.subject_span?.span)) return false;
    if(!entry.ranges.some(a=>a.role==='core' && contains(a,span))) return false;
    const other=fields[field==='defined_term' ? 'definiens_span' : 'defined_term']?.span;
    if(!other) return field==='defined_term';
    return other.block_id!==span.block_id || other.end<=span.start || span.end<=other.start;
  }
  async function useAs(kind,task) {
    if(!selected || finalizing || deriving) return;
    if(kind==='core') {bindAs('core');if(selected) return;await derive();return;}
    if(kind==='defined_term' || kind==='definiens_span') {
      if(!canBindDefinition(kind,selected)) return;
      const {block_id,start,end}=selected;
      clearApplicationProposals();
      readAfterSelection=false;
      entry.field_evidence[kind]={span:{block_id,start,end},missing_reason:null};
      selected=null;entry.pending_range=null;
      window.getSelection().removeAllRanges();
      change();render();await runCheck();return;
    }
    if(kind==='strength_label') {
      clearFieldSearch('K07');
      entry.recommendation_strength_label={...selected};
      selected=null;entry.pending_range=null;
      window.getSelection().removeAllRanges();
      change();render();await runCheck();return;
    }
    bindAs(kind,task);
    await runCheck();
  }
  // The menu next to the selection: the selection goes where the worker chooses. Without a statement it can only
  // become the statement; with one, 'Uitspraak' adds the next piece of it.
  function add(kind,task) {
    (async()=>{
      if(handoff && kind==='core' && !finalizing && !deriving) {
        selected=handoff;handoff=null;
      }
      if(finalizing || deriving || !selected) return;
      if(task && questionTasks()?.[task]?.role!==kind) return;
      await useAs(hasCore() ? kind : 'core',task);
    })().catch(()=>{});
  }
  function onSelection() {
    // A selection alone is already the statement: check it so Metis can propose what belongs to it.
    renderCard();
    if(!hasCore()) runCheck();
  }
  function removeRange(anchor,task) {
    const index=entry.ranges.indexOf(anchor);if(index<0) return;
    if(task) clearFieldSearch(task);
    if(task && anchor.tasks.length>1) {
      setRangeTasks(anchor,anchor.tasks.filter(code=>code!==task),vocabulary);
      change();render();runCheck();return;
    }
    entry.ranges.splice(index,1);clearDependentFields(anchor);
    if(entry.document_links) entry.document_links=entry.document_links.filter(link=>!link.accepted || !sameRole(link,anchor));
    // '−' means: this does not belong. For a list introduction that is the answer to Metis' proposal.
    if(anchor.role==='list_introduction') decline(anchor);
    change();render();runCheck();
  }
  function decline(span) {
    const same=row=>['block_id','start','end'].every(key=>row[key]===span[key]);
    entry.declined_context=(entry.declined_context || []).filter(row=>!same(row));
    entry.declined_context.push({block_id:span.block_id,start:span.start,end:span.end,quote:span.quote});
  }
  async function answerProposal(proposal,add) {
    if(finalizing || deriving) return;
    asked=false;
    // The selection is the statement; answering the proposal commits it first.
    if(!hasCore() && selected) {await useAs('core');if(!hasCore()) return;}
    if(add) {
      try {entry=bindRange(entry,proposal,{role:'list_introduction',evidenceFunction:null},fieldContract).entry;}
      catch(error) {status(error.message);return;}
    } else decline(proposal);
    change();render();runCheck();
  }
  // Removing a piece changes the statement: what Metis derived from it no longer holds.
  // Removing the last piece removes the object itself, so no empty draft is left to block the document.
  function removeStatement(anchor) {
    rejectedFields.clear();
    const rest=anchor ? entry.ranges.filter(a=>a.role==='core' && a!==anchor) : [];
    if(!rest.length && !built()) {discardObject().catch(()=>{});return;}
    clearApplicationProposals();
    if(question) rememberOrder();
    entry.ranges=entry.ranges.filter(a=>anchor ? a!==anchor : a.role!=='core');
    if(question) {
      if(anchor) clearDependentFields(anchor);
      entry.recommendation_semantics=null;
    } else {
      entry.object_type=null;entry.field_evidence=null;
    }
    resetFields();change();render();
    if(hasCore()) derive().catch(()=>{});
  }
  // #1256: deleting a card asks once, in the card itself; the safe answer has the focus.
  function askDiscard(open) {
    confirmingDiscard=open;renderCard();
    (open ? el('discard-no') : el('discard-card'))?.focus();
  }
  el('discard-card').addEventListener('click',()=>askDiscard(true));
  el('discard-no').addEventListener('click',()=>askDiscard(false));
  // Escape cancels wherever the focus went while the question is open; a handler that already used it wins.
  document.addEventListener('keydown',event=>{
    if(confirmingDiscard && event.key==='Escape' && !event.defaultPrevented) {event.preventDefault();askDiscard(false);}
  });
  el('discard-yes').addEventListener('click',async()=>{
    if(saving || finalizing || deriving) return;
    // The answer is given: the question leaves at once, also when the save then fails and only the retry remains.
    confirmingDiscard=false;renderCard();
    await discardObject();
    if(!entry.revision && !hasCore()) el('simple-heading').focus();
  });
  // ---- #1258: Toepassing automatisch invullen. The worker's own selection stays the ordinary way to fill the rows.
  function needsTask(code) {
    const task=questionTasks()?.[code];
    if(!task) return false;
    if(code==='K11') return needsBoundary();
    if(code==='K07') return !entry.recommendation_strength_label && !entry.recommendation_semantics?.strength_evidence;
    const name=task.role==='exception' ? 'exception_span' : fieldContract.context_bindings[task.role];
    const field=entry.field_evidence?.[name];
    if(field?.core || field?.span && entry.ranges.some(span=>span.role==='core' && contains(span,field.span))) return false;
    return !entry.ranges.some(span=>{
      if(span.role!==task.role) return false;
      if(span.tasks) return span.tasks.includes(code);
      if(inherited(span)) return true;
      return !['context','evidence'].includes(span.role);
    });
  }
  function clearFieldSearch(code) {
    fieldSearches.get(code)?.controller?.abort();
    fieldSearches.delete(code);
    appProposals=appProposals.filter(proposal=>proposal.task!==code);
  }
  function clearApplicationProposals() {
    appRequest?.abort();appRequest=null;
    for(const code of fieldSearches.keys()) clearFieldSearch(code);
    sendApplicationAnswers();
    appProposals=[];appNote='';
  }
  // All searches start from a saved draft. Only the affected search is invalidated
  // by a field edit. A save for a different field may have advanced the revision.
  async function searchField(code) {
    if(!needsTask(code) || fieldSearches.get(code)?.controller) return;
    const controller=new AbortController(),field={controller};
    fieldSearches.set(code,field);
    const current=()=>fieldSearches.get(code)===field;
    let deadline;
    try {
      await flush();
      if(!current()) return;
      const {annotation_id,revision}=entry,basis=suggestionBasis();
      const body={snapshot_id:state.snapshot_id,annotation_id,revision,basis,...questionRequest(),task:code};
      deadline=setTimeout(()=>controller.abort(),55000);
      const response=await fetch('/annotations/application-proposal',{method:'POST',
        headers:{'Content-Type':'application/json'},signal:controller.signal,body:JSON.stringify(body)});
      const data=await response.json();
      if(!current()) return;
      if(!response.ok || data.task!==code || data.annotation_id!==annotation_id || data.revision!==revision ||
         Object.keys(basis).some(key=>data.basis?.[key]!==basis[key]) ||
         !['found','empty','uncertain'].includes(data.status)) throw Error();
      if(!needsTask(code) || entry.annotation_id!==annotation_id || questionRequest().question!==body.question ||
         ['snapshot_id','working_revision_id','extraction_hash','normalization'].some(key=>state[key]!==basis[key])) return;
      const {role}=questionTasks()[code];
      field.status=data.status;
      if(data.status==='found') {
        const valid=data.proposals.filter(p=>p.task===code && p.role===role &&
          Number.isInteger(p.start) && Number.isInteger(p.end) && p.start>=0 && p.end>p.start &&
          typeof p.block_id==='string' && typeof p.quote==='string' && Array.from(p.quote).length===p.end-p.start &&
          literal(p)===p.quote && !entry.ranges.some(a=>a.role==='core' && contains(a,p)));
        if(!valid.length) throw Error();
        for(const p of valid) {
          if(rejectedFields.has(proposalKey(p)) || documentFields.get(role)?.ranges.some(span=>sameSpan(p,span)) ||
             entry.ranges.some(span=>sameRole(p,span) && (span.shared || !span.tasks)) ||
             appProposals.some(span=>span.task===code && sameSpan(span,p))) continue;
          appProposals.push(p);
        }
        if(!appProposals.some(p=>p.task===code)) field.status='empty';
      }
    } catch {
      if(current()) field.status='failed';
    } finally {
      clearTimeout(deadline);
      if(current()) {field.controller=null;render();}
    }
  }
  function applicationActions() {
    const dd=document.createElement('dd'),note=document.createElement('p');
    dd.className='annotation-application-actions';dd.dataset.row='application';
    const button=(text,run,primary)=>{const b=document.createElement('button');b.type='button';b.className=primary ? 'btn-secondary annotation-application-fill' : 'btn-secondary';b.textContent=text;b.disabled=deriving || finalizing || saving;b.addEventListener('click',run);dd.append(b);return b;};
    if(appRequest) {note.textContent='Metis zoekt voorstellen in deze sectie…';note.setAttribute('role','status');dd.append(note);return dd;}
    const message=text=>{const p=document.createElement('p');p.setAttribute('role','status');p.textContent=text;dd.append(p);};
    if(searching()) message('Metis zoekt nog. Je kunt ondertussen zelf tekst aanwijzen.');
    const uncertain=[];
    for(const [code,field] of fieldSearches) {
      const label=questionTasks()[code].label;
      if(field.status==='uncertain') uncertain.push(label);
      if(field.status==='failed') {
        message('Zoeken naar ‘'+label+'’ is mislukt.');
        button(label+' opnieuw zoeken',()=>{searchField(code);renderCard();});
      }
    }
    if(uncertain.length) message('Geen eenduidige passage voor '+uncertain.join(', ')+'. Wijs de tekst zo nodig zelf aan.');
    if(appProposals.length) {
      note.textContent=appProposals.length===1 ? '1 voorstel van Metis. Neem het over met + of wijs het af met −.' :
        appProposals.length+' voorstellen van Metis. Beoordeel ze per rij met + en −, of in één keer.';
      dd.append(note);
      button('Alles accepteren',()=>answerAllApplication(true)).id='annotation-application-accept-all';
      button('Weigeren',()=>answerAllApplication(false)).id='annotation-application-decline-all';
      return dd;
    }
    if(searching()) return dd;
    if(fieldSearches.size && [...fieldSearches.values()].every(field=>field.status==='empty'))
      message(definitionTask() ? 'Metis vond hier geen afbakening. Wijs die zo nodig zelf aan in de bron.' : 'Geen passage gevonden. Wijs de tekst zo nodig zelf aan.');
    if(!guidedCard() && entry.revision>0 && !built() && !entry.disposition && (!question || Object.keys(questionTasks() || {}).some(needsTask)))
      button((definitionTask()?.label || 'Toepassing')+' automatisch invullen',()=>{proposeApplication().catch(()=>{});},true).id='annotation-application-fill';
    if(appNote) {note.textContent=appNote;note.setAttribute('role','status');dd.append(note);}
    return dd;
  }
  function proposalLine(dd,proposal,origin,acceptLabel,declineLabel,answer) {
    const div=document.createElement('div'),text=document.createElement('p'),name=document.createElement('span'),quote=document.createElement('span'),signs=document.createElement('span');
    div.className='annotation-line annotation-proposal';name.className='annotation-proposal-label';name.append(origin);
    quote.textContent=proposal.quote;text.append(name,quote);signs.className='annotation-signs';
    const sign=(glyph,title,accept)=>{const b=document.createElement('button');b.type='button';b.className='annotation-sign';b.textContent=glyph;b.setAttribute('aria-label',title);b.title=title;b.addEventListener('click',()=>answer(accept));signs.append(b);return b;};
    div.append(text,signs);dd.append(div);
    return [sign('+',acceptLabel+': '+proposal.quote,true),sign('−',declineLabel+': '+proposal.quote,false)];
  }
  const proposalFor=new WeakMap();
  function applicationLine(dd,label,proposal) {
    const task=questionTasks()?.[proposal.task];
    const origin=task ? passageLink(proposal,'Voorstel van Metis · '+task.label) : 'Voorstel van Metis';
    if(task) label=task.label;
    const [yes,no]=proposalLine(dd,proposal,origin,'Overnemen bij '+label,'Afwijzen, hoort niet bij '+label,
      accept=>answerApplication([proposal],accept));
    proposalFor.set(yes,proposal);
    yes.dataset.application='accept';no.dataset.application='decline';
  }
  async function proposeApplication() {
    if(appRequest || searching() || !hasCore() || built() || entry.disposition || deriving || finalizing) return;
    if(question) {
      if(!questionTasks()) return;
      clearApplicationProposals();
      for(const code of Object.keys(questionTasks())) searchField(code);
      renderCard();return;
    }
    const controller=new AbortController(),deadline=setTimeout(()=>controller.abort(),55000);
    appRequest=controller;appNote='';renderCard();
    try {
      await flush();
      if(appRequest!==controller) return;
      const id=entry.annotation_id,revision=entry.revision,version=dirty,basis=suggestionBasis();
      const response=await fetch('/annotations/application-proposal',{method:'POST',headers:{'Content-Type':'application/json'},
        signal:controller.signal,body:JSON.stringify({snapshot_id:state.snapshot_id,annotation_id:id,revision,basis})});
      const data=await response.json();
      if(!response.ok) throw Error(data.error==='annotation_suggestion_stale' ? 'Je kaart is intussen gewijzigd.' : data.message || 'Het voorstel kon niet worden gemaakt.');
      if(appRequest!==controller) return;
      if(entry.annotation_id!==id || entry.revision!==revision || dirty!==version || data.annotation_id!==id || data.revision!==revision)
        throw Error('Je kaart is intussen gewijzigd.');
      appProposals=data.proposals.filter(p=>!documentFields.get(p.role)?.ranges.some(span=>sameSpan(p,span)));
      appNote=appProposals.length ? '' : 'Metis vond in deze sectie niets om voor te stellen. Vul de Toepassing zelf in.';
    } catch(error) {
      if(appRequest!==controller) return;
      appNote=(error.name==='AbortError' ? 'Het voorstel duurde te lang.' : error.message)+' Je kunt de Toepassing zelf invullen.';
    } finally {
      clearTimeout(deadline);
      if(appRequest===controller) {appRequest=null;render();}
    }
  }
  function answerApplication(chosen,accept) {
    if(finalizing || saving || deriving) return;
    let added=false,stale=0;
    const overlaps=(a,b)=>a.block_id===b.block_id && a.start<b.end && b.start<a.end;
    for(const proposal of chosen) {
      if(!appProposals.includes(proposal)) continue;
      appProposals=appProposals.filter(p=>p!==proposal);
      // Checked again against the card as it is now: text linked by hand meanwhile is never added a second time.
      if(accept && !proposal.task && entry.ranges.some(range=>overlaps(range,proposal))) {stale+=1;continue;}
      if(accept) {
        const {role,task}=proposal;
        if(role==='strength_label') {
          if(entry.recommendation_strength_label) {stale+=1;continue;}
          const {block_id,start,end,quote}=proposal;
          entry.recommendation_strength_label={block_id,start,end,quote};
        } else {
          const pending=entry.pending_range;
          try {entry=bindRange(entry,proposal,{role,task,vocabulary,evidenceFunction:'supported_by'},fieldContract).entry;}
          catch(error) {status(error.message);continue;}
          entry.pending_range=pending;
          if(role==='evidence') entry.evidence_not_applicable=false;
        }
        added=true;
      }
      if(!accept && proposal.task) rejectedFields.add(proposalKey(proposal));
      const bucket=accept ? appAnswers.accepted : appAnswers.declined;
      bucket[proposal.role]=(bucket[proposal.role] || 0)+1;
      if(proposal.task) {
        appAnswers.tasks ??= {};
        const counts=appAnswers.tasks[proposal.task] ??= {accepted:0,declined:0};
        counts[accept ? 'accepted' : 'declined']++;
      }
    }
    if(!appProposals.length) sendApplicationAnswers();
    if(added) {change();render();runCheck();} else render();
    if(stale) status(stale===1 ? 'Eén voorstel is niet overgenomen: die tekst staat al op de kaart.' : stale+' voorstellen zijn niet overgenomen: die tekst staat al op de kaart.');
  }
  function answerAllApplication(accept) {answerApplication([...appProposals],accept);}
  function sendApplicationAnswers() {
    const body=appAnswers;appAnswers={accepted:{},declined:{}};
    if(!Object.keys(body.accepted).length && !Object.keys(body.declined).length) return;
    // Optional counters never block a save. No content or identifiers in the diagnostic.
    const missed=()=>console.warn('annotation_application_answer_delivery_failed');
    fetch('/annotations/application-proposal/answer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
      .then(response=>{if(!response.ok) missed();},missed);
  }
  function finishDiscard() {
    load('');status(needsQuestion() ? 'Weggehaald.' : 'Weggehaald. Selecteer de volgende uitspraak.');
  }
  async function discardObject() {
    queued=null;
    try {
      // A save whose answer is still unknown may already be stored. Wait for a running save and replay a failed one
      // (same command, so the kernel answers with what it stored) before deciding whether there is anything to withdraw.
      // If the replay fails too, the card and its error stay; nothing is cleared.
      if(running) {try {await running;} catch(_) { /* its failure leaves retryRequest for the replay below */ }}
      if(saveIssue?.kind==='conflict') return;
      showSaveIssue(null);
      if(retryRequest) await flush();
      // Withdraw what is stored as it now is; a refused edit (such as a duplicate) is not sent first.
      // A failed withdrawal stays pending: a later successful save (such as the retry) still clears the card.
      if(entry.revision) {entry.status='withdrawn';discarding=true;dirty+=1;await flush();}
      finishDiscard();
    } catch(_) { /* The save status says what failed; the work stays visible. */ }
  }
  async function setNoEvidence(value) {
    if(value && !hasCore()) {await useAs('core');if(!hasCore()) return;}
    entry.evidence_not_applicable=value;change();await runCheck();
  }
  const statementKey=()=>entry.annotation_id+'|'+JSON.stringify(entry.ranges.filter(a=>a.role==='core').map(a=>[a.block_id,a.start,a.end]));
  // A changed kind keeps the selections; meaning parts of the old kind are cleared and stay open for the reviewer.
  function setKind(value) {
    rejectedFields.clear();
    if(saving || finalizing || deriving) {kindSelect.value=entry.object_type || '';return;}
    // The visible control always shows the stored kind; an empty choice never hides a kind that is still saved.
    if(!value || value===entry.object_type) {kindSelect.value=entry.object_type || '';return;}
    // The memory belongs to this exact statement: a changed statement never gets meaning derived from the old one.
    clearApplicationProposals();
    el('suggestion-note').textContent='';
    const memory=kindMemory[statementKey()] ||= {};
    if(entry.object_type) memory[entry.object_type]={field_evidence:clone(entry.field_evidence || null),
      recommendation_semantics:clone(entry.recommendation_semantics || null),
      recommendation_strength_label:clone(entry.recommendation_strength_label || null)};
    delete entry.disposition;entry.object_type=value;
    if(memory[value]) {
      entry.field_evidence=keepLinkedFields(clone(memory[value].field_evidence));
      entry.recommendation_semantics=clone(memory[value].recommendation_semantics);
      if(memory[value].recommendation_strength_label) entry.recommendation_strength_label=clone(memory[value].recommendation_strength_label);
      else delete entry.recommendation_strength_label;
    } else resetFields();
    if(!hasCore() && !selected && !entry.revision) {renderCard();return;}
    change();render();
    if(questionTasks() && hasCore() && (!memory[value] || definitionTask() && !hasDefinition())) derive();
    else runCheck();
  }

  question?.addEventListener('change',event=>{
    const value=event.target.value;
    const tasks=state.card_tasks[value];
    if(!tasks || firstStep || question.disabled) {showQuestion(entry.object_type);return;}
    showApplicationChoices(false);
    const incompatible=entry.ranges.find(anchor=>anchor.shared && value!==entry.object_type &&
      (!anchor.tasks?.length || !anchor.tasks.every(code=>tasks[code])));
    if(incompatible) {
      showQuestion(entry.object_type);
      status('Deze vraag past niet bij alle gedeelde passages. Ontkoppel eerst op deze kaart “'+incompatible.quote+'”.');
      return;
    }
    // The question stays available during a request. A late answer must never own the new card.
    const interrupted=deriving;
    if(meaningRequest) {
      meaningRequest.abort();meaningRequest=null;deriving=false;
      el('editor-inputs').disabled=false;
    }
    el('suggestion-note').textContent='';
    el('question-help').textContent='';
    clearApplicationProposals();
    question.querySelector('[data-original]')?.remove();
    if(entry.object_type!==value) setKind(value);
    else if(hasCore() && (interrupted || definitionTask() && !hasDefinition())) derive();
    if(checkSelection) {
      const value=checkSelection;
      checkSelection=null;
      startCardSelection(value);
      return;
    }
    render();
    if(!deriving && interrupted) {
      if(queued) {const value=queued;queued=null;captureSelection(value);}
      runCheck();
    }
  });

  // ---- Metis' proposal: kind and meaning, derived in the background from the statement.
  const suggestionBasis=()=>Object.fromEntries(['snapshot_id','working_revision_id','extraction_hash','normalization','generation','objects_revision'].map(key=>[key,state[key]]));

  // A share is a single write. Keep the current card and its independent searches mounted.
  let replacementSelection=null;
  const sharing=question && !historicalOnly ? installSharing({
    el,action,passageLink,roleLabel,cardTasks:state.card_tasks,sameRole,current:()=>entry,
    basis:suggestionBasis,read:sourceResponse,flush,renderMenu,renderCard,
    focusSource() {
      replacementSelection=null;
      const block=visibleSourceNode('[data-source-block]') || sourceElements.values().next().value;
      block?.focus({preventScroll:true});
      if(matchMedia('(max-width:800px)').matches) block?.scrollIntoView({block:'center'});
    },
    lock(active) {
      saving=active;
      el('editor-inputs').disabled=active;
      renderCard();
    },
    refresh(data,results,pin) {
      const updated=new Set(results.map(row=>row.annotation_id));
      const saved=data.entries.filter(item=>updated.has(item.annotation_id));
      state.entries=[...state.entries.filter(item=>!updated.has(item.annotation_id)),...saved];
      Object.assign(savedBindings,data.object_bindings);
      state.generation=pin.generation;
      state.objects_revision=pin.objects_revision;
      if(state.selection_types) loadCardPage(0);
      const active=saved.find(item=>item.annotation_id===entry.annotation_id);
      if(active) {
        entry=clone(active);
        // A shared edit may fill one field while its neighbours are still searching.
        for(const code of fieldSearches.keys()) if(!needsTask(code)) clearFieldSearch(code);
        appProposals=appProposals.filter(proposal=>!entry.ranges.some(span=>
          sameRole(span,proposal) && (span.shared || !span.tasks || span.tasks.includes(proposal.task))));
      }
      check=null;
      status(loadedStatus());
      render();
      runCheck();
      if(el('document-check-title')) refreshDocumentCheck().catch(error=>{el('document-check-feedback').textContent=error.message;});
      else {
        for(const input of documentCheckHost.querySelectorAll('[name=expected_generation]')) input.value=state.generation;
        loadSectionCoverage();
      }
    },
  }) : null;

  // Shared information belongs to the pinned source, not to the card currently in view.
  // Each field owns its request and retry. A slow answer cannot undo a manual edit.
  const documentPath='/annotations/document-context';
  function action(parent,label,run,style='btn-secondary') {
    const button=document.createElement('button');
    button.type='button';button.className=style;button.textContent=label;
    button.addEventListener('click',run);parent.append(button);return button;
  }
  function passageLink(span,label) {
    const link=document.createElement('a');
    link.href=readerUrl(span);link.textContent=label;
    link.addEventListener('click',async event=>{
      if(!ordinaryClick(event)) return;
      event.preventDefault();
      const source=await revealSource(span.block_id);
      if(!source) {status('Deze passage kon niet worden geopend.');return;}
      lastSource=span;
      // Showing provenance is read-only. Never put this preview in the browser's
      // editable selection, which the keyboard handler can turn into a draft.
      source.focus({preventScroll:true});
      if(matchMedia('(max-width:800px)').matches) source.scrollIntoView({block:'center'});
      const range=spanRange(span);
      if(range && CSS.highlights) CSS.highlights.set('annotation-origin',new Highlight(range));
    });
    return link;
  }
  async function readDocumentFields() {
    const data=await sourceResponse(documentPath,{document:state.snapshot_id},AbortSignal.timeout(15000));
    if(['snapshot_id','working_revision_id','extraction_hash','normalization'].some(key=>data.basis[key]!==state[key]))
      throw new Error();
    return data.fields;
  }
  function updateDocumentStep() {
    if(!firstStep || !el('document-next')) return;
    const fields=[...documentFields.values()];
    const missing=fields.filter(f=>!f.ranges.length && !f.absent);
    const busy=fields.some(f=>f.pending);
    const next=el('document-next');
    next.disabled=confirming || busy || missing.length>0;
    next.className=next.disabled ? 'btn-secondary' : 'btn-primary';
    el('document-feedback').textContent=confirming ? 'Bevestigen…' : busy ? 'Wacht op de opslag van je wijzigingen.' :
      missing.length ? 'Nog te beoordelen: '+missing.map(f=>f.label).join(', ')+'.' :
      'Na bevestiging kun je deze gegevens niet meer wijzigen.';
  }
  async function confirmDocument() {
    if(confirming || !firstStep || el('document-next').disabled) return;
    const revisions={};
    for(const field of documentFields.values()) {
      revisions[field.role]=field.revision;
      field.request?.abort();field.request=null;
    }
    selectDocumentText(false);
    confirming=true;el('document-fields').inert=true;updateDocumentStep();
    try {
      const response=await fetch(documentPath+'/confirm',{method:'POST',headers:{'Content-Type':'application/json'},
        signal:AbortSignal.timeout(30000),body:JSON.stringify({snapshot_id:state.snapshot_id,basis:suggestionBasis(),revisions})});
      if(!response.ok || !(await response.json()).confirmed) throw new Error();
      location.reload();
    } catch {
      confirming=false;el('document-fields').inert=false;updateDocumentStep();
      el('document-feedback').textContent='Bevestiging niet ontvangen. Probeer opnieuw of laad de actuele versie.';
      action(el('document-feedback'),'Opnieuw laden',()=>location.reload());
    }
  }
  async function loadDocumentFields() {
    const panel=el('document-fields');
    if(firstStep) documentPanel.open=true;
    panel.textContent='Gedeelde informatie laden…';
    try {
      const fields=await readDocumentFields();
      const locked=Object.values(fields).every(f=>f.confirmed);
      confirmedContext=locked;
      if(locked) documentPanel.querySelector('summary').textContent='Bekijk documentinformatie';
      firstStep=firstStep && !locked;
      controls.toggleAttribute('data-document-step',firstStep);
      if(locked && state.selection_types) renderSavedAnnotations();
      documentPanel.open=firstStep;
      const title=document.createElement('h2');
      title.textContent='Selecteer algemene documentinformatie';title.hidden=!firstStep;
      const instructions=document.createElement('p'),actions=document.createElement('div');
      instructions.id='annotation-document-instructions';actions.className='annotation-application-actions';
      panel.replaceChildren(title,instructions,actions);
      instructions.setAttribute('role','status');
      actions.hidden=locked;
      const searchAll=action(actions,'Alles zoeken',()=>{
        for(const field of documentFields.values()) searchDocumentField(field);
      },'btn-primary');
      searchAll.id='annotation-document-search';
      selectDocumentText(false);
      documentPanel.addEventListener('toggle',()=>{
        if(!documentPanel.open && selectingDocument) selectDocumentText(false);
      });
      for(const [role,label] of Object.entries(documentLabels)) {
        const row=document.createElement('div'),heading=document.createElement('div'),name=document.createElement('strong');
        row.dataset.documentField=role;heading.className='annotation-line';name.textContent=label;
        const note=document.createElement('p'),lines=document.createElement('div');
        note.setAttribute('role','status');note.className='annotation-hint';
        const field={role,label,note,lines,proposals:[],...fields[role]};
        documentFields.set(role,field);
        heading.append(name);row.append(heading,note,lines);panel.append(row);
        field.search=action(heading,'Zoeken',()=>searchDocumentField(field));
        field.search.dataset.documentSearch=role;
        field.pick=action(heading,'Zelf aanwijzen',()=>selectDocumentText(selectingDocument===role ? false : role));
        field.pick.dataset.documentPick=role;
        const choice=document.createElement('label');
        choice.className='annotation-absence';
        field.absence=document.createElement('input');
        field.absence.type='checkbox';
        field.absence.dataset.documentAbsent=role;
        field.absence.setAttribute('aria-label',label+': Niet vermeld in de bron');
        field.absence.addEventListener('change',()=>saveDocumentField(field,[],field.absence.checked));
        choice.append(field.absence,'Niet vermeld in de bron');
        heading.after(choice);
        paintDocumentField(field);
      }
      if(firstStep) {
        const footer=document.createElement('div'),feedback=document.createElement('p');
        footer.id='annotation-document-footer';feedback.id='annotation-document-feedback';
        feedback.setAttribute('role','status');footer.append(feedback);
        const next=action(footer,'Ga verder met annoteren',confirmDocument);
        next.id='annotation-document-next';next.setAttribute('aria-describedby',feedback.id);
        panel.parentElement.append(footer);updateDocumentStep();
      }
      contextLoaded=true;
      renderCard();
    } catch {
      contextLoaded=false;
      documentPanel.hidden=false;
      documentPanel.open=true;
      panel.textContent='Gedeelde informatie kon niet worden geladen. ';
      action(panel,'Opnieuw laden',loadDocumentFields);
    }
  }
  function paintDocumentField(field) {
    const {role,label,lines,note,ranges,pending,proposals,search}=field;
    const reviewed=!!(ranges.length || field.absent);
    field.pick.hidden=!!field.confirmed;
    field.pick.disabled=!!pending;
    field.pick.setAttribute('aria-label',label+' zelf aanwijzen');
    field.absence.parentElement.hidden=!!ranges.length;
    field.absence.disabled=!!(pending || field.confirmed);
    field.absence.checked=!!(pending?.absent ?? field.absent);
    field.pick.closest('[data-document-field]').toggleAttribute('data-reviewed',reviewed);
    updateDocumentStep();
    search.disabled=!!(pending || field.request || field.absent);
    search.hidden=!!(field.confirmed || ranges.length || proposals.length);
    search.textContent=field.request ? 'Zoeken…' : field.searched ? 'Opnieuw zoeken' : 'Zoeken';
    search.setAttribute('aria-label',label+' '+search.textContent.toLowerCase());
    const all=el('document-search'),fields=[...documentFields.values()];
    const searching=fields.some(f=>f.request);
    all.hidden=fields.every(f=>f.confirmed || f.ranges.length || f.absent);
    all.disabled=searching || !fields.some(f=>!f.pending && !f.absent && !f.ranges.length && !f.proposals.length);
    all.textContent=searching ? 'Zoeken…' : 'Alles zoeken';
    note.hidden=!note.textContent;
    lines.replaceChildren();
    for(const span of ranges) {
      const line=document.createElement('div'),text=document.createElement('p');
      line.className='annotation-line';line.dataset.documentSaved=role;
      text.append(passageLink(span,field.confirmed ? 'Richtlijn · '+label+' · versie '+field.revision : 'Opgeslagen voor de richtlijn'),document.createElement('br'),span.quote);
      line.append(text);lines.append(line);
      if(field.confirmed) continue;
      const remove=action(line,'−',()=>saveDocumentField(field,ranges.filter(value=>value!==span)),'annotation-sign');
      remove.setAttribute('aria-label','Uit de gedeelde informatie verwijderen: '+span.quote);
      remove.disabled=!!pending;
    }
    for(const span of proposals) {
      const [yes,no]=proposalLine(lines,span,passageLink(span,'Voorstel van Metis · Bron bekijken'),
        label+' opslaan voor de richtlijn',label+' afwijzen',accept=>{
          if(accept) saveDocumentField(field,[...ranges,span]);
          else {field.proposals=proposals.filter(value=>value!==span);paintDocumentField(field);}
        });
      yes.dataset.documentAccept=role;no.dataset.documentDecline=role;
      yes.disabled=no.disabled=!!pending;
    }
    if(proposals.length>1 && !pending) {
      const all=document.createElement('div');all.className='annotation-application-actions';lines.append(all);
      action(all,'Alles accepteren',()=>saveDocumentField(field,[...ranges,...proposals]));
      action(all,'Weigeren',()=>{field.proposals=[];paintDocumentField(field);});
    }
    if(pending && !field.writing) {
      const draft=document.createElement('p');
      draft.textContent=pending.absent ? 'Niet vermeld in de bron' : pending.ranges.map(span=>span.quote).join(' · ') || 'Veld leegmaken';
      lines.append(draft);
      if(field.rejected) {
        action(lines,'Actuele versie laden',()=>recoverDocumentField(field));
      } else action(lines,'Opslaan opnieuw proberen',()=>saveDocumentField(field));
    }
  }
  // A refused edit is not an uncertain delivery. Re-read just this field and let
  // the user decide again without ever replacing the other author's changes.
  async function recoverDocumentField(field) {
    field.writing=true;field.note.textContent='Actuele versie laden…';paintDocumentField(field);
    try {
      const latest=(await readDocumentFields())[field.role];
      const additions=field.pending.ranges.filter(a=>!field.ranges.some(span=>sameSpan(a,span)));
      if(latest.confirmed) {location.reload();return;}
      Object.assign(field,{absent:false},latest);
      field.proposals=additions.filter(a=>!field.ranges.some(span=>sameSpan(a,span)));
      field.rejected=false;field.pending=null;
      field.note.textContent='Actuele versie geladen. Controleer je wijziging en kies opnieuw.';
      if(hasCore()) renderRows();
    } catch {field.note.textContent='Laden mislukt. Je wijziging staat nog hier.';}
    finally {field.writing=false;paintDocumentField(field);renderMenu();}
  }
  async function searchDocumentField(field) {
    if(confirming || field.absent || field.confirmed || field.request || field.pending || field.ranges.length || field.proposals.length) return;
    const controller=new AbortController(),deadline=setTimeout(()=>controller.abort(),55000);
    field.request=controller;field.searched=true;field.note.textContent='';paintDocumentField(field);
    const {role,revision}=field;
    try {
      const response=await fetch(documentPath+'/search',{method:'POST',headers:{'Content-Type':'application/json'},
        signal:controller.signal,body:JSON.stringify({snapshot_id:state.snapshot_id,basis:suggestionBasis(),role,revision})});
      const data=await response.json();
      if(field.request!==controller) return;
      if(!response.ok || data.role!==role || data.revision!==revision) throw new Error();
      field.proposals=data.status==='found' ? data.proposals : [];
      field.note.textContent=data.status==='uncertain' ? 'De bron is niet eenduidig. Wijs de passage zo nodig zelf aan.' :
        field.proposals.length ? '' : 'Geen passage gevonden.';
    } catch {
      if(field.request===controller) field.note.textContent='Zoeken mislukt. Probeer opnieuw of wijs zelf tekst aan.';
    } finally {
      clearTimeout(deadline);
      if(field.request===controller) {field.request=null;paintDocumentField(field);}
    }
  }
  async function saveDocumentField(field,ranges,absent=false) {
    if(field.writing || confirming || field.confirmed) return;
    if(selectingDocument===field.role) selectDocumentText(false);
    field.request?.abort();field.request=null;
    field.pending ??= {snapshot_id:state.snapshot_id,basis:suggestionBasis(),command_id:crypto.randomUUID(),
      role:field.role,revision:field.revision,absent,ranges:ranges.map(({block_id,start,end,quote})=>({block_id,start,end,quote}))};
    field.writing=true;field.note.textContent='';paintDocumentField(field);
    try {
      const response=await fetch(documentPath,{method:'POST',headers:{'Content-Type':'application/json'},
        signal:AbortSignal.timeout(30000),body:JSON.stringify(field.pending)});
      const data=await response.json();
      if(!response.ok) {
        if(response.status===409 || response.status===422) {
          field.rejected=true;
          field.note.textContent=response.status===409 ? 'De opgeslagen versie is gewijzigd. Controleer je selectie.' :
            'Kan deze selectie niet opslaan. Controleer de oorspronkelijke passage.';
          return;
        }
        throw new Error();
      }
      field.absent=field.pending.absent;
      if(field.absent) field.proposals=[];
      field.revision=data.revision;field.ranges=data.ranges;field.pending=null;
      field.proposals=field.proposals.filter(span=>!field.ranges.some(row=>sameSpan(row,span)));
      field.note.textContent='';
      if(hasCore()) renderRows();
    } catch {field.note.textContent='Opslaan mislukt. Je wijziging staat nog hier.';}
    finally {field.writing=false;paintDocumentField(field);renderMenu();}
  }

  async function derive() {
    readAfterSelection=false;
    if(entry.disposition) return;
    // Historical guideline types keep their saved meaning and allow manual edits only.
    if(question && !questionTasks()) return runCheck();
    const controller=new AbortController();
    meaningRequest=controller;
    // Keep source selection and the question usable, but disable edits from the first save onwards.
    el('editor-inputs').disabled=true;
    deriving=true;renderCard();
    try {await proposeMeaning(controller);}
    finally {
      if(meaningRequest===controller) {
        meaningRequest=null;deriving=false;el('editor-inputs').disabled=false;
        if(!leaving) await runCheck();
        if(!deriving && queued) {const value=queued;queued=null;captureSelection(value);}
      }
    }
  }
  async function proposeMeaning(controller) {
    const deadline=setTimeout(()=>controller.abort(),55000);
    el('suggestion-note').textContent='Metis leest je selectie. Dit kan tot een minuut duren.';
    try {
      if(!hasCore()) throw Error('Selecteer eerst de volledige uitspraak.');
      await flush();
      controller.signal.throwIfAborted();
      const id=entry.annotation_id,version=dirty,revision=entry.revision,basis=suggestionBasis();
      const response=await fetch('/annotations/suggest',{method:'POST',headers:{'Content-Type':'application/json'},
        signal:controller.signal,body:JSON.stringify({snapshot_id:state.snapshot_id,annotation_id:id,revision,basis,...questionRequest()})});
      const data=await response.json();
      controller.signal.throwIfAborted();
      if(!response.ok) throw Error(data.error==='annotation_suggestion_stale' ? 'Het opgeslagen werk is gewijzigd. Heropen de annotatie voordat je opnieuw een voorstel vraagt.' : data.message || 'Het voorstel kon niet worden gemaakt.');
      if(entry.annotation_id!==id || entry.revision!==revision || dirty!==version || data.annotation_id!==id || data.revision!==revision || JSON.stringify(data.basis)!==JSON.stringify(basis))
        throw Error('Je selectie of opgeslagen werk is gewijzigd. Het oude voorstel is niet toegepast.');
      // Ordinary draft save remains the only writer; no approval/status shortcut.
      if(question) {
        if(data.object_type!==entry.object_type) throw Error('Het voorstel past niet bij de gekozen vraag.');
        keepLinkedFields(data.field_evidence);
      } else entry.object_type=data.object_type;
      entry.field_evidence=data.field_evidence;
      entry.recommendation_semantics=data.recommendation_semantics;
      // A strength label belongs to a recommendation only; another inferred kind drops it.
      if(entry.object_type!=='recommendation') delete entry.recommendation_strength_label;
      change();
      if(!guidedCard()) {
        el('controls').scrollTop=0;
        if(window.matchMedia('(max-width:800px)').matches) el('controls').scrollIntoView({block:'start'});
      }
      await flush();
      if(meaningRequest!==controller) return;
      await runCheck();
      if(meaningRequest===controller) el('suggestion-note').textContent='';
    } catch(error) {
      if(meaningRequest!==controller || leaving) return;
      const next=question ? ' Je keuze blijft staan. Controleer de uitspraak.' : ' Je opgeslagen werk blijft bewaard. Kies het soort en ga verder.';
      el('suggestion-note').textContent=(error.name==='AbortError' ? 'Het voorstel duurde te lang.' : error.message)+next;
    } finally {
      clearTimeout(deadline);
    }
  }

  // ---- The card.
  function renderCard() {
    if(documentPanel) {
      documentPanel.hidden=contextLoaded && !!definitionTask() && !confirmedContext;
      if(documentPanel.hidden && selectingDocument) selectDocumentText(false);
    }
    if(question) {
      el('question-row').hidden=!!entry.disposition || historicalOnly;
      question.disabled=!contextLoaded || firstStep || saving || finalizing || leaving || !!entry.disposition || historicalOnly;
      const help=el('question-help');
      if(entry.object_type) {
        const label=entry.object_type!=='recommendation' && kindMemory[statementKey()]?.recommendation?.recommendation_strength_label;
        const warning=!label ? '' : definitionTask()
          ? 'Het eerdere label hoort bij de aanbeveling. Kies Aanbeveling om het terug te zetten.'
          : 'Sterktelabel “'+label.quote+'” past niet bij dit soort uitspraak. Kies Aanbeveling om het terug te zetten.';
        if(help.textContent!==warning) help.textContent=warning;
      }
    }
    const confirmedReady=entry.status==='ready' && dirty===committed;
    // An open proposal keeps the buttons usable: saving then points at the proposal to answer.
    // #1257: an old storage format is not a fault of the work; the ordinary save converts it (see finishCurrent).
    const complete=confirmedReady || checkIsCurrent() && !check.findings.some(f=>!['annotation_context_proposal_open','annotation_historical_format'].includes(f.code));
    // A selected statement alone is a complete object: saving commits it first.
    // A saved object that lost its statement must get one back before leaving.
    const provisional=!hasCore() && !!selected,busy=finalizing || checking || deriving,object=built();
    if(object) {
      el('ready').textContent='Aanpassing opslaan';
      // #1257: a built card in the old storage format keeps its save, which converts it (see finishCurrent).
      el('ready').hidden=confirmedReady && entry.historical_finding!=='annotation_historical_format';
      el('ready').disabled=busy || saving || !hasCore() || !complete;
    } else {
      el('ready').textContent='Opslaan';
      el('ready').hidden=!!object || !hasCore() && !provisional;
      el('ready').disabled=busy || !(provisional || complete);
    }
    const close=el('close-card');
    close.hidden=(!entry.revision && !(inDocumentCheck() && (selected || checkSelection))) || confirmingDiscard;
    if(!close.hidden) close.href=cardReturn();
    // #1256: a built object keeps its card (the kernel refuses to withdraw it); an empty card has nothing to delete.
    const discardable=!object && !finalizing && (entry.revision>0 || hasCore() || !!selected);
    if(!discardable) confirmingDiscard=false;
    el('discard-card').hidden=!discardable || confirmingDiscard;
    el('discard-card').disabled=busy || saving;
    el('discard-confirm').hidden=!confirmingDiscard;
    el('discard-yes').disabled=busy || saving;
    if(confirmingDiscard) el('ready').hidden=true;
    // #1258: requested proposals are answered (+, −, or in one go) before the card is finished.
    if(!contextLoaded || firstStep || needsQuestion() || appProposals.length || appRequest || searching()) el('ready').disabled=true;
    renderRows();
    if(sharing?.open) el('ready').disabled=true;
    sharing?.sync(contextLoaded && !!questionTasks() && hasCore() && !entry.disposition && !entry.historical_finding,
      !!selected || selectingDocument || deriving || finalizing || saving || leaving || confirmingDiscard);
    if(inDocumentCheck()) placeDocumentCheckCard();
    renderMenu();
    renderSavedAnnotations();
  }

  // Only acknowledged versions belong here. The active card may contain newer, unsaved work.
  function belongsInSavedList(item) {
    return Boolean(item && item.revision>0 && item.status!=='withdrawn' && !item.disposition &&
      (item.excerpt || item.ranges?.some(range=>range.role==='core') || item.pending_range));
  }
  function savedCardOrigin(id) {
    const origin=readerUrl(sourcePosition(),'saved-'+id);
    if(el('document-check-title')) origin.searchParams.set('overview','true');
    const offset=state.cardSummaries?.get(id)?.list_offset;
    if(offset) origin.searchParams.set('list_offset',offset);
    return origin;
  }
  const order=el('order'), orderKey='metis-annotation-order:'+state.snapshot_id;
  if(state.selection_types) {
    el('order-label').hidden=!inDocumentCheck();
    if(!inDocumentCheck()) el('saved-heading').textContent='Kennisobjecten in dit document';
    try { if(sessionStorage.getItem(orderKey)==='type') order.value='type'; } catch {}
    order.addEventListener('change',()=>{
      try { sessionStorage.setItem(orderKey,order.value); } catch {}
      renderSavedAnnotations();
    });
  }

  function typeName(type) {
    return type ? state.selection_types[type] || type : 'Nog geen type';
  }

  const orderLabel=el('order-label');
  const overviewKey=orderKey+':'+state.working_revision_id;
  const overview={status:'all',view:order.value,open:false,page:0};
  const pageSize=40;
  function rememberOverview() {
    try { sessionStorage.setItem(overviewKey,JSON.stringify(overview)); } catch {}
  }
  if(state.selection_types && !inDocumentCheck()) {
    try {
      const saved=JSON.parse(sessionStorage.getItem(overviewKey));
      if(['all','draft','ready'].includes(saved?.status) && ['source','type','recent'].includes(saved.view)
         && Number.isSafeInteger(saved.page) && saved.page>=0) Object.assign(overview,saved);
    } catch {}
    function changeOverview(event) {
      const button=event.target.closest('button');
      if(!button && event.target!==el('open-only')) return;
      const {status,view,delta}=button?.dataset || {};
      if(status) overview.status=status;
      if(view) {
        overview.view=view;
        order.value=view==='type' ? 'type' : 'source';
        try { sessionStorage.setItem(orderKey,order.value); } catch {}
      }
      overview.open=el('open-only').checked;
      overview.page=delta ? overview.page+Number(delta) : 0;
      renderSavedAnnotations();
      order.dispatchEvent(new Event('overviewchange'));
    }
    for(const id of ['filters','views','pages']) {
      el(id).addEventListener('mousedown',event=>event.preventDefault());
      el(id).addEventListener('click',changeOverview);
    }
  }

  function mountOverview() {
    if(!controls.classList.contains('with-overview')) {
      const card=document.createElement('section');
      card.className='annotation-current-card';
      card.setAttribute('aria-label','Huidige kaart');
      while(controls.firstChild && controls.firstChild!==el('saved')) card.append(controls.firstChild);
      controls.prepend(card);
      controls.classList.add('with-overview');
      orderLabel.remove();
    }
  }

  function overviewGroups(entries) {
    const total=entries.length;
    const multi=total>1;
    const types=new Set(entries.map(item=>item.object_type));
    const reliable=state.selectionGeneration===state.generation && entries.every(item=>typeof item.has_findings==='boolean');
    const findings=reliable && entries.some(item=>item.has_findings);
    if(!multi) Object.assign(overview,{status:'all',open:false});
    if(reliable && !findings) overview.open=false;
    if(!multi || (overview.view==='type' && types.size<2)) overview.view='source';
    el('saved-heading').textContent='Kennisobjecten in dit document ('+total+')';
    const labels={all:'Alle',draft:'Concept',ready:'Gereed'};
    const mixed=new Set(entries.map(item=>item.status)).size>1;
    el('filters').hidden=!multi || (!mixed && !findings && overview.status==='all');
    for(const button of el('filters').querySelectorAll('button')) {
      const status=button.dataset.status;
      const count=status==='all' ? total : entries.filter(item=>item.status===status).length;
      button.textContent=labels[status]+' ('+count+')';
      button.hidden=!mixed && overview.status==='all';
      button.setAttribute('aria-pressed',String(overview.status===status));
    }
    el('open-only').parentElement.hidden=!findings;
    el('open-only').checked=overview.open;
    el('views').hidden=!multi;
    for(const button of el('views').querySelectorAll('button')) {
      button.hidden=button.dataset.view==='type' && types.size<2;
      button.setAttribute('aria-pressed',String(overview.view===button.dataset.view));
    }
    const filtered=entries.filter(item=>(overview.status==='all' || overview.status===item.status)
      && (!overview.open || !reliable || item.has_findings));
    const pages=Math.ceil(filtered.length/pageSize);
    overview.page=Math.max(0,Math.min(overview.page,pages-1));
    rememberOverview();
    const pager=el('pages');
    pager.hidden=pages<=1;
    pager.firstElementChild.disabled=overview.page===0;
    pager.lastElementChild.disabled=overview.page>=pages-1;
    pager.querySelector('span').textContent=(overview.page+1)+' van '+pages;
    const summary=el('saved-summary');
    summary.classList.toggle('sr-only',filtered.length>0);
    summary.textContent=!total ? 'Nog geen kennisobjecten opgeslagen' :
      filtered.length ? (total===1 ? '1 annotatie opgeslagen.' : filtered.length+' van '+total+' kennisobjecten') : 'Geen kennisobjecten met deze filters';
    let skip=overview.page*pageSize;
    return selectionGroups(filtered,overview.view).map(([type,items])=>{
      const part=items.slice(Math.max(0,skip),Math.max(0,skip+pageSize));
      skip-=items.length;
      return [type,part,items.length];
    }).filter(([,items])=>items.length);
  }

  function selectionGroups(entries,view=order.value) {
    entries.sort((a,b)=>(view==='recent' && b.modified_us-a.modified_us) || a.source_order[0]-b.source_order[0] ||
      a.source_order[1]-b.source_order[1] || a.position-b.position);
    if(view!=='type') return [[null,entries]];
    const groups=new Map(['recommendation','definition','factual_finding'].map(type=>[type,[]]));
    for(const item of entries) {
      const type=item.object_type || '';
      if(!groups.has(type)) groups.set(type,[]);
      groups.get(type).push(item);
    }
    return [...groups].filter(([,items])=>items.length);
  }

  let withdrawing=false;
  async function withdrawCard(item) {
    if(withdrawing || saving || finalizing || changingRound || leaving) return;
    const feedback=el('saved-feedback');
    if(dirty!==committed || selected || queued || running || saveIssue || checkSelection) {
      feedback.textContent='Sla eerst je wijziging op of sluit de kaart.';
      return;
    }
    const back=readerUrl();
    back.searchParams.set('overview','true');
    back.hash='annotation-document-check-title';
    withdrawing=true;
    workplace.inert=true;
    const body={
      snapshot_id:state.snapshot_id,annotation_id:item.annotation_id,command_id:crypto.randomUUID(),
      expected_revision:item.revision,expected_generation:state.selectionGeneration,
      expected_objects_revision:state.objects_revision,extraction_hash:state.extraction_hash,
      normalization:state.normalization,selection:{...item.selection,status:'withdrawn'}
    };
    try {
      const response=await fetch('/annotations/api',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
      });
      const result=await response.json();
      if(!response.ok) throw new Error(result.message || 'De selectie is gewijzigd.');
      if(location.pathname+location.search===back.pathname+back.search) location.reload();
      else location.assign(back);
    } catch(error) {
      withdrawing=false;
      workplace.inert=false;
      const link=document.createElement('a');
      link.href=back;
      link.addEventListener('click',event=>{
        if(ordinaryClick(event) && location.pathname+location.search===back.pathname+back.search) {
          event.preventDefault();
          location.reload();
        }
      });
      link.textContent='Open de actuele selectie';
      feedback.replaceChildren(error.message+' ',link);
      link.focus();
    }
  }

  function removeButton(item,text,binding) {
    const button=document.createElement('button');
    button.type='button';
    button.className='remove-card';
    button.innerHTML='<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M9 6V3h6v3m-10 0 1 15h12l1-15M10 10v7m4-7v7"/></svg>Verwijderen';
    button.setAttribute('aria-label','Verwijder '+text);
    if(binding || item.historical) {
      button.disabled=true;
      button.title=binding ? 'Dit kennisobject is al gebouwd.' : 'Deze historische versie is beschermd.';
      button.setAttribute('aria-describedby','protected-'+item.annotation_id);
    } else button.addEventListener('click',()=>withdrawCard(item));
    return button;
  }

  function selectionDetails(item,text) {
    const details=document.createElement('details'), summary=document.createElement('summary');
    summary.textContent=typeName(item.object_type)+' · '+text;
    const fields=document.createElement('dl');
    function field(name,value,span) {
      const term=document.createElement('dt'), description=document.createElement('dd');
      term.textContent=name;
      description.textContent=value;
      if(span) {
        const place=document.createElement('small');
        const label=sourceElements.get(span.block_id)?.title || 'Bronblok '+item.places[span.block_id];
        place.textContent=label+' · teken '+(span.start+1)+'–'+span.end;
        description.append(place);
      }
      fields.append(term,description);
    }
    const spans=[...item.ranges];
    if(item.pending_range) spans.push(item.pending_range);
    if(item.recommendation_strength_label) spans.push({...item.recommendation_strength_label,role:'strength_label'});
    for(const span of spans) {
      const tasks=(span.tasks || []).map(code=>state.card_tasks?.[item.object_type]?.[code]?.label).filter(Boolean);
      const label=tasks.join(', ') || ROLE_LABELS[span.role] || span.role;
      const shared=span.shared || item.document_links?.some(link=>link.accepted && sameRole(link,span));
      field(label+(shared ? ' (gedeeld)' : ''),span.quote,span);
    }
    const visible=new Set(spans.map(span=>span.block_id+':'+span.start+':'+span.end));
    for(const [name,value] of Object.entries(item.field_evidence || {})) {
      const span=value.span;
      if(span && value.quote && state.selection_fields[name] &&
         !visible.has(span.block_id+':'+span.start+':'+span.end)) {
        field(state.selection_fields[name],value.quote,span);
      }
    }
    if(item.evidence_not_applicable) field('Onderbouwing','Niet van toepassing');
    details.append(summary,fields);
    return details;
  }

  function renderSavedAnnotations() {
    const rows=new Map(state.cardSummaries);
    if(!state.selection_types) for(const item of state.entries) rows.set(item.annotation_id,item);
    const entries=[...rows.values()].filter(belongsInSavedList);
    const list=el('saved-list'),ids=new Set(entries.map(item=>item.annotation_id));
    for(const [id,row] of savedRows) if(!ids.has(id)) {row.remove();savedRows.delete(id);}
    const showOverview=state.selection_types && !inDocumentCheck() && !historicalOnly && !firstStep;
    if(showOverview) {
      mountOverview();
      if(state.cardsTotal==null) return;
    }
    const groups=showOverview ? overviewGroups(entries) : state.selection_types ? selectionGroups(entries) : [[null,entries]];
    const children=[];
    for(const [type,items,count=items.length] of groups) {
      if(type!==null) {
        const header=document.createElement('li'), heading=document.createElement('h3');
        heading.textContent=typeName(type)+' ('+count+')';
        header.append(heading);
        children.push(header);
      }
      for(const item of items) {
        const id=item.annotation_id,binding=savedBindings[id],changed=id===entry.annotation_id && dirty!==committed;
        let label='Opgeslagen',detail='Nog niet gebouwd voor Review.';
        if(changed) {label='Nog aanpassen';detail='Wijzigingen nog niet opgeslagen; de opgeslagen versie is bewaard.';}
        else if(item.status!=='ready') {label='Nog aanpassen';detail='Concept opgeslagen.';}
        else if(binding && !binding.pending) {label='Beschikbaar voor Review';detail='Kennisobject opgebouwd.';}
        else if(buildPhase?.state==='running') {label='Wordt gebouwd';detail='Annotatie opgeslagen.';}
        else if(binding?.pending) {
          label='Aanpassing opgeslagen';
          detail='Nog niet gebouwd voor Review.';
        }
        let row=savedRows.get(id);
        if(!row) {
          row=document.createElement('li');row.dataset.annotationId=id;
          const link=document.createElement('a'),status=document.createElement('span'),note=document.createElement('span');
          status.className='annotation-saved-status';note.className='annotation-saved-detail';
          link.id='saved-'+id;
          link.dataset.openCard='';
          row.append(link,status,note);savedRows.set(id,row);
        }
        const [link,status,note]=row.children;
        const text=item.ranges?.filter(range=>range.role==='core').map(range=>range.quote).join(' ') || item.pending_range?.quote || item.excerpt || 'Uitspraak nog aanvullen';
        if(state.selection_types && inDocumentCheck()) {
          const previous=row.querySelector('details');
          if(!previous || row.dataset.revision!==String(item.revision)) {
            const details=selectionDetails(item,text);
            details.open=previous?.open || false;
            previous?.remove();
            row.querySelector('.remove-card')?.remove();
            row.querySelector('small.protected')?.remove();
            const remove=removeButton(item,text,binding);
            row.append(details,remove);
            if(remove.disabled) {
              const reason=document.createElement('small');
              reason.id='protected-'+id;
              reason.className='protected';
              reason.textContent=remove.title;
              row.append(reason);
            }
            row.dataset.revision=String(item.revision);
          }
          link.textContent='✎ Bewerken';
          link.setAttribute('aria-label','Bewerk '+text);
          status.hidden=!binding?.pending;note.hidden=true;
        } else {
          const chars=Array.from(text),excerpt=chars.slice(0,100).join('')+(chars.length>100 ? '…' : '');
          link.textContent=excerpt;
          if(showOverview) {
            const builtStatus=item.status==='ready' && (binding || buildPhase?.state==='running');
            if(!changed && !builtStatus) {
              label=({draft:'Concept',ready:'Gereed',uncertain:'Onzeker'})[item.status] || item.status;
            }
            detail=changed ? detail : typeName(item.object_type)+' · Bronblok '+(item.source_order[0]+1);
            link.setAttribute('aria-label',[excerpt,detail,label].join(' · '));
          } else link.setAttribute('aria-label','Opgeslagen annotatie openen: '+excerpt);
        }
        const focus=item.ranges?.find(range=>range.role==='core') || item.pending_range || item;
        link.href=cardUrl(id,savedCardOrigin(id),focus);
        if(id===entry.annotation_id) link.setAttribute('aria-current','true');else link.removeAttribute('aria-current');
        link.setAttribute('aria-disabled',String(finalizing || saving));
        status.textContent=label;note.textContent=detail;
        children.push(row);
      }
    }
    children.forEach((node,index)=>{
      if(list.children[index]!==node) list.insertBefore(node,list.children[index] || null);
    });
    while(list.children.length>children.length) list.lastElementChild.remove();
    if(state.selection_types) {
      const build=documentCheckHost.querySelector('[data-confirmed-document-build] button');
      if(build && !changingRound) build.disabled=!entries.length || state.selectionGeneration!==state.generation;
    }
    if(showOverview) return;
    const total=state.source_window || state.selection_types ? state.cardsTotal : entries.length;
    el('saved-summary').textContent=total==null ? 'De opgeslagen annotaties worden geladen.' :
      state.selection_types && inDocumentCheck() ? total+(total===1 ? ' kaart geselecteerd.' : ' kaarten geselecteerd.') :
      total ? total+' '+(total===1 ? 'annotatie opgeslagen.' : 'annotaties opgeslagen.') :
      'Nog geen annotaties opgeslagen. Je opgeslagen uitspraken verschijnen hier.';
  }

  // ---- The menu at the selection. It sits in the scrolling document next to the selected text, so it scrolls with
  // it; it comes right after the source block, so Tab reaches it from a keyboard selection.
  const menu=document.createElement('span'),menuButtons={};
  const applicationButton=document.createElement('button'),applicationChoices=document.createElement('span');
  const evidenceChoices=document.createElement('span');
  const fieldButtons=new Map();
  let menuTasks=null;
  const documentChoices=document.createElement('span');
  const useReplacement=action(menu,'Als nieuwe versie gebruiken',()=>{
    if(!sharing?.picking || !replacementSelection) return;
    getSelection().removeAllRanges();
    sharing.replace(replacementSelection);
    replacementSelection=null;
  },'');
  useReplacement.hidden=true;
  // This one selection is for the guideline. It never becomes a provisional statement
  // or triggers the card's autosave, even when the annotator pauses over the menu.
  function selectDocumentText(active) {
    if(active) sharing?.close();
    selectingDocument=active;documentSelection=null;
    for(const field of documentFields.values()) {
      const chosen=active===field.role;
      field.pick.setAttribute('aria-pressed',String(chosen));
      field.pick.textContent=chosen ? 'Annuleren' : 'Zelf aanwijzen';
      field.pick.setAttribute('aria-label',field.label+' '+field.pick.textContent.toLowerCase());
    }
    el('document-instructions').textContent=active ? 'Selecteer in de bron een passage voor '+documentLabels[active]+'.' : '';
    renderMenu();
    if(active) {
      showApplicationChoices(false);
      const block=visibleSourceNode('[data-source-block]') || sourceElements.values().next().value;
      block?.focus({preventScroll:true});
      if(matchMedia('(max-width:800px)').matches) block?.scrollIntoView({block:'center'});
    }
  }
  function showApplicationChoices(open) {
    applicationChoices.hidden=!open;
    applicationButton.setAttribute('aria-expanded',String(open));
    evidenceChoices.hidden=true;
    if(menuButtons.evidence?.hasAttribute('aria-expanded')) menuButtons.evidence.setAttribute('aria-expanded','false');
  }
  {
    menu.id='annotation-selection-menu';menu.className='annotation-selection-menu';menu.setAttribute('role','toolbar');
    menu.setAttribute('aria-label','Selectie toevoegen aan');menu.hidden=true;
    const addButton=(parent,role,label)=>{
      const button=document.createElement('button');button.type='button';button.dataset.add=role;button.textContent=label;
      button.addEventListener('click',()=>{
        if(role==='evidence' && questionTasks()) {
          evidenceChoices.hidden=!evidenceChoices.hidden;
          button.setAttribute('aria-expanded',String(!evidenceChoices.hidden));
          renderMenu();
          if(!evidenceChoices.hidden) evidenceChoices.querySelector('button:not([hidden])')?.focus();
          return;
        }
        add(role,role==='condition' && definitionTask() ? 'K11' : undefined);
      });
      menuButtons[role]=button;parent.append(button);
    };
    addButton(menu,'core',ROLE_LABELS.core);
    addButton(menu,'defined_term','Begrip');
    addButton(menu,'definiens_span','Omschrijving');
    applicationButton.type='button';applicationButton.textContent='Toepassing';
    applicationButton.setAttribute('aria-controls','annotation-application-choices');
    applicationChoices.id='annotation-application-choices';applicationChoices.className='annotation-application-choices';
    applicationChoices.setAttribute('role','group');applicationChoices.setAttribute('aria-label','Toepassing');
    for(const [role,label] of APPLICATION_ROLES) addButton(applicationChoices,role,label);
    applicationButton.addEventListener('click',()=>{
      showApplicationChoices(applicationChoices.hidden);
      renderMenu();
      if(!applicationChoices.hidden) applicationChoices.querySelector('button:not([hidden])')?.focus();
    });
    menu.append(applicationButton,applicationChoices);
    showApplicationChoices(false);
    for(const [role,label] of EXTRA_ROLES) addButton(menu,role,label);
    evidenceChoices.id='annotation-evidence-choices';evidenceChoices.className='annotation-application-choices';
    evidenceChoices.setAttribute('role','group');evidenceChoices.setAttribute('aria-label','Onderbouwing');
    menuButtons.evidence.after(evidenceChoices);
    for(const code of Object.keys(vocabulary).sort()) {
      if(code==='K07' || code==='K11') continue;
      const {role,label}=vocabulary[code];
      const parent=role==='evidence' ? evidenceChoices : applicationChoices;
      const button=action(parent,label,()=>add(role,code),'');
      button.dataset.task=code;
      fieldButtons.set(code,button);
    }
    if(documentPanel) {
      documentChoices.className='annotation-application-choices';documentChoices.hidden=true;
      documentChoices.setAttribute('role','group');documentChoices.setAttribute('aria-label','Opslaan voor de richtlijn');
      for(const [role,label] of Object.entries(documentLabels)) {
        const button=document.createElement('button');
        button.type='button';button.textContent=label;button.dataset.documentAdd=role;
        button.addEventListener('click',()=>{
          const field=documentFields.get(role),span=documentSelection;
          if(!span || !field || field.pending) return;
          getSelection().removeAllRanges();
          selectDocumentText(false);
          if(field.ranges.some(row=>sameSpan(row,span))) {
            field.note.textContent='Deze passage is al opgeslagen.';paintDocumentField(field);
          }
          else saveDocumentField(field,[...field.ranges,span]);
        });
        documentChoices.append(button);
      }
      menu.append(documentChoices);
    }
    // Keep the browser's selection while a choice is clicked.
    menu.addEventListener('mousedown',event=>event.preventDefault());
    document.addEventListener('keydown',event=>{
      // Escape inside Nox closes that panel without dismissing the source selection.
      if(event.target.closest?.('#care-panel')) return;
      if(event.defaultPrevented || event.key!=='Escape' || menu.hidden || !guidedCard() || !selected || menu.contains(event.target)) return;
      event.preventDefault();
      const block=menu.previousElementSibling;
      dismissMenu();
      block?.focus({preventScroll:true});
    });
    menu.addEventListener('keydown',event=>{
      const buttons=[...menu.querySelectorAll('button')].filter(button=>!button.closest('[hidden]'));
      const at=buttons.indexOf(document.activeElement);
      if(event.key==='Escape') {
        if(sharing?.picking) {
          sharing.cancel();
        } else if(selectingDocument) {
          const block=menu.previousElementSibling;
          selectDocumentText(false);block?.focus();
        } else if(!applicationChoices.hidden) {
          showApplicationChoices(false);renderMenu();applicationButton.focus();
        } else if(!evidenceChoices.hidden) {
          showApplicationChoices(false);renderMenu();menuButtons.evidence.focus();
        } else {
          const block=menu.previousElementSibling;dismissMenu();block?.focus?.();
        }
        event.preventDefault();
      } else if((event.key==='ArrowRight' || event.key==='ArrowLeft') && at>=0) {
        buttons[(at+(event.key==='ArrowRight' ? 1 : buttons.length-1))%buttons.length].focus();event.preventDefault();
      }
    });
  }
  // The menu is placed from the selection as the card holds it, not from the browser's live selection, so a
  // selection restored from a save (pending_range) gets its menu back after a reload (Codex P2).
  function spanRange(span) {
    const node=sourceElements.get(span.block_id);if(!node) return null;
    const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT),range=document.createRange();
    let seen=0,text,started=false;
    while((text=walker.nextNode())) {
      const points=Array.from(text.data),units=at=>points.slice(0,at).join('').length;
      if(!started && span.start<=seen+points.length) {range.setStart(text,units(span.start-seen));started=true;}
      if(started && span.end<=seen+points.length) {range.setEnd(text,units(span.end-seen));return range;}
      seen+=points.length;
    }
    return null;
  }
  // Putting the menu away. Without a statement the selection stays visible in the card as the statement, with its
  // own '−'. With one, the selection is shown nowhere else, so putting the menu away cancels it (Codex P2): no
  // hidden pending selection keeps the card from being finished.
  function dismissMenu() {
    if(handoff) {handoff=null;menuClosed=true;renderMenu();return;}
    showApplicationChoices(false);
    if(sharing?.picking) {replacementSelection=null;renderMenu();return;}
    if(selectingDocument) {documentSelection=null;renderMenu();return;}
    if(!hasCore()) {menuClosed=true;renderMenu();return;}
    if(!selected && !entry.pending_range) {menuClosed=true;renderMenu();return;}
    // Like every other edit ('−' included): save, then check again, so finishing is offered again at once.
    selected=null;entry.pending_range=null;window.getSelection().removeAllRanges();
    change();renderMenu();runCheck();
  }
  function renderMenu() {
    const target=sharing?.picking ? replacementSelection : selectingDocument ? documentSelection : handoff || selected;
    useReplacement.hidden=!sharing?.picking;
    const show=!!target && (selectingDocument || !needsQuestion()) && !menuClosed && !entry.disposition && !finalizing && !deriving;
    const block=show ? sourceElements.get(target.block_id) : null,host=block?.closest('.annotation-document'),range=block ? spanRange(target) : null;
    // A choice clears the selection before the menu hides: focus returns to the passage the menu stood by, so
    // the next Tab continues from there (Codex P2).
    if(!range || !host) {if(menu.contains(document.activeElement)) (menu.previousElementSibling?.closest('[data-source-block]') || sourceElements.get(selected?.block_id))?.focus();menu.hidden=true;showApplicationChoices(false);return;}
    // A selection restored inside folded source (the table of contents) opens it, as revealSource() does (Codex P2).
    const folded=block.closest('details');
    if(folded && !folded.open) folded.open=true;
    if(menu.previousSibling!==block) block.after(menu);
    const core=hasCore();
    menuButtons.core.textContent=guidedCard() && core ? 'Uitspraak uitbreiden' : ROLE_LABELS.core;
    applicationButton.textContent=guidedCard() ? 'Toepasselijkheid' : 'Toepassing';
    applicationChoices.setAttribute('aria-label',applicationButton.textContent);
    menuButtons.core.setAttribute('aria-label',core ? guidedCard() ? 'Uitspraak uitbreiden' : 'Toevoegen aan de uitspraak, als volgend stuk' : 'Toevoegen als uitspraak');
    // The single definition role is a direct choice, using the same button and source binding.
    const boundary=definitionTask();
    if(boundary && menuButtons.condition.parentElement!==menu) {
      showApplicationChoices(false);
      menuButtons.core.after(menuButtons.condition);
      menuButtons.condition.textContent=boundary.label;
    } else if(!boundary && menuButtons.condition.parentElement===menu) {
      applicationChoices.append(menuButtons.condition);
      menuButtons.condition.textContent=ROLE_LABELS.condition;
    }
    const tasks=questionTasks(),choosingApplication=core && !applicationChoices.hidden;
    const choosingEvidence=core && !evidenceChoices.hidden;
    if(tasks) {
      menuButtons.evidence.setAttribute('aria-controls',evidenceChoices.id);
      menuButtons.evidence.setAttribute('aria-expanded',String(choosingEvidence));
    } else {
      menuButtons.evidence.removeAttribute('aria-controls');
      menuButtons.evidence.removeAttribute('aria-expanded');
    }
    // Keep shared choices in the same order when returning from another question.
    if(menuTasks!==tasks) {
      menuTasks=tasks;
      for(const [code,button] of fieldButtons) {
        button.textContent=guidedCard() && entry.object_type==='recommendation' ?
          ({K01:'Specifieke doelgroep',K03:'Specifieke situatie'})[code] || vocabulary[code].label : vocabulary[code].label;
        if(!tasks?.[code]) button.remove();
        else if(code==='K12') menuButtons.evidence.before(button);
        else (tasks[code].role==='evidence' ? evidenceChoices : applicationChoices).append(button);
      }
    }
    if(tasks?.K12) fieldButtons.get('K12').hidden=!core || selectingDocument || choosingApplication || choosingEvidence;
    documentChoices.hidden=!selectingDocument;
    for(const button of documentChoices.children) {
      button.hidden=button.dataset.documentAdd!==selectingDocument;
      button.disabled=!!documentFields.get(button.dataset.documentAdd)?.pending;
    }
    menuButtons.core.hidden=choosingApplication || choosingEvidence || selectingDocument;
    for(const field of ['defined_term','definiens_span'])
      menuButtons[field].hidden=!canBindDefinition(field,target);
    for(const [role] of APPLICATION_ROLES)
      menuButtons[role].hidden=!core || selectingDocument || !supportsRole(role) || !!tasks && !boundary;
    applicationButton.hidden=!!boundary || !core || choosingEvidence || selectingDocument || !APPLICATION_ROLES.some(([role])=>supportsRole(role));
    for(const [role] of EXTRA_ROLES)
      menuButtons[role].hidden=selectingDocument || !core || choosingApplication || !supportsRole(role) ||
        choosingEvidence && role!=='evidence' || !!tasks && role==='exception' || (role==='strength_label' && entry.object_type!=='recommendation');
    if(sharing?.picking) for(const child of menu.children) child.hidden=child!==useReplacement;
    menu.hidden=false;
    // Below the selection: a phone shows its own menu above it.
    const rects=[...range.getClientRects()].filter(r=>r.width || r.height),last=rects.at(-1) || range.getBoundingClientRect();
    const box=host.getBoundingClientRect(),room=host.clientWidth-menu.offsetWidth-8;
    menu.style.top=(last.bottom-box.top+host.scrollTop+6)+'px';
    menu.style.left=Math.max(8,Math.min((rects[0] || last).left-box.left+host.scrollLeft,room))+'px';
  }
  function documentSuggestions(dd,field) {
    const {role,label,revision}=field;
    for(const span of field.ranges) {
      if(entry.ranges.some(a=>sameRole(a,span))) continue;
      const declined=entry.document_links?.find(a=>a.revision===revision && sameRole(a,span));
      if(declined) {
        const undo=action(dd,'Afwijzing ongedaan maken',()=>{
          entry.document_links=entry.document_links.filter(a=>a!==declined);change();runCheck();
        });
        undo.setAttribute('aria-label','Afwijzing ongedaan maken: '+span.quote);
        undo.disabled=deriving || finalizing || saving;
        continue;
      }
      const origin=passageLink(span,'Voorstel uit richtlijn · '+label+' · versie '+revision);
      const [yes,no]=proposalLine(dd,span,origin,'Overnemen op deze kaart','Afwijzen voor deze kaart',accepted=>{
        if(deriving || finalizing || saving || field.revision!==revision) return;
        if(accepted) {
          // Keep the worker's pending, unrelated selection when binding this exact role.
          const pending=entry.pending_range;
          try {entry=bindRange(entry,span,{role},fieldContract).entry;}
          catch(error) {status(error.message);return;}
          entry.pending_range=pending;
        }
        entry.document_links=(entry.document_links || []).filter(a=>!sameRole(a,span));
        const {block_id,start,end}=span;
        entry.document_links.push({role,revision,block_id,start,end,accepted});
        change();render();runCheck();
      });
      yes.dataset.documentLink='accept';no.dataset.documentLink='decline';
      yes.disabled=no.disabled=deriving || finalizing || saving;
    }
  }
  function targetRow(role,task){
    if(task && !state.card_tasks?.[entry.object_type]?.[task]) return 'previous';
    if(finding() && task==='K06') return 'criteria';
    if(finding() && task==='K12') return 'certainty';
    if(finding() && role==='evidence' && !task) return 'previous';
    if(APP_ROLES.has(role)) return supportsRole(role) ? role : 'previous';
    return role==='strength_label' ? role : 'context';
  }

  function renderSearch(rows) {
    if(!built() && !appProposals.length && !searching() && (!hasCore() || Object.keys(questionTasks()).some(needsTask))) {
      const box=document.createElement('dd');
      box.className='annotation-search';
      const search=action(box,'Zoek aanvullende informatie',async()=>{
        if(!hasCore()) await useAs('core');
        if(hasCore() && !saveIssue) await proposeApplication();
      });
      search.id='annotation-application-fill';
      search.dataset.focusKey='search';
      search.disabled=deriving || finalizing || saving || !!(hasCore() && selected);
      rows.append(box);
    }
    if(fieldSearches.size || appProposals.length || appRequest) {
      const results=applicationActions();
      if(results.childElementCount) rows.append(results);
    }
  }

  // Replace only this binding. Keep siblings on a multi-label passage and
  // validate the replacement with the same contract as a source selection.
  function relabel(anchor,task,code) {
    const strength=anchor===entry.recommendation_strength_label;
    if(deriving || saving || finalizing || selected || anchor.shared ||
       !(strength || entry.ranges.includes(anchor)) || inherited(anchor)) return;
    const target=questionTasks()[code];
    const role=target?.role || 'context';
    const original=entry;
    entry=clone(entry);
    try {
      if(strength) delete entry.recommendation_strength_label;
      else {
        const index=original.ranges.indexOf(anchor);
        if(task && anchor.tasks.length>1)
          setRangeTasks(entry.ranges[index],anchor.tasks.filter(t=>t!==task),vocabulary);
        else {
          entry.ranges.splice(index,1);
          clearDependentFields(anchor);
        }
      }
      const {block_id,start,end,quote}=anchor;
      if(role==='strength_label') {
        if(entry.recommendation_strength_label) throw Error('Verwijder eerst het andere sterktelabel.');
        entry.recommendation_strength_label={block_id,start,end,quote};
      } else {
        if(entry.ranges.some(span=>span.role===role && sameSpan(span,anchor) &&
          (!target || span.tasks?.includes(code) || inherited(span)))) throw Error('Deze passage heeft dit label al.');
        entry=bindRange(entry,anchor,{role,task:target ? code : undefined,vocabulary,evidenceFunction:'supported_by'},fieldContract).entry;
        if(role==='evidence') entry.evidence_not_applicable=false;
      }
    } catch(error) {entry=original;status(error.message);return;}
    if(task) clearFieldSearch(task);
    clearFieldSearch(code);
    change();render();runCheck();
    el('simple-rows').querySelector('[data-row='+targetRow(role,code==='context' ? null : code)+'] button')?.focus();
  }

  function correction(parent,anchor,task) {
    const select=document.createElement('select');
    select.setAttribute('aria-label','Label wijzigen voor '+anchor.quote);
    select.add(new Option('Label wijzigen',''));
    const current=anchor===entry.recommendation_strength_label ? 'K07' : task || 'context';
    for(const [code,field] of Object.entries(questionTasks())) {
      if(code!==current) select.add(new Option(field.label,code));
    }
    if(current!=='context') select.add(new Option('Aanvullende context','context'));
    select.addEventListener('change',()=>{
      if(select.value) relabel(anchor,task,select.value);
      select.value='';
    });
    parent.append(select);
  }

  function renderRows() {
    sharing?.beginRows();
    const boundary=definitionTask();
    const core=entry.ranges.filter(a=>a.role==='core');
    // A single anchor can have both compatible and earlier labels after a question change.
    const links=entry.ranges.filter(a=>a.role!=='core' && !(confirmedContext && currentContext(a))).flatMap(anchor=>
      (anchor.tasks || [null]).map(task=>({anchor,task,row:targetRow(anchor.role,task)})));
    const linksFor=key=>links.filter(link=>link.row===key);
    const previous=linksFor('previous'),evidence=linksFor('evidence');
    const done=entry.status==='ready' && dirty===committed && !built(),current=checkIsCurrent(),provisional=!core.length && !!selected;
    const guided=guidedCard();
    const subject=boundary ? 'begripsomschrijving' : finding() ? 'kennisbevinding' : 'aanbeveling';
    const instruction=needsQuestion() ? '' : guided ? 'Selecteer de '+subject+' in de bron' : 'Selecteer de uitspraak in de bron';
    el('editor-inputs').toggleAttribute('data-guided-card',guided);
    const focusKey=el('simple-rows').contains(document.activeElement) && document.activeElement.dataset.focusKey;
    el('simple-heading').textContent=!core.length && !selected ? instruction : done && !guided ? 'Klaar voor documentcontrole' : '';
    el('simple-heading').hidden=!el('simple-heading').textContent;
    const findings=current ? check.findings : [],signals=current ? check.signals || [] : [],proposals=openProposals();
    const rows=el('simple-rows'),showType=!question && !entry.disposition && core.length>0 && !deriving;
    for(const child of [...rows.childNodes]) if(!showType || (child!==typeDt && child!==typeDd)) child.remove();
    let beforeType=typeDt.isConnected ? typeDt : null;
    const hint=(dd,value)=>{const p=document.createElement('p');p.textContent=value;p.className='annotation-hint';dd.append(p);};
    const sign=(parent,glyph,label,run,pressed=null)=>{const button=document.createElement('button');button.type='button';button.className='annotation-sign';button.textContent=glyph;button.setAttribute('aria-label',label);button.title=label;if(pressed!==null) button.setAttribute('aria-pressed',String(pressed));button.addEventListener('click',run);parent.append(button);return button;};
    const line=(dd,value,label,remove,anchor,task)=>{
      const div=document.createElement('div'),p=document.createElement('p');div.className='annotation-line';
      const origin=anchor && entry.document_links?.find(item=>item.accepted && sameRole(item,anchor));
      if(origin) {
        const source=passageLink(anchor,'Richtlijn · '+documentLabels[origin.role]+' · versie '+origin.revision);
        source.className='annotation-proposal-label';p.append(source);
      } else if(guided && anchor && !anchor.shared) {
        const source=passageLink(anchor,task ? vocabulary[task].label : 'Bron bekijken');
        source.className='annotation-proposal-label';p.append(source);
      } else if(task && (!questionTasks()?.[task] || ['scope','context','evidence'].includes(dd.dataset.row))) {
        const source=passageLink(anchor,vocabulary[task].label);
        source.className='annotation-proposal-label';p.append(source);
      }
      if(anchor?.shared && sharing) {
        const source=passageLink(anchor,'Gedeeld · versie '+anchor.shared.revision);
        source.className='annotation-proposal-label';p.append(source);
        label='Alleen hier ontkoppelen · '+value;
        remove=()=>sharing.unlink(anchor);
      }
      const quote=document.createElement('span');quote.textContent=value;
      p.append(quote);div.append(p);dd.append(div);
      if(anchor && dd.dataset.row!=='core' && dd.dataset.row!=='strength_label' && !origin && (!anchor.tasks || !task || task===anchor.tasks[0])) sharing?.attach(p,anchor);
      if(guided && anchor && !origin && !anchor.shared && !selected && !built() &&
         (task || ['strength_label','context'].includes(dd.dataset.row)) && anchor.role!=='list_introduction')
        correction(p,anchor,task);
      sign(div,'−',label,remove);
    };
    const linkedLine=(dd,{anchor,task})=>{
      if(!task) {
        line(dd,anchor.quote,'Weghalen: '+anchor.quote,()=>removeRange(anchor),anchor);
        return;
      }
      const label=vocabulary[task].label;
      line(dd,anchor.quote,label+' weghalen: '+anchor.quote,()=>removeRange(anchor,task),anchor,task);
    };
    // #1067: a '?' opens what to select in this row, under the row itself; it stays open while you work.
    const explain=(name,dd,key,label)=>{
      const button=document.createElement('button'),box=document.createElement('div');
      button.type='button';button.className='annotation-help-toggle';button.textContent='?';
      button.setAttribute('aria-label','Uitleg bij '+label);button.setAttribute('aria-controls','annotation-help-'+key);
      button.setAttribute('aria-expanded',String(helpOpen.has(key)));
      box.id='annotation-help-'+key;box.className='annotation-help';box.hidden=!helpOpen.has(key);
      const parts=finding() && FINDING_HELP[key] ? FINDING_HELP[key] :
        boundary && DEFINITION_HELP[key] ? DEFINITION_HELP[key] : key==='core' && entry.object_type==='recommendation'
        ? [...HELP.core, 'Een los sterktelabel kun je apart aanwijzen.'] : HELP[key];
      for(const part of parts) {
        const p=document.createElement('p');p.textContent=part;box.append(p);
      }
      button.addEventListener('click',()=>{
        const open=!helpOpen.has(key);if(open) helpOpen.add(key);else helpOpen.delete(key);
        button.setAttribute('aria-expanded',String(open));box.hidden=!open;
      });
      name.append(button);dd.append(box);
    };
    const row=(key,label,build)=>{
      const kind=key==='type',dt=kind ? typeDt : document.createElement('dt'),dd=kind ? typeDd : document.createElement('dd');
      const name=document.createElement('span'),text=document.createElement('span');
      if(kind) {dt.replaceChildren();for(const child of [...dd.childNodes]) if(child!==kindBox) child.remove();}
      else {dt.dataset.row=key;dd.dataset.row=key;}
      if(applicationRoles.has(key) || key==='exception' || key==='context' || key==='criteria') dt.dataset.related='true';
      text.textContent=label;name.className='annotation-row-name';name.append(text);dt.append(name);
      if(HELP[key]) explain(name,dd,key,label);
      if(kind && kindBox.parentNode===dd) for(const child of [...dd.childNodes]) if(child!==kindBox) dd.insertBefore(child,kindBox);
      build(dd);
      if(!confirmedContext && !boundary && core.length && documentFields.has(key)) documentSuggestions(dd,documentFields.get(key));
      for(const proposal of appProposals.filter(p=>targetRow(p.role,p.task)===key)) applicationLine(dd,label,proposal);
      if(kind) {if(!dt.isConnected) rows.append(dt,dd);beforeType=null;}
      else if(beforeType) {rows.insertBefore(dt,beforeType);rows.insertBefore(dd,beforeType);}
      else rows.append(dt,dd);
    };
    // A recorded source disposition shows its category in the card.
    if(entry.disposition) {
      const reasons=Object.values(fieldContract.source_roles).flat();
      const kind=reasons.find(r=>r.value===entry.disposition.reason)?.label || 'Geen uitspraak';
      row('disposition','Geen uitspraak: '+kind.toLowerCase(),dd=>{for(const a of core) line(dd,a.quote,'Weghalen: '+a.quote,()=>{discardObject().catch(()=>{});});});
      el('simple-status').textContent='';el('simple-notes').replaceChildren();
      return;
    }
    // Keep an untyped draft intact until its owner chooses the question, including a pending selection.
    if(needsQuestion() && entry.revision) {
      if(core.length) row('core','Uitspraak',dd=>{for(const a of core) hint(dd,a.quote);});
      if(selected) row('pending','Selectie',dd=>hint(dd,selected.quote));
      el('simple-status').textContent='';el('simple-notes').replaceChildren();
      return;
    }
    if(core.length || provisional || !guided && questionTasks()) row('core','Uitspraak',dd=>{
      if(provisional) line(dd,selected.quote,'Selectie weghalen',()=>removeStatement(),guided ? selected : null);
      for(const a of core) line(dd,a.quote,'Weghalen uit de uitspraak: '+a.quote,()=>removeStatement(a),guided ? a : null);
      if(boundary && core.length && !entry.field_evidence?.subject_span?.span) {
        const term=entry.field_evidence?.defined_term?.span;
        const name=term && literal(term);
        if(hasDefinition()) {
          const meaning=literal(entry.field_evidence.definiens_span.span);
          if(name && meaning) hint(dd,'Begrip ‘'+name+'’ met omschrijving ‘'+meaning+'’.');
        } else if(findings.some(item=>item.code==='annotation_definition_incomplete')) {
          if(!term || (core.length===1 && sameSpan(core[0],term) && name.includes(' ')))
            hint(dd,'Staat alles al in de uitspraak? Selecteer daarin het begrip en kies Begrip. Selecteer daarna de omschrijving en kies Omschrijving.');
          else if(name && (core.length>1 || !sameSpan(core[0],term)))
            hint(dd,'Begrip ‘'+name+'’. Selecteer de omschrijving binnen de uitspraak en kies Omschrijving.');
        }
      }
      if(signals.some(item=>broken.has(item.code))) hint(dd,'Dit lijkt een afgebroken zin. Is de hele zin geselecteerd?');
      if(!guided && questionTasks() && signals.some(item=>item.code==='recommendation_semantics_open'))
        hint(dd,'De reviewer stelt richting en sterkte vast. Ontbreekt er tekst? Voeg die toe aan de uitspraak of wijs een los sterktelabel aan.');
    });
    // #1067: the kind of statement is a row like the others: Metis proposes it, anyone working in the card corrects it.
    if(showType) row('type','Soort',dd=>{
      // The control stays mounted (see typeDd), so a choice in progress keeps its focus.
      if(document.activeElement!==kindSelect) kindSelect.value=entry.object_type || '';
      kindSelect.disabled=saving;kindSelect.options[0].disabled=!!entry.object_type;
      if(kindBox.parentNode!==dd) dd.append(kindBox);
      hint(dd,entry.object_type ? 'Klopt het soort niet? Kies het juiste soort.' : 'Metis kon het soort niet bepalen. Kies het soort.');
    });
    if(core.length || provisional || !guided && questionTasks()) {
      const showRole=role=>!guided || linksFor(role).length ||
        appProposals.some(p=>targetRow(p.role,p.task)===role);
      if(!guided && !boundary) {
        const application=document.createElement('dt');
        application.className='annotation-row-group';application.textContent='Toepassing';rows.append(application);
        if(core.length) rows.append(applicationActions());
      }
      if(guided && findings.some(f=>f.code==='annotation_application_conflict')) documentPanel.open=true;
      for(const [role] of APPLICATION_ROLES) if(supportsRole(role) && showRole(role)) row(role,roleLabel(role),dd=>{
        for(const link of linksFor(role)) linkedLine(dd,link);
      });
      if(!guided && boundary && core.length && needsBoundary() && !built()) rows.append(applicationActions());
      if(supportsRole('exception') && showRole('exception')) row('exception',ROLE_LABELS.exception,dd=>{
        for(const link of linksFor('exception')) linkedLine(dd,link);
      });
      if(finding() && showRole('criteria')) row('criteria',findingTasks.K06.label,dd=>{
        for(const link of linksFor('criteria')) linkedLine(dd,link);
      });
      if(supportsRole('context') && (showRole('context') || proposals.length)) row('context',ROLE_LABELS.context,dd=>{
        const context=linksFor('context');
        for(const a of context) linkedLine(dd,a);
        for(const proposal of proposals) {
          const div=document.createElement('div'),text=document.createElement('p'),label=document.createElement('span'),quote=document.createElement('span'),signs=document.createElement('span');
          div.className='annotation-line annotation-proposal';label.className='annotation-proposal-label';label.textContent='Voorstel van Metis';
          quote.textContent=proposal.quote;text.append(label,quote);signs.className='annotation-signs';
          sign(signs,'+','Toevoegen aan Aanvullende context: '+proposal.quote,()=>{answerProposal(proposal,true).catch(()=>{});}).dataset.proposal='add';
          sign(signs,'−','Afwijzen, hoort er niet bij: '+proposal.quote,()=>{answerProposal(proposal,false).catch(()=>{});}).dataset.proposal='decline';
          div.append(text,signs);dd.append(div);
        }
        if(asked && proposals.length) hint(dd,'Beantwoord eerst het voorstel: + voegt de tekst toe, − wijst het af.');
        if(!guided && !context.length && !proposals.length && signals.some(item=>leaning.has(item.code))) hint(dd,'De uitspraak leunt mogelijk op andere tekst. Hoort er een zin bij?');
      });
      if(entry.object_type==='recommendation' && (core.length || questionTasks()) && (showRole('strength_label') || entry.recommendation_strength_label)) row('strength_label','Sterktelabel',dd=>{
        const label=entry.recommendation_strength_label;
        if(label) line(dd,label.quote,'Sterktelabel weghalen',()=>{
          delete entry.recommendation_strength_label;
          change();render();runCheck();
        },guided ? label : null);
      });
      if(finding() && showRole('certainty')) row('certainty',findingTasks.K12.label,dd=>{
        for(const link of linksFor('certainty')) linkedLine(dd,link);
      });
      if(supportsRole('evidence') && (showRole('evidence') || entry.evidence_not_applicable)) row('evidence','Onderbouwing',dd=>{
        for(const a of evidence) linkedLine(dd,a);
        // An earlier explicit choice stays visible and removable; the card no longer asks for it.
        if(!evidence.length && entry.evidence_not_applicable) line(dd,'Vastgelegd als niet van toepassing.','Keuze weghalen: niet van toepassing',()=>{setNoEvidence(false).catch(()=>{});});
        if(!guided && core.length && !evidence.length && !entry.evidence_not_applicable) hint(dd,finding() ?
          'Staat er wetenschappelijke onderbouwing of een deskundigenoordeel in de bron? Selecteer de tekst en kies Onderbouwing.' :
          'Niets gekoppeld. Staat de onderbouwing in de bron? Selecteer haar en kies Onderbouwing.');
      });
      if(previous.length || boundary && entry.evidence_not_applicable) row('previous','Eerdere koppelingen',dd=>{
        hint(dd,boundary ? 'Controleer welke koppelingen bij dit begrip horen. Verwijder wat hier niet van toepassing is.' :
          'Controleer deze koppelingen na de vraagwissel. Verwijder ze en wijs de passages zo nodig opnieuw aan.');
        for(const link of previous) linkedLine(dd,link);
        if(boundary && entry.evidence_not_applicable) line(dd,'Vastgelegd als niet van toepassing.','Keuze weghalen: niet van toepassing',()=>{setNoEvidence(false).catch(()=>{});});
      });
    }
    if(guided && (core.length || provisional) && !confirmingDiscard && !sharing?.open) {
      renderSearch(rows);
      if(focusKey) rows.querySelector('[data-focus-key="'+focusKey+'"]')?.focus({preventScroll:true});
    }
    const progress=el('simple-status');
    if(deriving) progress.textContent=[
      guided ? '' : 'Metis leest de uitspraak…',queued ? 'Je selectie wordt daarna toegevoegd.' : ''
    ].filter(Boolean).join(' ');
    else if(lostSelection) progress.textContent=lostSelection;
    else if(core.length && selected) progress.textContent='Kies bij je selectie welke rol de tekst heeft.';
    else if(guided || !core.length) progress.textContent='';
    else progress.textContent=done ? 'Dit is geen inhoudelijke goedkeuring of publicatie.' : checking ? 'Controleren…' : '';
    const notes=el('simple-notes');notes.replaceChildren();
    // A check that failed or never ran must not strand a complete object: offer the retry here.
    if(core.length && !current && !checking && !deriving && !done) {
      const li=document.createElement('li'),button=document.createElement('button');button.type='button';button.className='btn-secondary';
      button.id='annotation-simple-recheck';button.textContent='Opnieuw controleren';button.addEventListener('click',()=>{runCheck();});li.append(button);notes.append(li);
    }
    // Before the statement is committed, the open points are about committing it, which saving does.
    for(const message of core.length ? visibleFindings(findings) : []) {
      const li=document.createElement('li');li.textContent=message;notes.append(li);
    }
  }
  function visibleFindings(findings) {
    const own=finding=>finding.code==='annotation_core_required' && !entry.object_type || finding.code==='annotation_context_proposal_open';
    return findings.filter(f=>!own(f)).map(f=>f.message);
  }

  function render() {renderSourceHighlights();renderCard();}

  // ---- The source: marks for what is linked and proposed, and the selection being made.
  // #1067: re-rendering a source block must not drop a selection the user is making in it. The block's text never
  // changes, so the selection is kept as text positions and put back on the new nodes, direction included.
  function replaceBlock(node, children) {
    const next=document.createElement('div');next.append(...children);
    if(next.innerHTML===node.innerHTML) return;
    const selection=getSelection(), inside=selection.rangeCount && node.contains(selection.anchorNode) && node.contains(selection.focusNode);
    const position=(container,offset)=>{const range=document.createRange();range.setStart(node,0);range.setEnd(container,offset);return range.toString().length;};
    const kept=inside ? [position(selection.anchorNode,selection.anchorOffset),position(selection.focusNode,selection.focusOffset)] : null;
    node.replaceChildren(...next.childNodes);
    if(!kept) return;
    const point=at=>{
      const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);let text,last=null;
      while((text=walker.nextNode())) {if(at<=text.length) return [text,at];at-=text.length;last=text;}
      return last ? [last,last.length] : [node,0];
    };
    selection.setBaseAndExtent(...point(kept[0]),...point(kept[1]));
  }
  function renderSourceHighlights() {
    const ranges = new Map();
    const localIds = new Set([entry.annotation_id, ...state.entries.map(item => item.annotation_id)]);
    for (const mark of state.marks || []) {
      if(localIds.has(mark.annotation_id) || !sourceElements.has(mark.block_id)) continue;
      if(!ranges.has(mark.block_id)) ranges.set(mark.block_id,[]);
      ranges.get(mark.block_id).push({...mark,owner:mark.annotation_id,current:false});
    }
    for (const saved of [...state.entries.filter(e => e.annotation_id !== entry.annotation_id && e.status !== 'withdrawn'),entry]) {
      for (const anchor of saved.ranges || []) {
        if (!ranges.has(anchor.block_id)) ranges.set(anchor.block_id,[]);
        ranges.get(anchor.block_id).push({...anchor,current:saved.annotation_id === entry.annotation_id,owner:saved.annotation_id});
      }
    }
    // A proposal is marked apart: exact source text that is not linked yet.
    for (const proposal of entry ? [...openProposals(), ...appProposals] : []) {
      if (!ranges.has(proposal.block_id)) ranges.set(proposal.block_id,[]);
      ranges.get(proposal.block_id).push({...proposal,proposal:true});
    }
    for (const [id, node] of sourceElements) {
      const text = sourceText.get(id);
      const anchors = ranges.get(id) || [];
      if (!anchors.length) {
        // The server already rendered untouched source text. Preserve its DOM and selection.
        if (node.childNodes.length !== 1 || node.firstChild.nodeType !== Node.TEXT_NODE ||
            node.firstChild.data !== text) {
          replaceBlock(node,[document.createTextNode(text)]);
        }
        continue;
      }
      const chars = Array.from(text);
      const cuts = [...new Set([0,chars.length,...anchors.flatMap(a => [a.start,a.end])])].sort((a,b) => a-b);
      const content = document.createDocumentFragment();
      for (let i=0;i<cuts.length-1;i++) {
        const from=cuts[i], to=cuts[i+1], value=chars.slice(from,to).join('');
        const covering=anchors.filter(a => a.start<=from && a.end>=to);
        if (covering.length) {
          const mark=document.createElement('mark');
          if (covering.some(a => a.proposal)) {mark.dataset.proposal='true';mark.title='Voorstel van Metis';}
          else if (covering.some(a => a.current)) {
            mark.dataset.current='true';
            if (entry.disposition) {
              mark.title='Geen uitspraak';
            } else {
              const current=covering.filter(a=>a.current),roles=current.map(a=>a.role);
              mark.dataset.role=roles.includes('core') ? 'core' : roles.includes('evidence') ? 'evidence' : 'belongs';
              const labels=current.flatMap(a=>a.tasks ? a.tasks.map(code=>vocabulary[code].label) : roleLabel(a.role));
              mark.title=[...new Set(labels)].join(' · ');
            }
          }
          else {mark.dataset.annotation=covering[0].owner;mark.title='Deze annotatie openen';}
          mark.textContent=value;content.append(mark);
        } else content.append(document.createTextNode(value));
      }
      replaceBlock(node,[content]);
    }
  }
  function captureSelection(value, closing=false) {
    handoff=null;
    lastSource=value;
    // A selection made while Metis reads the statement waits; it must not make that answer stale.
    if(deriving && !closing) {queued=value;renderCard();return;}
    showApplicationChoices(false);
    selected=value;lostSelection='';
    el('to-source').href='#'+value.block_id;
    const role=!hasCore() ? 'core' : 'context';
    entry.pending_range={...selected,role,evidence_function:null};
    change();
    if(!closing) onSelection();
  }
  let pressedMark=null;
  function tappedMark(event) {
    const point=event.changedTouches?.[0] || event;
    return pressedMark && event.target.closest?.('mark[data-annotation]')===pressedMark.node &&
      Math.hypot(point.clientX-pressedMark.x,point.clientY-pressedMark.y)<4;
  }
  function rememberSelection(event) {
    if(!contextLoaded || historicalOnly || sharing?.writing || (firstStep && !selectingDocument)) return;
    // Sidebar clicks must never replace an explicitly chosen block with the
    // browser's older, still-visible selection.
    if (event.type==='mouseup' || event.type==='touchend') {
      const started=selectingFromSource; selectingFromSource=false;
      // A click on a restored highlight opens the saved card even if the browser kept the old range.
      if (!started || tappedMark(event)) return;
    } else if (!event.target.closest?.('[data-source-block]') ||
               !['ArrowLeft','ArrowRight','Home','End','Shift'].includes(event.key)) return;
    CSS.highlights?.delete('annotation-origin');
    const selection = window.getSelection();
    if (!selection.rangeCount || selection.isCollapsed) return;
    const range = selection.getRangeAt(0);
    const parent = node => (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement).closest('[data-source-block]');
    const first = parent(range.startContainer), last = parent(range.endContainer);
    if (!first || first !== last) {
      if(sharing?.picking) {replacementSelection=null;renderMenu();status(LOST_SELECTION);return;}
      if(selectingDocument) {documentSelection=null;renderMenu();el('document-instructions').textContent=LOST_SELECTION;return;}
      checkSelection=null;
      if(needsQuestion()) {el('question-help').textContent=LOST_SELECTION;return;}
      if(guidedCard() && !hasCore() && selected) {
        menuClosed=true;lostSelection=LOST_SELECTION;renderCard();
        return;
      }
      // Nothing was selected, so nothing changes: an invalid drag must not create an empty draft.
      const had=!!(selected || entry.pending_range);selected = null;entry.pending_range=null;lostSelection=LOST_SELECTION;
      if(had) change();else renderCard();
      return;
    }
    const prefix = document.createRange(); prefix.selectNodeContents(first); prefix.setEnd(range.startContainer,range.startOffset);
    const endPrefix = document.createRange(); endPrefix.selectNodeContents(first); endPrefix.setEnd(range.endContainer,range.endOffset);
    const value={block_id:first.dataset.sourceBlock,start:Array.from(prefix.toString()).length,end:Array.from(endPrefix.toString()).length,quote:range.toString()};
    if(sharing?.picking) {
      replacementSelection=value;menuClosed=false;lastSource=value;
      el('to-source').href='#'+value.block_id;renderMenu();return;
    }
    if(selectingDocument) {
      documentSelection=value;menuClosed=false;lastSource=value;
      el('to-source').href='#'+value.block_id;renderMenu();return;
    }
    if(needsQuestion()) {
      if(inDocumentCheck()) {
        checkSelection=value;lastSource=value;
        el('question-help').textContent='Kies het type voor deze selectie.';
        renderCard();
      } else el('question-help').textContent='Kies eerst een type.';
      if(event.type!=='keyup' || !event.shiftKey) focusQuestion();
      return;
    }
    // A key that does not change the selection (Escape, Tab back) does not reopen a menu the worker closed.
    if(event.type==='keyup' && selected && ['block_id','start','end'].every(key=>selected[key]===value[key])) return;
    // Shift-click and Shift+arrows move one end of the provisional selection.
    const adjusting=event.shiftKey && selected && value.block_id===selected.block_id &&
      (value.start===selected.start || value.end===selected.end);
    if(guidedCard() && !hasCore() && selected && !sameSpan(selected,value) && !adjusting) {
      bindAs('core',undefined,true);
      if(!hasCore()) return;
      // Preserve the new selection and offer its roles before reading the
      // core. A slow local interpretation must not hold up the source menu.
      readAfterSelection=true;
      startCardSelection(value);
      return;
    }
    startCardSelection(value);
  }
  function startCardSelection(value) {
    menuClosed=false;
    if (clickTime !== null && readyMs !== null && firstSelectionMs === null) firstSelectionMs = elapsedFromClick();
    captureSelection(value);
  }
  document.addEventListener('mouseup',rememberSelection);
  document.addEventListener('touchend',rememberSelection);
  // Starting a new selection in the source puts the menu away; it returns at the new selection. Only its buttons
  // take a click or tap, so the text it lies over stays selectable.
  const startSelecting=event=>{
    const point=event.changedTouches?.[0] || event;
    const mark=event.target.closest?.('mark[data-annotation]');
    pressedMark=mark ? {node:mark,x:point.clientX,y:point.clientY} : null;
    selectingFromSource=!!event.target.closest?.('[data-source-block]');
    if(selectingFromSource && !menu.hidden) dismissMenu();
  };
  document.addEventListener('mousedown',startSelecting);
  document.addEventListener('touchstart',startSelecting);
  document.addEventListener('keyup',rememberSelection);
  document.querySelector('.annotation-document').addEventListener('keydown',event => {
    const node=event.target.closest('[data-source-block]');
    if(node) moveSourceSelection(event,node);
  });
  function moveSourceSelection(event,node) {
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key) || event.altKey || event.metaKey || event.ctrlKey && !['Home','End'].includes(event.key)) return;
    event.preventDefault();
    const selection=window.getSelection(),text=node.textContent;
    const inside=node.contains(selection.anchorNode) && node.contains(selection.focusNode);
    const offset=(container,position)=>{
      const prefix=document.createRange();prefix.selectNodeContents(node);prefix.setEnd(container,position);
      return prefix.toString().length;
    };
    const anchor=inside?offset(selection.anchorNode,selection.anchorOffset):0;
    const focus=inside?offset(selection.focusNode,selection.focusOffset):0;
    const boundaries=[...new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(text)].map(part=>part.index);
    boundaries.push(text.length);
    let next;
    if(event.key==='Home') next=0;
    else if(event.key==='End') next=text.length;
    else if(!event.shiftKey && anchor!==focus) next=event.key==='ArrowLeft'?Math.min(anchor,focus):Math.max(anchor,focus);
    else next=event.key==='ArrowLeft'?boundaries.filter(n=>n<focus).at(-1)??0:boundaries.find(n=>n>focus)??text.length;
    const point=position=>{
      const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);let child,last;
      while((child=walker.nextNode())) {
        if(position<=child.length) return [child,position];
        position-=child.length;last=child;
      }
      return last?[last,last.length]:[node,0];
    };
    const start=point(event.shiftKey?anchor:next),end=point(next);
    selection.setBaseAndExtent(start[0],start[1],end[0],end[1]);
    // The existing keyup handler captures exact source codepoint offsets;
    // source text and the save/receipt owner remain unchanged.
  }
  const sourcePane=document.querySelector('.annotation-document');
  const sourceToolbar=sourcePane.querySelector('.annotation-document-tools'),pageNav=el('page-nav');
  const sourceHost=el('source-windows'),beforeSource=el('source-before'),afterSource=el('source-after');
  let displayed=state.source_window && {...state.source_window},windowRequest=null;
  const sourceParams=()=>({document:state.snapshot_id,extraction_hash:state.extraction_hash,normalization:state.normalization});
  function fitSourcePane() {
    const workplace=sourcePane.closest('.annotation-workplace');
    const top=workplace.getBoundingClientRect().top + window.scrollY;
    workplace.style.setProperty('--annotation-pane-height', `${Math.max(256,window.innerHeight-top-16)}px`);
  }
  function visibleSourceNode(selector) {
    const top=sourceToolbar.getBoundingClientRect().bottom;
    const bottom=sourcePane.getBoundingClientRect().bottom;
    return [...sourceHost.querySelectorAll(selector)].find(node=>{
      if(!node.matches('summary') && node.closest('details:not([open])')) return false;
      const box=node.getBoundingClientRect();
      return box.height>0 && box.bottom>top && box.top<bottom;
    });
  }
  const checkSidebar = el('document-check-sidebar');
  const checkHeading = el('document-check-heading');
  let chosenSection = parameters.get('block') || anchorId(location.hash);
  let savedDisclosure;

  function placeDocumentCheckCard() {
    const anchor = checkSelection || selected || entry.ranges.find(range=>range.role==='core') || entry.pending_range;
    const source = sourceElements.get(anchor?.block_id);
    const target = source?.isConnected ? source.parentElement : sourceToolbar;
    if(target.nextElementSibling!==controls) target.after(controls);
    controls.toggleAttribute('data-card-open',Boolean(checkSelection || selected || entry.revision));
    el('to-controls').hidden=!controls.hasAttribute('data-card-open');
  }

  function mountDocumentCheck() {
    const contents=workplace.querySelector('.annotation-contents');
    sectionRecovery(contents);
    if(contents && contents.parentElement!==checkSidebar) checkSidebar.prepend(contents);
    const panel=documentCheckHost.querySelector('.annotation-document-check');
    if(!panel) {
      checkSidebar.hidden=!contents;
      return;
    }
    if(state.selection_types && !savedDisclosure) {
      for(const id of ['filters','views','pages']) el(id).hidden=true;
      el('saved-summary').classList.remove('sr-only');
      orderLabel.hidden=false;
      el('saved').prepend(orderLabel);
      const card=controls.querySelector('.annotation-current-card');
      if(card) card.replaceWith(...card.childNodes);
      controls.classList.remove('with-overview');
      savedDisclosure=document.createElement('div');
      savedDisclosure.className='annotation-check-saved';
      el('saved-heading').textContent='Geselecteerde kennisobjecten';
      savedDisclosure.append(el('saved'));
    }
    if(!savedDisclosure) {
      const summary=document.createElement('summary');
      summary.textContent='Opgeslagen annotaties';
      savedDisclosure=document.createElement('details');
      savedDisclosure.className='annotation-check-saved';
      savedDisclosure.append(summary,el('saved'));
    }
    savedDisclosure.querySelector('[data-check-history]')?.remove();
    const history=panel.querySelector('[data-check-history]');
    if(history) savedDisclosure.append(history);
    if(documentCheckHost.parentElement!==checkSidebar) checkSidebar.append(documentCheckHost,el('document-check-feedback'));
    const findings=panel.querySelector('[data-document-annotation-findings]');
    if(state.selection_types) findings.before(savedDisclosure);
    else findings.after(savedDisclosure);
    const resume=panel.querySelector('[data-resume-annotations]') || checkHeading.querySelector('[data-resume-annotations]');
    const heading=panel.querySelector('#annotation-document-check-title');
    if(heading && resume) {
      resume.href=readerUrl();
      checkHeading.replaceChildren(heading,resume);
      checkHeading.hidden=false;
    }
    if(state.selection_types && resume) {
      const actions=panel.querySelector('[data-document-check-build]');
      if(actions) actions.prepend(resume);
    }
    checkSidebar.hidden=false;
    el('to-controls').hidden=!controls.hasAttribute('data-card-open');
  }
  const contentsMode = document.documentElement.dataset;
  const contentsPreference = 'metis-annotation-contents:annoteren';
  const contentsToggle = () => workplace.querySelector('.annotation-contents-toggle');

  // The only writer of section confirmations is the existing form in Annoteren.
  function sectionRecovery(contents) {
    if(!state.selection_types || !inDocumentCheck() || !contents) return;
    const sections=contents.querySelectorAll('li[data-chapter-status]');
    sections.forEach((section,index)=>{
      const form=section.querySelector('form[data-coverage-kind=section]');
      if(!form) return;
      const button=document.createElement('button');
      button.type='button';
      button.textContent='Nakijken in Annoteren';
      button.setAttribute('aria-label',button.textContent+' · '+section.querySelector('a').title);
      const block=form.elements.section.value;
      button.addEventListener('click',()=>{
        const url=readerUrl({block_id:block});
        url.searchParams.set('section_offset',String(index-index%state.coverage_page_size));
        leaveFor(url);
      });
      const recovery=document.createElement('div');
      recovery.dataset.coverageKind='section';
      recovery.append(button);
      form.replaceWith(recovery);
    });
  }

  function syncContentsToggle() {
    const button = contentsToggle();
    if (!button) return;
    const collapsed = contentsMode.annotationContents === 'collapsed';
    button.setAttribute('aria-expanded', String(!collapsed));
    button.title = collapsed ? 'Inhoudsopgave uitklappen' : 'Inhoudsopgave inklappen';
    button.disabled = false;
  }

  function syncCurrentContents() {
    const contents = workplace.querySelector('.annotation-contents');
    if (!contents) return;
    const node = visibleSourceNode('[data-source-block]');
    let current = null;
    if (inDocumentCheck()) {
      const links=[...contents.querySelectorAll('#annotation-contents-list > li > a')];
      current=links.find(link=>anchorId(link.hash)===chosenSection) || links[0] || null;
      chosenSection=current ? anchorId(current.hash) : '';
      for(const link of links) {
        const active=link===current;
        link.parentElement.toggleAttribute('data-check-section-current',active);
        const finding=link.parentElement.querySelector('.annotation-section-finding');
        if(finding) finding.hidden=!active;
      }
    } else if (node && contentsMode.annotationView === 'annoteren') {
      const firstVisible = Number(node.dataset.sourcePosition);
      const headings = contentsMode.annotationContents === 'collapsed'
        ? '[data-contents-top][data-contents-position]'
        : '[data-contents-position]';
      for (const heading of contents.querySelectorAll(headings)) {
        if (Number(heading.dataset.contentsPosition) > firstVisible) break;
        current = heading.querySelector('a');
      }
    }
    const before = contents.querySelector('[aria-current=location]');
    if (before !== current) {
      before?.removeAttribute('aria-current');
      current?.setAttribute('aria-current', 'location');
    }
  }

  function setContents(next, button) {
    const selection = window.getSelection();
    const sourceSelection = selection.rangeCount && !selection.isCollapsed &&
      sourcePane.contains(selection.anchorNode) && sourcePane.contains(selection.focusNode);
    const anchor = sourceSelection && [selection.anchorNode, selection.anchorOffset,
      selection.focusNode, selection.focusOffset];
    const top = visibleSourceNode('[data-source-block]');
    const offset = top && top.getBoundingClientRect().top - sourceToolbar.getBoundingClientRect().bottom;
    contentsMode.annotationContents = next;
    try { localStorage.setItem(contentsPreference, next); } catch (_) { /* Keep the choice in this view. */ }
    syncContentsToggle();
    button.focus({preventScroll: true});
    if (anchor) selection.setBaseAndExtent(...anchor);
    fitSourcePane();
    if (top) sourcePane.scrollTop += top.getBoundingClientRect().top -
      sourceToolbar.getBoundingClientRect().bottom - offset;
    syncReadingPage();
    renderMenu();
  }

  workplace.addEventListener('mousedown', event => {
    // Keep an active source selection when the pointer moves to the contents control.
    const selection = window.getSelection();
    if (event.target.closest('.annotation-contents-toggle') && !selection.isCollapsed &&
        sourcePane.contains(selection.anchorNode)) event.preventDefault();
  });
  workplace.addEventListener('click', event => {
    const button = event.target.closest('.annotation-contents-toggle');
    if (button && contentsMode.annotationView === 'annoteren') {
      setContents(contentsMode.annotationContents === 'collapsed' ? 'expanded' : 'collapsed', button);
    }
  });
  syncContentsToggle();

  let readingFrame=0;
  function syncReadingPage() {
    if(readingFrame) return;
    readingFrame=requestAnimationFrame(()=>{
      readingFrame=0;
      if (pageNav) {
        const section=visibleSourceNode('.annotation-page[data-source-page]:not([data-source-page=""])');
        if(section) pageNav.value='source-page-'+section.dataset.sourcePage;
      }
      syncCurrentContents();
    });
  }
  function scrollToSource(node) {
    sourcePane.scrollTop+=node.getBoundingClientRect().top-sourceToolbar.getBoundingClientRect().bottom-8;
    syncReadingPage();
  }
  fitSourcePane();
  addEventListener('resize',()=>{fitSourcePane();syncReadingPage();});
  sourceHost.addEventListener('toggle',syncReadingPage,true);
  function showSourceControls() {
    if(!beforeSource || !displayed) return;
    beforeSource.hidden=displayed.start===0;
    afterSource.hidden=displayed.end>=displayed.total;
    beforeSource.disabled=afterSource.disabled=Boolean(windowRequest);
    sourceHost.setAttribute('aria-busy', Boolean(windowRequest));
  }
  async function sourceResponse(path,params,signal) {
    let response;
    try {
      response=await fetch(path+'?'+new URLSearchParams(params),{cache:'no-store',signal});
    } catch(error) {
      if(signal.aborted) throw error;
      throw new Error('Geen verbinding met de server. Je werk staat hier nog. Probeer opnieuw.');
    }
    if(response.status===401) throw new Error('Je sessie is verlopen. Meld je opnieuw aan om deze bron te openen.');
    if(response.status===403) throw new Error('Je hebt geen toegang meer tot deze bron.');
    if(response.status===404) throw new Error('Deze passage of kaart is niet meer beschikbaar. Kies een sectie uit de inhoudsopgave.');
    if(response.status===409) throw new Error('De bron of je werk is gewijzigd. Open de werkplek opnieuw.');
    if(!response.ok) throw new Error('De tekst kon niet worden geladen. Probeer opnieuw.');
    return response.json();
  }
  function joinSourceBoundary(existing,incoming,prepend) {
    if(existing?.matches('.annotation-page') && incoming?.matches('.annotation-page') &&
       existing.dataset.sourcePage===incoming.dataset.sourcePage) {
      const left=prepend?incoming:existing,right=prepend?existing:incoming;
      const rowEnd=left.lastElementChild,rowStart=right.firstElementChild.nextElementSibling;
      if(rowEnd?.matches('.annotation-toc-row') && rowStart?.matches('.annotation-toc-row[data-toc-continuation]')) {
        rowEnd.append(' ',...rowStart.childNodes);
        rowStart.remove();
      }
      if(!existing.id && incoming.id) existing.id=incoming.id;
      incoming.firstElementChild.remove();
      if(prepend) existing.firstElementChild.after(...incoming.childNodes);
      else existing.append(...incoming.childNodes);
      incoming.remove();
    } else if(existing?.matches('.annotation-toc') && incoming?.matches('.annotation-toc')) {
      const heading=existing.firstElementChild;
      incoming.firstElementChild.remove();
      joinSourceBoundary(prepend?heading.nextElementSibling:existing.lastElementChild,
        prepend?incoming.lastElementChild:incoming.firstElementChild,prepend);
      if(prepend) heading.after(...incoming.childNodes);
      else existing.append(...incoming.childNodes);
      incoming.remove();
    }
  }
  function insertWindow(data,direction) {
    const template=document.createElement('template');
    template.innerHTML=data.html;
    const arriving=template.content;
    const next=data.source_window;
    const append=direction==='after' && next.start===displayed.end;
    const prepend=direction==='before' && next.end===displayed.start;
    const adjacent=append || prepend;
    if(!adjacent) {
      if(inDocumentCheck() && sourceHost.contains(controls)) sourceToolbar.after(controls);
      sourceElements.clear();
      sourceHost.replaceChildren();
      state.marks=[];
    }
    const original=prepend ? visibleSourceNode('[data-source-block],.annotation-toc > summary') : null;
    const top=original?.getBoundingClientRect().top;
    const added=new Set();
    for(const node of arriving.querySelectorAll('[data-source-block]')) {
      const id=node.dataset.sourceBlock;
      if(sourceElements.has(id)) {
        const wrapper=node.parentElement;
        node.remove();
        if(wrapper && !wrapper.querySelector('[data-source-block]')) wrapper.remove();
        continue;
      }
      added.add(id);
      sourceElements.set(id,node);
      sourceText.set(id,node.textContent);
    }
    for(const section of arriving.querySelectorAll('.annotation-page')) {
      if(!section.querySelector('[data-source-block]')) section.remove();
      else if(section.id && document.getElementById(section.id)) section.removeAttribute('id');
    }
    for(const contents of arriving.querySelectorAll('.annotation-toc')) {
      if(!contents.querySelector('.annotation-page')) contents.remove();
    }
    if(adjacent) joinSourceBoundary(prepend?sourceHost.firstElementChild:sourceHost.lastElementChild,
      prepend?arriving.lastElementChild:arriving.firstElementChild,prepend);
    if(prepend) sourceHost.prepend(arriving); else sourceHost.append(arriving);
    displayed={start:adjacent?Math.min(next.start,displayed.start):next.start,
      end:adjacent?Math.max(next.end,displayed.end):next.end,total:next.total,
      previous_start:append?displayed.previous_start:next.previous_start};
    state.marks=[...(state.marks || []),...(data.marks || []).filter(mark=>added.has(mark.block_id))];
    renderSourceHighlights();
    if(inDocumentCheck()) placeDocumentCheckCard();
    if(original?.isConnected) sourcePane.scrollTop+=original.getBoundingClientRect().top-top;
    if(!adjacent) sourcePane.scrollTop=0;
    syncReadingPage();
  }
  function loadWindow(params,direction='jump') {
    const key=JSON.stringify(params);
    if(windowRequest?.key===key) return windowRequest.promise;
    windowRequest?.controller.abort();
    const controller=new AbortController();
    const request={key,controller};
    windowRequest=request;
    showSourceControls();
    el('window-status').textContent='Brontekst laden…';
    request.promise=(async()=>{
      try {
        const data=await sourceResponse('/annotations/source-window',{...sourceParams(),...params},controller.signal);
        if(windowRequest!==request) return false;
        if(['snapshot_id','extraction_hash','working_revision_id','normalization','generation'].some(key=>state[key]!==data[key])) {
          throw new Error('De versie van deze bron is gewijzigd. Open de werkplek opnieuw.');
        }
        insertWindow(data,direction);
        el('window-status').textContent='';
        return true;
      } catch(error) {
        if(!controller.signal.aborted) el('window-status').textContent=error.message;
        return false;
      } finally {
        if(windowRequest===request){windowRequest=null;showSourceControls();}
      }
    })();
    return request.promise;
  }
  function adjacentWindow(direction) {
    if(!displayed) return;
    if(direction==='before' && displayed.start>0) return loadWindow({before:displayed.start},direction);
    if(direction==='after' && displayed.end<displayed.total) return loadWindow({position:displayed.end},direction);
  }
  async function turnSourcePage(direction,button) {
    const earlier=new Set(sourceElements.keys());
    const focus=document.activeElement;
    let target;
    do {
      if(!await adjacentWindow(direction) || (document.activeElement!==focus && document.activeElement!==document.body)) return;
      target=[...sourceHost.querySelectorAll('[data-source-block]')].find(node=>
        !earlier.has(node.dataset.sourceBlock) && !node.closest('details:not([open])'));
      // An explicit Continue can cross a collapsed PDF contents without opening it.
    } while(!target && direction==='after' && displayed.end<displayed.total);
    if(target) {
      target.focus({preventScroll:true});
      scrollToSource(target);
    } else if(button.hidden) {
      sourcePane.focus({preventScroll:true});
    }
  }
  beforeSource?.addEventListener('click',()=>turnSourcePage('before',beforeSource));
  afterSource?.addEventListener('click',()=>turnSourcePage('after',afterSource));
  // An intentional scroll can fetch more text. A short first page never starts a chain
  // of background reads just because its last paragraph already fits on screen.
  let reading=false,lastSourceScroll=sourcePane.scrollTop;
  function browse(direction) {
    reading=true;
    if(!displayed || windowRequest) return;
    const atEnd=sourcePane.scrollHeight-sourcePane.scrollTop-sourcePane.clientHeight<50;
    if(direction==='after' && atEnd && displayed.end<displayed.total ||
       direction==='before' && sourcePane.scrollTop<10 && displayed.start>0) {
      reading=false;
      adjacentWindow(direction);
    }
  }
  sourcePane.addEventListener('wheel',event=>{if(event.deltaY) browse(event.deltaY>0?'after':'before');},{passive:true});
  let touchStart;
  sourcePane.addEventListener('touchstart',event=>{touchStart=event.touches?.[0]?.clientY;},{passive:true});
  sourcePane.addEventListener('touchmove',event=>{
    const distance=touchStart-event.touches?.[0]?.clientY;
    if(Math.abs(distance)>20) {browse(distance>0?'after':'before');touchStart=undefined;}
  },{passive:true});
  // Pressing a load button is not a reading scroll; its own scroll adjustment must not fetch more.
  sourcePane.addEventListener('pointerdown',event=>{if(!event.target.closest('button')) reading=true;},{passive:true});
  sourcePane.addEventListener('keydown',event=>{
    if(event.key!=='PageUp' && event.key!=='PageDown' || event.target.matches('input,select,textarea')) return;
    event.preventDefault();
    const down=event.key==='PageDown';
    browse(down?'after':'before');
    sourcePane.scrollTop+=(down?1:-1)*Math.max(1,sourcePane.clientHeight-sourceToolbar.offsetHeight-24);
  });
  sourcePane.addEventListener('scroll',()=>{
    syncReadingPage();
    const top=sourcePane.scrollTop;
    const down=top>lastSourceScroll;
    const up=top<lastSourceScroll;
    lastSourceScroll=top;
    if(!reading || !displayed || windowRequest) return;
    const nearEnd=sourcePane.scrollHeight-top-sourcePane.clientHeight<50;
    if(down && nearEnd && displayed.end<displayed.total) {
      reading=false;adjacentWindow('after');
    } else if(up && top<10 && displayed.start>0) {
      reading=false;adjacentWindow('before');
    }
  },{passive:true});
  showSourceControls();
  syncReadingPage();
  async function revealSource(target) {
    if(target.startsWith('source-page-') && state.source_pages) {
      const page=state.source_pages.find(item=>'source-page-'+item.page===target);
      if(page) target=page.block_id;
    }
    if(!document.getElementById(target) && displayed && target.startsWith('semblock-')) {
      if(!await loadWindow({block:target})) return null;
    }
    const node=document.getElementById(target);
    if(!node || !node.closest('.annotation-document')) return null;
    for(let parent=node.parentElement;parent;parent=parent.parentElement) {
      if(parent instanceof HTMLDetailsElement) parent.open=true;
    }
    scrollToSource(node);
    return node;
  }
  const searchForm=el('source-search');
  if(searchForm) {
    let searchRequest=null,nextMatch=null,searchText='';
    const results=el('search-results'),more=el('search-more'),feedback=el('search-status');
    async function findText(append) {
      const query=el('query').value.trim();
      if(!query || append && (query!==searchText || nextMatch==null)) return;
      searchRequest?.abort();
      const controller=new AbortController();
      searchRequest=controller;
      if(!append){results.replaceChildren();nextMatch=null;more.hidden=true;}
      searchText=query;
      try {
        const data=await sourceResponse('/annotations/source-search',
          {...sourceParams(),query,after:append?nextMatch:-1},controller.signal);
        if(controller.signal.aborted) return;
        for(const match of data.matches) {
          const li=document.createElement('li'),link=document.createElement('a');
          link.href='#'+encodeURIComponent(match.block_id);
          link.textContent=match.excerpt;
          li.append(link);results.append(li);
        }
        nextMatch=data.next;
        more.hidden=nextMatch==null;
        feedback.textContent=results.childElementCount ? '' : 'Geen overeenkomende tekst in deze bron.';
      } catch(error) {
        if(!controller.signal.aborted) feedback.textContent=error.message;
      }
    }
    searchForm.addEventListener('submit',event=>{event.preventDefault();findText(false);});
    more.addEventListener('click',()=>findText(true));
  }
  const sectionOffset=parameters.get('section_offset');
  let coverageSaving=false, coverageRequest=0, coverageOffset=0, coverageController=null;
  if(state.selection_types && !inDocumentCheck() && /^\d{1,9}$/.test(sectionOffset)) {
    coverageOffset=Number(sectionOffset);
    contentsMode.annotationContents='expanded';
    syncContentsToggle();
  }
  async function loadSectionCoverage(offset=coverageOffset) {
    if(!state.source_window || !state.confirmed_document_structure ||
       state.document_round?.phase!=='checking' || coverageSaving || el('document-check-title')) return;
    coverageController?.abort();
    const controller=new AbortController(), request=++coverageRequest;
    coverageController=controller;
    try {
      const result=await sourceResponse('/annotations/section-coverage',{...sourceParams(),offset},controller.signal);
      if(request!==coverageRequest || coverageSaving || el('document-check-title')) return;
      if(['working_revision_id','extraction_hash','normalization','generation'].some(key=>result[key]!==state[key]) ||
         result.document_round?.revision!==state.document_round?.revision ||
         result.current_build?.attempt_id!==state.current_build?.attempt_id ||
         result.current_build?.state!==state.current_build?.state) {
        throw new Error('De werkplek is gewijzigd. Open de actuele Documentcontrole.');
      }
      replaceContents(result.contents);
      coverageOffset=offset;
      el('coverage-status').replaceChildren();
    } catch(error) {
      if(controller.signal.aborted || request!==coverageRequest) return;
      const retry=document.createElement('button');
      retry.type='button'; retry.textContent='Sectiecontroles opnieuw laden';
      retry.addEventListener('click',()=>loadSectionCoverage(offset));
      el('coverage-status').replaceChildren(document.createTextNode(error.message+' '),retry);
    } finally {
      if(coverageController===controller) coverageController=null;
    }
  }
  document.querySelector('.annotation-workplace').addEventListener('click',event=>{
    const button=event.target.closest('[data-coverage-page]');
    if(button) loadSectionCoverage(Number(button.dataset.coveragePage));
  });
  function replaceContents(next) {
    const contents=document.querySelector('.annotation-contents');
    if(!contents || !next) return;
    const focused=contents.contains(document.activeElement) ? document.activeElement : null;
    const toggleFocused = focused === contentsToggle();
    const destination=focused?.closest('li')?.querySelector('a')?.hash;
    const previousList = contents.querySelector('ul');
    const scroll = [previousList.scrollLeft, previousList.scrollTop];
    contents.outerHTML=next;
    const updated=document.querySelector('.annotation-contents');
    sectionRecovery(updated);
    updated.querySelector('ul').scrollTo(...scroll);
    syncContentsToggle();
    syncCurrentContents();
    if(focused) {
      const target = toggleFocused ? contentsToggle() : [...updated.querySelectorAll('a')]
        .find(link => link.hash === destination);
      (target || updated.querySelector('h2')).focus({preventScroll:true});
    }
  }
  document.querySelector('.annotation-workplace').addEventListener('submit',async event=>{
    const form=event.target;
    if(!form.matches('[data-coverage-form]')) return;
    event.preventDefault();
    if(coverageSaving) return;
    const notice=el('coverage-status');
    coverageSaving=true;
    const buttons=[...form.closest('.annotation-contents').querySelectorAll('[data-coverage-form] button')];
    buttons.forEach(button=>button.disabled=true);
    coverageRequest+=1;
    notice.textContent='Dekking opslaan…';
    try {
      await flush();
      const data=new FormData(form);
      if(state.source_window && !el('document-check-title')) data.set('coverage_offset',String(coverageOffset));
      const response=await fetch(form.action,{method:'POST',body:data,headers:{Accept:'application/json'}});
      const result=await response.json();
      if(el('document-check-title')) await refreshDocumentCheck();
      if(result.generation===state.generation && (!el('document-check-title') || !data.has('coverage_offset'))) {
        replaceContents(result.contents);
      }
      notice.textContent=result.message || 'Dekking opslaan is niet gelukt.';
    } catch(error) {
      notice.textContent='Dekking opslaan is niet gelukt. Je kunt het opnieuw proberen.';
    } finally {
      buttons.forEach(button=>button.disabled=false);
      coverageSaving=false;
    }
  });

  let documentCheckRequest=0;
  async function refreshDocumentCheck(retry=true) {
    coverageController?.abort();
    const request=++documentCheckRequest;
    const contentsRequest=coverageSaving ? null : coverageRequest;
    const response=await fetch('/annotations/api?'+new URLSearchParams({document:state.snapshot_id,source_work:'true',objects_revision:state.objects_revision}));
    if(!response.ok) throw new Error('Documentcontrole kon niet worden vernieuwd.');
    const next=await response.json();
    if(request!==documentCheckRequest) return;
    if(['working_revision_id','extraction_hash','generation','objects_revision'].some(key=>next[key]!==state[key])
        || next.document_round?.revision!==state.document_round?.revision
        || next.current_build?.attempt_id!==state.current_build?.attempt_id
        || next.current_build?.state!==state.current_build?.state) {
      if(retry) return refreshDocumentCheck(false);
      const link=document.createElement('a');
      link.dataset.reloadDocumentCheck='';
      link.href=documentCheckUrl();
      link.textContent=state.selection_types ? 'Open de actuele selectie' : 'Open de actuele Documentcontrole';
      documentCheckHost.replaceChildren(link);
      throw new Error('Het document is gewijzigd. '+link.textContent+'.');
    }
    if(!coverageSaving && contentsRequest===coverageRequest && next.contents) replaceContents(next.contents);
    if(next.document_check_html!==undefined) {
      const headingFocused=document.activeElement === el('document-check-title');
      const currentLink=documentCheckHost.contains(document.activeElement) ? document.activeElement.id : '';
      const recoveryNotice=documentCheckHost.querySelector('[data-build-recovery]');
      savedDisclosure?.remove();
      documentCheckHost.innerHTML=next.document_check_html;
      if(recoveryNotice) documentCheckHost.querySelector('[data-document-check-build]')?.prepend(recoveryNotice);
      if(inDocumentCheck()) mountDocumentCheck();
      if(headingFocused) el('document-check-title')?.focus({preventScroll:true});
      else if(currentLink) document.getElementById(currentLink)?.focus({preventScroll:true});
    }
    if(next.workplace_route_html!==undefined) {
      document.querySelector('.annotation-workspace-intro .ko-route').outerHTML=next.workplace_route_html;
    }
    renderSavedAnnotations();
  }
  async function openDocumentCheck(finish=false) {
    try {
      await flush();
      await refreshDocumentCheck();
      if(finish && state.selection_types && !inDocumentCheck()) {
        location.assign(documentCheckUrl());
        return;
      }
      if(!el('document-check-title')) return;
      contentsMode.annotationView = 'controle';
      delete contentsMode.annotationContents;
      workplace.dataset.annotationMode = 'controle';
      mountDocumentCheck();
      renderCard();
      syncContentsToggle();
      fitSourcePane();
      syncReadingPage();
      const url=documentCheckUrl();
      if(location.href!==url.href) history.pushState(null,'',url);
      focusDocumentCheck();
    } catch(error) { el('document-check-feedback').textContent=error.message; }
  }
  documentCheckHost.addEventListener('click',event=>{
    if(!event.target.closest('[data-open-document-check]') || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openDocumentCheck(true);
  });
  function sourceLink(target) {
    const link=target.closest?.('.annotation-contents a,#annotation-search-results a,.annotation-document-check a');
    if(!link?.hash || link.hasAttribute('data-resume-annotations')) return null;
    const id=anchorId(link.hash);
    if(!id.startsWith('semblock-')) return null;
    const url=new URL(location.href);
    url.searchParams.set('block',id);
    url.searchParams.delete('start');url.searchParams.delete('end');
    url.hash=id;
    link.href=url;
    return {link,id,url};
  }
  // Also give copy-link, keyboard and open-in-new-tab an address the server can resolve
  // directly. URL fragments alone are never sent with the editor request.
  for(const type of ['pointerdown','focusin','contextmenu']) {
    document.addEventListener(type,event=>sourceLink(event.target));
  }
  let sourceNavigation=0;
  async function followSource(id) {
    const ticket=++sourceNavigation,focus=document.activeElement;
    const node=await revealSource(id);
    if(ticket===sourceNavigation && node?.matches('[data-source-block]') &&
        (document.activeElement===focus || document.activeElement===document.body)) node.focus({preventScroll:true});
  }
  if (pageNav) pageNav.addEventListener('change',() => followSource(pageNav.value));
  document.addEventListener('click',event => {
    const destination=sourceLink(event.target);
    if(destination && ordinaryClick(event)) {
      event.preventDefault();
      menuClosed=true;renderMenu();
      if(location.href!==destination.url.href) {
        const previous=sourcePosition()?.block_id;
        if(previous) history.replaceState({...history.state,sourceBlock:previous},'',location.href);
        history.pushState({sourceBlock:destination.id},'',destination.url);
      }
      lastSource={block_id:destination.id};
      if(destination.link.closest('.annotation-contents')) {
        chosenSection=destination.id;
        syncCurrentContents();
        const resume=workplace.querySelector('[data-resume-annotations]');
        if(resume) resume.href=readerUrl();
      }
      followSource(destination.id);
      return;
    }
    const link=event.target.closest?.('a[href^="#"]');
    if (link?.closest('.annotation-contents')) {
      menuClosed = true;
      renderMenu();
    }
    if (link?.hash) {
      const target=anchorId(link.hash);
      if(link.closest('.annotation-contents,.annotation-document-check') && !link.hasAttribute('data-open-card')) lastSource={block_id:target};
      revealSource(target);
    }
    // A marked passage of another statement opens that statement's card.
    const mark=event.target.closest?.('mark[data-annotation]');
    if(mark && ordinaryClick(event) && (tappedMark(event) || window.getSelection().isCollapsed)) {
      const block=mark.closest('[data-source-block]');
      if(block) {
        const prefix=document.createRange();
        prefix.selectNodeContents(block);prefix.setEndBefore(mark);
        const start=Array.from(prefix.toString()).length;
        const focus={block_id:block.dataset.sourceBlock,start,end:start+Array.from(mark.textContent).length};
        const back=readerUrl(focus);
        if(inDocumentCheck()) back.searchParams.set('overview','true');
        leaveFor(cardUrl(mark.dataset.annotation,back,focus));
      }
    }
    const nav=event.target.closest?.('[data-open-card],[data-resume-annotations],#annotation-close-card');
    if(nav && ordinaryClick(event)) {
      event.preventDefault();
      const destination=nav.hasAttribute('data-resume-annotations') ? readerUrl() :
        nav.id==='annotation-close-card' ? cardReturn() : new URL(nav.href);
      const row=nav.closest('#annotation-saved-list li');
      if(row) {
        const back=savedCardOrigin(row.dataset.annotationId);
        destination.searchParams.set('back',back.pathname+back.search+back.hash);
      }
      leaveFor(destination);
    }
  });
  document.addEventListener('focusin',event=>{
    const node=event.target.closest?.('[data-source-block]');
    if(node && node.dataset.sourceBlock!==lastSource?.block_id) lastSource={block_id:node.dataset.sourceBlock};
  });
  // An in-page check has its own history entry. Re-authorize when the destination changes.
  window.addEventListener('popstate',event=>{
    const params=new URLSearchParams(location.search);
    const checkView=params.get('overview')==='true';
    if(state.document_round?.phase==='checking' && checkView!==!!el('document-check-title')) {
      location.reload();return;
    }
    const target=anchorId(location.hash) || params.get('block') || event.state?.sourceBlock;
    if(target?.startsWith('semblock-')) {
      lastSource={block_id:target};chosenSection=target;syncCurrentContents();followSource(target);
    }
  });
  window.addEventListener('pagehide',event=>{if(event.persisted) document.body.hidden=true;});
  window.addEventListener('pageshow',event=>{if(event.persisted) location.reload();});
  window.addEventListener('hashchange',() => revealSource(anchorId(location.hash)));
  if (location.hash) revealSource(anchorId(location.hash));

  let cardsRequest=null,cardsOffset=0,cardsNext=null;
  async function loadSelection(signal) {
    const rows=new Map(), bindings={};
    const pin=Object.fromEntries(['generation','objects_revision','working_revision_id','extraction_hash','normalization']
      .map(key=>[key,state[key]]));
    let total;
    do {
      const data=await sourceResponse('/annotations/saved-cards',{
        document:state.snapshot_id,offset:rows.size,selection:true,objects_revision:pin.objects_revision
      },signal);
      if(signal.aborted) return;
      if(pin.generation!==state.generation) return loadCardPage(0);
      if(Object.keys(pin).some(key=>data.basis[key]!==pin[key]) ||
          (total!==undefined && data.total!==total) || data.offset!==rows.size ||
          (!data.entries.length && data.total>rows.size)) {
        throw new Error('De selectie is gewijzigd. Open de werkplek opnieuw voor de actuele selectie.');
      }
      total=data.total;
      for(const row of data.entries) {
        if(rows.has(row.annotation_id)) throw new Error('De selectie is gewijzigd. Open de werkplek opnieuw.');
        rows.set(row.annotation_id,{...row.selection,...row});
      }
      Object.assign(bindings,data.object_bindings);
    } while(rows.size<total);
    // Publish only complete, consistent pages. The editor keeps its own unsaved entry.
    state.selectionGeneration=pin.generation;
    state.cardSummaries=rows;
    state.cardsTotal=total;
    Object.assign(savedBindings,bindings);
    el('saved-feedback').textContent='';
    el('saved-more').hidden=true;
    renderSavedAnnotations();
    document.dispatchEvent(new CustomEvent('metis:annotation-cards-loaded'));
  }

  async function loadCardPage(offset) {
    cardsRequest?.abort();
    const controller=new AbortController();
    cardsRequest=controller;
    const generation=state.generation;
    const previous=el('saved-previous'),more=el('saved-more'),feedback=el('saved-feedback');
    try {
      if(state.selection_types) return await loadSelection(controller.signal);
      const data=await sourceResponse('/annotations/saved-cards',{document:state.snapshot_id,offset},controller.signal);
      if(controller.signal.aborted) return;
      if(state.generation!==generation) return loadCardPage(offset);
      if(data.generation!==state.generation) {
        feedback.textContent='Opgeslagen annotaties zijn gewijzigd. Heropen de werkplek voor de actuele lijst.';
        return;
      }
      cardsOffset=data.offset;
      cardsNext=cardsOffset+data.entries.length<data.total ? cardsOffset+data.entries.length : null;
      state.cardsTotal=data.total;
      state.cardSummaries.clear();
      for(const row of data.entries) state.cardSummaries.set(row.annotation_id,{...row,list_offset:offset});
      Object.assign(savedBindings,data.object_bindings || {});
      previous.hidden=cardsOffset===0;
      more.hidden=cardsNext===null;
      feedback.textContent='';
      renderSavedAnnotations();
      document.dispatchEvent(new CustomEvent('metis:annotation-cards-loaded'));
    } catch(error) {
      if(controller.signal.aborted) return;
      feedback.textContent=error.message;
      more.hidden=false;
      more.textContent='Opgeslagen annotaties opnieuw laden';
      cardsNext=offset;
    }
  }
  el('saved-previous').addEventListener('click',()=>loadCardPage(Math.max(0,cardsOffset-40)));
  el('saved-more').addEventListener('click',()=>{
    el('saved-more').textContent='Meer opgeslagen annotaties';
    if(cardsNext!==null) loadCardPage(cardsNext);
  });

  // ---- Saving: one writer, the kernel's annotation command; every edit is a numbered version.
  function showSaveIssue(issue) {
    saveIssue=issue;
    el('retry').hidden=!(issue?.kind==='uncertain' || issue?.kind==='validation');
    el('conflict').hidden=!issue?.duplicateId;
    if(issue?.duplicateId) el('conflict-link').href='/annotations?'+new URLSearchParams({document:state.snapshot_id,annotation:issue.duplicateId});
    el('save-conflict').hidden=issue?.kind!=='conflict';
    if(issue?.kind==='conflict') {
      el('local-work').textContent=entry.ranges.map(a=>a.quote).join('\n\n');
      el('server-work').href='/annotations?'+new URLSearchParams({document:state.snapshot_id,annotation:entry.annotation_id});
    }
    if(issue) status(issue.message);
  }
  function change() {
    sharing?.close();
    reconcileContext();
    // A formerly declined proposal may now have been selected by hand.
    if(entry.document_links)
      entry.document_links=entry.document_links.filter(link=>link.accepted || !entry.ranges.some(span=>sameRole(link,span)));
    entry.status = 'draft'; dirty += 1;check=null;renderCard();
    clearTimeout(timer);
    // Keep the original failure visible. Retry replays the uncertain command before this edit.
    if(saveIssue?.kind==='uncertain' || saveIssue?.kind==='conflict') return showSaveIssue(saveIssue);
    if(saveIssue) showSaveIssue(null);
    status('Wijzigingen nog niet opgeslagen.');
    timer = setTimeout(saveDraft,600);
  }
  async function saveDraft() {
    try { await flush(); }
    catch {
      // flush handles server and connection errors. Surface unexpected preparation failures too.
      if(!saveIssue) showSaveIssue({kind:'uncertain',message:'Je werk staat nog hier. Probeer opnieuw.'});
    }
  }
  // Only the confirmed edit carries this request ID. Later manual edits get their own IDs.
  let confirmedEdit=null;
  async function sendDraft(body,headers,edit) {
    try {
      const response=await fetch('/annotations/api',{method:'POST',headers,body:JSON.stringify(body),
        ...(edit ? {signal:AbortSignal.timeout(20000)} : {})});
      const data=await response.json();
      if(edit && (response.status>=500 || response.ok && (data?.annotation_id!==body.annotation_id ||
          !Number.isInteger(data.revision) || !Number.isInteger(data.generation)))) throw Error();
      return {response,data};
    } catch {
      if(!edit) throw Error('Geen verbinding met de server. Je werk staat nog hier; probeer opnieuw.');
      status('Opslag controleren…');
      const data=await edit.receipt().catch(()=>null);
      if(data?.annotation_id===body.annotation_id && data.input_precondition?.entry_revision===body.expected_revision &&
         data.input_precondition.generation===body.expected_generation) return {response:{ok:true},data};
      const message='Uitkomst onbekend. Vergelijk je werk met de opgeslagen kaart. De opdracht wordt niet herhaald.';
      retryRequest=null;
      showSaveIssue({kind:'conflict',message});
      throw Error(message);
    }
  }
  function requestForCurrent() {
    const reference = a => ({block_id:a.block_id,start:a.start,end:a.end,quote:a.quote,role:a.role,evidence_function:a.evidence_function,
      ...(a.shared ? {shared:clone(a.shared)} : {}),
      ...(a.tasks ? {tasks:[...a.tasks]} : {}),
      ...(a.relationship_id ? {relationship_id:a.relationship_id} : {})});
    const ranges = entry.ranges.map(reference);
    return {snapshot_id:state.snapshot_id,command_id:crypto.randomUUID(),annotation_id:entry.annotation_id,
      expected_revision:entry.revision,expected_generation:state.generation,extraction_hash:state.extraction_hash,normalization:state.normalization,
      expected_objects_revision:state.objects_revision,
      selection:{status:entry.status,object_type:entry.object_type,ranges,pending_range:entry.pending_range ? reference(entry.pending_range) : null,evidence_not_applicable:entry.evidence_not_applicable,
        ...(entry.document_links && !entry.disposition ? {document_links:clone(entry.document_links)} : {}),
        ...(entry.recommendation_strength_label && !entry.disposition && entry.object_type==='recommendation' ? {
          recommendation_strength_label:{
            block_id:entry.recommendation_strength_label.block_id,
            start:entry.recommendation_strength_label.start,
            end:entry.recommendation_strength_label.end,
            quote:entry.recommendation_strength_label.quote,
          }} : {}),
        ...(entry.declined_context?.length && !entry.disposition ? {declined_context:entry.declined_context.map(row=>({block_id:row.block_id,start:row.start,end:row.end,quote:row.quote ?? literal(row)}))} : {}),
        ...(entry.disposition ? {disposition:clone(entry.disposition)} : {
        field_evidence:Object.fromEntries(Object.entries(entry.field_evidence).map(([f,e]) =>
          [f,f==='type_evidence_spans' || f===fieldContract.type_core_fields[entry.object_type] ? {core:true} : e.span ? {...clone(e),quote:literal(e.span)} : clone(e)])),
        recommendation_semantics: entry.recommendation_semantics ? {...clone(entry.recommendation_semantics),
          direction_evidence:entry.recommendation_semantics.direction_evidence ? {span:entry.recommendation_semantics.direction_evidence,quote:literal(entry.recommendation_semantics.direction_evidence)} : null,
          strength_evidence:entry.recommendation_semantics.strength_evidence ? {span:entry.recommendation_semantics.strength_evidence,quote:literal(entry.recommendation_semantics.strength_evidence)} : null} : null})}};
  }
  async function flush() {
    clearTimeout(timer);
    if (running) { await running; if (dirty !== committed) return flush(); return; }
    if (saveIssue) throw new Error(saveIssue.message);
    if (dirty === committed) return;
    running = (async () => {
      while (dirty !== committed) {
        const version = retryRequest ? retryVersion : dirty;
        const body = retryRequest || requestForCurrent(); retryRequest = body; retryVersion = version;
        status('Opslaan…');
        try {
          // A lost connection is said in the worker's language; the browser's own text is not.
          const headers = {'Content-Type':'application/json'};
          const includeTiming = !timingSent && firstSelectionMs !== null;
          if (includeTiming) headers['X-Metis-Annotation-Timing'] = [opening, readyMs, firstSelectionMs].join(',');
          const edit=confirmedEdit?.version===version ? confirmedEdit : null;
          if(edit) body.command_id=edit.requestId;
          const {response,data}=await sendDraft(body,headers,edit);
          if (!response.ok) {
            const conflict=['annotation_write_conflict','annotation_objects_stale','annotation_representation_stale','annotation_client_contract_stale','annotation_suggestion_stale'].includes(data.error);
            const kind=conflict || (edit && response.status===403) ? 'conflict' : data.error==='annotation_core_duplicate' ? 'duplicate' :
              response.status===422 ? 'validation' : 'uncertain';
            // Only a command with an unknown outcome must be replayed before later edits.
            if(kind!=='uncertain') retryRequest=null;
            if((kind==='validation' || kind==='duplicate') && dirty!==version) continue;
            const error=new Error(data.message || 'Controleer de bronselectie en probeer opnieuw.');
            showSaveIssue({kind,message:error.message,duplicateId:data.conflicting_annotation_id});
            throw error;
          }
          if (includeTiming) timingSent = true;
          entry.revision = data.revision; state.generation = data.generation;
          if (data.objects_revision) state.objects_revision = data.objects_revision;
          if (built() && data.revision > body.expected_revision) built().pending = true;
          if (savedBindings[entry.annotation_id] && data.revision > body.expected_revision) savedBindings[entry.annotation_id].pending = true;
          // Only the sent snapshot is committed; edits made during fetch remain dirty.
          delete entry.historical_finding;
          const saved = {...clone(entry),...body.selection,revision:data.revision};
          const index = state.entries.findIndex(e => e.annotation_id === entry.annotation_id);
          if(state.cardsTotal!=null) {
            const previous=index<0 ? state.cardSummaries.get(saved.annotation_id) : state.entries[index];
            state.cardsTotal+=Number(belongsInSavedList(saved))-Number(belongsInSavedList(previous));
          }
          const previousStatus=state.entries[index]?.status;
          if (index < 0) state.entries.push(saved); else state.entries[index] = saved;
          if(state.selection_types) {
            if(saved.status==='withdrawn') state.cardSummaries.delete(saved.annotation_id);
            loadCardPage(0);
          }
          committed = version; retryRequest = null;setEntryUrl(entry.annotation_id);
          if(el('document-check-title')) refreshDocumentCheck().catch(error=>{el('document-check-feedback').textContent=error.message;});
          else {
            if(state.workplace_route_after_edit_html && data.revision>body.expected_revision) {
              document.querySelector('.annotation-workspace-intro .ko-route').outerHTML=state.workplace_route_after_edit_html;
              delete state.workplace_route_after_edit_html;
            }
            for(const input of documentCheckHost.querySelectorAll('[name=expected_generation]')) input.value=data.generation;
            if(coverageController || previousStatus==='ready' || saved.status==='ready') loadSectionCoverage();
          }
          if(discarding && saved.status==='withdrawn' && dirty===committed) {finishDiscard();return;}
          status(built() ? 'Aanpassing opgeslagen.' : data.status === 'ready' ? 'Klaar voor documentcontrole en opgeslagen.' : data.status === 'withdrawn' ? 'Annotatie teruggenomen en opgeslagen.' : 'Concept opgeslagen.');renderCard();
        } catch (error) {
          if(!saveIssue) showSaveIssue({kind:'uncertain',message:error.message});
          throw error;
        }
      }
    })();
    try { await running; } finally { running = null; }
  }
  el('retry').addEventListener('click',() => { showSaveIssue(null); saveDraft(); });

  // ---- The check: one at a time. An edit made while a check is running invalidates that
  // answer, so the same run checks again instead of leaving the card unchecked.
  let checkRun=null, checkAgain=false;
  function runCheck() {
    if(readAfterSelection && !selected && hasCore()) return derive();
    if(checkRun) {checkAgain=true;return checkRun;}
    checkRun=(async()=>{
      do {
        checkAgain=false;checking=true;check=null;renderCard();
        try {
          await flush();
          if(!entry.revision) {status('Wijs eerst een uitspraak aan.');break;}
          const id=entry.annotation_id, version=dirty;
          const response=await fetch('/annotations/check?'+new URLSearchParams({document:state.snapshot_id,annotation:id,objects_revision:state.objects_revision}),{cache:'no-store'});
          const data=await response.json();
          if(!response.ok) throw new Error(data.message || 'Controle kon niet worden gelezen. Probeer opnieuw.');
          if(entry.annotation_id===id && dirty===version) check=data;
          else checkAgain=true;
          if(check && !checkIsCurrent()) {check=null;status('Het opgeslagen werk is gewijzigd. Heropen de annotatie om de actuele versie te controleren.');}
        } catch(error) {
          // A failed flush already explains how to retry, including a rejected selection.
          if(!saveIssue) status('Controle niet gelukt. '+error.message);
          checkAgain=false;
        }
      } while(checkAgain);
    })().finally(()=>{checkRun=null;checking=false;render();});
    return checkRun;
  }

  // ---- Finish a card or open Documentcontrole with the saved generation.
  // Marks the current object ready through the existing check and save. True when it is saved as ready.
  async function finishCurrent() {
    // #1257: a card in the old storage format is stored again in the current one first, then checked like any card.
    // A converted ready card is stored as a draft: only a current check without findings makes it ready again,
    // also after a reload or when that check fails now.
    if(entry.historical_finding==='annotation_historical_format' && !finalizing) {
      if(entry.status==='ready') entry.status='draft';
      if(dirty===committed) dirty+=1;
      try {await flush();} catch(_) {return false; /* the save status says what failed */}
      if(entry.status!=='withdrawn') await runCheck();
    }
    // A withdrawn card (for example an old one opened from the history) is only stored as it is; finishing never revives it.
    if(entry.status==='withdrawn') return dirty===committed;
    if(entry.status==='ready' && dirty===committed) return true;
    if(finalizing || !checkIsCurrent() || check.findings.length) return false;
    finalizing=true;el('editor-inputs').disabled=true;
    try {
      await flush();
      await runCheck();
      if(!checkIsCurrent() || check.findings.length) return false;
      entry.status='ready';dirty+=1;await flush();
      return entry.status==='ready' && dirty===committed;
    } catch(_) { return false; /* Preserve current work and the exact uncertain request. */ }
    finally {finalizing=false;el('editor-inputs').disabled=false;renderCard();}
  }
  // Saving first commits a statement that was only selected.
  async function saveCard() {
    if(!contextLoaded || firstStep) return false;
    if(needsQuestion()) {focusQuestion();return false;}
    // #1067: while 'Gereed' runs the kind cannot change; a choice made now would complete this save unseen.
    saving=true;kindSelect.disabled=true;
    let saved=false;
    try {
      if(!hasCore() && selected) await useAs('core');
      saved=hasCore() && await finishCurrent();
    } finally {saving=false;kindSelect.disabled=deriving;renderCard();}
    if(!saved && openProposals().length) {
      asked=true;renderCard();
      document.querySelector('#annotation-simple-rows [data-proposal=add]')?.focus();
    }
    return saved;
  }
  el('ready').addEventListener('click',async()=>{
    if(saving || finalizing) return;
    if(state.selection_types && inDocumentCheck() && requested===entry.annotation_id && state.card_return?.endsWith('#saved-'+requested)) {
      if(await saveCard()) await leaveFor(cardReturn());
      return;
    }
    if(built()) {
      if(await saveCard()) await openDocumentCheck();
      return;
    }
    if(await saveCard()) {
      load('');status(needsQuestion() ? 'Opgeslagen.' : 'Opgeslagen. Selecteer de volgende uitspraak.');
    }
  });
  async function finishSourceSelection(continueAfterSave) {
    if(finalizing || saving || checking || deriving) return;
    if(hasCore() || selected) {if(await saveCard()) await continueAfterSave();return;}
    // An object that holds nothing is not left behind to block the document.
    if(entry.revision) {await discardObject();if(entry.revision) return;}
    await continueAfterSave();
  }
  let changingRound=false;
  documentCheckHost.addEventListener('submit',async event=>{
    const form=event.target;
    const buildForm=form.matches('[data-confirmed-document-build]');
    if(!buildForm && !form.matches('[data-annotation-round]')) return;
    event.preventDefault();
    if(changingRound || saving || finalizing || withdrawing) return;
    if(buildForm && state.selection_types && (!state.cardsTotal || state.selectionGeneration!==state.generation)) {
      el('document-check-feedback').textContent='Wacht tot de actuele selectie is geladen.';
      return;
    }
    changingRound=true;
    const feedback=el('document-check-feedback');
    feedback.textContent='';
    const submitter=event.submitter;
    if(submitter) submitter.disabled=true;
    let submitted=false;
    const changeRound=async()=>{
      await flush();
      const data=new FormData(form);
      data.set('expected_generation',String(state.generation));
      const response=await fetch(form.action,{method:'POST',body:data,headers:{Accept:'application/json'}});
      const result=await response.json();
      if(!response.ok) throw new Error(result.message || 'De fase is niet opgeslagen.');
      if(state.selection_types && !inDocumentCheck()) {
        location.assign(documentCheckUrl());
        return;
      }
      const target=new URL(result.location,location.origin);
      const active=new URLSearchParams(location.search).get('annotation');
      if(active) target.searchParams.set('annotation',active);
      target.hash='annotation-document-check-title';
      place(target,sourcePosition());
      location.assign(target);
    };
    try {
      if(checkRun) await checkRun;
      if(buildForm) {
        const expected=Number(new FormData(form).get('expected_generation'));
        const selectionPending=!!selected && !hasCore();
        await flush();
        if(selectionPending || expected!==state.generation || !form.isConnected) {
          await refreshDocumentCheck();
          feedback.textContent=selectionPending ? 'Sla de geselecteerde uitspraak op of wis de selectie.' :
            'Controleer de actuele bevindingen en start de bouw opnieuw.';
          return;
        }
        const active=new URLSearchParams(location.search).get('annotation');
        if(active) {
          const input=document.createElement('input');
          input.type='hidden';input.name='annotation';input.value=active;form.append(input);
        }
        HTMLFormElement.prototype.submit.call(form);
        submitted=true;
        return;
      }
      await finishSourceSelection(changeRound);
    } catch(error) {feedback.textContent=error.message;}
    finally {
      if(!submitted) {
        if(submitter) submitter.disabled=false;
        changingRound=false;
        if(buildForm && state.selection_types) renderSavedAnnotations();
      }
    }
  });
  // ---- Loading a statement's card.
  function load(id) {
    readAfterSelection=false;
    rejectedFields.clear();
    if(!id && confirmedContext) documentPanel.open=false;
    sharing?.close();
    confirmingDiscard=false;discarding=false;checkSelection=null;clearApplicationProposals();
    const saved = state.entries.find(e => e.annotation_id === id);
    // A history-only card shows the read-only version itself instead of sending focus back to the list.
    if (!historicalOnly) {
      if (saved?.historical_finding === 'annotation_historical_read_only') {
        document.getElementById('historisch-'+id)?.focus();
        return false;
      }
    }
    rangeOrder.clear();
    document.querySelector('[data-care-companion]')?.dispatchEvent(new Event('nox:card-change'));
    entry = saved ? clone(saved) : {annotation_id:crypto.randomUUID(),revision:0,status:'draft',object_type:null,ranges:[],evidence_not_applicable:false};
    if(question) {
      question.querySelector('[data-original]')?.remove();
      if(entry.object_type && !questionTasks() && !entry.disposition) {
        const kind=state.kinds.find(kind=>kind.value===entry.object_type);
        const original=document.createElement('label'),input=document.createElement('input');
        input.type='radio';input.name='annotation-type';input.disabled=true;input.value=entry.object_type;
        original.dataset.original='';original.append(input,'Bestaande kaart · '+(kind?.label || entry.object_type));
        question.append(original);
      }
      showQuestion(entry.object_type);
      el('question-help').textContent=saved && needsQuestion() ? 'Kies een type om deze selectie aan te vullen.' : '';
    }
    for(const a of entry.ranges) if(a.role!=='core') a.relationship_id=linkId(a);
    if(!entry.field_evidence) resetFields();
    check=null;deriving=false;queued=null;asked=false;lostSelection='';menuClosed=false;
    el('suggestion-note').textContent='';
    selected = entry.pending_range && !historicalOnly ? clone(entry.pending_range) : null;
    if (selected) el('to-source').href='#'+selected.block_id;
    dirty = committed = 0;setEntryUrl(saved?.annotation_id);
    showSaveIssue(null);
    render();
    if(hasCore() && !historicalOnly) {
      const loadedId=entry.annotation_id;
      requestAnimationFrame(()=>requestAnimationFrame(()=>{
        if(entry.annotation_id===loadedId && dirty===committed && !checking) runCheck();
      }));
    }
    return true;
  }
  window.addEventListener('beforeunload',event => {
    if(sharing?.writing || dirty!==committed || running || [...documentFields.values()].some(field=>field.pending)) {
      event.preventDefault();event.returnValue='';
    }
  });
  // #1067: a browser that remembered the retired step form forgets it.
  try {localStorage.removeItem('metis-annotation-form');} catch(_) { /* nothing remembered */ }
  if(inDocumentCheck()) mountDocumentCheck();
  if (!load(requested)) load('');
  if(documentPanel && !historicalOnly) await loadDocumentFields();
  if(location.hash.startsWith('#historisch-')) document.getElementById(location.hash.slice(1))?.focus();
  el('editor-inputs').disabled=false;
  if (clickTime !== null) readyMs = elapsedFromClick();
  el('initializing').hidden=true;
  status(loadedStatus());
  async function restorePlace() {
    const target=anchorId(location.hash);
    if(/^(saved-|finding-|signal-|history-)/.test(target)) {
      const focusLink=()=>{
        const link=document.getElementById(target);
        if(!link) return false;
        const details=link.closest('details');
        if(details) details.open=true;
        link.focus();
        return true;
      };
      if(focusLink()) return;
      if(target.startsWith('saved-')) {
        const finish=()=>{
          if(focusLink()) return;
          const heading=el('saved-heading');
          heading.tabIndex=-1;heading.focus();
        };
        if((state.source_window || state.selection_types) && state.cardsTotal==null) document.addEventListener('metis:annotation-cards-loaded',finish,{once:true});
        else finish();
      } else {
        focusDocumentCheck();
      }
      return;
    }
    if(inDocumentCheck() && requested && controls.hasAttribute('data-card-open')) {
      const anchor=entry.ranges.find(range=>range.role==='core') || entry.pending_range;
      if(anchor) await revealSource(anchor.block_id);
      placeDocumentCheckCard();
      controls.focus({preventScroll:true});
      controls.scrollIntoView({block:'nearest',behavior:'instant'});
      return;
    }
    if(inDocumentCheck()) {
      // A round transition carries the reading position for the return trip.
      if(target!=='annotation-document-check-title' && parameters.has('block')) await followSource(parameters.get('block'));
      return;
    }
    if(parameters.get('overview')==='true' || (parameters.get('view')!=='source' &&
        (!parameters.has('block') || parameters.has('annotation')))) return;
    const block=sourcePosition()?.block_id;
    if(!block) return;
    // The browser may already have focused the URL fragment while the editor loaded.
    // Restore its offsets without overriding a new focus or a manual selection.
    const canRestore=()=>getSelection().isCollapsed && (document.activeElement===document.body ||
      (target===block && document.activeElement===sourceElements.get(block)));
    if(!canRestore()) return;
    const node=await revealSource(block);
    if(!canRestore() || !node?.matches('[data-source-block]')) return;
    node.focus({preventScroll:true});
    const from=parameters.get('start'), to=parameters.get('end');
    if(from==null || to==null || !/^\d+$/.test(from) || !/^\d+$/.test(to)) return;
    const start=Number(from),end=Number(to),text=Array.from(node.textContent);
    if(start>=end || end>text.length) return;
    const range=document.createRange(), walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
    let offset=0;
    for(let child=walker.nextNode(); child;child=walker.nextNode()) {
      const characters=Array.from(child.data);
      const next=offset+characters.length;
      if(start>=offset && start<next) range.setStart(child,characters.slice(0,start-offset).join('').length);
      if(end>offset && end<=next) {range.setEnd(child,characters.slice(0,end-offset).join('').length);break;}
      offset=next;
    }
    const selection=window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    lastSource={block_id:block,start,end};
  }
  // Only the editor knows which ranges, findings and saved rows belong together.
  // Keep the text and positions in this tab, including while the input has focus.
  if(state.selection_types && !historicalOnly && window.top===window) {
    const root=document.querySelector('[data-care-companion]');
    const list=el('saved-list');
    let marked=null, pointed=null, selectionVersion=0;
    list.addEventListener('focusin',event=>{
      const row=event.target.closest('li[data-annotation-id]');
      if(row && row!==marked) {unmark();pointed=row;selectionVersion++;}
    });
    const unmark=()=>{
      marked?.removeAttribute('data-nox-current');
      marked=pointed=null;
    };
    // One explicitly pointed block. Neither the paragraph nor the typed quote leaves this tab.
    let pointedBlock, candidate, choices=[];
    const forget=()=>{
      candidate=null;
      choices=[];
      CSS.highlights?.delete('nox-candidate');
    };
    function invalidate() {
      selectionVersion++;
      forget();
      root?.dispatchEvent(new Event('nox:source-change'));
    }
    question?.addEventListener('change',()=>{handoff=null;invalidate();renderMenu();});
    root?.addEventListener('nox:card-change',()=>{pointedBlock=null;handoff=null;invalidate();});
    function restoreManual() {
      if(!selected || handoff || selectingDocument || sharing?.picking) return;
      const range=spanRange(selected);
      if(!range || range.toString()!==selected.quote) return;
      const selection=window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      return true;
    }
    function sourceScope() {
      const node=pointedBlock;
      if(!node?.isConnected || !node.checkVisibility() || !questionTasks() || question.disabled ||
         !question.querySelector('input:checked') || entry.disposition || hasCore() || sharing?.picking ||
         selectingDocument || checkSelection || deriving || queued || handoff || !CSS.highlights) return null;
      const id=node.dataset.sourceBlock, text=sourceText.get(id);
      if(sourceElements.get(id)!==node || text!==node.textContent) return null;
      const start=selected?.start ?? 0, end=selected?.end ?? Array.from(text).length;
      if((selected && selected.block_id!==id) || end<=start || end-start>4000) return null;
      return {node,id,text,start,end};
    }
    const sourceCommands=new Set(['markeer een mogelijke uitspraak','zoek een mogelijke uitspraak',
      'markeer de eerste zin','markeer de tweede zin','alleen de tweede zin','neem de vorige zin mee',
      'gebruik deze selectie','laat vervallen','selecteer alle kennisobjecten']);
    const quoteRequest=/^markeer de zin met [“"](.+)[”"]$/u;
    function sourceAction(text) {
      if(text==='gebruik deze selectie') return 'take';
      if(sourceCommands.has(text) || quoteRequest.test(text) || /^kies [1-9]\d*$/.test(text)) return 'preview';
    }
    function preview(text, original) {
      const scope=sourceScope();
      const miss={restore:true,text:'Geen betrouwbare treffer. Wijs de passage zelf aan of kies een nieuw bereik.'};
      if(!scope) {forget();return miss;}
      const {node,id, start, end}=scope;
      const chars=Array.from(scope.text);
      const span=(a,b)=>({block_id:id,start:a,end:b,quote:chars.slice(a,b).join('')});
      const location=value=>node.title+' · tekens '+(value.start+1)+'–'+value.end;
      const existing=[...node.querySelectorAll('mark[data-annotation],mark[data-current]')];
      const available=value=>{
        const range=value && spanRange(value);
        return range && range.toString()===value.quote && !existing.some(mark=>range.intersectsNode(mark)) ? range : null;
      };
      const parts=[];
      let offset=start;
      for(const {segment} of new Intl.Segmenter('nl',{granularity:'sentence'}).segment(chars.slice(start,end).join(''))) {
        for(const piece of segment.split(/(?<=;)/u)) {
          const left=offset+Array.from(piece).length-Array.from(piece.trimStart()).length;
          const right=offset+Array.from(piece.trimEnd()).length;
          if(right>left) parts.push(span(left,right));
          offset+=Array.from(piece).length;
        }
      }
      const valid=value=>value?.identity===original.identity;
      const prior=valid(candidate) ? candidate.value : null;
      let value;
      if(text==='gebruik deze selectie') {
        const range=available(prior);
        forget();
        if(!range) return miss;
        // captureSelection schedules a draft. Only the ordinary, explicit menu choice may bind this range.
        handoff=prior;
        menuClosed=false;
        showApplicationChoices(false);
        node.focus({preventScroll:true});
        const selection=window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        renderMenu();
        menu.scrollIntoView({block:'nearest'});
        return {taken:true};
      }
      if(text==='neem de vorige zin mee') {
        const index=parts.findIndex(part=>part.start===prior?.start);
        if(index<1) {
          forget();
          return {restore:true,text:'De vorige zin ligt buiten de selectie. Kies een nieuw bereik.'};
        }
        value=span(parts[index-1].start,prior.end);
      } else if(text==='alleen de tweede zin') {
        if(prior) value=parts.filter(part=>contains(prior,part))[1];
      } else if(text.startsWith('kies ')) {
        const item=choices[Number(text.slice(5))-1];
        if(valid(item)) value=item.value;
      } else if(text==='markeer de eerste zin' || text==='markeer de tweede zin') {
        value=parts[text==='markeer de eerste zin'?0:1];
      } else {
        const query=text.match(quoteRequest)?.[1];
        const matches=query ? parts.filter(part=>part.quote.toLowerCase().includes(query) && available(part)) : [];
        if(matches.length>1) {
          forget();
          choices=matches.map(value=>({value,identity:original.identity}));
          return {text:'Kies één passage. Controleer ook de omliggende tekst.',
            options:matches.map((part,index)=>['Kies '+(index+1),location(part)+' · '+part.quote.slice(0,90)])};
        }
        value=matches[0];
      }
      forget();
      const range=available(value);
      if(!range) return miss;
      candidate={value,identity:original.identity};
      CSS.highlights.set('nox-candidate',new Highlight(range));
      node.scrollIntoView({block:'nearest'});
      return {text:'Mogelijke uitspraak · '+typeName(entry.object_type)+' · '+location(value),
        quote:value.quote,context:chars.slice(start,end).join('')};
    }
    const sourceChanged=event=>{
      const block=event.target.closest?.('[data-source-block]');
      if(!block) return;
      pointedBlock=block;
      invalidate();
      unmark();
    };
    for(const type of ['pointerdown','keyup','focusin']) document.addEventListener(type,sourceChanged);
    for(const event of ['change','overviewchange']) order.addEventListener(event,()=>{selectionVersion++;unmark();});
    root?.addEventListener('nox:reset',unmark);
    root?.addEventListener('nox:card-change',unmark);

    function visibleRows() {
      return Array.from(list.children).filter(row=>{
        const id=row.dataset.annotationId, item=state.cardSummaries.get(id);
        const link=row.querySelector('a[data-open-card]');
        return savedRows.get(id)===row && belongsInSavedList(item) && row.getClientRects().length &&
          link?.checkVisibility({visibilityProperty:true}) && !link.closest('[inert],[aria-disabled=true],[aria-hidden=true]');
      });
    }
    // Resolve only named card operations. Proposal identity and display order stay in this tab.
    function plan(text,original) {
      if(!original || !question) return;
      const type=entry.object_type;
      const span=handoff || selected;
      const core=entry.ranges.filter(a=>a.role==='core');
      const unavailable={message:'Dit veld is hier niet beschikbaar. Controleer de vraag en de selectie.'};
      const make=(operation,field,label,value,kind=type)=>({
        target:{operation,field,question:kind},label,value,quote:value?.quote || '',original
      });
      const kind=new Map([['aanbeveling','recommendation'],['begripsomschrijving','definition'],
        ['begrip','definition'],['bevinding','factual_finding'],['kennisbevinding','factual_finding']]).get(text.replace(/^kies /,''));
      if(kind) {
        if(firstStep) return {message:'Bevestig eerst de algemene documentinformatie.'};
        if(kind===type || !state.card_tasks[kind]) return unavailable;
        return make('question',kind,'Vraag · '+typeName(kind)+(type?' · eerdere betekenisvelden kunnen vervallen':''),
          {quote:core.map(a=>a.quote).join(' … ') || span?.quote},kind);
      }
      if(['passage delen','passage hergebruiken','gebruik deze voorwaarde ook bij de andere kaarten'].includes(text))
        return questionTasks() && hasCore() && !span ? make('sharing','sharing','Passage delen of hergebruiken') : unavailable;
      const docs=new Map([['doelgroep','population'],['doelpopulatie','population'],['setting','scope'],
        ['algemene uitsluitingen','exception']]);
      const search=text.match(/^zoek (?:de )?(.+?)(?: (van de richtlijn|op de kaart))?$/);
      if(search && docs.has(search[1])) {
        if(!search[2]) return {message:'Voor deze uitspraak of voor de hele richtlijn?'};
        if(search[2]==='van de richtlijn') {
          const field=documentFields.get(docs.get(search[1]));
          return field && !field.search.disabled && !field.search.hidden ? make('document',field.role,'Richtlijn · '+field.label,field) : unavailable;
        }
      }
      if(search?.[2]==='van de richtlijn') return unavailable;
      const answer=text.match(/^(neem|wijs) (?:het )?(?:voorstel )?(.+?) (over|af)$/);
      const label=search?.[1] || answer?.[2] || text.replace(/^(ik bedoel |koppel (?:dit|de selectie) als )/,'');
      const field=Object.keys(vocabulary).find(key=>[key.toLowerCase(),vocabulary[key].label.toLowerCase()].includes(label)) ||
        (['doelgroep','voor wie deze uitspraak geldt'].includes(label) ? 'K01' : null);
      const task=questionTasks()?.[field];
      if(answer) {
        const index=['de eerste','de tweede','de derde'].indexOf(label);
        const choices=index>=0 ? original.proposals.slice(index,index+1) : original.proposals.filter(p=>p.task===field);
        if(choices.length!==1) return {message:'Wijs één voorstel aan met de veldnaam of de positie op de kaart.'};
        const proposal=choices[0],code=proposal.task;
        if(!questionTasks()?.[code] || !appProposals.includes(proposal)) return unavailable;
        const accept=answer[1]==='neem';
        if(accept!==(answer[3]==='over')) return unavailable;
        return make(accept?'accept':'reject',code,(accept?'Overnemen':'Afwijzen')+' · '+code+' · '+vocabulary[code].label,proposal);
      }
      if(field && !task) return unavailable;
      if(search && task) return hasCore() && needsTask(field) && !fieldSearches.get(field)?.controller ?
        make('search',field,'Kaart · '+field+' · '+task.label) : unavailable;
      if(text==='neem de vorige zin mee' && !candidate && (span || core.length===1)) {
        const current=span || core[0], {block_id,start,end}=current;
        const chars=Array.from(sourceText.get(block_id) || '');
        const prefix=chars.slice(0,start).join('');
        const previous=Array.from(new Intl.Segmenter('nl',{granularity:'sentence'}).segment(prefix)).at(-1)?.segment;
        if(!previous?.trim() || !questionTasks() || !/[.!?][”’"]?$/u.test(previous.trimEnd())) return unavailable;
        const left=start-Array.from(previous.trimStart()).length;
        const right=span ? end : left+Array.from(previous.trim()).length;
        const value={block_id,start:left,end:right,quote:chars.slice(left,right).join('')};
        if(entry.ranges.some(a=>a.role==='core' && a.block_id===block_id && left<a.end && right>a.start)) return unavailable;
        const result=make('bind','core','Uitspraak · vorige zin meenemen',value);
        result.mark={...value,end,quote:chars.slice(left,end).join('')};
        result.quote=result.mark.quote;
        if(!span) result.before=current;
        return result;
      }
      if(label==='uitspraak' || task) {
        if(!span || !questionTasks() || (task && (!hasCore() || handoff))) return unavailable;
        return task ? make('bind',field,field+' · '+task.label+
          (field==='K07' && entry.recommendation_strength_label?' · vervangt het sterktelabel':''),span) :
          make('bind','core',hasCore()?'Uitspraak · fragment toevoegen':'Uitspraak',span);
      }
    }
    function currentPlan(plan) {
      const {original,value,target}=plan;
      if(prepare('card',original).kind!=='card') return false;
      if(target.operation==='document') return !confirming && documentFields.get(target.field)===value &&
        !value.search.disabled && !value.search.hidden;
      if(firstStep || question.disabled) return false;
      if(target.operation==='search') return needsTask(target.field) && !fieldSearches.get(target.field)?.controller;
      if(['accept','reject'].includes(target.operation)) {
        const rows=observe().proposals;
        return rows.length===original.proposals.length && rows.every((p,i)=>p===original.proposals[i]) &&
          appProposals.includes(value);
      }
      return target.operation!=='bind' || literal(value)===value.quote;
    }
    function showPlan(plan) {
      if(!currentPlan(plan)) return false;
      if(plan.mark) {
        const range=spanRange(plan.mark);
        if(!range || range.toString()!==plan.mark.quote || !CSS.highlights) return false;
        CSS.highlights.set('nox-candidate',new Highlight(range));
      }
      return true;
    }
    async function applyPlan(plan,requestId,receipt) {
      if(!currentPlan(plan)) return explain({kind:'stale'}).text;
      const {target:{operation,field},value}=plan;
      if(operation==='sharing') return sharing?.choose() ? {manual:true} : 'Open de gewone deelkeuze op de kaart.';
      if(operation==='document') {
        documentPanel.open=true;
        await searchDocumentField(value);
        return plan.label+' · '+(value.note.textContent || 'Bekijk het voorstel bij de richtlijn.');
      }
      if(operation==='search') {
        await searchField(field);
        const proposals=appProposals.filter(p=>p.task===field);
        return plan.label+' · '+(proposals.length ? proposals.map(p=>p.quote).join(' / ') :
          fieldSearches.get(field)?.status==='failed' ? 'Zoeken mislukt.' : 'Geen zeker voorstel.');
      }
      const version=dirty;
      confirmedEdit={requestId,receipt,version:version+1};
      try {
        if(operation==='question') {
          question.querySelector('input[value="'+field+'"]').click();
          if(entry.object_type!==field) return el('status').textContent;
          if(dirty===version) return 'Vraag gekozen. Nog niets opgeslagen.';
        } else if(operation==='bind') {
          if(plan.before) {
            rememberOrder();
            rangeOrder.set(linkId({...value,role:'core'}),rangeOrder.get(linkId(plan.before))-0.5);
          }
          selected=value;handoff=null;
          if(field==='core') await useAs('core');
          else await useAs(questionTasks()[field].role,field);
        } else {
          answerApplication([value],operation==='accept');
          if(operation==='reject') return 'Voorstel afgewezen. De annotatie blijft gelijk.';
        }
        if(dirty===version) return 'Niet toegepast. '+el('status').textContent;
        await saveDraft();
        return saveIssue?.message || el('status').textContent;
      } finally {confirmedEdit=null;}
    }
    function observe() {
      const current=queued || checkSelection || documentSelection || replacementSelection || handoff || selected;
      const ranges=current ? [current] : entry.ranges;
      const spans=ranges.map(({block_id,start,end})=>[block_id,start,end]);
      const rows=visibleRows();
      const command={route:location.pathname,...suggestionBasis(),annotation_id:entry.annotation_id,revision:entry.revision};
      const identity=JSON.stringify([command,location.href,dirty,selectionVersion,spans,entry.object_type,
        order.value,rows.map(row=>row.dataset.annotationId),(marked || pointed)?.dataset.annotationId,Boolean(current)]);
      const proposals=Array.from(el('simple-rows').querySelectorAll('[data-application="accept"]'),button=>proposalFor.get(button)).filter(Boolean);
      return {identity,command,spans,rows,raw:!!current,block:pointedBlock,proposals};
    }
    function prepare(action, original) {
      const now=observe();
      if(now.identity!==original.identity || state.selectionGeneration!==state.generation ||
         dirty!==committed || saving || leaving || finalizing) return {kind:'stale'};
      // Nox transports document searches as card commands. Only plan/currentPlan
      // know the operation, so the common check must allow the document step.
      if(action==='card') return contextLoaded && !confirming && (firstStep || (question && !question.disabled)) &&
        !sharing?.open && !selectingDocument &&
        !queued && !checkSelection && !entry.disposition && !entry.historical_finding && !deriving &&
        !running && !saveIssue && !confirmedEdit ? {kind:action} : {kind:'stale'};
      if(action==='preview' || action==='take') return original.block===pointedBlock && sourceScope() ?
        {kind:action} : {kind:'scope'};
      if(action==='view') return {kind:action};
      if(action==='recommendation') return {kind:action,type:entry.revision ? typeName(entry.object_type) : 'Nog geen type'};
      if(action==='reason') return {kind:action,messages:checkIsCurrent() ? visibleFindings(check.findings) : []};
      if(action==='findings') {
        if(!checkIsCurrent()) return {kind:'unchecked'};
        return {kind:'findings',messages:visibleFindings(check.findings),fragments:now.spans.length};
      }
      if(action!=='next' || now.raw) return {kind:'clarify'};
      const cursor=marked || pointed;
      const index=now.rows.findIndex(row=>cursor ? row===cursor : row.dataset.annotationId===entry.annotation_id);
      if(index<0) return {kind:'clarify'};
      const target=now.rows[index+1];
      if(!target) return {kind:'end'};
      return {kind:'next',target,position:index+2};
    }
    function mark(row) {
      unmark();
      marked=row;
      row.dataset.noxCurrent='true';
      row.scrollIntoView({block:'nearest'});
    }
    function explain(result) {
      if(result.kind==='next') {
        const row=result.target;
        const item=state.cardSummaries.get(row.dataset.annotationId);
        const quote=item.ranges?.find(range=>range.role==='core')?.quote || item.pending_range?.quote || '';
        const excerpt=Array.from(quote).slice(0,80).join('');
        return {text:'Gemarkeerd · '+result.position+' · '+excerpt+(excerpt===quote ? '' : '…')+' · versie '+item.revision};
      }
      if(result.kind==='view') return {text:'Weergavecontrole van dit document'};
      if(result.kind==='reason') return {text:'Actuele kaartcontrole',messages:result.messages};
      if(result.kind==='recommendation') return {text:'Geregistreerd type · '+result.type+
        '. Of de gekozen tekst een aanbeveling kan zijn, beoordeel je zelf.'};
      if(result.kind==='findings') {
        const n=result.fragments;
        return {text:(n===1 ? '1 fragment' : n+' fragmenten')+' op deze kaart. '+
          (result.messages.length ? 'Open punten' : 'Geen open punten in de getoonde kaartcontrole.'),
          messages:result.messages};
      }
      return {text:{
        end:'Dit is het laatste kennisobject in de lijst.',
        unchecked:'Geen actuele kaartcontrole beschikbaar. Controleer de kaart eerst.',
        scope:'Kies een centrale vraag op een lege kaart en klik in één alinea of wijs een kortere passage aan.',
        clarify:'Bedoel je een bestaand kennisobject of een mogelijke uitspraak in de bron? Kies een kaart of wijs één alinea aan.',
        stale:'De kaart of selectie is gewijzigd. Geef je opdracht opnieuw.'
      }[result.kind]};
    }
    function showMark() {
      if(marked && visibleRows().includes(marked)) marked.querySelector('a[data-open-card]').focus();
    }
    root?.addEventListener('nox:editor',event=>event.detail({observe,prepare,explain,mark,showMark,sourceAction,preview,forget,restoreManual,plan,showPlan,applyPlan}));
    root?.dispatchEvent(new Event('nox:available'));
  }
  restorePlace().catch(()=>{status('De eerdere bronpositie kon niet worden geopend. Kies een passage uit de inhoudsopgave.');});
  requestAnimationFrame(()=>requestAnimationFrame(()=>{
    if(state.source_window) {
      loadSectionCoverage();
    }
    if(state.source_window || state.selection_types) {
      const offset=Number(parameters.get('list_offset'));
      loadCardPage(Number.isSafeInteger(offset) && offset>0 ? offset : 0);
    }
  }));
  if(location.hash==='#annotation-document-check-title') {
    if(documentCheckHost.querySelector('[data-open-document-check]')) openDocumentCheck();
    else focusDocumentCheck();
  }
})();
