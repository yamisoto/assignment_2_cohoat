#!/usr/bin/env python3
"""Explicitly acquire and integrity-record CounselBot's pinned local models."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from counselbot.model_cache import provision_model_cache, verify_model_cache


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(os.environ.get("FASTEMBED_CACHE_PATH", Path.home() / ".cache/fastembed")),
    )
    parser.add_argument(
        "--allow-network",
        action="store_true",
        help="explicitly authorize FastEmbed/Hugging Face model downloads",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="perform local identity, hash, and offline-load verification only",
    )
    args = parser.parse_args(argv)
    if args.verify_only:
        verify_model_cache(args.cache)
        print(f"verified offline model cache: {args.cache.resolve()}")
        return 0
    manifest = provision_model_cache(args.cache, allow_network=args.allow_network)
    print(f"provisioned and verified model cache: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
