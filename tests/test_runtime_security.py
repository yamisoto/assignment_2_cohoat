from __future__ import annotations

import os
import importlib.util
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("probe_local_demo_env", ROOT / "scripts/probe_local_demo_env.py")
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


def test_launcher_is_valid_bash_and_does_not_globally_export_secrets():
    subprocess.run(["bash", "-n", str(ROOT / "scripts/run_local_demo.sh")], check=True)
    source = (ROOT / "scripts/run_local_demo.sh").read_text(encoding="utf-8")
    assert "export COUNSELBOT_TOKEN_SECRET" in source
    assert "export COUNSELBOT_DEMO_PASSWORD" in source
    assert "export COUNSELBOT_TOKEN_SECRET=\"$token_secret\"" in source
    assert "export COUNSELBOT_DEMO_PASSWORD=\"$demo_password\"" in source
    assert source.index("export COUNSELBOT_TOKEN_SECRET") > source.index("spawn_api() (")
    assert source.index("export COUNSELBOT_DEMO_PASSWORD") > source.index("spawn_frontend() (")
    assert "clear_exported_environment" in source
    assert "exec setsid" in source
    assert "kill -TERM -- \"-$frontend_pid\" \"-$api_pid\"" in source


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
