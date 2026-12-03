"""One authorized measurement backs summary, drill-down, table and JSON download."""
from html import escape
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse

from src.settings.quality_metrics_app_v1 import QualityViewError, current_quality_scope, validate_filters
from src.settings.quality_workprocess_v1 import LABELS, VERSION, Workprocess

HEADERS = {'Cache-Control': 'no-store'}


def _url(path, params):
    return escape(path + '?' + urlencode(params), quote=True)


def _filters_form(filters):
    fields = ''.join(f'<label>{label} <input type="{kind}" name="{name}" value="{escape(filters.get(name, ""))}"></label> '
                     for name, label, kind in (('from','Vanaf','date'),('to','Tot en met','date'),
                                               ('kind','Inhoudstype','text'),('ingest','Ingesttype','text')))
    return ('<form action="/inzicht" method="get" aria-label="Bronnen selecteren">'
            '<input type="hidden" name="tab" value="kwaliteit"><input type="hidden" name="view" value="table">'
            + fields + '<button type="submit" class="btn-primary">Verversen</button></form>')


def _rows(report, metric, sid):
    docs = {d['snapshot_id']: d for d in report['documents']}
    members = report['members'][metric]
    if (docs[sid]['counts'] if sid else report['counts'])[metric] is None:
        return '<p>De gegevens voor dit aantal zijn niet volledig beschikbaar.</p>'
    visible = [r for r in members if not sid or r['snapshot_id'] == sid]
    if not visible:
        return '<p>Geen resultaten in deze selectie.</p>'
    items = []
    for row in visible:
        doc = docs[row['snapshot_id']]
        params = {'document': row['snapshot_id'], 'annotation': row['annotation_id']}
        label = f'Uitspraak {row["position"]}'
        if row.get('label'):
            label += ' · ' + row['label']
        link = _url('/annotations', params)
        parts = [escape(label), escape(doc['title'])]
        if row.get('object_version'):
            parts.append('KO ' + escape(row['object_id']) + ' · versie ' + escape(row['object_version']))
            parts.append('Gebouwd uit uitspraakrevisie ' + str(row['built_revision']))
            if row['update_pending']:
                parts.append('Aanpassing nog te bouwen')
        else:
            parts.append('Uitspraakrevisie ' + str(row['revision']))
        if 'release_id' in row:
            parts.append('Publicatie ' + escape(row['release_id']))
        parts.append(f'<a href="{link}">Open actuele annotatie</a>')
        items.append('<li>' + ' · '.join(parts) + '</li>')
    return '<ol>' + ''.join(items) + '</ol>'


def _table(report, metric, sid):
    frozen = {'tab':'kwaliteit','view':'table','measurement':report['id']}
    def link(key, value, document=None):
        if value is None:
            return 'Onbekend'
        params = {**frozen, 'metric': key}
        if document:
            params['document'] = document
        return f'<a href="{_url("/inzicht", params)}#meetlijst">{value}</a>'
    fields = ''.join(f'<th scope="col">{label}</th>' for label in LABELS.values())
    def numbers(counts, document=None):
        return ''.join(f'<td>{link(key, counts[key], document)}</td>' for key in LABELS)
    rows = ''.join('<tr><th scope="row">' + escape(d['title']) + ' · ' + escape(d['version'])
                   + '</th>' + numbers(d['counts'], d['snapshot_id']) + '</tr>' for d in report['documents'])
    summary = ('<div style="overflow-x:auto"><table><caption>Uitspraken en kennisobjecten per bronversie</caption>'
               '<thead><tr><th scope="col">Bronversie</th>' + fields + '</tr></thead><tbody>'
               '<tr><th scope="row">Totaal</th>' + numbers(report['counts']) + '</tr>' + rows + '</tbody></table></div>')
    if metric:
        if metric not in LABELS or (sid and not any(d['snapshot_id'] == sid for d in report['documents'])):
            raise QualityViewError(404, 'Deze selectie is niet beschikbaar.')
        summary += f'<h2 id="meetlijst" tabindex="-1">{LABELS[metric]}</h2>' + _rows(report, metric, sid)
    return summary


def install_workprocess_routes(app, state, require, page, nav, tabs):
    work = Workprocess(state)
    app.state.workprocess = work

    def observation(request, account, detail, document=None):
        measurement = request.query_params.get('measurement')
        if measurement:
            return work.saved(account['account_id'], measurement, detail=detail, document=document)
        return work.measure(account['account_id'], validate_filters(request.query_params), detail=detail, document=document)

    def api(request: Request):
        account = require(request)
        try:
            download = request.query_params.get('download') == '1'
            report = observation(request, account, 'all' if download else 'summary')
            if download:
                return JSONResponse(report, headers={**HEADERS, 'Content-Disposition':
                                    'attachment; filename="metis-werkproces.json"'})
            return JSONResponse(report, headers=HEADERS)
        except QualityViewError as exc:
            return JSONResponse({'error':exc.reason}, status_code=exc.status, headers=HEADERS)

    app.state.insight_workprocess_api = api

    def table(request: Request):
        account = require(request)
        body = nav(account, 'settings') + '<section class="room">' + tabs('kwaliteit') + '<h1>Kwaliteit &amp; werkproces</h1>'
        try:
            metric = request.query_params.get('metric')
            document = request.query_params.get('document') or None
            if metric and metric not in LABELS:
                raise QualityViewError(404, 'Deze selectie is niet beschikbaar.')
            report = observation(request, account, metric or 'summary', document)
            graph = _url('/inzicht', {'tab':'kwaliteit','measurement':report['id']})
            export = _url('/inzicht/api/quality', {'measurement':report['id'],'download':'1'})
            body += (f'<nav aria-label="Kwaliteitsweergave"><a href="{graph}">Overzicht</a> · '
                     '<strong aria-current="page">Tabel</strong></nav>' + _filters_form(report['filters']) +
                     '<p>Berekend op <time datetime="' + escape(report['as_of']) + '">' + escape(report['as_of'])
                     + '</time> · ' + str(len(report['documents'])) + ' bronversie(s)</p>')
            body += _table(report, metric, document)
            body += f'<p><a download href="{export}">Download deze meting als JSON</a></p>'
            review = _url('/inzicht', {**report['filters'],'tab':'kwaliteit','view':'table','analysis':'review'})
            body += f'<p><a href="{review}">Kwaliteitsmetingen over Review openen</a></p><h2>Rapporthistorie</h2>'
            if request.query_params.get('history') == '1':
                scope = current_quality_scope(state, account)
                if not {d['snapshot_id'] for d in report['documents']} <= scope:
                    raise QualityViewError(404, 'Deze meting is niet beschikbaar voor jou.')
                history = work.store.history_headers(owner=account['account_id'], allowed_scope=scope, limit=20)
                body += '<ul>'
                for old in history:
                    header = old['report']
                    field = 'measurement' if header['definition_version'] == VERSION else 'report'
                    url = _url('/inzicht', {'tab':'kwaliteit','view':'table',field:old['calculation_id']})
                    body += f'<li><a href="{url}">{escape(header["as_of"])}</a> · {escape(header["definition_version"])}</li>'
                body += '</ul>'
            else:
                history_url = _url('/inzicht', {'tab':'kwaliteit','view':'table','measurement':report['id'],'history':'1'})
                body += f'<a href="{history_url}">Bewaarde metingen bekijken</a>'
        except QualityViewError as exc:
            return HTMLResponse(page(nav(account, 'settings') + '<h1>Kwaliteit &amp; werkproces</h1><p>' + escape(exc.reason)
                                     + '</p><a href="/inzicht?tab=kwaliteit">Terug naar het overzicht</a>'),
                                status_code=exc.status, headers=HEADERS)
        return HTMLResponse(page(body + '</section>', title='Werkproces — Inzicht — Metis'), headers=HEADERS)

    return table
