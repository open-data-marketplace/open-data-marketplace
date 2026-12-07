"""Verify representative Application Domain and DAP seed behavior on MySQL."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.core.database.session import engine
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.seed_application_domains_and_daps import (
    DEFINITIONS,
    DEMO_MARKER,
    SeedResult,
    seed,
)
from scripts.seed_reference_data import DOMAINS
from scripts.seed_reference_data import seed as seed_reference_data
from tests.scripts.seed_support import seed_policy_administrator

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep both seeds and their owner records inside a rollback-isolated transaction."""
    isolated, _config = mysql_catalogue
    with (
        isolated.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session,
    ):
        try:
            yield session
        finally:
            transaction.rollback()


def test_seed_links_each_existing_domain_to_one_owned_dap_and_is_idempotent(
    db: Session,
) -> None:
    """The DAP records carry both production links and reuse each domain's owner."""
    seed_reference_data(db)
    seed_policy_administrator(db)
    owner = db.scalar(
        select(User)
        .join(
            UserDomainResponsibility,
            UserDomainResponsibility.user_id == User.id,
        )
        .where(UserDomainResponsibility.role == "data_domain_owner")
    )
    assert owner is not None
    unrelated_application_domain = ApplicationDomain(
        name=f"Unrelated application {uuid4().hex}",
        description="User-maintained application metadata.",
        application_domain_owner_id=owner.id,
    )
    unrelated_source = SourceSystem(
        code=f"unrelated_{uuid4().hex}",
        name=f"Unrelated source {uuid4().hex}",
        source_type="other",
        description="User-maintained source metadata.",
    )
    db.add_all([unrelated_application_domain, unrelated_source])
    db.flush()
    unrelated_before = (
        unrelated_application_domain.name,
        unrelated_application_domain.description,
        unrelated_application_domain.application_domain_owner_id,
        unrelated_source.code,
        unrelated_source.name,
        unrelated_source.source_type,
        unrelated_source.description,
    )

    # Release fixture setup's savepoint before the seed opens its own transaction.
    db.commit()
    result = seed(db)

    assert result == SeedResult(
        application_domains=len(DOMAINS),
        source_systems=1,
        owner_responsibilities=len(DOMAINS),
    )
    assert len(DOMAINS) == len(DEFINITIONS) == 18
    assert {definition.domain_key for definition in DEFINITIONS} == {
        definition.key for definition in DOMAINS
    }

    application_domain_rows = list(
        db.scalars(
            select(ApplicationDomain).where(
                ApplicationDomain.name.in_(
                    [item.application_domain_name for item in DEFINITIONS]
                )
            )
        )
    )
    source_system_rows = list(
        db.scalars(
            select(SourceSystem).where(
                SourceSystem.code.in_([item.source_system_code for item in DEFINITIONS])
            )
        )
    )
    assert len(application_domain_rows) == len(DOMAINS)
    assert len(source_system_rows) == 1
    application_domains = {item.name: item for item in application_domain_rows}
    source_systems = {item.code: item for item in source_system_rows}
    assert db.scalar(
        select(func.count())
        .select_from(UserApplicationDomainResponsibility)
        .where(
            UserApplicationDomainResponsibility.role == "application_domain_owner",
            UserApplicationDomainResponsibility.application_domain_id.in_(
                [item.id for item in application_domains.values()]
            ),
        )
    ) == len(DOMAINS)

    for definition in DEFINITIONS:
        domain = db.scalars(
            select(Domain).where(
                Domain.name
                == next(
                    item.name for item in DOMAINS if item.key == definition.domain_key
                )
            )
        ).one()
        application_domain = application_domains[definition.application_domain_name]
        source = source_systems[definition.source_system_code]
        assert application_domain.description.startswith(DEMO_MARKER)
        assert (
            application_domain.application_domain_owner_id == domain.functional_owner_id
        )
        assert (
            db.scalar(
                select(UserDomainResponsibility.id).where(
                    UserDomainResponsibility.domain_id == domain.id,
                    UserDomainResponsibility.user_id
                    == application_domain.application_domain_owner_id,
                    UserDomainResponsibility.role == "data_domain_owner",
                )
            )
            is not None
        )
        assert (
            db.scalar(
                select(UserApplicationDomainResponsibility.id).where(
                    UserApplicationDomainResponsibility.application_domain_id
                    == application_domain.id,
                    UserApplicationDomainResponsibility.user_id
                    == application_domain.application_domain_owner_id,
                    UserApplicationDomainResponsibility.role
                    == "application_domain_owner",
                )
            )
            is not None
        )
        assert source.name == definition.source_system_name
        assert (source.description or "").startswith(DEMO_MARKER)
        assert source.source_type == "databricks_unity_catalog"
        assert source.environment == "demo"
        assert (
            source.application_owner_id
            == application_domains[
                "Technology and IT Services"
            ].application_domain_owner_id
        )
        assert source.data_domain_id is None
        assert (
            source.application_domain_id
            == application_domains["Technology and IT Services"].id
        )
        assert source.is_active
        assert application_domain.created_at and application_domain.updated_at
        assert source.created_at and source.updated_at

    # Readback starts a session transaction; finish it before the idempotency run.
    db.commit()
    assert seed(db) == SeedResult()
    assert db.scalar(
        select(func.count())
        .select_from(ApplicationDomain)
        .where(
            ApplicationDomain.name.in_(
                [item.application_domain_name for item in DEFINITIONS]
            )
        )
    ) == len(DOMAINS)
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceSystem)
            .where(
                SourceSystem.code.in_([item.source_system_code for item in DEFINITIONS])
            )
        )
        == 1
    )
    assert unrelated_before == (
        unrelated_application_domain.name,
        unrelated_application_domain.description,
        unrelated_application_domain.application_domain_owner_id,
        unrelated_source.code,
        unrelated_source.name,
        unrelated_source.source_type,
        unrelated_source.description,
    )


def test_missing_canonical_domain_fails_without_creating_a_replacement(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing prerequisite is reported rather than silently recreated."""
    from scripts import seed_application_domains_and_daps as seed_module
    from scripts.seed_reference_data import DomainDefinition

    monkeypatch.setattr(
        seed_module,
        "DOMAINS",
        (DomainDefinition("missing", "Missing Domain", "Missing prerequisite.", ()),),
    )
    monkeypatch.setattr(
        seed_module,
        "DEFINITIONS",
        (
            seed_module.ApplicationDomainAndDAPDefinition(
                "missing",
                "Missing Applications",
                "Representative missing demo application domain.",
                "dap_missing",
                "Missing Data Platform",
                "Representative missing demo DAP.",
            ),
        ),
    )

    with pytest.raises(RuntimeError, match="Run scripts.seed_reference_data first"):
        seed(db)
    assert (
        db.scalar(
            select(func.count())
            .select_from(Domain)
            .where(Domain.name == "Missing Domain")
        )
        == 0
    )
