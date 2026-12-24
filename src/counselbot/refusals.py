"""Role-level refusals that depend only on the question's wording and the user's role.

Nothing here reads the index, the manifest or the matter list, so a refusal cannot reveal
whether a restricted file or matter exists.
"""

from __future__ import annotations

import re

from .security import ROLE_COLLECTIONS, Collection, Role

_COLLECTION_TOPICS: dict[Collection, re.Pattern[str]] = {
    "litigation": re.compile(
        r"\b(?:litigations?|lawsuits?|settlements?|arbitrations?|tribunals?|court|hearings?"
        r"|legal\s+holds?|limitation\s+periods?|section\s+12a|mediations?)\b", re.IGNORECASE),
    "contracts": re.compile(
        r"\b(?:contracts?|contractual|msa|ndas?|non-disclosure|indemnit(?:y|ies)|clauses?"
        r"|limitation\s+of\s+liability|vendor\s+agreements?)\b", re.IGNORECASE),
    "compliance": re.compile(
        r"\b(?:compliance|insider[\s-]+trading|pre-?clearance|anti-?bribery|bribery|bribes?"
        r"|corruption|dpdp|data\s+protection)\b", re.IGNORECASE),
    "ip": re.compile(
        r"\b(?:intellectual\s+property|patents?|trade\s?marks?|inventions?|inventors?"
        r"|tm-\d+|in\s+\d{6})\b", re.IGNORECASE),
}


def _join(values: list[str]) -> str:
    return values[0] if len(values) == 1 else f"{', '.join(values[:-1])} and {values[-1]}"


def restricted_collections(question: str, role: Role) -> tuple[Collection, ...]:
    """Collections the question asks for by topic that this role can never open."""

    return tuple(sorted(
        name for name, topic in _COLLECTION_TOPICS.items()
        if name not in ROLE_COLLECTIONS[role] and topic.search(question)
    ))


def _refusal(role: Role, subject: str) -> str:
    allowed = sorted(ROLE_COLLECTIONS[role])
    return (
        f"As a {role.replace('_', ' ')}, you don't have access to {subject}. "
        f"I can only answer questions from the {_join(allowed)} collections."
    )


def document_refusal(role: Role, blocked: tuple[Collection, ...]) -> str:
    return _refusal(role, f"{_join(list(blocked))} documents")


def analytics_refusal(role: Role) -> str:
    subject = "litigation case data" if role == "corporate_counsel" else "contract or case analytics"
    return _refusal(role, subject)
