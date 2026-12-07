from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database import model_registry  # noqa: F401
from app.data_products import service as data_product_service
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.data_products.term_membership import require_term_domain
from app.glossaries.model import Glossary
from app.relationships import lifecycle
from app.users.model import User


def make_link(
    *, state: str, pending_retirement: bool = False, retired_revision_id=None
):
    return DataProductBusinessTerm(
        id=17,
        data_product_id=30,
        business_term_id=11,
        state=state,
        pending_retirement=pending_retirement,
        introduced_revision_id=12 if state != "draft" else None,
        retired_revision_id=retired_revision_id,
        created_by_user_id=2,
        updated_by_user_id=2,
        row_version=1,
    )


def test_publish_lifecycle_publishes_and_retires_product_term_links(
    monkeypatch,
) -> None:
    draft = make_link(state="draft")
    pending = make_link(state="published", pending_retirement=True)
    unchanged = make_link(state="published")
    db = MagicMock()
    db.scalars.return_value = [draft, pending, unchanged]
    monkeypatch.setattr(lifecycle.repository, "subject_relationships", lambda *_: [])
    # Existing lifecycle cases use valid governance; only newly published links need rechecking.
    domain_check = MagicMock()
    monkeypatch.setattr(lifecycle, "require_term_domain", domain_check)

    lifecycle.publish_changes(
        db,
        BusinessTerm(id=11),
        BusinessTermRevision(id=22),
        actor_id=2,
    )

    assert draft.state == "published"
    assert draft.introduced_revision_id == 22
    assert draft.row_version == 2
    assert pending.state == "retired"
    assert pending.pending_retirement is False
    assert pending.retired_revision_id == 22
    assert unchanged.state == "published"
    assert unchanged.row_version == 1
    db.flush.assert_called_once()
    domain_check.assert_called_once()


def test_discard_lifecycle_removes_new_links_and_restores_retired_links(
    monkeypatch,
) -> None:
    new_draft = make_link(state="draft")
    reactivation = make_link(state="draft", retired_revision_id=19)
    pending = make_link(state="published", pending_retirement=True)
    db = MagicMock()
    db.scalars.return_value = [new_draft, reactivation, pending]
    monkeypatch.setattr(lifecycle.repository, "subject_relationships", lambda *_: [])

    lifecycle.discard_changes(db, term_id=11, actor_id=2)

    db.delete.assert_called_once_with(new_draft)
    assert reactivation.state == "retired"
    assert reactivation.retired_revision_id == 19
    assert pending.pending_retirement is False
    assert pending.row_version == 2
    # Discard flushes relationship reservations before restoring Product links.
    assert db.flush.call_count == 2


def test_link_business_term_creates_a_draft_on_stable_term_identity(
    monkeypatch,
) -> None:
    product = DataProduct(id=30, domain_id=10)
    term = BusinessTerm(
        id=11,
        name="Customer",
        definition="A customer.",
        glossary_id=4,
    )
    actor = User(id=2)
    db = MagicMock()
    db.get.side_effect = lambda model, *_args, **_kwargs: (
        Glossary(id=4, domain_id=10) if model is Glossary else product
    )
    db.scalar.return_value = None
    db.flush.side_effect = lambda: setattr(db.add.call_args.args[0], "id", 17)
    monkeypatch.setattr(
        data_product_service,
        "_load_managed_link_context",
        lambda *_, **__: (product, term),
    )
    ensure_revision = MagicMock()
    monkeypatch.setattr(
        data_product_service.business_term_service,
        "ensure_working_revision",
        ensure_revision,
    )

    response, created = data_product_service.link_business_term(30, 11, db, actor)

    assert created is True
    assert response.id == 17
    assert response.data_product_id == 30
    assert response.business_term_id == 11
    assert response.business_term_name == "Customer"
    assert response.state == "draft"
    assert response.introduced_revision_id is None
    ensure_revision.assert_called_once()
    db.commit.assert_called_once()


@pytest.mark.parametrize("product_domain", [10, 20])
def test_term_domain_guard_uses_locked_current_governance(product_domain):
    # Administrator privileges cannot replace the exact Product and Glossary domain match.
    db = MagicMock()
    db.get.side_effect = [
        Glossary(id=4, domain_id=10),
        DataProduct(id=30, domain_id=product_domain),
    ]
    if product_domain == 10:
        require_term_domain(db, BusinessTerm(id=11, glossary_id=4), 30)
    else:
        with pytest.raises(HTTPException) as error:
            require_term_domain(db, BusinessTerm(id=11, glossary_id=4), 30)
        assert error.value.status_code == 422
    assert all(call.kwargs["with_for_update"] for call in db.get.call_args_list)
