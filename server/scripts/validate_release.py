"""Validate the artifact in a clean interpreter; optionally migrate an isolated test schema."""

import argparse
import os
import subprocess
import sys
import uuid
import venv
from pathlib import Path
from tempfile import TemporaryDirectory


def check(root: Path, startup: bool) -> None:
    # This branch runs only in the clean interpreter with the artifact on its import path.
    import json

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from scripts.package_release import dependency_manifest

    recorded = json.loads((root / "dependency-manifest.json").read_text())
    assert recorded == dependency_manifest(root, recorded["extras"]), (
        "Dependency manifest mismatch"
    )
    graph = ScriptDirectory.from_config(Config(str(root / "alembic.ini")))
    assert graph.get_heads(), "Missing migration head"
    list(graph.walk_revisions())
    from app import main

    assert main.app.openapi()["paths"], "OpenAPI generation failed"
    assert Path(main.__file__).resolve().is_relative_to(root), (
        "Application loaded outside artifact"
    )
    if not startup:
        print("Artifact application, OpenAPI, migration imports and manifest: PASS")
        return
    run_isolated_startup(root)


def run_isolated_startup(root: Path) -> str:
    # Never reset a shared database. Only create/drop our unique schema in a loopback *_test database.
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    from app.core.config import DATABASE_URL

    if DATABASE_URL.host not in {"127.0.0.1", "localhost", "::1"} or not (
        DATABASE_URL.database or ""
    ).endswith("_test"):
        raise ValueError(
            "Isolated startup requires a loopback PostgreSQL *_test database."
        )
    schema = f"release_{uuid.uuid4().hex}_test"
    operator = create_engine(
        DATABASE_URL,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=120000 -c lock_timeout=5000",
        },
    )
    created = False
    try:
        with operator.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        with operator.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config(str(root / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        # A fresh process binds every application pool to ONLY our schema, not public.
        from cryptography.fernet import Fernet

        environment = os.environ.copy()
        environment["PGOPTIONS"] = f"-c search_path={schema}"
        environment["ENCRYPTION_KEY"] = Fernet.generate_key().decode("ascii")
        subprocess.run(
            [sys.executable, "-m", "scripts.validate_release", str(root), "--lifespan"],
            env=environment,
            check=True,
            timeout=60,
        )
        print("Artifact isolated migrations and application lifespan: PASS")
    finally:
        if created:
            with operator.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        operator.dispose()
    return schema


def check_lifespan() -> None:
    # Exercise real startup guards and HTTP contracts without provider calls or queued work.
    from fastapi.testclient import TestClient

    from app.main import app
    from scripts.release_preflight import main as preflight

    assert preflight() == 0, "Artifact schema preflight failed"
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def validate(root: Path, startup: bool) -> None:
    # Only the packaged dependencies and source can satisfy artifact imports.
    root = root.resolve()
    with TemporaryDirectory(prefix="marketplace-artifact-check-") as temporary:
        environment_root = Path(temporary) / "interpreter"
        venv.EnvBuilder(with_pip=False).create(environment_root)
        python = environment_root / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        environment = os.environ.copy()
        environment.update(
            PYTHONPATH=os.pathsep.join(
                [str(root / ".python_packages/lib/site-packages"), str(root)]
            ),
            PYTHONNOUSERSITE="1",
            PYTHON_DOTENV_DISABLED="1",
            EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP="false",
            EMBEDDING_MODEL_LOAD_ON_STARTUP="false",
            SYNC_WORKER_AUTOSTART="false",
            AI_MAPPING_WORKER_AUTOSTART="false",
            MARKETPLACE_AGENT_ENABLED="false",
        )
        if not startup:
            # Importing the application constructs its PostgreSQL URL. The offline checks
            # need a disposable URL shape, without borrowing an operator's database settings.
            environment.update(
                ENV="DEVELOPMENT",
                DB_HOST="127.0.0.1",
                DB_PORT="1",
                DB_NAME="artifact_check",
                DB_USER="artifact_check",
                DB_PASSWORD="artifact-check",
            )
        arguments = [
            str(python),
            str(root / "scripts/validate_release.py"),
            str(root),
            "--check",
        ]
        if startup:
            arguments.append("--startup")
        subprocess.run(
            arguments, cwd=temporary, env=environment, check=True, timeout=180
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--lifespan", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.lifespan:
        check_lifespan()
    elif arguments.check:
        check(arguments.artifact.resolve(), arguments.startup)
    else:
        validate(arguments.artifact, arguments.startup)


if __name__ == "__main__":
    main()
