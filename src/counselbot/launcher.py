"""Loopback-only CounselBot launcher."""

from __future__ import annotations

import uvicorn


def launch(host: str = "127.0.0.1", port: int = 8000) -> None:
    if host != "127.0.0.1":
        raise ValueError("CounselBot must bind exactly to 127.0.0.1")
    uvicorn.run("counselbot.demo_runtime:app", host=host, port=port, access_log=False)


def main() -> None:
    launch()


if __name__ == "__main__":
    main()
