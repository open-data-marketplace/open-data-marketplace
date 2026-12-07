"""Source setup pages use the worker's decisions and retained-Asset impact evidence."""

from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import get_policy, preview, save_draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import scan
from tests.source_systems.test_scan_policy_mysql import world as world


def test_review_counts_filters_rule_matches_and_retained_asset_impacts(world):
    # A real metadata scan establishes inventory and existing identities for publication review.
    db, _factory, admin, source, domains = world
    scan(world)
    record = save_draft(
        db,
        admin,
        source.id,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Keep finance out",
                    kind="database",
                    pattern="finance",
                    action="exclude",
                )
            ],
            domain_rules=[
                DomainRuleInput(
                    name="Finance governance",
                    kind="database",
                    pattern="fin*",
                    match="glob",
                    action="domain",
                    domain_id=domains[1].id,
                )
            ],
        ),
    )
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        path = f"/source-systems/{source.id}/scan-policies/{record.id}"
        root = client.get(path + "/containers?parent_id=0&limit=1").json()
        assert root["summary"]["excluded"] == 1
        assert root["items"][0]["state"] == "excluded"
        assert root["items"][0]["decision"]["domain_id"] == domains[1].id
        # Domain choices never defeat scan exclusions; filters retain global summary counts.
        filtered = client.get(path + "/containers?status=included").json()
        assert filtered["total"] == 0 and filtered["summary"] == root["summary"]
        assert client.get(path + "/containers?search=FINANCE").json()["total"] == 1
        matches = client.get(path + "/rule-matches?category=domain&index=0").json()
        assert matches["total"] == 1 and not matches["items"][0]["decision"]["eligible"]
        assert (
            client.get(path + "/rule-matches?category=scope&index=5").status_code == 422
        )
        review = client.post(path + "/preview").json()
        assert review["new_assets"] is None and review["leaving_assets"] == 2
        leaving = client.get(path + "/impacts?category=leaving_scope&limit=1").json()
        assert leaving["total"] == 2 and len(leaving["items"]) == 1
        changes = client.get(path + "/impacts?category=domain_changes").json()
        assert changes["total"] == 2
        assert changes["items"][0]["new_domain_id"] == domains[1].id
        # Read-only pagination and testing do not invalidate a reviewed policy.
        assert (
            preview(db, source, get_policy(db, source.id, record.id)).token
            == review["token"]
        )
    finally:
        app.dependency_overrides.clear()


def test_pending_review_is_excluded_and_differs_from_incomplete_enumeration(world):
    # An undecided container needs review even after its name was successfully enumerated.
    from sqlalchemy import select

    from app.source_systems.scan_model import DiscoveredContainer
    from app.source_systems.scan_review import container_decisions

    db, _factory, admin, source, _domains = world
    scan(world)
    record = save_draft(
        db, admin, source.id, PolicyInput(default_scan_action="exclude")
    )
    page = container_decisions(db, source, get_policy(db, source.id, record.id))
    assert page.summary.pending == 1 and page.summary.excluded == 0
    assert page.items[0].state == "pending" and page.items[0].pending_reason == "review"
    assert not page.items[0].decision.eligible
    assert "Excluded by default" in page.items[0].decision.explanation[-1]
    record = save_draft(
        db,
        admin,
        source.id,
        PolicyInput(
            default_scan_action="exclude",
            scope_rules=[
                ScopeRuleInput(
                    name="Exclude finance",
                    kind="database",
                    pattern="finance",
                    action="exclude",
                )
            ],
        ),
        record.id,
        record.revision,
    )
    assert (
        container_decisions(db, source, get_policy(db, source.id, record.id))
        .items[0]
        .state
        == "excluded"
    )
    record = save_draft(
        db,
        admin,
        source.id,
        PolicyInput(default_scan_action="include"),
        record.id,
        record.revision,
    )
    container = db.scalar(
        select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == source.id,
            DiscoveredContainer.kind == "database",
        )
    )
    assert container is not None
    container.enumeration_complete = False
    db.flush()
    pending = container_decisions(
        db, source, get_policy(db, source.id, record.id)
    ).items[0]
    assert pending.pending_reason == "enumeration" and pending.decision.eligible


def test_discard_draft_requires_revision_and_preserves_active_policy_and_assets(world):
    # Discard removes only a disposable draft, never scan evidence or published history.
    db, _factory, admin, source, _domains = world
    scan(world)
    active = source.active_scan_policy_id
    record = save_draft(
        db, admin, source.id, PolicyInput(default_scan_action="exclude")
    )
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        path = f"/source-systems/{source.id}/scan-policies"
        assert (
            client.delete(
                f"{path}/{record.id}?revision={record.revision + 1}"
            ).status_code
            == 409
        )
        assert client.delete(f"{path}/{active}?revision=1").status_code == 409
        assert (
            client.delete(f"{path}/{record.id}?revision={record.revision}").status_code
            == 204
        )
        assert all(row["id"] != record.id for row in client.get(path).json())
        db.refresh(source)
        assert source.active_scan_policy_id == active
    finally:
        app.dependency_overrides.clear()


def test_source_relationship_aliases_respect_scan_eligibility_on_mysql(world):
    # Both ends of a containment edge use Asset aliases; eligibility must target those aliases.
    from app.source_systems.browser_service import list_source_relationships
    from app.source_systems.scan_service import publish

    db, _factory, admin, source, _domains = world
    scan(world)
    assert list_source_relationships(source.id, db, admin).total == 1
    record = save_draft(
        db,
        admin,
        source.id,
        PolicyInput(
            scope_rules=[
                ScopeRuleInput(
                    name="Exclude finance",
                    kind="database",
                    pattern="finance",
                    action="exclude",
                )
            ]
        ),
    )
    publish(
        db,
        admin,
        source.id,
        record.id,
        preview(db, source, get_policy(db, source.id, record.id)).token,
        False,
    )
    assert list_source_relationships(source.id, db, admin).total == 0
