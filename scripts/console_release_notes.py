"""Render GitHub release notes from the checked-out, dated product definition."""
import argparse
from datetime import date
import subprocess

from src.console_release_v1 import RELEASE_FILE, ROOT, release_definition


def release_notes(tag, definition, today):
    if "version" not in definition or tag != "v" + definition["version"]:
        raise ValueError("console_release_tag_mismatch")
    if definition["release_date"] != today.isoformat():
        raise ValueError("console_release_date_mismatch")
    return "\n".join("- " + change for change in definition["changes"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("commit")
    args = parser.parse_args()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if args.commit != head:
        parser.error("console_release_commit_mismatch")
    subprocess.run(["git", "diff", "--exit-code", "--quiet", "HEAD", "--", RELEASE_FILE],
                   cwd=ROOT, check=True)
    print(release_notes(args.tag, release_definition(), date.today()))


if __name__ == "__main__":
    main()
