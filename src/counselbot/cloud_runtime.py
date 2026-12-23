"""ASGI entry point for explicit Cloudflare Workers AI mode."""

from .cloud_mode import create_cloud_app

app = create_cloud_app()
