"""Explicit Cloudflare Workers AI composition over synthetic assignment data."""

from __future__ import annotations

import os
from pathlib import Path

from .answers import AnswerService
from .api import AppSettings, UserStore, _resource_close_failures, create_app
from .cloudflare_ai import (
    CloudflareConfig,
    CloudflareGenerationProvider,
    CloudflareSQLAnswerFormatter,
    CloudflareSQLGenerationProvider,
    CloudflareWorkersAIClient,
)
from .retrieval import ModelCacheUnavailable, open_retriever
from .sql_rag import SQLServiceFactory


def create_cloud_app(project_root: Path | None = None, *, client=None):
    settings = AppSettings.from_env()
    if not settings.cloud_mode or settings.local_demo:
        raise RuntimeError("explicit cloud mode is required")
    config = CloudflareConfig.from_env()
    cloud_client = client or CloudflareWorkersAIClient(config.account_id, config.api_token)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    root = Path(project_root or Path(__file__).resolve().parents[2]).resolve()
    retriever = None
    try:
        try:
            retriever = open_retriever(
                root / "indexes/counselbot_qdrant", local_files_only=True
            )
        except ModelCacheUnavailable as exc:
            raise RuntimeError("cached local inference models are unavailable") from exc
        answer_service = AnswerService(
            retriever, CloudflareGenerationProvider(cloud_client)
        )
        sql_factory = SQLServiceFactory(
            root / "data/veridian_legal_dataset/veridian_legal.db",
            CloudflareSQLGenerationProvider(cloud_client),
            CloudflareSQLAnswerFormatter(cloud_client),
        )
        if not answer_service.is_ready() or not sql_factory.is_ready():
            raise RuntimeError("cloud services failed startup readiness validation")
        app = create_app(
            settings=settings,
            user_store=UserStore.from_seed(
                root / "data/veridian_legal_dataset/users_seed.json"
            ),
            answer_service=answer_service,
            sql_service_factory=sql_factory,
            owned_resources=(retriever,),
        )
    except BaseException as app_error:
        resources = (retriever,) if retriever is not None else ()
        close_failures = _resource_close_failures(resources)
        if close_failures:
            raise BaseExceptionGroup(
                "cloud composition and owned-resource cleanup failures",
                [app_error, *close_failures],
            ) from None
        raise
    app.state.cloud_mode = "cloudflare-workers-ai"
    app.state.cloud_retriever = retriever
    app.state.cloud_answer_service = answer_service
    app.state.cloud_sql_factory = sql_factory
    return app
