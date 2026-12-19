"""Show the result of a completed build and the current reviewer's next action."""
from html import escape
from urllib.parse import urlencode


def build_results(selected, document):
    results = [
        ('Kennisobjecten gebouwd', selected['built_count']),
        ('Klaar voor Review', selected['review_count']),
        ('Bronbewijs niet bevestigd', selected['unverified_count'] or None),
        ('Inhoudelijk geblokkeerd', selected['blocked_count'] or None),
    ]
    counts = ''.join(f'<div><dt>{key}</dt><dd>{value}</dd></div>'
                     for key, value in results if value is not None)
    body = f'<dl class="annotation-build-results">{counts}</dl>' if counts else ''
    if selected['current'] and selected['review_count']:
        params = {'document': document}
        label = 'Naar Review'
        if target := selected['review_target']:
            params.update(object=target[0], task=target[1])
            label = 'Open dezelfde kaart in Review'
        href = '/review?' + urlencode(params)
        body += f'<p><a id="annotation-build-review" class="btn-primary" href="{escape(href)}">{label}</a></p>'
    return body
