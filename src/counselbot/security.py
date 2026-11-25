"""Server-owned identity and one fail-closed authorization predicate."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

Role = Literal[
    "corporate_counsel",
    "litigation_counsel",
    "compliance_officer",
    "paralegal",
    "general_counsel",
]
Collection = Literal["general", "contracts", "litigation", "compliance", "ip"]
Matter = Literal["NONE", "MTR-017", "MTR-023", "MTR-031", "MTR-044"]
AssignedMatter = Literal["*", "MTR-017", "MTR-023", "MTR-031", "MTR-044"]

ROLE_COLLECTIONS: dict[Role, frozenset[Collection]] = {
    "corporate_counsel": frozenset({"contracts", "ip", "general"}),
    "litigation_counsel": frozenset({"litigation", "ip", "general"}),
    "compliance_officer": frozenset({"compliance", "general"}),
    "paralegal": frozenset({"contracts", "general"}),
    "general_counsel": frozenset({"general", "contracts", "litigation", "compliance", "ip"}),
}


class AccessContext(BaseModel):
    """Immutable identity created only from trusted server-side user data."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    username: str = Field(min_length=1)
    role: Role
    matters: frozenset[AssignedMatter] = frozenset()


class ChunkAccessMetadata(BaseModel):
    """The access-control subset required on every indexed chunk."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    collection: Collection
    access_roles: frozenset[Role] = Field(min_length=1)
    matter_id: Matter

    @field_validator("access_roles", mode="before")
    @classmethod
    def normalize_access_roles(cls, value: object) -> frozenset[object]:
        if not isinstance(value, (list, set, frozenset)):
            raise ValueError("access_roles must be a serialized array or trusted set")
        return frozenset(value)


def is_authorized(
    context: AccessContext,
    metadata: ChunkAccessMetadata | Mapping[str, object],
) -> bool:
    """Return true only when collection, role, and ethical-wall checks all pass."""

    try:
        checked = (
            metadata
            if isinstance(metadata, ChunkAccessMetadata)
            else ChunkAccessMetadata.model_validate(metadata)
        )
    except (ValidationError, TypeError, ValueError):
        return False

    return (
        checked.collection in ROLE_COLLECTIONS.get(context.role, frozenset())
        and context.role in checked.access_roles
        and (
            checked.matter_id == "NONE"
            or "*" in context.matters
            or checked.matter_id in context.matters
        )
    )


class ClientQuery(BaseModel):
    """Non-HTTP request schema proving clients cannot supply identity fields."""

    model_config = ConfigDict(extra="forbid", strict=True)
    question: str = Field(min_length=1)
