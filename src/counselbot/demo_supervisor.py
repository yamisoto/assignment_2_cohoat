"""Signal-safe supervisor for the two exact-loopback demo services."""

from __future__ import annotations

import os
import signal
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

_TERMINATION_SIGNALS = frozenset({signal.SIGINT, signal.SIGTERM})


@dataclass(frozen=True)
class ChildSpec:
    name: str
    argv: tuple[str, ...]
    environment: Mapping[str, str]


def _validate_child(spec: ChildSpec) -> None:
    if not spec.argv or not spec.argv[0]:
        raise ValueError("child command is required")
    forbidden = {"0.0.0.0", "::", "[::]"}
    if any(argument in forbidden for argument in spec.argv):
        raise ValueError("demo services must use exact loopback")


def _return_code(status: int) -> int:
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    if os.WIFSIGNALED(status):
        return 128 + os.WTERMSIG(status)
    return 1


def _terminate_groups(pids: Sequence[int], grace_seconds: float) -> None:
    remaining_groups = set(pids)
    unreaped_leaders = set(pids)
    for pid in reversed(pids):
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            remaining_groups.discard(pid)

    deadline = time.monotonic() + grace_seconds
    while remaining_groups and time.monotonic() < deadline:
        for pid in tuple(unreaped_leaders):
            try:
                waited, _ = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                unreaped_leaders.discard(pid)
                continue
            if waited:
                unreaped_leaders.discard(pid)
        for pid in tuple(remaining_groups):
            try:
                os.killpg(pid, 0)
            except ProcessLookupError:
                remaining_groups.discard(pid)
        if remaining_groups:
            time.sleep(0.01)

    for pid in reversed(tuple(remaining_groups)):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    for pid in tuple(unreaped_leaders):
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


def supervise(
    children: Sequence[ChildSpec],
    *,
    poll_interval: float = 0.05,
    shutdown_grace: float = 5.0,
) -> int:
    """Spawn registered process groups while termination signals stay blocked."""
    if not children:
        raise ValueError("at least one child is required")
    for child in children:
        _validate_child(child)

    previous_dispositions = {signum: signal.getsignal(signum) for signum in _TERMINATION_SIGNALS}
    previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, _TERMINATION_SIGNALS)
    pids: list[int] = []
    result = 1
    try:
        for signum in _TERMINATION_SIGNALS:
            signal.signal(signum, signal.SIG_DFL)
        for child in children:
            pid = os.posix_spawnp(
                child.argv[0],
                child.argv,
                dict(child.environment),
                setsid=True,
                setsigdef=_TERMINATION_SIGNALS,
                setsigmask=(),
            )
            pids.append(pid)

        while True:
            for pid in pids:
                try:
                    waited, status = os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    result = 1
                    return result
                if waited:
                    result = _return_code(status)
                    return result
            received = signal.sigtimedwait(_TERMINATION_SIGNALS, poll_interval)
            if received is not None:
                result = 128 + received.si_signo
                return result
    finally:
        _terminate_groups(pids, shutdown_grace)
        for signum, disposition in previous_dispositions.items():
            signal.signal(signum, disposition)
        signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)


def _read_handoff(descriptor: int = 9) -> tuple[str, str]:
    data = bytearray()
    while True:
        chunk = os.read(descriptor, 4096)
        if not chunk:
            break
        data.extend(chunk)
    os.close(descriptor)
    parts = bytes(data).split(b"\0")
    if len(parts) != 3 or parts[-1] != b"":
        raise RuntimeError("invalid secret handoff")
    token_secret, demo_password = (part.decode("utf-8") for part in parts[:2])
    if len(token_secret) < 32:
        raise RuntimeError("COUNSELBOT_TOKEN_SECRET must be at least 32 bytes")
    return token_secret, demo_password


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    token_secret, demo_password = _read_handoff()
    common = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "TMPDIR": os.environ["TMPDIR"],
    }
    api_environment = common | {
        "PYTHONPATH": str(root / "src"),
        "FASTEMBED_CACHE_PATH": os.environ["FASTEMBED_CACHE_PATH"],
        "HF_HOME": os.environ["HF_HOME"],
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "COUNSELBOT_MODE": "local-demo",
        "COUNSELBOT_TOKEN_SECRET": token_secret,
    }
    frontend_environment = common | {
        "NPM_CONFIG_CACHE": os.environ["NPM_CONFIG_CACHE"],
        "NEXT_TELEMETRY_DISABLED": "1",
        "COUNSELBOT_LOCAL_DEMO": "true",
        "COUNSELBOT_API_ORIGIN": "http://127.0.0.1:8000",
        "COUNSELBOT_DEMO_PASSWORD": demo_password,
    }
    children = (
        ChildSpec("api", (str(root / ".venv/bin/counselbot-api"),), api_environment),
        ChildSpec(
            "frontend",
            ("npm", "--prefix", str(root / "frontend"), "start"),
            frontend_environment,
        ),
    )
    print("CounselBot local extractive demo: http://127.0.0.1:3000", flush=True)
    print("API (loopback only): http://127.0.0.1:8000", flush=True)
    return supervise(children)


if __name__ == "__main__":
    raise SystemExit(main())
