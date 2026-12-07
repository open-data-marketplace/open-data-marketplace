from unittest.mock import MagicMock

import pytest

from app.authorization import domain_scope, policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.data_products.model import DataProduct
from app.data_products.review import can_retry_data_product_review
from app.users.model import User


def test_product_role_reference_matches_shared_policy(monkeypatch: pytest.MonkeyPatch):
    # Compare each role with the decisions used by Product writes and publication.
    experience = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Data Products"
    )
    actions = {action.name: action for action in experience.actions}
    product = DataProduct(domain_id=7, data_product_owner_id=2)
    db = MagicMock()
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        assigned_roles = {role.id} if role.scope == "data_domain" else set()
        monkeypatch.setattr(
            domain_scope,
            "has_domain_responsibility",
            lambda _db, _actor, domain_id, roles, assigned_roles=assigned_roles: (
                domain_id == 7 and not assigned_roles.isdisjoint(roles)
            ),
        )
        decisions = {
            policy.can_create_data_product.__name__: policy.can_create_data_product(
                db, actor, product.domain_id
            ),
            policy.can_manage_data_product.__name__: policy.can_manage_data_product(
                db, product, actor
            ),
            policy.can_publish_data_product.__name__: policy.can_publish_data_product(
                db, actor, product.domain_id
            ),
            can_retry_data_product_review.__name__: can_retry_data_product_review(
                actor, product, 3
            ),
        }
        for check in (
            policy.can_certify_data_product,
            policy.can_delete_data_product,
            policy.can_transfer_data_product_ownership,
        ):
            decisions[check.__name__] = check(actor)
        for permission, granted in decisions.items():
            assert granted == (role.id in actions[permission].grants)
        if role.scope == "data_domain":
            assert not policy.can_create_data_product(db, actor, 8)
            assert not policy.can_publish_data_product(db, actor, 8)


def test_product_ownership_and_review_retry_are_separate():
    # An owner, nominee and review submitter receive only their respective record-level grants.
    product = DataProduct(data_product_owner_id=2, pending_data_product_owner_id=3)
    current_owner = User(id=2, role="guest")
    nominee = User(id=3, role="guest")
    submitter = User(id=4, role="guest")
    admin = User(id=5, role="admin")

    assert policy.can_acknowledge_data_product_ownership(product, current_owner)
    assert policy.can_acknowledge_data_product_ownership(product, nominee)
    assert not policy.can_acknowledge_data_product_ownership(product, submitter)
    assert not policy.can_acknowledge_data_product_ownership(product, admin)

    assert can_retry_data_product_review(current_owner, product, submitter.id)
    assert can_retry_data_product_review(submitter, product, submitter.id)
    assert can_retry_data_product_review(admin, product, submitter.id)
    assert not can_retry_data_product_review(nominee, product, submitter.id)
