"""Approved public explanations. Source references stay inside the release package."""
import json
import subprocess

INDEX = 'config/nox_knowledge.json'
SOURCES = {
    'src/vorming/human_annotation_preview_v1.py': ['def inspect_annotation(', "codes.append('annotation_fields_required')"],
    'src/vorming/human_annotation_ui_v1.py': [
        'FINDINGS =', 'Wijs de noodzakelijke betekenisvelden', 'def document_check_panel(', 'Open selectieoverzicht'],
    'tests/test_guided_annotation_check_postgres.py': ['test_check_is_authorized_read_only_and_names_exact_saved_basis'],
    'PROTOCOL.md': ['B. Richtlijn', 'Objecttype, modaliteit en aanbevelingssterkte alleen op expliciete bronformulering'],
    'docs/change-contracts/1626-aanbeveling.md': ['Instructie voor de annotator', '‘overweeg’, ‘geen’ of ‘alleen’'],
    'src/settings/metis_explained_content.py': [
        "Term('uitspraak'", "Term('context'", "Term('voorgesteld-en-bevestigd-type'",
        'een aanbeveling (wat je doet, overweegt of nalaat)',
        'Controleer de huid dagelijks bij bedlegerige patiënten.', 'Bij volwassenen in de wijkverpleging'],
    'tests/test_metis_explained_content.py': ['test_the_knowledge_object_is_defined_first_and_matches_the_current_way_of_working'],
}
PUBLIC = {
    'reason': ['Bron · Richtlijnkaart → Kaartcontrole. Bekijk het selectieoverzicht bij de documentcontrole.'],
    'recommendation': [
        'Een aanbeveling zegt wat je doet, overweegt of nalaat. Baseer het type en de sterkte op expliciete woorden in de bron.',
        'Selecteer de hele handeling, ook woorden als ‘overweeg’, ‘geen’ en ‘alleen’. Jij kiest de uitspraak. De reviewer beoordeelt het type.',
        'Voorbeeld · ‘Controleer de huid dagelijks bij bedlegerige patiënten.’ noemt een handeling. '
        '‘Bij volwassenen in de wijkverpleging’ geeft alleen context.',
        'Bronnen · Protocol B. Richtlijn · Instructie voor de annotator, Aanbeveling (2 en 4) · '
        'Alles over Metis → Soort kennisobject, Uitspraak en Wat erbij hoort (context).'],
}


def stamp_index(source, target, build):
    """Only verify anchors in the requested Git revision. Never ingest free text."""
    for path, anchors in SOURCES.items():
        result = subprocess.run(['git', 'show', build['commit'] + ':' + path], cwd=source, capture_output=True)
        if result.returncode or not all(anchor.encode() in result.stdout for anchor in anchors):
            return  # Historical packages may predate these rules.
    (target / INDEX).write_text(json.dumps(dict(build=build, sources=SOURCES, public=PUBLIC)), encoding='utf-8')


def explanation(root, release, commit, action):
    if not commit or release.get('commit') != commit:
        return None
    build = {key: release[key] for key in ('version', 'build', 'commit')}
    try:
        index = json.loads((root / INDEX).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if index != dict(build=build, sources=SOURCES, public=PUBLIC):
        return None
    return dict(commit=commit, version=release['version'], lines=PUBLIC[action])
