"""Real MySQL imports verify atomic publication, references, review freshness and audit."""

from dataclasses import dataclass
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord
from app.core.database.session import engine
from app.domains.model import Domain
from app.logical_data_models import delete_service
from app.logical_data_models import import_service as service
from app.logical_data_models.import_schemas import LogicalImportRequest
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataModelRelationship,
    LogicalDataType,
    LogicalEntity,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)

SOURCE = """Table party {
 id integer [pk]
 name varchar(100) [note: 'Party name']
}
Table customer {
 id integer [pk]
 party_id integer [not null]
}
Ref customer_party: customer.party_id > party.id
"""


def test_model_deletion_removes_all_owned_contents_and_retains_audit(world):
    # Model deletion includes unpublished contents but leaves its governance domain and audit receipts.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    result = world.publish(
        world.request(
            content="Enum kind { person\n company }\n"
            + SOURCE.replace("name varchar(100)", "name kind")
        )
    )
    model = world.db.get(LogicalDataModel, result.model_id)
    assert model is not None
    state = service.model_state(world.db, model)
    assert state.types and state.pairs and state.relationships
    identities = [
        (table, [row.id for row in rows])
        for table, rows in (
            (LogicalEntity, state.entities),
            (LogicalAttribute, state.attributes),
            (LogicalRelationship, state.relationships),
            (LogicalRelationshipAttributePair, state.pairs),
            (LogicalDataType, state.types),
        )
    ]
    state.attributes[0].status = "draft"
    world.db.commit()
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.actor
    try:
        with TestClient(app) as client:
            response = client.delete(f"/logical-data-models/{model.id}")
            assert response.status_code == 204 and response.content == b"", (
                response.text
            )
            assert (
                client.get(f"/logical-data-models/{model.id}/entities").status_code
                == 404
            )
    finally:
        app.dependency_overrides.clear()
    world.db.expire_all()
    assert world.db.get(LogicalDataModel, result.model_id) is None
    for table, ids in identities:
        assert (
            world.db.scalar(
                select(func.count()).select_from(table).where(table.id.in_(ids))
            )
            == 0
        )
    assert world.db.get(Domain, world.domain.id) is not None
    operations = set(
        world.db.scalars(
            select(AuditRecord.operation).where(
                AuditRecord.object_type == "logical_data_model",
                AuditRecord.object_id == str(result.model_id),
            )
        )
    )
    assert {"import", "delete"} <= operations


@pytest.mark.parametrize(
    "reference",
    [
        "entity_relationship",
        "inconsistent_relationship",
        "model_relationship",
        "rule_entity",
        "rule_attribute",
    ],
)
def test_model_deletion_preserves_references_and_rolls_back_contents(world, reference):
    # A restrictive reference at any level restores even already-removed relationships and audit events.
    from app.business_rules.model import (
        BusinessRule,
        BusinessRuleLogicalAttribute,
        BusinessRuleLogicalEntity,
    )

    result = world.publish(world.request())
    other = world.publish(world.request(name="Other"))
    model = world.db.get(LogicalDataModel, result.model_id)
    assert model is not None
    state = service.model_state(world.db, model)
    if reference == "model_relationship":
        link = LogicalDataModelRelationship(
            source_model_id=other.model_id,
            target_model_id=model.id,
            relationship_type="RELATED_TO",
        )
    elif reference in {"entity_relationship", "inconsistent_relationship"}:
        other_entity = world.db.scalar(
            select(LogicalEntity).where(
                LogicalEntity.logical_data_model_id == other.model_id
            )
        )
        assert other_entity is not None
        link = LogicalRelationship(
            logical_data_model_id=other.model_id
            if reference == "entity_relationship"
            else model.id,
            source_entity_id=other_entity.id,
            target_entity_id=state.entities[0].id,
            name="Incoming",
            status="published",
        )
    else:
        rule = BusinessRule(
            rule_key=uuid4().hex,
            version=1,
            code=uuid4().hex,
            name="Retained requirement",
            rule_type="VALIDATION",
            status="published",
            data_domain_id=world.domain.id,
            created_by_id=world.actor.id,
        )
        world.db.add(rule)
        world.db.flush()
        link = (
            BusinessRuleLogicalEntity(
                business_rule_id=rule.id, logical_entity_id=state.entities[0].id
            )
            if reference == "rule_entity"
            else BusinessRuleLogicalAttribute(
                business_rule_id=rule.id, logical_attribute_id=state.attributes[0].id
            )
        )
    world.db.add(link)
    world.db.commit()
    ids = {
        table: [row.id for row in rows]
        for table, rows in (
            (LogicalEntity, state.entities),
            (LogicalAttribute, state.attributes),
            (LogicalRelationship, state.relationships),
            (LogicalRelationshipAttributePair, state.pairs),
        )
    }
    audit_count = world.db.scalar(select(func.count()).select_from(AuditRecord))
    with pytest.raises(HTTPException) as error:
        delete_service.delete_model(world.db, world.actor, result.model_id)
    assert error.value.status_code == 409
    world.db.expire_all()
    assert world.db.get(LogicalDataModel, result.model_id) is not None
    assert world.db.get(LogicalDataModel, other.model_id) is not None
    for table, identities in ids.items():
        assert world.db.scalar(
            select(func.count()).select_from(table).where(table.id.in_(identities))
        ) == len(identities)
    assert world.db.get(type(link), link.id) is not None
    assert world.db.scalar(select(func.count()).select_from(AuditRecord)) == audit_count


def test_model_delete_capability_requires_both_domain_teams(world, application_domain):
    # A Steward may import contents but needs Application Domain custody too before deleting the container.
    from app.application_domains.responsibility import (
        UserApplicationDomainResponsibility,
    )

    result = world.publish(world.request(application_domain_id=application_domain.id))
    actor = responsible_user(world, "steward", application_domain)
    choice = next(
        model
        for model in service.options(world.db, actor).models
        if model.id == result.model_id
    )
    assert not choice.can_delete
    with pytest.raises(HTTPException) as error:
        delete_service.delete_model(world.db, actor, result.model_id)
    assert error.value.status_code == 403
    world.db.add(
        UserApplicationDomainResponsibility(
            user_id=actor.id,
            application_domain_id=application_domain.id,
            role="data_custodian",
        )
    )
    world.db.commit()
    choice = next(
        model
        for model in service.options(world.db, actor).models
        if model.id == result.model_id
    )
    assert choice.can_delete
    delete_service.delete_model(world.db, actor, result.model_id)
    assert world.db.get(LogicalDataModel, result.model_id) is None
    assert world.db.get(type(application_domain), application_domain.id) is not None


@dataclass
class World:
    db: Session
    actor: User
    domain: Domain

    def request(self, **changes) -> LogicalImportRequest:
        # Every test starts with an explicit domain, file and target mode.
        return LogicalImportRequest.model_validate(
            {
                "name": "Customer model",
                "description": "Customers and parties",
                "data_domain_id": self.domain.id,
                "filename": "customer.dbml",
                "content": SOURCE,
                **changes,
            }
        )

    def publish(self, request: LogicalImportRequest):
        # Normal publication always goes through a signed preview first.
        preview = service.preview_import(self.db, self.actor, request)
        assert not preview.errors, preview.errors
        return service.commit_import(
            self.db,
            self.actor,
            request.model_copy(
                update={
                    "preview_token": preview.preview_token,
                    "confirm_removals": True,
                }
            ),
        )


@pytest.fixture
def world(mysql_catalogue):
    # A separately migrated database owns all records; application/development data is never reset.
    isolated, _ = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as outer,
        Session(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as db,
    ):
        actor = User(
            username=uuid4().hex,
            email=f"{uuid4().hex}@example.test",
            password="unused",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(name=uuid4().hex, description="", functional_owner_id=actor.id)
        db.add(domain)
        db.commit()
        yield World(db, actor, domain)
        db.rollback()
        outer.rollback()


def test_create_preview_is_read_only_and_publish_is_audited(world):
    # The published structure and governance assignment become visible only after confirmation.
    payload = world.request()
    before = world.db.scalar(select(func.count(LogicalDataModel.id)))
    preview = service.preview_import(world.db, world.actor, payload)
    assert preview.added == 7 and preview.removed == 0
    assert world.db.scalar(select(func.count(LogicalDataModel.id))) == before
    result = service.commit_import(
        world.db,
        world.actor,
        payload.model_copy(update={"preview_token": preview.preview_token}),
    )
    model = world.db.get(LogicalDataModel, result.model_id)
    assert model.data_domain_id == world.domain.id and model.status == "published"
    rel = world.db.scalar(
        select(LogicalRelationship).where(
            LogicalRelationship.logical_data_model_id == model.id
        )
    )
    assert rel.target_cardinality == "EXACTLY_ONE"
    assert (
        world.db.scalar(
            select(func.count(LogicalRelationshipAttributePair.id)).where(
                LogicalRelationshipAttributePair.relationship_id == rel.id
            )
        )
        == 1
    )
    assert world.db.scalar(
        select(AuditRecord.id).where(
            AuditRecord.object_type == "logical_data_model",
            AuditRecord.object_id == str(model.id),
            AuditRecord.operation == "import",
        )
    )
    assert any(
        item.id == model.id for item in service.options(world.db, world.actor).models
    )


@pytest.mark.parametrize(
    "mode, retained, removed",
    [("merge", 1, 0), ("synchronize", 0, 1), ("replace", 0, 7)],
)
def test_update_modes_preserve_or_remove_contents_and_identities(
    world, mode, retained, removed
):
    # Merge keeps absent Attributes, Synchronize removes them, and Replace creates fresh identities.
    result = world.publish(world.request())
    entity = world.db.scalar(
        select(LogicalEntity).where(
            LogicalEntity.logical_data_model_id == result.model_id,
            LogicalEntity.code == "party",
        )
    )
    original_id = entity.id
    payload = world.request(
        model_id=result.model_id,
        mode=mode,
        content=SOURCE.replace(" name varchar(100) [note: 'Party name']\n", ""),
    )
    preview = service.preview_import(world.db, world.actor, payload)
    assert preview.retained == retained and preview.removed == removed
    updated = world.publish(payload)
    assert updated.model_id == result.model_id
    entity = world.db.scalar(
        select(LogicalEntity).where(
            LogicalEntity.logical_data_model_id == result.model_id,
            LogicalEntity.code == "party",
        )
    )
    assert (entity.id == original_id) == (mode != "replace")
    count = world.db.scalar(
        select(func.count(LogicalAttribute.id)).where(
            LogicalAttribute.logical_entity_id == entity.id
        )
    )
    assert count == (2 if mode == "merge" else 1)


def test_changed_file_metadata_and_target_invalidate_review(world):
    # File contents, editable metadata and concurrent target changes all invalidate the signature.
    result = world.publish(world.request())
    payload = world.request(model_id=result.model_id, mode="merge")
    preview = service.preview_import(world.db, world.actor, payload)
    for changes in (
        {"name": "Changed name"},
        {"content": SOURCE + "\n// altered file"},
    ):
        with pytest.raises(HTTPException) as error:
            service.commit_import(
                world.db,
                world.actor,
                payload.model_copy(
                    update={"preview_token": preview.preview_token, **changes}
                ),
            )
        assert error.value.status_code == 409
    model = world.db.get(LogicalDataModel, result.model_id)
    model.description = "Changed since review"
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        service.commit_import(
            world.db,
            world.actor,
            payload.model_copy(update={"preview_token": preview.preview_token}),
        )
    assert error.value.status_code == 409


def test_permissions_removal_confirmation_and_retained_references(world):
    # Destructive plans need confirmation and cannot remove endpoints of a retained relationship.
    result = world.publish(world.request())
    payload = world.request(
        model_id=result.model_id,
        mode="synchronize",
        content=SOURCE.replace(" name varchar(100) [note: 'Party name']\n", ""),
    )
    preview = service.preview_import(world.db, world.actor, payload)
    with pytest.raises(HTTPException) as error:
        service.commit_import(
            world.db,
            world.actor,
            payload.model_copy(update={"preview_token": preview.preview_token}),
        )
    assert error.value.status_code == 422
    retained_ref = world.request(
        model_id=result.model_id,
        mode="merge",
        content="Table customer { id int }\nTable party { id int }",
    )
    assert not service.preview_import(world.db, world.actor, retained_ref).errors
    blocked = world.request(
        model_id=result.model_id, mode="synchronize", content="Table party { id int }"
    )
    # An incoming reference from another model is a hard boundary for removals.
    other = world.publish(world.request(name="Other"))
    entity = world.db.scalar(
        select(LogicalEntity).where(
            LogicalEntity.logical_data_model_id == result.model_id,
            LogicalEntity.code == "customer",
        )
    )
    other_entity = world.db.scalar(
        select(LogicalEntity).where(
            LogicalEntity.logical_data_model_id == other.model_id
        )
    )
    world.db.add(
        LogicalRelationship(
            logical_data_model_id=other.model_id,
            source_entity_id=other_entity.id,
            target_entity_id=entity.id,
            name="Cross model",
            status="published",
        )
    )
    world.db.commit()
    assert service.preview_import(world.db, world.actor, blocked).errors
    with patch.object(service.policy, "can_manage_catalog_domain", return_value=False):
        with pytest.raises(HTTPException) as error:
            service.preview_import(world.db, world.actor, world.request())
        assert error.value.status_code == 403


def test_write_failure_rolls_back_model_and_contents(world):
    # A failure after building the structure must leave neither partial objects nor a publication.
    payload = world.request()
    preview = service.preview_import(world.db, world.actor, payload)
    before = world.db.scalar(select(func.count(LogicalDataModel.id)))
    with patch.object(
        service, "write_audit_event", side_effect=RuntimeError("audit unavailable")
    ):
        with pytest.raises(RuntimeError):
            service.commit_import(
                world.db,
                world.actor,
                payload.model_copy(update={"preview_token": preview.preview_token}),
            )
    assert world.db.scalar(select(func.count(LogicalDataModel.id))) == before


def test_http_options_preview_commit_and_errors(world):
    # Real HTTP models enforce file validation, authentication and signed review before publication.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.logical_data_models.router import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: world.db
    with TestClient(app) as client:
        assert client.get("/logical-data-models/import/options").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: world.actor
        targets = client.get("/logical-data-models/import/options")
        assert targets.status_code == 200 and targets.json()["can_import"]
        payload = world.request().model_dump(mode="json")
        # Both HTTP commands reject a model with neither domain even before parsing the file.
        for endpoint in ("preview", "commit"):
            assert (
                client.post(
                    f"/logical-data-models/import/{endpoint}",
                    json={**payload, "data_domain_id": None},
                ).status_code
                == 422
            )
        assert (
            client.post(
                "/logical-data-models/import/preview",
                json={**payload, "filename": "invalid.sql"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/logical-data-models/import/preview",
                json={**payload, "content": "Table broken {"},
            ).status_code
            == 422
        )
        preview = client.post("/logical-data-models/import/preview", json=payload)
        assert preview.status_code == 200, preview.text
        assert (
            client.post("/logical-data-models/import/commit", json=payload).status_code
            == 409
        )
        committed = client.post(
            "/logical-data-models/import/commit",
            json={**payload, "preview_token": preview.json()["preview_token"]},
        )
        assert committed.status_code == 200, committed.text
        models = client.get(
            "/logical-data-models", params={"domain": str(world.domain.id)}
        )
        assert models.status_code == 200 and any(
            m["id"] == committed.json()["model_id"]
            and m["data_domain"] == world.domain.name
            for m in models.json()["items"]
        )
        # A retried Create confirmation cannot produce duplicate model containers.
        repeated = client.post(
            "/logical-data-models/import/commit",
            json={**payload, "preview_token": preview.json()["preview_token"]},
        )
        assert repeated.status_code == 409


def test_synchronize_rewires_uploaded_references_before_removing_renamed_objects(world):
    # A renamed Entity or Attribute is new, but a named Relationship keeps its governed identity.
    result = world.publish(world.request())
    relationship = world.db.scalar(
        select(LogicalRelationship).where(
            LogicalRelationship.logical_data_model_id == result.model_id
        )
    )
    relationship_id = relationship.id
    source = (
        SOURCE.replace("Table customer", "Table client")
        .replace("customer.party_id", "client.party_key")
        .replace(" party_id integer", " party_key integer")
    )
    payload = world.request(
        model_id=result.model_id, mode="synchronize", content=source
    )
    preview = service.preview_import(world.db, world.actor, payload)
    assert not preview.errors
    world.publish(payload)
    relationship = world.db.get(LogicalRelationship, relationship_id)
    assert relationship is not None
    assert world.db.get(LogicalEntity, relationship.source_entity_id).code == "client"
    assert not world.db.scalar(
        select(LogicalEntity.id).where(
            LogicalEntity.logical_data_model_id == result.model_id,
            LogicalEntity.code == "customer",
        )
    )


def test_synchronize_can_replace_an_enum_type_on_a_retained_attribute(world):
    # Changing a declared Enum to a plain type releases the old model-scoped Data Type before removal.
    source = "Enum category {\n person\n company\n}\nTable party {\n id int [pk]\n kind category\n}"
    result = world.publish(world.request(content=source))
    payload = world.request(
        model_id=result.model_id,
        mode="synchronize",
        content="Table party {\n id int [pk]\n kind varchar(20)\n}",
    )
    world.publish(payload)
    attribute = world.db.scalar(
        select(LogicalAttribute)
        .join(LogicalEntity)
        .where(
            LogicalEntity.logical_data_model_id == result.model_id,
            LogicalAttribute.code == "kind",
        )
    )
    assert (
        attribute.logical_data_type_id is None and attribute.data_type == "varchar(20)"
    )


def test_quoted_column_dots_do_not_collide_with_schema_qualified_entities(world):
    # Schema-qualified Entity codes and dotted Attribute names remain separate scoped identities.
    result = world.publish(
        world.request(content='Table a { "b.c" int }\nTable a.b { c int }')
    )
    payload = world.request(
        model_id=result.model_id, mode="synchronize", content='Table a { "b.c" int }'
    )
    preview = service.preview_import(world.db, world.actor, payload)
    assert preview.removed == 2 and not preview.errors
    world.publish(payload)
    assert (
        world.db.scalar(
            select(func.count(LogicalEntity.id)).where(
                LogicalEntity.logical_data_model_id == result.model_id
            )
        )
        == 1
    )


@pytest.fixture
def application_domain(world):
    # A separate Application Domain provides context without inventing Data Domain ownership.
    from app.application_domains.model import ApplicationDomain

    domain = ApplicationDomain(
        name=uuid4().hex, description="CRM", application_domain_owner_id=world.actor.id
    )
    world.db.add(domain)
    world.db.commit()
    return domain


def responsible_user(world, role, application_domain):
    # Role fixtures use real responsibility records so permission tests do not mock authorization.
    from app.application_domains.responsibility import (
        UserApplicationDomainResponsibility,
    )
    from app.users.domain_responsibility import UserDomainResponsibility

    actor = User(
        username=uuid4().hex,
        email=f"{uuid4().hex}@example.test",
        password="unused",
        role="guest",
    )
    world.db.add(actor)
    world.db.flush()
    if role in {"steward", "lead_data_steward", "data_domain_owner"}:
        world.db.add(
            UserDomainResponsibility(
                user_id=actor.id, domain_id=world.domain.id, role=role
            )
        )
    elif role == "application_domain_owner":
        application_domain.application_domain_owner_id = actor.id
    elif role != "guest":
        world.db.add(
            UserApplicationDomainResponsibility(
                user_id=actor.id, application_domain_id=application_domain.id, role=role
            )
        )
    world.db.commit()
    return actor


@pytest.mark.parametrize(
    "role, data_allowed, app_allowed",
    [
        ("steward", True, False),
        ("lead_data_steward", True, False),
        ("data_domain_owner", True, False),
        ("data_custodian", False, True),
        ("application_domain_owner", False, True),
        ("data_engineer", False, False),
        ("guest", False, False),
    ],
)
def test_domain_assignment_permissions_are_independent(
    world, application_domain, role, data_allowed, app_allowed
):
    # The reference should match live authority even when a model has both domain assignments.
    from app.authorization.permission_reference import PERMISSION_REFERENCE

    actor = responsible_user(world, role, application_domain)
    section = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Logical Data Models"
    )
    actions = {action.name: action for action in section.actions}
    shared_model = LogicalDataModel(
        data_domain_id=world.domain.id, application_domain_id=application_domain.id
    )
    can_manage = service.can_manage_logical_data_model(world.db, actor, shared_model)
    assert can_manage == (data_allowed or app_allowed)
    assert can_manage == (role in actions["can_manage_logical_data_model"].grants)
    assert not service.can_authorize_model_deletion(world.db, actor, shared_model)
    # Each team selects only its own domain type when creating or changing a model.
    options = service.options(world.db, actor)
    assert options.can_import == (data_allowed or app_allowed)
    assert {d.id for d in options.domains} == (
        {world.domain.id} if data_allowed else set()
    )
    assert {d.id for d in options.application_domains} == (
        {application_domain.id} if app_allowed else set()
    )
    for data_id, app_id, permitted in [
        (world.domain.id, None, data_allowed),
        (None, application_domain.id, app_allowed),
        (world.domain.id, application_domain.id, data_allowed and app_allowed),
    ]:
        payload = world.request(data_domain_id=data_id, application_domain_id=app_id)
        if permitted:
            preview = service.preview_import(world.db, actor, payload)
            assert preview.preview_token
            result = service.commit_import(
                world.db,
                actor,
                payload.model_copy(update={"preview_token": preview.preview_token}),
            )
            model = world.db.get(LogicalDataModel, result.model_id)
            assert (model.data_domain_id, model.application_domain_id) == (
                data_id,
                app_id,
            )
            audit = world.db.scalar(
                select(AuditRecord).where(
                    AuditRecord.object_type == "logical_data_model",
                    AuditRecord.object_id == str(model.id),
                    AuditRecord.operation == "import",
                )
            )
            assert audit is not None
            assert audit.subject_type == (
                "data_domain" if data_id else "application_domain"
            )
        else:
            with pytest.raises(HTTPException) as error:
                service.preview_import(world.db, actor, payload)
            assert error.value.status_code == 403


def test_both_domains_preserve_other_teams_assignment(world, application_domain):
    # Either team can update a shared model while only its responsible team can change a domain link.
    result = world.publish(world.request(application_domain_id=application_domain.id))
    for role, protected in [
        ("steward", "application_domain_id"),
        ("data_custodian", "data_domain_id"),
    ]:
        actor = responsible_user(world, role, application_domain)
        payload = world.request(
            model_id=result.model_id,
            mode="merge",
            application_domain_id=application_domain.id,
        )
        assert service.preview_import(world.db, actor, payload).preview_token
        option = next(
            m
            for m in service.options(world.db, actor).models
            if m.id == result.model_id
        )
        assert option.can_set_data_domain == (role == "steward")
        assert option.can_set_application_domain == (role == "data_custodian")
        with pytest.raises(HTTPException) as error:
            service.preview_import(
                world.db, actor, payload.model_copy(update={protected: None})
            )
        assert error.value.status_code == 403


def test_application_permissions_are_rechecked_at_confirmation(
    world, application_domain
):
    # Removing custody after review must immediately revoke permission to publish that reviewed plan.
    from app.application_domains.responsibility import (
        UserApplicationDomainResponsibility,
    )

    actor = responsible_user(world, "data_custodian", application_domain)
    payload = world.request(
        data_domain_id=None, application_domain_id=application_domain.id
    )
    preview = service.preview_import(world.db, actor, payload)
    assignment = world.db.scalar(
        select(UserApplicationDomainResponsibility).where(
            UserApplicationDomainResponsibility.user_id == actor.id
        )
    )
    world.db.delete(assignment)
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        service.commit_import(
            world.db,
            actor,
            payload.model_copy(update={"preview_token": preview.preview_token}),
        )
    assert error.value.status_code == 403


def test_application_context_changes_invalidate_review(world, application_domain):
    # A reviewed Data Domain-only publication cannot silently gain Application Domain context.
    payload = world.request()
    preview = service.preview_import(world.db, world.actor, payload)
    with pytest.raises(HTTPException) as error:
        service.commit_import(
            world.db,
            world.actor,
            payload.model_copy(
                update={
                    "preview_token": preview.preview_token,
                    "application_domain_id": application_domain.id,
                }
            ),
        )
    assert error.value.status_code == 409


def test_domain_selection_rejects_unassigned_and_missing_domains(
    world, application_domain
):
    # A person's assigned domain cannot be used as a gateway to select unrelated domains.
    actor = responsible_user(world, "steward", application_domain)
    other = Domain(name=uuid4().hex, description="", functional_owner_id=world.actor.id)
    world.db.add(other)
    world.db.commit()
    for domain_id, expected_status in [(other.id, 403), (2147483647, 404)]:
        with pytest.raises(HTTPException) as error:
            service.preview_import(
                world.db, actor, world.request(data_domain_id=domain_id)
            )
        assert error.value.status_code == expected_status
    actor = responsible_user(world, "data_custodian", application_domain)
    with pytest.raises(HTTPException) as error:
        service.preview_import(
            world.db,
            actor,
            world.request(data_domain_id=None, application_domain_id=2147483647),
        )
    assert error.value.status_code == 404
    actor.is_disabled = True
    world.db.commit()
    assert not service.options(world.db, actor).can_import
    with pytest.raises(HTTPException) as error:
        service.preview_import(
            world.db,
            actor,
            world.request(
                data_domain_id=None, application_domain_id=application_domain.id
            ),
        )
    assert error.value.status_code == 403


def test_person_with_both_responsibilities_can_publish_both_domains(
    world, application_domain
):
    # Independent stewardship and custody together permit both links without an administrator role.
    from app.users.domain_responsibility import UserDomainResponsibility

    actor = responsible_user(world, "data_custodian", application_domain)
    world.db.add(
        UserDomainResponsibility(
            user_id=actor.id, domain_id=world.domain.id, role="lead_data_steward"
        )
    )
    world.db.commit()
    payload = world.request(application_domain_id=application_domain.id)
    preview = service.preview_import(world.db, actor, payload)
    result = service.commit_import(
        world.db,
        actor,
        payload.model_copy(update={"preview_token": preview.preview_token}),
    )
    model = world.db.get(LogicalDataModel, result.model_id)
    assert (model.data_domain_id, model.application_domain_id) == (
        world.domain.id,
        application_domain.id,
    )
