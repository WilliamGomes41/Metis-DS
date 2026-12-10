"""Shared page shell and source breadcrumb for focused Review and its receipt."""
from __future__ import annotations

from html import escape
from urllib.parse import urlencode
from src.review.review_cockpit_v1 import found_under_path


def review_page_shell(account, body, *, title='Review'):
    from src.console_presentation_v1 import _nav, _page
    return _page(
        _nav(account, 'review', include_care=False)
        + '<main class="ko-page" id="hoofdinhoud" tabindex="-1">' + body + '</main>',
        title=title + ' · Metis', stylesheets=('ko-review.css',), main_id='hoofdinhoud',
    )


def source_breadcrumb(snapshot_id, obj, *, title='', task='', overview_url=''):
    parts = [part.strip() for part in found_under_path(obj).split(' › ') if part.strip()]
    if title and (not parts or parts[0] != title):
        parts.insert(0, title)
    if not parts:
        parts = [title or 'Document']
    document = overview_url or '/review?' + urlencode({'document': snapshot_id, **({'task': task} if task else {})})
    source = '/review/bronpassage?' + urlencode({'document': snapshot_id, 'object': obj['object_id']})
    return '<nav class="ko-breadcrumb" aria-label="Bronpad">' + '<span aria-hidden="true">/</span>'.join(
        f'<a href="{escape(document if index == 0 else source, quote=True)}">{escape(part)}</a>'
        for index, part in enumerate(parts)) + '</nav>'
