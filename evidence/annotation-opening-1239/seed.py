import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from fixture import form, make_source, receive

from tests.postgres_support import database, install_schema
from tests.production_support import production_application

scratch = Path(os.environ["CLICK_DATA"])
out = scratch / "seed"
out.mkdir(exist_ok=True)
assert not (out / "done").exists()
with database(os.environ["METIS_TEST_POSTGRES_DSN"]) as config:
    install_schema(config.dsn)
    app = production_application(out / "console", config)
    c = app.state.operations_kernel

    def account(name):
        return c.create_account(
            username=name,
            password=os.environ["FIXTURE_PASSWORD"],
            roles=("researcher", "reviewer"),
        )["account_id"]

    reader = account("reader")
    worker = account("worker")
    peer = account("witness")
    data = make_source(16, 32, target=True)
    sid = receive(c, reader, peer, data, "Doeldocument")
    meta = form(c, sid, reader, target=True)
    info = {
        "target": sid,
        "reader": reader,
        "worker": worker,
        "peer": peer,
        "meta": meta,
        "source_digest": hashlib.sha256(data).hexdigest(),
    }
    first = receive(c, reader, peer, make_source(1, 4), "Eerste gevormde bron")
    form(c, first, reader, target=False)
    info["formed_sibling"] = first
    for n in (1, 27):
        if n > 1:
            for i in range(26):
                doc = receive(c, reader, peer, make_source(1, 4), f"Gevormd {i:03d}")
                form(c, doc, reader, target=False)
        subprocess.run(
            [
                "pg_dump",
                "--no-owner",
                "--no-privileges",
                "-Fc",
                "-f",
                str(out / f"db-{n}.dump"),
                config.dsn,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        shutil.copytree(c.root, out / f"files-{n}", dirs_exist_ok=True)
        print(
            f"seed gevormde documenten={n} doelblokken={meta['blocks']} secties={meta['sections']}",
            flush=True,
        )
    (out / "manifest.json").write_text(json.dumps(info))
    (out / "done").touch()
