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
        ("sharing.mjs", "human_annotation_sharing.mjs"),
        ("editor.js", "human_annotation_editor.js"),
        ("finish.js", "annotation_finish.js"),
        ("contents-confirm.js", "human_annotation_contents_confirm.js"),
        ("tree.js", "human_annotation_tree.js"),
        ("build.js", "human_annotation_build_status.js"),
        ("source-status.js", "human_annotation_source_status.js"),
    ):
        body = (directory / filename).read_bytes()
        if name == "editor.js":
            # A change in either dependency must invalidate the importing module.
            for dependency in ("binding.mjs", "sharing.mjs"):
                body = body.replace(f"'/annotations/{dependency}'".encode(), repr(urls[dependency]).encode())
        digest = sha256(body).hexdigest()
        urls[name] = f"/annotations/assets/{digest}/{name}"
        bodies[(digest, name)] = body
    return urls, bodies


def install_annotation_scripts(app, require):
    urls, bodies = annotation_scripts(Path(__file__).parent)

    @app.get("/annotations/sharing.mjs")
    def sharing_script(request: Request):
        require(request)
        return Response(Path(__file__).with_name("human_annotation_sharing.mjs").read_bytes(),
                        media_type="text/javascript", headers={"Cache-Control": "no-store"})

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
