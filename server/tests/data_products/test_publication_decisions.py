"""Release decisions use loaded facts without a database session or principal."""

import pytest
from fastapi import HTTPException

from app.data_products import publication_decisions as decisions
from app.data_products.declaration_errors import DeclarationIssue
from app.data_products.model import DataProduct, DataProductRelease
from app.data_products.publication_schemas import semantic_version
from app.data_products.release_compatibility import compare_release
from tests.data_products.test_product_publications import baseline
from tests.json_assertions import json_list, json_object


def assert_issue(error: HTTPException, status: int, code: str, path: str) -> None:
    # Both publication channels depend on a stable issue and declaration location.
    assert error.status_code == status
    detail = json_object(error.detail)
    assert detail["code"] == code
    assert json_object(json_list(detail["issues"])[0])["path"] == path


@pytest.mark.parametrize(
    "version,previous,family_id,error",
    [
        ("1.0.0", None, None, None),
        ("2.0.0", None, None, "VERSION_PROGRESSION"),
        ("2.0.0", "1.5.0", 7, None),
        ("2.0.0", "1.5.0", None, "TARGET_IDENTITY"),
        ("2.0.0", "1.5.0", 8, "TARGET_IDENTITY"),
        ("3.0.0", "1.5.0", 7, "TARGET_IDENTITY"),
        # Reject the invalid starting version even if the family also differs.
        ("2.1.0", "1.5.0", 8, "VERSION_PROGRESSION"),
        ("2.0.1", "1.5.0", 7, "VERSION_PROGRESSION"),
    ],
)
def test_new_entry(
    version: str, previous: str | None, family_id: int | None, error: str | None
) -> None:
    # A successor must start a new major in the same explicitly selected family.
    predecessor = (
        DataProduct(family_id=7, current_published_version=previous)
        if previous
        else None
    )

    def check() -> None:
        # Apply the same rule to independent and successor entries.
        decisions.require_entry_version(
            semantic_version(version),
            target=None,
            predecessor=predecessor,
            family_id=family_id,
        )

    if error is None:
        check()
    else:
        with pytest.raises(HTTPException) as exc:
            check()
        assert_issue(
            exc.value, 422, error, "/id" if error == "TARGET_IDENTITY" else "/version"
        )


def test_unpublished_entry_cannot_anchor_or_receive_a_new_major() -> None:
    # Identifying the current entry is different from providing a published predecessor.
    entry = DataProduct(family_id=7)
    with pytest.raises(HTTPException) as exc:
        decisions.require_entry_version(
            (2, 0, 0), target=None, predecessor=entry, family_id=7
        )
    assert_issue(exc.value, 422, "TARGET_IDENTITY", "/id")
    with pytest.raises(HTTPException) as exc:
        decisions.require_entry_version(
            (2, 0, 0), target=entry, predecessor=None, family_id=7
        )
    assert_issue(exc.value, 422, "TARGET_IDENTITY", "/version")


@pytest.mark.parametrize(
    "domain,environment,version",
    [
        (2, "catalog", "2.0.0"),
        (1, "other", "2.0.0"),
        (1, "catalog", "2.0.1"),
        (1, "catalog", "3.0.0"),
    ],
)
def test_staged_predecessor_cannot_change_scope_or_skip_a_major(
    domain: int, environment: str, version: str
) -> None:
    # Staging does not waive predecessor checks at publication time.
    target = DataProduct(domain_id=1, predecessor_id=4)
    previous = DataProduct(id=4, domain_id=domain, environment=environment)
    with pytest.raises(HTTPException) as exc:
        decisions.adoption_predecessor(target, [previous], semantic_version(version))
    assert_issue(exc.value, 422, "TARGET_IDENTITY", "/id")


def test_staged_entry_requires_its_named_predecessor_unlike_legacy_adoption() -> None:
    # A missing predecessor must never turn a staged entry into a legacy adoption.
    legacy = DataProduct(id=3, domain_id=1)
    staged = DataProduct(domain_id=1, predecessor_id=4)
    previous = DataProduct(id=4, domain_id=1)
    assert decisions.adoption_predecessor(legacy, [], (1, 0, 0)) is None
    with pytest.raises(HTTPException) as exc:
        decisions.adoption_predecessor(legacy, [], (2, 0, 0))
    assert_issue(exc.value, 422, "VERSION_PROGRESSION", "/version")
    with pytest.raises(HTTPException) as exc:
        decisions.adoption_predecessor(staged, [legacy], (2, 0, 0))
    assert_issue(exc.value, 422, "TARGET_IDENTITY", "/id")
    assert (
        decisions.adoption_predecessor(staged, [legacy, previous], (2, 0, 0))
        is previous
    )


@pytest.mark.parametrize(
    "successor,application,publish,owner,nominee,accepted,error_path",
    [
        (True, True, True, 1, None, False, "/version"),
        (True, True, True, 2, None, False, "/version"),
        (True, True, False, 1, None, False, None),
        (True, False, True, 1, None, False, None),
        (True, False, True, 2, None, False, "/team/members"),
        (False, False, False, 2, None, False, "/team/members"),
        (False, True, False, 2, 2, False, None),
        (False, False, True, 2, 2, False, "/team/members"),
        (False, True, True, 2, 2, True, None),
        (False, True, True, 1, 2, False, None),
    ],
)
def test_release_owner(
    successor: bool,
    application: bool,
    publish: bool,
    owner: int,
    nominee: int | None,
    accepted: bool,
    error_path: str | None,
) -> None:
    # A new major and a change of owner have separate acknowledgement requirements.
    entry = DataProduct(
        data_product_owner_id=1,
        pending_data_product_owner_id=nominee,
        pending_owner_acknowledged=accepted,
    )

    def check() -> None:
        # Successors name a predecessor instead of publishing onto the existing entry.
        decisions.require_release_owner(
            None if successor else entry,
            entry if successor else None,
            owner,
            publish=publish,
            application=application,
        )

    if error_path is None:
        check()
    else:
        with pytest.raises(HTTPException) as exc:
            check()
        assert_issue(exc.value, 409, "OWNER_ACKNOWLEDGEMENT", error_path)


def test_replay_prefers_recorded_comparison_with_legacy_fallback() -> None:
    # Receipts created before comparisons were stored reconstruct only the original baseline.
    receipt = DataProductRelease(
        declaration_sha256="same", schema_snapshot=baseline(), validation_report={}
    )
    initial = decisions.replay_comparison(
        receipt, {}, version="1.0.0", declaration_hash="same"
    )
    assert initial.minimum_version_category == "initial"
    initial.warnings.append(
        DeclarationIssue(code="HISTORICAL", path="/", message="Stored warning")
    )
    receipt.validation_report = {"comparison": initial.model_dump(mode="json")}
    assert (
        decisions.replay_comparison(
            receipt, {}, version="1.0.0", declaration_hash="same"
        )
        == initial
    )


def test_rejection_preserves_ordered_blockers_and_comparison() -> None:
    # The first blocker identifies the failure, but callers need all evidence to repair it.
    report = compare_release(None, baseline(), requested="1.0.0", compared=None)
    decisions.reject_comparison(report)
    report.blockers = [
        DeclarationIssue(code=code, path="/version", message=code)
        for code in ("FIRST", "SECOND")
    ]
    with pytest.raises(HTTPException) as exc:
        decisions.reject_comparison(report)
    assert_issue(exc.value, 422, "FIRST", "/version")
    assert not report.permitted
    detail = json_object(exc.value.detail)
    assert detail["issues"] == [issue.model_dump() for issue in report.blockers]
    assert detail["comparison"] == report.model_dump(mode="json")
