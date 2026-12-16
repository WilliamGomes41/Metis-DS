import statistics
import tempfile
from pathlib import Path
from time import perf_counter

from src.vorming.extract_html_v1 import extract
from src.vorming.prepared_source_views_v1 import prepare


def measure(sizes, repeats):
    results = []
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / 'source.html'
        for continued in (False, True):
            for size in sizes:
                text = 'de patiënt heeft ondersteuning nodig bij dagelijkse verzorging' + ('' if continued else '.')
                source.write_text('<html><body>' + ('<p>' + text + '</p>') * size + '</body></html>', encoding='utf-8')
                fragments = extract(source, document_id='synthetic-document', source_id='synthetic-source')
                times = []
                for _ in range(repeats):
                    start = perf_counter()
                    prepared = prepare(fragments)
                    times.append(perf_counter() - start)
                blocks = len(prepared.fragments.blocks)
                if continued and blocks != 1:
                    raise RuntimeError('fixture no longer exercises a single continued source block')
                results.append({'continued': continued, 'fragments': len(fragments), 'blocks': blocks,
                                'samples_seconds': times, 'median_seconds': statistics.median(times)})
    return results
