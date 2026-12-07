"""Opt-in real MongoDB reads with all Marketplace writes isolated in a disposable PostgreSQL catalogue."""

import json
import os
from collections import Counter
from uuid import uuid4

import pytest

pytest.importorskip(
    "pymongo",
    reason="Live MongoDB tests require the pymongo driver",
    exc_type=ModuleNotFoundError,
)

from pydantic import SecretStr
from pymongo import MongoClient
from pymongo.monitoring import CommandListener
from sqlalchemy import select

from app.assets.document_service import fields as browse_fields
from app.assets.model import Asset, AssetRelationship
from app.business_terms.asset_mapping_service import (
    TermAssetMappingCreate,
    create_mapping,
)
from app.business_terms.schemas import BusinessTermCreate
from app.business_terms.service import create_term
from app.classifications.definitions import ClassificationTargetType
from app.classifications.model import Classification
from app.classifications.schemas import AssignmentCreate, TargetReference
from app.classifications.service import ClassificationService
from app.data_products.membership import require_selectable_asset
from app.data_products.schemas import DataProductCreate
from app.data_products.service import create_data_product
from app.glossaries.model import Glossary
from app.source_systems.connection_service import upsert_source_connection
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.schemas import SourceSystemConnectionCreate
from app.source_systems.service import read_source_system_detail
from app.source_systems.sync_service import run_source_system_sync
from tests.conftest import isolated_catalogue
from tests.source_systems.test_scan_policy_mysql import pytestmark as mysql_only
from tests.source_systems.test_scan_policy_mysql import world as world

pytestmark = [
    mysql_only,
    pytest.mark.skipif(
        not (os.getenv("MONGO_E2E_PASSWORD") and os.getenv("MONGO_E2E_USER")),
        reason="requires opt-in live MongoDB reader credentials",
    ),
]


@pytest.fixture(scope="module")
def mysql_catalogue():
    # Only this task's unique MySQL test schema can be removed; the MongoDB source is never mutated.
    with isolated_catalogue("_mongodb_" + uuid4().hex[:7] + "_test") as catalogue:
        yield catalogue


class Commands(CommandListener):
    def __init__(self):
        # Only command names, never payloads/documents or authentication material, enter instrumentation.
        self.names = []

    def started(self, event):
        # Real wire operations corroborate that metadata-only scans do not issue document reads.
        self.names.append(event.command_name.lower())

    def succeeded(self, event):
        # Successful payloads remain private to the driver and are deliberately ignored.
        pass

    def failed(self, event):
        # Failures do not log native diagnostics or sampled data.
        pass


def test_live_modes_identity_governance_privacy_and_migrations(
    world, mysql_catalogue, monkeypatch
):
    # Actual reader operations pass through the production registry, leased worker, persistence and policy evaluator.
    db, factory, actor, source, domains = world
    source.source_type = "mongodb"
    source.data_domain_id = domains[0].id
    db.commit()
    commands = Commands()

    def monitored(*args, **kwargs):
        # Monitoring wraps the real official client; no successful source response is substituted.
        return MongoClient(*args, **kwargs, event_listeners=[commands])

    monkeypatch.setattr("app.connectors.mongodb.connector.MongoClient", monitored)
    settings = {
        "connector_type": "mongodb",
        "host": os.getenv("MONGO_E2E_HOST", "127.0.0.1"),
        "port": int(os.getenv("MONGO_E2E_PORT", "27018")),
        "database_name": "insurance_demo",
        "username": os.environ["MONGO_E2E_USER"],
        "ssl_mode": None,
        "is_enabled": True,
        "connection_options_json": {
            "tls": False,
            "auth_source": "insurance_demo",
            "sampling": False,
        },
    }
    saved = upsert_source_connection(
        source.id,
        SourceSystemConnectionCreate.model_validate(
            {**settings, "password": SecretStr(os.environ["MONGO_E2E_PASSWORD"])}
        ),
        db,
        actor,
    )

    def scan():
        # Every real scan gets its normal durable job, lease, configuration snapshot and committed observations.
        run = enqueue_source_sync(source, db)
        db.commit()
        result = run_source_system_sync(run.id, session_factory=factory)
        db.expire_all()
        assert result.status == "succeeded", result.error_message
        assert result.assets_marked_missing == 0
        return result

    def assets():
        # Read-only catalogue assertions validate real persisted identities and independent asset kinds.
        return list(
            db.scalars(select(Asset).where(Asset.source_system_id == source.id))
        )

    first = scan()
    assert first.collections_discovered == 3 and first.fields_discovered == 10
    assert Counter(a.asset_type.code for a in assets()) == {
        "database": 1,
        "collection": 3,
        "view": 1,
        "field": 10,
    }
    assert not {"find", "aggregate"} & set(commands.names)
    initial = {a.external_id: a.id for a in assets()}
    settings["connection_options_json"] = {
        **settings["connection_options_json"],
        "sampling": True,
    }
    retained = upsert_source_connection(
        source.id, SourceSystemConnectionCreate.model_validate(settings), db, actor
    )
    assert retained.credential_version == saved.credential_version
    commands.names.clear()
    second = scan()
    sampled = assets()
    assert second.collections_discovered == 3 and second.fields_discovered == 41
    assert Counter(a.asset_type.code for a in sampled) == {
        "database": 1,
        "collection": 3,
        "view": 1,
        "field": 41,
    }
    assert "find" in commands.names and "aggregate" not in commands.names
    identities = {a.external_id: a.id for a in sampled}
    assert all(identities[k] == v for k, v in initial.items())
    assert all(a.effective_data_domain_id == domains[0].id for a in sampled)
    customer = next(
        a
        for a in sampled
        if a.asset_type.code == "collection" and a.name == "customers"
    )
    detail = read_source_system_detail(source.id, db)
    assert detail.asset_counts.collection == 3 and detail.asset_counts.field == 41
    assert detail.asset_counts.view == 1 and detail.asset_counts.table == 0
    require_selectable_asset(customer)
    assert browse_fields(customer.id, db, 0, 100).total == 12
    address = next(a for a in sampled if a.name == "address")
    city = next(a for a in sampled if a.name == "address.city")
    classification = db.scalar(
        select(Classification).where(Classification.code == "CONFIDENTIAL")
    )
    assert classification is not None
    service = ClassificationService(db, actor)
    service.assign_classification(
        AssignmentCreate(
            target_type=ClassificationTargetType.DATA_ASSET,
            target_id=address.id,
            classification_id=classification.id,
        )
    )
    resolved = service.get_effective_classification(
        TargetReference(
            target_type=ClassificationTargetType.DATA_ASSET, target_id=city.id
        )
    )
    assert resolved.effective_classification is not None
    assert resolved.effective_classification.code == "CONFIDENTIAL"
    # Real product membership and explicit Term assertions reuse the governed dataset and field identities.
    product = create_data_product(
        DataProductCreate(
            name="MongoDB governed dataset",
            definition="Isolated document integration",
            type="source-system aligned",
            update_frequency="daily",
            data_product_owner_id=actor.id,
            domain_id=domains[0].id,
            certification_status=False,
            status="build",
            exposed_asset_ids=[customer.id],
        ),
        db,
        actor,
    )
    assert product.id > 0
    glossary = Glossary(
        name="MongoDB integration",
        description="Isolated terms",
        domain_id=domains[0].id,
        glossary_owner_id=actor.id,
    )
    db.add(glossary)
    db.commit()
    term = create_term(
        db,
        BusinessTermCreate(
            glossary_id=glossary.id,
            name="Customer city",
            definition="Customer address locality",
            business_term_owner_id=actor.id,
        ),
        actor,
    )
    mapping = create_mapping(
        db, actor, term.id, TermAssetMappingCreate(asset_id=city.id)
    )
    assert mapping.asset_id == city.id
    city.description = "Steward-maintained field description"
    city.display_name = "Customer city"
    city.data_domain_id = domains[1].id
    db.commit()
    # Real document values used only as private assertions never appear in evidence or stored metadata.
    with MongoClient(
        os.getenv("MONGO_E2E_HOST", "127.0.0.1"),
        int(os.getenv("MONGO_E2E_PORT", "27018")),
        username=os.environ["MONGO_E2E_USER"],
        password=os.environ["MONGO_E2E_PASSWORD"],
        authSource="insurance_demo",
    ) as client:
        document = client.insurance_demo.customers.find_one({}, {"email": 1})
    assert document is not None
    serialized = json.dumps([a.metadata_json for a in sampled], default=str)
    privacy_ok = document["email"] not in serialized
    assert privacy_ok
    third = scan()
    assert third.assets_created == 0 and identities == {
        a.external_id: a.id for a in assets()
    }
    assert (
        city.description == "Steward-maintained field description"
        and city.display_name == "Customer city"
    )
    assert city.data_domain_id == domains[1].id
    # Smaller later samples cannot prove any prior field was removed or transfer its governance to another field.
    settings["connection_options_json"] = {
        **settings["connection_options_json"],
        "sample_documents": 1,
    }
    upsert_source_connection(
        source.id, SourceSystemConnectionCreate.model_validate(settings), db, actor
    )
    scan()
    assert identities == {a.external_id: a.id for a in assets()}
    assert all(a.status != "missing" for a in assets())
    relationships = list(
        db.scalars(
            select(AssetRelationship)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .where(Asset.source_system_id == source.id)
        )
    )
    assert Counter(r.relationship_type.code for r in relationships) == {
        "contains": 45,
        "field_parent": 13,
    }
    assert len(
        {
            (r.relationship_type_id, r.source_asset_id, r.target_asset_id)
            for r in relationships
        }
    ) == len(relationships)
