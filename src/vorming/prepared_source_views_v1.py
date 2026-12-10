"""Verified immutable source views for one exact extraction.

Adapted from the immutable-carrier approach in #581/PR #582. The current
workflow extraction/input records remain authoritative; carriers are disposable.
No validation decision, actor permission or candidate is cached here.
"""
from copy import deepcopy
import json
from typing import Any
from src.vorming.source_view_carriers_v1 import (
    FrozenDict, FrozenExtraction, FrozenList, SourceFragments, fail, freeze, freeze_extraction,
    stored_blocks, stored_index,
)
from src.object_taxonomy_v1 import extract_object_type, is_strength_stamp, is_kennisplatform_chrome_text
from src.vorming.recommendation_semantics_v1 import is_source_strength_label
from src.vorming.source_block_identity_v1 import source_block_id

from src.integrity_kernel import stable_hash
from src.request_diagnostics_v1 import diagnostic_phase

VERSION = 'prepared-source-views-v1'


def contract():
    from src.vorming.source_reconstruction_v1 import RECONSTRUCTION_VERSION, SEMANTIC_SOURCE_BLOCK_VERSION
    return {'version':VERSION,'reconstruction':RECONSTRUCTION_VERSION,
            'blocks':SEMANTIC_SOURCE_BLOCK_VERSION,'filters':'semantic-fragment-filters-v1'}


class PreparedSource:
    def __init__(self,raw,payload,*,docling_record=None):
        if payload.get('version')!=VERSION or payload.get('contract')!=contract():
            fail('source_views_contract_mismatch')
        if payload.get('fragments_hash')!=stable_hash(raw):
            fail('source_views_fragment_mismatch')
        self.raw=freeze(raw)
        self.payload=freeze(payload)
        self.docling_record=deepcopy(docling_record)
        self._populate(self.raw, self.payload)

    def _populate(self, raw, payload, *, stored_filters=None):
        """Shared block/mapping validation for complete and checked scoped reads."""
        self.carriers={}
        try:
            if set(payload['views'])!={'full','content','candidate','evidence','evidence_content','headings'}:
                raise ValueError()
            raw_by_id={row['fragment_id']:row for row in raw}
            raw_ids=set(raw_by_id)
            if len(raw_by_id)!=len(raw):
                raise ValueError()
            checked_block_maps = {}
            for name,view in payload['views'].items():
                with diagnostic_phase('source_views_validate'):
                    indices=view['fragment_indices']
                    if indices!=sorted(set(indices)) or any(type(i) is not int or not 0<=i<len(raw) for i in indices):
                        raise ValueError()
                    # A sealed alias shares the very same immutable block list. Its
                    # fragment selection is still checked independently above.
                    block_map = id(view['blocks'])
                    if block_map in checked_block_maps:
                        self.carriers[name] = SourceFragments(self, name, blocks_from=checked_block_maps[block_map])
                        continue
                    seen=set()
                    for public,source in view['blocks']:
                        if (public['block_id'] in seen or public['text']!=source['clean_text']
                                or any(fid not in raw_ids for fid in public['source_fragment_ids'])):
                            raise ValueError()
                        if public['block_id']!=source_block_id(source,public['text']):
                            raise ValueError()
                        cursor=0
                        for span in source.get('_raw_source_mapping',[]):
                            if span['start']!=cursor or not cursor<span['end']<=len(public['text']):
                                raise ValueError()
                            cursor=span['end']
                            if span.get('kind')=='join_separator':
                                if any(span[key] not in raw_ids for key in ('left_fragment_id','right_fragment_id')):
                                    raise ValueError()
                            else:
                                original=raw_by_id[span['fragment_id']]
                                if not 0<=span['raw_start']<span['raw_end']<=len(original['raw_text']):
                                    raise ValueError()
                        if source.get('_raw_source_mapping') and cursor!=len(public['text']):
                            raise ValueError()
                        seen.add(public['block_id'])
                self.carriers[name]=SourceFragments(self,name)
                checked_block_maps[block_map] = self.carriers[name]
            if stored_filters is not None:
                self.filters = {(name, target): self.carriers[result] if result is not None else None
                                for name, targets in stored_filters.items() for target, result in targets.items()}
                return
            # Six immutable views have at most 36 intersections. Resolve them
            # once instead of intersecting the complete source per candidate.
            self.filters = {}
            for name, carrier in self.carriers.items():
                for target, other in self.carriers.items():
                    selected = set(other.indices)
                    indices = tuple(i for i in carrier.indices if i in selected)
                    self.filters[(name,target)] = next(
                        (row for row in self.carriers.values() if row.indices == indices), None)
        except (KeyError,ValueError,IndexError,TypeError):
            fail('source_views_integrity_failed')
    @property
    def fragments(self):
        return self.carriers['full']


class ReadSource(PreparedSource):
    """A checked read window in an existing root, never a new extraction.

    Storage verifies root membership and selected content hashes before calling
    this constructor. Complete-source consumers must explicitly request all
    records; a window carries the original root identity and scope.
    """
    def __init__(self, raw, views, header, reference, *, complete, docling_loader):
        self.review_document_context = None
        self.reference = freeze(reference)
        self.complete = complete
        self._docling_loader = docling_loader
        self._captured_docling_record = None
        self.raw = freeze(raw)
        self.payload = freeze({**header, 'views': views,
                               'read_scope': 'complete' if complete else 'dependency_window'})
        self._populate(self.raw, self.payload, stored_filters=header['filters'])

    def capture_docling_record(self):
        # Capture into this read window before a command enters its I/O-free phase.
        if self._docling_loader is not None:
            self._captured_docling_record = freeze(self._docling_loader())
            self._docling_loader = None

    @property
    def docling_record(self):
        # Ordinary source reads still load Docling evidence only on demand.
        if self._docling_loader is None:
            return self._captured_docling_record
        return self._docling_loader()


@diagnostic_phase('source_prepare')
def prepare(raw):
    if isinstance(raw,SourceFragments):
        return raw.root
    from src.vorming.source_reconstruction_v1 import reconstruct_source_blocks
    rows=list(raw)
    variants={'full':rows,'content':content_fragments(rows),'candidate':candidate_fragments(rows),
              'evidence':evidence_fragments(rows),'evidence_content':content_fragments(evidence_fragments(rows))}
    from src.object_taxonomy_v1 import extract_object_type
    variants['headings']=[row for row in rows if extract_object_type(row)[0]=='heading']
    positions={id(row):i for i,row in enumerate(rows)}
    payload={'version':VERSION,'contract':contract(),'fragments_hash':stable_hash(rows),'views':{}}
    identical={}
    for name,fragments in variants.items():
        indices=[positions[id(row)] for row in fragments]
        key=tuple(indices)
        if key not in identical:
            # Normalize each distinct view once. Serializing the whole payload
            # duplicates identical full/content/candidate views before freezing.
            with diagnostic_phase('source_build_blocks'):
                identical[key]=json.loads(json.dumps(reconstruct_source_blocks(fragments),ensure_ascii=False))
        payload['views'][name]={'fragment_indices':indices,'blocks':identical[key]}
    return PreparedSource(rows,payload,docling_record=getattr(raw,'extraction_record',None))


def preserve_fragments(fragments):
    return fragments if isinstance(fragments,FrozenList) else list(fragments)


def filtered_view(fragments,name):
    return fragments.filtered(name) if isinstance(fragments,SourceFragments) else None


def fragment_index(fragments):
    return fragments.fragment_index if isinstance(fragments,SourceFragments) else {r.get('fragment_id'):r for r in fragments}


# Source classification is shared by historical readers and all producers.


def content_fragments(fragments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    retained = filtered_view(fragments,"content")
    if retained is not None:
        return retained
    out: list[dict[str, Any]] = []
    for fragment in fragments:
        object_type, _proposed = extract_object_type(fragment)
        if object_type != "heading":
            out.append(fragment)
    return out


def candidate_fragments(fragments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return source fragments the provider may select as KnowledgeCandidates.

    Strength labels stay in source coverage/evidence but are not themselves
    candidate passages.
    """

    retained = filtered_view(fragments,"candidate")
    if retained is not None:
        return retained
    out: list[dict[str, Any]] = []
    for fragment in content_fragments(fragments):
        text = str(fragment.get("clean_text") or fragment.get("raw_text") or "").strip()
        if (
            is_strength_stamp(text)
            or is_source_strength_label(text)
            or is_kennisplatform_chrome_text(text)
        ):
            continue
        out.append(fragment)
    return out


def evidence_fragments(fragments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return source material eligible to support semantics evidence."""

    retained = filtered_view(fragments,"evidence")
    if retained is not None:
        return retained
    return [
        fragment
        for fragment in fragments
        if not is_kennisplatform_chrome_text(
            str(fragment.get("clean_text") or fragment.get("raw_text") or "").strip()
        )
    ]
