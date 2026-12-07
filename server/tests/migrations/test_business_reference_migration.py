"""Fresh installs enforce shared meaning and retain Collection-local explanations."""

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def test_reference_guards_and_retained_local_definition(migration_catalogue):
    # A thin local reference may explain its context but cannot duplicate or redirect meaning.
    engine, config = migration_catalogue
    with engine.begin() as db:
        owner = db.scalar(
            text(
                "INSERT INTO users(username,password,email) VALUES ('reference-owner','unused','') RETURNING id"
            )
        )
        domain = db.scalar(
            text(
                "INSERT INTO domain(name,description,functional_owner_id) "
                "VALUES ('Reference governance','',:owner) RETURNING id"
            ),
            {"owner": owner},
        )
        collections = [
            db.scalar(
                text(
                    "INSERT INTO glossary(name,description,domain_id,glossary_owner_id) "
                    "VALUES (:name,'',:domain,:owner) RETURNING id"
                ),
                {"name": name, "domain": domain, "owner": owner},
            )
            for name in ("Authoritative", "Local")
        ]
        source = db.scalar(
            text(
                "INSERT INTO business_term(glossary_id,kind,name,definition,business_term_owner_id) "
                "VALUES (:glossary,'business_object','Customer','Agreed meaning',:owner) RETURNING id"
            ),
            {"glossary": collections[0], "owner": owner},
        )
        local = db.scalar(
            text(
                "INSERT INTO business_term(glossary_id,kind,referenced_business_concept_id,"
                "name,definition,status,business_term_owner_id,archived,current,version,reference_definition) "
                "VALUES (:target,'business_object',:source,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'Local explanation') RETURNING id"
            ),
            {"target": collections[1], "source": source},
        )
        with (
            pytest.raises(DBAPIError, match="ck_business_term_reference_definition"),
            db.begin_nested(),
        ):
            db.execute(
                text(
                    "UPDATE business_term SET reference_definition='Not a reference' WHERE id=:id"
                ),
                {"id": source},
            )
        with (
            pytest.raises(DBAPIError, match="identity cannot change"),
            db.begin_nested(),
        ):
            db.execute(
                text(
                    "UPDATE business_term SET referenced_business_concept_id=NULL WHERE id=:id"
                ),
                {"id": local},
            )
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    with engine.connect() as db:
        assert (
            db.scalar(
                text("SELECT reference_definition FROM business_term WHERE id=:id"),
                {"id": local},
            )
            == "Local explanation"
        )
    command.check(config)
