#!/usr/bin/env python3
"""Verify recursive process-tree secret isolation for the real local launcher."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
APP_SECRET_NAMES = {"COUNSELBOT_TOKEN_SECRET", "COUNSELBOT_DEMO_PASSWORD"}
AMBIENT_SENTINELS = {
    "OPENAI_API_KEY": "ambient-openai-sentinel",
    "AWS_SECRET_ACCESS_KEY": "ambient-aws-sentinel",
    "SESSION_SECRET": "ambient-session-sentinel",
    "DATABASE_URL": "ambient-database-sentinel",
}
TOKEN_VALUE = "probe-token-secret-32-bytes-minimum"
PASSWORD_VALUE = "probe-demo-password"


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
                socket_inode = descriptor.readlink().as_posix()
                if socket_inode.removeprefix("socket:[").removesuffix("]") in inodes:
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
        name for name in APP_SECRET_NAMES
        if environment.get(name) and environment[name] in command
    ]


def _process_parents() -> dict[int, int]:
    parents: dict[int, int] = {}
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            stat = (process / "stat").read_text(encoding="ascii")
            fields = stat[stat.rfind(")") + 2:].split()
            parents[int(process.name)] = int(fields[1])
        except (FileNotFoundError, PermissionError, OSError, ValueError, IndexError):
            continue
    return parents


def _descendants(root_pid: int, parents: dict[int, int]) -> set[int]:
    descendants = {root_pid}
    changed = True
    while changed:
        changed = False
        for pid, parent in parents.items():
            if parent in descendants and pid not in descendants:
                descendants.add(pid)
                changed = True
    return descendants


def _branch_root(pid: int, launcher_pid: int, parents: dict[int, int]) -> int | None:
    current = pid
    while current in parents and parents[current] != launcher_pid:
        current = parents[current]
    return current if parents.get(current) == launcher_pid else None


def _wait_until_ready(launcher: subprocess.Popen[bytes], timeout: float = 120) -> tuple[int, int]:
    deadline = time.monotonic() + timeout
    last_error = "listeners not ready"
    while time.monotonic() < deadline:
        if launcher.poll() is not None:
            raise RuntimeError(f"launcher exited before readiness with {launcher.returncode}")
        api = _listener_pids(8000)
        frontend = _listener_pids(3000)
        if len(api) == len(frontend) == 1:
            try:
                with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2) as response:
                    if response.status != 200:
                        last_error = f"API health returned {response.status}"
                        time.sleep(0.1)
                        continue
                with urllib.request.urlopen("http://127.0.0.1:3000/", timeout=2) as response:
                    if response.status != 200:
                        last_error = f"frontend returned {response.status}"
                        time.sleep(0.1)
                        continue
                return next(iter(api)), next(iter(frontend))
            except Exception as exc:  # readiness retries transient connection/exec races
                last_error = str(exc)
        time.sleep(0.1)
    raise RuntimeError(f"timed out waiting for real launcher: {last_error}")


def _inspect_tree(launcher_pid: int, api_pid: int, frontend_pid: int) -> tuple[set[int], list[str]]:
    parents = _process_parents()
    tree = _descendants(launcher_pid, parents)
    api_root = _branch_root(api_pid, launcher_pid, parents)
    frontend_root = _branch_root(frontend_pid, launcher_pid, parents)
    errors: list[str] = []
    if api_root is None or frontend_root is None or api_root == frontend_root:
        return tree, ["listeners are not in two distinct launcher branches"]

    for pid in sorted(tree):
        try:
            environment = _environment(pid)
            command = Path(f"/proc/{pid}/cmdline").read_bytes()
        except (FileNotFoundError, PermissionError, OSError):
            continue
        names = set(environment)
        ambient = names.intersection(AMBIENT_SENTINELS)
        if ambient:
            errors.append(f"pid {pid} inherited ambient names {sorted(ambient)}")
        app_secrets = names.intersection(APP_SECRET_NAMES)
        secret_value_labels = {
            label for label, expected in (
                ("token", TOKEN_VALUE.encode()), ("password", PASSWORD_VALUE.encode())
            )
            if expected in environment.values()
        }
        if len(app_secrets) > 1 or len(secret_value_labels) > 1:
            errors.append(f"pid {pid} inherited both application secrets")
        if any(value.encode() in command for value in (*AMBIENT_SENTINELS.values(), TOKEN_VALUE, PASSWORD_VALUE)):
            errors.append(f"pid {pid} contains a secret value in argv")

        branch = _branch_root(pid, launcher_pid, parents)
        if pid == launcher_pid:
            if app_secrets or secret_value_labels:
                errors.append("launcher retained an exported application secret")
        elif branch == api_root:
            if app_secrets != {"COUNSELBOT_TOKEN_SECRET"} or secret_value_labels != {"token"}:
                errors.append(f"API branch pid {pid} has wrong application secret isolation")
        elif branch == frontend_root:
            if app_secrets != {"COUNSELBOT_DEMO_PASSWORD"} or secret_value_labels != {"password"}:
                errors.append(f"BFF branch pid {pid} has wrong application secret isolation")
        else:
            errors.append(f"pid {pid} is an unexpected launcher child branch")
    return tree, errors


def _ports_are_free() -> bool:
    return not _listener_pids(3000) and not _listener_pids(8000)


def launch_and_probe() -> dict[str, object]:
    occupied = {port: sorted(_listener_pids(port)) for port in (3000, 8000)}
    occupied = {port: pids for port, pids in occupied.items() if pids}
    if occupied:
        raise RuntimeError(f"official ports occupied before probe; refusing to kill: {occupied}")
    if not (ROOT / "frontend/.next/BUILD_ID").is_file():
        raise RuntimeError("frontend production build is required before the live probe")

    probe_root = Path(tempfile.mkdtemp(prefix="counselbot-env-probe-", dir=os.environ.get("TMPDIR")))
    probe_root.chmod(0o700)
    log_path = probe_root / "launcher.log"
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    environment = dict(os.environ)
    original_tmp = environment.get("TMPDIR", "/opt/data/cache/scratch")
    original_home = environment.get("HOME", str(Path.home()))
    environment.setdefault("FASTEMBED_CACHE_PATH", str(Path(original_tmp) / "fastembed_cache"))
    environment.setdefault("HF_HOME", str(Path(original_home) / ".cache/huggingface"))
    environment.setdefault("NPM_CONFIG_CACHE", str(Path(original_home) / ".npm"))
    environment.update(AMBIENT_SENTINELS)
    environment.update({
        "COUNSELBOT_TOKEN_SECRET": TOKEN_VALUE,
        "COUNSELBOT_DEMO_PASSWORD": PASSWORD_VALUE,
        "TMPDIR": str(probe_root),
    })
    launcher = subprocess.Popen(
        ["bash", str(ROOT / "scripts/run_local_demo.sh")],
        cwd=ROOT,
        env=environment,
        stdout=log_fd,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    os.close(log_fd)
    observed: set[int] = set()
    errors: list[str] = []
    try:
        api_pid, frontend_pid = _wait_until_ready(launcher)
        if list(probe_root.glob("counselbot-launch.*")):
            errors.append("secret handoff path still exists after readiness")
        for _ in range(25):
            tree, snapshot_errors = _inspect_tree(launcher.pid, api_pid, frontend_pid)
            observed.update(tree)
            errors.extend(snapshot_errors)
            time.sleep(0.02)
    finally:
        if launcher.poll() is None:
            launcher.send_signal(signal.SIGTERM)
        try:
            launcher.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(launcher.pid, signal.SIGKILL)
            launcher.wait(timeout=5)

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not _ports_are_free():
        time.sleep(0.05)
    if not _ports_are_free():
        errors.append("official listeners remained after launcher cleanup")
    surviving = sorted(pid for pid in observed if Path(f"/proc/{pid}").exists())
    if surviving:
        errors.append(f"launcher descendants survived cleanup: {surviving}")
    log_bytes = log_path.read_bytes()
    if any(value.encode() in log_bytes for value in (*AMBIENT_SENTINELS.values(), TOKEN_VALUE, PASSWORD_VALUE)):
        errors.append("secret value present in launcher log")
    if list(probe_root.glob("counselbot-launch.*")):
        errors.append("secret handoff path remained after cleanup")

    shutil.rmtree(probe_root)

    return {
        "launcher_pid": launcher.pid,
        "api_pid": api_pid,
        "frontend_pid": frontend_pid,
        "observed_process_count": len(observed),
        "ports_free_after_cleanup": _ports_are_free(),
        "handoff_absent_after_readiness": not list(probe_root.glob("counselbot-launch.*")),
        "errors": sorted(set(errors)),
    }


def inspect_listeners(api_port: int, frontend_port: int) -> dict[str, object]:
    api_pids = _listener_pids(api_port)
    frontend_pids = _listener_pids(frontend_port)
    if len(api_pids) != 1 or len(frontend_pids) != 1:
        raise RuntimeError(
            f"expected one listener per service, got api={sorted(api_pids)} frontend={sorted(frontend_pids)}"
        )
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
    return {
        "api_pid": api_pid,
        "frontend_pid": frontend_pid,
        "api_environment_names": sorted(api_environment),
        "frontend_environment_names": sorted(frontend_environment),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=3000)
    parser.add_argument("--launch", action="store_true", help="launch and recursively probe the real script")
    args = parser.parse_args()
    try:
        report = launch_and_probe() if args.launch else inspect_listeners(args.api_port, args.frontend_port)
    except RuntimeError as exc:
        print(json.dumps({"errors": [str(exc)]}, indent=2, sort_keys=True))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
