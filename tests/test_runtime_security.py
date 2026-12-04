from __future__ import annotations

import os
import importlib.util
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("probe_local_demo_env", ROOT / "scripts/probe_local_demo_env.py")
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


@pytest.mark.parametrize("ignored_signal", [signal.SIGINT, signal.SIGTERM])
def test_launcher_refuses_inherited_ignored_termination_signal_before_startup(tmp_path, ignored_signal):
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    launcher = tmp_path / "scripts/run_local_demo.sh"
    launcher.write_bytes((ROOT / "scripts/run_local_demo.sh").read_bytes())
    root_resolution_started = tmp_path / "root-resolution-started"
    supervisor_started = tmp_path / "supervisor-started"
    fake_dirname = tmp_path / "bin/dirname"
    fake_dirname.write_text(
        "#!/usr/bin/env bash\n"
        f"touch {str(root_resolution_started)!r}\n"
        "sleep 0.2\n"
        "printf '%s\\n' \"${1%/*}\"\n",
        encoding="utf-8",
    )
    fake_dirname.chmod(0o700)
    fake_python = tmp_path / ".venv/bin/python"
    fake_python.write_text(
        "#!/usr/bin/env bash\n"
        f"touch {str(supervisor_started)!r}\n"
        "sleep 1\n",
        encoding="utf-8",
    )
    fake_python.chmod(0o700)

    def inherit_ignored_signal():
        signal.signal(ignored_signal, signal.SIG_IGN)

    proc = subprocess.Popen(
        ["bash", str(launcher)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=os.environ
        | {
            "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
            "COUNSELBOT_TOKEN_SECRET": "a" * 32,
            "COUNSELBOT_DEMO_PASSWORD": "demo-test",
        },
        preexec_fn=inherit_ignored_signal,
    )
    proc.send_signal(ignored_signal)
    stdout, stderr = proc.communicate(timeout=5)

    assert proc.returncode != 0
    assert stdout == b""
    assert b"inherited ignored" in stderr
    assert not root_resolution_started.exists()
    assert not supervisor_started.exists()
    assert PROBE._listener_pids(3000) == set()
    assert PROBE._listener_pids(8000) == set()


def test_launcher_blocks_termination_signals_before_python_initialization(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".venv/bin").mkdir(parents=True)
    launcher = tmp_path / "scripts/run_local_demo.sh"
    launcher.write_bytes((ROOT / "scripts/run_local_demo.sh").read_bytes())
    report = tmp_path / "signal-mask.json"
    fake_python = tmp_path / ".venv/bin/python"
    fake_python.write_text(
        "#!/usr/bin/python3\n"
        "import json, signal\n"
        f"open({str(report)!r}, 'w').write(json.dumps(sorted(signal.pthread_sigmask(signal.SIG_BLOCK, []))))\n",
        encoding="utf-8",
    )
    fake_python.chmod(0o700)

    subprocess.run(
        ["bash", str(launcher)],
        check=True,
        env=os.environ
        | {
            "COUNSELBOT_TOKEN_SECRET": "a" * 32,
            "COUNSELBOT_DEMO_PASSWORD": "demo-test",
        },
    )

    blocked = set(json.loads(report.read_text()))
    assert {signal.SIGINT, signal.SIGTERM} <= blocked


def test_launcher_reexecs_scrubbed_into_signal_safe_supervisor():
    subprocess.run(["bash", "-n", str(ROOT / "scripts/run_local_demo.sh")], check=True)
    source = (ROOT / "scripts/run_local_demo.sh").read_text(encoding="utf-8")
    assert "COUNSELBOT_LAUNCH_SCRUBBED" in source
    assert "exec env -i" in source
    assert "printf '%s\\0%s\\0'" in source
    assert "rm -f -- " in source
    assert "rmdir -- " in source
    assert "-m counselbot.demo_supervisor" in source
    assert "setsid env -i" not in source
    assert "frontend_pid" not in source
    assert "api_pid" not in source
    assert not any(line.rstrip().endswith("&") for line in source.splitlines())


def test_startup_signal_race_produces_no_orphans():
    """Adversarially stop the launcher at every plausible startup window and
    confirm no orphan listeners or descendant processes remain."""
    launcher = str(ROOT / "scripts/run_local_demo.sh")

    for attempt in range(50):
        env = os.environ | {
            "COUNSELBOT_TOKEN_SECRET": "a" * 32,
            "COUNSELBOT_DEMO_PASSWORD": "demo-test",
            "FASTEMBED_CACHE_PATH": str(ROOT / "artifacts"),
        }
        proc = subprocess.Popen(
            ["bash", launcher],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=env,
        )
        time.sleep(0.02)
        proc.terminate() if attempt % 2 == 0 else proc.send_signal(2)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait(timeout=2)

        time.sleep(0.05)

        for port in (3000, 8000):
            pids = PROBE._listener_pids(port)
            main_pid = os.getpid()
            for pid in sorted(pids):
                if pid == main_pid:
                    continue
                if pid != main_pid and Path(f"/proc/{pid}").exists():
                    raise AssertionError(
                        f"Attempt {attempt}: orphan {port} listener PID {pid} "
                        f"survived launcher termination"
                    )


def test_real_launcher_scrubs_entire_recursive_process_tree_and_cleans_up():
    report = PROBE.launch_and_probe()
    assert report["errors"] == []
    assert report["observed_process_count"] >= 5
    assert report["handoff_absent_after_readiness"] is True
    assert report["ports_free_after_cleanup"] is True


def test_proc_probe_reads_actual_listener_environment_names(tmp_path):
    program = tmp_path / "listener.py"
    program.write_text(
        "import socket,sys,time\n"
        "s=socket.socket(); s.bind(('127.0.0.1', int(sys.argv[1]))); s.listen()\n"
        "print(s.getsockname()[1], flush=True); time.sleep(30)\n",
        encoding="utf-8",
    )
    environment = {
        "PATH": os.environ["PATH"],
        "COUNSELBOT_TOKEN_SECRET": "probe-secret-not-argv",
    }
    process = subprocess.Popen(
        [sys.executable, str(program), "0"],
        stdout=subprocess.PIPE,
        text=True,
        env=environment,
    )
    try:
        assert process.stdout is not None
        port = int(process.stdout.readline().strip())
        deadline = time.monotonic() + 5
        pids: set[int] = set()
        while time.monotonic() < deadline and not pids:
            pids = PROBE._listener_pids(port)
            time.sleep(0.02)
        assert pids == {process.pid}
        names = PROBE._environment_names(process.pid)
        assert names == {"PATH", "COUNSELBOT_TOKEN_SECRET"}
        environment = PROBE._environment(process.pid)
        assert environment["COUNSELBOT_TOKEN_SECRET"] == b"probe-secret-not-argv"
        assert PROBE._secret_values_in_argv(process.pid, environment) == []
    finally:
        process.terminate()
        process.wait(timeout=5)