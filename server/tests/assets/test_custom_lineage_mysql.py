"""Custom lineage resolves and persists against an isolated real MySQL catalogue."""

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.lineage_access import LineageSourceScope
from app.assets.lineage_import_schemas import (
    LineageImportRequest,
    ManualLineageRequest,
    ManualRelation,
)
from app.assets.lineage_import_service import (
    import_lineage,
    manual_lineage,
    validate_import,
)
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import engine
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


def seed(db):
    # Use unique technical keys so tests coexist with other isolated catalogue fixtures.
    key = uuid4().hex
    user = User(username=f"lineage-{key}", password="unused", email="", role="admin")
    source = SourceSystem(
        code=f"lineage-{key}", name=f"Lineage {key}", source_type="mysql"
    )
    asset_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert asset_type
    db.add_all([user, source])
    db.flush()
    assets = [
        Asset(
            name=name,
            asset_type_id=asset_type.id,
            source_system_id=source.id,
            external_id=f"{key}-{name}",
            external_qualified_name=f"mysql://{source.code}/claims/{name}",
        )
        for name in ("policies", "staging", "mart")
    ]
    db.add_all(assets)
    db.commit()
    return user, source, assets


@pytest.fixture
def world():
    # Service commits remain inside a savepoint and never reset a shared database.
    with (
        engine.connect() as connection,
        connection.begin() as outer,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        user, source, assets = seed(db)
        yield db, user, source, assets
        outer.rollback()


def request_for(assets, *, relations=None, declarations=None):
    # Representative paths come from registered technical identity rather than display names.
    uris = [asset.external_qualified_name for asset in assets]
    return LineageImportRequest(
        content=json.dumps(
            {
                "version": "1.0",
                "metadata": {"name": "Claims analytics"},
                "assets": declarations
                if declarations is not None
                else [{"uri": uri, "type": "table"} for uri in uris],
                "relations": relations
                if relations is not None
                else [
                    {"from": uris[0], "to": uris[1]},
                    {"from": uris[1], "to": uris[2]},
                ],
            }
        )
    )


def codes(report):
    # Assertions use stable machine-readable issue codes, not presentation text.
    return {issue.code for issue in report.issues}


def test_import_is_readonly_until_publish_and_idempotent(world):
    # Repeated imports reuse relationships and preserve their original provenance.
    db, user, _, assets = world
    request = request_for(assets)
    report = validate_import(request, db, user)
    assert report.valid and report.summary.matched == 3 and report.summary.created == 2
    assert not db.scalar(
        select(AssetRelationship.id).where(
            AssetRelationship.source_asset_id == assets[0].id
        )
    )
    first = import_lineage(request, db, user)
    second = import_lineage(request, db, user)
    assert (
        first.import_id and second.summary.reused == 2 and second.summary.created == 0
    )
    edge = db.scalar(
        select(AssetRelationship).where(
            AssetRelationship.source_asset_id == assets[0].id
        )
    )
    assert edge.metadata_json["import_id"] == first.import_id
    assert edge.metadata_json["created_by"] == user.id


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("source", "SOURCE_NOT_FOUND"),
        ("asset", "ASSET_NOT_FOUND"),
        ("duplicate", "DUPLICATE_ASSET"),
        ("uri", "INVALID_URI"),
        ("endpoint", "ENDPOINT_UNDECLARED"),
        ("self", "RELATIONSHIP_NOT_ALLOWED"),
    ],
)
def test_resolution_and_graph_errors(world, kind, expected):
    # Bad references block imports without creating guessed assets or partial relationships.
    db, user, _, assets = world
    request = request_for(assets)
    raw = json.loads(request.content)
    if kind == "source":
        raw["assets"][0]["uri"] = "mysql://not-registered/db/policies"
    if kind == "asset":
        raw["assets"][0]["uri"] += "-missing"
    if kind == "duplicate":
        raw["assets"].append(raw["assets"][0])
    if kind == "uri":
        raw["assets"][0]["uri"] = "mysql://user:secret@host/db/table"
    if kind == "endpoint":
        raw["relations"][0]["from"] = "mysql://not-declared/db/table"
    if kind == "self":
        raw["relations"][0]["to"] = raw["relations"][0]["from"]
    request.content = json.dumps(raw)
    report = validate_import(request, db, user)
    assert expected in codes(report) and not report.valid
    assert "secret" not in report.model_dump_json()
    with pytest.raises(HTTPException):
        import_lineage(request, db, user)
    assert not db.scalar(
        select(AssetRelationship.id).where(
            AssetRelationship.source_asset_id == assets[0].id
        )
    )


def test_ambiguous_assets_require_explicit_resolution(world):
    # External IDs permit two exact qualified names; ambiguity must remain explicit.
    db, user, source, assets = world
    duplicate = Asset(
        name="Duplicate policies",
        source_system_id=source.id,
        asset_type_id=assets[0].asset_type_id,
        external_id=uuid4().hex,
        external_qualified_name=assets[0].external_qualified_name,
    )
    db.add(duplicate)
    db.commit()
    request = request_for(assets)
    assert "ASSET_AMBIGUOUS" in codes(validate_import(request, db, user))
    request.mappings = {assets[0].external_qualified_name: assets[0].id}
    assert validate_import(request, db, user).valid


def test_duplicate_relationships_and_cycles_are_visible_warnings(world):
    # Existing domain rules permit cycles, while duplicate directed identities create one row.
    db, user, _, assets = world
    raw = json.loads(request_for(assets).content)
    raw["relations"] += [
        raw["relations"][0],
        {
            "from": assets[2].external_qualified_name,
            "to": assets[0].external_qualified_name,
        },
    ]
    report = import_lineage(LineageImportRequest(content=json.dumps(raw)), db, user)
    assert report.valid and {"CYCLE_DETECTED", "DUPLICATE_RELATIONSHIP"} <= codes(
        report
    )
    assert report.summary.created == 3


def test_columns_must_exist_and_match(world):
    # Missing column catalogues block verification instead of reporting false confidence.
    db, user, _, assets = world
    raw = json.loads(request_for(assets).content)
    raw["relations"][0]["columnMappings"] = [{"from": "policy_id", "to": "policy_id"}]
    request = LineageImportRequest(content=json.dumps(raw))
    assert "COLUMNS_UNAVAILABLE" in codes(validate_import(request, db, user))
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    for parent in assets[:2]:
        column = Asset(
            name="policy_id",
            asset_type_id=column_type.id,
            source_system_id=parent.source_system_id,
        )
        db.add(column)
        db.flush()
        db.add(
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=parent.id,
                target_asset_id=column.id,
            )
        )
    db.commit()
    assert validate_import(request, db, user).valid
    raw["relations"][0]["columnMappings"][0]["to"] = "unknown"
    assert "COLUMN_NOT_FOUND" in codes(
        validate_import(LineageImportRequest(content=json.dumps(raw)), db, user)
    )

    # Multiple registered columns with the same name cannot be declared fully verified.
    duplicate = Asset(
        name="policy_id",
        asset_type_id=column_type.id,
        source_system_id=assets[0].source_system_id,
    )
    db.add(duplicate)
    db.flush()
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=assets[0].id,
            target_asset_id=duplicate.id,
        )
    )
    db.commit()
    raw["relations"][0]["columnMappings"][0]["to"] = "policy_id"
    assert "COLUMN_AMBIGUOUS" in codes(
        validate_import(LineageImportRequest(content=json.dumps(raw)), db, user)
    )


@pytest.mark.parametrize("responsibility", ["data_custodian", "data_engineer"])
def test_descendant_permissions_and_enterprise_sources(world, responsibility):
    # A parent-domain custodian can edit descendants, but never unassigned or sibling systems.
    db, admin, source, assets = world
    guest = User(username=uuid4().hex, password="unused", email="", role="guest")
    root = ApplicationDomain(
        name="Insurance", description="Apps", application_domain_owner_id=admin.id
    )
    db.add_all([guest, root])
    db.flush()
    child = ApplicationDomain(
        name="Claims",
        description="Apps",
        application_domain_owner_id=admin.id,
        parent_application_domain_id=root.id,
    )
    db.add(child)
    db.flush()
    db.add(
        UserApplicationDomainResponsibility(
            user_id=guest.id, application_domain_id=root.id, role=responsibility
        )
    )
    db.commit()
    request = request_for(assets)
    assert "ASSET_UNAUTHORIZED" in codes(validate_import(request, db, guest))
    scope = LineageSourceScope(
        source_system_id=source.id, application_domain_id=child.id
    )
    db.add(scope)
    db.commit()
    # Legacy scope records cannot override the canonical null Application Domain.
    assert "ASSET_UNAUTHORIZED" in codes(validate_import(request, db, guest))
    source.application_domain_id = child.id
    db.commit()
    assert validate_import(request, db, guest).valid
    # A supplied mapping cannot smuggle an enterprise-shared target into an allowed domain.
    enterprise = SourceSystem(code=uuid4().hex, name=uuid4().hex, source_type="mysql")
    db.add(enterprise)
    db.flush()
    target = Asset(
        name="Shared",
        asset_type_id=assets[0].asset_type_id,
        source_system_id=enterprise.id,
    )
    db.add(target)
    db.commit()
    request.mappings = {assets[1].external_qualified_name: target.id}
    report = validate_import(request, db, guest)
    assert "ASSET_UNAUTHORIZED" in codes(report)
    assert all(row.asset_id != target.id for row in report.resolutions)
    request.mappings = {assets[0].external_qualified_name: target.id}
    assert "ASSET_UNAUTHORIZED" in codes(validate_import(request, db, guest))


def test_import_never_matches_scan_excluded_endpoints(world):
    # Locked idempotency reads cannot make an excluded endpoint available for a new import.
    db, user, _source, assets = world
    endpoint_ids = [asset.id for asset in assets]
    excluded_id = assets[1].id
    assets[1].scan_eligible = False
    db.commit()
    request = request_for(assets)
    report = validate_import(request, db, user, lock=True)
    assert not report.valid
    assert all(row.asset_id != excluded_id for row in report.resolutions)
    with pytest.raises(HTTPException) as error:
        import_lineage(request, db, user)
    assert error.value.status_code == 422
    assert (
        db.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .where(AssetRelationship.source_asset_id.in_(endpoint_ids))
        )
        == 0
    )


def test_existing_metadata_conflict_never_overwrites(world):
    # Reuse is safe only when explicitly supplied transformation semantics agree.
    db, user, _, assets = world
    import_lineage(request_for(assets), db, user)
    raw = json.loads(request_for(assets).content)
    raw["relations"][0]["transformation"] = {"type": "sql", "description": "Different"}
    assert "METADATA_CONFLICT" in codes(
        validate_import(LineageImportRequest(content=json.dumps(raw)), db, user)
    )


def test_manual_uses_same_permissions_and_relationship_store(world):
    # Manual creation can select existing technical assets without requiring MySQL URI identities.
    db, user, _, assets = world
    request = ManualLineageRequest(
        name="Manual",
        asset_ids=[asset.id for asset in assets],
        relations=[
            ManualRelation(source_asset_id=assets[0].id, target_asset_id=assets[1].id)
        ],
    )
    assert manual_lineage(request, db, user, publish=True).valid
    assert manual_lineage(request, db, user, publish=True).summary.reused == 1


def test_failed_commit_rolls_back_all_edges(world, monkeypatch):
    # A transaction failure cannot leave the first relationship published on its own.
    db, user, _, assets = world
    original = db.commit

    def fail_commit():
        # Simulate storage failure after rows have reached MySQL but before commit.
        db.flush()
        raise RuntimeError("test storage failure")

    monkeypatch.setattr(db, "commit", fail_commit)
    with pytest.raises(RuntimeError):
        import_lineage(request_for(assets), db, user)
    monkeypatch.setattr(db, "commit", original)
    assert not db.scalar(
        select(AssetRelationship.id).where(
            AssetRelationship.source_asset_id == assets[0].id
        )
    )


@pytest.mark.parametrize("create_missing", [False, True])
def test_concurrent_imports_create_each_identity_once(create_missing):
    # Separate committed sessions exercise the source lock and MySQL unique constraint together.
    with Session(engine, expire_on_commit=False) as db:
        user, source, assets = seed(db)
        request = creation_request(assets)[0] if create_missing else request_for(assets)
        user_id, source_id = user.id, source.id

    def publish(_):
        # Each worker owns its own connection and reloads its authenticated actor.
        with Session(engine) as worker:
            actor = worker.get(User, user_id)
            assert actor is not None
            return import_lineage(request, worker, actor).summary.created

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(publish, range(2))) == [0, 2]
        with Session(engine) as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(AssetRelationship)
                    .join(Asset, Asset.id == AssetRelationship.source_asset_id)
                    .where(Asset.source_system_id == source_id)
                )
                == 2
            )
    finally:
        # Cleanup only this test's uniquely created records; no database reset is used.
        with Session(engine) as db:
            connection = db.connection()
            delete_test_assets(
                connection,
                list(
                    connection.scalars(
                        select(Asset.id).where(Asset.source_system_id == source_id)
                    )
                ),
            )
            db.execute(delete(SourceSystem).where(SourceSystem.id == source_id))
            db.execute(delete(User).where(User.id == user_id))
            db.commit()


def creation_request(assets):
    # A qualified name locates the missing table beneath the same registered source system.
    request = request_for(assets)
    raw = json.loads(request.content)
    uri = assets[1].external_qualified_name + "-new"
    old = raw["assets"][1]["uri"]
    raw["assets"][1]["uri"] = uri
    for relation in raw["relations"]:
        relation["from"] = uri if relation["from"] == old else relation["from"]
        relation["to"] = uri if relation["to"] == old else relation["to"]
    return LineageImportRequest(content=json.dumps(raw), create_assets=[uri]), uri


def test_missing_asset_creation_is_explicit_readonly_and_idempotent(world):
    # Validation plans a new catalogue asset; only publishing persists it together with its edges.
    db, user, source, assets = world
    request, uri = creation_request(assets)
    without_choice = request.model_copy(update={"create_assets": []})
    assert not validate_import(without_choice, db, user).valid
    report = validate_import(request, db, user)
    assert (
        report.valid
        and report.summary.assets_created == 1
        and report.summary.unresolved == 0
    )
    row = next(row for row in report.resolutions if row.uri == uri)
    assert (
        row.can_create
        and row.source_system_name == source.name
        and row.asset_id is None
    )
    assert (
        db.scalar(select(Asset.id).where(Asset.external_qualified_name == uri)) is None
    )
    imported = import_lineage(request, db, user)
    new = db.scalar(select(Asset).where(Asset.external_qualified_name == uri))
    assert new and new.source_system_id == source.id and new.name == "staging-new"
    assert new.metadata_json["import_id"] == imported.import_id
    assert import_lineage(request, db, user).summary.assets_created == 0
    assert import_lineage(request, db, user).summary.reused == 2


@pytest.mark.parametrize("responsibility", ["data_custodian", "data_engineer"])
def test_creation_permission_checked_for_domain_and_every_endpoint(
    world, responsibility
):
    # A domain custodian can create there, while shared systems and another domain remain blocked.
    db, admin, source, assets = world
    user = User(username=uuid4().hex, password="unused", email="", role="guest")
    domain = ApplicationDomain(
        name=uuid4().hex, description="Apps", application_domain_owner_id=admin.id
    )
    db.add_all([user, domain])
    db.flush()
    db.add(
        UserApplicationDomainResponsibility(
            user_id=user.id, application_domain_id=domain.id, role=responsibility
        )
    )
    db.commit()
    request, uri = creation_request(assets)
    assert "ASSET_UNAUTHORIZED" in codes(validate_import(request, db, user))
    child = ApplicationDomain(
        name=uuid4().hex,
        description="Descendant applications",
        application_domain_owner_id=admin.id,
        parent_application_domain_id=domain.id,
    )
    db.add(child)
    db.flush()
    db.add(
        LineageSourceScope(source_system_id=source.id, application_domain_id=child.id)
    )
    db.commit()
    # A legacy lineage grant cannot authorize Asset creation without canonical application context.
    assert "ASSET_UNAUTHORIZED" in codes(validate_import(request, db, user))
    source.application_domain_id = child.id
    db.commit()
    assert import_lineage(request, db, user).valid
    # Explicit asset mappings must not expand the custodian's authority on either endpoint.
    other = SourceSystem(code=uuid4().hex, name=uuid4().hex, source_type="mysql")
    db.add(other)
    db.flush()
    foreign = Asset(
        name="Outside", asset_type_id=assets[0].asset_type_id, source_system_id=other.id
    )
    db.add(foreign)
    db.commit()
    for asset in [assets[0], assets[2]]:
        blocked = request.model_copy(
            update={"mappings": {asset.external_qualified_name: foreign.id}}
        )
        report = validate_import(blocked, db, user)
        assert "ASSET_UNAUTHORIZED" in codes(report) and not report.valid
        assert foreign.id not in [row.asset_id for row in report.resolutions]
    # Supplying a creation choice for a missing table in an unassigned system is also denied.
    raw = json.loads(request.content)
    raw["assets"][1]["uri"] = f"mysql://{other.code}/db/missing"
    report = validate_import(
        LineageImportRequest(
            content=json.dumps(raw), create_assets=[raw["assets"][1]["uri"]]
        ),
        db,
        user,
    )
    assert not report.valid and all(not row.can_create for row in report.resolutions)


def test_creation_rolls_back_assets_and_relationships(world, monkeypatch):
    # Failure after a new table has been flushed must leave neither its metadata nor its edges.
    db, user, _, assets = world
    request, uri = creation_request(assets)
    original = db.commit

    def fail_commit():
        # Exercise a real flush before simulating a storage failure.
        db.flush()
        raise RuntimeError("storage failure")

    monkeypatch.setattr(db, "commit", fail_commit)
    with pytest.raises(RuntimeError):
        import_lineage(request, db, user)
    monkeypatch.setattr(db, "commit", original)
    assert (
        db.scalar(select(Asset.id).where(Asset.external_qualified_name == uri)) is None
    )
    assert (
        db.scalar(
            select(AssetRelationship.id).where(
                AssetRelationship.source_asset_id == assets[0].id
            )
        )
        is None
    )


def test_creation_rejects_wrong_type_unknown_source_and_unverified_columns(world):
    # A table URI cannot create a column, an unregistered system or unverifiable column lineage.
    db, user, _, assets = world
    request, uri = creation_request(assets)
    raw = json.loads(request.content)
    raw["assets"][1]["type"] = "column"
    assert not validate_import(
        request.model_copy(update={"content": json.dumps(raw)}), db, user
    ).valid
    raw["assets"][1]["type"] = "table"
    raw["relations"][0]["columnMappings"] = [{"from": "id", "to": "id"}]
    assert "COLUMNS_UNAVAILABLE" in codes(
        validate_import(
            request.model_copy(update={"content": json.dumps(raw)}), db, user
        )
    )
    request.create_assets = ["mysql://not-registered/db/missing"]
    assert "CREATION_UNDECLARED" in codes(validate_import(request, db, user))
