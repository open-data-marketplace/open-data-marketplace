"""Programmatic declarations resolve governed tables and human owners before any writes."""

from copy import deepcopy
from pathlib import Path
from typing import TypedDict
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy.dialects import postgresql

from app.assets.model import Asset, AssetType
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.core.database.session import get_db
from app.data_products import publication_service as publication
from app.data_products.model import DataProduct, DataProductFamily, DataProductRelease
from app.data_products.odps_validation import (
    parse_declaration,
    profile_validator,
    validate_profile,
)
from app.data_products.publication_router import router
from app.data_products.publication_schemas import (
    ProgrammaticOutputElement,
    ProgrammaticPortProfile,
    ProgrammaticRootProfile,
    PublicationRequest,
    UiPublicationRequest,
)
from app.domains.model import Domain
from app.external_applications.authentication import get_publication_principal
from app.source_systems.model import SourceSystem
from app.users.model import User

QNAME = "dap_catalog://dap_it/technology_operations/technology_inventory/application_register"
ROOT_PATH = "/customProperties/0/value"
ELEMENT_PATH = "/outputPorts/0/customProperties/0/value/elements/0"


class ErrorDetail(TypedDict):
    code: str
    message: str
    issues: list[dict[str, str]]


def error_detail(error: HTTPException) -> ErrorDetail:
    # Validate the public error shape as well as each rule's code and readable explanation.
    return TypeAdapter(ErrorDetail).validate_python(error.detail)


def application() -> ApplicationPrincipal:
    # Token authentication supplies the application's Data Domain, never a caller-provided identity.
    return ApplicationPrincipal(1, 2, "Publication pipeline", 10, frozenset())


def declaration() -> dict[str, JsonValue]:
    # Use the real editable example so the documented contract is exercised by these regressions.
    document = parse_declaration(
        (
            Path(__file__).resolve().parents[3]
            / "docs/design/publishing-examples-odcs/publish-my-first-data-product.yaml"
        ).read_text()
    )
    root = publication.extension(document["customProperties"])
    root["owner_reference_kind"] = "john.doe"
    ports = document["outputPorts"]
    assert isinstance(ports, list) and isinstance(ports[0], dict)
    profile = publication.extension(ports[0]["customProperties"])
    profile["elements"] = [
        {"kind": "table", "qualified_name": QNAME, "logical_name": "team label"}
    ]
    return document


def table() -> Asset:
    # Catalog identity, type, availability and governance are independent requirements.
    return Asset(
        id=4,
        name="application_register",
        external_qualified_name=QNAME,
        status="active",
        scan_eligible=True,
        source_system_id=3,
        source_system=SourceSystem(id=3, data_domain_id=10, is_active=True),
        asset_type=AssetType(code="table", is_active=True),
    )


def test_programmatic_schemas_match_the_pinned_profile():
    # The published JSON profile and typed parser must describe the same request contract.
    schema = TypeAdapter(dict[str, JsonValue]).validate_python(
        profile_validator("root").schema
    )
    definitions = schema["$defs"]
    assert isinstance(definitions, dict)
    for kind, model in (
        ("programmatic_root", ProgrammaticRootProfile),
        ("programmatic_port", ProgrammaticPortProfile),
    ):
        generated = model.model_json_schema()
        generated.pop("$defs", None)
        assert definitions[kind] == generated
    with pytest.raises(ValidationError):
        ProgrammaticOutputElement.model_validate(
            {"kind": "column", "qualified_name": QNAME}
        )


@pytest.mark.parametrize("explicit", [None, 10])
def test_application_domain_is_inferred_without_changing_original_declaration(explicit):
    # Domain inference belongs to the authorized plan; immutable submitted YAML remains original.
    document = declaration()
    if explicit is not None:
        publication.extension(document["customProperties"])["domain_id"] = explicit
    before = deepcopy(document)
    root, reference, path = publication.publication_root(
        document, application(), programmatic=True
    )
    assert root.domain_id == 10
    assert root.owner_reference_kind == "username"
    assert reference == "john.doe" and path == ROOT_PATH + "/owner_reference_kind"
    assert document == before


def test_application_cannot_override_its_token_domain():
    # Supplying an explicit foreign domain must not widen the credential's publication authority.
    document = declaration()
    publication.extension(document["customProperties"])["domain_id"] = 20
    with pytest.raises(HTTPException) as error:
        publication.publication_root(document, application(), programmatic=True)
    detail = error_detail(error.value)
    assert isinstance(detail, dict)
    assert detail["code"] == "ASSET_DOMAIN"
    assert detail["issues"][0]["path"] == ROOT_PATH + "/domain_id"


@pytest.mark.parametrize(
    "actor", [User(id=1), AgentPrincipal(1, 2, "Agent", 10, "steward", frozenset())]
)
def test_non_application_publishers_still_need_an_explicit_domain(actor):
    # Only external application tokens have the requested implicit-domain contract.
    with pytest.raises(HTTPException) as error:
        publication.publication_root(declaration(), actor, programmatic=True)
    detail = error_detail(error.value)
    assert isinstance(detail, dict)
    assert detail["code"] == "DOMAIN_REFERENCE"


@pytest.mark.parametrize("email", [False, True])
@pytest.mark.parametrize("population", ["found", "missing", "disabled", "ambiguous"])
def test_direct_owner_references_resolve_exactly_one_enabled_user(email, population):
    # Username and email nominate real people; absent, disabled and duplicate accounts never publish.
    document = declaration()
    submitted = publication.extension(document["customProperties"])
    field = "owner_email_reference_kind" if email else "owner_reference_kind"
    reference = "john.doe@example.test" if email else "john.doe"
    submitted.pop("owner_reference_kind")
    submitted[field] = reference
    root, resolved, path = publication.publication_root(
        document, application(), programmatic=True
    )
    user = User(
        id=9,
        username="john.doe",
        email="john.doe@example.test",
        is_disabled=population == "disabled",
    )
    db = MagicMock()
    db.scalars.return_value = (
        []
        if population == "missing"
        else [user, user]
        if population == "ambiguous"
        else [user]
    )
    if population == "found":
        assert (
            publication.resolve_owner(
                document,
                root,
                db,
                application(),
                nominating=False,
                reference=resolved,
                reference_path=path,
            )
            is user
        )
    else:
        with pytest.raises(HTTPException) as error:
            publication.resolve_owner(
                document,
                root,
                db,
                application(),
                nominating=False,
                reference=resolved,
                reference_path=path,
            )
        detail = error_detail(error.value)
        assert isinstance(detail, dict)
        assert detail["code"] == "OWNER_REFERENCE"
        assert detail["issues"][0]["path"] == ROOT_PATH + "/" + field
        assert "enabled owner" in detail["message"]
    statement = db.scalars.call_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    assert reference in compiled.params.values()
    assert 'COLLATE "C"' in str(compiled)
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "references",
    [
        {},
        {
            "owner_reference_kind": "john.doe",
            "owner_email_reference_kind": "john.doe@example.test",
        },
    ],
)
def test_owner_reference_is_required_and_mutually_exclusive(references):
    # Ambiguous ownership is rejected before a database lookup or nomination.
    document = declaration()
    root = publication.extension(document["customProperties"])
    root.pop("owner_reference_kind")
    root.update(references)
    with pytest.raises(HTTPException) as error:
        publication.publication_root(document, application(), programmatic=True)
    detail = error_detail(error.value)
    assert isinstance(detail, dict)
    assert "exactly one" in detail["message"]


@pytest.mark.parametrize(
    "kind",
    [
        "database",
        "schema",
        "view",
        "column",
        "collection",
        "field",
        "catalog",
        "file",
        "dashboard",
        ["table"],
        {"type": "table"},
        None,
    ],
)
def test_every_non_table_kind_has_a_friendly_error(kind):
    # Arbitrary unsupported kinds receive the same actionable error as known non-table kinds.
    document = declaration()
    ports = document["outputPorts"]
    assert isinstance(ports, list) and isinstance(ports[0], dict)
    profile = publication.extension(ports[0]["customProperties"])
    profile["elements"] = [{"kind": kind, "qualified_name": QNAME}]
    with pytest.raises(HTTPException) as error:
        publication.port_profile(ports[0], "/outputPorts/0", programmatic=True)
    detail = error_detail(error.value)
    assert isinstance(detail, dict)
    assert detail["code"] == "ASSET_TYPE_UNSUPPORTED"
    assert "tables and OKF volumes or directories" in detail["message"]
    assert detail["issues"][0]["path"] == ELEMENT_PATH + "/kind"


@pytest.mark.parametrize("population", ["found", "missing", "ambiguous"])
def test_qualified_name_resolution_uses_exact_catalog_identity(population):
    # Names are looked up as catalog identities, not interpreted as URLs or matched approximately.
    document = declaration()
    root, _, _ = publication.publication_root(
        document, application(), programmatic=True
    )
    db = MagicMock()
    asset = table()
    db.scalars.side_effect = [
        []
        if population == "missing"
        else [asset, asset]
        if population == "ambiguous"
        else [asset],
        [asset.source_system],
    ]
    if population == "found":
        outputs = publication.port_mappings(
            document, "outputPorts", db, application(), root, programmatic=True
        )
        assert next(iter(outputs.values()))[1] is asset
    else:
        with pytest.raises(HTTPException) as error:
            publication.port_mappings(
                document, "outputPorts", db, application(), root, programmatic=True
            )
        detail = error_detail(error.value)
        assert isinstance(detail, dict)
        assert detail["code"] == "QUALIFIED_NAME"
        assert detail["issues"][0]["path"] == ELEMENT_PATH + "/qualified_name"
        assert "not found or is ambiguous" in detail["message"]
    statement = db.scalars.call_args_list[0].args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    assert QNAME in compiled.params.values()
    assert 'COLLATE "C"' in str(compiled)
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("domain", [20, None])
def test_foreign_or_unassigned_table_is_rejected_with_domain_error(domain):
    # An existing Qualified Name does not grant permission to publish a table from a different domain.
    document = declaration()
    root, _, _ = publication.publication_root(
        document, application(), programmatic=True
    )
    asset = table()
    assert asset.source_system is not None
    asset.source_system.data_domain_id = domain
    db = MagicMock()
    db.scalars.return_value = [asset]
    with pytest.raises(HTTPException) as error:
        publication.port_mappings(
            document, "outputPorts", db, application(), root, programmatic=True
        )
    detail = error_detail(error.value)
    assert isinstance(detail, dict)
    assert detail["code"] == "QUALIFIED_NAME"
    assert detail["issues"][0]["path"] == ELEMENT_PATH + "/qualified_name"
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "label", ["", "not the catalog name", "team/internal/label", None]
)
def test_logical_labels_do_not_control_identity_or_require_uniqueness(label):
    # Labels can differ from catalog names, repeat, contain slashes or be omitted.
    document = declaration()
    ports = document["outputPorts"]
    assert isinstance(ports, list) and isinstance(ports[0], dict)
    elements: list[JsonValue] = [
        {"kind": "table", "qualified_name": QNAME},
        {"kind": "table", "qualified_name": QNAME + "_other"},
    ]
    if label is not None:
        for element in elements:
            assert isinstance(element, dict)
            element["logical_name"] = label
    publication.extension(ports[0]["customProperties"])["elements"] = elements
    root, _, _ = publication.publication_root(
        document, application(), programmatic=True
    )
    first, second = table(), table()
    second.id, second.external_qualified_name = 5, QNAME + "_other"
    db = MagicMock()
    db.scalars.side_effect = [[first], [second], [first.source_system]]
    outputs = publication.port_mappings(
        document, "outputPorts", db, application(), root, programmatic=True
    )
    assert len(outputs) == 2
    assert set(outputs) == {
        "example_records/" + publication.qualified_name_key(QNAME),
        "example_records/" + publication.qualified_name_key(QNAME + "_other"),
    }
    assert publication.mapping_path(document, next(iter(outputs))) == ELEMENT_PATH


@pytest.mark.parametrize(
    "requested,latest,allowed",
    [
        ("1.9.0", "2.0.0", False),
        ("2.0.0", "2.0.0", False),
        ("2.0.1", "2.0.0", True),
        ("3.0.0", "2.0.0", True),
        ("1.10.0", "1.9.0", True),
        ("1.9.0", "1.10.0", False),
    ],
)
def test_new_releases_advance_the_entire_family_numerically(requested, latest, allowed):
    # Ordering includes other majors and compares semantic numbers rather than strings.
    products = [
        DataProduct(current_published_version="1.0.0"),
        DataProduct(current_published_version=latest),
        DataProduct(current_published_version=None),
    ]
    if allowed:
        publication.require_family_version(requested, products)
    else:
        with pytest.raises(HTTPException) as error:
            publication.require_family_version(requested, products)
        assert error.value.status_code == 409
        detail = error_detail(error.value)
        assert isinstance(detail, dict)
        assert detail["code"] == "VERSION_PROGRESSION"
        assert latest in detail["message"]
    publication.require_family_version("1.0.0", [])


@pytest.mark.parametrize(
    "family,claim,memberships,allowed",
    [
        (None, None, [], True),
        (7, 7, [7], True),
        (7, None, [7], True),
        (None, 7, [7], False),
        (8, 7, [7], False),
        (8, None, [7], False),
        (7, 7, [7, 8], False),
    ],
)
def test_table_reuse_is_restricted_to_the_same_product_family(
    family, claim, memberships, allowed
):
    # Both denormalized claims and membership rows independently protect existing Product families.
    document = declaration()
    asset = table()
    asset.product_family_id = claim
    key = "example_records/" + publication.qualified_name_key(QNAME)
    mapping = ProgrammaticOutputElement(kind="table", qualified_name=QNAME)
    db = MagicMock()
    db.scalars.return_value = memberships
    if allowed:
        publication.require_output_family(db, family, {key: (mapping, asset)}, document)
    else:
        with pytest.raises(HTTPException) as error:
            publication.require_output_family(
                db, family, {key: (mapping, asset)}, document
            )
        assert error.value.status_code == 409
        detail = error_detail(error.value)
        assert isinstance(detail, dict)
        assert detail["code"] == "ASSET_FAMILY_CONFLICT"
        assert "same Product family" in detail["message"]
        assert detail["issues"][0]["path"] == ELEMENT_PATH + "/qualified_name"
    db.commit.assert_not_called()


def test_steward_ui_retains_its_separate_contract(monkeypatch):
    # UI validation keeps its existing richer selection contract instead of inheriting the table-only API gate.
    request = PublicationRequest(declaration={})
    generate = MagicMock(return_value=request)
    validate = MagicMock()
    monkeypatch.setattr(publication, "ui_declaration", generate)
    monkeypatch.setattr(publication, "validate_publication", validate)
    db, actor = MagicMock(), User(id=1)
    publication.validate_ui_publication(
        1, UiPublicationRequest(version="1.0.0"), db, actor
    )
    assert validate.call_args.kwargs["programmatic"] is False
    with pytest.raises(ValidationError):
        ProgrammaticRootProfile(
            profile="marketplace-publishing-v1",
            environment="catalog",
            update_frequency="daily",
        )
    validate_profile(
        {
            "profile": "marketplace-publishing-v1",
            "elements": [{"kind": "table", "qualified_name": QNAME}],
        },
        "programmatic_port",
        "/",
    )


@pytest.mark.parametrize("changed", [False, True])
def test_identical_historical_receipts_precede_family_version_checks(
    changed, monkeypatch
):
    # A retry returns the original receipt after newer majors; a changed document never overwrites it.
    document = declaration()
    publication.extension(document["customProperties"])["domain_id"] = 10
    family = DataProductFamily(id=7, public_id=str(document["id"]))
    original = DataProduct(
        id=8, family_id=7, domain_id=10, environment="catalog", major_version=1
    )
    newer = DataProduct(
        id=9,
        family_id=7,
        domain_id=10,
        environment="catalog",
        major_version=2,
        current_published_version="2.0.0",
    )
    release = DataProductRelease(
        id=11,
        data_product_id=8,
        version="1.0.0",
        declaration_sha256=publication.content_hash(document),
        schema_snapshot={"elements": {}, "inputs": {}, "relationships": []},
        validation_report={},
    )
    db = MagicMock()
    db.get.side_effect = [Domain(id=10, name=str(document["domain"])), family]
    db.scalar.side_effect = [family, release]
    db.scalars.side_effect = [
        [User(id=9, username="john.doe", is_disabled=False)],
        [original, newer],
    ]
    version_check = MagicMock()
    monkeypatch.setattr(publication, "require_family_version", version_check)
    if changed:
        document["name"] = "Changed immutable content"
        with pytest.raises(HTTPException) as error:
            publication.plan_publication(
                PublicationRequest(declaration=document),
                db,
                User(id=9, role="admin", is_disabled=False),
                publish=False,
            )
        detail = error_detail(error.value)
        assert isinstance(detail, dict)
        assert detail["code"] == "VERSION_CONTENT_CONFLICT"
    else:
        plan = publication.plan_publication(
            PublicationRequest(declaration=document),
            db,
            User(id=9, role="admin", is_disabled=False),
            publish=False,
        )
        assert plan.existing_release is release
    version_check.assert_not_called()
    db.add.assert_not_called()


def test_legacy_table_aliases_are_normalized_only_for_comparison():
    # Moving a table-only steward Product to the API must not invent a removal and re-addition.
    snapshot: dict[str, JsonValue] = {
        "elements": {
            "out/old_label": {"kind": "table", "qualified_name": QNAME},
            "out//4/5": {"kind": "column", "parent": "old_label"},
        },
        "inputs": {},
        "asset_identities": {"out/old_label": {"external_id": "table-4"}},
        "column_populations": {
            "out/old_label": {"state": "complete", "columns": ["out//4/5"]}
        },
    }
    before = deepcopy(snapshot)
    normalized = publication.qualified_name_snapshot(snapshot)
    key = "out/" + publication.qualified_name_key(QNAME)
    elements = normalized["elements"]
    assert isinstance(elements, dict) and key in elements
    column = elements["out//4/5"]
    assert isinstance(column, dict) and column["parent"] == key.split("/", 1)[1]
    assert snapshot == before
    assert publication.qualified_name_snapshot(normalized) == normalized


def test_steward_retry_of_application_yaml_uses_the_selected_product_domain():
    # API-created Products remain retryable through the UI without adding fields to immutable original YAML.
    document = declaration()
    before = deepcopy(document)
    root, reference, _path = publication.publication_root(
        document, User(id=9), programmatic=False, trusted_domain_id=10
    )
    assert root.domain_id == 10 and reference == "john.doe"
    assert document == before
    with pytest.raises(HTTPException):
        publication.publication_root(
            document, User(id=9), programmatic=True, trusted_domain_id=10
        )


@pytest.mark.parametrize(
    "endpoint", ["/data-product-publications/validate", "/data-product-publications"]
)
@pytest.mark.parametrize(
    "failure,code",
    [("missing", "QUALIFIED_NAME"), ("wrong-kind", "ASSET_TYPE_UNSUPPORTED")],
)
def test_http_errors_stop_publication_without_writes(endpoint, failure, code):
    # Real route handlers expose structured actionable errors and cannot turn rejected declarations into releases.
    document = declaration()
    publication.extension(document["customProperties"])["domain_id"] = 10
    ports = document["outputPorts"]
    assert isinstance(ports, list) and isinstance(ports[0], dict)
    if failure == "wrong-kind":
        publication.extension(ports[0]["customProperties"])["elements"] = [
            {"kind": "column", "qualified_name": QNAME}
        ]
    db = MagicMock()
    db.info = {}
    db.get.return_value = Domain(id=10, name=str(document["domain"]))
    db.scalar.return_value = None
    owner = User(id=9, username="john.doe", role="admin", is_disabled=False)
    db.scalars.side_effect = [[owner], [], []]
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_publication_principal] = lambda: owner
    payload: dict[str, JsonValue] = {"declaration": document}
    if endpoint == "/data-product-publications":
        payload["confirmed"] = True
    with TestClient(api) as client:
        response = client.post(endpoint, json=payload)
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == code
    assert detail["issues"][0]["path"] == ELEMENT_PATH + (
        "/qualified_name" if failure == "missing" else "/kind"
    )
    assert detail["message"]
    db.add.assert_not_called()
    db.commit.assert_not_called()
    if endpoint == "/data-product-publications":
        db.rollback.assert_called()
