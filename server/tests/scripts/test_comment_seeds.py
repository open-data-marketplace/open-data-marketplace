"""Source-only contracts for meaningful, deterministic demo discussions."""

from collections import Counter
from dataclasses import replace
from unittest.mock import patch

import pytest

from scripts import seed_comments as seeder
from scripts.reference_comments import conversations, validate_conversations


def test_source_plan_coverage_topology_and_history() -> None:
    # Sparse discussions demonstrate collaboration without making every catalogue item look artificially busy.
    validate_conversations()
    plan = conversations()
    assert plan == conversations()
    entities = {(item.entity_type.value, item.scope, item.name) for item in plan}
    assert Counter(kind for kind, _, _ in entities) == dict(
        data_product=6, use_case=14, business_term=50, data_asset=75
    )
    assert Counter(
        item.entity_type.value for item in plan for _ in item.messages
    ) == dict(data_product=27, use_case=34, business_term=80, data_asset=100)
    assert (
        sum(message.parent is None for item in plan for message in item.messages) == 148
    )
    assert (
        sum(
            message.previous_body is not None
            for item in plan
            for message in item.messages
        )
        == 18
    )
    assert (
        sum(message.moderator is not None for item in plan for message in item.messages)
        == 2
    )
    authors = Counter(
        (item.author_domain, message.author)
        for item in plan
        for message in item.messages
    )
    assert len(authors) >= 35
    assert max(authors.values()) < 241 / 5
    for item in plan:
        depths: dict[str, int] = {}
        for message in item.messages:
            depths[message.key] = depths[message.parent] + 1 if message.parent else 0
            assert depths[message.key] <= 3
            assert item.created_at(message) == item.created_at(message)
            assert message.body not in {"Looks good", "Great work"}
            if message.moderator is not None:
                assert any(reply.parent == message.key for reply in item.messages)
                assert item.entity_type.value != "data_asset"


def test_stale_reference_and_invalid_reply_fail_before_persistence() -> None:
    # Missing source definitions and malformed threads must fail instead of silently reducing coverage.
    with patch(
        "scripts.reference_comments.PRODUCT_DIALOGUES",
        {"unknown.product": ("Question?", "Answer.")},
    ):
        with pytest.raises(ValueError, match="Unknown Product"):
            validate_conversations()
    item = conversations()[0]
    malformed = replace(item, messages=(replace(item.messages[0], parent="missing"),))
    with patch("scripts.reference_comments.conversations", return_value=(malformed,)):
        with pytest.raises(ValueError, match="reply order"):
            validate_conversations()


@pytest.mark.parametrize("confirm, database", [(False, "demo"), (True, "production")])
def test_cli_requires_matching_explicit_development_acknowledgement(
    confirm: bool, database: str
) -> None:
    # Refused invocations never open a database session or write demo content.
    arguments = ["seed_comments", "--development-database", database]
    if confirm:
        arguments.append("--confirm")
    with (
        patch("sys.argv", arguments),
        patch.object(seeder, "engine") as engine,
        patch.object(seeder, "SessionLocal") as factory,
    ):
        engine.url.database = "demo"
        with pytest.raises(SystemExit):
            seeder.main()
        factory.assert_not_called()
