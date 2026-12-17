"""Cross-page provenance using a generated PDF, never original-source or model evidence."""
from copy import deepcopy
from hashlib import sha256

import fitz
import pytest

from src.vorming import annotation_document_check_v1 as document_check
from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming import docling_pdf_v1, human_annotation_v1 as annotation
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.docling_contract_v1 import translate
from src.vorming.semantic_passage_v1 import STRENGTH_LABEL_EVIDENCE, validate_bound_recommendation_semantics
from tests.production_support import restart_production
from tests.test_annotation_strength_label_pdf import LABEL, STATEMENT, label_anchor, prepare_recommendation_pdf
from tests.test_docling_contract_v1 import result
from tests.test_human_annotation_review_postgres import candidate, execute_build
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore


def repeated_label_pdf():
    with fitz.open() as pdf:
        lines = [f'Synthetische sectie {i}' for i in range(1, 17)]
        lines.extend([f'Ander advies. {LABEL}', f'{STATEMENT} {LABEL}'])
        for line in lines:
            page = pdf.new_page(width=840)
            page.insert_font(fontname='Fixture', fontbuffer=fitz.Font('helv').buffer)
            page.insert_text((44, 72), line, fontname='Fixture', fontsize=11)
        return pdf.tobytes()


def synthetic_docling_contract(path, *, document_id, source_id, **kwargs):
    """Use actual PDF blocks in a synthetic worker response. No Docling models run."""
    payload = result()
    digest = payload['source_sha256'] = sha256(path.read_bytes()).hexdigest()
    document = payload['document']
    template = document['texts'].pop()
    payload['reading_order'] = []
    with fitz.open(path) as pdf:
        for index, page in enumerate(pdf):
            block, = page.get_text('blocks')
            left, top, right, bottom, text = block[:5]
            text = text.strip()
            page_id = str(index + 1)
            document['pages'][page_id] = {'size': {'width': page.rect.width, 'height': page.rect.height}}
            payload['page_text_origins'][page_id] = [True, False]
            ref = f'#/texts/{index}'
            payload['reading_order'].append(ref)
            document['texts'].append(dict(template, self_ref=ref, text=text, orig=text, prov=[{
                'page_no': index + 1, 'charspan': [0, len(text)],
                'bbox': {'l': left, 't': top, 'r': right, 'b': bottom, 'coord_origin': 'TOPLEFT'},
            }]))
    return translate(payload, document_id=document_id, source_id=source_id, source_sha256=digest)


@pytest.mark.parametrize('extractor', ['legacy-comparison', 'docling'], ids=['pymupdf', 'synthetic-docling-contract'])
@pytest.mark.parametrize('manual', [False, True], ids=['automatic', 'manual'])
def test_repeated_label_binds_only_to_selected_page(tmp_path, production_console, monkeypatch, extractor, manual):
    monkeypatch.setenv('METIS_PDF_EXTRACTOR', extractor)
    if extractor == 'docling':
        monkeypatch.setattr(docling_pdf_v1, 'extract', synthetic_docling_contract)
    console = production_console(root=tmp_path, immutable_source_store=MemorySourceStore())
    data = repeated_label_pdf()
    actor, sid, view, request = prepare_recommendation_pdf(console, 'same', source_bytes=data)
    inputs = {'actor_id': actor, 'snapshot_id': sid}
    structure.confirm(console, **inputs, extraction_hash=view['extraction_hash'],
                      entries=structure.proposed(view['blocks']))
    decoy, target = [block for block in view['blocks'] if LABEL in block['text']]
    assert STATEMENT in target['text'] and STATEMENT not in decoy['text']
    selection = request['selection']
    if manual:
        selection['recommendation_strength_label'] = label_anchor({'blocks': [target]})
    selection['declined_context'] = [
        {key: proposal[key] for key in ('block_id', 'start', 'end', 'quote')}
        for proposal in annotation.open_proposals(view['blocks'], selection)]
    annotation.save(console, actor_id=actor, **request)
    document_check.transition(console, **inputs, phase='checking',
                              expected_generation=annotation.overview(console, **inputs)['generation'], expected_round=0)
    execute_build(console, actor, sid)
    console = restart_production(console)
    obj = candidate(console, sid)
    assert admission_of(obj)['gate_result'] == 'allowed'
    assert obj['content']['clean_text'] == STATEMENT
    proof = obj['metadata'][STRENGTH_LABEL_EVIDENCE]
    assert proof['selection'] == ('manual' if manual else 'automatic')
    assert proof['text'] == LABEL
    assert proof['label']['block_id'] == target['block_id']
    fragments = console.review_source_fragments(sid)
    pages = {f['fragment_id']: f['source_page'] for f in fragments}
    assert {pages[fid] for fid in proof['label']['source_fragment_ids']} == {18}
    validate_bound_recommendation_semantics(obj, fragments=fragments)

    # Keep the identical label text, but substitute its provenance from the preceding page.
    wrong_page = deepcopy(obj)
    decoy_ids = [fid for fid, page in pages.items() if page == 17]
    assert decoy_ids
    wrong_page['metadata'][STRENGTH_LABEL_EVIDENCE]['label']['source_fragment_ids'] = decoy_ids
    with pytest.raises(ValueError, match='recommendation_strength_label_binding_mismatch'):
        validate_bound_recommendation_semantics(wrong_page, fragments=fragments)
