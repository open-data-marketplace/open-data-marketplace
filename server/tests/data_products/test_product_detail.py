"""Historical declaration presentation never invents publication evidence."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.data_products import detail_service as detail
from app.data_products.model import DataProductRelease
from app.data_products.publication_schemas import UiPublicationRequest


@pytest.mark.parametrize(
    "report", [{}, {"valid": True}, {"checks": ["eligible_owner"]}]
)
def test_missing_publication_checks_are_unknown(report):
    # Neither a generic validity bit nor a live owner reference proves a recorded check passed.
    release = DataProductRelease(
        validation_report=report, resolved_references={"owner": {"id": 1}}
    )
    assert {check.status for check in detail.recorded_checks(release)} == {"unknown"}


@pytest.mark.parametrize(
    ("level", "status"),
    [("initial", "initial"), ("major", "new_major"), ("patch", "passed")],
)
def test_initial_and_new_major_are_not_additive_compatibility(level, status):
    # A release baseline receives an honest label rather than an invented additive result.
    release = DataProductRelease(
        validation_report={
            "valid": True,
            "checks": [
                "eligible_owner",
                "exact_authorized_assets",
                "pinned_odps_schema",
                "marketplace_profile",
            ],
            "compatibility": {"level": level},
            "comparison": {
                "permitted": True,
                "interface_compatibility": "catalog_proven",
            },
        }
    )
    assert detail.recorded_checks(release)[-1].status == status
    assert all(
        check.status == "passed" for check in detail.recorded_checks(release)[:-1]
    )


def test_unsuccessful_or_unproven_recorded_checks_never_turn_green():
    # Failure and unknown physical compatibility remain distinguishable from success.
    release = DataProductRelease(
        validation_report={
            "valid": False,
            "checks": ["eligible_owner"],
            "comparison": {"permitted": False, "interface_compatibility": "breaking"},
        }
    )
    assert [check.status for check in detail.recorded_checks(release)] == [
        "unknown",
        "unknown",
        "failed",
        "failed",
    ]
    release.validation_report = {
        "comparison": {"permitted": True, "interface_compatibility": "unproven"}
    }
    assert detail.recorded_checks(release)[-1].status == "unknown"


def test_section_locations_follow_original_text_and_only_actual_sections():
    # Comments and absent schema/provenance remain absent from the navigation rather than synthesized.
    text = "# first comment\r\nname: Portfolio\r\nteam:\r\n  members: []\r\noutputPorts: []\r\nversion: 1.0.0\r\n"
    sections = detail.declaration_sections(text)
    assert [(section.key, section.line) for section in sections] == [
        ("product_details", 2),
        ("ownership", 3),
        ("release_version", 6),
    ]
    assert text.splitlines()[sections[1].line - 1] == "team:"


@pytest.mark.parametrize(
    "text",
    [
        "name: [",
        "team: &group [Alice]\ninfo: *group",
        "#" * (detail.MAX_DOCUMENT_BYTES + 1),
    ],
)
def test_unindexable_release_text_has_no_section_navigation(text):
    # The viewer can still deliver the immutable declaration without reparsing unsupported structures.
    assert detail.declaration_sections(text) == []


def test_no_actor_evidence_never_falls_back_to_owner_or_publisher():
    # Creation identity must be observed, not guessed from another business responsibility.
    db = MagicMock()
    assert detail.actor_identity(db, None, None, {"name": "First publisher"}) is None
    db.get.assert_not_called()


def test_recorded_publisher_snapshot_survives_deleted_actor_account():
    # A removed account must not erase identity explicitly captured at publication.
    db = MagicMock()
    db.get.return_value = None
    actor = detail.actor_identity(
        db, None, None, {"kind": "user", "id": 42, "name": "Recorded Publisher"}
    )
    assert actor is not None and actor.id == 42 and actor.name == "Recorded Publisher"


def test_yaml_authorization_happens_before_reading_evidence(monkeypatch):
    # A forbidden historical declaration cannot be copied or downloaded through the viewer adapter.
    def denied(*_args):
        raise HTTPException(404, "Data product not found")

    monkeypatch.setattr(detail.publishing, "read_release", denied)
    with pytest.raises(HTTPException) as error:
        detail.release_yaml(1, "1.0.0", MagicMock(), MagicMock())
    assert error.value.status_code == 404


def test_shared_ui_service_checks_human_actor_before_catalog_reads():
    # Human-only generation is an application rule, not just a route annotation.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        detail.publishing.ui_declaration(
            1, UiPublicationRequest(version="1.0.0"), db, MagicMock()
        )
    assert error.value.status_code == 403
    db.get.assert_not_called()


@pytest.mark.parametrize(("offset", "limit"), [(-1, 20), (0, 0), (0, 51)])
def test_summary_pages_reject_invalid_pagination_before_selecting_evidence(
    monkeypatch, offset, limit
):
    # Compact reads retain the shared bounded page contract even outside HTTP.
    monkeypatch.setattr(
        detail.publishing, "readable_product", lambda *_args, **_kwargs: MagicMock()
    )
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        detail.list_release_summaries(1, db, MagicMock(), offset=offset, limit=limit)
    assert error.value.status_code == 422
    db.execute.assert_not_called()
