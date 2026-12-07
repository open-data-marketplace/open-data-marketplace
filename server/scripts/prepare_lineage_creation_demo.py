"""Create isolated development metadata for a custodian's real import walkthrough."""

import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.lineage_access import LineageSourceScope
from app.assets.model import Asset, AssetType
from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import engine
from app.core.security import create_session_token
from app.source_systems.model import SourceSystem
from app.users.model import User


def prepare() -> None:
    # Dedicated sources and assignments avoid changing permissions on anyone's existing metadata.
    if application_environment() != "DEVELOPMENT":
        raise RuntimeError("Requires the development application")
    with Session(engine, expire_on_commit=False) as db:
        admin = db.scalar(
            select(User).where(User.role == "admin", User.is_disabled.is_(False))
        )
        table = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert admin and table
        key = uuid4().hex[:8]
        user = User(
            username=f"lineage-custodian-{key}",
            password="unused",
            email="",
            role="guest",
        )
        domain = ApplicationDomain(
            name=f"Lineage import {key}",
            description="Development validation",
            application_domain_owner_id=admin.id,
        )
        source = SourceSystem(
            code=f"custodian-{key}", name=f"Claims import {key}", source_type="mysql"
        )
        other = SourceSystem(
            code=f"outside-{key}", name=f"Restricted source {key}", source_type="mysql"
        )
        db.add_all([user, domain, source, other])
        db.flush()
        # Give the demo custodian canonical source custody, matching ordinary Asset management.
        source.application_domain_id = domain.id
        db.add_all(
            [
                UserApplicationDomainResponsibility(
                    user_id=user.id,
                    application_domain_id=domain.id,
                    role="data_custodian",
                ),
                LineageSourceScope(
                    source_system_id=source.id, application_domain_id=domain.id
                ),
            ]
        )
        uri = f"mysql://{source.code}/insurance/policies"
        asset = Asset(
            name="policies",
            asset_type_id=table.id,
            source_system_id=source.id,
            external_qualified_name=uri,
        )
        db.add(asset)
        db.commit()
        # Keep the browser session outside the repository with owner-only permissions.
        output = Path("/tmp/marketplace-lineage-creation-session.json")
        output.touch(mode=0o600, exist_ok=True)
        output.chmod(0o600)
        output.write_text(
            json.dumps(
                {
                    "cookie": create_session_token(
                        user.id, session_version=user.session_version
                    ),
                    "asset_id": asset.id,
                    "uri": uri,
                    "new_uri": f"mysql://{source.code}/analytics/claims_created",
                    "outside_uri": f"mysql://{other.code}/analytics/forbidden",
                    "source_id": source.id,
                    "source_name": source.name,
                }
            )
        )
        print("Custodian creation fixture prepared in a private temporary file.")


if __name__ == "__main__":
    # Run only on explicit request during development verification.
    prepare()
