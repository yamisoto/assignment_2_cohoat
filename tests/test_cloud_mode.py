from __future__ import annotations

from pathlib import Path

import pytest

from counselbot.api import AppSettings

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = "0123456789abcdef0123456789abcdef"
TOKEN = "synthetic_test_token_1234567890"
SECRET = "cloud-synthetic-session-secret-32-bytes"


class ReadyClient:
    def __init__(self, ready=True):
        self.ready = ready

    def is_ready(self):
        return self.ready

    def run(self, payload):
        raise AssertionError("readiness must never generate")


class Retriever:
    closed = False

    def is_ready(self):
        return True

    def close(self):
        self.closed = True

    def search(self, *args, **kwargs):
        return ()


def set_cloud_env(monkeypatch):
    monkeypatch.setenv("COUNSELBOT_MODE", "cloudflare-workers-ai")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("COUNSELBOT_CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("COUNSELBOT_CLOUDFLARE_API_TOKEN", TOKEN)


def test_cloud_composition_is_explicit_and_never_uses_local_generation(monkeypatch):
    from counselbot.cloud_mode import create_cloud_app

    set_cloud_env(monkeypatch)
    retriever = Retriever()
    monkeypatch.setattr("counselbot.cloud_mode.open_retriever", lambda *a, **k: retriever)
    app = create_cloud_app(ROOT, client=ReadyClient())

    assert app.state.cloud_mode == "cloudflare-workers-ai"
    assert type(app.state.cloud_answer_service.provider).__name__ == "CloudflareGenerationProvider"
    assert type(app.state.cloud_sql_factory.generator).__name__ == "CloudflareSQLGenerationProvider"
    assert type(app.state.cloud_sql_factory.formatter).__name__ == "CloudflareSQLAnswerFormatter"
    assert not any(type(component).__name__.startswith("Local") for component in (
        app.state.cloud_answer_service.provider,
        app.state.cloud_sql_factory.generator,
        app.state.cloud_sql_factory.formatter,
    ))


def test_cloud_composition_rejects_wrong_mode_before_opening_resources(monkeypatch):
    from counselbot.cloud_mode import create_cloud_app

    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    opened = []
    monkeypatch.setattr("counselbot.cloud_mode.open_retriever", lambda *a, **k: opened.append(True))
    with pytest.raises(RuntimeError, match="explicit cloud mode"):
        create_cloud_app(ROOT, client=ReadyClient())
    assert opened == []


def test_cloud_composition_fails_closed_when_generation_capability_probe_fails(monkeypatch):
    from counselbot.cloud_mode import create_cloud_app

    set_cloud_env(monkeypatch)
    retriever = Retriever()
    monkeypatch.setattr("counselbot.cloud_mode.open_retriever", lambda *a, **k: retriever)
    with pytest.raises(RuntimeError, match="cloud services failed startup readiness validation"):
        create_cloud_app(ROOT, client=ReadyClient(False))
    assert retriever.closed is True


def test_app_settings_distinguish_cloud_from_local(monkeypatch):
    set_cloud_env(monkeypatch)
    settings = AppSettings.from_env()
    assert settings.cloud_mode is True
    assert settings.local_demo is False


def test_cloud_supervisor_credentials_reach_api_child_only(monkeypatch):
    from counselbot.cloud_supervisor import build_children

    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", "/synthetic-home")
    monkeypatch.setenv("TMPDIR", "/synthetic-tmp")
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", "/synthetic-cache")
    monkeypatch.setenv("HF_HOME", "/synthetic-hf")
    monkeypatch.setenv("NPM_CONFIG_CACHE", "/synthetic-npm")
    api, frontend = build_children(ROOT, SECRET, "demo-password", ACCOUNT, TOKEN)
    assert api.environment["COUNSELBOT_CLOUDFLARE_ACCOUNT_ID"] == ACCOUNT
    assert api.environment["COUNSELBOT_CLOUDFLARE_API_TOKEN"] == TOKEN
    assert "COUNSELBOT_CLOUDFLARE_ACCOUNT_ID" not in frontend.environment
    assert "COUNSELBOT_CLOUDFLARE_API_TOKEN" not in frontend.environment
    assert "COUNSELBOT_DEMO_PASSWORD" not in api.environment
    assert frontend.environment["COUNSELBOT_DEMO_PASSWORD"] == "demo-password"
    assert set(api.environment) == {
        "PATH", "HOME", "TMPDIR", "PYTHONPATH", "FASTEMBED_CACHE_PATH", "HF_HOME",
        "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "COUNSELBOT_MODE", "COUNSELBOT_TOKEN_SECRET",
        "COUNSELBOT_CLOUDFLARE_ACCOUNT_ID", "COUNSELBOT_CLOUDFLARE_API_TOKEN",
    }


def test_cloud_launcher_uses_scrubbed_handoff_and_never_weakens_local_launcher():
    import subprocess

    cloud = ROOT / "scripts/run_cloud_mode.sh"
    local = ROOT / "scripts/run_local_demo.sh"
    subprocess.run(["bash", "-n", str(cloud)], check=True)
    source = cloud.read_text(encoding="utf-8")
    assert "exec env -i" in source
    assert "COUNSELBOT_CLOUDFLARE_ACCOUNT_ID" in source
    assert "COUNSELBOT_CLOUDFLARE_API_TOKEN" in source
    assert "-m counselbot.cloud_supervisor" in source
    assert "npm --prefix" not in source
    assert "cloudflare" not in local.read_text(encoding="utf-8").lower()
