"""Register representative development metadata for the real Custom Lineage walkthrough."""

import json
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import engine
from app.core.security import create_session_token
from app.users.model import User


def prepare() -> None:
    # This opt-in fixture only adds clearly identified development catalogue records.
    if application_environment() != "DEVELOPMENT":
        raise RuntimeError(
            "Lineage walkthrough fixtures require a development environment"
        )
    from app.source_systems.model import SourceSystem

    with Session(engine) as db:
        user = db.scalar(
            select(User).where(User.role == "admin", User.is_disabled.is_(False))
        )
        if user is None:
            raise RuntimeError("An existing development administrator is required")
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        flow_type = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "data_flow"
            )
        )
        assert table_type and flow_type
        systems = {}
        for code, label in (
            ("policy-db", "Policy administration"),
            ("analytics-db", "Claims analytics"),
        ):
            source = db.scalar(select(SourceSystem).where(SourceSystem.code == code))
            if source is None:
                source = SourceSystem(
                    code=code,
                    name=label,
                    source_type="mysql",
                    description="Development lineage walkthrough metadata.",
                )
                db.add(source)
                db.flush()
            systems[code] = source
        assets = []
        run = uuid4().hex[:8]
        for key, database, name, description in (
            (
                "policy-db",
                "insurance",
                "policies",
                "Policy records feeding claims analytics. Development walkthrough dataset.",
            ),
            (
                "analytics-db",
                "staging",
                "claims",
                "Normalized claims staging. Development walkthrough dataset.",
            ),
            (
                "analytics-db",
                "mart",
                "claims",
                "Aggregated claims analytics. Development walkthrough dataset.",
            ),
            (
                "policy-db",
                "insurance",
                "policy_snapshot",
                "Existing daily policy snapshot. Development walkthrough dataset.",
            ),
        ):
            uri = f"mysql://{key}/{database}-{run}/{name}"
            asset = db.scalar(
                select(Asset).where(
                    Asset.source_system_id == systems[key].id,
                    Asset.external_qualified_name == uri,
                )
            )
            if asset is None:
                asset = Asset(
                    name=name,
                    display_name={
                        "insurance": "Policies"
                        if name == "policies"
                        else "Policy snapshot",
                        "staging": "Claims staging",
                        "mart": "Claims mart",
                    }[database],
                    description=description,
                    source_system_id=systems[key].id,
                    asset_type_id=table_type.id,
                    external_qualified_name=uri,
                )
                db.add(asset)
                db.flush()
            assets.append(asset)
        # The initial screenshot includes one real, pre-existing catalogue assertion.
        if not db.scalar(
            select(AssetRelationship.id).where(
                AssetRelationship.relationship_type_id == flow_type.id,
                AssetRelationship.source_asset_id == assets[0].id,
                AssetRelationship.target_asset_id == assets[3].id,
            )
        ):
            db.add(
                AssetRelationship(
                    relationship_type_id=flow_type.id,
                    source_asset_id=assets[0].id,
                    target_asset_id=assets[3].id,
                    metadata_json={
                        "origin": "manual",
                        "transformation": {
                            "type": "snapshot",
                            "description": "Daily policy snapshot",
                        },
                    },
                )
            )
        db.commit()
        fixture = {
            "cookie": create_session_token(
                user.id, session_version=user.session_version
            ),
            "asset_ids": [asset.id for asset in assets],
            "asset_uris": [asset.external_qualified_name for asset in assets],
            "run": run,
        }
        output = Path(
            os.environ.get(
                "LINEAGE_DEMO_SESSION", "/tmp/marketplace-lineage-session.json"
            )
        )
        output.touch(mode=0o600, exist_ok=True)
        output.chmod(0o600)
        output.write_text(json.dumps(fixture))
        print(
            "Development lineage metadata prepared; session fixture written to a private temporary file."
        )


if __name__ == "__main__":
    # Keep fixture generation an explicit development command, never application startup behavior.
    prepare()
