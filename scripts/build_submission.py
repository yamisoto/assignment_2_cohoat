#!/usr/bin/env python3
"""Build the deterministic Phase 8 submission archive and SHA256 sidecar."""

from __future__ import annotations

import argparse
from pathlib import Path

from counselbot.submission import build_submission


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("dist/CounselBot-Phase8-Submission.zip"),
    )
    args = parser.parse_args(argv)
    output = args.output if args.output.is_absolute() else args.root / args.output
    report = build_submission(args.root, output)
    print(f"{report.path} {report.sha256} {report.size} bytes {report.file_count} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
