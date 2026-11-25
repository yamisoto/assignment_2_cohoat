import pytest
from pydantic import ValidationError

from counselbot.security import (
    AccessContext,
    ChunkAccessMetadata,
    ROLE_COLLECTIONS,
    is_authorized,
)


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("corporate_counsel", frozenset({"contracts", "ip", "general"})),
        ("litigation_counsel", frozenset({"litigation", "ip", "general"})),
        ("compliance_officer", frozenset({"compliance", "general"})),
        ("paralegal", frozenset({"contracts", "general"})),
        ("general_counsel", frozenset({"general", "contracts", "litigation", "compliance", "ip"})),
    ],
)
def test_role_collection_map_is_complete(role, expected):
    assert ROLE_COLLECTIONS[role] == expected


def test_access_context_is_immutable_and_rejects_unknown_identity():
    context = AccessContext(username="adv.rao", role="corporate_counsel", matters=frozenset({"MTR-017"}))
    with pytest.raises(ValidationError):
        context.role = "general_counsel"
    with pytest.raises(ValidationError):
        AccessContext(username="x", role="unknown", matters=frozenset())
    with pytest.raises(ValidationError):
        AccessContext(username="x", role="corporate_counsel", matters=frozenset({"MTR-999"}))


@pytest.mark.parametrize(
    ("matters", "matter_id", "expected"),
    [
        (frozenset(), "NONE", True),
        (frozenset(), "MTR-017", False),
        (frozenset({"MTR-017"}), "MTR-017", True),
        (frozenset({"MTR-017", "MTR-031"}), "MTR-031", True),
        (frozenset({"*"}), "MTR-044", True),
    ],
)
def test_authorization_combines_role_and_matter(matters, matter_id, expected):
    context = AccessContext(username="adv.rao", role="corporate_counsel", matters=matters)
    metadata = ChunkAccessMetadata(
        collection="contracts",
        access_roles=frozenset({"corporate_counsel", "general_counsel"}),
        matter_id=matter_id,
    )
    assert is_authorized(context, metadata) is expected


def test_matter_assignment_never_overrides_role_or_collection():
    context = AccessContext(username="para.sneha", role="paralegal", matters=frozenset({"MTR-017"}))
    role_blocked = ChunkAccessMetadata(
        collection="contracts",
        access_roles=frozenset({"corporate_counsel", "general_counsel"}),
        matter_id="MTR-017",
    )
    collection_blocked = ChunkAccessMetadata(
        collection="litigation",
        access_roles=frozenset({"paralegal"}),
        matter_id="MTR-017",
    )
    assert not is_authorized(context, role_blocked)
    assert not is_authorized(context, collection_blocked)


@pytest.mark.parametrize(
    "metadata",
    [
        {},
        {"collection": "contracts", "access_roles": ["corporate_counsel"]},
        {"collection": "unknown", "access_roles": ["corporate_counsel"], "matter_id": "NONE"},
        {"collection": "contracts", "access_roles": ["unknown"], "matter_id": "NONE"},
        {"collection": "contracts", "access_roles": ["corporate_counsel"], "matter_id": "MTR-999"},
    ],
)
def test_unknown_or_missing_chunk_metadata_fails_closed(metadata):
    context = AccessContext(username="adv.rao", role="corporate_counsel", matters=frozenset({"MTR-017"}))
    assert not is_authorized(context, metadata)


def test_serialized_access_role_array_is_canonicalized_and_authorized():
    context = AccessContext(username="adv.rao", role="corporate_counsel", matters=frozenset({"MTR-017"}))
    metadata = ChunkAccessMetadata.model_validate(
        {
            "collection": "contracts",
            "access_roles": ["corporate_counsel", "general_counsel"],
            "matter_id": "MTR-017",
        }
    )

    assert metadata.access_roles == frozenset({"corporate_counsel", "general_counsel"})
    assert is_authorized(context, metadata)


@pytest.mark.parametrize(
    "access_roles",
    ["corporate_counsel", ("corporate_counsel",), {"corporate_counsel": True}, 7],
)
def test_malformed_access_role_container_fails_closed(access_roles):
    context = AccessContext(username="adv.rao", role="corporate_counsel", matters=frozenset())
    metadata = {
        "collection": "contracts",
        "access_roles": access_roles,
        "matter_id": "NONE",
    }

    assert not is_authorized(context, metadata)
