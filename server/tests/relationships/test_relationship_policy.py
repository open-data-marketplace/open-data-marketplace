import pytest

from app.glossaries.model import Glossary
from app.relationships.policy import can_create_relationship_between


@pytest.mark.parametrize(
    ("same_glossary", "outgoing", "incoming", "expected"),
    [
        (True, False, False, True),
        (True, True, False, True),
        (False, False, False, False),
        (False, True, False, False),
        (False, False, True, False),
        (False, True, True, True),
    ],
)
def test_cross_glossary_relationship_eligibility(
    same_glossary: bool, outgoing: bool, incoming: bool, expected: bool
) -> None:
    source = Glossary(
        id=1,
        name="Source",
        description="",
        domain_id=1,
        glossary_owner_id=1,
        allow_outgoing_cross_glossary_relationships=outgoing,
    )
    target = Glossary(
        id=1 if same_glossary else 2,
        name="Target",
        description="",
        domain_id=1,
        glossary_owner_id=1,
        allow_incoming_cross_glossary_relationships=incoming,
    )

    assert can_create_relationship_between(source, target) is expected
