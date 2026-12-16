from contextlib import contextmanager
import statistics
import time

import psycopg
from psycopg.conninfo import conninfo_to_dict
from tests.postgres_support import database, install_schema


def probe(connection, dsn):
    connection.execute("INSERT INTO workflow.topics(topic_id,identity_key,display_name) VALUES ('probe','probe','Probe')")
    with psycopg.connect(dsn) as observer:
        return observer.execute("SELECT count(*) FROM workflow.topics WHERE topic_id='probe'").fetchone()[0] == 1


@contextmanager
def committed(dsn):
    with psycopg.connect(dsn, autocommit=True) as con:
        yield con


def measure(dsn, repeats):
    rows = {}
    with database(dsn) as template:
        start = time.perf_counter()
        install_schema(template.dsn)
        schema_seconds = time.perf_counter() - start
        name = conninfo_to_dict(template.dsn)["dbname"]
        for method in ("schema", "template", "rollback"):
            samples, visible = [], []
            for _ in range(repeats):
                start = time.perf_counter()
                if method == "rollback":
                    with psycopg.connect(template.dsn) as con:
                        visible.append(probe(con, template.dsn))
                        con.rollback()
                else:
                    with database(dsn, template=name if method == "template" else "template0") as config:
                        if method == "schema":
                            install_schema(config.dsn)
                        with committed(config.dsn) as con:
                            visible.append(probe(con, config.dsn))
                samples.append(time.perf_counter() - start)
            rows[method] = dict(repeats=len(samples), median_seconds=round(statistics.median(samples), 6),
                                total_seconds=round(sum(samples), 6), independent_commit_visible=all(visible))
    return schema_seconds, rows
