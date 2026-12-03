"""Join the browser's click to its actual server request and export numeric evidence."""

import argparse
import collections
import csv
import itertools
import json
import math
import os
from datetime import datetime
from pathlib import Path
from statistics import median


def diagnostics(path):
    result = {}
    commands = {}
    provider_starts = 0
    for line in path.open():
        provider_starts += int("METIS_PROVIDER start id=" in line)
        kinds = ("request_finished", "processing_claimed", "processing_finished")
        if "metis_diagnostic " not in line or not any(kind in line for kind in kinds):
            continue
        # The production composition can log the diagnostic itself or a JSON log envelope.
        try:
            entry = json.loads(line.split("metis_diagnostic ", 1)[1])
        except ValueError:
            message = json.loads(line)["message"]
            entry = json.loads(message.split("metis_diagnostic ", 1)[1])
        event = entry.get("event")
        if event in ("processing_claimed", "processing_finished"):
            key = entry["snapshot_id"], entry["attempt_id"]
            period = commands.setdefault(key, {})
            assert event not in period
            period[event] = datetime.fromisoformat(entry["timestamp"])
        if event == "request_finished" and entry["route"] == "/annotations":
            result[entry["request_id"]] = entry
    # The browser waits for each worker's completion before registering its successor.
    intervals = []
    for key, period in commands.items():
        if "processing_claimed" in period and "processing_finished" in period:
            duration = (
                period["processing_finished"] - period["processing_claimed"]
            ).total_seconds()
            intervals.append((key[0], round(1000 * duration)))
    return result, intervals, provider_starts


def samples(directory, tag, identities, strict):
    server, worker_intervals, provider_starts = diagnostics(
        directory / (tag + ".server")
    )
    browser = [
        json.loads(line)
        for line in (directory / (tag + ".jsonl")).read_text().splitlines()
        if line
    ]
    config = next(row for row in browser if row["kind"] == "config")
    identity_keys = (
        "sourceDigest",
        "extractionHash",
        "target",
        "anchor",
        "begin",
        "end",
        "quote_hash",
        "sections",
        "totalBlocks",
    )
    identities.add(tuple(config[key] for key in identity_keys))
    assert not config.get("modelConfigured", False)
    assert not provider_starts, f"{tag} recorded an external provider call"
    assert config["initial"]["annotations"] == config["initial"]["generation"] == 3
    trials = [row for row in browser if row["kind"] == "trial"]
    if strict:
        assert len(worker_intervals) == sum(row["busy"] for row in trials), tag
        states = {
            row["state"]: row["counters"] for row in browser if row["kind"] == "stable"
        }
        for mode in {"busy" if row["busy"] else "idle" for row in trials}:
            assert states[mode] == config["initial"], (
                f"{tag} {mode}: source, extractor, builds or annotation set changed"
            )
    intervals = iter(worker_intervals)
    for reading in trials:
        request = server[reading["id"]]
        assert request["method"] == "GET" and request["status"] == 200
        assert reading["anchor_verified"]
        worker_ms = None
        if reading["busy"]:
            assert reading["overlap"] > 0
            worker_snapshot, worker_ms = next(intervals)
            assert worker_snapshot != config["target"]
            if "workerId" in reading:
                assert worker_snapshot == reading["workerId"]
        assets = reading.get("assets")
        starts = [asset["start"] for asset in assets or ()]
        ends = [asset["end"] for asset in assets or ()]
        yield {
            "revisie": "voor" if tag.startswith(("before", "reference")) else "na",
            "gevormd": reading["n"],
            "browsercache": reading["cache"],
            "voorbereiding": "gelijktijdig" if reading["busy"] else "rust",
            "meting": reading["index"] + 1,
            "klik_ms": reading["elapsed"],
            "server_ms": round(request["elapsed_ms"], 3),
            "ttfb_ms": reading["ttfb"],
            "navigatie_ms": reading.get("navigationMs"),
            "editor_gereed_ms": reading.get("usableMs"),
            "bronfocus_ms": reading.get("focusMs"),
            "editorassets": len(assets) if assets is not None else None,
            "module_startverschil_ms": max(starts) - min(starts)
            if len(starts) == 2
            else None,
            "module_overlap_ms": max(0, min(ends) - max(starts))
            if len(starts) == 2
            else None,
            "editorasset_transfer_bytes": sum(a["transferred"] for a in assets)
            if assets is not None
            else None,
            "editorasset_einde_ms_na_navigatie": max(
                (a["end"] for a in assets), default=0
            )
            if assets is not None
            else None,
            "sql": request["db"]["db_queries"],
            "db_connecties": request["db"]["db_connections"],
            "db_verbind_ms": round(request["db"]["db_connect_ms"], 3),
            "db_query_ms": round(request["db"]["db_query_ms"], 3),
            "db_json_bytes": request["db"]["db_json_bytes"],
            "html_bytes": reading["html"],
            "blokken": reading["blocks"],
            "totale_worker_ms": worker_ms,
            "overlap_ms": reading["overlap"] or 0,
            "extractie_overlap_ms": reading["extractOverlap"] or 0,
        }


def summarize(rows):
    cases = collections.defaultdict(list)
    for row in rows:
        cohort = tuple(
            row[key] for key in ("revisie", "gevormd", "browsercache", "voorbereiding")
        )
        cases[cohort].append(row["klik_ms"])
    for cohort, times in cases.items():
        p95 = sorted(times)[math.ceil(len(times) * 0.95) - 1]
        mid = median(times)
        print(
            *cohort,
            len(times),
            mid,
            p95,
            "PASS" if mid <= 1000 and p95 <= 2000 else "FAIL",
            sep=" | ",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tags", nargs="+")
    parser.add_argument(
        "--csv", type=Path, help="Export individual numeric observations"
    )
    parser.add_argument(
        "--require-samples",
        type=int,
        help="Check the full 1/27, cold/warm, idle/concurrent matrix before export",
    )
    args = parser.parse_args()
    directory = Path(os.environ["CLICK_DATA"])
    identities = set()
    rows = [
        row
        for tag in args.tags
        for row in samples(directory, tag, identities, bool(args.require_samples))
    ]
    if len(identities) != 1:
        parser.error("Source, extraction or selection identity differs between runs")
    if not rows:
        parser.error("No measured clicks to report")
    if args.require_samples:
        observed = collections.defaultdict(list)
        for row in rows:
            key = (
                row["revisie"],
                row["gevormd"],
                row["browsercache"],
                row["voorbereiding"],
            )
            observed[key].append(row["meting"])
        versions = {row["revisie"] for row in rows}
        expected = itertools.product(
            versions, (1, 27), ("cold", "warm"), ("rust", "gelijktijdig")
        )
        indices = list(range(1, args.require_samples + 1))
        for key in expected:
            if sorted(observed[key]) != indices:
                parser.error(f"Missing or duplicate sample indices for {key}")
    if args.csv:
        with args.csv.open("w", newline="") as output:
            writer = csv.DictWriter(
                output, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
    summarize(rows)


if __name__ == "__main__":
    main()
