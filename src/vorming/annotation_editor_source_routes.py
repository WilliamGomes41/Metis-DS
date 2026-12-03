"""Read just the requested source window, card page or version witness."""
from fastapi import Query, Request
from fastapi.responses import JSONResponse

from src.operations_console_v1 import ConsoleError
from src.vorming import annotation_editor_read_v1 as editor_read


def install_source_routes(app, console, require, *, source_document_html, confirmed_contents):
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
    def saved_cards(request: Request, document: str, offset: int = Query(0, ge=0)):
        return respond(request, document, editor_read.cards, offset=offset)
