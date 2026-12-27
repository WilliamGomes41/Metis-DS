"""Release control evidence for #1200: authenticated, immutable script contents."""
from hashlib import sha256
from pathlib import Path
from shutil import copy
import re

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from src.vorming import human_annotation_scripts as scripts

pytestmark = [
    pytest.mark.release_control_scope_belofte, pytest.mark.release_control_releasebewijs,
    pytest.mark.release_control_toegang, pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_slop,
]


def test_version_change_and_rollback_keep_exact_module_pairs(tmp_path, monkeypatch):
    _check_module_pair(tmp_path, monkeypatch, "binding.mjs")


def test_version_change_and_rollback_keep_exact_sharing_module(tmp_path, monkeypatch):
    _check_module_pair(tmp_path, monkeypatch, "sharing.mjs")


def _copy_release(tmp_path):
    root = Path(scripts.__file__).parent
    for name in ("editor.js", "binding.mjs", "sharing.mjs", "contents_confirm.js", "tree.js", "build_status.js",
                 "source_status.js"):
        copy(root / ("human_annotation_" + name), tmp_path)
    copy(root / "annotation_finish.js", tmp_path)


def test_finish_release_changes_only_its_own_asset(tmp_path):
    _copy_release(tmp_path)
    old_urls, old_bodies = scripts.annotation_scripts(tmp_path)
    finish = tmp_path / "annotation_finish.js"
    original = finish.read_bytes()
    finish.write_bytes(original + b"\n// next release\n")
    new_urls, new_bodies = scripts.annotation_scripts(tmp_path)
    assert {name for name in old_urls if old_urls[name] != new_urls[name]} == {"finish.js"}
    assert (sha256(original).hexdigest(), "finish.js") not in new_bodies
    finish.write_bytes(original)
    assert scripts.annotation_scripts(tmp_path) == (old_urls, old_bodies)


def _check_module_pair(tmp_path, monkeypatch, dependency):
    _copy_release(tmp_path)
    monkeypatch.setattr(scripts, "__file__", str(tmp_path / "scripts.py"))

    def require(request: Request):
        if not request.headers.get("Authorization"):
            raise HTTPException(status_code=401)

    def deploy():
        app = FastAPI()
        urls = scripts.install_annotation_scripts(app, require)
        return TestClient(app), urls

    old, old_urls = deploy()
    module = tmp_path / ("human_annotation_" + dependency)
    module.write_bytes(module.read_bytes() + b"\n// next release\n")
    new, new_urls = deploy()
    auth = {"Authorization": "fixture"}
    for client, urls in ((old, old_urls), (new, new_urls)):
        assert set(urls) == {"editor.js", "binding.mjs", "sharing.mjs", "tree.js", "build.js",
                             "contents-confirm.js", "source-status.js", "finish.js"}
        for name, url in urls.items():
            assert client.get(url).status_code == 401
            wrong = client.get(f"/annotations/assets/{'0' * 64}/{name}", headers=auth)
            assert wrong.status_code == 404 and wrong.headers["cache-control"] == "no-store"
            response = client.get(url, headers=auth)
            assert response.status_code == 200
            assert url == f"/annotations/assets/{sha256(response.content).hexdigest()}/{name}"
            assert response.headers["cache-control"] == "private, max-age=31536000, immutable"
        editor = client.get(urls["editor.js"], headers=auth).text
        imports = re.findall(r"import .*? from '([^']+)'", editor)
        assert set(imports) == {urls["binding.mjs"], urls["sharing.mjs"]}

    for name in (dependency, "editor.js"):
        for client, stale_url in ((new, old_urls[name]), (old, new_urls[name])):
            mismatch = client.get(stale_url, headers=auth)
            assert mismatch.status_code == 404
            assert mismatch.headers["cache-control"] == "no-store"
    for name in ("contents-confirm.js", "tree.js", "build.js", "finish.js"):
        assert old_urls[name] == new_urls[name]
