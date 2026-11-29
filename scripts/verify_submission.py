#!/usr/bin/env python3
"""Audit and privately extract a CounselBot submission archive."""

from __future__ import annotations

import argparse
from pathlib import Path

from counselbot.submission import verify_submission


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--extract-to", type=Path)
    args = parser.parse_args(argv)
    report = verify_submission(args.archive, extract_to=args.extract_to)
    print(
        f"verified {report.path} sha256={report.sha256} size={report.size} "
        f"files={report.file_count} extracted={report.extraction_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
