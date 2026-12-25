"""Authenticated access to source windows, cards and shared guideline passages."""
import asyncio

from fastapi import Query, Request
from fastapi.responses import JSONResponse

from src.console_error import ConsoleError
from src.vorming import annotation_document_context_v1 as context
from src.vorming import human_annotation_v1 as annotations
from src.vorming import annotation_document_search_v1 as search
from src.vorming import annotation_editor_read_v1 as editor_read
from src.vorming import nox_command_routes
from src.vorming.human_annotation_contract_v1 import card_tasks

QUESTION_ROW = """<div id="annotation-question-row">
<fieldset id="annotation-question" aria-describedby="annotation-question-help" disabled>
<legend>Wat wil je vastleggen?</legend>
<label><input name="annotation-type" type="radio" value="recommendation">
<span><strong>Aanbeveling</strong>Wat wordt aanbevolen of afgeraden?</span></label>
<label><input name="annotation-type" type="radio" value="definition">
<span><strong>Begripsomschrijving</strong>Wat wordt onder een begrip verstaan?</span></label>
<label><input name="annotation-type" type="radio" value="factual_finding">
<span><strong>Kennisbevinding</strong>Wat is bekend over een verschijnsel, verband of effect?</span></label>
</fieldset>
<p id="annotation-question-help" aria-live="polite"></p></div>"""
CONTEXT_PANEL = (
    '<details id="annotation-document-context"><summary>Gedeelde richtlijninformatie</summary>'
    '<div class="annotation-step-body"><div id="annotation-document-fields"></div></div></details>'
)


def editor_attributes(history_only, context_panel, view, generation):
    if history_only:
        return ' data-annotation-history-only'
    if context_panel and view == 'annoteren' and generation == 0:
        return ' data-document-step'
    return ''


def guideline_panel(state):
    state['card_tasks'] = {kind: card_tasks(kind) for kind in ('recommendation', 'definition', 'factual_finding')}
    return CONTEXT_PANEL


def install_source_routes(app, console, require, *, source_document_html, confirmed_contents):
    nox_command_routes.install(app, console, require)

    def respond(request, document, read, **options):
        try:
            actor = require(request)
            if actor.get('_view_document') and actor['_view_document'] != document:
                raise ConsoleError('reviewer_not_named_on_snapshot')
            value = read(console, actor_id=actor['account_id'], snapshot_id=document, **options)
            status = 200
        except ConsoleError as exc:
            code = exc.code
            status = (401 if code == 'not_authenticated' else 403 if code in {'researcher_role_required', 'reviewer_not_named_on_snapshot'}
                      else 404 if code in {'annotation_not_found', 'annotation_source_block_missing', 'unknown_snapshot'} else 409)
            value = {'error': code}
        return JSONResponse(value, status_code=status, headers={'Cache-Control': 'private, no-store'})

    @app.get('/annotations/document-context')
    def document_context(request: Request, document: str):
        return respond(request, document, context.read)

    @app.post('/annotations/share')
    @app.post('/annotations/document-context')
    @app.post('/annotations/document-context/confirm')
    @app.post('/annotations/document-context/search')
    async def document_action(request: Request):
        operation = {'/annotations/document-context/confirm': context.confirm,
                     '/annotations/share': annotations.share, '/annotations/document-context': context.save,
                     '/annotations/document-context/search': search.suggest}[request.scope['route'].path]
        headers = {'Cache-Control': 'private, no-store'}
        try:
            actor = await asyncio.to_thread(require, request)
            try:
                body = await request.json()
            except ValueError:
                body = None
            if not isinstance(body, dict) or not isinstance(body.get('snapshot_id'), str):
                raise ConsoleError('annotation_command_invalid')
            if actor.get('_view_document') and actor['_view_document'] != body['snapshot_id']:
                raise ConsoleError('reviewer_not_named_on_snapshot')
            # Each request completes independently, including while another field awaits the provider.
            value = await asyncio.to_thread(operation, console, actor_id=actor['account_id'], request=body)
        except ConsoleError as exc:
            code = exc.code
            if code == 'not_authenticated':
                status = 401
            elif code in {'researcher_role_required', 'reviewer_not_named_on_snapshot'}:
                status = 403
            elif code == 'unknown_snapshot':
                status = 404
            elif code.endswith(('_conflict', '_stale')):
                status = 409
            elif code.endswith(('_invalid', '_mismatch', '_limit', '_duplicate')) or operation is annotations.share:
                status = 422
            else:
                status = 503
            return JSONResponse({'error': code}, status_code=status, headers=headers)
        return JSONResponse(value, headers=headers)

    @app.get('/annotations/source-window')
    def source_window(request: Request, document: str, extraction_hash: str, normalization: str,
                      block: str | None = None, position: int | None = Query(None, ge=0),
                      before: int | None = Query(None, gt=0)):
        def read(*args, **kwargs):
            value = editor_read.window(*args, **kwargs)
            return {key: value[key] for key in ('snapshot_id', 'working_revision_id', 'extraction_hash',
                    'normalization', 'source_window', 'marks', 'generation') if key in value} | {
                        'html': source_document_html(value['blocks'])}
        return respond(request, document, read, block=block, position=position, before=before,
                       extraction_hash=extraction_hash, normalization=normalization)

    @app.get('/annotations/source-search')
    def search_source(request: Request, document: str, query: str = Query(min_length=1, max_length=200),
                      extraction_hash: str = Query(), normalization: str = Query(), after: int = Query(-1, ge=-1)):
        return respond(request, document, editor_read.search, query=query, after=after,
                       extraction_hash=extraction_hash, normalization=normalization)

    @app.get('/annotations/section-coverage')
    def section_coverage(request: Request, document: str, extraction_hash: str, normalization: str,
                         offset: int = Query(0, ge=0)):
        def read(*args, **kwargs):
            view = editor_read.coverage_view(*args, **kwargs)
            published = document in console.published_snapshot_ids([document])
            return {key: view[key] for key in ('working_revision_id','extraction_hash','normalization',
                                                'generation','document_round','current_build')} | {
                    'contents': confirmed_contents(view, document, published=published)}
        return respond(request, document, read, offset=offset, extraction_hash=extraction_hash, normalization=normalization)

    @app.get('/annotations/card-basis')
    def card_basis(request: Request, document: str, annotation: str, objects_revision: str | None = None):
        return respond(request, document, editor_read.basis, annotation_id=annotation,
                       expected_objects_revision=objects_revision)

    @app.get('/annotations/saved-cards')
    def saved_cards(request: Request, document: str, offset: int = Query(0, ge=0),
                    sharing: bool = False, selection: bool = False, objects_revision: str | None = None):
        return respond(request, document, editor_read.cards, offset=offset,
                       sharing=sharing, selection=selection, expected_objects_revision=objects_revision,
                       inspect_card=annotations.inspect_saved_card if selection else None)
