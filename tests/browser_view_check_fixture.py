"""Real PG production app, synthetic source/model and private evidence transport."""
import os
import json
from hashlib import sha256

from psycopg import sql
from psycopg.rows import tuple_row

from fastapi import Request
from fastapi.responses import JSONResponse

from tests.browser_postgres_support import browser_application
from tests.production_support import restart_production
from tests.test_availability_repair import accounts, bind, provider
from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.test_view_check_postgres import configure
from tests.test_source_context_review_v1 import _system

app = browser_application('view-check-browser', processing_binder=lambda state: None,
                          immutable_source_store=ImmutableBlobFixture())
console = app.state.operations_kernel
author, reviewer = accounts(console)

bind(console, provider)
receipt = console.ingest(actor_id=author, filename='fixture.html', content_type='text/html',
    data=b'<html><body><p>Gebruik geen zalf.</p></body></html>', ingest_kind='new',
    title='Single passage', version='1', date='2026-10-21', live_url='',
    class_='richtlijn', family='fixture', named_reviewers=[reviewer])
# Keep the second provider isolated while sharing the committed test database.
_, _, source_reviewer, _, _, command = _system(console.runtime / 'mixed-source', console=restart_production(console))
configure(app, console, None, console.runtime / 'private-test-evidence',
          origin=os.environ['METIS_BROWSER_BASE'], module=os.environ['METIS_PLAYWRIGHT_MODULE'],
          browser=os.environ['METIS_BROWSER_EXECUTABLE'])


@app.get('/browser-manifest')
def manifest():
    with app.state.view_checks.store.connect() as con, con.cursor(row_factory=tuple_row) as cursor:
        count, = cursor.execute(
            "SELECT count(*) FROM workflow.documents WHERE snapshot_id IN (%s, %s) "
            "AND document_storage_version=1 AND processing_storage_version=1",
            (receipt['snapshot_id'], command['snapshot_id'])).fetchone()
    return JSONResponse({'document': receipt['snapshot_id'], 'source_document': command['snapshot_id'],
                         'compact_documents': count,
                         'source_reviewer': source_reviewer['username']})


@app.get('/browser-domain-state')
def domain_state():
    # Compare native authority rows, including source/review/publication state.
    # Browser login may create sessions; only the operational job may change.
    rows = {}
    with app.state.view_checks.store.connect() as con, con.cursor(row_factory=tuple_row) as cursor:
        tables = cursor.execute("SELECT schemaname, tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2").fetchall()
        for schema, table in tables:
            if schema == 'workflow' and table in {'sessions', 'entra_sessions', 'view_checks'}:
                continue
            rows[schema+'.'+table] = cursor.execute(sql.SQL('SELECT to_jsonb(t)::text FROM {}.{} t ORDER BY 1').format(
                sql.Identifier(schema), sql.Identifier(table))).fetchall()
    return JSONResponse({'sha256': sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()})

# Mutating preparation is confined to this disposable fixture process.
view_fault = {'mode': ''}


@app.post('/browser-view-fault')
async def set_view_fault(request: Request):
    view_fault['mode'] = (await request.json()).get('mode', '')
    return JSONResponse({'mode': view_fault['mode']})


@app.middleware('http')
async def alter_rendered_inventory(request: Request, call_next):
    response = await call_next(request)
    if (view_fault['mode'] in {'text', 'hidden'} and request.url.path == '/review'
            and request.query_params.get('task') == 'inventory'):
        from fastapi.responses import HTMLResponse
        body = b''.join([chunk async for chunk in response.body_iterator]).decode()
        body = (body.replace('Gebruik geen zalf.', 'Gebruik zalf.') if view_fault['mode'] == 'text' else
                body.replace('</head>', '<style>.review-row-title { display:none; }</style></head>'))
        return HTMLResponse(body, status_code=response.status_code,
                            headers={k: v for k, v in response.headers.items() if k.lower() != 'content-length'})
    return response
