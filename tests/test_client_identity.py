import pytest
from pydantic import ValidationError

from counselbot.security import ClientQuery


@pytest.mark.parametrize("field", ["role", "matters", "username", "access_roles", "matter_id"])
def test_client_query_rejects_identity_fields(field):
    with pytest.raises(ValidationError):
        ClientQuery.model_validate({"question": "Clause 12.1?", field: "forged"})
