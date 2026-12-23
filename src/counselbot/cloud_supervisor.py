"""Minimal-environment supervisor for explicit Cloudflare cloud mode."""

from __future__ import annotations

import os
from pathlib import Path

from .demo_supervisor import ChildSpec, supervise


def build_children(
    root: Path,
    token_secret: str,
    demo_password: str,
    account_id: str,
    api_token: str,
) -> tuple[ChildSpec, ChildSpec]:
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
        "COUNSELBOT_MODE": "cloudflare-workers-ai",
        "COUNSELBOT_TOKEN_SECRET": token_secret,
        "COUNSELBOT_CLOUDFLARE_ACCOUNT_ID": account_id,
        "COUNSELBOT_CLOUDFLARE_API_TOKEN": api_token,
    }
    frontend_environment = common | {
        "NPM_CONFIG_CACHE": os.environ["NPM_CONFIG_CACHE"],
        "NEXT_TELEMETRY_DISABLED": "1",
        "COUNSELBOT_LOCAL_DEMO": "true",
        "COUNSELBOT_API_ORIGIN": "http://127.0.0.1:8000",
        "COUNSELBOT_DEMO_PASSWORD": demo_password,
    }
    return (
        ChildSpec(
            "api",
            (
                str(root / ".venv/bin/python"), "-m", "uvicorn",
                "counselbot.cloud_runtime:app", "--host", "127.0.0.1",
                "--port", "8000", "--no-access-log",
            ),
            api_environment,
        ),
        ChildSpec(
            "frontend",
            ("npm", "--prefix", str(root / "frontend"), "start"),
            frontend_environment,
        ),
    )


def _read_handoff(descriptor: int = 9) -> tuple[str, str, str, str]:
    data = bytearray()
    while chunk := os.read(descriptor, 4096):
        data.extend(chunk)
    os.close(descriptor)
    parts = bytes(data).split(b"\0")
    if len(parts) != 5 or parts[-1] != b"":
        raise RuntimeError("invalid secret handoff")
    values = tuple(part.decode("utf-8") for part in parts[:4])
    if len(values[0]) < 32:
        raise RuntimeError("invalid secret handoff")
    return values  # type: ignore[return-value]


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    children = build_children(root, *_read_handoff())
    print("CounselBot synthetic cloud mode: http://127.0.0.1:3000", flush=True)
    return supervise(children)


if __name__ == "__main__":
    raise SystemExit(main())
