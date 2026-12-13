"""Shared transformation and admission of a frozen source before review."""
from src.review.beslisboom_path_v1 import stamp_boom_flags
from src.review.review_policy_v1 import project_policy
from src.vorming.admission_gate_v1 import apply_admission_gate
from src.vorming.passage_register_v1 import apply_passage_register
from src.vorming.semantic_transform_generic_v1 import canonical_source_manifest, transform_generic


def prepare_source_objects(envelope, spec, fragments, *, tree, review_policy):
    objects = transform_generic(spec, canonical_source_manifest(envelope), fragments)
    if tree:
        stamp_boom_flags(objects, fragments)
    else:
        objects = apply_admission_gate(
            objects, klasse=envelope["class"], fragments=fragments,
            document_version=envelope["version"], source_hash=envelope["sha256"],
        )
    objects = apply_passage_register(objects)
    if review_policy is not None:
        project_policy(objects, review_policy)
    return objects
