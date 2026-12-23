// Nox: read-only page companion. It only reads existing routes, starts the
// existing view check through its own form and composes reports in the browser.
// All server data is rendered with textContent; nothing is stored server side.
(() => {
  'use strict';
  const root = document.querySelector('[data-care-companion]');
  if (!root || root.dataset.ready) return;
  root.dataset.ready = '1';
  const toggle = root.querySelector('[data-care-toggle]');
  const panel = root.querySelector('.care-panel');
  const body = root.querySelector('[data-care-body]');
  const dot = root.querySelector('[data-care-dot]');
  const room = root.dataset.room || 'page';
  const commit = root.dataset.commit || '';
  const version = root.dataset.version || '';
  const browserErrors = [];
  const OPEN_KEY = 'metis-care-open';
  const DEPLOY_KEY = 'metis-care-deploy-check';
  // Inside the deploy check's hidden frame Nox only counts errors for the parent.
  const embedded = window.self !== window.top;

  const HELP = {
    ingest: 'Hier lever je een nieuwe bron in. Kies het bestand, de documentklasse en wie de review doet. Voor een richtlijn open je de annotatiewerkplek; een beslisboom gaat naar Vorming.',
    selection: 'Open de richtlijn om de inhoudsopgave te bevestigen, te annoteren en te bouwen. Een beslisboom start of hervat je op de documentkaart. De diagnose staat in Inzicht.',
    review: 'Hier beoordeel je de voorgestelde passages. Je beoordeling is pas vastgelegd na opslaan. Bij vier-ogen is een tweede, onafhankelijke reviewer nodig.',
    publish: 'Publicatie toont wat klaar is om te publiceren en wat nog ontbreekt. Publiceren gebeurt pas na een volledige, geldige review.',
    tree: 'Documenten toont alle bronnen per familie en klasse. Open een document voor details, versies en diagnose.',
    settings: 'Instellingen bevat accounts, verwerkingsinstellingen en technische informatie. Wijzigingen hier gelden voor iedereen.',
    accounts: 'Accountbeheer: rollen bepalen wat iemand mag. Een reviewer moet bij een document als reviewer zijn genoemd.',
    page: 'Ik help je deze pagina te begrijpen, laat zien waar het misgaat en maak samen met jou een melding.'
  };
  const REASONS = {
    not_configured: 'De weergavecontrole is in deze omgeving nog niet aangezet.',
    not_named_reviewer: 'Alleen een toegewezen reviewer van dit document kan de weergave laten controleren.',
    not_available: 'Dit document is nu niet beschikbaar voor een weergavecontrole.',
    not_supported: 'De weergavecontrole ondersteunt dit document of deze verwerkingspoging (nog) niet.',
    no_document: ''
  };
  const CHECK_STATES = {
    queued: 'In wachtrij', running: 'Wordt gecontroleerd', completed: 'Klaar',
    failed: 'Niet vastgesteld', cancelled: 'Geannuleerd'
  };

  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else node.setAttribute(key, value);
    }
    for (const child of children) if (child) node.append(child);
    return node;
  };
  const disclosure = (title, content) => el('details', {class: 'care-disclosure'}, el('summary', {text: title}), content);
  const section = (title, ...children) => el('section', {class: 'care-section'}, el('h3', {text: title}), ...children);
  const storage = (action) => { try { return action(sessionStorage); } catch (_) { return null; } };

  window.addEventListener('error', (event) => {
    browserErrors.push(String(event.message || 'scriptfout').slice(0, 160));
    refreshMood();
  });
  window.addEventListener('unhandledrejection', () => {
    browserErrors.push('onafgehandelde fout in de pagina');
    refreshMood();
  });

  const pageError = () => {
    const banner = document.querySelector('[data-error-code]');
    if (!banner) return null;
    return {
      code: banner.getAttribute('data-error-code') || '',
      text: (banner.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 400),
      reference: banner.getAttribute('data-request-id') || ''
    };
  };
  const refreshMood = () => {
    const troubled = Boolean(pageError()) || browserErrors.length > 0;
    root.dataset.mood = troubled ? 'concerned' : 'calm';
    root.dataset.errors = String(browserErrors.length);
    dot.hidden = !troubled;
  };

  const reportText = (error) => [
    'Melding Metis-console',
    'Tijd: ' + new Date().toISOString(),
    'Pagina: ' + location.pathname + location.search,
    'Foutcode: ' + (error && error.code ? error.code : '-'),
    'Melding op de pagina: ' + (error && error.text ? error.text : '-'),
    'Referentie: ' + (error && error.reference ? error.reference : '-'),
    'Versie: ' + (version || 'niet beschikbaar'),
    'Buildreferentie: ' + (commit || '-'),
    'Browserfouten: ' + (browserErrors.length ? browserErrors.slice(0, 5).join(' | ') : 'geen'),
    '',
    'Wat deed je net, en wat verwachtte je?',
    ''
  ].join('\n');

  const reportSection = (error) => {
    const area = el('textarea', {class: 'care-report', rows: '9', 'aria-label': 'Tekst van de melding'});
    area.value = reportText(error);
    const status = el('p', {class: 'care-muted', role: 'status'});
    const copy = el('button', {type: 'button', class: 'btn-secondary', text: 'Kopieer melding'});
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(area.value);
        status.textContent = 'Gekopieerd. Plak de melding in Teams, e-mail of het issue.';
      } catch (_) {
        area.select();
        status.textContent = 'Kopiëren lukte niet automatisch. De tekst is geselecteerd: gebruik Ctrl+C.';
      }
    });
    const mail = el('a', {class: 'care-link', text: 'Open in e-mail'});
    const updateMail = () => mail.setAttribute('href', 'mailto:?subject=' + encodeURIComponent('Melding Metis-console')
      + '&body=' + encodeURIComponent(area.value));
    area.addEventListener('input', updateMail);
    updateMail();
    return section('Melding maken',
      el('p', {text: 'Vul aan wat je deed. De melding blijft op jouw scherm totdat je hem zelf deelt.'}),
      area, el('div', {class: 'care-actions'}, copy, mail), status);
  };

  const problemSection = () => {
    const error = pageError();
    if (!error && !browserErrors.length) return null;
    const items = el('ol', {class: 'care-steps'},
      el('li', {text: 'Lees de melding op de pagina: die zegt wat er niet is gelukt.'}),
      el('li', {text: 'Controleer de huidige status voordat je het opnieuw probeert; een actie kan al half zichtbaar zijn voor anderen.'}),
      el('li', {text: 'Blijft het gebeuren? Maak hieronder een melding met de code en referentie.'}));
    const facts = el('p', {class: 'care-muted'});
    facts.textContent = [error && error.code ? 'Foutcode: ' + error.code : '',
      error && error.reference ? 'Referentie: ' + error.reference : '',
      browserErrors.length ? browserErrors.length + ' fout(en) in de pagina zelf' : ''].filter(Boolean).join(' · ');
    return section('Er ging iets mis', items, facts);
  };

  const fetchJson = async (url, signal) => {
    const response = await fetch(url, {signal, credentials: 'same-origin', headers: {Accept: 'application/json'}});
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  };

  // Share only an active request in this tab. Protected titles are never saved
  // in sessionStorage or reused after authorization may have changed.
  let noticesInFlight = null;
  const notices = () => {
    if (!noticesInFlight) {
      noticesInFlight = fetchJson('/raad/meldingen').finally(() => { noticesInFlight = null; });
    }
    return noticesInFlight;
  };

  const documentsSection = () => {
    const list = el('ul', {class: 'care-list'});
    const status = el('p', {class: 'care-muted', role: 'status', text: 'Meldingen worden opgehaald…'});
    storage((s) => s.removeItem('metis-care-notices'));
    const render = (page) => {
      const rows = page.documents || [];
      list.replaceChildren();
      if (!rows.length) {
        status.textContent = page.complete ? 'Geen opgeslagen verwerkingsblokkades, geblokkeerde kandidaten of recente fouten gevonden.' : 'Het overzicht is onvolledig; overige meldingen zijn nog niet gecontroleerd.';
        return;
      }
      status.textContent = rows.length + ' document(en) vragen aandacht:' + (page.complete ? '' : ' Het overzicht is onvolledig.');
      for (const row of rows) {
        const link = el('a', {href: '/tree?' + new URLSearchParams({document: row.snapshot_id}), text: row.title || row.snapshot_id});
        const detail = [row.code, ...(row.reasons || []).map((reason) => reason.code)].filter(Boolean).slice(0, 3).join(', ');
        const why = [row.processing_blocked ? 'opgeslagen verwerkingsblokkade' : '',
          row.processing_access ? (row.blocked === null ? 'aantal geblokkeerde kandidaten niet vastgesteld' : row.blocked + ' geblokkeerde kandidaten') : '',
          row.telemetry && row.telemetry.errors ? row.telemetry.errors + ' fout(en) in 24 uur' : '', detail].filter(Boolean).join(' · ');
        list.append(el('li', {}, link, why ? el('span', {class: 'care-muted', text: ' — ' + why}) : null));
      }
    };
    notices().then(render)
      .catch(() => { status.textContent = 'Meldingen zijn nu niet op te halen. Open Inzicht voor het volledige overzicht.'; });
    return section('Meldingen', status, list, el('a', {class: 'care-link', href: '/inzicht', text: 'Naar Inzicht'}));
  };

  // Status is always a read. Only submitting the existing form starts Playwright.
  const documentStatus = (documentId, attempt) => fetchJson(
    '/raad/weergavecontrole?' + new URLSearchParams({document: documentId, attempt}),
    AbortSignal.timeout(15000));

  const checkResult = (check) => {
    if (check.state === 'completed') {
      return `${check.passed} geslaagd, ${check.differences} afwijking(en), ${check.not_established} niet vastgesteld`;
    }
    if (check.reason === 'browser_timeout') return 'De controle duurde te lang.';
    if (check.reason === 'context_changed') return 'De gegevens zijn gewijzigd.';
    return '';
  };

  const viewCheckSection = (documentId, attempt) => {
    const holder = section('Weergavecontrole');
    holder.dataset.noxView = '';
    const status = el('p', {class: 'care-muted', role: 'status'});
    const content = el('div');
    const refresh = el('button', {type: 'button', class: 'btn-secondary', text: 'Vernieuw status'});
    const actions = el('div', {class: 'care-actions'}, refresh);
    holder.append(status, actions, content);
    const update = async () => {
      refresh.disabled = true;
      holder.setAttribute('aria-busy', 'true');
      actions.querySelector('form')?.remove();
      content.replaceChildren();
      status.textContent = 'Status wordt opgehaald…';
      try {
        const data = await documentStatus(documentId, attempt);
        status.textContent = REASONS[data.reason] || REASONS.not_available;
        if (!data.available) return;
        const checks = data.checks || [];
        if (data.form) {
          status.textContent = 'Alleen de weergave wordt gecontroleerd. Dit is geen inhoudelijke beoordeling.';
        } else if (checks.length) {
          status.textContent += ' Hieronder staan eerdere controles. Dit is geen inhoudelijke beoordeling.';
        }
        if (data.form && !checks.some(row => row.state === 'queued' || row.state === 'running')) {
          const form = el('form', {method: 'post', action: '/inzicht/document/weergavecontrole'});
          for (const [name, value] of Object.entries(data.form)) form.append(el('input', {type: 'hidden', name, value}));
          form.append(el('button', {type: 'submit', class: 'btn-primary', text: 'Controleer weergave'}));
          actions.prepend(form);
        }
        if (checks.length) {
          const list = el('ul', {class: 'care-list'});
          for (const check of checks) {
            const details = [checkResult(check), check.created_at.slice(0, 16).replace('T', ' ')].filter(Boolean);
            list.append(el('li', {},
              el('a', {href: '/inzicht/weergavecontrole/' + encodeURIComponent(check.id),
                target: '_blank', rel: 'noopener', title: 'Onderzoeksgegevens (JSON) in een nieuw tabblad',
                text: CHECK_STATES[check.state] || CHECK_STATES.failed}),
              el('span', {class: 'care-muted', text: ' — ' + details.join(' · ')})));
          }
          content.append(list, el('a', {class: 'care-link', text: 'Overzicht van documentcontroles',
            href: '/tree?' + new URLSearchParams({document: documentId, attempt}) + '#weergavecontrole'}));
        }
      } catch {
        actions.querySelector('form')?.remove();
        content.replaceChildren();
        status.textContent = 'De status is nu niet op te halen. Probeer het later opnieuw of open Inzicht.';
      } finally {
        holder.setAttribute('aria-busy', 'false');
        refresh.disabled = false;
      }
    };
    refresh.addEventListener('click', update);
    update();
    return holder;
  };

  // Deploy check: open every main page once, in this browser with this sign-in,
  // in a hidden sandboxed frame without forms, popups or top navigation. Only
  // GET page loads; it reads what a person would see and stores nothing server side.
  const PAGE_TIMEOUT = 20000;
  const SETTLE = 1500;
  // Same rooms as the server-side navigation (_nav), plus Inzicht.
  const DEPLOY_PAGES = [
    ['Inleveren', '/ingest'], ['Vorming', '/source-selection'], ['Review', '/review'],
    ['Publicatie', '/publish'], ['Documenten', '/tree'], ['Instellingen', '/settings'], ['Inzicht', '/inzicht']
  ].map(([label, path]) => ({label, path}));

  // The header lists the roles after "rollen:" (separated by "·" or ","); a refusal
  // for a role the account has is a fault.
  // Read the dedicated role element, so a display name containing "rollen:" cannot mislead.
  const accountRoles = () => {
    const holder = document.querySelector('header.topbar .who-roles') || document.querySelector('header.topbar .who');
    const text = (holder && holder.textContent) || '';
    const marker = text.lastIndexOf('rollen:');
    return text.slice(marker < 0 ? 0 : marker + 'rollen:'.length)
      .split(/[,·]/).map((role) => role.trim()).filter(Boolean);
  };

  const probePage = (page) => new Promise((resolve) => {
    const frame = el('iframe', {class: 'care-probe', sandbox: 'allow-same-origin allow-scripts',
      'aria-hidden': 'true', tabindex: '-1', title: 'Deploy-controle'});
    const started = performance.now();
    let settled = false;
    let lateErrors = 0;
    let readiness = {step: 'page_usability', expected: 'task_controls_available', observed: 'navigation_pending', verdict: 'not_established'};
    let poll;
    const finish = (outcome) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      clearTimeout(poll);
      frame.remove();
      const elapsed_ms = Math.round(performance.now() - started);
      const seconds = elapsed_ms / 1000;
      const verdict = outcome.skipped || outcome.problem === 'login' ? 'not_checked_access' : outcome.ok ? 'pass' :
        ['timeout', 'incomplete', 'unreadable'].includes(outcome.problem) ? 'not_established' : 'fail';
      const observed = outcome.skipped ? 'missing_access' : readiness.observed === 'navigation_pending' && outcome.problem ? outcome.problem : readiness.observed;
      resolve({...page, ...outcome, verdict,
        diagnosis: {...readiness, verdict, observed, elapsed_ms}, seconds: seconds.toLocaleString('nl-NL', {minimumFractionDigits: 1, maximumFractionDigits: 1})});
    };
    // Our pages never leave the origin: a cross-origin frame is the Entra sign-in.
    const signIn = () => {
      try {
        const path = frame.contentWindow.location.pathname;
        return path === '/login' || path.startsWith('/auth/');
      } catch (_) {
        return true;
      }
    };
    const timer = setTimeout(() => finish({ok: false, problem: signIn() ? 'login' : 'timeout'}), PAGE_TIMEOUT);
    frame.addEventListener('load', () => {
      if (signIn()) {
        finish({ok: false, problem: 'login'});
        return;
      }
      const win = frame.contentWindow;
      win.addEventListener('error', () => { lateErrors += 1; });
      const inspect = () => {
        try {
          const doc = frame.contentDocument;
          const nav = win.performance.getEntriesByType('navigation')[0];
          const status = nav && nav.responseStatus ? nav.responseStatus : 0;
          const banner = doc.querySelector('[data-error-code]');
          const shell = doc.querySelector('[data-care-companion]');
          // Nox inside the frame counts from its own start; the listener only after load.
          const errors = Math.max(Number(shell && shell.dataset.errors || 0), lateErrors);
          readiness.navigation = {route:page.path, state:'loaded', status, reference:banner?.getAttribute('data-request-id') || null};
          const code = banner ? banner.getAttribute('data-error-code') || '' : '';
          // Local sign-in answers protected pages with not_authenticated, and / with a login form.
          if (signIn() || code === 'not_authenticated' || doc.querySelector('input[type=password]')) finish({ok: false, problem: 'login'});
          // A page this role may not open is not a deploy fault.
          else if (/_role_required$/.test(code) && !accountRoles().includes(code.replace(/_role_required$/, ''))) finish({ok: true, skipped: true, code});
          else if (banner) finish({ok: false, problem: 'error', code, reference: banner.getAttribute('data-request-id') || ''});
          else if (status >= 400) finish({ok: false, problem: 'status', status});
          // A page that lands elsewhere in the console did not load itself.
          else if (win.location.pathname !== page.path) finish({ok: false, problem: 'redirect', landed: win.location.pathname});
          else if (!shell) finish({ok: false, problem: 'incomplete', status});
          else if (errors) finish({ok: false, problem: 'script', errors});
          else {
            readiness = win.MetisPageReadiness ? {...win.MetisPageReadiness(page.path), navigation:readiness.navigation} : {...readiness, observed: 'readiness_unavailable'};
            if (readiness.request?.state === '401') finish({ok:false, problem:'login'});
            else if (readiness.verdict === 'pass') finish({ok: true});
            else if (['partial', 'error'].includes(readiness.observed)) finish({ok: false, problem: 'incomplete'});
            else poll = setTimeout(inspect, 100);
          }
        } catch (_) {
          finish({ok: false, problem: 'unreadable'});
        }
      };
      poll = setTimeout(inspect, SETTLE);
    });
    frame.setAttribute('src', page.path === '/inzicht' ? '/inzicht?tab=documenten' : page.path);
    document.body.append(frame);
  });

  const deployProblem = (row) => ({
    timeout: 'laadt niet binnen ' + PAGE_TIMEOUT / 1000 + ' seconden',
    login: 'vraagt om aanmelden; meld je opnieuw aan',
    error: 'toont een foutmelding; open de controledetails voor code en referentie',
    status: 'geeft foutstatus ' + row.status,
    redirect: 'stuurt door naar ' + row.landed,
    incomplete: 'is niet volledig geladen' + (row.status ? ' (status ' + row.status + ')' : ''),
    script: row.errors + ' scriptfout(en) in de pagina',
    unreadable: 'kon niet worden uitgelezen'
  }[row.problem] || 'onbekend probleem');

  const deployText = (run) => [
    'Bruikbaarheidscontrole Metis-console',
    'Tijd: ' + run.at,
    'Versie: ' + (run.version || 'niet beschikbaar'),
    'Buildreferentie: ' + (run.commit || '-'),
    ...run.rows.map((row) => (row.verdict === 'not_checked_access' ? 'NIET  ' : row.verdict === 'not_established' ? 'ONBEKEND  ' : row.ok ? 'OK    ' : 'FOUT  ') + row.label + ' (' + row.path + ') — '
      + (row.skipped ? 'geen toegang met jouw rol' : row.ok ? 'bruikbaar, ' + row.seconds + ' s' : deployProblem(row))
      + (row.diagnosis ? '\n  ' + JSON.stringify(row.diagnosis) : ''))
  ].join('\n');

  // One run per page; the panel re-renders on reopen, so the run lives here
  // and reports to whichever section is currently shown.
  let deployProgress = '';
  let deployView = null;

  const deploySection = () => {
    const status = el('p', {class: 'care-muted', role: 'status'});
    const list = el('ul', {class: 'care-list'});
    const evidence = el('div');
    const technical = disclosure('Controledetails', evidence);
    technical.hidden = true;
    const start = el('button', {type: 'button', class: new URLSearchParams(location.search).get('document') ? 'btn-secondary' : 'btn-primary', text: "Controleer alle pagina's"});
    const copy = el('button', {type: 'button', class: 'btn-secondary', text: 'Kopieer uitslag'});
    // Button classes set display, so the hidden attribute alone would not hide it.
    const actions = el('div', {class: 'care-actions'}, start);
    // sessionStorage survives a sign-out in this tab: only show a run of the same account and roles.
    const who = (document.querySelector('header.topbar .who') || {}).textContent || '';
    let last = storage((s) => JSON.parse(s.getItem(DEPLOY_KEY) || 'null'));
    if (last && (last.who !== who || last.schema !== 'task-ready-v2')) last = null;
    const show = (run) => {
      list.replaceChildren(...run.rows.map((row) => el('li', {'data-deploy-page': row.path,
        'data-deploy-result': row.verdict === 'not_checked_access' ? 'skipped' : row.ok ? 'ok' : 'problem'},
        el('strong', {text: row.label}),
        el('span', {class: 'care-muted', text: ' — ' + (row.skipped ? 'niet gecontroleerd: geen toegang met jouw rol'
          : row.ok ? 'bruikbaar · ' + row.seconds + ' s' : (row.verdict === 'not_checked_access' ? 'niet gecontroleerd: ' : row.verdict === 'not_established' ? 'niet vastgesteld: ' : 'afwijking: ') + deployProblem(row))}))));
      evidence.replaceChildren(...run.rows.map(row => el('div', {},
        el('strong', {text: row.label}),
        el('pre', {text: JSON.stringify({verdict:row.verdict, code:row.code, reference:row.reference, ...row.diagnosis}, null, 2)}),
        el('a', {href:'/inzicht?tab=systeem&route=' + encodeURIComponent(row.path) + '&q=' + encodeURIComponent(row.diagnosis?.request?.reference || row.diagnosis?.navigation?.reference || row.reference || ''), text:'Beschikbare verzoekdiagnostiek'}))));
      technical.hidden = false;
      const counts = verdict => run.rows.filter(row => row.verdict === verdict).length;
      status.textContent = counts('pass') + ' bruikbaar · ' + counts('fail') + ' afwijking(en) · '
        + counts('not_established') + ' niet vastgesteld · ' + counts('not_checked_access') + ' niet gecontroleerd.'
        + ' Versie ' + (run.version || 'niet beschikbaar') + ', gecontroleerd ' + run.at.slice(11, 16) + ' (UTC).'
        + (run.rows.some(row => row.problem === 'login') ? ' Gestopt: meld je opnieuw aan en controleer daarna opnieuw. '
          + (DEPLOY_PAGES.length - run.rows.length) + ' overige pagina’s zijn niet gecontroleerd.' : '')
        + (counts('not_established') ? ' Probeer opnieuw. Blijft de controle onvolledig? Open de controledetails of maak hieronder een melding.' : '');
      actions.append(copy);
    };
    const view = {
      progress: (text) => { start.disabled = true; list.replaceChildren(); copy.remove(); technical.hidden = true; status.textContent = text; },
      done: (run) => { last = run; start.disabled = false; show(run); }
    };
    deployView = view;
    start.addEventListener('click', async () => {
      if (deployProgress) return;
      const pages = DEPLOY_PAGES;
      const rows = [];
      for (const [index, page] of pages.entries()) {
        deployProgress = 'Bezig: ' + page.label + ' (' + (index + 1) + ' van ' + pages.length + ')…';
        deployView.progress(deployProgress);
        const row = await probePage(page);
        rows.push(row);
        // Further pages would only start more sign-in flows.
        if (row.problem === 'login') break;
      }
      const run = {schema:'task-ready-v2', at: new Date().toISOString(), commit, version, who, rows};
      storage((s) => s.setItem(DEPLOY_KEY, JSON.stringify(run)));
      deployProgress = '';
      deployView.done(run);
    });
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(deployText(last));
        status.textContent = 'Uitslag gekopieerd.';
      } catch (_) {
        status.textContent = 'Kopiëren lukte niet automatisch.';
      }
    });
    if (deployProgress) view.progress(deployProgress);
    else if (last) show(last);
    return section('Controle na deploy',
      el('p', {text: "Controleert of de belangrijkste bediening en gegevens beschikbaar zijn. Een geldige lege lijst mag slagen. Dit bewijst geen inhoudelijke juistheid."}),
      actions, status, list, technical);
  };

  // Resolve only complete, explicit requests. Never parse document or finding text.
  const commands = new Map([
    ['wat ontbreekt', 'findings'], ['wat staat er nog open', 'findings'],
    ['waarom kan ik niet opslaan', 'reason'], ['waarom is deze kaart geblokkeerd', 'reason'],
    ['waarom is dit een aanbeveling', 'recommendation'],
    ['controleer de weergave van dit document', 'view'], ['open de weergavecontrole', 'view'],
    ['controleer dit document', 'clarify'], ['controleer de kaart', 'clarify'],
    ['waarom ontbreekt de pijl', 'tree'], ['teken de pijl', 'tree'], ['teken een pijl', 'tree'],
    ['toon de verbindingen', 'tree'], ['toon de bevindingen', 'findings'],
    ['selecteer het volgende kennisobject', 'next']
  ]);
  let tab;
  // Only final local results can reach the read-only command path. A held
  // recording is a separate, explicitly disclosed transcription request.
  function speechControls({observe, busy, accept, cancel, tree}) {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const local = Recognition?.available && 'processLocally' in Recognition.prototype;
    const cloud = !tree && root.dataset.transcription === 'enabled' && !!window.MediaRecorder;
    const button = text => el('button', {type:'button', class:'btn-secondary', text});
    const hands = button('Handsfree'), brief = button('10 seconden'), hold = button('Houd ingedrukt');
    const pause = button('Stop luisteren'), install = button('Installeer Nederlands');
    const status = el('p', {'aria-live':'polite', text:'Microfoon uit'});
    const indicator = el('span',{class:'nox-mic-indicator'});
    const controls = el('div', {class:'care-actions'}, hands, brief, hold, install, pause);
    const box = el('details', {class:'nox-speech'}, el('summary', {text:'Spraak'}),
      el('p', {text:'Handsfree luistert op dit apparaat. Begin elke opdracht met “Nox”. Zeg “Nox, pauzeer” om te stoppen. Er gaat geen audio naar de server.'}),
      cloud && el('p',{text:'Alleen bij ingedrukt houden gaat je opname via Metis naar OpenAI voor transcriptie. Laat los en controleer de tekst.'}),
      controls, status);
    const supported = window.isSecureContext && navigator.locks && navigator.mediaDevices?.getUserMedia;
    let session, ready = false;
    function paint(message) {
      status.textContent = message;
      if (session) {
        indicator.textContent = message.split(/[.·]/)[0].trim();
        if (!indicator.isConnected) panel.querySelector('#care-title').after(indicator);
      } else indicator.remove();
      hands.disabled = brief.disabled = !ready || !!session;
      hold.disabled = !supported || (!ready && !cloud) || (!!session && session.mode !== 'hold');
      pause.hidden = !session;
      box.dataset.listening = String(!!session);
    }
    function stop(reason = '') {
      const s = session;
      session = null;
      if (s) {
        clearTimeout(s.timer);
        clearTimeout(s.restart);
        clearInterval(s.watch);
        s.life.abort();
        s.stream?.getTracks().forEach(track => track.stop());
        s.recognition?.abort();
        if (s.recorder?.state === 'recording') s.recorder.stop();
        s.unlock?.();
        cancel();
      }
      paint('Microfoon uit.' + (reason ? ' ' + reason : ''));
    }
    const options = {langs:['nl-NL'], processLocally:true};
    async function check(download = false) {
      install.hidden = true;
      if (supported && local) {
        try {
          if (download) await Recognition.install(options);
          const availability = await Recognition.available(options);
          if (!box.open || session) return;
          ready = availability === 'available';
          install.hidden = availability !== 'downloadable' || !Recognition.install;
        } catch { ready = false; }
      }
      if (!session) stop(ready ? '' : 'Lokale Nederlandse herkenning is niet beschikbaar.' +
        (cloud && supported ? ' Houd de knop ingedrukt of typ.' : ' Je kunt typen.'));
    }
    install.hidden = true;
    paint('Microfoon uit.');
    install.onclick = () => check(true);
    box.ontoggle = () => box.open ? check() : stop();

    function deliver(s, text, original) {
      if (session !== s || document.hidden || !box.isConnected || !box.open) return;
      if (s.mode !== 'hold') {
        const match = /^nox[,.!?]?\s+(.+)$/iu.exec(text.trim());
        if (!match) return;
        text = match[1];
      }
      if (/^pauzeer[.!?]?$/i.test(text.trim())) return stop();
      if (!original || busy()) {
        if (s.mode === 'hold') stop();
        return;
      }
      const current = observe();
      if (current.identity !== original.identity || current.block !== original.block)
        return stop('De selectie is gewijzigd. Geef de opdracht opnieuw.');
      if (s.mode === 'hold') stop();
      else paint('Verwerkt · zeg “Nox, pauzeer” om te stoppen.');
      Promise.resolve(accept(text, original, s.mode === 'hold')).finally(() => {
        if (session === s) paint(s.mode === 'brief' ? 'Luistert lokaal · maximaal 10 seconden' :
          'Luistert lokaal · zeg “Nox, pauzeer” om te stoppen.');
      });
    }
    function listen(s) {
      if (session !== s) return;
      const rec = s.recognition = new Recognition();
      rec.lang = 'nl-NL';
      rec.processLocally = true;
      if (rec.processLocally !== true) return stop('Lokale herkenning ontbreekt.');
      rec.continuous = true;
      rec.interimResults = false;
      let first = 0, original = s.mode === 'hold' ? s.original : null;
      const valid = () => session === s && s.recognition === rec;
      rec.onspeechstart = () => {
        if (valid() && s.mode !== 'hold') original = observe();
      };
      rec.onresult = event => {
        if (!valid()) return;
        for (let i=Math.max(first,event.resultIndex); i<event.results.length && valid(); i++) {
          const result = event.results[i];
          if (!result.isFinal) break;
          first = i+1;
          if (s.mode === 'hold') s.phrase += ' ' + result[0].transcript;
          else deliver(s,result[0].transcript,original);
          original = null;
        }
      };
      rec.onerror = e => {
        if (valid() && e.error !== 'no-speech') stop('Spraakherkenning gestopt. Probeer opnieuw.');
      };
      rec.onend = () => {
        if (!valid()) return;
        s.recognition = null;
        if (s.mode === 'hold') {
          if (s.released && s.phrase.trim()) deliver(s,s.phrase,s.original);
          else stop('Geen opdracht ontvangen.');
          return;
        }
        // Some engines end a recognition cycle on silence. Only continue
        // inside this still active, visible session with a live input track.
        s.restart = setTimeout(() => {
          if (session !== s) return;
          if (document.hidden || !s.stream.active) return stop();
          try { listen(s); } catch { stop('Herkenning niet beschikbaar.'); }
        }, 200);
      };
      rec.start(s.stream.getAudioTracks()[0]);
    }
    function record(s) {
      const mimeType = ['audio/webm','audio/mp4'].find(type => MediaRecorder.isTypeSupported(type));
      if (!mimeType) return stop('Dit opnameformaat wordt niet ondersteund.');
      const recorder = s.recorder = new MediaRecorder(s.stream,{mimeType});
      const chunks = [];
      recorder.ondataavailable = e => { if (session === s) chunks.push(e.data); };
      recorder.onerror = () => { if (session === s) stop('Opname mislukt.'); };
      recorder.onstop = async () => {
        if (session !== s || !s.released) return;
        try {
          const response = await fetch('/raad/transcriptie', {
            method:'POST', cache:'no-store', signal:s.life.signal, redirect:'error',
            headers:{'X-Nox':'annotations','X-Nox-Context':encodeURIComponent(JSON.stringify(s.original.command))},
            body:new Blob(chunks,{type:mimeType})
          });
          if (!response.ok) throw Error();
          const answer = await response.json();
          if (Object.keys(answer).join() !== 'text' || typeof answer.text !== 'string') throw Error();
          deliver(s,answer.text,s.original);
        } catch { if (session === s) stop('Transcriptie mislukt. Je kunt typen.'); }
      };
      recorder.start();
    }
    function start(mode) {
      if (session || document.hidden || !navigator.onLine || !supported || !box.open) return;
      if (!ready && !(mode === 'hold' && cloud)) return;
      if (busy()) return stop('Rond eerst de huidige opdracht af.');
      const s = session = {mode, original:observe(), life:new AbortController(), phrase:''};
      const events = {signal:s.life.signal};
      const end = () => stop();
      for (const name of ['pagehide','offline','blur','popstate','hashchange']) window.addEventListener(name,end,events);
      document.addEventListener('freeze',end,events);
      document.addEventListener('submit',e => { if (e.target.matches('form[action="/logout"]')) stop(); },events);
      document.addEventListener('keydown',e => { if (e.key === 'Escape') stop(); },events);
      paint('Wachten op microfoontoegang…');
      s.timer = setTimeout(end,15000);
      navigator.locks.request('metis-nox-microphone',{ifAvailable:true},async lock => {
        if (session !== s) return;
        if (!lock) return stop('Nox luistert al in een ander tabblad.');
        const done = new Promise(resolve => s.unlock = resolve);
        const stream = await navigator.mediaDevices.getUserMedia({audio:true,video:false});
        if (session !== s || document.hidden || !box.isConnected || !box.open) {
          stream.getTracks().forEach(t => t.stop());
          if (session === s) stop();
          return;
        }
        s.stream = stream;
        stream.getTracks().forEach(t => t.addEventListener('ended',end,events));
        clearTimeout(s.timer);
        if (mode !== 'hands') s.timer = setTimeout(end,mode === 'brief' ? 10000 : 15000);
        if (mode === 'hold' && cloud) record(s);
        else listen(s);
        paint(mode === 'hold' ? 'Neemt opdracht op. Laat los om te stoppen.' :
          mode === 'brief' ? 'Luistert lokaal · maximaal 10 seconden' : 'Luistert lokaal · zeg “Nox, pauzeer” om te stoppen.');
        s.watch = setInterval(async () => {
          try {
            const response = await fetch('/session/status',{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(5000)});
            if (response.status === 404) return;
            if (!response.ok || !(Number((await response.json()).remaining_seconds)>0)) throw Error();
          } catch { if (session === s) stop('Controleer je sessie.'); }
        },15000);
        return done;
      }).catch(() => { if (session === s) stop('Geen microfoontoegang. Je kunt typen.'); });
    }
    function release() {
      const s = session;
      if (s?.mode !== 'hold' || s.released) return;
      if (!s.stream) return stop();
      s.released = true;
      clearTimeout(s.timer);
      s.timer = setTimeout(() => stop('Geen antwoord ontvangen.'),15000);
      paint('Microfoon uit. Verwerkt de opdracht…');
      s.recorder?.stop();
      s.recognition?.stop();
      s.stream.getTracks().forEach(t => t.stop());
    }
    hands.onclick = () => start('hands');
    brief.onclick = () => start('brief');
    pause.onclick = () => stop();
    hold.style.touchAction = 'none';
    hold.oncontextmenu = event => event.preventDefault();
    hold.onlostpointercapture = () => {
      if (session?.mode === 'hold' && !session.released) stop();
    };
    hold.onpointerdown = e => {
      if (e.button !== 0 || !e.isPrimary) return;
      hold.setPointerCapture(e.pointerId);
      start('hold');
    };
    hold.onpointerup = release;
    hold.onpointercancel = () => stop();
    hold.onkeydown = e => {
      if (e.key === ' ' && !e.repeat) { e.preventDefault(); start('hold'); }
    };
    hold.onkeyup = e => { if (e.key === ' ') release(); };
    hold.onblur = () => { if (session?.mode === 'hold' && !session.released) stop(); };
    return {box,stop};
  }

  let cancelCommand, clearSource;
  function commandSection(editor) {
    const input = el('input', {id: 'nox-command', type: 'text', maxlength: 120, autocomplete: 'off',
      placeholder: 'Wat ontbreekt?', 'aria-describedby': 'nox-examples'});
    const submit = el('button', {type: 'submit', class: 'btn-primary', text: 'Vraag'});
    const output = el('div', {role: 'status', 'aria-live': 'polite'});
    const form = el('form', {class: 'care-actions'}, input, submit);
    let context, active, pending;
    const clear = () => {
      active?.abort();
      if (pending) editor.forget();
      pending = active = context = null;
      submit.disabled = false;
      output.replaceChildren();
    };
    let voiceRequest, dictated;
    const normalize = value => value.toLowerCase().trim().replace(/[.?!]$/, '').replace(/\s+/g, ' ');
    const speech = speechControls({
      observe:editor.observe, tree:editor.tree,
      busy:() => !!(active || pending || input.value),
      cancel:() => {
        if (voiceRequest && active === voiceRequest) clear();
      },
      accept:(value, snapshot, draft) => {
        const text = normalize(value);
        const kind = commands.get(text) || editor.sourceAction?.(text);
        if (!text || text.length > 120 || (!['next','findings','reason','recommendation','tree','preview'].includes(kind)
            && text !== 'selecteer een kennisobject') || ['laat vervallen','selecteer alle kennisobjecten'].includes(text)) {
          output.textContent = 'Geen veilige opdracht herkend. Probeer opnieuw of typ je vraag.';
          return;
        }
        if (draft) {
          input.value = value.trim();
          context = dictated = snapshot;
          output.textContent = 'Controleer de tekst en kies Vraag.';
        } else return run(text,snapshot);
      }
    });
    input.addEventListener('input', () => { dictated = null; speech.stop(); });
    cancelCommand = () => { speech.stop(); dictated = null; clear(); input.value = ''; editor.forget?.(); };
    clearSource = () => {
      if (!active && !input.value) clear();
    };
    function restoreManual() {
      if (editor.restoreManual?.()) input.blur();
    }
    function sourceAnswer(result) {
      if (result.restore) restoreManual();
      if (result.taken) { setOpen(false, false); return; }
      output.replaceChildren(el('p', {text:result.text}));
      const button = text => {
        const control = el('button', {type:'button', class:'btn-secondary', text});
        control.addEventListener('click', () => {
          input.value = text;
          context = editor.observe();
          form.requestSubmit();
        });
        return control;
      };
      for (const [label, excerpt] of result.options || []) output.append(el('p', {text:excerpt}),button(label));
      if (result.quote) {
        output.append(el('p', {},el('strong', {text:result.quote})));
        if (result.context !== result.quote) output.append(el('p', {text:'Controleer voorwaarden en uitzonderingen in de passage.'}),
          el('p', {class:'care-muted', text:result.context}));
        output.append(el('div', {class:'care-actions'},button('Gebruik deze selectie'),button('Laat vervallen')));
      }
    }
    const capture = () => {
      if (!input.value && !active) context = editor.observe();
    };
    input.addEventListener('pointerdown', capture);
    input.addEventListener('focus', capture);
    input.addEventListener('input', () => {
      if (!input.value || active) clear();
      context ??= editor.observe();
    });
    async function post(path, payload, signal) {
      const response = await fetch('/raad/' + path, {method: 'POST', signal, cache: 'no-store',
        headers: {'Content-Type': 'application/json', 'X-Nox': 'annotations'}, body: JSON.stringify(payload)});
      if (response.status === 401 || response.status === 403) speech.stop('Controleer je sessie.');
      if (!response.ok) throw new Error(String(response.status));
      return response.json();
    }
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (active || !input.value.trim()) return;
      const snapshot = dictated;
      dictated = null;
      run(normalize(input.value),snapshot);
    });
    async function run(text, spoken) {
      const confirmation = !spoken && pending && ['ja','toepassen'].includes(text) ? pending : null;
      const plan = !spoken && (confirmation?.plan || editor.plan?.(text,context));
      const requested = commands.get(text) || (plan ? 'card' : editor.sourceAction?.(text));
      const action = editor.tree && requested === 'findings' ? 'tree' : requested;
      const original = spoken || confirmation?.plan.original || context;
      const cancel = pending && ['annuleer','annuleren','laat vervallen'].includes(text);
      clear();
      input.value = '';
      if (cancel || plan?.message) {
        output.textContent = cancel ? 'Geannuleerd. De kaart is ongewijzigd.' : plan.message;
        return;
      }
      const source = action === 'preview' || action === 'take';
      if (!source) editor.forget?.();
      if (source && (text === 'laat vervallen' || text === 'selecteer alle kennisobjecten')) {
        editor.forget();
        restoreManual();
        output.textContent = text === 'laat vervallen' ? 'Voorvertoning vervallen. De kaart is ongewijzigd.' :
          'Wijs één alinea aan. Kies bijvoorbeeld “Markeer de tweede zin”.';
        return;
      }
      if (action === 'clarify') {
        output.textContent = 'Welke controle bedoel je? De weergave van het document of de open punten op de kaart?';
        return;
      }
      if (!action || !original) {
        restoreManual();
        output.textContent = text.includes('kennisobject') || text.includes('dit') ?
          editor.explain({kind: 'clarify'}).text :
          'Deze opdracht herken ik niet. Vraag naar open punten of het volgende kennisobject.';
        return;
      }
      const preview = editor.prepare(action, original);
      if (preview.kind !== action) {
        editor.forget?.();
        output.textContent = editor.explain(preview).text;
        return;
      }
      const command = confirmation?.payload.command || {...original.command, action, ...(plan ? {target:plan.target} : {}), tab_id: tab ??= crypto.randomUUID(), request_id: crypto.randomUUID(),
        context_id: crypto.randomUUID(), selection_id: source || original.spans.length ? crypto.randomUUID() : null};
      active = new AbortController();
      const {signal} = active;
      submit.disabled = true;
      output.textContent = 'Kaartversie controleren…';
      const controller = active;
      if (spoken) voiceRequest = controller;
      const timeout = setTimeout(() => controller.abort('timeout'), 15000);
      try {
        const payload = confirmation?.payload || {command, ...await post('sessies', command, signal)};
        const permit = await post('opdrachten', payload, signal);
        if (signal.aborted || !form.isConnected) return;
        if (['request_id','context_id','tab_id','action'].some(key => permit[key] !== command[key])) throw Error();
        const result = editor.prepare(action, original);
        if (action === 'card' && result.kind === action) {
          if (!confirmation && !['search','document','sharing'].includes(plan.target.operation)) {
            if (!editor.showPlan(plan)) { output.textContent = editor.explain({kind:'stale'}).text; return; }
            const choice = pending = {plan,payload};
            const control = (label,style) => {
              const button = el('button', {type:'button',class:style,text:label});
              button.addEventListener('click', () => {
                if (pending !== choice || !button.isConnected) return;
                if (label === 'Toepassen' && input.value.trim()) { form.requestSubmit(); return; }
                input.value = label;
                form.requestSubmit();
              });
              return button;
            };
            output.replaceChildren(el('p',{text:plan.label}),el('p',{},el('strong',{text:plan.quote})),
              el('div',{class:'care-actions'},control('Toepassen','btn-primary'),control('Annuleren','btn-secondary')));
            return;
          }
          clearTimeout(timeout);
          output.textContent = confirmation ? 'Kaart bijwerken…' : 'Zoeken…';
          const message = await editor.applyPlan(plan,command.request_id,async () =>
            (await post('opdrachten',{...payload,receipt:true},AbortSignal.timeout(10000))).result);
          if (!signal.aborted && message.manual) setOpen(false,false);
          else if (!signal.aborted) output.textContent = message;
          return;
        }
        if (source && result.kind === action) {
          sourceAnswer(editor.preview(text, original));
          return;
        }
        if (source) editor.forget();
        const answer = editor.explain(result);
        if (result.kind === 'next') editor.mark(result.target);
        output.replaceChildren(el('p', {text: answer.text}));
        if (result.kind === 'view') {
          const holder = body.querySelector('[data-nox-view]');
          const target = holder?.querySelector('button[type=submit]') || holder?.querySelector('button');
          target?.focus({preventScroll:true});
          holder?.scrollIntoView({block:'nearest'});
        }
        if (result.kind === 'next') {
          const show = el('button', {type: 'button', class: 'btn-secondary', text: 'Bekijk markering'});
          show.addEventListener('click', () => { setOpen(false); editor.showMark(); });
          output.append(show);
        }
        if (answer.messages?.length) output.append(el('ul', {class: 'care-list'},
          ...answer.messages.map(text => el('li', {text}))));
        if (result.kind === 'reason' || result.kind === 'recommendation') {
          const source = permit.source;
          const missing = result.kind === 'reason' && !answer.messages.length;
          if (!source || source.commit !== commit || source.version !== version || missing) {
            output.append(el('p', {text:'Reden onbekend. Er is geen passende bevinding of geverifieerde bron voor deze versie.'}));
          } else {
            output.append(...source.lines.map(text => el('p', {text})), el('p', {class:'care-muted', text:'Metis '+version}));
          }
          if (result.kind === 'reason' && !missing) {
            const field = el('a', {href:'#annotation-controls', text:'Bekijk de kaartvelden'});
            field.addEventListener('click', event => {
              event.preventDefault();
              const controls = document.getElementById('annotation-controls');
              if (!controls?.checkVisibility()) return;
              setOpen(false, false);
              controls.focus({preventScroll:true});
              controls.scrollIntoView({block:'start', behavior:'instant'});
            });
            output.append(field);
          }
        }
      } catch (error) {
        if (spoken && error instanceof TypeError && !signal.aborted) speech.stop('De verbinding is verbroken.');
        if (source && active === controller) editor.forget();
        if (!signal.aborted || signal.reason === 'timeout') output.textContent = error.message === '409' ?
          editor.explain({kind: 'stale'}).text : 'De kaart is niet beschikbaar. Open de werkplek opnieuw.';
      } finally {
        clearTimeout(timeout);
        if (voiceRequest === controller) voiceRequest = null;
        if (active?.signal === signal) {
          active = null;
          submit.disabled = false;
        }
      }
    }
    return section('Vraag over de kaart', el('label', {for: input.id, class: 'sr-only', text: 'Opdracht voor Nox'}),
      form, speech.box, el('p', {id: 'nox-examples', class: 'care-muted', text: editor.tree ?
        'Vraag “Waarom ontbreekt de pijl?”' : 'Klik in één alinea en typ “Markeer de tweede zin”.'}), output,
      ...(editor.tree ? [] : [el('details', {}, el('summary', {text:'Meer opdrachten'}),
        el('p', {text:'Wijs tekst aan en typ “Uitspraak” of “Voorwaarde”. Controleer de passage en kies Toepassen of Annuleren.'}),
        el('p', {text:'Vraag “Zoek doelgroep op de kaart” of “Zoek doelgroep van de richtlijn”. Beoordeel een kaartvoorstel met “Neem de eerste over” of “Wijs de eerste af”.'}),
        el('p', {text:'Zoek op letterlijke woorden met ‘Markeer de zin met “jeuk”’. Kies bij meerdere treffers één passage.'}),
        el('p', {text:'Pas de markering aan met “Neem de vorige zin mee” of “Alleen de tweede zin”.'}),
        el('p', {text:'Of vraag “Waarom kan ik niet opslaan?”, “Waarom is dit een aanbeveling?” of “Selecteer het volgende kennisobject”.'}))]));
  }
  // This adapter receives only a local mount point and a way out. No editor or document.
  function practiceLesson(host, leave) {
    const examples = [
      {kind:'Aanbeveling', question:'Wat wordt aanbevolen of afgeraden?',
        lines:['Controleer de huid.', 'Noteer de uitkomst.', 'Doe dit bij roodheid.'],
        field:'Voorwaarde', finding:'Voor wie geldt dit advies?'},
      {kind:'Begripsomschrijving', question:'Wat wordt onder een begrip verstaan?',
        lines:['Oedeem is een ophoping van vocht.', 'Lokaal oedeem is zwelling op één plek.', 'Hier gaat het om oedeem aan het been.'],
        field:'Afbakening', finding:'Is de volledige omschrijving aangewezen?'},
      {kind:'Kennisbevinding', question:'Wat is bekend over een verschijnsel, verband of effect?',
        lines:['De pijn nam af.', 'De slaapduur bleef gelijk.', 'De bewijskracht is laag.'],
        field:'Bewijskracht', finding:'Welke bron ondersteunt de bevinding?'}
    ];
    const kind = el('select', {'aria-label':'Type oefenkaart'}, ...examples.map(item=>el('option',{text:item.kind})));
    const question = el('h3');
    const source = el('p', {class:'practice-source',tabindex:'0','aria-label':'Oefenbron'});
    const card = el('div', {class:'practice-card'});
    const message = el('p', {role:'status'});
    const choices = el('div', {class:'practice-actions'});
    const progress = el('span', {class:'care-muted'});
    const input = el('input', {type:'text', 'aria-label':'Oefenopdracht', maxlength:120,
      autocomplete:'off', placeholder:'Typ een oefenopdracht'});
    const form = el('form', {class:'practice-actions'}, input, el('button',{class:'btn-secondary',type:'submit',text:'Vraag'}));
    let timer, step, example, object, selected, selectedAt, statement, linked, proposal, matches;
    const play = action('Afspelen', () => {
      if (timer) { pause(); return; }
      if (!step || step===4) reset();
      timer = setInterval(advance, 3500);
      play.textContent = 'Pauze';
      advance();
    });
    function pause() {
      clearInterval(timer);
      timer = null;
      play.textContent = 'Afspelen';
    }
    function reset() {
      pause();
      example = examples[kind.selectedIndex];
      step = 0;
      object = -1;
      selectedAt = null;
      selected = statement = linked = proposal = '';
      matches = false;
      input.value = '';
      question.textContent = example.question;
      paint('Speel het voorbeeld af of wijs zelf tekst aan.');
    }
    function advance() {
      if (step===4) return;
      step++;
      if (step===1) selected = example.lines[0];
      if (step===2) { statement = selected; selected = ''; }
      if (step===3) proposal = example.lines[2];
      if (step===4) { linked = proposal; proposal = ''; pause(); }
      paint(['','Ik markeer de eerste zin.', 'De zin krijgt het label Uitspraak.',
        'Op verzoek zoekt de veldzoeker een voorstel. Controleer het voordat je het overneemt.',
        'Het voorbeeld neemt het voorstel over. Bekijk het open punt.'][step]);
    }
    function paint(note) {
      progress.textContent = step ? 'Stap '+step+' van 4' : 'Zelf oefenen';
      const text = example.lines.join(' ');
      const index = selectedAt ?? text.indexOf(selected);
      if (selected && index>=0) source.replaceChildren(text.slice(0,index),el('mark',{text:selected}),text.slice(index+selected.length));
      else source.textContent = text;
      card.replaceChildren(el('strong',{text:object<0?'Oefenkaart':'Bestaand kennisobject '+(object+1)+' van 2'}),
        el('p',{text:'Uitspraak · '+(statement || 'Nog open')}),
        el('p',{text:example.field+' · '+(linked || 'Nog open')}));
      if (proposal) card.append(el('p',{text:'Voorstel · '+proposal}));
      if (statement) card.append(el('p',{text:'Open punt · '+example.finding}));
      message.textContent = note;
      choices.replaceChildren();
      const offer = (label,cmd=label) => choices.append(action(label,()=>run(cmd)));
      if (matches) {
        for (const i of [0,1]) offer('Kies '+(i+1)+' · '+example.lines[i],'Kies '+(i+1));
      } else if (selected) {
        if (selected===example.lines[1]) offer('Neem de vorige zin mee');
        if (selected===example.lines.slice(0,2).join(' ')) offer('Alleen de tweede zin');
        offer('Overnemen als uitspraak');
      } else if (proposal) offer('Voorstel overnemen');
      else if (statement && !linked) offer('Zoek '+example.field.toLowerCase());
      if (selected || matches || proposal) offer('Annuleren');
    }
    function run(raw) {
      pause();
      step = 0;
      const cmd = raw.toLowerCase().trim().replace(/[.?!]$/,'').replace(/\s+/g,' ');
      const [first,second,extra] = example.lines;
      if (cmd==='volgend kennisobject' || cmd==='selecteer het volgende kennisobject') {
        if (object===1) return paint('Dit is het laatste bestaande oefenobject.');
        statement = example.lines[++object];
        selected = linked = proposal = '';
        matches = false;
        return paint('Je bekijkt een bestaand oefenobject. Er is geen nieuwe uitspraak gezocht.');
      }
      if (['zoek een mogelijke uitspraak in deze alinea','zoek een mogelijke uitspraak','markeer een mogelijke uitspraak'].includes(cmd)) {
        matches = true;
        selected = proposal = '';
        return paint('Twee mogelijke uitspraken. Kies welke zin je wilt markeren.');
      }
      if (cmd==='annuleren' || cmd==='annuleer' || cmd==='laat vervallen') {
        matches = false;
        selected = proposal = '';
        return paint('Geannuleerd. De oefenkaart blijft gelijk.');
      }
      if (matches && ['kies 1','kies 2'].includes(cmd)) {
        matches = false;
        selected = cmd==='kies 1' ? first : second;
      } else if (cmd==='neem de vorige zin mee' && selected===second) selected = first+' '+second;
      else if (cmd==='alleen de tweede zin' && selected===first+' '+second) selected = second;
      else if (selected && ['uitspraak','overnemen als uitspraak'].includes(cmd)) {
        object = -1;
        statement = selected;
        selected = linked = proposal = '';
        return paint('Uitspraak overgenomen op je oefenkaart.');
      } else if (statement && !linked && !matches && !selected && cmd==='zoek '+example.field.toLowerCase()) {
        proposal = extra;
        return paint('Controleer het voorstel. Jij beslist of het erbij hoort.');
      } else if (proposal && cmd==='voorstel overnemen') {
        linked = proposal;
        proposal = '';
        return paint('Voorstel overgenomen. Controleer het open punt.');
      } else return paint('Dat kan hier niet. Kies een oefenopdracht of wijs tekst aan.');
      selectedAt = null;
      paint('Controleer de markering en neem de tekst zelf over.');
    }
    function pick() {
      const selection = getSelection();
      if (!selection.rangeCount || selection.isCollapsed ||
          !source.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
      const quote = selection.toString().trim();
      if (!quote) return;
      pause();
      step = 0;
      const range = selection.getRangeAt(0);
      const prefix = range.cloneRange();
      prefix.selectNodeContents(source);
      prefix.setEnd(range.startContainer,range.startOffset);
      selectedAt = prefix.toString().length + range.toString().indexOf(quote);
      selected = quote;
      matches = false;
      proposal = '';
      paint('Je hebt zelf tekst aangewezen. Controleer de markering.');
    }
    source.addEventListener('pointerup',pick);
    source.addEventListener('keyup',pick);
    input.addEventListener('input',pause);
    form.addEventListener('submit',event=>{
      event.preventDefault();
      run(input.value);
      input.value = '';
    });
    kind.addEventListener('change',reset);
    host.append(kind,question,el('div',{class:'practice-actions'},play,
      action('Stap vooruit',()=>{pause(); if (!step) reset(); advance();}),action('Opnieuw',reset),progress),
      source,card,message,choices,
      el('div',{class:'practice-actions'},action('Volgend kennisobject',()=>run('Volgend kennisobject')),
        action('Zoek een mogelijke uitspraak in deze alinea',()=>run('Zoek een mogelijke uitspraak in deze alinea'))),
      form,action('Stop met oefenen',leave));
    reset();
    kind.focus({preventScroll:true});
    return pause;
  }

  let stopPractice;
  function startPractice(event) {
    if (stopPractice) return;
    const trigger = event.currentTarget;
    const title = panel.querySelector('#care-title');
    const original = title.textContent;
    const top = panel.scrollTop;
    const {anchorNode,anchorOffset,focusNode,focusOffset} = getSelection();
    const valid = (node,offset) => node?.isConnected && offset<=(node.length ?? node.childNodes.length);
    const host = el('section',{id:'nox-practice',class:'care-panel-body care-section'});
    cancelCommand?.();
    body.hidden = true;
    title.textContent = 'Oefening • niets wordt opgeslagen';
    panel.append(host);
    panel.scrollTop = 0;
    const pause = practiceLesson(host,()=>stopPractice());
    const outside = event => {
      if (!root.contains(event.target)) stopPractice?.(false);
    };
    document.addEventListener('pointerdown',outside,true);
    document.addEventListener('focusin',outside,true);
    document.addEventListener('visibilitychange',pause);
    stopPractice = (restoreFocus=true) => {
      pause();
      document.removeEventListener('pointerdown',outside,true);
      document.removeEventListener('focusin',outside,true);
      document.removeEventListener('visibilitychange',pause);
      host.remove();
      body.hidden = false;
      title.textContent = original;
      if (restoreFocus) trigger.focus({preventScroll:true});
      panel.scrollTop = top;
      stopPractice = null;
      if (valid(anchorNode,anchorOffset) && valid(focusNode,focusOffset) && !root.contains(anchorNode))
        getSelection().setBaseAndExtent(anchorNode,anchorOffset,focusNode,focusOffset);
    };
  }

  function attachCommands() {
    if (embedded || panel.hidden || body.querySelector('#nox-command')) return;
    root.dispatchEvent(new CustomEvent('nox:editor', {detail: editor => {
      body.firstElementChild.append(action('Live oefenen',startPractice));
      body.firstElementChild.after(commandSection(editor));
    }}));
  }
  root.addEventListener('nox:available', attachCommands);
  root.addEventListener('nox:source-change', () => clearSource?.());
  for (const type of ['nox:reset', 'nox:card-change']) root.addEventListener(type, () => cancelCommand?.());
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancelCommand?.(); });
  window.addEventListener('pagehide', () => { stopPractice?.(); cancelCommand?.(); });

  const render = () => {
    const params = new URLSearchParams(location.search);
    const documentId = params.get('document') || '';
    const error = pageError();
    const parts = [
      movementControls(),
      problemSection(),
      section('Op deze pagina', el('p', {text: HELP[room] || HELP.page})),
      documentId ? viewCheckSection(documentId, params.get('attempt') || '') : null,
      deploySection(),
      documentsSection(),
      disclosure('Melding opstellen', reportSection(error))
    ];
    body.replaceChildren(...parts.filter(Boolean));
    attachCommands();
  };

  const setOpen = (open, focus = true) => {
    cancelCommand?.();
    stopPractice?.();
    panel.hidden = !open;
    balloon.hidden = open || mode === 'home';
    if (open) reserveSpace(null);
    toggle.setAttribute('aria-expanded', String(open));
    root.dataset.open = open ? '1' : '';
    if (!open) place();
    // Only a person opening the panel earns the reveal; a restored panel on page load does not.
    root.dataset.reveal = open && focus ? '1' : '';
    storage((s) => (open ? s.setItem(OPEN_KEY, '1') : s.removeItem(OPEN_KEY)));
    if (open) {
      render();
      if (focus) root.querySelector('[data-care-close]').focus();
    } else if (focus) {
      toggle.focus();
    }
  };

  refreshMood();
  if (embedded) {
    // Keep the error counter for the parent, without a second interactive shell.
    root.replaceChildren();
    return;
  }
  // Only the companion moves. Selection, annotation and storage stay with the editor.
  let mode = 'home';
  let pinned = null;
  let drag = null;
  let selecting = false;
  let settleTimer;
  let clickTimer;
  const action = (label, run) => {
    const button = el('button', {type: 'button', class: 'quiet', text: label});
    button.addEventListener('click', run);
    return button;
  };
  const status = el('strong', {role: 'status'});
  const pin = action('Zet vast', () => changeMode(mode === 'fixed' ? 'follow' : 'fixed'));
  const back = action('Terug naar onder', () => changeMode('home'));
  const dismiss = action('×', () => {
    balloon.hidden = true;
    toggle.focus({preventScroll: true});
  });
  dismiss.setAttribute('aria-label', 'Sluit tekstballon');
  const balloon = el('div', {class: 'care-balloon', hidden: ''},
    el('div', {class: 'care-balloon-head'}, status, action('Hulp', () => setOpen(true)), dismiss), pin, back);
  root.insertBefore(balloon, toggle);
  toggle.draggable = false;
  toggle.querySelector('img').draggable = false;

  function movementControls() {
    const controls = el('div', {class: 'care-actions'});
    const add = (label, next) => controls.append(action(label, () => {
      setOpen(false);
      changeMode(next);
    }));
    if (mode !== 'follow') add('Volg mij', 'follow');
    if (mode === 'follow') add('Zet vast', 'fixed');
    if (mode !== 'home') add('Terug naar onder', 'home');
    return controls;
  }

  const visible = node => node.getClientRects().length && getComputedStyle(node).visibility !== 'hidden';
  const blocked = () => [...document.querySelectorAll(
    'dialog[open], [role="dialog"], [role="menu"], [aria-haspopup][aria-expanded="true"], ' +
    '.console-menu-toggle[aria-expanded="true"], #annotation-selection-menu'
  )].some(node => !root.contains(node) && visible(node));

  function targetRect() {
    const selection = getSelection();
    if (selection.rangeCount && !selection.isCollapsed && !root.contains(selection.anchorNode)) {
      const rect = selection.getRangeAt(0).getBoundingClientRect();
      if (rect.height) return rect;
    }
    const field = document.activeElement;
    if (field?.closest('main') && field !== document.querySelector('main')) return field.getBoundingClientRect();
    return null;
  }

  // A fixed companion is outside the scrolling flow. When both margins
  // are full, move the scrollbar to the shell above it and keep the reader's
  // position when switching between the two scrolling elements.
  const shell = root.closest('.shell');
  function reserveSpace(limit) {
    if (!shell) return;
    if (limit !== null) {
      const wasReserved = shell.classList.contains('care-reserved');
      const offset = window.scrollY;
      shell.style.setProperty('--care-limit', limit + 'px');
      shell.classList.add('care-reserved');
      if (!wasReserved) shell.scrollTop = offset;
    } else if (shell.classList.contains('care-reserved')) {
      const offset = shell.scrollTop;
      shell.classList.remove('care-reserved');
      shell.style.removeProperty('--care-limit');
      window.scrollTo({top: offset, behavior: 'instant'});
    }
  }

  // Test the footprint of the whole group, including the two adjacent lines.
  function place(point = null) {
    if (mode === 'home' || !panel.hidden) return;
    const viewport = window.visualViewport;
    const left = (viewport?.offsetLeft || 0) + 8;
    const top = (viewport?.offsetTop || 0) + 8;
    const width = viewport?.width || document.documentElement.clientWidth;
    const height = viewport?.height || innerHeight;
    root.style.setProperty('--care-view', width + 'px');
    const box = root.getBoundingClientRect();
    const right = Math.max(left, left + width - box.width - 16);
    const bottom = Math.max(top, top + height - box.height - 16);
    const target = targetRect();
    const obstacles = [];
    const headings = [];
    if (target) obstacles.push({...target.toJSON(), top: target.top - 44, bottom: target.bottom + 44});
    for (const node of document.querySelectorAll(
      'button, a[href], h1, h2, h3, label, input, select, textarea, [contenteditable=true], [role=button], ' +
      '[data-session-warning], [role=alert], [data-source-block], #tree-passage, #tree-units legend'
    )) {
      if (root.contains(node) || !visible(node)) continue;
      let rect = node.getBoundingClientRect();
      if (node.matches('h1,h2,h3,label')) {
        const range = document.createRange();
        range.selectNodeContents(node);
        headings.push(range.getBoundingClientRect());
        continue;
      }
      if (rect.bottom > top && rect.top < top + height) obstacles.push(rect);
    }
    const safe = (x, y) => !obstacles.some(r => x < r.right + 4 && x + box.width > r.left - 4 &&
      y < r.bottom + 4 && y + box.height > r.top - 4);
    const anchor = point || pinned;
    const x = anchor ? Math.min(right, Math.max(left, anchor.x)) : right;
    const y = anchor ? anchor.y : target ? (target.top + target.bottom - box.height) / 2 : bottom;
    const start = Math.min(bottom, Math.max(top, y));
    const findSpace = () => {
      for (let delta = 0; delta <= height; delta += 8) {
        for (const candidate of [start + delta, start - delta]) {
          if (candidate < top || candidate > bottom) continue;
          for (const side of [x, right, left]) {
            if (safe(side, candidate)) return {x: side, y: candidate};
          }
        }
      }
    };
    const required = obstacles.length;
    obstacles.push(...headings);
    let position = findSpace();
    if (!position) {
      obstacles.length = required;
      position = findSpace();
    }
    reserveSpace(position ? null : bottom - 8);
    root.style.left = (position?.x ?? right) + 'px';
    root.style.top = (position?.y ?? bottom) + 'px';
  }

  function changeMode(next) {
    clearTimeout(settleTimer);
    const rect = root.getBoundingClientRect();
    pinned = next === 'fixed' ? {x: rect.left, y: rect.top} : null;
    mode = next;
    root.dataset.position = mode;
    balloon.hidden = mode === 'home' || !panel.hidden;
    status.textContent = mode === 'fixed' ? 'Nox staat vast' : 'Nox volgt je';
    pin.textContent = mode === 'fixed' ? 'Volg mij' : 'Zet vast';
    if (mode === 'home') {
      reserveSpace(null);
      root.style.removeProperty('left');
      root.style.removeProperty('top');
      root.style.removeProperty('--care-view');
      root.dispatchEvent(new CustomEvent('nox:reset'));
    } else place();
    if (!panel.hidden) {
      const controls = movementControls();
      if (body.querySelector('#nox-command')) controls.append(action('Live oefenen',startPractice));
      body.firstElementChild.replaceWith(controls);
    }
  }

  function schedule() {
    if (mode !== 'follow') return;
    clearTimeout(settleTimer);
    settleTimer = setTimeout(() => {
      if (!clickTimer && !drag && !selecting && !blocked() && !balloon.contains(document.activeElement)) place();
    }, 350);
  }
  document.addEventListener('selectionchange', schedule);
  document.addEventListener('focusin', schedule);
  document.addEventListener('input', schedule);
  document.addEventListener('scroll', schedule, true);
  document.addEventListener('pointerdown', event => {
    selecting = !root.contains(event.target);
  }, true);
  for (const type of ['pointerup', 'pointercancel']) {
    document.addEventListener(type, () => {
      if (selecting) schedule();
      selecting = false;
    }, true);
  }
  const resize = () => place();
  window.addEventListener('resize', resize);
  window.visualViewport?.addEventListener('resize', resize);
  window.visualViewport?.addEventListener('scroll', resize);
  const warning = document.querySelector('[data-session-warning]');
  if (warning) new MutationObserver(resize).observe(warning, {attributes: true, attributeFilter: ['hidden']});

  // Keep the editor's range and focus on pointer gestures. Keyboard activation
  // is unambiguous and never has to wait for the double-click interval.
  toggle.addEventListener('mousedown', event => event.preventDefault());
  toggle.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0 || mode === 'home' || !panel.hidden) return;
    const rect = root.getBoundingClientRect();
    drag = {id: event.pointerId, x: event.clientX, y: event.clientY, rect, moved: false};
    toggle.setPointerCapture(event.pointerId);
  });
  toggle.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 6) return;
    drag.moved = true;
    clearTimeout(clickTimer);
    clickTimer = null;
    place({x: drag.rect.left + dx, y: drag.rect.top + dy});
  });
  let dragged = false;
  toggle.addEventListener('pointerup', event => {
    if (drag?.id !== event.pointerId) return;
    dragged = drag.moved;
    drag = null;
    if (dragged) changeMode('fixed');
  });
  toggle.addEventListener('pointercancel', () => { drag = null; place(); });
  toggle.addEventListener('keydown', event => {
    const step = {ArrowUp: [0,-16], ArrowDown: [0,16], ArrowLeft: [-16,0], ArrowRight: [16,0]}[event.key];
    if (!step || mode === 'home' || !panel.hidden) return;
    event.preventDefault();
    const rect = root.getBoundingClientRect();
    place({x: rect.left + step[0], y: rect.top + step[1]});
    changeMode('fixed');
  });
  toggle.addEventListener('click', event => {
    if (dragged && event.detail) { dragged = false; return; }
    if (!event.detail) {
      clearTimeout(clickTimer);
      clickTimer = null;
      setOpen(panel.hidden);
    } else if (clickTimer) {
      clearTimeout(clickTimer);
      clickTimer = null;
      changeMode(mode === 'home' ? 'follow' : 'home');
    } else {
      clickTimer = setTimeout(() => {
        clickTimer = null;
        setOpen(panel.hidden);
      }, 550);
    }
  });

  root.querySelector('[data-care-close]').addEventListener('click', () => setOpen(false));
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    if (!panel.hidden) setOpen(false);
    else if (!balloon.hidden && !blocked()) {
      balloon.hidden = true;
      if (balloon.contains(document.activeElement)) toggle.focus({preventScroll: true});
    }
  });
  if (storage((s) => s.getItem(OPEN_KEY)) === '1') setOpen(true, false);
})();
