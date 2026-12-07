"""Source page ancestry is exact without building unrelated transitive pairs."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import aliased

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.core.database.session import SessionLocal
from app.source_systems import browser_service
from tests.source_systems.test_source_browser_mysql import browser as browser


def legacy_paths(system_id, _roots, *, reverse=False):
    # The former global closure is retained only as a small-fixture equivalence oracle.
    parent, child = aliased(Asset), aliased(Asset)
    edges = (
        select(
            AssetRelationship.source_asset_id.label("ancestor_id"),
            AssetRelationship.target_asset_id.label("descendant_id"),
        )
        .join(AssetRelationshipType)
        .join(parent, parent.id == AssetRelationship.source_asset_id)
        .join(child, child.id == AssetRelationship.target_asset_id)
        .where(
            AssetRelationshipType.code == "contains",
            parent.source_system_id == system_id,
            child.source_system_id == system_id,
        )
        .cte("reference_edges")
    )
    paths = select(edges.c.ancestor_id, edges.c.descendant_id).cte(
        "reference_paths", recursive=True
    )
    return paths.union(
        select(paths.c.ancestor_id, edges.c.descendant_id).join(
            edges, paths.c.descendant_id == edges.c.ancestor_id
        )
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_page_roots_match_independent_cycle_safe_reachability(browser, reverse):
    # Cycles, diamonds and self paths retain exact membership; unrelated roots are never returned.
    _, source, database, _ = browser
    with SessionLocal() as db, db.begin():
        ids = dict(
            db.execute(
                select(Asset.name, Asset.id).where(Asset.source_system_id == source)
            ).all()
        )
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add_all(
            [
                AssetRelationship(
                    source_asset_id=ids["id_00"],
                    target_asset_id=database,
                    relationship_type_id=contains,
                ),
                AssetRelationship(
                    source_asset_id=database,
                    target_asset_id=ids["id_01"],
                    relationship_type_id=contains,
                ),
            ]
        )
    with SessionLocal() as db:
        edges = db.execute(
            text(
                "SELECT r.source_asset_id,r.target_asset_id FROM asset_relationship r "
                "JOIN asset_relationship_type t ON t.id=r.relationship_type_id "
                "JOIN asset p ON p.id=r.source_asset_id JOIN asset c ON c.id=r.target_asset_id "
                "WHERE t.code='contains' AND p.source_system_id=:source AND c.source_system_id=:source "
                "AND p.scan_eligible AND c.scan_eligible"
            ),
            {"source": source},
        ).all()
        roots = [database, ids["id_00"], ids["table_01"]]
        expected = set()
        # A separate Python graph walk is acceptable for this tiny isolated oracle, never the live inventory.
        for root in roots:
            pending = [root]
            seen = set()
            while pending:
                current = pending.pop()
                for parent, child in edges:
                    next_id = parent if reverse else child
                    if (
                        child if reverse else parent
                    ) == current and next_id not in seen:
                        seen.add(next_id)
                        pending.append(next_id)
            expected.update((node, root) if reverse else (root, node) for node in seen)
        paths = browser_service.source_asset_containment(source, roots, reverse=reverse)
        assert set(db.execute(select(paths)).all()) == expected
        assert (
            db.execute(
                select(
                    browser_service.source_asset_containment(
                        source, [], reverse=reverse
                    )
                )
            ).all()
            == []
        )


@pytest.mark.parametrize(
    "parameters",
    [
        {"limit": 1},
        {"limit": 8},
        {"limit": 100, "offset": 8},
        {"asset_type_codes": "column", "search": "id_00"},
        {"search": "absent-zqx"},
        {"asset_type_codes": "table", "container": True},
    ],
)
def test_full_source_page_matches_former_closure(browser, monkeypatch, parameters):
    # Exact totals, counts, hierarchy, attributes and ordering remain identical across page/filter shapes.
    client, source, database, _ = browser
    query = dict(parameters)
    if query.pop("container", False):
        query["container_id"] = database
    path = f"/source-systems/{source}/assets"
    original = client.get(path, params=query)
    assert original.status_code == 200
    monkeypatch.setattr(browser_service, "source_asset_containment", legacy_paths)
    reference = client.get(path, params=query)
    assert reference.status_code == 200
    assert original.json() == reference.json()


def test_other_sources_and_ineligible_bridges_do_not_expand_reachability(browser):
    # A foreign or excluded node cannot bridge source-local visible ancestry, even when manual links exist.
    from app.source_systems.model import SourceSystem

    _, source, database, _ = browser
    with SessionLocal() as db:
        transaction = db.begin()
        try:
            original = db.get(Asset, database)
            assert original is not None
            other = SourceSystem(
                code="isolated_bridge", name="Other source", source_type="mysql"
            )
            db.add(other)
            db.flush()
            foreign = Asset(
                name="foreign",
                asset_type_id=original.asset_type_id,
                source_system_id=other.id,
            )
            hidden = Asset(
                name="excluded",
                asset_type_id=original.asset_type_id,
                source_system_id=source,
                scan_eligible=False,
            )
            target = Asset(
                name="unreachable",
                asset_type_id=original.asset_type_id,
                source_system_id=source,
            )
            db.add_all([foreign, hidden, target])
            db.flush()
            contains = db.scalar(
                select(AssetRelationshipType.id).where(
                    AssetRelationshipType.code == "contains"
                )
            )
            for bridge in (foreign, hidden):
                db.add_all(
                    [
                        AssetRelationship(
                            source_asset_id=database,
                            target_asset_id=bridge.id,
                            relationship_type_id=contains,
                        ),
                        AssetRelationship(
                            source_asset_id=bridge.id,
                            target_asset_id=target.id,
                            relationship_type_id=contains,
                        ),
                    ]
                )
            db.flush()
            # Manual fixture assignment is resolved by ORM listeners; set the isolated exclusion boundary after that resolution.
            db.connection().execute(
                text("UPDATE asset SET scan_eligible=false WHERE id=:id"),
                {"id": hidden.id},
            )
            assert (
                db.scalar(
                    text("SELECT scan_eligible FROM asset WHERE id=:id"),
                    {"id": hidden.id},
                )
                is False
            )
            forward = browser_service.source_asset_containment(source, [database])
            assert target.id not in {child for _, child in db.execute(select(forward))}
            reverse = browser_service.source_asset_containment(
                source, [target.id], reverse=True
            )
            assert db.execute(select(reverse)).all() == []
        finally:
            transaction.rollback()
