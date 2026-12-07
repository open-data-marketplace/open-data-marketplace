"""Keyword indexes match runtime expressions and leave retained catalogue data intact."""

from alembic import command
from sqlalchemy import insert, text
from sqlalchemy.schema import CreateIndex

from app.domains.model import Domain
from app.use_cases.model import UseCase
from app.users.model import User


def test_keyword_indexes_roundtrip_and_runtime_expression(migration_catalogue):
    # Only this owned schema receives index DDL; the shared extension is never dropped or relocated.
    isolated, config = migration_catalogue
    names = ("ix_use_case_keyword_text", "ix_use_case_keyword_exact_name")
    with isolated.begin() as db:
        owner = db.scalar(
            insert(User.__table__)
            .values(
                username="retained",
                email="retained@example.test",
                password="fixture",
                role="admin",
            )
            .returning(User.id)
        )
        domain = db.scalar(
            insert(Domain.__table__)
            .values(name="Retained domain", description="", functional_owner_id=owner)
            .returning(Domain.id)
        )
        db.execute(
            insert(UseCase.__table__).values(
                name="Retained use",
                description="Literal 100%_\\value",
                business_objective="Preserve evidence",
                type="offensive",
                use_case_owner_id=owner,
                domain_id=domain,
                status="active",
            )
        )
        before = db.scalar(text("SELECT jsonb_agg(to_jsonb(use_case)) FROM use_case"))
        extension = db.scalar(
            text("SELECT extversion FROM pg_extension WHERE extname='pg_trgm'")
        )
        for name in names:
            model = next(i for i in UseCase.__table__.indexes if i.name == name)
            ddl = str(CreateIndex(model).compile(dialect=isolated.dialect))
            probe = name + "_probe"
            db.exec_driver_sql(
                ddl.replace("CREATE INDEX " + name, "CREATE INDEX " + probe, 1)
            )
            expressions = (
                db.execute(
                    text(
                        "SELECT pg_get_expr(indexprs,indrelid) FROM pg_index WHERE indexrelid IN (to_regclass(:original),to_regclass(:probe))"
                    ),
                    {"original": name, "probe": probe},
                )
                .scalars()
                .all()
            )
            assert len(expressions) == 2 and expressions[0] == expressions[1]
            db.exec_driver_sql("DROP INDEX " + probe)
        assert (
            db.scalar(text("SELECT jsonb_agg(to_jsonb(use_case)) FROM use_case"))
            == before
        )
        assert (
            db.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname='pg_trgm'")
            )
            == extension
        )
    command.check(config)
