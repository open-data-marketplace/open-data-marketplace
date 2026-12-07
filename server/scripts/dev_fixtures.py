"""Development fixtures for the glossary, term revision, relationship and graph features.

Everything except users, the domain and glossaries is created through the HTTP API
(in-process), so publication policy, authorization and validation apply exactly as
they do for real requests.

Usage (never against production data):

    DB_NAME=marketplace_dev uv run python -m scripts.dev_fixtures --confirm

The script refuses to run unless DB_NAME ends with ``_dev`` or ``_test`` and the
fixture users do not exist yet. Fixture users share the password printed below.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.core.security import hash_password
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

FIXTURE_PASSWORD = "fixture-password"
HIGH_DEGREE_SPOKES = 25


@dataclass
class Fixtures:
    users: dict[str, User]
    glossaries: dict[str, int]
    terms: dict[str, int] = field(default_factory=dict)
    types: dict[str, int] = field(default_factory=dict)
    relationships: dict[str, int] = field(default_factory=dict)
    # HTTP status of the deliberately invalid hierarchy cycle attempt.
    cycle_rejection_status: int | None = None


class Seeder:
    def __init__(self, users: dict[str, User], glossaries: dict[str, int]) -> None:
        self.client = TestClient(app)
        self.acting = [users["admin"]]
        self.fx = Fixtures(users, glossaries)

    def act_as(self, name: str) -> None:
        self.acting[0] = self.fx.users[name]

    def term(self, key: str, glossary: str, name: str, definition: str, **extra) -> int:
        response = self.client.post(
            "/business-terms",
            json={
                "glossary_id": self.fx.glossaries[glossary],
                "name": name,
                "definition": definition,
                "business_term_owner_id": self.acting[0].id,
                "status": "published",
            }
            | extra,
        )
        assert response.status_code == 201, response.text
        self.fx.terms[key] = response.json()["id"]
        return self.fx.terms[key]

    def relationship_type(self, key: str, glossary: str, **extra) -> int:
        response = self.client.post(
            f"/glossaries/{self.fx.glossaries[glossary]}/relationship-types",
            json={"key": key, "label": key.replace("_", " "), "description": key}
            | extra,
        )
        assert response.status_code == 201, response.text
        self.fx.types[f"{glossary}:{key}"] = response.json()["id"]
        return response.json()["id"]

    def publish(self, term_key: str) -> None:
        term_id = self.fx.terms[term_key]
        term = self.client.get(f"/business-terms/{term_id}")
        response = self.client.post(
            f"/business-terms/{term_id}/working/publish",
            json={"revision_id": term.json()["working_revision_id"]},
            headers={"If-Match": term.headers["ETag"]},
        )
        assert response.status_code == 200, response.text

    def link(
        self,
        subject: str,
        type_key: str,
        obj: str,
        *,
        publish: bool = True,
        expected_statuses: tuple[int, ...] = (201,),
    ):
        response = self.client.post(
            f"/business-terms/{self.fx.terms[subject]}/relationships",
            json={
                "relationship_type_id": self.fx.types[type_key],
                "object_term_id": self.fx.terms[obj],
            },
        )
        # A rejected fixture relationship must not masquerade as a complete graph.
        assert response.status_code in expected_statuses, response.text
        if response.status_code == 201:
            self.fx.relationships[f"{subject}>{type_key}>{obj}"] = response.json()["id"]
            if publish:
                self.publish(subject)
        return response


def seed(db) -> Fixtures:
    """Create the fixture data. The caller owns the isolation of the target database."""
    users = {
        name: User(
            username=f"fx_{name}",
            password=hash_password(FIXTURE_PASSWORD),
            email=f"fx_{name}@example.com",
            role=role,
        )
        for name, role in (
            ("admin", "admin"),
            ("steward", "guest"),
            ("reader", "guest"),
            ("private_owner", "guest"),
        )
    }
    db.add_all(users.values())
    db.commit()
    domain = Domain(
        name="Fixture domain",
        description="Development fixtures",
        functional_owner_id=users["admin"].id,
    )
    db.add(domain)
    db.commit()
    # These fixture authors publish terms; reader fixtures retain no domain authority.
    db.add_all(
        [
            UserDomainResponsibility(
                user_id=users[name].id, domain_id=domain.id, role="lead_data_steward"
            )
            for name in ("steward", "private_owner")
        ]
    )
    glossary_rows = {
        key: Glossary(
            name=name,
            description="Development fixture",
            domain_id=domain.id,
            glossary_owner_id=users[owner].id,
            status=visibility,
            allow_incoming_cross_glossary_relationships=incoming,
            allow_outgoing_cross_glossary_relationships=outgoing,
        )
        for key, name, owner, visibility, incoming, outgoing in (
            ("customer", "Customer Master", "steward", "public", False, True),
            ("product", "Product Catalog", "steward", "public", True, False),
            ("finance", "Finance", "steward", "public", False, True),
            ("restricted", "Restricted", "private_owner", "private", True, True),
        )
    }
    db.add_all(glossary_rows.values())
    db.commit()

    seeder = Seeder(users, {key: row.id for key, row in glossary_rows.items()})
    previous = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: seeder.acting[0]
    try:
        _populate(seeder)
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = previous
    return seeder.fx


def _populate(s: Seeder) -> None:
    s.act_as("steward")
    s.term("customer", "customer", "Customer", "A party that buys products.")
    s.term("party", "customer", "Party", "A person or organisation.")
    s.term("account", "customer", "Account", "A ledger of a customer.")
    s.term("orphan", "customer", "Orphan", "A term without relationships.")
    s.term("product", "product", "Product", "Something that is sold.")
    s.term("finance_customer", "finance", "Customer", "The finance view of a payer.")

    for glossary in ("customer", "product"):
        s.relationship_type("related_to", glossary)
    s.relationship_type("owns", "customer", inverse_label="owned by")
    s.relationship_type("is_a", "customer", hierarchical=True)
    s.relationship_type("related_to", "finance")

    s.link("customer", "customer:is_a", "party")
    s.link("customer", "customer:owns", "account")
    # Cyclic ordinary associations are allowed.
    s.link("customer", "customer:related_to", "account")
    s.link("account", "customer:related_to", "customer")
    s.link("account", "customer:related_to", "product")
    # Finance allows outgoing links and Product Catalog accepts incoming links.
    s.link("finance_customer", "finance:related_to", "product")
    # An invalid hierarchy cycle must be rejected, never stored.
    cycle = s.link(
        "party",
        "customer:is_a",
        "customer",
        publish=False,
        expected_statuses=(409, 422),
    )
    s.fx.cycle_rejection_status = cycle.status_code

    # Private vocabulary stays within its owner and domain governance team, including graph traversal.
    s.act_as("private_owner")
    s.term("secret", "restricted", "Secret Programme", "Restricted meaning.")
    s.act_as("admin")
    s.relationship_type("classified_as", "customer")
    s.link("customer", "customer:classified_as", "secret")

    # Published content with a separate working draft (new text and a draft assertion).
    s.act_as("steward")
    term_id = s.fx.terms["account"]
    current = s.client.get(f"/business-terms/{term_id}")
    drafted = s.client.put(
        f"/business-terms/{term_id}/working",
        json={
            "name": "Account",
            "definition": "DRAFT: a ledger with a new definition.",
            "properties": [{"name": "Owner team", "value": "Finance"}],
            "change_reason": "Fixture working change",
        },
        headers={"If-Match": current.headers["ETag"]},
    )
    assert drafted.status_code == 200, drafted.text
    s.link("account", "customer:related_to", "party", publish=False)

    # High-degree neighbourhood: many published spokes pointing at one hub.
    s.term("hub", "customer", "Hub", "A highly connected term.")
    for number in range(HIGH_DEGREE_SPOKES):
        key = f"spoke_{number:02d}"
        s.term(key, "customer", f"Spoke {number:02d}", "A spoke.")
        s.link(key, "customer:related_to", "hub")


def main() -> None:
    assert __doc__ is not None
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually write data")
    args = parser.parse_args()
    name = engine.url.database or ""
    if not name.endswith(("_dev", "_test")):
        raise SystemExit(
            f"Refusing to seed database {name!r}: name must end in _dev/_test."
        )
    if not args.confirm:
        raise SystemExit(f"Would seed {name!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.username == "fx_admin")):
            raise SystemExit("Fixture users already exist; nothing changed.")
        fixtures = seed(db)
    print(f"Seeded {len(fixtures.terms)} terms; password: {FIXTURE_PASSWORD}")


if __name__ == "__main__":
    main()
