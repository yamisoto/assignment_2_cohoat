from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from counselbot.demo_supervisor import ChildSpec, supervise


def _process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_inherited_ignored_sigint_still_terminates_and_reaps_registered_groups(tmp_path):
    child_program = (
        'printf "%s\\n" "$$" > "$1"; '
        "if trap -p INT | grep -q \"''\"; then echo ignored; else echo default; fi >> \"$1\"; "
        "exec sleep 30"
    )
    supervisor_program = (
        "import signal,sys; "
        "from counselbot.demo_supervisor import ChildSpec, supervise; "
        "signal.signal(signal.SIGINT, signal.SIG_IGN); "
        "raise SystemExit(supervise(("
        "ChildSpec('one', ('bash', '-c', sys.argv[1], 'child', sys.argv[2]), {}),"
        "ChildSpec('two', ('bash', '-c', sys.argv[1], 'child', sys.argv[3]), {}))))"
    )
    markers = (tmp_path / "one.pid", tmp_path / "two.pid")
    process = subprocess.Popen(
        [sys.executable, "-c", supervisor_program, child_program, *(str(marker) for marker in markers)],
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
    )
    child_pids: list[int] = []
    dispositions: list[str] = []
    records: list[list[str]] = []
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(f"supervisor exited during startup with {process.returncode}")
            records = [marker.read_text().splitlines() if marker.exists() else [] for marker in markers]
            if all(len(record) == 2 for record in records):
                break
            time.sleep(0.01)
        assert all(len(record) == 2 for record in records), "both child groups must be registered"
        child_pids = [int(record[0]) for record in records]
        dispositions = [record[1] for record in records]

        process.send_signal(signal.SIGINT)

        assert process.wait(timeout=2) == 128 + signal.SIGINT
        assert not any(_process_exists(pid) for pid in child_pids)
        assert dispositions == ["default", "default"]
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
        for pid in child_pids:
            if _process_exists(pid):
                os.killpg(pid, signal.SIGKILL)


def test_supervisor_blocks_termination_signals_until_both_process_groups_are_registered(monkeypatch, tmp_path):
    events: list[tuple[object, ...]] = []
    pids = iter((41001, 41002))
    wait_calls = 0

    def fake_mask(how, signals):
        events.append(("mask", how, frozenset(signals)))
        return set()

    def fake_spawn(path, argv, env, **kwargs):
        pid = next(pids)
        events.append(("spawn", pid, path, tuple(argv), dict(env), kwargs))
        return pid

    def fake_waitpid(pid, options):
        nonlocal wait_calls
        wait_calls += 1
        if wait_calls <= 2:
            return (0, 0)
        if wait_calls == 3:
            return (41001, 0)
        raise ChildProcessError

    monkeypatch.setattr(signal, "pthread_sigmask", fake_mask)
    monkeypatch.setattr(signal, "sigtimedwait", lambda signals, timeout: None)
    monkeypatch.setattr(os, "posix_spawnp", fake_spawn)
    monkeypatch.setattr(os, "waitpid", fake_waitpid)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: events.append(("killpg", pid, sig)))

    result = supervise(
        (
            ChildSpec("api", ("api-command",), {"ONLY_API": "1"}),
            ChildSpec("frontend", ("frontend-command",), {"ONLY_FRONTEND": "1"}),
        ),
        poll_interval=0,
    )

    assert result == 0
    assert events[0] == (
        "mask",
        signal.SIG_BLOCK,
        frozenset({signal.SIGINT, signal.SIGTERM}),
    )
    spawns = [event for event in events if event[0] == "spawn"]
    assert [event[1] for event in spawns] == [41001, 41002]
    assert all(event[-1]["setsid"] is True for event in spawns)
    assert spawns[0][4] == {"ONLY_API": "1"}
    assert spawns[1][4] == {"ONLY_FRONTEND": "1"}
    assert not any(event[0] == "mask" and event[1] == signal.SIG_UNBLOCK for event in events)
    assert ("killpg", 41002, signal.SIGTERM) in events
    assert ("killpg", 41001, signal.SIGTERM) in events


def test_supervisor_rejects_non_loopback_child_configuration():
    with pytest.raises(ValueError, match="exact loopback"):
        supervise((ChildSpec("bad", ("server", "--host", "0.0.0.0"), {}),))
