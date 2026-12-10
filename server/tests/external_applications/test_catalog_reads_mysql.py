"""Real application credentials search only published, exact-domain catalogue records."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.assets.model import Asset, AssetType
from app.business_terms import service as terms
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.domains.model import Domain
from app.external_applications import service as applications
from app.glossaries.model import Glossary
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.data_products.test_product_publications_mysql import publish
from tests.external_applications.test_external_applications_mysql import login, setup
from tests.external_applications.test_external_applications_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)
from tests.external_applications.test_external_applications_mysql import world as world


@pytest.fixture
def catalogue(world):
    # Fixtures grant each new read explicitly; existing application registrations receive nothing automatically.
    product, asset, declaration, application, credential, secret = setup(world)
    application.permissions = sorted(
        {
            *application.permissions,
            "asset_read",
            "glossary_read",
            "domain_responsibility_read",
        }
    )
    foreign = Domain(
        name=uuid4().hex,
        description="Foreign catalogue",
        functional_owner_id=world.requester.id,
    )
    world.db.add(foreign)
    world.db.flush()
    glossaries = [
        Glossary(
            name=name,
            description=description,
            domain_id=domain_id,
            glossary_owner_id=world.requester.id,
            status=status,
            is_collection=collection,
        )
        for name, description, domain_id, status, collection in [
            (
                "Finance catalogue",
                "Literal 10%_needle definition",
                product.domain_id,
                "public",
                False,
            ),
            (
                "Customer catalogue",
                "Searchable narrative",
                product.domain_id,
                "public",
                False,
            ),
            (
                "Private catalogue",
                "Secret narrative",
                product.domain_id,
                "private",
                False,
            ),
            ("Foreign catalogue", "Foreign narrative", foreign.id, "public", False),
            (
                "Collection catalogue",
                "Collection narrative",
                product.domain_id,
                "public",
                True,
            ),
        ]
    ]
    world.db.add_all(glossaries)
    world.db.commit()
    return (
        product,
        asset,
        declaration,
        application,
        credential,
        {"Authorization": f"Bearer {secret}"},
        foreign,
        glossaries,
    )


def test_glossary_search_detail_scope_pagination_and_literal_patterns(
    world, transport, catalogue
):
    # Hidden records must not affect totals, details or text-search results.
    _product, _asset, _doc, _app, _cred, headers, _foreign, glossaries = catalogue
    result = transport.get(
        "/application/glossaries",
        headers=headers,
        params={"search": "CATALOGUE", "offset": 1, "limit": 1},
    )
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["total"] == 2
    assert [item["id"] for item in result.json()["items"]] == [glossaries[1].id]
    for query, expected in [
        ("narrative", [glossaries[1].id]),
        ("10%_needle", [glossaries[0].id]),
        ("10ZZneedle", []),
        ("secret", []),
        ("foreign", []),
    ]:
        response = transport.get(
            "/application/glossaries", headers=headers, params={"search": query}
        )
        assert [item["id"] for item in response.json()["items"]] == expected
    assert (
        transport.get(
            f"/application/glossaries/{glossaries[0].id}", headers=headers
        ).status_code
        == 200
    )
    for glossary in glossaries[2:]:
        assert (
            transport.get(
                f"/application/glossaries/{glossary.id}", headers=headers
            ).status_code
            == 404
        )
    assert (
        transport.get("/application/glossaries/2147483647", headers=headers).status_code
        == 404
    )
    assert (
        transport.get(
            "/application/glossaries",
            headers=headers,
            params={"domain_id": glossaries[3].domain_id},
        ).status_code
        == 422
    )


def test_glossary_detail_does_not_expose_a_private_parent(world, transport, catalogue):
    # A readable child does not reveal the identity of its unreadable ancestor.
    headers, glossaries = catalogue[5], catalogue[7]
    glossaries[0].glossary_parent_id = glossaries[2].id
    world.db.commit()
    result = transport.get(
        f"/application/glossaries/{glossaries[0].id}", headers=headers
    )
    assert result.status_code == 200, result.text
    assert result.json()["glossary_parent_id"] is None


def test_term_search_serves_published_revision_and_hides_other_content(
    world, transport, catalogue
):
    # The ordinary term service constructs both published and working content; application reads use the published meaning.
    _product, _asset, _doc, _app, _cred, headers, _foreign, glossaries = catalogue
    created = []
    for glossary, name, definition, state in [
        (glossaries[0], "Account", "Published 10%_meaning", "published"),
        (glossaries[0], "Unpublished", "Draft secret", "draft"),
        (glossaries[2], "Private Term", "Private secret", "published"),
        (glossaries[3], "Foreign Term", "Foreign secret", "published"),
    ]:
        created.append(
            terms.create_term(
                world.db,
                BusinessTermCreate(
                    glossary_id=glossary.id,
                    name=name,
                    definition=definition,
                    business_term_owner_id=world.requester.id,
                    status="published" if state == "published" else "draft",
                ),
                world.requester,
            )
        )
    published = created[0]
    terms.save_working_revision(
        world.db,
        published.id,
        WorkingRevisionWrite(
            name="Unreleased rename", definition="Unreleased secret", properties=[]
        ),
        world.requester,
        published.row_version,
    )
    response = transport.get(
        "/application/business-terms",
        headers=headers,
        params={"glossary_id": glossaries[0].id, "search": "PUBLISHED"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["name"] == "Account"
    assert response.json()["items"][0]["definition"] == "Published 10%_meaning"
    assert "working_revision" not in response.text
    for query, total in [("10%_meaning", 1), ("10XXmeaning", 0), ("Unreleased", 0)]:
        found = transport.get(
            "/application/business-terms", headers=headers, params={"search": query}
        )
        assert found.status_code == 200, found.text
        assert found.json()["total"] == total
    assert (
        transport.get(
            f"/application/business-terms/{published.id}", headers=headers
        ).json()["name"]
        == "Account"
    )
    for term in created[1:]:
        assert (
            transport.get(
                f"/application/business-terms/{term.id}", headers=headers
            ).status_code
            == 404
        )
    assert (
        transport.get(
            "/application/business-terms",
            headers=headers,
            params={"glossary_id": glossaries[3].id},
        ).json()["total"]
        == 0
    )


def test_responsibility_roster_returns_user_ids_and_all_exact_domain_roles(
    world, transport, catalogue
):
    # User identities, not assignment IDs, support later ownership workflows without exposing account details.
    product, _asset, _doc, _app, _cred, headers, foreign, _glossaries = catalogue
    people = [
        User(
            username=uuid4().hex,
            firstname="Roster",
            lastname=name,
            password="unused",
            email="private@example.test",
            is_disabled=name == "Second",
        )
        for name in ("First", "Second", "Foreign")
    ]
    world.db.add_all(people)
    world.db.flush()
    world.db.add_all(
        [
            UserDomainResponsibility(
                user_id=people[0].id, domain_id=product.domain_id, role=role
            )
            for role in ("steward", "lead_data_steward")
        ]
    )
    world.db.add(
        UserDomainResponsibility(
            user_id=people[1].id, domain_id=product.domain_id, role="steward"
        )
    )
    world.db.add(
        UserDomainResponsibility(
            user_id=people[2].id, domain_id=foreign.id, role="lead_data_steward"
        )
    )
    world.db.commit()
    result = transport.get(
        "/application/domain/responsibilities",
        headers=headers,
        params={"search": "ROSTER", "limit": 1},
    )
    assert result.status_code == 200, result.text
    assert result.json()["total"] == 2
    assert result.json()["items"] == [
        {
            "user_id": people[0].id,
            "display_name": "Roster First",
            "roles": ["lead_data_steward", "steward"],
        }
    ]
    assert all(
        value not in result.text
        for value in ("email", "password", "is_disabled", "username")
    )
    next_page = transport.get(
        "/application/domain/responsibilities",
        headers=headers,
        params={"search": "Roster", "offset": 1, "limit": 1},
    )
    assert next_page.json()["items"][0]["user_id"] == people[1].id
    lead = transport.get(
        "/application/domain/responsibilities",
        headers=headers,
        params={"search": "Roster", "role": "lead_data_steward"},
    )
    assert lead.json()["total"] == 1
    assert lead.json()["items"][0]["roles"] == ["lead_data_steward", "steward"]
    # Preferred identity names are returned and searchable without losing first/last-name lookup.
    people[0].display_name = "Preferred Identity"
    world.db.commit()
    for query in ("preferred identity", "Roster First"):
        preferred = transport.get(
            "/application/domain/responsibilities",
            headers=headers,
            params={"search": query},
        )
        assert preferred.json()["items"] == [
            {
                "user_id": people[0].id,
                "display_name": "Preferred Identity",
                "roles": ["lead_data_steward", "steward"],
            }
        ]
    owner = transport.get(
        "/application/domain/responsibilities",
        headers=headers,
        params={"role": "data_domain_owner"},
    )
    assert any(
        item["user_id"]
        == world.db.get_one(Domain, product.domain_id).functional_owner_id
        for item in owner.json()["items"]
    )


def test_asset_search_description_case_wildcards_and_multiple_types(
    world, transport, catalogue
):
    # Preserve the single-type API and combine new type filters before counts and pagination.
    product, _asset, _doc, _app, _cred, headers, foreign, _glossaries = catalogue
    records = []
    for code, domain_id in [
        ("catalog", product.domain_id),
        ("schema", product.domain_id),
        ("table", product.domain_id),
        ("schema", foreign.id),
    ]:
        kind = world.db.scalar(select(AssetType.id).where(AssetType.code == code))
        records.append(
            Asset(
                name=uuid4().hex,
                description="Unique description 10%_needle",
                asset_type_id=kind,
                data_domain_id=domain_id,
                origin="manual",
            )
        )
    world.db.add_all(records)
    world.db.commit()
    response = transport.get(
        "/application/assets",
        headers=headers,
        params=[
            ("search", "DESCRIPTION"),
            ("asset_types", "catalog"),
            ("asset_types", "schema"),
            ("limit", "1"),
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2
    assert response.json()["items"][0]["id"] == records[0].id
    for query, total in [("10%_needle", 1), ("10ZZneedle", 0)]:
        found = transport.get(
            "/application/assets",
            headers=headers,
            params={"search": query, "asset_type": "schema"},
        )
        assert found.json()["total"] == total
    intersection = transport.get(
        "/application/assets",
        headers=headers,
        params=[
            ("asset_type", "table"),
            ("asset_types", "catalog"),
            ("asset_types", "schema"),
        ],
    )
    assert intersection.json()["total"] == 0


def test_product_search_reuses_published_projection(world, transport, catalogue):
    # Search adds no publication operations and retains the existing published-major visibility contract.
    product, _asset, document, _app, _cred, headers, _foreign, _glossaries = catalogue
    publish(world, product, document)
    for query, total in [
        (product.name.upper(), 1),
        (product.definition.upper(), 1),
        ("definitely-not-a-product", 0),
    ]:
        result = transport.get(
            "/application/data-products", headers=headers, params={"search": query}
        )
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "no-store"
        assert result.json()["total"] == total


def test_new_reads_require_current_explicit_grants_and_valid_bearer(
    world, transport, catalogue
):
    # Neither a valid token without grants nor an administrator cookie substitutes for application authority.
    _product, _asset, _doc, application, credential, headers, _foreign, _glossaries = (
        catalogue
    )
    paths = [
        "/application/glossaries",
        "/application/business-terms",
        "/application/domain/responsibilities",
    ]
    application.permissions = []
    world.db.commit()
    login(transport, world.requester)
    for path in paths:
        assert transport.get(path, headers=headers).status_code == 403
        assert transport.get(path).status_code == 401
    application.permissions = ["glossary_read"]
    world.db.commit()
    assert transport.get(paths[0], headers=headers).status_code == 200
    assert transport.get(paths[2], headers=headers).status_code == 403
    applications.delete_application(world.db, world.requester, application.id)
    assert transport.get(paths[0], headers=headers).status_code == 401


@pytest.mark.parametrize(
    "path,params",
    [
        ("/application/glossaries", {"limit": 101}),
        ("/application/data-products", {"search": "x" * 256}),
        ("/application/business-terms", {"offset": -1}),
        ("/application/business-terms", {"glossary_id": 0}),
        ("/application/domain/responsibilities", {"role": "admin"}),
        ("/application/assets", {"asset_types": ["schema"] * 21}),
    ],
)
def test_read_query_contracts_are_bounded(transport, catalogue, path, params):
    # Input mistakes fail before an application can enumerate an unbounded or caller-selected domain.
    headers = catalogue[5]
    assert transport.get(path, headers=headers, params=params).status_code == 422
