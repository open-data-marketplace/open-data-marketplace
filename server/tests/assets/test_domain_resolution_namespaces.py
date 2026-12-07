"""Namespace reuse must not cache assignment authority or change exact names."""

from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.assets.domain_resolution import _assignment_chain
from app.source_systems.model import SourceSystem
from app.source_systems.scan_service import chain_for_name


def test_assignment_namespace_profile_is_reused_only_in_its_session(monkeypatch):
    # A large import resolves connector syntax once while retaining every case-sensitive namespace.
    calls = []
    kinds = ["catalog", "schema"]

    def registry():
        calls.append(True)
        return SimpleNamespace(
            configuration=lambda _scheme: SimpleNamespace(container_kinds=kinds)
        )

    monkeypatch.setattr("app.connectors.create_default_registry", registry)
    source = SourceSystem(code="source", source_type="unity_catalog")
    with Session() as db:
        for name in (
            "unity_catalog://source/Cat/Schema/Table",
            "unity_catalog://source/cat/schema/Table",
        ):
            assert _assignment_chain(db, source, name) == chain_for_name(
                source, name, container_kinds=("catalog", "schema")
            )
        assert len(calls) == 1
    # A later request sees a newly resolved profile rather than a process-wide stale capability.
    kinds[:] = ["database"]
    with Session() as db:
        result = _assignment_chain(
            db, source, "unity_catalog://source/Cat/Schema/Table"
        )
        assert result == chain_for_name(
            source,
            "unity_catalog://source/Cat/Schema/Table",
            container_kinds=("database",),
        )
    assert len(calls) == 2


def test_assignment_unknown_and_absent_locators_keep_existing_boundaries(monkeypatch):
    # Historical connector schemes keep their database fallback and malformed names grant no namespace.
    calls = []

    def registry():
        calls.append(True)
        return SimpleNamespace(configuration=lambda _scheme: None)

    monkeypatch.setattr("app.connectors.create_default_registry", registry)
    source = SourceSystem(code="source", source_type="legacy")
    with Session() as db:
        assert _assignment_chain(db, source, None) == []
        assert _assignment_chain(db, source, "unqualified") == []
        assert not calls
        name = "legacy://source/Exact%2FName/Child"
        assert _assignment_chain(db, source, name) == chain_for_name(
            source, name, container_kinds=("database",)
        )
        assert len(calls) == 1
