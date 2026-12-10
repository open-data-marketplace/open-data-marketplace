"""Real HTTP, policy and inheritance behavior on rollback-isolated PostgreSQL."""

from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event, func, select, update

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.model import AuditRecord
from app.classifications.definitions import ClassificationTargetType
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import TargetReference
from app.classifications.service import ClassificationService
from app.core.database.session import engine
from app.critical_data_elements.enums import Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_products import publication_service
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.tags.models import Tag, TagAssignment
from tests.publication_fixture import publish_fixture
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as world_fixture

world = world_fixture
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test",
)
BASE = "/api/classifications"
ASSIGNMENTS = "/api/classification-assignments"


@dataclass
class Graph:
    # The real published Product-Term path connects a CDE to one mapped table and its columns.
    world: World
    refs: dict[str, dict[str, str | int]]
    assets: dict[str, Asset]
    containment: list[AssetRelationship]
    product_link: DataProductAsset


def ref(kind: str, identity: int) -> dict[str, str | int]:
    # Fixtures use persisted IDs and exact public target codes.
    return {"target_type": kind, "target_id": identity}


@pytest.fixture
def graph(world: World) -> Graph:
    # Database namespaces and unrelated sibling tables exercise actual containment, not arbitrary graph edges.
    db = world.db
    types = {row.code: row.id for row in db.scalars(select(AssetType))}
    namespace = f"mysql://classification/{uuid4().hex}"
    assets = {
        key: Asset(
            name=f"classification-{uuid4().hex}-{key}",
            asset_type_id=types[kind],
            # A published output and all its physical columns belong to the same Source.
            source_system_id=world.sources["Payments"].id
            if key in {"table", "column", "sibling"}
            else None,
            origin="manual",
            external_qualified_name=f"{namespace}/table/{key}"
            if key in {"column", "sibling"}
            else f"{namespace}/{key}",
            metadata_json={
                "native_type": "BIGINT",
                "nullable": False,
                "constraints": [],
            }
            if kind == "column"
            else {
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        )
        for key, kind in (
            ("database", "database"),
            ("schema", "schema"),
            ("table", "table"),
            ("column", "column"),
            ("other", "table"),
            ("sibling", "column"),
        )
    }
    db.add_all(assets.values())
    db.flush()
    contains_id = db.scalars(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    ).one()
    relationships = [
        AssetRelationship(
            relationship_type_id=contains_id,
            source_asset_id=assets[parent].id,
            target_asset_id=assets[child].id,
        )
        for parent, child in (
            ("database", "schema"),
            ("schema", "table"),
            ("table", "column"),
            ("table", "sibling"),
        )
    ]
    db.add_all(relationships)
    cde = CriticalDataElement(
        business_term_id=world.targets[0]["business_term"],
        data_domain_id=world.domains[0].id,
        criticality=Criticality.HIGH,
        justification="Regulatory reporting depends on the mapped account records.",
        created_by=world.actor.id,
    )
    private = CriticalDataElement(
        business_term_id=world.targets[1]["business_term"],
        data_domain_id=world.domains[1].id,
        criticality=Criticality.HIGH,
        justification="Private governance context.",
        created_by=world.actor.id,
    )
    db.add_all([cde, private])
    db.flush()
    link = DataProductAsset(
        data_product_id=world.targets[0]["data_product"],
        asset_id=assets["table"].id,
    )
    db.add_all(
        [
            link,
            DataProductBusinessTerm(
                data_product_id=world.targets[0]["data_product"],
                business_term_id=cde.business_term_id,
                state="published",
                created_by_user_id=world.actor.id,
                updated_by_user_id=world.actor.id,
            ),
        ]
    )
    db.commit()
    refs = {key: ref("DATA_ASSET", row.id) for key, row in assets.items()}
    refs.update(
        cde=ref("CRITICAL_DATA_ELEMENT", cde.id),
        private=ref("CRITICAL_DATA_ELEMENT", private.id),
        product=ref("DATA_PRODUCT", world.targets[0]["data_product"]),
        tag=ref("TAG", world.tags[0].id),
    )
    return Graph(world, refs, assets, relationships, link)


def level_id(world: World, code: str) -> int:
    # Required reference records come from Alembic, never demo initialization.
    return world.db.scalars(
        select(Classification.id).where(Classification.code == code)
    ).one()


def publish_semantic_product(graph: Graph) -> None:
    # Direct and Tag-origin CDE paths both require an actual published Product declaration.
    product = graph.world.db.get_one(
        DataProduct, graph.world.targets[0]["data_product"]
    )
    if product.current_published_version is None:
        publish_fixture(graph.world.db, product, actor=graph.world.users["admin"])
        graph.world.db.commit()


def assign(
    graph: Graph, key: str, code: str = "CONFIDENTIAL", *, publish_product: bool = True
) -> dict:
    # Exercise real administrator checks, optimistic locking and atomic audit writes.
    if key in {"cde", "private"} and publish_product:
        publish_semantic_product(graph)
    response = graph.world.client.post(
        ASSIGNMENTS,
        json={**graph.refs[key], "classification_id": level_id(graph.world, code)},
    )
    assert response.status_code == 201, response.text
    assert response.headers["etag"] == '"1"'
    return response.json()


def effective(graph: Graph, key: str) -> dict:
    # Individual and batch endpoints share the same public entity-reference vocabulary.
    target = graph.refs[key]
    response = graph.world.client.get(
        f"{BASE}/effective/{target['target_type']}/{target['target_id']}"
    )
    assert response.status_code == 200, response.text
    return response.json()


def tag(graph: Graph, key: str) -> None:
    # Global labels may be attached directly only to the existing Tag-supported types.
    if key in {"cde", "private"}:
        publish_semantic_product(graph)
    target = graph.refs[key]
    graph.world.db.add(
        TagAssignment(
            tag_id=graph.world.tags[0].id,
            entity_type=str(target["target_type"]).lower(),
            entity_id=target["target_id"],
            assigned_by=graph.world.actor.id,
        )
    )
    graph.world.db.commit()


@pytest.mark.parametrize(
    "source,target",
    [
        ("database", "table"),
        ("database", "column"),
        ("table", "column"),
        ("cde", "table"),
        ("cde", "column"),
        ("product", "table"),
        ("product", "column"),
    ],
)
def test_five_rules_without_tag(graph: Graph, source: str, target: str) -> None:
    # Supported inheritance is directional and cannot reach unrelated Assets.
    assign(graph, source)
    result = effective(graph, target)
    assert result["effective_classification"] == {"code": "CONFIDENTIAL", "rank": 3}
    assert result["is_inherited"] and result["direct_classification"] is None
    assert result["inherited_from"][0]["target_name"]
    assert all(part["target_name"] for part in result["inherited_from"][0]["path"])
    assert result["inherited_from"][0]["target_id"] == graph.refs[source]["target_id"]
    assert (
        effective(graph, "other")["effective_classification"]["code"] == "UNCLASSIFIED"
    )


@pytest.mark.parametrize(
    "tagged,target",
    [
        ("column", "column"),
        ("table", "column"),
        ("database", "column"),
        ("cde", "column"),
        ("product", "column"),
    ],
)
def test_tag_transitive_paths(graph: Graph, tagged: str, target: str) -> None:
    # Classified Tags can feed Asset containment, CDE mappings or Product membership, and nothing else.
    tag(graph, tagged)
    assign(graph, "tag", "HIGHLY_CONFIDENTIAL")
    result = effective(graph, target)
    assert result["effective_classification"]["rank"] == 4
    source = result["inherited_from"][0]
    assert (
        source["target_type"] == "TAG"
        and {key: source["path"][0][key] for key in ("target_type", "target_id")}
        == graph.refs["tag"]
    )
    assert {
        key: source["path"][-1][key] for key in ("target_type", "target_id")
    } == graph.refs[target]


def test_highest_wins_all_winning_sources_and_batch_consistency(graph: Graph) -> None:
    # A lower direct decision never masks either equal highest inherited origin.
    assign(graph, "column", "INTERNAL")
    assign(graph, "database", "HIGHLY_CONFIDENTIAL")
    assign(graph, "product", "HIGHLY_CONFIDENTIAL")
    assign(graph, "cde", "CONFIDENTIAL")
    result = effective(graph, "column")
    assert result["direct_classification"]["rank"] == 2
    assert result["effective_classification"]["rank"] == 4
    assert {row["target_type"] for row in result["inherited_from"]} == {
        "DATA_ASSET",
        "DATA_PRODUCT",
    }
    assert result == effective(graph, "column")
    targets = [graph.refs[key] for key in ("column", "table", "other", "column")]
    batch = graph.world.client.post(
        f"{BASE}/effective/batch", json={"targets": targets}
    )
    assert batch.status_code == 200, batch.text
    assert batch.json() == [
        effective(graph, key) for key in ("column", "table", "other", "column")
    ]


def test_one_way_rules_and_no_arbitrary_relationship_propagation(graph: Graph) -> None:
    # A column's designation cannot flow upward, to sibling columns, or backward into its Product.
    assign(graph, "column")
    for key in ("table", "database", "product", "cde", "sibling"):
        assert (
            effective(graph, key)["effective_classification"]["code"] == "UNCLASSIFIED"
        )
    # A Tag on the Business Term is deliberately outside Rule 5.
    graph.world.db.add(
        TagAssignment(
            tag_id=graph.world.tags[0].id,
            entity_type="business_term",
            entity_id=graph.world.targets[0]["business_term"],
            assigned_by=graph.world.actor.id,
        )
    )
    graph.world.db.commit()
    assign(graph, "tag", "HIGHLY_CONFIDENTIAL")
    assert (
        effective(graph, "column")["effective_classification"]["code"] == "CONFIDENTIAL"
    )


def test_column_only_mapping_requires_a_formal_explicit_parent_before_propagation(
    graph: Graph,
) -> None:
    # Replace the table membership explicitly to expose only the precisely mapped column.
    graph.world.db.delete(graph.product_link)
    graph.world.db.flush()
    graph.product_link = DataProductAsset(
        data_product_id=graph.product_link.data_product_id,
        asset_id=graph.assets["column"].id,
    )
    graph.world.db.add(graph.product_link)
    graph.world.db.commit()
    assign(graph, "cde", publish_product=False)
    with pytest.raises(HTTPException, match="explicit table/view parent"):
        with publication_service.publication_operation(graph.world.db):
            publish_fixture(
                graph.world.db,
                graph.world.db.get_one(
                    DataProduct, graph.world.targets[0]["data_product"]
                ),
                actor=graph.world.actor,
            )
    assert effective(graph, "cde")["effective_classification"]["rank"] == 3
    assert effective(graph, "column")["effective_classification"]["rank"] is None
    assert effective(graph, "table")["effective_classification"]["rank"] is None
    assert effective(graph, "sibling")["effective_classification"]["rank"] is None


@pytest.mark.parametrize(
    "change",
    [
        "term_draft",
        "term_retired",
        "product_design",
        "product_retired",
        "asset_archived",
    ],
)
def test_cde_semantic_mapping_requires_published_available_context(
    graph: Graph, change: str
) -> None:
    # CDE labels reach physical Assets only through the established published semantic mapping.
    assign(graph, "cde", publish_product=change != "product_design")
    assert effective(graph, "column")["effective_classification"]["rank"] == (
        None if change == "product_design" else 3
    )
    db = graph.world.db
    if change.startswith("term_"):
        db.execute(
            update(DataProductBusinessTerm)
            .where(
                DataProductBusinessTerm.business_term_id
                == graph.world.targets[0]["business_term"]
            )
            .values(state=change.removeprefix("term_"))
        )
    elif change.startswith("product_"):
        db.execute(
            update(DataProduct)
            .where(DataProduct.id == graph.world.targets[0]["data_product"])
            .values(status=change.removeprefix("product_"))
        )
    else:
        graph.assets["table"].status = "archived"
    db.commit()
    assert effective(graph, "cde")["effective_classification"]["rank"] == 3
    assert effective(graph, "column")["effective_classification"]["rank"] is None
    # The Product helps identify mapped Assets; it never inherits a classification from the CDE.
    assert effective(graph, "product")["effective_classification"]["rank"] is None
    page = graph.world.client.get(
        f"{BASE}/CONFIDENTIAL/entities", params={"limit": 100}
    )
    assert page.status_code == 200, page.text
    assert page.json()["counts"]["data_assets"] == 0


@pytest.mark.parametrize("namespace_type", ["catalog", "schema", "view"])
def test_namespace_labels_are_local_even_when_a_database_path_crosses_them(
    graph: Graph, namespace_type: str
) -> None:
    # Namespace/view context can carry a database-to-column path without becoming an extra propagation origin.
    db = graph.world.db
    type_id = db.scalars(
        select(AssetType.id).where(AssetType.code == namespace_type)
    ).one()
    namespace = Asset(
        name=f"classification-context-{uuid4().hex}",
        asset_type_id=type_id,
        origin="manual",
    )
    db.add(namespace)
    db.flush()
    db.delete(graph.containment[2])
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=graph.containment[0].relationship_type_id,
                source_asset_id=parent,
                target_asset_id=child,
            )
            for parent, child in (
                (graph.assets["database"].id, namespace.id),
                (namespace.id, graph.assets["column"].id),
            )
        ]
    )
    db.commit()
    graph.refs["namespace"] = ref("DATA_ASSET", namespace.id)
    tag(graph, "namespace")
    assign(graph, "tag", "HIGHLY_CONFIDENTIAL")
    assert effective(graph, "namespace")["effective_classification"]["rank"] == 4
    assert effective(graph, "column")["effective_classification"]["rank"] is None
    assign(graph, "database", "CONFIDENTIAL")
    assert effective(graph, "column")["effective_classification"]["rank"] == 3
    page = graph.world.client.get(
        f"{BASE}/HIGHLY_CONFIDENTIAL/entities", params={"entity_type": "data_asset"}
    )
    assert page.status_code == 200, page.text
    assert graph.assets["column"].id not in [
        item["id"] for item in page.json()["results"]
    ]


@pytest.mark.parametrize("source", ["cde", "product", "tag"])
def test_retirement_or_inactivation_does_not_remove_direct_classification(
    graph: Graph, source: str
) -> None:
    # Existing confidentiality decisions remain independent of CDE/Product lifecycle and Tag activation.
    if source == "tag":
        tag(graph, "table")
    assign(graph, source)
    db = graph.world.db
    if source == "cde":
        # Retirement must carry the real governance actor/timestamp instead of constructing an invalid historical record.
        path = f"/api/critical-data-elements/{graph.refs[source]['target_id']}"
        detail = graph.world.client.get(path)
        assert detail.status_code == 200, detail.text
        retired = graph.world.client.post(
            f"{path}/retire", headers={"If-Match": detail.headers["etag"]}
        )
        assert retired.status_code == 200, retired.text
    elif source == "product":
        db.execute(
            update(DataProduct)
            .where(DataProduct.id == graph.refs[source]["target_id"])
            .values(status="retired")
        )
    else:
        db.execute(
            update(Tag)
            .where(Tag.id == graph.refs[source]["target_id"])
            .values(is_active=False)
        )
    db.commit()
    assert effective(graph, source)["direct_classification"]["rank"] == 3
    assert effective(graph, "column")["effective_classification"]["rank"] == 3


def test_relationship_removal_and_readdition_take_effect_immediately(
    graph: Graph,
) -> None:
    # No cached effective values survive a committed relationship edit.
    assign(graph, "database")
    assert effective(graph, "column")["effective_classification"]["rank"] == 3
    edge = graph.containment[1]
    graph.world.db.delete(edge)
    graph.world.db.commit()
    assert effective(graph, "column")["effective_classification"]["rank"] is None
    graph.world.db.add(
        AssetRelationship(
            relationship_type_id=edge.relationship_type_id,
            source_asset_id=edge.source_asset_id,
            target_asset_id=edge.target_asset_id,
        )
    )
    graph.world.db.commit()
    assert effective(graph, "column")["effective_classification"]["rank"] == 3


@pytest.mark.parametrize("source", ["product", "cde", "tag"])
def test_removing_semantic_product_or_tag_path(graph: Graph, source: str) -> None:
    # Removing any existing association removes exactly that inheritance path on the next request.
    if source == "tag":
        tag(graph, "table")
    assign(graph, source)
    assert effective(graph, "column")["effective_classification"]["rank"] == 3
    db = graph.world.db
    if source == "product":
        db.delete(graph.product_link)
    elif source == "cde":
        db.execute(
            delete(DataProductBusinessTerm).where(
                DataProductBusinessTerm.business_term_id
                == graph.world.targets[0]["business_term"]
            )
        )
    else:
        db.execute(
            delete(TagAssignment).where(TagAssignment.tag_id == graph.world.tags[0].id)
        )
    db.commit()
    assert effective(graph, "column")["effective_classification"]["rank"] is None
    # Reattaching the same semantic relationship immediately restores its inherited decision.
    if source == "product":
        db.add(
            DataProductAsset(
                data_product_id=graph.world.targets[0]["data_product"],
                asset_id=graph.assets["table"].id,
            )
        )
    elif source == "cde":
        db.add(
            DataProductBusinessTerm(
                data_product_id=graph.world.targets[0]["data_product"],
                business_term_id=graph.world.targets[0]["business_term"],
                state="published",
                created_by_user_id=graph.world.actor.id,
                updated_by_user_id=graph.world.actor.id,
            )
        )
    else:
        tag(graph, "table")
    db.commit()
    assert effective(graph, "column")["effective_classification"]["rank"] == 3


@pytest.mark.parametrize("key", ["table", "cde", "product", "tag"])
def test_crud_uniqueness_concurrency_and_target_preservation(
    graph: Graph, key: str
) -> None:
    # All target types share one assignment API and the established 428/412 precondition behavior.
    row = assign(graph, key, "INTERNAL")
    client = graph.world.client
    payload = {"classification_id": level_id(graph.world, "PUBLIC")}
    assert (
        client.post(ASSIGNMENTS, json={**graph.refs[key], **payload}).status_code == 409
    )
    assert client.patch(f"{ASSIGNMENTS}/{row['id']}", json=payload).status_code == 428
    assert (
        client.patch(
            f"{ASSIGNMENTS}/{row['id']}", json=payload, headers={"If-Match": "nonsense"}
        ).status_code
        == 400
    )
    changed = client.patch(
        f"{ASSIGNMENTS}/{row['id']}", json=payload, headers={"If-Match": '"1"'}
    )
    assert changed.status_code == 200, changed.text
    assert changed.headers["etag"] == '"2"'
    assert changed.json()["classification"]["code"] == "PUBLIC"
    assert (
        client.delete(
            f"{ASSIGNMENTS}/{row['id']}", headers={"If-Match": '"1"'}
        ).status_code
        == 412
    )
    assert (
        client.delete(
            f"{ASSIGNMENTS}/{row['id']}", headers={"If-Match": '"2"'}
        ).status_code
        == 204
    )
    assert effective(graph, key)["effective_classification"]["code"] == "UNCLASSIFIED"


def test_removing_direct_assignment_reveals_lower_inheritance(graph: Graph) -> None:
    # Removing the highest direct decision reveals the remaining inherited confidentiality.
    assign(graph, "database", "INTERNAL")
    row = assign(graph, "column", "HIGHLY_CONFIDENTIAL")
    assert effective(graph, "column")["effective_classification"]["rank"] == 4
    assert (
        graph.world.client.delete(
            f"{ASSIGNMENTS}/{row['id']}", headers={"If-Match": '"1"'}
        ).status_code
        == 204
    )
    assert effective(graph, "column")["effective_classification"]["rank"] == 2


@pytest.mark.parametrize("role", ["reader", "owner", "lead", "steward", "custodian"])
def test_non_admin_mutations_are_denied_even_with_domain_authority(
    graph: Graph, role: str
) -> None:
    # Entity editing authority does not imply permission to maintain confidentiality decisions.
    row = assign(graph, "table")
    graph.world.actor = graph.world.users[role]
    client = graph.world.client
    payload = {
        **graph.refs["other"],
        "classification_id": level_id(graph.world, "PUBLIC"),
    }
    assert client.post(ASSIGNMENTS, json=payload).status_code == 403
    assert (
        client.patch(
            f"{ASSIGNMENTS}/{row['id']}",
            json={"classification_id": payload["classification_id"]},
            headers={"If-Match": '"1"'},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"{ASSIGNMENTS}/{row['id']}", headers={"If-Match": '"1"'}
        ).status_code
        == 403
    )
    assert client.post(f"{BASE}/impact-preview", json=payload).status_code == 403
    assert effective(graph, "column")["effective_classification"]["rank"] == 3


def test_private_target_visibility_and_source_redaction(graph: Graph) -> None:
    # A private CDE may govern a public Asset without exposing the hidden CDE identity in explanations.
    db = graph.world.db
    private_id = graph.refs["private"]["target_id"]
    db.add(
        DataProductBusinessTerm(
            data_product_id=graph.world.targets[0]["data_product"],
            business_term_id=graph.world.targets[1]["business_term"],
            state="published",
            created_by_user_id=graph.world.actor.id,
            updated_by_user_id=graph.world.actor.id,
        )
    )
    db.commit()
    assign(graph, "private", "HIGHLY_CONFIDENTIAL")
    graph.world.actor = graph.world.users["reader"]
    client = graph.world.client
    assert (
        client.get(f"{BASE}/effective/CRITICAL_DATA_ELEMENT/{private_id}").status_code
        == 404
    )
    assert (
        client.post(
            f"{BASE}/effective/batch",
            json={"targets": [graph.refs["column"], graph.refs["private"]]},
        ).status_code
        == 404
    )
    result = effective(graph, "column")
    assert result["effective_classification"]["rank"] == 4
    assert result["sources_redacted"] and result["inherited_from"] == []
    page = client.get(
        ASSIGNMENTS,
        params={"target_type": "CRITICAL_DATA_ELEMENT", "target_id": private_id},
    ).json()
    assert page["total"] == 0 and page["items"] == []


def test_references_filters_validation_missing_and_request_limits(graph: Graph) -> None:
    # Reference values cannot be mutated and malformed requests receive deliberate safe responses.
    client = graph.world.client
    refs = client.get(BASE)
    assert refs.status_code == 200 and [row["rank"] for row in refs.json()] == [
        1,
        2,
        3,
        4,
    ]
    assert client.post(BASE, json={"code": "SECRET"}).status_code == 405
    for key in ("table", "column", "product"):
        assign(graph, key)
    page = client.get(
        ASSIGNMENTS,
        params={
            "target_type": "DATA_ASSET",
            "classification_id": level_id(graph.world, "CONFIDENTIAL"),
            "offset": 1,
            "limit": 1,
        },
    ).json()
    assert page["total"] == 2 and len(page["items"]) == 1
    assert (
        client.get(
            ASSIGNMENTS,
            params={
                "target_id": graph.refs["table"]["target_id"],
                "target_type": "DATA_ASSET",
            },
        ).json()["total"]
        == 1
    )
    assert (
        client.post(
            ASSIGNMENTS, json={**graph.refs["other"], "classification_id": 2147483647}
        ).status_code
        == 422
    )
    assert (
        client.post(
            ASSIGNMENTS,
            json={
                "target_type": "DATA_ASSET",
                "target_id": 2147483647,
                "classification_id": 1,
            },
        ).status_code
        == 404
    )
    assert client.get(f"{BASE}/effective/BUSINESS_TERM/1").status_code == 422
    assert (
        client.post(f"{BASE}/effective/batch", json={"targets": []}).status_code == 422
    )
    assert (
        client.post(
            f"{BASE}/effective/batch", json={"targets": [graph.refs["table"]] * 101}
        ).status_code
        == 422
    )
    assert (
        client.post(
            ASSIGNMENTS,
            json={
                **graph.refs["other"],
                "classification_id": 1,
                "created_by": graph.world.actor.id,
            },
        ).status_code
        == 422
    )


def test_impact_preview_uses_same_resolution_without_writes(graph: Graph) -> None:
    # A preview includes transitive changes but cannot mutate direct decisions or audit history.
    tag(graph, "database")
    assign(graph, "column", "HIGHLY_CONFIDENTIAL")
    db = graph.world.db
    before = db.scalar(select(func.count()).select_from(ClassificationAssignment))
    audits = db.scalar(select(func.count()).select_from(AuditRecord))
    payload = {
        **graph.refs["tag"],
        "classification_id": level_id(graph.world, "CONFIDENTIAL"),
        "sample_limit": 1,
    }
    response = graph.world.client.post(f"{BASE}/impact-preview", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["total"] == 4 and result["counts_by_type"]["DATA_ASSET"] == 3
    assert len(result["sample"]) == 1 and result["sample_truncated"]
    assert (
        db.scalar(select(func.count()).select_from(ClassificationAssignment)) == before
    )
    assert db.scalar(select(func.count()).select_from(AuditRecord)) == audits
    assign(graph, "tag")
    for key in ("database", "table", "sibling"):
        assert effective(graph, key)["effective_classification"]["rank"] == 3
    assert effective(graph, "column")["effective_classification"]["rank"] == 4


def test_bulk_query_count_is_independent_of_number_of_assets(
    graph: Graph, record_property
) -> None:
    # Ten and one hundred Assets share the same frontier query count and retain identical results.
    db = graph.world.db
    assign(graph, "database")
    contains_id = graph.containment[-1].relationship_type_id
    columns = [
        Asset(
            name=f"classification-column-{uuid4().hex}",
            asset_type_id=graph.assets["column"].asset_type_id,
            origin="manual",
        )
        for _ in range(100)
    ]
    db.add_all(columns)
    db.flush()
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=contains_id,
                source_asset_id=graph.assets["table"].id,
                target_asset_id=row.id,
            )
            for row in columns
        ]
    )
    db.commit()
    counts = []
    for size in (10, 100):
        statements: list[str] = []

        def record(
            _conn,
            _cursor,
            statement,
            _parameters,
            _context,
            _many,
            statements=statements,
        ):
            # Count real SQL calls, including target authorization and source projections.
            if statement.lstrip().upper().startswith(("SELECT", "WITH")):
                statements.append(statement)

        event.listen(db.bind, "before_cursor_execute", record)
        try:
            targets = [
                TargetReference(
                    target_type=ClassificationTargetType.DATA_ASSET, target_id=row.id
                )
                for row in columns[:size]
            ]
            result = ClassificationService(
                db, graph.world.actor
            ).get_effective_classifications(targets)
        finally:
            event.remove(db.bind, "before_cursor_execute", record)
        assert all(row.effective_classification.rank == 3 for row in result)
        counts.append(len(statements))
    record_property("read_queries_for_10_and_100_assets", counts)
    assert counts[0] == counts[1] and counts[1] <= 12, counts


def test_malformed_containment_and_arbitrary_edges_do_not_propagate(
    graph: Graph,
) -> None:
    # Upward containment corruption cannot create inheritance from a child back into its database.
    db = graph.world.db
    db.add(
        AssetRelationship(
            relationship_type_id=graph.containment[0].relationship_type_id,
            source_asset_id=graph.assets["column"].id,
            target_asset_id=graph.assets["database"].id,
        )
    )
    db.commit()
    assign(graph, "column", "HIGHLY_CONFIDENTIAL")
    assert effective(graph, "database")["effective_classification"]["rank"] is None
    assert effective(graph, "sibling")["effective_classification"]["rank"] is None
    # A namespace can be directly labeled but is not a new inheritance source rule.
    assign(graph, "schema", "CONFIDENTIAL")
    assert effective(graph, "table")["effective_classification"]["rank"] is None


@pytest.mark.parametrize("key", ["database", "product", "cde"])
def test_preview_matches_actual_transitive_changes(graph: Graph, key: str) -> None:
    # All entry rules share the same preview and actual calculations, including downward replacement.
    assign(graph, key, "HIGHLY_CONFIDENTIAL")
    before = {
        name: effective(graph, name)["effective_classification"]
        for name in (key, "table", "column", "sibling", "other")
    }
    data = {**graph.refs[key], "classification_id": level_id(graph.world, "INTERNAL")}
    response = graph.world.client.post(f"{BASE}/impact-preview", json=data)
    assert response.status_code == 200, response.text
    predicted = response.json()
    assert predicted["total"] == 4
    row = graph.world.client.get(ASSIGNMENTS, params=graph.refs[key]).json()["items"][0]
    changed = graph.world.client.patch(
        f"{ASSIGNMENTS}/{row['id']}",
        json={"classification_id": data["classification_id"]},
        headers={"If-Match": '"1"'},
    )
    assert changed.status_code == 200, changed.text
    for item in predicted["sample"]:
        name = next(
            name
            for name in before
            if graph.refs[name]
            == {"target_type": item["target_type"], "target_id": item["target_id"]}
        )
        assert item["previous"] == before[name]
        assert item["proposed"] == effective(graph, name)["effective_classification"]


@pytest.mark.parametrize(
    "key,route", [("tag", "/api/tags"), ("product", "/api/data-products")]
)
def test_physical_deletion_cleans_direct_assignments_atomically(
    graph: Graph, key: str, route: str
) -> None:
    # Existing physical deletion workflows remove polymorphic assignments in their transaction.
    row = assign(graph, key)
    identity = graph.refs[key]["target_id"]
    response = graph.world.client.delete(f"{route}/{identity}")
    assert response.status_code in (200, 204), response.text
    assert (
        graph.world.db.get(ClassificationAssignment, row["id"], populate_existing=True)
        is None
    )
    assert (
        graph.world.client.get(
            f"{BASE}/effective/{graph.refs[key]['target_type']}/{identity}"
        ).status_code
        == 404
    )


def test_assignment_audit_and_failed_write_rollback(
    graph: Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Actor and target references are retained without introducing another activity/history subsystem.
    row = assign(graph, "table")
    receipt = graph.world.db.scalars(
        select(AuditRecord).where(
            AuditRecord.object_type == "classification_assignments",
            AuditRecord.object_id == str(row["id"]),
        )
    ).first()
    assert receipt is not None and receipt.user_id == graph.world.actor.id
    assert (
        "classification_id" in receipt.description
        and "target_id" in receipt.description
    )
    # A conflict rolls back the service transaction, leaving the committed decision intact.
    from sqlalchemy.exc import IntegrityError

    original_commit = graph.world.db.commit

    def conflict() -> None:
        # Simulate a commit-time uniqueness race without leaking database details to callers.
        raise IntegrityError("private SQL details", {}, Exception("duplicate"))

    monkeypatch.setattr(graph.world.db, "commit", conflict)
    response = graph.world.client.patch(
        f"{ASSIGNMENTS}/{row['id']}",
        json={"classification_id": level_id(graph.world, "PUBLIC")},
        headers={"If-Match": '"1"'},
    )
    assert response.status_code == 409 and "private SQL" not in response.text
    monkeypatch.setattr(graph.world.db, "commit", original_commit)
    assert effective(graph, "table")["direct_classification"]["code"] == "CONFIDENTIAL"


def test_http_graph_limit_fails_without_partial_result_or_writes(
    graph: Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Both effective reads and previews reject oversized work instead of underreporting restriction.
    before = graph.world.db.scalar(
        select(func.count()).select_from(ClassificationAssignment)
    )
    monkeypatch.setattr("app.classifications.repository.MAX_NODES", 1)
    target = graph.refs["column"]
    response = graph.world.client.get(
        f"{BASE}/effective/DATA_ASSET/{target['target_id']}"
    )
    assert response.status_code == 413
    response = graph.world.client.post(
        f"{BASE}/impact-preview",
        json={
            **graph.refs["database"],
            "classification_id": level_id(graph.world, "CONFIDENTIAL"),
        },
    )
    assert response.status_code == 413
    assert (
        graph.world.db.scalar(
            select(func.count()).select_from(ClassificationAssignment)
        )
        == before
    )


def test_inactive_relationship_type_preserves_existing_containment(
    graph: Graph,
) -> None:
    # Disabling a relationship vocabulary entry does not remove already persisted structural edges.
    assign(graph, "database")
    relationship_type = graph.world.db.get(
        AssetRelationshipType, graph.containment[0].relationship_type_id
    )
    assert relationship_type is not None
    relationship_type.is_active = False
    graph.world.db.commit()
    assert effective(graph, "column")["effective_classification"]["rank"] == 3


def test_database_inheritance_can_pass_through_view_context(graph: Graph) -> None:
    # A view can contain columns without becoming an additional table-inheritance origin itself.
    db = graph.world.db
    view_type = db.scalars(select(AssetType.id).where(AssetType.code == "view")).one()
    view = Asset(
        name=f"classification-view-{uuid4().hex}",
        asset_type_id=view_type,
        origin="manual",
    )
    db.add(view)
    db.flush()
    db.delete(graph.containment[2])
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=graph.containment[0].relationship_type_id,
                source_asset_id=graph.assets["database"].id,
                target_asset_id=view.id,
            ),
            AssetRelationship(
                relationship_type_id=graph.containment[0].relationship_type_id,
                source_asset_id=view.id,
                target_asset_id=graph.assets["column"].id,
            ),
        ]
    )
    db.commit()
    assign(graph, "database", "CONFIDENTIAL")
    assert effective(graph, "column")["effective_classification"]["rank"] == 3
    response = graph.world.client.post(
        ASSIGNMENTS,
        json={
            **ref("DATA_ASSET", view.id),
            "classification_id": level_id(graph.world, "HIGHLY_CONFIDENTIAL"),
        },
    )
    assert response.status_code == 201, response.text
    assert effective(graph, "column")["effective_classification"]["rank"] == 3


def test_current_propagation_deduplicates_multiple_paths(graph: Graph) -> None:
    # The same Assets reached through Product and CDE paths count once, independently of proposals.
    tag(graph, "product")
    tag(graph, "cde")
    assign(graph, "tag")
    target = graph.refs["tag"]
    response = graph.world.client.get(f"{BASE}/propagation/TAG/{target['target_id']}")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["classification"]["code"] == "CONFIDENTIAL"
    assert result["counts_by_type"]["DATA_ASSET"] == 3
    assert result["counts_by_type"]["DATA_PRODUCT"] == 1
    assert result["counts_by_type"]["CRITICAL_DATA_ELEMENT"] == 1
    assert result["total"] == 5
    # Removing one path does not remove the surviving shared downstream footprint.
    graph.world.db.execute(
        delete(TagAssignment).where(
            TagAssignment.tag_id == target["target_id"],
            TagAssignment.entity_type == "critical_data_element",
        )
    )
    graph.world.db.commit()
    assert (
        graph.world.client.get(f"{BASE}/propagation/TAG/{target['target_id']}").json()[
            "total"
        ]
        == 4
    )


def test_unclassified_propagation_is_empty_and_admin_only(graph: Graph) -> None:
    # A label-free Tag must never claim to classify any of its linked entities.
    tag(graph, "product")
    url = f"{BASE}/propagation/TAG/{graph.refs['tag']['target_id']}"
    response = graph.world.client.get(url)
    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["classification"]["code"] == "UNCLASSIFIED"
    graph.world.actor = graph.world.users["reader"]
    assert graph.world.client.get(url).status_code == 403
    graph.world.actor = graph.world.users["admin"]
    assert (
        graph.world.client.get(
            f"{BASE}/propagation/TAG/9223372036854775807"
        ).status_code
        == 404
    )


def test_removal_preview_matches_recalculation_and_names_bounded_sample(graph: Graph):
    # Removing a high direct label can reveal lower inherited confidentiality without changing independently restricted children.
    assign(graph, "database", "CONFIDENTIAL")
    direct = assign(graph, "table", "HIGHLY_CONFIDENTIAL")
    assign(graph, "column", "HIGHLY_CONFIDENTIAL")
    data = {**graph.refs["table"], "classification_id": None, "sample_limit": 100}
    response = graph.world.client.post(f"{BASE}/impact-preview", json=data)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["total"] == 2 and result["counts_by_type"]["DATA_ASSET"] == 2
    assert all(
        item["previous"]["code"] == "HIGHLY_CONFIDENTIAL"
        and item["proposed"]["code"] == "CONFIDENTIAL"
        and item["target_name"]
        for item in result["sample"]
    )
    assert (
        effective(graph, "table")["effective_classification"]["code"]
        == "HIGHLY_CONFIDENTIAL"
    )
    assert (
        graph.world.client.delete(
            f"{ASSIGNMENTS}/{direct['id']}",
            headers={"If-Match": f'"{direct["row_version"]}"'},
        ).status_code
        == 204
    )
    for key in ("table", "sibling"):
        assert (
            effective(graph, key)["effective_classification"]["code"] == "CONFIDENTIAL"
        )
    assert (
        effective(graph, "column")["effective_classification"]["code"]
        == "HIGHLY_CONFIDENTIAL"
    )
    # No direct assignment remains, so another removal preview is a harmless read-only no-op.
    assert (
        graph.world.client.post(f"{BASE}/impact-preview", json=data).json()["total"]
        == 0
    )
    graph.world.actor = graph.world.users["reader"]
    assert (
        graph.world.client.post(f"{BASE}/impact-preview", json=data).status_code == 403
    )


def test_blank_asset_display_labels_keep_names_in_discovery_and_explanations(
    graph: Graph,
):
    # Optional imported labels can be blank; linked results and provenance still need a readable Asset name.
    asset = graph.assets["table"]
    asset.display_name = "  "
    graph.world.db.commit()
    tag(graph, "table")
    assign(graph, "tag")
    result = effective(graph, "table")
    assert result["inherited_from"][0]["path"][-1]["target_name"] == asset.name
    response = graph.world.client.get(
        f"{BASE}/confidential/entities",
        params={"entity_type": "data_asset", "search": asset.name},
    )
    assert response.status_code == 200
    assert response.json()["results"][0]["title"] == asset.name
    tag_id = graph.refs["tag"]["target_id"]
    tagged = graph.world.client.get(
        f"/api/tags/{tag_id}/results", params={"entity_type": "data_asset"}
    )
    assert (
        tagged.status_code == 200 and tagged.json()["results"][0]["title"] == asset.name
    )


def test_cde_provenance_distinguishes_domain_and_enterprise_designations(graph: Graph):
    # Two designations of the same Term are separate sources even when they classify the same physical Asset.
    from app.business_terms.models.term import BusinessTerm
    from app.critical_data_elements.enums import Criticality
    from app.critical_data_elements.model import CriticalDataElement

    original = graph.world.db.get(CriticalDataElement, graph.refs["cde"]["target_id"])
    assert original is not None
    term = graph.world.db.get(BusinessTerm, original.business_term_id)
    assert term is not None
    enterprise = CriticalDataElement(
        business_term_id=term.id,
        data_domain_id=None,
        criticality=Criticality.HIGH,
        justification="Enterprise identity reporting requires consistent reconciliation.",
        created_by=graph.world.users["admin"].id,
    )
    graph.world.db.add(enterprise)
    graph.world.db.commit()
    assign(graph, "cde")
    result = graph.world.client.post(
        ASSIGNMENTS,
        json={
            "target_type": "CRITICAL_DATA_ELEMENT",
            "target_id": enterprise.id,
            "classification_id": level_id(graph.world, "CONFIDENTIAL"),
        },
    )
    assert result.status_code == 201
    sources = effective(graph, "table")["inherited_from"]
    names = {
        source["target_name"]
        for source in sources
        if source["target_type"] == "CRITICAL_DATA_ELEMENT"
    }
    assert f"{term.name} · Enterprise" in names
    assert len(names) == 2


def test_discovered_tag_does_not_apply_marketplace_classification(graph: Graph) -> None:
    # A provider label can share a classified definition without granting it governance authority.
    from app.audit.scan_activity import scan_activity
    from app.tags.source_assignments import reconcile_assets

    source_id = next(iter(graph.world.sources.values())).id
    column_id = graph.refs["column"]["target_id"]
    assert isinstance(column_id, int)
    definition = graph.world.tags[0]
    with scan_activity(graph.world.db):
        reconcile_assets(
            graph.world.db, source_id, {column_id: {definition.name: "confidential"}}
        )
    graph.world.db.commit()
    assign(graph, "tag")
    assert (
        effective(graph, "column")["effective_classification"]["code"] == "UNCLASSIFIED"
    )
    tag(graph, "column")
    assert (
        effective(graph, "column")["effective_classification"]["code"] == "CONFIDENTIAL"
    )
