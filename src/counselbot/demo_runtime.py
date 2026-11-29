"""Explicit local-demo ASGI composition; import fails closed otherwise."""

from .local_demo import create_local_demo_app

app = create_local_demo_app()
