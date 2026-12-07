"""Exercise actual Unity Catalog view persistence with a published Data Product."""

import json
import os
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import httpx2
import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.locks import AdvisoryLock
from app.data_products.model import DataProductAsset
from app.data_use_contracts import service
from app.data_use_contracts.deployment_state import (
    deployment_lock_name,
    deployment_now,
    retry_deployment,
)
from app.data_use_contracts.filter_predicates import FilterComparison
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import ASSET_PROPERTY, custom_property
from app.data_use_contracts.owner_workflow import (
    ConsumerAmendmentRequest,
    OwnerWorkflow,
)
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_schemas import RowFilterPolicy, ScopeSnapshot
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.unity_catalog import views as unity_views
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.mapping import qualified_name
from app.unity_catalog.marketplace_catalogs import (
    MarketplaceCatalogRow,
    MarketplaceCatalogUpdate,
    list_marketplace_catalogs,
    read_marketplace_catalogs,
    save_marketplace_catalogs,
)
from app.unity_catalog.views import (
    ACTIVITY_PROPERTY,
    CASE_PROPERTY,
    CONTRACT_PROPERTY,
    PRODUCT_PROPERTY,
    TABLE_PROPERTY,
    DeploymentNameCollision,
    UnityViewSettings,
    ViewNamespace,
    _failure_code,
    _predicate,
    _publish,
    _recorded_schemas,
    _schema_name,
    _select_namespace,
    _sharing_kind,
    _view_name,
    deploy_pending,
)
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.data_use_contracts.test_data_use_contracts_mysql import World
from tests.data_use_contracts.test_data_use_contracts_mysql import (
    pytestmark as postgres_only,
)
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.data_use_contracts.test_duc_generation_mysql import request
from tests.publication_fixture import publish_fixture

PARTS = ("actuarial_data", "gold_actuarial", "dim_assumption_set")
NAMESPACE = ViewNamespace(
    "duc__customer_360__customer_onboarding",
    {CASE_PROPERTY: "7", ACTIVITY_PROPERTY: "12"},
)
VIEW_PROPERTIES = {
    CONTRACT_PROPERTY: "42",
    "marketplace.revision_id": "5",
    **NAMESPACE.owners,
    PRODUCT_PROPERTY: "1",
    TABLE_PROPERTY: "2",
}


def test_deployed_inventory_uses_receipt_and_only_includes_the_implemented_revision(
    monkeypatch,
):
    target = UnityViewSettings("http://localhost:8080", 3, "recorded_catalog")
    receipt = target.receipt(NAMESPACE)
    contract = DataUseContract(
        id=42,
        deployment_state="deployed",
        implemented_revision_id=5,
        unity_view_targets=[receipt],
    )
    stored = SourceSystemConnection(host="localhost", port=8080, source_system_id=3)
    options = UnityCatalogConnectionOptions(protocol="http", authentication="none")
    monkeypatch.setattr(
        unity_views, "_connection", lambda *args, **kwargs: (stored, options)
    )

    def list_tables(request):
        assert request.method == "GET"
        assert request.url.params["catalog_name"] == "recorded_catalog"
        assert request.url.params["schema_name"] == NAMESPACE.name
        rows = [
            ("vw_current_42", VIEW_PROPERTIES),
            ("vw_previous_42", {**VIEW_PROPERTIES, "marketplace.revision_id": "4"}),
            ("vw_sibling_43", {**VIEW_PROPERTIES, CONTRACT_PROPERTY: "43"}),
        ]
        return httpx2.Response(
            200,
            json={
                "tables": [
                    {"name": name, "table_type": "VIEW", "properties": properties}
                    for name, properties in rows
                ]
            },
        )

    monkeypatch.setattr(
        unity_views,
        "_client",
        lambda settings: httpx2.Client(
            base_url=settings.url, transport=httpx2.MockTransport(list_tables)
        ),
    )
    with Session() as db:
        inventory = unity_views.read_deployed_views(db, contract)
        assert inventory is not None
        assert inventory.model_dump() == {
            "catalog": "recorded_catalog",
            "schema_name": NAMESPACE.name,
            "views": ["vw_current_42"],
        }
        contract.deployment_state = "deploying"
        assert unity_views.read_deployed_views(db, contract) is None


def test_predicate_keeps_user_text_out_of_sql_syntax():
    # An approved literal can contain quotes without becoming executable SQL.
    predicate = FilterComparison(op="eq", column_asset_id=1, parameter="region")
    value = "NL'); DROP TABLE source; --"
    sql = _predicate(predicate, {1: "region`code"}, {"region": value})
    assert sql == f"`region``code` = decode(unhex('{value.encode().hex()}'), 'UTF-8')"


def test_publish_rejects_an_unmanaged_contract_schema():
    # A pre-existing namespace owned by someone else must never receive contract writes.
    def provider(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET"
        if request.url.path == "/catalogs/marketplace":
            return httpx2.Response(200, json={"name": "marketplace"})
        assert request.url.path == f"/schemas/marketplace.{NAMESPACE.name}"
        return httpx2.Response(200, json={"name": NAMESPACE.name, "properties": {}})

    with httpx2.Client(
        transport=httpx2.MockTransport(provider), base_url="http://localhost"
    ) as client:
        with pytest.raises(ValueError, match="Target schema is not managed"):
            _publish(
                client, 42, "marketplace", {"vw_table_42": {}}, namespace=NAMESPACE
            )


def test_generated_names_normalize_and_keep_the_disambiguating_suffix():
    assert (
        _schema_name(" Customer...360 ", " Customer / Onbóarding_ ") == NAMESPACE.name
    )
    schema = _schema_name("z" * 300, "a" * 300, 1234)
    assert len(schema) == 255 and schema.endswith("_1234")
    assert len(schema.removeprefix("duc__").split("__")) == 2
    name = _view_name("TABLE" * 100, 1234)
    assert len(name) == 255 and name.startswith("vw_") and name.endswith("_1234")
    assert name != _view_name("TABLE" * 100, 1289)
    assert _view_name(" --- ", 1234) == "vw_table_1234"


def test_deployment_rejects_repeated_view_inventory_pages():
    # A provider must finish inventory before deployment can safely reserve or remove views.
    requests = []

    def provider(request):
        requests.append(request.url.params.get("page_token"))
        return httpx2.Response(200, json={"tables": [], "next_page_token": "page-2"})

    with httpx2.Client(
        transport=httpx2.MockTransport(provider), base_url="http://localhost"
    ) as client:
        with pytest.raises(ValueError, match="inventory continuation"):
            unity_views._managed_views(client, 42, "marketplace", NAMESPACE)
    assert requests == ["", "page-2"]


def test_deployment_bounds_provider_response_bytes(monkeypatch):
    # The catalog probe stops before parsing an over-budget provider response.
    monkeypatch.setattr(
        unity_views,
        "unity_catalog_http_settings",
        lambda: SimpleNamespace(max_response_bytes=16),
    )

    def provider(request):
        return httpx2.Response(200, json={"name": "fixture catalogue"})

    with httpx2.Client(
        transport=httpx2.MockTransport(provider), base_url="http://localhost"
    ) as client:
        with pytest.raises(ValueError, match="response exceeds its byte limit"):
            unity_views._request(client, "GET", "/catalogs/marketplace")


@pytest.mark.parametrize(
    ("second_table", "foreign_column"),
    [("Shipments", False), ("order_items", False), ("Shipments", True)],
)
def test_approved_view_names_follow_tables_not_columns(
    monkeypatch, second_table, foreign_column
):
    # Different tables may expose the same column name without sharing an output view.
    tables, columns = [], []
    sources = {}
    for table_id, name in [(1, "Order-Items"), (2, second_table)]:
        path = f"source.schema_{table_id}.{name}"
        identity = {
            "data_product_id": 1,
            "table_asset_id": table_id,
            "classification_code": "INTERNAL",
            "location": {
                "source_system_id": 22,
                "source_system_code": "test_source",
                "source_type": "databricks_unity_catalog",
                "environment": None,
                "canonical_uri": path,
                "catalog": "source",
                "schema_name": f"schema_{table_id}",
                "table": name,
                "physical_name": path,
                "server_reference": "test_source",
            },
        }
        sources[path] = {
            "catalog_name": "source",
            "schema_name": f"schema_{table_id}",
            "name": name,
            "table_type": "MANAGED",
            "columns": [{"name": "shared_id", "type_text": "string"}],
        }
        column_identity = {
            **identity,
            "column_asset_id": table_id + 10,
            "location": {**identity["location"], "column": "shared_id"},
        }
        if foreign_column and table_id == 1:
            # The live table also has a same-name, same-type column. Its identity still differs.
            column_identity["location"]["table"] = "OtherTable"
        tables.append(
            {
                "data_product_id": 1,
                "table_asset_id": table_id,
                "odcs_object_id": None,
                "canonical_location": path,
                "classification_code": "INTERNAL",
                "properties": {
                    "customProperties": [custom_property(ASSET_PROPERTY, identity)]
                },
                "columns": [
                    {
                        "column_asset_id": table_id + 10,
                        "odcs_property_id": None,
                        "canonical_location": path + ".shared_id",
                        "classification_code": "INTERNAL",
                        "physical_type": "string",
                        "properties": {
                            "customProperties": [
                                custom_property(ASSET_PROPERTY, column_identity)
                            ]
                        },
                    }
                ],
            }
        )
        columns.append(
            {
                "data_product_id": 1,
                "table_asset_id": table_id,
                "column_asset_id": table_id + 10,
                "action": "include",
                "reason": "Approved column",
            }
        )
    scope = ScopeSnapshot.model_validate(
        {
            "bindings_complete": True,
            "tables": tables,
            "policies": {"columns": columns},
        }
    )
    monkeypatch.setattr(unity_views, "snapshot", lambda _: scope)
    target = UnityViewSettings("http://localhost:9000", 22, "marketplace")
    revision = DataUseContractRevision(
        id=5, data_use_contract_id=42, revision_status="approved"
    )

    def provider(request: httpx2.Request) -> httpx2.Response:
        assert second_table != "order_items", (
            "Reject duplicate names before provider calls"
        )
        assert request.method == "GET"
        return httpx2.Response(200, json=sources[request.url.path.rsplit("/", 1)[-1]])

    with httpx2.Client(
        base_url=target.url, transport=httpx2.MockTransport(provider)
    ) as client:
        if second_table == "order_items":
            with pytest.raises(DeploymentNameCollision, match="duplicate view names"):
                unity_views._views(revision, target, client, NAMESPACE)
            return
        if foreign_column:
            with pytest.raises(ValueError, match="different physical table"):
                unity_views._views(revision, target, client, NAMESPACE)
            return
        views = unity_views._views(revision, target, client, NAMESPACE)
        assert set(views) == {"vw_order_items_42", "vw_shipments_42"}
        for name, view in views.items():
            assert view["name"] == name
            assert view["columns"] == [
                {"name": "shared_id", "type_text": "string", "position": 0}
            ]


@pytest.mark.parametrize(
    ("base_properties", "records", "existing_name", "expected"),
    [
        (None, {}, None, NAMESPACE.name),
        (NAMESPACE.owners, {}, NAMESPACE.name, NAMESPACE.name),
        (
            {CASE_PROPERTY: "9", ACTIVITY_PROPERTY: "99"},
            {},
            None,
            NAMESPACE.name + "_12",
        ),
        (None, {"duc__before__rename_12": {12}}, None, "duc__before__rename_12"),
        (None, {}, "duc__before__rename_12", "duc__before__rename_12"),
        ({}, {}, None, None),
        (
            {CASE_PROPERTY: "9", ACTIVITY_PROPERTY: "99"},
            {"duc__customer_360__customer_onboarding_12": {99}},
            None,
            None,
        ),
    ],
)
def test_namespace_resolves_owned_names_and_blocks_unverified_collisions(
    base_properties, records, existing_name, expected
):
    schemas = {}
    if base_properties is not None:
        schemas[NAMESPACE.name] = base_properties
    if existing_name:
        schemas[existing_name] = NAMESPACE.owners

    def provider(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET"
        if request.url.path == "/schemas":
            return httpx2.Response(
                200,
                json={
                    "schemas": [
                        {"name": name, "properties": properties}
                        for name, properties in schemas.items()
                    ]
                },
            )
        name = request.url.path.removeprefix("/schemas/marketplace.")
        if name in schemas:
            return httpx2.Response(200, json={"properties": schemas[name]})
        return httpx2.Response(404)

    with httpx2.Client(
        transport=httpx2.MockTransport(provider), base_url="http://localhost"
    ) as client:
        if expected is None:
            with pytest.raises(DeploymentNameCollision) as error:
                _select_namespace(
                    client,
                    "marketplace",
                    "Customer 360",
                    "Customer Onboarding",
                    7,
                    12,
                    records,
                )
            assert _failure_code(error.value) == ("name_collision", False)
        else:
            assert _select_namespace(
                client,
                "marketplace",
                "Customer 360",
                "Customer Onboarding",
                7,
                12,
                records,
            ) == ViewNamespace(expected, NAMESPACE.owners)


@pytest.mark.parametrize(
    "collision",
    [None, "other_table", "other_contract", "not_a_view", "concurrent_change"],
)
def test_databricks_publishes_without_overwriting_and_keeps_sibling_views(collision):
    properties = VIEW_PROPERTIES
    name = "vw_table_42"
    sibling = {
        "name": "vw_table_1289",
        "table_type": "VIEW",
        "properties": {
            **properties,
            CONTRACT_PROPERTY: "1289",
        },
    }
    view: dict[str, object] = {
        "properties": properties,
        "view_definition": "SELECT `approved` FROM `source`.`schema`.`table`",
        "columns": [{"name": "approved"}],
    }
    published: dict[str, object] | None = {
        **view,
        "name": name,
        "table_type": "VIEW",
        "view_definition": "SELECT `approved` FROM `old_revision`",
    }
    if collision == "other_table":
        published["properties"] = {**properties, TABLE_PROPERTY: "99"}
    elif collision == "other_contract":
        published["properties"] = {**properties, CONTRACT_PROPERTY: "99"}
    elif collision == "not_a_view":
        published["table_type"] = "MANAGED"
    reads = 0

    def execute(statement: str) -> None:
        nonlocal published
        assert collision is None and published is None
        assert statement.startswith(
            f"CREATE VIEW `marketplace`.`{NAMESPACE.name}`.`{name}` TBLPROPERTIES ("
        )
        for key, value in VIEW_PROPERTIES.items():
            assert f"'{key}' = '{value}'" in statement
        assert statement.endswith("AS SELECT `approved` FROM `source`.`schema`.`table`")
        published = {
            **view,
            "name": name,
            "table_type": "VIEW",
            "properties": {**properties, "provider.property": "value"},
        }

    def provider(request: httpx2.Request) -> httpx2.Response:
        nonlocal published, reads
        if request.method == "DELETE":
            assert (
                collision is None
                and request.url.path == f"/tables/marketplace.{NAMESPACE.name}.{name}"
            )
            published = None
            return httpx2.Response(204)
        assert request.method == "GET"
        if request.url.path == "/catalogs/marketplace":
            return httpx2.Response(200, json={"name": "marketplace"})
        if request.url.path == f"/schemas/marketplace.{NAMESPACE.name}":
            return httpx2.Response(200, json={"properties": NAMESPACE.owners})
        if request.url.path == "/tables":
            return httpx2.Response(
                200, json={"tables": [sibling, published] if published else [sibling]}
            )
        if request.url.path == f"/tables/marketplace.{NAMESPACE.name}.vw_new_42":
            return httpx2.Response(404)
        assert request.url.path == f"/tables/marketplace.{NAMESPACE.name}.{name}"
        reads += 1
        if collision == "concurrent_change" and reads > 1:
            return httpx2.Response(
                200,
                json={
                    **view,
                    "table_type": "VIEW",
                    "properties": {**properties, TABLE_PROPERTY: "99"},
                },
            )
        return (
            httpx2.Response(200, json=published) if published else httpx2.Response(404)
        )

    with httpx2.Client(
        transport=httpx2.MockTransport(provider), base_url="http://localhost"
    ) as client:
        if collision:
            message = (
                "Refusing to delete" if collision == "concurrent_change" else "occupied"
            )
            views = {name: view}
            if collision != "concurrent_change":
                # The free name must not be written before the occupied one is checked.
                views = {"vw_new_42": view, **views}
            with pytest.raises(DeploymentNameCollision, match=message):
                _publish(
                    client,
                    42,
                    "marketplace",
                    views,
                    namespace=NAMESPACE,
                    execute_ddl=execute,
                )
            return
        _publish(
            client,
            42,
            "marketplace",
            {name: view},
            namespace=NAMESPACE,
            execute_ddl=execute,
        )
        _publish(
            client,
            42,
            "marketplace",
            {name: view},
            namespace=NAMESPACE,
            execute_ddl=lambda _: pytest.fail("A verified view must not be recreated"),
        )


@postgres_only
def test_schema_reservations_follow_the_physical_catalog_not_registration(world: World):
    activity_id = world.contract.use_case_activity_id
    owners = {CASE_PROPERTY: str(world.case.id), ACTIVITY_PROPERTY: str(activity_id)}
    target = UnityViewSettings("http://localhost:9000", 22, "marketplace")
    world.contract.unity_view_targets = [
        UnityViewSettings(target.url, 41, target.catalog).receipt(
            ViewNamespace("duc__prior__activity", owners)
        ),
        UnityViewSettings(target.url, 41, "another_catalog").receipt(
            ViewNamespace("duc__different__destination", owners)
        ),
    ]
    world.db.flush()
    assert _recorded_schemas(world.db, target) == {
        "duc__prior__activity": {activity_id}
    }


@postgres_only
def test_sharing_kind_uses_requester_and_every_product_domain(world: World):
    # Functional ownership makes the requester a member of the use case's Data Domain.
    assert _sharing_kind(world.db, world.contract) == "within_domain"
    other = Domain(
        name="Other contract domain", description="", functional_owner_id=world.owner.id
    )
    world.db.add(other)
    world.db.flush()
    world.products[1].domain_id = other.id
    assert _sharing_kind(world.db, world.contract) == "cross_domain"


@pytest.mark.usefixtures("application_catalogue")
@postgres_only
@pytest.mark.skipif(
    not os.environ.get("DUC_LIVE_UNITY_URL"), reason="requires the local Unity demo"
)
def test_publish_approve_and_deploy_to_real_catalog(
    world: World, monkeypatch: pytest.MonkeyPatch
):
    # Publish two products with two physical outputs each and retain the first table for policy assertions.
    url = os.environ["DUC_LIVE_UNITY_URL"]
    source_name = ".".join(PARTS)
    with httpx.Client(base_url=f"{url}/api/2.1/unity-catalog", timeout=10) as uc:
        db, product = world.db, world.products[0]
        product.name = "Actuarial assumption sets"
        domain = db.get(Domain, product.domain_id)
        assert domain is not None
        domain.functional_owner_id = world.owner.id
        source = SourceSystem(
            code=f"live_unity_{uuid4().hex}",
            name="Local Unity Catalog",
            source_type="unity_catalog",
            environment="test",
            data_domain_id=product.domain_id,
        )
        db.add(source)
        db.flush()
        endpoint = urlsplit(url)
        assert endpoint.hostname and endpoint.port
        membership = UserDomainResponsibility(
            user_id=world.requester.id, domain_id=product.domain_id, role="steward"
        )
        db.add_all(
            [
                membership,
                SourceSystemConnection(
                    source_system_id=source.id,
                    connector_type="unity_catalog",
                    host=endpoint.hostname,
                    port=endpoint.port,
                    is_enabled=True,
                    username="token",
                    connection_options_json={
                        "protocol": endpoint.scheme,
                        "authentication": "none",
                    },
                ),
            ]
        )
        kinds = {kind.code: kind.id for kind in db.scalars(select(AssetType))}
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        assert contains is not None

        def register_table(
            owner_product_id: int, parts: tuple[str, str, str]
        ) -> tuple[Asset, dict[str, int]]:
            # Register the actual provider output and the metadata used to validate policy.
            response = uc.get(f"/tables/{'.'.join(parts)}")
            response.raise_for_status()
            source_table = response.json()
            table = Asset(
                name=parts[-1],
                description="Actuarial assumption set reference data",
                asset_type_id=kinds["table"],
                source_system_id=source.id,
                external_qualified_name=qualified_name(source.code, *parts),
                metadata_json={"table_type": source_table["table_type"]},
            )
            db.add(table)
            db.flush()
            db.add(
                DataProductAsset(data_product_id=owner_product_id, asset_id=table.id)
            )
            columns = {}
            for field in source_table["columns"]:
                column = Asset(
                    name=field["name"],
                    description=field.get("comment")
                    or "Actuarial assumption set attribute",
                    asset_type_id=kinds["column"],
                    source_system_id=source.id,
                    external_qualified_name=qualified_name(
                        source.code, *parts, field["name"]
                    ),
                    metadata_json={
                        "native_type": field["type_text"],
                        "nullable": field["nullable"],
                        "position": field["position"],
                    },
                )
                db.add(column)
                db.flush()
                db.add(
                    AssetRelationship(
                        source_asset_id=table.id,
                        target_asset_id=column.id,
                        relationship_type_id=contains,
                    )
                )
                columns[column.name] = column.id
            db.flush()
            return table, columns

        second_product = world.products[1]
        second_owner = User(
            username=f"unity-owner-{uuid4().hex}",
            email="unity-owner@example.test",
            password="unused",
        )
        db.add(second_owner)
        db.flush()
        second_product.data_product_owner_id = second_owner.id
        db.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id.in_([product.id, second_product.id])
            )
        )
        table, columns = register_table(product.id, PARTS)
        outputs = [PARTS[-1]]
        for owner_product, table_name in [
            (product, "dim_reserve_estimate"),
            (second_product, "dim_valuation_run"),
            (second_product, "fact_reserve_movement"),
        ]:
            register_table(owner_product.id, (*PARTS[:2], table_name))
            outputs.append(table_name)
        release = publish_fixture(db, product)
        publish_fixture(db, second_product)
        assert product.status == second_product.status == "published"
        db.commit()

        # Commit masking, filtering and exclusion together with the accountable owner's approval.
        contract = service.create_data_use_contract(request(world), db, world.requester)
        flow = OwnerWorkflow(db, world.owner, get_revision_runtime())
        scope = flow.scope(contract.id, product.id)
        policies = flow.pointer(contract.id, False, True).policies
        assert policies is not None
        by_id = {column.column_asset_id: column for column in policies.columns}
        by_id[columns["updated_at"]].action = "exclude"
        masked = by_id[columns["display_name"]]
        masked.action = "mask"
        masked.masking_policy_id = "redact"
        masked.masking_policy_version = "1"
        masked.expected_output_type = "string"
        masked.parameters = {"replacement": "restricted"}
        policies.row_filters.append(
            RowFilterPolicy(
                filter_id=uuid4(),
                data_product_id=product.id,
                table_asset_id=table.id,
                predicate=FilterComparison(
                    op="eq", column_asset_id=columns["is_current"], parameter="current"
                ),
                referenced_column_asset_ids=[columns["is_current"]],
                parameters={"current": True},
                reason="Use current assumptions only",
            )
        )
        family = f"duc_catalog_test_{uuid4().hex[:12]}"
        internal, sharing = f"{family}_internal", f"{family}_sharing"
        schema = _schema_name(contract.use_case.name, contract.use_case_activity.name)
        suffix = f"{schema}.{_view_name(PARTS[-1], contract.id)}"
        name = f"{internal}.{suffix}"
        assert uc.get(f"/tables/{name}").status_code == 404
        flow.decision(
            contract.id,
            product.id,
            expected_revision_id=scope.revision_id,
            expected_scope_hash=scope.scope_hash,
            key=uuid4(),
            decision="approved",
            reason="Approved actuarial analysis",
            policies=policies,
            addendum_reason="Restrict this use to current assumptions and protect labels",
        )
        try:
            assert contract.effective_revision_id is None
            deploy_pending(db, contract.id)
            assert contract.implemented_revision_id is None
            assert uc.get(f"/tables/{name}").status_code == 404
            # Only the administrator can choose catalogs returned by this live registration.
            for catalog in (internal, sharing):
                uc.post("/catalogs", json={"name": catalog}).raise_for_status()
            with pytest.raises(HTTPException) as unauthorized:
                read_marketplace_catalogs(source.id, db, world.requester)
            assert unauthorized.value.status_code == 403
            world.owner.role = "admin"
            db.commit()
            # Deployment destinations must first be assigned to the Product's Domain through published catalog mappings.
            from app.source_systems.scan_schemas import (
                DomainRuleInput,
                PolicyInput,
                ScopeRuleInput,
            )
            from app.source_systems.scan_service import (
                get_policy,
                preview,
                publish,
                save_draft,
            )

            mappings = [(catalog, str(uuid4())) for catalog in (internal, sharing)]
            policy = save_draft(
                db,
                world.owner,
                source.id,
                PolicyInput(
                    catalog_review_enabled=True,
                    default_scan_action="exclude",
                    scope_rules=[
                        ScopeRuleInput(
                            name=catalog,
                            kind="catalog",
                            pattern=catalog,
                            action="include",
                            logical_key=key,
                        )
                        for catalog, key in mappings
                    ],
                    domain_rules=[
                        DomainRuleInput(
                            name=catalog,
                            kind="catalog",
                            pattern=catalog,
                            action="domain",
                            domain_id=product.domain_id,
                            logical_key=key,
                        )
                        for catalog, key in mappings
                    ],
                ),
            )
            reviewed = preview(db, source, get_policy(db, source.id, policy.id))
            publish(db, world.owner, source.id, policy.id, reviewed.token, False)
            settings = read_marketplace_catalogs(source.id, db, world.owner)
            available = list_marketplace_catalogs(source.id, db, world.owner)
            assert internal in available.catalogs and sharing in available.catalogs
            rows = [
                MarketplaceCatalogRow(
                    domain_id=row.domain_id,
                    domain_name=row.domain_name,
                    within_domain=internal,
                    cross_domain=sharing,
                )
                if row.domain_id == product.domain_id
                else row
                for row in settings.domains
            ]
            save_marketplace_catalogs(
                source.id,
                MarketplaceCatalogUpdate(revision=settings.revision, domains=rows),
                db,
                world.owner,
            )
            # A second registration starts with its own empty assignments.
            secondary = SourceSystem(
                code=f"secondary_{uuid4().hex}",
                name="Another Unity Catalog registration",
                source_type="unity_catalog",
            )
            db.add(secondary)
            db.flush()
            assert all(
                row.within_domain is None and row.cross_domain is None
                for row in read_marketplace_catalogs(
                    secondary.id, db, world.owner
                ).domains
            )
            db.commit()
            # A configured destination still receives nothing until the second owner approves.
            deploy_pending(db, contract.id)
            assert uc.get(f"/schemas/{internal}.{schema}").status_code == 404
            second_flow = OwnerWorkflow(db, second_owner, get_revision_runtime())
            second_scope = second_flow.scope(contract.id, second_product.id)
            second_flow.decision(
                contract.id,
                second_product.id,
                expected_revision_id=second_scope.revision_id,
                expected_scope_hash=second_scope.scope_hash,
                key=uuid4(),
                decision="approved",
                reason="Approved second product",
            )
            # Run the production poller's batch against this test's isolated transaction.
            monkeypatch.setattr(unity_views, "SessionLocal", lambda: nullcontext(db))
            assert contract.deployment_state == "queued"
            # A second worker cannot start while the first owns the external write fence.
            with db.get_bind().engine.connect() as connection:
                fence = AdvisoryLock.acquire(
                    connection, deployment_lock_name(contract.id)
                )
                assert fence is not None
                try:
                    unity_views._deploy_batch()
                    assert contract.deployment_attempts == 0
                finally:
                    fence.release()
            approved_revision = contract.effective_revision_id
            assert approved_revision is not None

            def unreachable(request: httpx2.Request) -> httpx2.Response:
                # Simulate an outage at the provider boundary and ensure the DB work was committed.
                assert not db.in_transaction()
                raise httpx2.ConnectError(
                    "private provider diagnostics", request=request
                )

            def denied(request: httpx2.Request) -> httpx2.Response:
                # Permission errors should wait for operator intervention.
                return httpx2.Response(403, request=request)

            for transport, expected_state, expected_error in (
                (unreachable, "retry_scheduled", "catalog_unreachable"),
                (denied, "blocked", "catalog_permission"),
            ):
                with monkeypatch.context() as outage:
                    outage.setattr(
                        unity_views,
                        "_client",
                        lambda target, transport=transport: httpx2.Client(
                            base_url=target.url,
                            transport=httpx2.MockTransport(transport),
                        ),
                    )
                    unity_views._deploy_batch()
                    assert contract.deployment_state == expected_state
                    assert contract.deployment_error == expected_error
                    assert contract.status == "approved"
                    assert contract.implemented_revision_id is None
                    assert uc.get(f"/schemas/{internal}.{schema}").status_code == 404
                    if expected_state == "retry_scheduled":
                        next_attempt = contract.deployment_next_attempt_at
                        assert (
                            next_attempt is not None and next_attempt > deployment_now()
                        )
                        unity_views._deploy_batch()
                        assert contract.deployment_attempts == 1
                        contract.deployment_next_attempt_at = deployment_now()
                        db.commit()
            with pytest.raises(HTTPException) as forbidden:
                retry_deployment(db, contract.id, world.requester)
            assert forbidden.value.status_code == 403
            retry_deployment(db, contract.id, world.owner)
            assert contract.deployment_attempts == 0
            # A crashed worker's expired lease lets the worker reclaim the same approved revision.
            contract.deployment_state = "deploying"
            contract.deployment_lease_until = deployment_now() - timedelta(seconds=1)
            db.commit()
            unity_views._deploy_batch()
            assert contract.implemented_revision_id == approved_revision
            assert contract.deployment_state == "deployed"
            assert contract.deployment_error is None
            schema_response = uc.get(f"/schemas/{internal}.{schema}")
            schema_response.raise_for_status()
            assert schema_response.json()["properties"][ACTIVITY_PROPERTY] == str(
                contract.use_case_activity_id
            )
            inventory = uc.get(
                "/tables", params={"catalog_name": internal, "schema_name": schema}
            )
            inventory.raise_for_status()
            assert {
                (item["name"], item["table_type"])
                for item in inventory.json()["tables"]
            } == {
                (_view_name(table_name, contract.id), "VIEW") for table_name in outputs
            }
            view_response = uc.get(f"/tables/{name}")
            view_response.raise_for_status()
            view = view_response.json()
            assert view["table_type"] == "VIEW"
            assert "updated_at" not in {column["name"] for column in view["columns"]}
            assert (
                "CASE WHEN `display_name` IS NULL THEN NULL ELSE"
                in view["view_definition"]
            )
            assert (
                "FROM `actuarial_data`.`gold_actuarial`.`dim_assumption_set` WHERE `is_current` = true"
                in view["view_definition"]
            )
            assert [
                dependency["table"]["table_full_name"]
                for dependency in view["view_dependencies"]["dependencies"]
            ] == [source_name]

            # A proposed amendment leaves the deployed definition intact until approval.
            first_revision_id = contract.implemented_revision_id
            assert first_revision_id is not None
            requester = OwnerWorkflow(db, world.requester, get_revision_runtime())
            proposal = requester._proposal(
                requester.revision(contract.id, first_revision_id)
            )
            proposal.policies.row_filters[0].parameters = {"current": False}
            # Generate the same validated portable predicate preview that accompanies an amendment.
            requester._validated(contract, proposal, replace_policies=True)
            requester.amendment(
                contract.id,
                ConsumerAmendmentRequest.model_validate(
                    {
                        **proposal.model_dump(mode="json"),
                        "idempotency_key": uuid4(),
                        "change_summary": "Use historic assumptions for retrospective analysis",
                    }
                ),
            )
            deploy_pending(db, contract.id)
            assert (
                uc.get(f"/tables/{name}").json()["view_definition"]
                == view["view_definition"]
            )

            # A requester outside the use case domain turns the new approved revision into cross-domain sharing.
            db.delete(membership)
            db.commit()
            amended = flow.scope(contract.id, product.id)
            flow.decision(
                contract.id,
                product.id,
                expected_revision_id=amended.revision_id,
                expected_scope_hash=amended.scope_hash,
                key=uuid4(),
                decision="approved",
                reason="Approved retrospective analysis",
            )
            deploy_pending(db, contract.id)
            assert (
                contract.implemented_revision_id
                == contract.effective_revision_id
                != first_revision_id
            )
            assert uc.get(f"/tables/{name}").status_code == 404
            amendment_response = uc.get(f"/tables/{sharing}.{suffix}")
            amendment_response.raise_for_status()
            amended_view = amendment_response.json()
            assert amended_view["view_definition"].endswith(
                "WHERE `is_current` = false"
            )
            for table_name in outputs:
                # Reassignment withdraws every managed view from the previous namespace.
                view_name = f"{schema}.{_view_name(table_name, contract.id)}"
                assert uc.get(f"/tables/{internal}.{view_name}").status_code == 404
                uc.get(f"/tables/{sharing}.{view_name}").raise_for_status()
            # Preserve the live catalog response before the test removes its own view and rolls back PostgreSQL.
            evidence = os.environ.get("DUC_LIVE_EVIDENCE")
            if evidence:
                Path(evidence).write_text(
                    json.dumps(
                        {
                            "publication": release.model_dump(mode="json"),
                            "contract_id": contract.id,
                            "effective_revision_id": contract.effective_revision_id,
                            "implemented_revision_id": contract.implemented_revision_id,
                            "initial_view": view,
                            "amended_view": amended_view,
                        },
                        indent=2,
                    )
                    + "\n"
                )
        finally:
            # Remove only the temporary provider catalogs owned by this test.
            for catalog in (internal, sharing):
                if uc.get(f"/catalogs/{catalog}").is_success:
                    uc.delete(
                        f"/catalogs/{catalog}", params={"force": "true"}
                    ).raise_for_status()
