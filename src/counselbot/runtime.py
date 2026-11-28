"""Fail-closed runtime: demo auth is explicit; providers stay unconfigured."""

from pathlib import Path

from .api import AppSettings, UserStore, create_app

_settings = AppSettings.from_env()
_store = None
if _settings.local_demo:
    _seed = Path(__file__).resolve().parents[2] / "data/veridian_legal_dataset/users_seed.json"
    _store = UserStore.from_seed(_seed)

app = create_app(settings=_settings, user_store=_store)
