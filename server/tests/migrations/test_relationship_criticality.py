"""Contextual criticality preserves relationship data and stays local to each connection."""

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.relationships.models.relationship import BusinessTermRelationship
from tests.conftest import isolated_catalogue


def test_relationship_criticality_upgrade_defaults_and_round_trip() -> None:
    # Populate the deployed schema first so the migration must preserve real relationship history.
    with isolated_catalogue("_relationship_criticality_test", migrate=False) as (
        engine,
        config,
    ):
        command.upgrade(config, "head")
        with engine.begin() as connection:
            owner = connection.scalar(
                text(
                    "INSERT INTO users (username, password, email) "
                    "VALUES ('criticality-owner', 'unused', 'owner@example.test') RETURNING id"
                )
            )
            domain = connection.scalar(
                text(
                    "INSERT INTO domain (name, description, functional_owner_id) "
                    "VALUES ('Criticality governance', '', :owner) RETURNING id"
                ),
                {"owner": owner},
            )
            glossary = connection.scalar(
                text(
                    "INSERT INTO glossary (name, description, domain_id, glossary_owner_id) "
                    "VALUES ('Business context', '', :domain, :owner) RETURNING id"
                ),
                {"domain": domain, "owner": owner},
            )
            concepts = [
                connection.scalar(
                    text(
                        "INSERT INTO business_term "
                        "(glossary_id, kind, name, definition, business_term_owner_id) "
                        "VALUES (:glossary, :kind, :name, 'Agreed meaning', :owner) RETURNING id"
                    ),
                    {"glossary": glossary, "owner": owner, "kind": kind, "name": name},
                )
                for name, kind in (
                    ("Person", "business_object"),
                    ("Company", "business_term"),
                    ("Address", "business_attribute"),
                )
            ]
            person, company, address = concepts
            relationship_type = connection.scalar(
                text(
                    "INSERT INTO relationship_type "
                    "(glossary_id, key, label, description, created_by_id, updated_by_id) "
                    "VALUES (:glossary, 'related_to', 'is related to', 'Business context', :owner, :owner) "
                    "RETURNING id"
                ),
                {"glossary": glossary, "owner": owner},
            )
            values = {
                "type": relationship_type,
                "glossary": glossary,
                "owner": owner,
                "address": address,
            }
            for subject, state in (
                (person, "draft"),
                (company, "published"),
                (person, "retired"),
            ):
                connection.execute(
                    text(
                        "INSERT INTO business_term_relationship "
                        "(subject_term_id, relationship_type_id, object_term_id, owning_glossary_id, "
                        "state, created_by_id, updated_by_id) "
                        "VALUES (:subject, :type, :address, :glossary, :state, :owner, :owner)"
                    ),
                    values | {"subject": subject, "state": state},
                )
            original = (
                connection.execute(
                    text("SELECT * FROM business_term_relationship ORDER BY id")
                )
                .mappings()
                .all()
            )

        command.upgrade(config, "head")
        command.check(config)
        with engine.begin() as connection:
            upgraded = (
                connection.execute(
                    text("SELECT * FROM business_term_relationship ORDER BY id")
                )
                .mappings()
                .all()
            )
            assert [{key: row[key] for key in original[0]} for row in upgraded] == [
                dict(row) for row in original
            ]
            assert all(row["is_critical"] is False for row in upgraded)
            # Raw inserts use the database default, independently of SQLAlchemy's Python default.
            connection.execute(
                text(
                    "INSERT INTO business_term_relationship "
                    "(subject_term_id, relationship_type_id, object_term_id, owning_glossary_id, "
                    "created_by_id, updated_by_id) "
                    "VALUES (:subject, :type, :address, :glossary, :owner, :owner)"
                ),
                values | {"subject": address, "address": company},
            )
            assert (
                connection.scalar(
                    text("SELECT bool_or(is_critical) FROM business_term_relationship")
                )
                is False
            )
        # A reviewed edit can coexist with its original, but its history cannot be silently dropped.
        original_id = original[1]["id"]
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE business_term_relationship SET pending_retirement=true WHERE id=:id"
                ),
                {"id": original_id},
            )
            replacement_id = connection.scalar(
                text(
                    "INSERT INTO business_term_relationship "
                    "(subject_term_id, relationship_type_id, object_term_id, owning_glossary_id, "
                    "created_by_id, updated_by_id, replaces_relationship_id, is_critical) "
                    "VALUES (:subject, :type, :address, :glossary, :owner, :owner, :original, true) "
                    "RETURNING id"
                ),
                values | {"subject": company, "original": original_id},
            )
        with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
            command.downgrade(config, "base")
        with engine.begin() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT replaces_relationship_id FROM business_term_relationship WHERE id=:id"
                    ),
                    {"id": replacement_id},
                )
                == original_id
            )
            connection.execute(
                text("DELETE FROM business_term_relationship WHERE id=:id"),
                {"id": replacement_id},
            )
            connection.execute(
                text(
                    "UPDATE business_term_relationship SET pending_retirement=false WHERE id=:id"
                ),
                {"id": original_id},
            )
            with (
                pytest.raises(IntegrityError, match="is_critical"),
                connection.begin_nested(),
            ):
                connection.execute(
                    text("UPDATE business_term_relationship SET is_critical=NULL")
                )

        # The ORM default and explicit yes/no values persist without changing the other Address context.
        with Session(engine) as session:
            relationship = BusinessTermRelationship(
                subject_term_id=address,
                relationship_type_id=relationship_type,
                object_term_id=person,
                owning_glossary_id=glossary,
                created_by_id=owner,
                updated_by_id=owner,
            )
            session.add(relationship)
            session.flush()
            assert relationship.is_critical is False
            relationship.is_critical = True
            person_address = session.get(BusinessTermRelationship, original[0]["id"])
            assert person_address is not None
            person_address.is_critical = True
            session.commit()
            session.expire_all()
            assert relationship.is_critical is True
            assert person_address.is_critical is True
            company_address = session.get(BusinessTermRelationship, original[1]["id"])
            assert company_address is not None and company_address.is_critical is False

        with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
            command.downgrade(config, "base")
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT count(*) FROM business_term_relationship WHERE is_critical"
                    )
                )
                == 2
            )
        command.check(config)
