"""Mijn werk dashboard and its authenticated refresh endpoint."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from src.console_accounts_ui_v1 import render_login
from src.console_entra_v1 import EntraIdentity
from src.console_error import ConsoleError
from src.console_presentation_v1 import COOKIE, _esc, _nav, _page
from src.operations_console_v1 import OperationsConsole
from src.request_diagnostics_v1 import note_handled_error
from src.publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError
from src.publication.publish_readiness_ui_v1 import dashboard_publication_actions
from src.review.review_workboard_v1 import dashboard_review
from src.vorming.human_annotation_recovery_v1 import dashboard_actions as build_recovery_actions
from src.vorming.source_selection_v1 import dashboard_formation_actions
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError


_MY_WORK_UNAVAILABLE = "Tijdelijk niet beschikbaar"


def _home_metric(label, href, key, value, *, hidden=False):
    visibility = ' hidden' if hidden else ''
    return f"""
    <a class="my-work-document-card" href="{href}" data-my-work-metric="{key}"{visibility}>
      <span>{label}</span>
      <span data-my-work-count role="status">{_MY_WORK_UNAVAILABLE if value is None else value}</span>
    </a>
    """


def _home_actions(formation, review, publication, *, unavailable):
    groups = []
    hidden_count = 0
    for key, workplace, actions in (
        ("formation", "Vorming", formation), ("review", "Review", review), ("publication", "Publicatie", publication)
    ):
        failed = key in unavailable
        if not actions and not failed:
            continue
        rows = []
        for index, action in enumerate(actions):
            overflow = ' data-my-work-overflow' if index else ''
            rows.append(
                f'<li class="my-work-action"{overflow}>'
                f'<span><strong>{_esc(action["title"])}</strong> <span class="muted">·&nbsp;{_esc(action["version"])}</span></span>'
                f'<a class="btn-primary" href="{_esc(action["href"])}">{_esc(action["label"])}'
                f'<span class="sr-only"> — {_esc(action["title"])}</span></a></li>'
            )
        count = "" if failed else f' <span class="muted">({len(rows)})</span>'
        notice = (
            '<div class="my-work-action"><span class="muted">Niet geladen</span>'
            f'<form action="/" method="get" data-my-work-retry="{key}">'
            '<button class="btn-secondary" type="submit">Opnieuw proberen</button></form></div>'
            if failed else ""
        )
        tasks = f'<ul class="my-work-action-list" role="list">{"".join(rows)}</ul>' if rows else ""
        groups.append(f'<div class="my-work-workplace"><h3>{workplace}{count}</h3>{notice}{tasks}</div>')
        hidden_count += max(0, len(rows) - 1)
    if not groups:
        return ""
    toggle = (
        '<button class="my-work-toggle" type="button" aria-controls="my-work-groups" aria-expanded="false" '
        f'data-my-work-toggle="{hidden_count}" hidden>Zie meer (nog {hidden_count})</button>'
        if hidden_count else ""
    )
    return '<div id="my-work-groups">' + "".join(groups) + '</div>' + toggle


_MY_WORK_REFRESH = """
<script>
(() => {
  const panel = document.querySelector('.my-work');
  const documents = panel.querySelector('[data-my-work-metric="documents"] [data-my-work-count]');
  const published = panel.querySelector('[data-my-work-metric="published"] [data-my-work-count]');
  const review = panel.querySelector('[data-my-work-metric="review"]');
  const reviewCount = review.querySelector('[data-my-work-count]');
  const actions = panel.querySelector('[data-my-work-actions]');
  const signedOut = panel.querySelector('[data-my-work-signed-out]');
  const freshness = panel.querySelector('[data-my-work-freshness]');
  const updatedTime = freshness.querySelector('time');
  const timeFormat = new Intl.DateTimeFormat('nl-NL', {dateStyle: 'short', timeStyle: 'short'});
  const heading = panel.querySelector('#my-work-title');
  let lastUpdated = new Date();
  let inFlight = false;
  let expired = false;
  let expanded = false;
  let renderedActions = actions.innerHTML;

  const renderDisclosure = () => {
    actions.toggleAttribute('data-my-work-collapsed', !expanded);
    const toggle = actions.querySelector('[data-my-work-toggle]');
    if (!toggle) return;
    toggle.hidden = false;
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.textContent = expanded ? 'Toon minder' : `Zie meer (nog ${toggle.dataset.myWorkToggle})`;
  };
  actions.addEventListener('click', event => {
    if (!event.target.closest('[data-my-work-toggle]')) return;
    expanded = !expanded;
    renderDisclosure();
  });
  renderDisclosure();

  const show = (node, value) => {
    if (node.textContent !== value) node.textContent = value;
  };
  const showCount = (node, value) => {
    if (Number.isSafeInteger(value)) show(node, String(value));
  };
  const updateActions = (html) => {
    if (renderedActions === html) return;
    const focused = actions.contains(document.activeElement) ? document.activeElement : null;
    const href = focused?.getAttribute('href');
    const retry = focused?.closest('[data-my-work-retry]')?.dataset.myWorkRetry;
    renderedActions = html;
    actions.innerHTML = html;
    renderDisclosure();
    if (focused) {
      let replacement;
      if (href) {
        replacement = Array.from(actions.querySelectorAll('a')).find(node =>
          node.getAttribute('href') === href && (expanded || !node.closest('[data-my-work-overflow]')));
      } else if (retry) {
        replacement = actions.querySelector(`[data-my-work-retry="${CSS.escape(retry)}"] button`);
      } else {
        replacement = actions.querySelector('[data-my-work-toggle]');
      }
      (replacement || heading).focus();
    }
  };
  const clear = () => {
    show(documents, '');
    show(published, '');
    show(reviewCount, '');
    updateActions('');
  };
  const markStale = () => {
    if (!freshness.hidden) return;
    updatedTime.dateTime = lastUpdated.toISOString();
    updatedTime.textContent = timeFormat.format(lastUpdated);
    freshness.hidden = false;
  };
  const hideFreshness = () => {
    if (freshness.contains(document.activeElement)) heading.focus();
    freshness.hidden = true;
  };

  const refresh = async () => {
    if (expired || inFlight || document.visibilityState !== 'visible') return;
    inFlight = true;
    try {
      const response = await fetch('/mijn-werk/status', {
        cache: 'no-store',
        credentials: 'same-origin',
        signal: AbortSignal.timeout(10000),
      });
      if (response.status === 401 || response.status === 403) {
        expired = true;
        clear();
        review.hidden = true;
        signedOut.hidden = false;
        hideFreshness();
        return;
      }
      if (!response.ok) {
        markStale();
        return;
      }
      const payload = await response.json();
      if (typeof payload.actions_html !== 'string' || typeof payload.review_visible !== 'boolean'
          || ![payload.documents, payload.published, payload.review].every(value =>
            value === null || Number.isSafeInteger(value))) {
        markStale();
        return;
      }
      showCount(documents, payload.documents);
      showCount(published, payload.published);
      if (payload.review_visible) showCount(reviewCount, payload.review);
      else show(reviewCount, '');
      review.hidden = !payload.review_visible;
      updateActions(payload.actions_html);
      lastUpdated = new Date();
      hideFreshness();
    } catch (_) {
      markStale();
    } finally {
      inFlight = false;
    }
  };

  panel.addEventListener('submit', event => {
    if (!event.target.matches('[data-my-work-retry]')) return;
    event.preventDefault();
    refresh();
  });
  window.setInterval(refresh, 15000);
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) refresh();
  });
})();
</script>
"""


def install_home_routes(
    app: FastAPI, state: OperationsConsole, entra: EntraIdentity | None,
    *, current: Callable[[Request], dict[str, Any] | None],
) -> None:
    def _home_dashboard(account):
        roles = set(account["roles"])
        review_visible = "reviewer" in roles
        review_count = None
        review_actions = []
        formation_actions = []
        publication_actions = []
        published_count = None
        unavailable_workplaces = set()
        # A failing read (also a PostgreSQL store failure) only marks that part
        # unknown; the rest of Mijn werk stays visible.
        if review_visible:
            try:
                review_count, review_actions = dashboard_review(state, account)
            except (ConsoleError, WorkflowDocumentStoreError) as exc:
                note_handled_error(getattr(exc, "code", None) or str(exc))
            if review_count is None:
                unavailable_workplaces.add("review")
        if roles & {"researcher", "reviewer"}:
            try:
                formation_actions = dashboard_formation_actions(state, account)
            except (ConsoleError, WorkflowDocumentStoreError) as exc:
                note_handled_error(getattr(exc, "code", None) or str(exc))
                unavailable_workplaces.add("formation")
        try:
            formation_actions.extend(build_recovery_actions(state, account["account_id"]))
        except (ConsoleError, WorkflowDocumentStoreError) as exc:
            note_handled_error(getattr(exc, "code", None) or str(exc))
            unavailable_workplaces.add("formation")
        try:
            documents = state.list_document_cards()
        except ConsoleError as exc:
            if exc.code != "workflow_document_unavailable":
                raise
            note_handled_error(exc.code)
            documents = None
        try:
            published_count = sum(row["object_count"] for row in state.canonical_publication_store.active_publication_catalog())
        except CanonicalPublicationStoreError as exc:
            note_handled_error(str(exc))
        if "publisher" in roles:
            if documents is None:
                unavailable_workplaces.add("publication")
            else:
                try:
                    publication_actions, unavailable = dashboard_publication_actions(state, account, documents)
                    if unavailable:
                        unavailable_workplaces.add("publication")
                except (ConsoleError, WorkflowDocumentStoreError) as exc:
                    note_handled_error(getattr(exc, "code", None) or str(exc))
                    unavailable_workplaces.add("publication")
        return {
            "documents": None if documents is None else len({row["logical_document_id"] for row in documents}),
            "review": review_count,
            "review_visible": review_visible,
            "published": published_count,
            "actions_html": _home_actions(
                formation_actions, review_actions, publication_actions, unavailable=unavailable_workplaces
            ),
        }

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home(request: Request):
        account = current(request)
        if not account:
            return render_login(entra)
        if entra is not None and getattr(request.state, "view_check_account", None) is None:
            try:
                entra.renew_session(request.cookies.get(COOKIE))
            except ConsoleError as exc:
                if exc.code != "not_authenticated":
                    raise
                return render_login(entra)
        dashboard = _home_dashboard(account)
        body = _page(
            _nav(account, "home") + f"""
            <section class="room my-work" aria-labelledby="my-work-title">
              <div class="my-work-heading">
                <h1 id="my-work-title" tabindex="-1">Mijn werk</h1>
                <div class="my-work-freshness" data-my-work-freshness hidden>
                  <span role="status">Niet bijgewerkt sinds <time></time></span>
                  <form action="/" method="get" data-my-work-retry="dashboard">
                    <button class="btn-secondary" type="submit">Opnieuw proberen</button>
                  </form>
                </div>
              </div>
              <nav class="my-work-metrics" aria-label="Overzichten">
                {_home_metric("Documenten", "/tree", "documents", dashboard["documents"])}
                {_home_metric("Kennisobjecten in review", "/review", "review", dashboard["review"],
                              hidden=not dashboard["review_visible"])}
                {_home_metric("Gepubliceerde kennisobjecten", "/publicaties", "published", dashboard["published"])}
              </nav>
              <section class="my-work-tasks" aria-labelledby="my-work-attention">
                <h2 id="my-work-attention">Vraagt jouw aandacht</h2>
                <div data-my-work-actions>{dashboard["actions_html"]}</div>
                <p class="my-work-empty">Er zijn geen taken die jouw aandacht vragen.</p>
                <p data-my-work-signed-out hidden>Je sessie is verlopen.
                  <a href="/login">Meld opnieuw aan</a>.
                </p>
              </section>
            </section>
            """ + _MY_WORK_REFRESH,
            title="Mijn werk — V&amp;VN Data Services",
            stylesheets=("my-work.css",),
        )
        return HTMLResponse(body, headers={"Cache-Control": "no-store"})

    @app.get("/mijn-werk/status", include_in_schema=False)
    def home_status(request: Request) -> JSONResponse:
        headers = {"Cache-Control": "no-store"}
        try:
            account = current(request)
        except ConsoleError as exc:
            if exc.code != "workflow_identity_unavailable":
                raise
            note_handled_error(exc.code)
            return JSONResponse({"documents": None}, status_code=503, headers=headers)
        if not account:
            return JSONResponse({"error": "not_authenticated"}, status_code=401, headers=headers)
        dashboard = _home_dashboard(account)
        return JSONResponse(dashboard, status_code=503 if dashboard["documents"] is None else 200, headers=headers)
