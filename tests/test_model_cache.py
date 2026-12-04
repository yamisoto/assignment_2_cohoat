from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from counselbot.model_cache import (
    MODEL_SPECS,
    provision_model_cache,
    verify_model_cache,
)


def fixture_path(spec) -> str:
    return f"models/{spec.purpose}/model.bin"


def test_provisioning_requires_explicit_network_authorization(tmp_path):
    with pytest.raises(PermissionError, match="--allow-network"):
        provision_model_cache(tmp_path / "cache", allow_network=False)


def test_verification_rejects_symlink_cache_root_before_model_loading(monkeypatch, tmp_path):
    real_cache = tmp_path / "real-cache"
    real_cache.mkdir()
    cache = tmp_path / "cache"
    cache.symlink_to(real_cache, target_is_directory=True)
    loaded = False

    def fake_load(*args, **kwargs):
        nonlocal loaded
        loaded = True

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_load)
    with pytest.raises(RuntimeError, match="cache root must not be a symlink"):
        verify_model_cache(cache)
    assert loaded is False


def test_provisioning_rejects_symlink_cache_root_before_acquisition(monkeypatch, tmp_path):
    real_cache = tmp_path / "real-cache"
    real_cache.mkdir()
    cache = tmp_path / "cache"
    cache.symlink_to(real_cache, target_is_directory=True)
    loaded = False

    def fake_load(*args, **kwargs):
        nonlocal loaded
        loaded = True

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_load)
    with pytest.raises(RuntimeError, match="cache root must not be a symlink"):
        provision_model_cache(cache, allow_network=True)
    assert loaded is False
    assert list(real_cache.iterdir()) == []


def test_cache_operations_restore_callers_environment(monkeypatch, tmp_path):
    cache = tmp_path / "cache"
    original = {
        "FASTEMBED_CACHE_PATH": "caller-cache",
        "HF_HUB_OFFLINE": "caller-hf-setting",
        "TRANSFORMERS_OFFLINE": "caller-transformers-setting",
    }
    for name, value in original.items():
        monkeypatch.setenv(name, value)

    def fake_acquire(spec, *, local_files_only):
        assert os.environ["FASTEMBED_CACHE_PATH"] == str(cache.resolve())
        target = cache / fixture_path(spec)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"model:{spec.identifier}".encode())

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_acquire)

    provision_model_cache(cache, allow_network=True)
    verify_model_cache(cache)

    assert {name: os.environ.get(name) for name in original} == original


def test_provisioning_uses_pinned_models_writes_hash_manifest_and_verifies_offline(monkeypatch, tmp_path):
    cache = tmp_path / "cache"
    calls: list[tuple[str, bool]] = []

    def fake_acquire(spec, *, local_files_only):
        calls.append((spec.identifier, local_files_only))
        target = cache / fixture_path(spec)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"model:{spec.identifier}".encode())

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_acquire)
    manifest_path = provision_model_cache(cache, allow_network=True)

    assert calls == [
        *((spec.identifier, False) for spec in MODEL_SPECS),
        *((spec.identifier, True) for spec in MODEL_SPECS),
    ]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["format"] == "CounselBot FastEmbed cache manifest v1"
    assert manifest["models"] == [spec.as_manifest_record() for spec in MODEL_SPECS]
    assert manifest["files"] == sorted([
        {
            "path": fixture_path(spec),
            "size": len(f"model:{spec.identifier}".encode()),
            "sha256": hashlib.sha256(f"model:{spec.identifier}".encode()).hexdigest(),
        }
        for spec in MODEL_SPECS
    ], key=lambda record: record["path"])

    calls.clear()
    verify_model_cache(cache)
    assert calls == [(spec.identifier, True) for spec in MODEL_SPECS]


def test_cache_verification_fails_before_model_loading_when_file_is_tampered(monkeypatch, tmp_path):
    cache = tmp_path / "cache"

    def fake_acquire(spec, *, local_files_only):
        target = cache / fixture_path(spec)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"model:{spec.identifier}".encode())

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_acquire)
    provision_model_cache(cache, allow_network=True)
    (cache / fixture_path(MODEL_SPECS[0])).write_bytes(b"tampered")

    with pytest.raises(RuntimeError, match="integrity check failed"):
        verify_model_cache(cache)


def test_huggingface_internal_symlinks_are_hashed_but_cache_escape_is_rejected(monkeypatch, tmp_path):
    cache = tmp_path / "cache"

    def fake_acquire(spec, *, local_files_only):
        blob = cache / "blobs" / spec.purpose
        blob.parent.mkdir(parents=True, exist_ok=True)
        blob.write_bytes(f"model:{spec.identifier}".encode())
        link = cache / fixture_path(spec)
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists():
            link.symlink_to(blob)

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_acquire)
    provision_model_cache(cache, allow_network=True)
    verify_model_cache(cache)

    (tmp_path / "outside").write_bytes(b"outside")
    escaping = cache / "escape"
    escaping.symlink_to(tmp_path / "outside")
    with pytest.raises(RuntimeError, match="escape"):
        verify_model_cache(cache)


def test_manifest_must_be_a_regular_file_inside_the_cache(monkeypatch, tmp_path):
    cache = tmp_path / "cache"

    def fake_acquire(spec, *, local_files_only):
        target = cache / fixture_path(spec)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"model:{spec.identifier}".encode())

    monkeypatch.setattr("counselbot.model_cache._load_model", fake_acquire)
    manifest = provision_model_cache(cache, allow_network=True)
    external = tmp_path / "external-manifest.json"
    manifest.replace(external)
    manifest.symlink_to(external)

    with pytest.raises(RuntimeError, match="regular file"):
        verify_model_cache(cache)
