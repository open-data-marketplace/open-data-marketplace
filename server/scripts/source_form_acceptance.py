"""Local browser-test fixtures; never reset tables or write credentials to stdout."""

import json
import os
import sys
from secrets import token_urlsafe
from uuid import uuid4

from sqlalchemy import delete, select

from app.assets.model import Asset, AssetAttributeValue, AssetRelationship
from app.core.config import DATABASE_URL
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal
from app.core.security import hash_password
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.sync_service import run_source_system_sync
from app.users.model import User


def main() -> None:
    if os.environ.get("ENV") != "test":
        raise RuntimeError("Browser fixtures require explicit ENV=test")
    if DATABASE_URL.get_backend_name() != "postgresql" or DATABASE_URL.host not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise RuntimeError("Browser fixtures require a loopback PostgreSQL database")
    if not DATABASE_URL.database or not DATABASE_URL.database.endswith("_test"):
        raise RuntimeError("Browser fixtures require an isolated *_test database")
    if sys.argv[1] == "setup":
        username = f"browser_{uuid4().hex[:12]}"
        password = token_urlsafe(32)
        with SessionLocal() as db, db.begin():
            if (
                db.scalar(
                    select(SourceSystem.id).where(
                        (SourceSystem.code == "marketplace_db")
                        | (SourceSystem.name == "Marketplace Database")
                    )
                )
                is not None
            ):
                raise RuntimeError(
                    "Acceptance source already exists; refusing to modify it"
                )
            actor = User(
                username=username,
                password=hash_password(password),
                email=f"{username}@example.invalid",
                role="admin",
            )
            db.add(actor)
            db.flush()
            fixture = {
                "actor_id": actor.id,
                "login": {"username": username, "password": password},
                "connection": {
                    "host": DATABASE_URL.host,
                    "port": DATABASE_URL.port or 5432,
                    "username": DATABASE_URL.username,
                    "password": DATABASE_URL.password,
                    "database": DATABASE_URL.database,
                },
            }
        # An inherited private pipe, not stdout/stderr, consumed only by the test.
        os.write(3, json.dumps(fixture).encode())
    elif sys.argv[1] == "scan-detail":
        actor_id, source_id, run_id = map(int, sys.argv[2:5])
        with SessionLocal() as db:
            source = db.get_one(SourceSystem, source_id)
            run = db.get_one(SourceSystemSyncRun, run_id)
            if (
                source.code != f"browser_detail_{actor_id}"
                or run.source_system_id != source_id
            ):
                raise RuntimeError("Refusing to scan a non-fixture source")
        # A separate process claims the exact queued run through the real worker service.
        run_source_system_sync(run_id)
    elif sys.argv[1] in {"cleanup", "cleanup-detail"}:
        actor_id = int(sys.argv[2])
        source_id = int(sys.argv[3])
        with SessionLocal() as db, db.begin():
            actor = db.get_one(User, actor_id)
            if not actor.username.startswith("browser_"):
                raise RuntimeError("Refusing to remove a non-fixture user")
            if source_id:
                source = db.get_one(SourceSystem, source_id)
                if sys.argv[1] == "cleanup-detail":
                    if source.code != f"browser_detail_{actor_id}":
                        raise RuntimeError(
                            "Refusing to remove a non-fixture detail source"
                        )
                    ids = select(Asset.id).where(Asset.source_system_id == source_id)
                    db.execute(
                        delete(AssetRelationship).where(
                            AssetRelationship.source_asset_id.in_(ids)
                            | AssetRelationship.target_asset_id.in_(ids)
                        )
                    )
                    db.execute(
                        delete(AssetAttributeValue).where(
                            AssetAttributeValue.asset_id.in_(ids)
                        )
                    )
                    db.execute(delete(Asset).where(Asset.source_system_id == source_id))
                    db.execute(
                        delete(SourceSystemSyncRun).where(
                            SourceSystemSyncRun.source_system_id == source_id
                        )
                    )
                elif (
                    source.code != "marketplace_db"
                    or source.name != "Marketplace Database"
                ):
                    raise RuntimeError("Refusing to remove a non-fixture source")
                for model in (SourceSystemSyncSchedule, SourceSystemConnection):
                    db.execute(delete(model).where(model.source_system_id == source_id))
                # RESTRICT constraints deliberately prevent deleting any source
                # acquired by a worker or referenced by discovered Assets.
                db.delete(source)
            db.delete(actor)
    else:
        raise RuntimeError("Unknown browser fixture operation")


if __name__ == "__main__":
    main()
