#!/usr/bin/env python3
"""Verify secret isolation on the live API and Next listener processes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _listener_inodes(port: int) -> set[str]:
    encoded = f"{port:04X}"
    inodes: set[str] = set()
    for table in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        for line in table.read_text(encoding="ascii").splitlines()[1:]:
            fields = line.split()
            if fields[1].rsplit(":", 1)[-1] == encoded and fields[3] == "0A":
                inodes.add(fields[9])
    return inodes


def _listener_pids(port: int) -> set[int]:
    inodes = _listener_inodes(port)
    found: set[int] = set()
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            for descriptor in (process / "fd").iterdir():
                if descriptor.readlink().as_posix().removeprefix("socket:[").removesuffix("]") in inodes:
                    found.add(int(process.name))
                    break
        except (FileNotFoundError, PermissionError, OSError):
            continue
    return found


def _environment(pid: int) -> dict[str, bytes]:
    raw = Path(f"/proc/{pid}/environ").read_bytes()
    return {
        name.decode("ascii"): value
        for item in raw.split(b"\0") if b"=" in item
        for name, value in (item.split(b"=", 1),)
    }


def _environment_names(pid: int) -> set[str]:
    return set(_environment(pid))


def _secret_values_in_argv(pid: int, environment: dict[str, bytes]) -> list[str]:
    command = Path(f"/proc/{pid}/cmdline").read_bytes()
    return [
        name for name in ("COUNSELBOT_TOKEN_SECRET", "COUNSELBOT_DEMO_PASSWORD")
        if environment.get(name) and environment[name] in command
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=3000)
    args = parser.parse_args()

    api_pids = _listener_pids(args.api_port)
    frontend_pids = _listener_pids(args.frontend_port)
    if len(api_pids) != 1 or len(frontend_pids) != 1:
        raise SystemExit(f"expected one listener per service, got api={sorted(api_pids)} frontend={sorted(frontend_pids)}")

    api_pid = next(iter(api_pids))
    frontend_pid = next(iter(frontend_pids))
    api_environment = _environment(api_pid)
    frontend_environment = _environment(frontend_pid)
    api_names = set(api_environment)
    frontend_names = set(frontend_environment)
    unrelated = {
        name for name in api_names | frontend_names
        if name.startswith(("OPENAI_", "ANTHROPIC_", "AWS_", "AZURE_", "GOOGLE_"))
        or name in {"SESSION_SECRET", "DATABASE_URL"}
    }
    errors = []
    if "COUNSELBOT_TOKEN_SECRET" not in api_names:
        errors.append("API token secret missing")
    if "COUNSELBOT_DEMO_PASSWORD" in api_names:
        errors.append("API inherited demo password")
    if "COUNSELBOT_DEMO_PASSWORD" not in frontend_names:
        errors.append("frontend demo password missing")
    if "COUNSELBOT_TOKEN_SECRET" in frontend_names:
        errors.append("frontend inherited token secret")
    if unrelated:
        errors.append(f"unrelated provider/session variables inherited: {sorted(unrelated)}")
    argv_leaks = {
        "api": _secret_values_in_argv(api_pid, api_environment),
        "frontend": _secret_values_in_argv(frontend_pid, frontend_environment),
    }
    if any(argv_leaks.values()):
        errors.append(f"secret values present in process argv for: {argv_leaks}")

    print(json.dumps({
        "api_pid": api_pid,
        "frontend_pid": frontend_pid,
        "api_environment_names": sorted(api_names),
        "frontend_environment_names": sorted(frontend_names),
        "errors": errors,
    }, indent=2, sort_keys=True))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
