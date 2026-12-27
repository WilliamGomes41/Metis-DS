"""Package identity and direct login through the production-composed application.

# release-control-evidence: scope/belofte product version and one Microsoft button
# release-control-evidence: toegang public notes start no flow; protected routes stay protected
# release-control-evidence: slop package-only read projection, unchanged identity authority
# release-control-evidence: releasebewijs native PostgreSQL HTTP and immutable package identity
"""
from datetime import date
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts.console_release_notes import release_notes
from scripts.stamp_console_release import stamp_release
from src.console_release_v1 import BUILD_FILE, console_release
from src import deployment_identity_v1 as identity
from src.settings.metis_mcp_queries_v1 import McpQueries
from src.vorming import attempt_diagnostics_v1 as attempts, pre_review_semantic_v1 as semantic
from tests.test_console_entra_v1 import app_client, login


def _definition(root, release=32):
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config/console_release.json").write_text(json.dumps({
        "generation": 1, "release": release, "changes": ["Direct aanmelden", "<script>geen HTML</script>"]
    }))


@pytest.fixture
def package(tmp_path):
    _definition(tmp_path)
    (tmp_path / BUILD_FILE).write_text(json.dumps({"version": "1.32.7", "commit": "a" * 40}))
    (tmp_path / "config/deployed_commit.txt").write_text("a" * 40)
    return tmp_path


def test_runtime_reads_the_package_without_git_or_environment_override(package, monkeypatch):
    monkeypatch.setenv("METIS_BUILD_COMMIT", "b" * 40)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("runtime must not consult Git"))
    assert console_release(package)["version"] == "1.32.7"


def test_marker_validation_across_runtime_readers(package, monkeypatch):
    marker = package / "config/deployed_commit.txt"
    monkeypatch.setattr(identity, "DEPLOYED_COMMIT_MARKER", marker)
    monkeypatch.setattr(semantic, "validate_provider_proposal", lambda *a, **kw: None)
    monkeypatch.setattr(semantic, "resolve_proposal_evidence", lambda proposal, **kw: proposal)

    def observe(replacement=None):
        evidence = {}
        requested = []
        def checkpoint(phase, values):
            if phase == "model_request":
                requested.append(values["provider_evidence"]["deployed_commit"])

        def respond(*args):
            if replacement:
                marker.write_text(replacement)
            return {"output": [{"content": [{"type": "output_text", "text": "{}"}]}]}
        semantic._provider_proposal(api_key="fixture", model="fixture", blocks=[], evidence_blocks=[],
                                    post_json=respond, evidence=evidence, checkpoint=checkpoint)
        return requested, evidence["deployed_commit"]

    assert observe("b" * 40) == (["a" * 40], "b" * 40)
    for data, expected in ((b"a" * 40 + b"\n", "a" * 40), (b"A" * 40, None),
                           (b"x" * 40, None), (b"\xff", None), (None, None)):
        if data is None:
            marker.unlink()
        else:
            marker.write_bytes(data)
        assert attempts.deployment_identity() == expected
        assert McpQueries.deployed_commit() == (expected or "not_recorded")
        assert observe() == ([expected], expected)
        assert console_release(package)["version"] == ("1.32.7" if expected else None)
    marker.mkdir()  # An existing path that cannot be read as a file, also under root.
    assert attempts.deployment_identity() is None
    assert McpQueries.deployed_commit() == "not_recorded"
    assert observe() == ([None], None)
    assert console_release(package)["label"] == "Versie niet beschikbaar"


def test_release_and_mcp_marker_fallbacks(package, monkeypatch):
    marker = package / "config/deployed_commit.txt"
    monkeypatch.setattr(identity, "DEPLOYED_COMMIT_MARKER", marker)
    marker.write_text("b" * 40)
    assert McpQueries.deployed_commit() == "b" * 40
    assert console_release(package)["label"] == "Versie niet beschikbaar"
    marker.unlink()
    assert McpQueries.deployed_commit() == "not_recorded"
    (package / BUILD_FILE).write_text(json.dumps({"version": "1.32.7", "commit": None}))
    assert console_release(package)["label"] == "Versie niet beschikbaar"
    (package / BUILD_FILE).unlink()
    assert console_release(package)["label"] == "Ontwikkelversie"


@pytest.mark.parametrize("fault", ["commit", "version", "missing_build", "invalid_json", "release"])
def test_missing_or_mismatched_identity_never_invents_a_version(package, fault):
    if fault == "commit":
        (package / "config/deployed_commit.txt").write_text("b" * 40)
    elif fault == "version":
        (package / BUILD_FILE).write_text(json.dumps({"version": "2.32.7", "commit": "a" * 40}))
    elif fault == "missing_build":
        (package / BUILD_FILE).unlink()
    elif fault == "invalid_json":
        (package / BUILD_FILE).write_text("{")
    else:
        _definition(package, release=33)
    assert console_release(package)["version"] is None
    assert console_release(package)["label"] == "Versie niet beschikbaar"


def test_source_checkout_is_explicitly_development(tmp_path):
    _definition(tmp_path)
    assert console_release(tmp_path)["label"] == "Ontwikkelversie"


@pytest.fixture
def isolated_git(monkeypatch):
    """Keep temporary release repositories independent of the invoking Git hook."""
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR"):
        monkeypatch.delenv(key, raising=False)


def test_both_build_contexts_and_rollback_keep_exact_commit_identity(tmp_path, isolated_git):
    source = tmp_path / "source"
    source.mkdir()
    def git(*args):
        return subprocess.run(["git", *args], cwd=source, check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-b", "main")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Build test")
    _definition(source)
    git("add", "config")
    git("commit", "-m", "release")
    first = git("rev-parse", "HEAD")
    old_package = tmp_path / "zip"
    shutil.copytree(source / "config", old_package / "config")
    (old_package / "config/deployed_commit.txt").write_text(first)
    stamp_release(source, old_package, first)
    assert console_release(old_package)["version"] == "1.32.1"
    _definition(source, release=33)
    git("add", "config")
    git("commit", "-m", "next release")
    second = git("rev-parse", "HEAD")
    new_package = tmp_path / "container"
    shutil.copytree(source / "config", new_package / "config")
    (new_package / "config/deployed_commit.txt").write_text(second)
    stamp_release(source, new_package, second)
    assert console_release(new_package)["version"] == "1.33.2"
    # An older package is unchanged when main advances; rebuilding it is stable.
    stamp_release(source, old_package, first)
    assert console_release(old_package)["version"] == "1.32.1"
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "--depth=1", source.as_uri(), str(shallow)], check=True, capture_output=True)
    with pytest.raises(ValueError, match="full_history"):
        stamp_release(shallow, new_package, second)


def test_public_sign_in_notes_and_authenticated_home_share_version(
        package, monkeypatch, production_app, production_console):
    monkeypatch.setattr("src.console_release_v1.ROOT", package)
    client, _, state = app_client(production_console, production_app)
    store = state.workflow_identity_store
    # These public reads do not start a handshake or require a database session.
    with store._connect() as connection:
        before = connection.execute("SELECT count(*) AS n FROM workflow.entra_flows").fetchone()["n"]
    for path in ("/", "/login"):
        response = client.get(path)
        assert response.status_code == 200
        assert 'href="/auth/microsoft"' in response.text
        assert 'href="/login" style=' not in response.text
        assert 'type="password"' not in response.text
        assert 'Versie 1.32.7' in response.text
        assert 'href="/wat-is-nieuw"' in response.text
    notes = client.get("/wat-is-nieuw", follow_redirects=False)
    assert notes.status_code == 200
    assert "Direct aanmelden" in notes.text and "Versie 1.32.7" in notes.text
    assert "&lt;script&gt;geen HTML&lt;/script&gt;" in notes.text
    assert "<script>geen HTML</script>" not in notes.text
    with store._connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM workflow.entra_flows").fetchone()["n"] == before
    assert not client.cookies
    assert client.get("/health").json()["product_version"] == "1.32.7"
    protected = client.get("/settings", follow_redirects=False)
    assert protected.status_code == 303
    assert protected.headers["location"].startswith("/auth/microsoft?")
    assert login(client, store).status_code == 303
    home = client.get("/")
    assert home.url.path == "/" and "Versie 1.32.7" in home.text
    assert 'data-version="1.32.7"' in home.text


def test_local_sign_in_is_the_same_form_on_both_entry_points(production_app):
    from fastapi.testclient import TestClient
    with TestClient(production_app(), base_url="https://testserver") as client:
        for path in ("/", "/login"):
            page = client.get(path)
            assert page.status_code == 200
            assert 'action="/login"' in page.text and 'type="password"' in page.text
            assert 'href="/auth/microsoft"' not in page.text


def test_container_builder_preserves_legacy_rebuild_and_requires_new_metadata(tmp_path, isolated_git):
    """Exercise the actual shell route without Azure or an image build."""
    import sys
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "source"
    source.mkdir()
    def git(*args):
        return subprocess.run(["git", *args], cwd=source, check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-b", "main")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Build test")
    git("remote", "add", "origin", str(source))
    (source / "config").mkdir()
    (source / "config/legacy.json").write_text("{}")
    recipe = "deployment/docker/Dockerfile.docling"
    shutil.copyfile(repo / recipe, source / "Dockerfile.docling")
    git("add", ".")
    git("commit", "-m", "before version tracking")
    legacy = git("rev-parse", "HEAD")
    (source / recipe).parent.mkdir(parents=True)
    (source / "Dockerfile.docling").rename(source / recipe)
    for name in ("scripts/build_azure_release_image.sh", "scripts/stamp_console_release.py",
                 "src/console_release_v1.py", "src/console_release_stamp_v1.py",
                 "src/deployment_identity_v1.py", "src/nox_knowledge_v1.py", "config/console_release.json"):
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo / name, target)
    git("add", ".")
    git("commit", "-m", "version tracking")
    current = git("rev-parse", "HEAD")
    import os
    def build(commit):
        return subprocess.run(["bash", str(source / "scripts/build_azure_release_image.sh"),
                               "--registry", "fixture", "--repository", "metis", "--commit", commit, "--dry-run"],
                              cwd=source, env={**os.environ, "PYTHON": sys.executable}, capture_output=True, text=True)
    for commit, expected in ((legacy, "Dockerfile.docling"), (current, recipe)):
        result = build(commit)
        assert result.returncode == 0, result.stderr
        assert "release_image_dry_run" in result.stdout
        assert f"release_image_recipe={expected}" in result.stdout.splitlines()
    git("rm", recipe)
    git("commit", "-m", "missing recipe")
    missing = build(git("rev-parse", "HEAD"))
    assert missing.returncode != 0 and "release_image_recipe_missing" in missing.stderr
    git("restore", "--source", current, "--", recipe)
    # A malformed new release must fail; only genuinely old code skips stamping.
    (source / "config/console_release.json").unlink()
    git("add", ".")
    git("commit", "-m", "broken new release")
    assert build(git("rev-parse", "HEAD")).returncode != 0


def _product_package(root, version="2.0.0", issued=None, number=819):
    config = root / "config"
    config.mkdir(exist_ok=True)
    (config / "console_release.json").write_text(json.dumps({
        "version": version, "release_date": issued, "changes": ["Verbeterde controle"]
    }))
    (root / BUILD_FILE).write_text(json.dumps({"version": version, "build": number, "commit": "a" * 40}))
    (config / "deployed_commit.txt").write_text("a" * 40)


@pytest.mark.parametrize("version, issued, number", [
    ("2.01.0", None, 1), ("2.0", None, 1), ("2.0.0-beta", None, 1),
    ("2.0.0", "2026-02-29", 1), ("2.0.0", "20261216", 1),
    ("2.0.0", None, False), ("2.0.0", None, 0), ("2.0.0", None, "819"),
])
def test_invalid_product_identity_is_unavailable(tmp_path, version, issued, number):
    _product_package(tmp_path, version, issued, number)
    result = console_release(tmp_path)
    assert result["version"] is None
    assert "build" not in result


def test_product_version_is_stable_across_builds(tmp_path, isolated_git):
    source = tmp_path / "source"
    source.mkdir()
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=source, text=True).strip()
    git("init", "-b", "main")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Build test")
    config = source / "config"
    config.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[1] / "config/console_release.json",
                    config / "console_release.json")
    version = json.loads((config / "console_release.json").read_text())["version"]
    git("add", "config")
    for number in (1, 2):
        git("commit", "--allow-empty", "-m", "build")
        sha = git("rev-parse", "HEAD")
        target = tmp_path / str(number)
        shutil.copytree(config, target / "config")
        (target / "config/deployed_commit.txt").write_text(sha)
        stamp_release(source, target, sha)
        result = console_release(target)
        assert (result["version"], result["build"], result["commit"]) == (version, number, sha)
    assert console_release(tmp_path / "1")["build"] == 1


def test_product_info_on_public_and_protected_pages(tmp_path, monkeypatch, production_app, production_console):
    _product_package(tmp_path, issued="2026-12-16")
    monkeypatch.setattr("src.console_release_v1.ROOT", tmp_path)
    client, _, state = app_client(production_console, production_app)
    assert client.get("/health").json()["product_version"] == "2.0.0"
    assert "Metis 2.0.0" in client.get("/login").text
    notes = client.get("/wat-is-nieuw").text
    for value in ("Metis 2.0.0", "819", "a" * 12, "2026-12-16"):
        assert value in notes
    assert login(client, state.workflow_identity_store).status_code == 303
    assert "Metis 2.0.0" in client.get("/").text
    _product_package(tmp_path, number=820)
    assert "Nog niet vastgesteld" in client.get("/wat-is-nieuw").text
    (tmp_path / BUILD_FILE).write_text(json.dumps({"version": "2.0.1", "build": 820, "commit": "a"*40}))
    assert client.get("/health").json()["product_version"] is None


def test_release_notes_bind_tag_and_confirmed_date_to_product():
    today = date(2026, 12, 16)
    definition = {"version": "2.0.0", "changes": ["Eerste", "Tweede"], "release_date": None}
    with pytest.raises(ValueError, match="date_mismatch"):
        release_notes("v2.0.0", definition, today)
    definition["release_date"] = today.isoformat()
    with pytest.raises(ValueError, match="tag_mismatch"):
        release_notes("v2.0.819", definition, today)
    assert release_notes("v2.0.0", definition, today).splitlines() == ["- Eerste", "- Tweede"]
