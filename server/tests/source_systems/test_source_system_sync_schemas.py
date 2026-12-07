import json
from datetime import datetime

import pytest
from pydantic import ValidationError

from app.source_systems.model import (
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
    SourceSystemConnectionUpdate,
    SourceSystemSyncRunPageResponse,
    SourceSystemSyncRunRead,
    SourceSystemSyncScheduleCreate,
    SourceSystemSyncScheduleRead,
    SourceSystemSyncScheduleUpdate,
)

CONNECTION = {
    "connector_type": "mysql",
    "host": "mysql.example",
    "port": 3306,
    "username": "metadata_reader",
}
COUNTERS = (
    "assets_discovered",
    "assets_created",
    "assets_updated",
    "assets_unchanged",
    "relationships_created",
    "attributes_updated",
    "assets_marked_missing",
    "databases_discovered",
    "schemas_discovered",
    "collections_discovered",
    "fields_discovered",
    "tables_discovered",
    "views_discovered",
    "columns_discovered",
)


def test_connection_write_password_is_write_only_and_hidden() -> None:
    request = SourceSystemConnectionCreate.model_validate(
        {**CONNECTION, "password": "synthetic-test-password"}
    )
    assert request.password is not None
    assert request.password.get_secret_value() == "synthetic-test-password"
    assert "synthetic-test-password" not in repr(request)
    assert "password" not in request.model_dump()
    assert "password" not in json.loads(request.model_dump_json())
    assert "password" in request.model_json_schema(mode="validation")["properties"]
    assert (
        "password" not in request.model_json_schema(mode="serialization")["properties"]
    )


def test_omitted_password_is_not_a_credential_update() -> None:
    request = SourceSystemConnectionCreate.model_validate(CONNECTION)
    assert request.password is None
    assert "password" not in request.model_fields_set
    assert "password" not in request.model_dump(exclude_unset=True)
    with pytest.raises(ValidationError, match="Omit password"):
        SourceSystemConnectionCreate.model_validate({**CONNECTION, "password": None})
    with pytest.raises(ValidationError):
        SourceSystemConnectionCreate.model_validate({**CONNECTION, "password": ""})


@pytest.mark.parametrize(
    "field", ["password", "encrypted_password", "credential_version"]
)
def test_non_secret_patch_cannot_replace_credentials(field: str) -> None:
    with pytest.raises(ValidationError):
        SourceSystemConnectionUpdate.model_validate({field: "not-accepted"})


def test_connection_patch_preserves_omitted_fields_and_accepts_nullable_clears() -> (
    None
):
    patch = SourceSystemConnectionUpdate(database_name=None, ssl_mode=None)
    assert patch.model_dump(exclude_unset=True) == {
        "database_name": None,
        "ssl_mode": None,
    }
    assert SourceSystemConnectionUpdate().model_dump(exclude_unset=True) == {}


@pytest.mark.parametrize(
    "field", ["connector_type", "host", "port", "username", "is_enabled"]
)
def test_connection_patch_rejects_null_required_fields(field: str) -> None:
    with pytest.raises(ValidationError, match="cannot be null"):
        SourceSystemConnectionUpdate.model_validate({field: None})


@pytest.mark.parametrize(
    "values",
    [
        {"port": 0},
        {"port": 65536},
        {"host": ""},
        {"host": "mysql://reader:secret@host"},
        {"host": "reader:secret@host"},
        {"username": ""},
        {"connector_type": "MySQL"},
        {"encrypted_password": "not-accepted"},
        {"connection_url": "mysql://reader:secret@host"},
    ],
)
def test_connection_validates_configuration(values: dict) -> None:
    with pytest.raises(ValidationError):
        SourceSystemConnectionCreate.model_validate({**CONNECTION, **values})


@pytest.mark.parametrize(
    "options",
    [
        {"password": "test-only"},
        {"nested": [{"PASSWORD": "test-only"}]},
        {"dsn": "test-only"},
        {"endpoint": "mysql://reader:test-only@host/db"},
    ],
)
@pytest.mark.parametrize(
    "schema", [SourceSystemConnectionCreate, SourceSystemConnectionUpdate]
)
def test_connection_options_reject_secret_fields_and_password_urls(
    schema, options: dict
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate(
            {
                **(CONNECTION if schema is SourceSystemConnectionCreate else {}),
                "connection_options_json": options,
            }
        )


@pytest.mark.parametrize("ciphertext", [None, "synthetic-ciphertext"])
def test_connection_read_is_redacted_even_when_validating_an_orm_model(
    ciphertext,
) -> None:
    connection = SourceSystemConnection(
        **CONNECTION,
        id=7,
        source_system_id=3,
        encrypted_password=ciphertext,
        is_enabled=False,
        credential_version=1,
        connection_options_json={"connect_timeout": 10},
    )
    response = SourceSystemConnectionRead.model_validate(connection)
    result = json.loads(response.model_dump_json())
    assert result["credentials_configured"] is bool(ciphertext)
    assert result["connection_options_json"]["connect_timeout"] == 10
    assert result["connection_options_json"]["verify_server_certificate"] is True
    assert "encrypted_password" not in result
    assert "password" not in result
    assert "synthetic-ciphertext" not in response.model_dump_json()
    assert "encrypted_password" not in response.model_json_schema()["properties"]
    assert "password" not in response.model_json_schema()["properties"]


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"interval_minutes": 10},
        {"cron_expression": "0 * * * *"},
        {"is_enabled": True, "interval_minutes": 10},
        {"is_enabled": True, "cron_expression": "0 * * * *"},
    ],
)
def test_schedule_accepts_valid_expression_choices(values: dict) -> None:
    assert SourceSystemSyncScheduleCreate.model_validate(values).timezone == "UTC"


@pytest.mark.parametrize(
    "values",
    [
        {"is_enabled": True},
        {"interval_minutes": 10, "cron_expression": "0 * * * *"},
        {"is_enabled": True, "interval_minutes": 10, "cron_expression": "0 * * * *"},
        {"interval_minutes": 0},
        {"interval_minutes": -1},
        {"interval_minutes": 2**31},
        {"cron_expression": "   "},
        {"timezone": "Not/A_Timezone"},
        {"timezone": "/etc/passwd"},
    ],
)
def test_schedule_rejects_invalid_configuration(values: dict) -> None:
    with pytest.raises(ValidationError):
        SourceSystemSyncScheduleCreate.model_validate(values)


def test_schedule_update_validates_merged_state_and_preserves_omissions() -> None:
    current = SourceSystemSyncScheduleCreate(is_enabled=True, interval_minutes=30)
    assert (
        SourceSystemSyncScheduleUpdate(timezone="Europe/Amsterdam")
        .resolve(current)
        .interval_minutes
        == 30
    )
    assert SourceSystemSyncScheduleUpdate().resolve(current) == current
    switched = SourceSystemSyncScheduleUpdate(
        interval_minutes=None, cron_expression="0 * * * *"
    ).resolve(current)
    assert switched.interval_minutes is None
    assert switched.cron_expression == "0 * * * *"
    with pytest.raises(ValidationError, match="not both"):
        SourceSystemSyncScheduleUpdate(cron_expression="0 * * * *").resolve(current)
    with pytest.raises(ValidationError, match="exactly one"):
        SourceSystemSyncScheduleUpdate(interval_minutes=None).resolve(current)
    disabled = SourceSystemSyncScheduleUpdate(
        is_enabled=False, interval_minutes=None
    ).resolve(current)
    assert not disabled.is_enabled and disabled.interval_minutes is None
    with pytest.raises(ValidationError, match="exactly one"):
        SourceSystemSyncScheduleUpdate(is_enabled=True).resolve(disabled)


@pytest.mark.parametrize(
    "values",
    [
        {"is_enabled": None},
        {"timezone": None},
        {"interval_minutes": 5, "cron_expression": "0 * * * *"},
    ],
)
def test_schedule_update_rejects_invalid_patches(values: dict) -> None:
    with pytest.raises(ValidationError):
        SourceSystemSyncScheduleUpdate.model_validate(values)


def test_schedule_read_serializes_orm_timestamps() -> None:
    schedule = SourceSystemSyncSchedule(
        id=1, source_system_id=3, is_enabled=False, timezone="UTC"
    )
    result = SourceSystemSyncScheduleRead.model_validate(schedule).model_dump(
        mode="json"
    )
    assert result["next_run_at"] is None
    assert result["last_enqueued_at"] is None
    assert result["created_at"] == schedule.created_at.isoformat()


def test_sync_run_history_preserves_status_scope_counters_and_timestamps() -> None:
    run = SourceSystemSyncRun(
        id=5,
        source_system_id=3,
        trigger_type="api",
        status="partially_succeeded",
        scope_json={"databases": ["sales"]},
        started_at=datetime.fromisoformat("2026-10-15T00:00:00"),
        error_code="SCOPE_INCOMPLETE",
        error_message="A database could not be scanned",
        **dict.fromkeys(COUNTERS, 0),
    )
    response = SourceSystemSyncRunPageResponse(
        items=[SourceSystemSyncRunRead.model_validate(run)], total=1
    )
    result = json.loads(response.model_dump_json())
    assert result["total"] == 1
    item = result["items"][0]
    assert item["trigger_type"] == "api"
    assert item["status"] == "partially_succeeded"
    assert item["scope_json"] == {"databases": ["sales"]}
    assert item["started_at"] == "2026-10-15T00:00:00"
    for name in COUNTERS:
        assert item[name] == 0
    assert item["completed_at"] is None
    assert item["heartbeat_at"] is None
