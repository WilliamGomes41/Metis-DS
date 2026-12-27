"""Executable agent dependency rules, including deliberately injected bypasses.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from scripts import check_architecture_boundaries as checker
from scripts.check_architecture_boundaries import (
    PROTECTED_MODULES, SDK_OWNER, check_boundaries, main,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repository(tmp_path):
    for relative in (SDK_OWNER, *PROTECTED_MODULES):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    return tmp_path


def test_deployed_commit_marker_has_one_runtime_reader(repository):
    path = repository / "src/consumer.py"
    marker = "marker = root / 'config' / 'deployed_commit.txt'\n"
    path.write_text(marker + "marker.exists()\nmarker.is_file()\nread_deployed_commit(marker=marker)")
    package = repository / "src/azure_deploy_package.py"
    package.write_text(marker + "marker.write_text(commit)\nmarker.open('w')\nopen(marker, mode='wb')")
    other = repository / "src/other.py"
    other.write_text("def build():\n    " + marker + "def read(marker):\n    return marker.read_text()")
    assert check_boundaries(repository) == []
    for reader in ("marker.read_text()", "open(marker)", "marker.open('r+')", "(root / 'config/deployed_commit.txt').read_bytes()",
                   "DEPLOYED_COMMIT_MARKER.open()", "identity.DEPLOYED_COMMIT_MARKER.read_text()"):
        path.write_text(marker + reader)
        assert any("src/consumer.py" in error and "read_deployed_commit" in error
                   for error in check_boundaries(repository)), reader


def test_current_repository_satisfies_boundaries(monkeypatch):
    assert check_boundaries(ROOT) == []
    # Every exemption must still account for a real call in the current tree.
    expected = len(checker.LEGACY_JSON_HASHES)
    monkeypatch.setattr(checker, "LEGACY_JSON_HASHES", set())
    violations = check_boundaries(ROOT)
    assert len(violations) == expected
    assert all("use integrity_kernel.stable_hash" in error for error in violations)


@pytest.mark.parametrize("code", [
    "import hashlib, json\ndef digest(value):\n return hashlib.sha256(json.dumps(value).encode()).hexdigest()",
    "from hashlib import sha256 as digest\nfrom json import dumps as serialize\n"
    "def copied(value):\n text = serialize(value, sort_keys=True)\n data: bytes = text.encode()\n return digest(data)",
    "import json\nfrom src.integrity_kernel import sha256_bytes as digest\n"
    "def copied(value):\n return digest(json.dumps(value).encode())",
])
def test_json_hash_must_use_the_kernel(repository, code):
    (repository / "src/new_hash.py").write_text(code, encoding="utf-8")
    errors = check_boundaries(repository)
    assert len(errors) == 1
    assert "use integrity_kernel.stable_hash" in errors[0]


def test_domain_hash_and_binary_checksum_are_allowed(repository):
    (repository / "src/new_hash.py").write_text(
        "import hashlib\nfrom src.integrity_kernel import stable_hash\n"
        "def digest(record, source):\n return stable_hash(record), hashlib.sha256(source.read_bytes())",
        encoding="utf-8",
    )
    assert check_boundaries(repository) == []


@pytest.mark.parametrize("code", [
    "import docling as sdk",
    "def convert():\n    from docling.document_converter import DocumentConverter",
    "if False:\n    import docling_core.types.doc",
    "import importlib as loader\nloader.import_module('docling.document_converter')",
    "from importlib import import_module as load\nload('docling_core.types.doc')",
    "__import__('docling')",
    "import importlib\nimportlib.import_module(name='docling_core.types.doc')",
    "from .docling_worker_v1 import main",
    "import importlib\nimportlib.import_module('src.docling_worker_v1')",
])
def test_sdk_cannot_bypass_worker(repository, code):
    (repository / "src/new_route.py").write_text(code, encoding="utf-8")
    errors = check_boundaries(repository)
    assert errors and all("docling-worker-only" in error for error in errors)
    assert all("src/new_route.py:" in error for error in errors)


@pytest.mark.parametrize("code", [
    "import psycopg",
    "from azure.identity import DefaultAzureCredential",
    "from fastapi import FastAPI",
    "from .operations_console_app import create_console_app",
    "from . import workflows",
    "from src import canonical_publication_postgres_v1",
    "from src.publication import canonical_publication_postgres_v1",
    "from src.publication.durable_publication_console_v1 import DurablePublicationConsole",
    "from src.publication.azure_authoritative_publication_console_v1 import AzureAuthoritativePublicationConsole",
    "import importlib\nimportlib.import_module('.operations_console_app', package='src')",
    "from importlib import import_module\nimport_module('httpx')",
])
def test_contract_cannot_depend_on_infrastructure(repository, code):
    (repository / PROTECTED_MODULES[0]).write_text(code, encoding="utf-8")
    errors = check_boundaries(repository)
    assert errors and all("contract-without-infrastructure" in error for error in errors)


def test_room_package_contract_cannot_relative_import_infrastructure(repository):
    """A protected module inside a room still cannot reach the console via '..'."""
    nested = next(path for path in PROTECTED_MODULES if path.startswith("src/vorming/"))
    (repository / nested).write_text("from ..operations_console_app import create_console_app\n")
    errors = check_boundaries(repository)
    assert errors and all("contract-without-infrastructure" in error for error in errors)


def test_worker_and_composition_root_keep_legitimate_dependencies(repository):
    (repository / SDK_OWNER).write_text("from docling.document_converter import DocumentConverter")
    (repository / "src/console_asgi.py").write_text("import fastapi\nimport psycopg")
    (repository / PROTECTED_MODULES[0]).write_text(
        "from src.vorming.docling_contract_v1 import DoclingError\nimport docling_unrelated")
    assert check_boundaries(repository) == []


def test_invalid_source_or_missing_owner_fails_closed(repository):
    path = repository / SDK_OWNER
    path.write_text("def incomplete(")
    assert "cannot inspect Python source" in "\n".join(check_boundaries(repository))
    path.unlink()
    assert "boundary owner is missing" in "\n".join(check_boundaries(repository))


def test_cli_blocks_invalid_repository(tmp_path, capsys):
    assert main(["--root", str(tmp_path)]) == 1
    assert "BLOCKED" in capsys.readouterr().out


def test_agents_and_ci_use_executable_boundary_contract():
    guide = "docs/agents/abstraction-boundaries.md"
    command = "python scripts/check_architecture_boundaries.py"
    for relative in ("AGENTS.md", ".github/agents/metis-engineer.agent.md", "CONTRIBUTING.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert guide in text and command in text
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert command in ci
    assert "needs: [change-contract, architecture-boundaries]" in ci


def test_contract_map_points_to_existing_code_and_proofs():
    guide = (ROOT / "docs/agents/abstraction-boundaries.md").read_text(encoding="utf-8")
    owners = re.findall(r"`(src/[^`]+\.py)::([\w.]+)`", guide)
    assert owners
    for relative, symbol in owners:
        tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
        for part in symbol.split("."):
            tree = next(node for node in tree.body
                        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                        and node.name == part)
    proofs = re.findall(r"`(tests/[^`]+\.py)`", guide)
    assert proofs and all((ROOT / path).is_file() for path in proofs)


@pytest.mark.parametrize("code", [
    "import json, hashlib\ndigest = lambda raw: hashlib.sha256(raw.encode())\ndigest(json.dumps({}))",
    "import hashlib as h, json as j\npack = j.dumps\nchecksum = h.sha256\nchecksum(pack({}).encode())",
    "import hashlib, json\ndef digest(text):\n return hashlib.sha256(text.encode()).hexdigest()\ndigest(json.dumps({}))",
    "import json\nfrom src.z_digest import checksum as sign\nsign(json.dumps({}))",
    "import json\nimport src.z_digest as helper\nhelper.checksum(text=json.dumps({}))",
    "from json import dumps as pack\nfrom . import z_digest as h\nsign = h.checksum\nraw = pack({})\nsign(raw)",
    "import json\ndef f():\n from .z_digest import checksum\n return checksum(json.dumps({}))",
    "import json\nfrom src.z_digest import checksum\ndef wrap(data):\n return checksum(data)\nwrap(json.dumps({}))",
    "import json, hashlib\ndef f():\n def local(value):\n  return hashlib.sha256(value.encode())\n return local(json.dumps({}))",
])
def test_hash_aliases_and_wrappers_are_blocked_at_call_site(repository, code):
    (repository / "src/z_digest.py").write_text(
        "from hashlib import sha256 as sha\ndef checksum(text):\n"
        " data = text.encode('utf-8')\n return sha(data).hexdigest() if text else None\n")
    (repository / "src/copy.py").write_text(code)
    assert check_boundaries(repository) == [
        f"src/copy.py:{len(code.splitlines())}: use integrity_kernel.stable_hash for JSON hashing"
    ]


def test_wrapper_names_do_not_leak_into_other_scopes(repository):
    (repository / "src/other.py").write_text(
        "import hashlib\ndef digest(data):\n return hashlib.sha256(data).digest()\n")
    (repository / "src/report.py").write_text(
        "import json\nfrom src.integrity_kernel import stable_hash as identity\n"
        "def binary(data):\n from src.other import digest\n return digest(data)\n"
        "def digest(text):\n return len(text)\n"
        "def report(row):\n return identity(row), digest(json.dumps(row))\n")
    assert check_boundaries(repository) == []


def test_historical_exemption_is_for_one_expression_only(repository):
    path = repository / "src/vorming/processing_trace_v1.py"
    source = ("import hashlib, json\ndef digest(value):\n return hashlib.sha256(value.encode()).hexdigest()\n"
              "def project_attempt(attempt):\n")
    historic = " digest(json.dumps(attempt['processing_configuration'], sort_keys=True))\n"
    path.write_text(source + historic)
    assert check_boundaries(repository) == []
    path.write_text(source + historic * 2 + " digest(json.dumps(attempt))\n")
    errors = check_boundaries(repository)
    assert len(errors) == 2
    assert all("use integrity_kernel.stable_hash" in error for error in errors)


def test_cli_rejects_an_imported_wrapper_defined_after_the_caller(repository, capsys):
    (repository / "src/checksum.py").write_text(
        "def wrap(text):\n return h.sha256(text.encode()).hexdigest()\nimport hashlib as h\n")
    (repository / "src/copy.py").write_text(
        "import json\ndef copy(data):\n return wrap(json.dumps(data))\nfrom .checksum import wrap\n")
    assert main(["--root", str(repository)]) == 1
    assert "src/copy.py:3: use integrity_kernel.stable_hash" in capsys.readouterr().out


@pytest.mark.parametrize("code", [
    r'checksum("\n".join(map(json.dumps, rows)))',
    r'checksum("".join(f"{json.dumps(r)}\n" for r in rows))',
    'checksum(json.dumps(row).join(parts))',
    r'checksum("".join(json.dumps(r) + "\n" for r in rows))',
    r'checksum("\n".join([json.dumps(r) for r in rows]))',
    'checksum(b"".join(json.dumps(r).encode() if r else b"" for r in rows))',
    'checksum(b"".join(b"" if not r else json.dumps(r).encode() for r in rows))',
    'checksum(b"".join([*(json.dumps(r).encode() for r in rows)]))',
    'checksum(b"".join([prefix, json.dumps(record).encode()]))',
    'parts = [json.dumps(r) for r in rows]\nchecksum("".join(parts))',
    'def sign(prefix, data): return checksum("".join((prefix, data)))\nsign("tag", json.dumps(row))',
    'def sign(data): return checksum("".join(data))\nsign([json.dumps(r) for r in rows])',
])
def test_joined_json_is_rejected_through_wrappers(repository, code):
    (repository / "src/copy.py").write_text(
        "import json\nfrom src.digest import checksum\n" + code)
    (repository / "src/digest.py").write_text(
        "import hashlib\ndef checksum(data):\n if isinstance(data, str): data = data.encode()\n return hashlib.sha256(data).hexdigest()")
    assert check_boundaries(repository) == [
        f"src/copy.py:{2 + len(code.splitlines())}: use integrity_kernel.stable_hash for JSON hashing"
    ]


def test_binary_join_and_unhashed_json_are_allowed(repository):
    (repository / "src/binary.py").write_text(
        "import hashlib, json\n"
        "def checksum(parts): return hashlib.sha256(b''.join(parts))\n"
        "def report(rows): return ''.join(json.dumps(r) for r in rows)\n"
        "checksum([chunk.read_bytes() for chunk in chunks])\n"
        "checksum([chunk if json.dumps(meta) else b'' for chunk in chunks])")
    assert check_boundaries(repository) == []
