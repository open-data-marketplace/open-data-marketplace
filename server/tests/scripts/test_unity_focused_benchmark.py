"""The focused harness cannot launch work from an unverified recovery baseline."""

import json
import sys
from typing import cast

import pytest

from scripts import unity_focused_benchmark as focused


def test_unverified_restore_blocks_before_http(tmp_path, monkeypatch):
    # Archive decoding is useful evidence but cannot be promoted silently to full restore acceptance.
    baseline = {
        "database_verified": True,
        "provider_verified": True,
        "artifact_verified": True,
        "backup": {"full_restore_verified": False},
    }
    monkeypatch.setattr(
        focused.httpx, "Client", lambda **_: pytest.fail("HTTP must not start")
    )
    with pytest.raises(ValueError, match="restoration"):
        focused.run_once(baseline, tmp_path / "output", tmp_path / "credentials")
    assert not (tmp_path / "output").exists()


def test_plan_is_read_only_even_without_verified_backup(tmp_path, monkeypatch, capsys):
    # Operators can inspect the prepared workflow while capacity blocks the recovery gate.
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"backup": {"full_restore_verified": False}}))
    monkeypatch.setattr(
        sys,
        "argv",
        ["focused", "--baseline", str(path), "--output", str(tmp_path / "run")],
    )
    monkeypatch.setattr(
        focused, "run_once", lambda *_: pytest.fail("No scan allowed in plan mode")
    )
    focused.main()
    assert json.loads(capsys.readouterr().out)["new_scans"] == 0
    assert not (tmp_path / "run").exists()


def test_exact_reference_includes_governance_and_clocks():
    # Matching counts or content fingerprints alone never satisfy the unchanged-state contract.
    reference = {
        "assets": {"rows": 1, "sha256": "identity-and-governance"},
        "asset_semantic_clocks": {"rows": 1, "sha256": "semantic-clock"},
    }
    baseline = {"source_manifests": {"13": reference, "14": reference}}
    focused.verify_reference({"13": reference, "14": reference}, baseline)
    changed = {**reference, "asset_semantic_clocks": {"rows": 1, "sha256": "different"}}
    with pytest.raises(ValueError, match="reference"):
        focused.verify_reference({"13": reference, "14": changed}, baseline)


def test_lost_submission_acknowledgement_is_not_retried(tmp_path):
    # An unknown HTTP outcome leaves durable intent for public-history inspection, without duplicate work.
    calls = []

    class Client:
        def post(self, path, **kwargs):
            # Simulate a successful server commit followed by a lost network acknowledgement.
            calls.append(path)
            raise TimeoutError("acknowledgement lost")

    with pytest.raises(TimeoutError):
        focused.submit_once(cast(focused.httpx.Client, Client()), tmp_path)
    assert calls == ["/source-systems/14/sync"]
    assert (
        json.loads((tmp_path / "submission-intent.json").read_text())["retry_post"]
        is False
    )
    assert not (tmp_path / "submission.json").exists()


@pytest.fixture
def scope_catalogue(monkeypatch):
    # Scope receipts use real PostgreSQL JSON projections in an owned miniature catalogue, never the accepted database schema.
    from sqlalchemy import text

    from tests.conftest import isolated_catalogue

    with isolated_catalogue("_scope_test", migrate=False) as (engine, _):
        with engine.begin() as db:
            db.execute(
                text(
                    "CREATE TABLE source_system_sync_run(id bigint PRIMARY KEY,source_system_id bigint NOT NULL,status text NOT NULL,scope_json jsonb,performance_settings jsonb,created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now())"
                )
            )
        monkeypatch.setattr(focused, "engine", engine)
        yield engine


def scope_row(
    engine,
    identifier,
    *,
    requested=None,
    effective=None,
    raw="empty",
    source=14,
    status="succeeded",
):
    # Only fixture-owned job rows are written; callers vary authority, availability and exact case-sensitive selection.
    from sqlalchemy import text

    scope = {
        "requested": requested if requested is not None else {},
        "effective": effective
        if effective is not None
        else {"catalogs": ["CaseCatalog"]},
    }
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO source_system_sync_run(id,source_system_id,status,scope_json,performance_settings) VALUES(:id,:source,:status,CAST(:scope AS jsonb),CAST(:settings AS jsonb))"
            ),
            {
                "id": identifier,
                "source": source,
                "status": status,
                "scope": json.dumps(scope),
                "settings": json.dumps({"scope_digest": raw}),
            },
        )


def test_default_request_encoding_preserves_exact_effective_scope(scope_catalogue):
    # Historical empty-request telemetry and explicit defaults have equal meaning without rewriting either raw digest.
    from app.connectors.models import DiscoveryScope

    scope_row(scope_catalogue, 58)
    scope_row(
        scope_catalogue,
        60,
        requested=DiscoveryScope().model_dump(mode="json"),
        raw="explicit-defaults",
    )
    proof = focused.compare_scopes(focused.scope_for_run(58), focused.scope_for_run(60))
    assert proof["passed"] and not proof["raw_digests_equal"]
    assert proof["reference_raw_digest"] == "empty"
    assert proof["current_raw_digest"] == "explicit-defaults"


@pytest.mark.parametrize(
    "requested,effective",
    [
        ({"catalogs": ["casecatalog"]}, None),
        ({"include_columns": False}, None),
        ({"schemas": []}, None),
        ({}, {"catalogs": ["casecatalog"]}),
        ({}, {"catalogs": ["CaseCatalog", "extra"]}),
    ],
)
def test_same_raw_digest_never_hides_changed_selection(
    scope_catalogue, requested, effective
):
    # Equal telemetry hashes cannot substitute for exact requested/effective membership or field-collection flags.
    scope_row(scope_catalogue, 58)
    scope_row(scope_catalogue, 60, requested=requested, effective=effective)
    with pytest.raises(ValueError, match="scope changed"):
        focused.compare_scopes(focused.scope_for_run(58), focused.scope_for_run(60))


@pytest.mark.parametrize(
    "source,status", [(13, "succeeded"), (14, "failed"), (14, "queued")]
)
def test_reference_must_be_completed_and_source_owned(scope_catalogue, source, status):
    # Another source or an incomplete job cannot certify the measurement scope.
    scope_row(scope_catalogue, 58, source=source, status=status)
    with pytest.raises(ValueError, match="successful Source14"):
        focused.scope_for_run(58)


def test_missing_and_unknown_scope_evidence_fails_closed(scope_catalogue):
    # Neither a future unsupported selection field nor absent effective evidence can claim equivalence.
    from sqlalchemy import text

    scope_row(scope_catalogue, 58, requested={"unknown_selection": True})
    with pytest.raises(ValueError, match="Unknown"):
        focused.scope_for_run(58)
    with scope_catalogue.begin() as db:
        db.execute(
            text("UPDATE source_system_sync_run SET scope_json='{}'::jsonb WHERE id=58")
        )
    with pytest.raises(ValueError, match="unavailable"):
        focused.scope_for_run(58)


def test_baseline_scope_selects_pinned_successful_reference(tmp_path, monkeypatch):
    # Reference selection ignores unrelated jobs/configurations and rejects a changed retained digest.
    expected = {
        "code_digest": "frozen",
        "scope_digest": "empty",
        "policy_digest": "policy",
        "lineage_digest": "lineage",
        "scan_flags": {"include_columns": True},
    }
    paths = []
    for identifier, source, status, settings in [
        (58, 14, "succeeded", expected),
        (59, 14, "succeeded", expected),
        (60, 13, "succeeded", expected),
        (61, 14, "failed", expected),
        (62, 14, "succeeded", {**expected, "policy_digest": "other"}),
    ]:
        path = tmp_path / f"run-{identifier}.json"
        path.write_text(
            json.dumps(
                {
                    "run_id": identifier,
                    "source_id": source,
                    "status": status,
                    "performance": {"settings": settings},
                }
            )
        )
        paths.append(str(path))
    baseline = {"effective_settings": expected, "performance_references": paths}
    calls = []

    def reference(identifier):
        # Simulate a narrow retained-job read while keeping selection behavior independently testable.
        calls.append(identifier)
        return {"run": identifier, "raw_digest": "empty"}

    monkeypatch.setattr(focused, "scope_for_run", reference)
    assert focused.baseline_scope(baseline)["run"] == 59
    assert calls == [59]
    monkeypatch.setattr(focused, "scope_for_run", lambda _: {"raw_digest": "changed"})
    with pytest.raises(ValueError, match="reference changed"):
        focused.baseline_scope(baseline)
    with pytest.raises(ValueError, match="No matching"):
        focused.baseline_scope({**baseline, "performance_references": []})
