"""An inventory count can match while identities, ownership or parentage are wrong."""

import pytest

from scripts.compare_unity_inventory import InventoryRecord, compare, main


def row(identity="A", **changes):
    # Explicit normalized facts keep the oracle independent from scanner fingerprints and application projections.
    return InventoryRecord(
        identity=identity,
        kind="table",
        parents=["schema"],
        state="active",
        content={"description": None},
        **changes,
    )


def test_equal_totals_do_not_hide_missing_extra_or_duplicate_identities():
    # Missing B and extra C remain separate even when the physical record counts match.
    result = compare([row("A"), row("B")], [row("A"), row("C")])
    assert result["passed"] is False
    assert result["counts"]["missing"] == result["counts"]["extra"] == 1
    duplicate = compare([row()], [row(), row()])
    assert duplicate["passed"] is False
    assert duplicate["counts"]["duplicate_actual"] == 1


@pytest.mark.parametrize(
    "content", [{}, {"description": ""}, {"description": []}, {"description": False}]
)
def test_field_availability_and_content_mismatches_are_exact(content):
    # Provider omission, null, empty and redaction markers must be normalized explicitly rather than collapsed.
    assert (
        compare([row()], [row().model_copy(update={"content": content})])["passed"]
        is False
    )


def test_wrong_parents_state_type_and_identity_continuity_are_separate_facts():
    # Multiple failures for one matched identity do not become several matched Assets.
    expected = row(asset_id=7)
    actual = expected.model_copy(
        update={"parents": ["other"], "state": "missing", "kind": "view", "asset_id": 8}
    )
    counts = compare([expected], [actual])["counts"]
    assert counts["matched_unique"] == 1
    assert all(
        counts[key] == 1
        for key in ["wrong_parents", "wrong_state", "wrong_type", "changed_asset_id"]
    )


def test_unsorted_inventory_fails_explicitly():
    # A malformed export cannot claim equivalence by feeding an invalid merge order.
    with pytest.raises(ValueError, match="sorted"):
        compare([row("B"), row("A")], [row("A"), row("B")])


def test_json_types_redaction_and_meaningful_order_remain_distinct():
    # Content normalization must not equate booleans with integers or sort provider column/dependency arrays.
    for before, after in [
        (True, 1),
        (["A", "B"], ["B", "A"]),
        ({"redacted": True}, None),
    ]:
        expected = row().model_copy(update={"content": {"provider": before}})
        actual = row().model_copy(update={"content": {"provider": after}})
        assert compare([expected], [actual])["passed"] is False


def test_invalid_cli_input_fails_without_echoing_private_payload(
    tmp_path, monkeypatch, capsys
):
    # Malformed exports must not leak their input through a validation traceback.
    expected, actual, output = [
        tmp_path / name for name in ("expected.jsonl", "actual.jsonl", "result.json")
    ]
    expected.write_text('{"private":"do-not-echo-this"}\n')
    actual.write_text("")
    monkeypatch.setattr(
        "sys.argv", ["compare_unity_inventory", str(expected), str(actual), str(output)]
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "do-not-echo-this" not in capsys.readouterr().err
    assert '"passed": false' in output.read_text()
