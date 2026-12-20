"""Read-only selection of current guideline revisions across source windows."""
from src.vorming import annotation_editor_read_v1 as reader
from src.vorming import human_annotation_v1 as annotations
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import anchor, command, source


def test_selection_pages_keep_source_positions_and_exact_ranges(production_console, tmp_path):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    later = command(view, ranges=[anchor(view, 'Onderzoek')])
    first = annotations.save(console, actor_id=actor, **later)
    earlier = command(view, ranges=[anchor(view, 'Controleer'), anchor(view, 'Gelijke'),
                                    anchor(view, 'Alleen', role='condition')])
    earlier['expected_generation'] = first['generation']
    last = annotations.save(console, actor_id=actor, **earlier)
    resumed = restart_production(console)

    def page(offset):
        return reader.cards(resumed, actor_id=actor, snapshot_id=sid, selection=True, offset=offset, limit=1)

    a, b = page(0), page(1)
    assert a['total'] == b['total'] == 2
    assert a['basis'] == b['basis']
    assert a['basis']['generation'] == last['generation']
    rows = sorted(a['entries'] + b['entries'], key=lambda row: row['source_order'])
    assert [row['annotation_id'] for row in rows] == [earlier['annotation_id'], later['annotation_id']]
    assert rows[0]['object_type'] == 'recommendation'
    assert [(r['role'], r['quote']) for r in rows[0]['ranges']] == [
        (r['role'], r['quote']) for r in earlier['selection']['ranges']]
    assert 'excerpt' not in rows[0]
    assert page(2)['entries'] == []
    restored = annotations.overview(restart_production(resumed), actor_id=actor, snapshot_id=sid)
    assert restored['generation'] == last['generation']
    assert [entry['revision'] for entry in restored['entries']] == [1, 1]


def test_selection_does_not_use_truncated_card_excerpts(production_console, tmp_path):
    from tests.test_human_annotation_build_postgres import saved_source

    text = 'Een lange uitspraak met herkenbare woorden. ' * 4 + 'Einde van de uitspraak.'
    console, actor, sid, _ = saved_source(production_console, tmp_path, heading=f'<p>{text}</p>',
                                           for_build=False)
    view = annotations.overview(console, actor_id=actor, snapshot_id=sid)
    long_card = command(view, ranges=[anchor(view, 'Een lange'), anchor(view, 'De kwetsbare', end=6)])
    annotations.save(console, actor_id=actor, **long_card)
    page = reader.cards(console, actor_id=actor, snapshot_id=sid, selection=True)
    row = next(item for item in page['entries'] if item['annotation_id'] == long_card['annotation_id'])
    assert [a['quote'] for a in row['ranges']] == [text, 'De kwe']
    assert all('excerpt' not in item for item in page['entries'])
