"""Command-line entry point for ZIP and container release stamps."""
import argparse
from pathlib import Path

from src.console_release_stamp_v1 import stamp_release


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    stamp_release(args.source, args.target, args.commit)
