"""Verify the paths consumed by the two services in an exported /app tree."""
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
import hashlib
from pathlib import Path
import sys

ROOT = Path(sys.argv[1])
inputs = [
    "data/audit/semantic_passage_safety_v1.json",
    "data/fixtures/baseline_v0_1/fractuurpreventie_page15_semantic_v21.jsonl",
    "data/fixtures/baseline_v0_1/fractuurpreventie_page15_raw.jsonl",
    'data/fixtures/baseline_v0_1/baseline_fixture_records.jsonl',
    'data/source_manifest.v2.json', 'data/source_registry.json',
    'output/v2/fractuurpreventie_page15_semantic_v21.jsonl',
    'output/v2/integrity_sprint/prepublication_current.json',
    'output/v2/retrieval/real_current_published.jsonl',
    'output/v2/retrieval/real_current_retrieval_records.jsonl',
]
for name in inputs:
    print(name, hashlib.sha256((ROOT / name).read_bytes()).hexdigest())
if sys.argv[2:] == ['--source']:
    sys.exit(0)
for name in ('tests', 'pytest.ini', '.git', '.env', 'output/runtime', 'evidence', 'data/sources', 'config/.env.local'):
    if (ROOT / name).exists():
        raise SystemExit(f'Unexpected build input: {name}')
