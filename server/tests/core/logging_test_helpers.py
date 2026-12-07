"""Supply the startup trust configuration for production-mode logging probes."""

import certifi


def production_tls_environment() -> dict[str, str]:
    # Logging probes need a readable trust bundle to import the production application.
    return {"PGSSLMODE": "verify-full", "PGSSLROOTCERT": certifi.where()}


def use_loopback_test_database() -> None:
    # Production logging probes still connect to the disposable non-TLS PostgreSQL fixture.
    from app.core import config

    fixture_url = config.DATABASE_URL
    assert fixture_url.host in {"127.0.0.1", "localhost", "::1"}
    assert (fixture_url.database or "").endswith("_test")
    config.DATABASE_URL = fixture_url.update_query_dict({"sslmode": "disable"})


def metadata_fixture_arguments(module: str, *arguments: str) -> tuple[str, ...]:
    # Both single workers and supervised pool children bootstrap the same fixture transport.
    return (
        "-c",
        "from tests.core.logging_test_helpers import run_metadata_fixture_module; "
        "run_metadata_fixture_module()",
        module,
        *arguments,
    )


def run_metadata_fixture_module() -> None:
    # Preserve the real worker entry point and arguments while selecting its test database.
    import asyncio
    import runpy
    import sys

    module, *arguments = sys.argv[1:]
    assert module in {"scripts.sync_worker", "scripts.sync_workers"}
    use_loopback_test_database()
    sys.argv = [module, *arguments]
    spawn = asyncio.create_subprocess_exec

    async def spawn_fixture_worker(executable, *args, **kwargs):
        if args[:2] == ("-m", "scripts.sync_worker"):
            args = metadata_fixture_arguments(args[1], *args[2:])
        return await spawn(executable, *args, **kwargs)

    if module == "scripts.sync_workers":
        asyncio.create_subprocess_exec = spawn_fixture_worker
    runpy.run_module(module, run_name="__main__")
