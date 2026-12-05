"""Immutable URLs for the release's document-independent annotation scripts."""
from hashlib import sha256
from pathlib import Path

from fastapi import Request
from fastapi.responses import Response


def annotation_scripts(directory: Path):
    urls = {}
    bodies = {}
    for name, filename in (
        ("binding.mjs", "human_annotation_binding.mjs"),
        ("editor.js", "human_annotation_editor.js"),
        ("contents-confirm.js", "human_annotation_contents_confirm.js"),
        ("tree.js", "human_annotation_tree.js"),
        ("build.js", "human_annotation_build_status.js"),
        ("source-status.js", "human_annotation_source_status.js"),
    ):
        body = (directory / filename).read_bytes()
        if name == "editor.js":
            # Fingerprint the delivered module, including its exact dependency.
            body = body.replace(b"'/annotations/binding.mjs'", repr(urls["binding.mjs"]).encode())
        digest = sha256(body).hexdigest()
        urls[name] = f"/annotations/assets/{digest}/{name}"
        bodies[(digest, name)] = body
    return urls, bodies


def install_annotation_scripts(app, require):
    urls, bodies = annotation_scripts(Path(__file__).parent)

    @app.get("/annotations/assets/{digest}/{name}")
    def versioned_script(request: Request, digest: str, name: str):
        require(request)
        body = bodies.get((digest, name))
        if body is None:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        return Response(body, media_type="text/javascript", headers={
            "Cache-Control": "private, max-age=31536000, immutable",
        })

    return urls
