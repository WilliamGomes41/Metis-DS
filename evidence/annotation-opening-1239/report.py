"""Join the browser's click to its actual server request and export numeric evidence."""

import argparse
import collections
import csv
import itertools
import json
import math
import os
from pathlib import Path
from statistics import median


def diagnostics(path):
    result = {}
    for line in path.open():
        if "request_finished" not in line or "metis_diagnostic " not in line:
            continue
        # The production composition can log the diagnostic itself or a JSON log envelope.
        try:
            entry = json.loads(line.split("metis_diagnostic ", 1)[1])
        except ValueError:
            message = json.loads(line)["message"]
            entry = json.loads(message.split("metis_diagnostic ", 1)[1])
        if (
            entry.get("event") == "request_finished"
            and entry["route"] == "/annotations"
        ):
            result[entry["request_id"]] = entry
    return result


def samples(directory, tag):
    server = diagnostics(directory / (tag + ".server"))
    browser = [
        json.loads(line)
        for line in (directory / (tag + ".jsonl")).read_text().splitlines()
        if line
    ]
    for reading in browser:
        if reading["kind"] != "trial":
            continue
        request = server[reading["id"]]
        assert request["method"] == "GET" and request["status"] == 200
        assert reading["anchor_verified"]
        if reading["busy"]:
            assert reading["overlap"] > 0
        yield {
            "revisie": "voor" if tag.startswith(("before", "reference")) else "na",
            "gevormd": reading["n"],
            "browsercache": reading["cache"],
            "voorbereiding": "gelijktijdig" if reading["busy"] else "rust",
            "meting": reading["index"] + 1,
            "klik_ms": reading["elapsed"],
            "server_ms": round(request["elapsed_ms"], 3),
            "ttfb_ms": reading["ttfb"],
            "sql": request["db"]["db_queries"],
            "db_json_bytes": request["db"]["db_json_bytes"],
            "html_bytes": reading["html"],
            "blokken": reading["blocks"],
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
    rows = [row for tag in args.tags for row in samples(directory, tag)]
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
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    summarize(rows)


if __name__ == "__main__":
    main()
