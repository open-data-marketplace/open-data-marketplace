"""Resolve configured Soda catalogs without importing dataset or quality records."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, overload
from urllib.parse import quote, unquote

from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy.orm import Session

from app.authorization import policy
from app.connectors.egress import SourceDestinationDenied
from app.connectors.errors import ConnectorError
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.soda import catalog_scope as soda_catalog_scope
from app.soda.client import (
    DatasetIdentity,
    DatasourceIdentity,
    SodaMetadataClient,
)
from app.soda.configuration import SodaConnectionOptions, SodaMappingIssue
from app.soda.schemas import (
    SodaCatalogChoice,
    SodaCatalogMappingDraft,
    SodaCatalogMappingRead,
    SodaCatalogSelection,
    SodaDatasourceOption,
    SodaMappingTestResult,
    SodaMetadataRequest,
)
from app.source_systems.connection_identity import require_fresh_credential
from app.source_systems.connection_service import _load, update_source_connection
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
    SourceSystemConnectionUpdate,
)
from app.users.model import User

MAPPING_REASONS: dict[SodaMappingIssue, str] = {
    "ambiguous": "Soda datasets do not identify one complete physical catalog path.",
    "excluded": "The exact physical catalog is not selected in this mapping.",
    "not_mapped": "No exact Soda dataset catalog path matches a selected catalog.",
}


def _client(
    data: SodaMetadataRequest,
    db: Session,
    actor: User,
    *,
    release_transaction: bool = True,
) -> SodaMetadataClient:
    # Authorize secret reuse and release database reads before contacting Soda.
    policy.require_admin(actor)
    config = data.connection
    if config.connector_type != "soda":
        raise HTTPException(422, "A Soda connection is required")
    password = config.password
    if data.source_system_id is not None:
        source, stored = _load(data.source_system_id, db, actor)
        if source.source_type != "soda" or stored is None:
            raise HTTPException(422, "Saved Soda connection not found")
        require_fresh_credential(stored, config, password)
        if password is None and stored.encrypted_password:
            try:
                password = decrypt_password(stored.encrypted_password)
            except (EncryptionConfigurationError, CredentialDecryptionError):
                raise HTTPException(503, "Source credentials are unavailable") from None
    if password is None or not password.get_secret_value().strip():
        raise HTTPException(
            422, "Enter a Soda API Key Secret or reuse a saved credential"
        )
    if any(char in password.get_secret_value() for char in "\r\n"):
        raise HTTPException(422, "Soda API Key Secret must not contain line breaks")
    # Atomic configuration saves retain staged writes and locks; previews release read transactions.
    if release_transaction:
        db.rollback()
    try:
        return SodaMetadataClient(
            config.host,
            config.port,
            config.username,
            SecretStr(password.get_secret_value()),
        )
    except SourceDestinationDenied as error:
        raise HTTPException(422, error.user_message) from None


def _datasources(client: SodaMetadataClient) -> list[SodaDatasourceOption]:
    # Stable Soda datasource UUIDs are stored; labels and names are presentation metadata.
    try:
        sources = [
            DatasourceIdentity.model_validate(row) for row in client.read("datasources")
        ]
    except (ConnectorError, ValidationError) as error:
        message = (
            error.user_message
            if isinstance(error, ConnectorError)
            else "Soda datasource metadata is invalid"
        )
        raise HTTPException(422, message) from None
    if len({s.id for s in sources}) != len(sources) or len(
        {s.name for s in sources}
    ) != len(sources):
        raise HTTPException(422, "Soda datasource identities are ambiguous")
    return [
        SodaDatasourceOption(id=s.id, name=s.name, label=s.label or s.name)
        for s in sources
    ]


def list_datasources(
    data: SodaMetadataRequest, db: Session, actor: User
) -> list[SodaDatasourceOption]:
    # Selection lists need names only; analysis is performed in configuration, not on the saved page.
    return _datasources(_client(data, db, actor))


def _datasets(
    client: SodaMetadataClient, *, datasource_name: str | None = None
) -> list[DatasetIdentity]:
    # Share unambiguous dataset identities between catalog navigation and quality scans.
    try:
        datasets = [
            DatasetIdentity.model_validate(row)
            for row in (
                client.read("datasets")
                if datasource_name is None
                else client.read("datasets", datasource_name=datasource_name)
            )
        ]
    except (ConnectorError, ValidationError) as error:
        message = (
            error.user_message
            if isinstance(error, ConnectorError)
            else "Soda dataset metadata is invalid"
        )
        raise HTTPException(422, message) from None
    if len({dataset.id for dataset in datasets}) != len(datasets):
        raise HTTPException(
            422, "Soda returned duplicate dataset identities; retry validation"
        )
    return datasets


def _relative_parts(dataset: DatasetIdentity) -> list[str] | None:
    # Provider aliases are context; preserve exact physical path spelling and component boundaries.
    parts = dataset.datasetQualifiedName.split("/")
    if len(parts) < 2 or parts[0] != dataset.datasource.name or not all(parts):
        return None
    return parts[1:]


def dataset_catalog_path(
    dataset: DatasetIdentity,
) -> tuple[str | None, list[str]] | None:
    # Keep an explicit Unity workspace discriminator when Soda supplies a Marketplace locator.
    path = dataset.datasetQualifiedName.removeprefix(dataset.datasource.name + "/")
    if path.startswith("unity_catalog://"):
        workspace, *segments = path.removeprefix("unity_catalog://").split("/")
        if (
            not workspace
            or not segments
            or any(
                not value or quote(unquote(value), safe="") != value
                for value in [workspace, *segments]
            )
        ):
            return None
        return f"unity_catalog://{workspace}/", [unquote(value) for value in segments]
    parts = _relative_parts(dataset)
    return (None, parts) if parts is not None else None


def _analyze_mapping(
    data: SodaMetadataRequest,
    db: Session,
    actor: User,
    *,
    release_transaction: bool = True,
    allow_partial_selection: bool = False,
) -> SodaMappingTestResult:
    policy.require_admin(actor)
    options = data.connection.connection_options_json
    if not isinstance(options, SodaConnectionOptions):
        raise HTTPException(422, "Select catalogs and Soda datasources before testing")
    # Validate the entire selection, even if Soda has no datasource matching a selected catalog.
    catalogs = soda_catalog_scope.selected_catalogs(
        options,
        db,
        strict=True,
        lock=not release_transaction,
        expected=options.selected_catalog_locators,
    )
    if not allow_partial_selection and bool(catalogs) != bool(options.datasource_ids):
        raise HTTPException(
            422,
            "Select both eligible catalogs and Soda datasources, or clear the mapping.",
        )
    if not catalogs or not options.datasource_ids:
        return SodaMappingTestResult(
            datasources=_saved_rows(
                options.model_copy(update={"catalog_asset_ids": {}}), {}
            )
        )
    client = _client(data, db, actor, release_transaction=release_transaction)
    with ThreadPoolExecutor(max_workers=2) as executor:
        sources_read = executor.submit(_datasources, client)
        datasets_read = executor.submit(_datasets, client)
        sources = [
            source
            for source in sources_read.result()
            if source.id in options.datasource_ids
        ]
        datasets = datasets_read.result()
    if len(sources) != len(options.datasource_ids):
        raise HTTPException(
            422,
            "A selected Soda datasource no longer exists; reload the datasource list.",
        )
    if release_transaction:
        catalogs = soda_catalog_scope.selected_catalogs(
            options,
            db,
            strict=True,
            expected={str(c.id): c.locator for c in catalogs.values()},
        )
    by_name = {
        soda_catalog_scope.normalize_name(c.canonical_name): c
        for c in catalogs.values()
    }
    physical: dict[str, set[str]] = defaultdict(set)
    workspaces: dict[str, set[str]] = defaultdict(set)
    invalid = set()
    for dataset in datasets:
        path = dataset_catalog_path(dataset)
        if path is None or len(path[1]) < 2:
            invalid.add(dataset.datasource.name)
        else:
            prefix, parts = path
            physical[dataset.datasource.name].add(parts[0])
            if prefix is not None:
                workspaces[dataset.datasource.name].add(prefix)
    results = []
    for source in sources:
        paths = physical[source.name]
        prefixes = workspaces[source.name]
        if source.name in invalid or len(paths) > 1 or len(prefixes) > 1:
            issue: SodaMappingIssue = "ambiguous"
        elif not paths:
            issue = "not_mapped"
        else:
            part = next(iter(paths))
            catalog = by_name.get(soda_catalog_scope.normalize_name(part))
            # Name reservation is folded, but matching preserves exact provider spelling and boundaries.
            if (
                catalog
                and (not prefixes or catalog.prefix in prefixes)
                and catalog.prefix + quote(part, safe="") == catalog.locator
            ):
                results.append(
                    source.model_copy(
                        update={
                            "catalog_asset_id": catalog.id,
                            "catalog_name": catalog.display_name,
                            "target_source_system_id": catalog.target_id,
                            "target_connection_name": catalog.target_name,
                            "mapping_status": "mapped",
                        }
                    )
                )
                continue
            issue = "not_mapped"
        results.append(
            source.model_copy(
                update={
                    "mapping_status": issue,
                    "mapping_reason": MAPPING_REASONS[issue],
                }
            )
        )
    return SodaMappingTestResult(datasources=results)


def test_mapping(
    data: SodaMetadataRequest, db: Session, actor: User
) -> SodaMappingTestResult:
    # Configuration previews expose the same complete analysis that Save independently verifies.
    return _analyze_mapping(data, db, actor)


def validate_mapping_for_save(
    system_id: int,
    data: SourceSystemConnectionCreate,
    db: Session,
    actor: User,
    *,
    allow_partial_selection: bool = False,
) -> SodaConnectionOptions | None:
    # Client-supplied catalog IDs are never trusted; Save independently resolves the selected relationships.
    if data.connector_type != "soda" or not isinstance(
        data.connection_options_json, SodaConnectionOptions
    ):
        return None
    options = data.connection_options_json
    if options.target_connections is None:
        # A rule translation can be retained when clearing the separate catalog selection.
        return options
    result = _analyze_mapping(
        SodaMetadataRequest(source_system_id=system_id, connection=data),
        db,
        actor,
        release_transaction=False,
        allow_partial_selection=allow_partial_selection,
    )
    scope = soda_catalog_scope.selected_catalogs(options, db, strict=True)
    try:
        return SodaConnectionOptions.model_validate(
            {
                **data.connection_options_json.model_dump(exclude_none=True),
                "catalog_asset_ids": {
                    source.id: source.catalog_asset_id
                    for source in result.datasources
                    if source.catalog_asset_id is not None
                },
                "datasource_names": {
                    source.id: source.name for source in result.datasources
                },
                "selected_catalog_locators": {
                    str(c.id): c.locator for c in scope.values()
                },
                "catalog_mapping_issues": {
                    source.id: source.mapping_status
                    for source in result.datasources
                    if source.mapping_status in MAPPING_REASONS
                },
            }
        )
    except ValidationError:
        raise HTTPException(
            422, "Soda catalog configuration metadata is invalid"
        ) from None


def saved_datasources(
    system_id: int, db: Session, actor: User
) -> list[SodaDatasourceOption]:
    # Saved-page reads are local only; current physical Assets supply names, links and derived badges.
    policy.require_admin(actor)
    source, connection = _load(system_id, db, actor)
    if source.source_type != "soda" or connection is None:
        raise HTTPException(422, "Saved Soda connection not found")
    options = SourceSystemConnectionRead.model_validate(
        connection
    ).connection_options_json
    if not isinstance(options, SodaConnectionOptions):
        return []
    scope = (
        soda_catalog_scope.selected_catalogs(
            options, db, expected=options.selected_catalog_locators
        )
        if options.target_connections is not None
        else {}
    )
    return _saved_rows(options, scope)


def _saved_rows(
    options: SodaConnectionOptions,
    scope: dict[int, soda_catalog_scope.SelectedCatalog],
) -> list[SodaDatasourceOption]:
    # Keep displayed results tied to the same selection and revision read by the editor.
    relationships = options.catalog_asset_ids
    rows = []
    for identity in options.datasource_ids:
        catalog_id = relationships.get(identity) if relationships is not None else None
        catalog = scope.get(catalog_id) if catalog_id is not None else None
        name = catalog.display_name if catalog else None
        issue = (options.catalog_mapping_issues or {}).get(identity)
        stale = catalog_id is not None and name is None
        rows.append(
            SodaDatasourceOption(
                id=identity,
                name=options.datasource_names.get(identity, "Name not saved"),
                label=name if name is not None else "No catalog mapped",
                catalog_asset_id=catalog_id if name is not None else None,
                saved_catalog_asset_id=catalog_id,
                catalog_name=name,
                target_source_system_id=catalog.target_id if catalog else None,
                target_connection_name=catalog.target_name if catalog else None,
                mapping_status="not_validated"
                if relationships is None
                else "mapped"
                if name is not None
                else issue or "not_mapped",
                mapping_reason=(
                    "The saved catalog is no longer available at its selected path."
                    if stale
                    else MAPPING_REASONS.get(issue)
                    if issue
                    else None
                ),
            )
        )
    return rows


def _stored_soda(
    system_id: int, db: Session, actor: User, *, lock: bool = False
) -> SourceSystemConnectionRead:
    policy.require_admin(actor)
    source, connection = _load(system_id, db, actor, for_update=lock)
    if (
        source.source_type != "soda"
        or connection is None
        or connection.connector_type != "soda"
    ):
        raise HTTPException(404, "Save a Soda connection before mapping catalogs.")
    return SourceSystemConnectionRead.model_validate(connection)


def read_catalog_mapping(
    system_id: int, db: Session, actor: User
) -> SodaCatalogMappingRead:
    connection = _stored_soda(system_id, db, actor)
    options = connection.connection_options_json
    options = (
        options
        if isinstance(options, SodaConnectionOptions)
        else SodaConnectionOptions()
    )
    names = {target.id: target.name for target in soda_catalog_scope.unity_targets(db)}
    targets = []
    active = {}
    if options.target_connections is not None:
        active = soda_catalog_scope.selected_catalogs(
            options, db, expected=options.selected_catalog_locators
        )
        for target in options.target_connections:
            catalogs = []
            for identity in target.selected_catalog_ids:
                if catalog := active.get(identity):
                    catalogs.append(catalog.choice())
                else:
                    old = (options.selected_catalog_locators or {}).get(str(identity))
                    name = (
                        unquote(old.rsplit("/", 1)[-1])
                        if old
                        else f"Catalog {identity}"
                    )
                    catalogs.append(
                        SodaCatalogChoice(
                            id=identity,
                            name=name,
                            normalized_name=soda_catalog_scope.normalize_name(name),
                            locator=old,
                            available=False,
                            conflict="Saved catalog unavailable or renamed; remove and select it again.",
                        )
                    )
            targets.append(
                SodaCatalogSelection(
                    source_system_id=target.source_system_id,
                    name=names.get(
                        target.source_system_id,
                        f"Source System {target.source_system_id}",
                    ),
                    catalogs=catalogs,
                )
            )
    return SodaCatalogMappingRead(
        revision=connection.updated_at,
        targets=targets,
        datasource_ids=options.datasource_ids,
        results=_saved_rows(options, active),
    )


@overload
def edit_catalog_mapping(
    system_id: int,
    data: SodaCatalogMappingDraft,
    db: Session,
    actor: User,
    *,
    save: Literal[True],
) -> SodaCatalogMappingRead: ...


@overload
def edit_catalog_mapping(
    system_id: int,
    data: SodaCatalogMappingDraft,
    db: Session,
    actor: User,
    *,
    save: Literal[False],
) -> SodaMappingTestResult: ...


def edit_catalog_mapping(
    system_id: int,
    data: SodaCatalogMappingDraft,
    db: Session,
    actor: User,
    *,
    save: bool,
) -> SodaMappingTestResult | SodaCatalogMappingRead:
    stored = _stored_soda(system_id, db, actor, lock=save)
    if stored.updated_at != data.revision:
        raise HTTPException(
            409,
            "Soda settings changed since this page loaded. Copy your selections and reload before saving.",
        )
    if not data.target_connections and data.datasource_ids:
        raise HTTPException(
            422, "Clear the Soda datasource selections or add a connection."
        )
    ids = {
        str(identity)
        for target in data.target_connections
        for identity in target.selected_catalog_ids
    }
    if ids != set(data.selected_catalog_locators):
        raise HTTPException(
            422, "Refresh the selected catalog identities before saving."
        )
    existing = stored.connection_options_json
    try:
        options = SodaConnectionOptions(
            target_connections=data.target_connections,
            datasource_ids=data.datasource_ids,
            selected_catalog_locators=data.selected_catalog_locators,
            datasource_names={
                identity: name
                for identity, name in existing.datasource_names.items()
                if identity in data.datasource_ids
            }
            if isinstance(existing, SodaConnectionOptions)
            else {},
            business_rule_mapping=existing.business_rule_mapping
            if isinstance(existing, SodaConnectionOptions)
            else None,
        )
    except ValidationError:
        raise HTTPException(
            422, "Each target connection and datasource must be selected only once."
        ) from None
    if save:
        update_source_connection(
            system_id,
            SourceSystemConnectionUpdate(connection_options_json=options),
            db,
            actor,
            purge_removed_soda_mappings=True,
        )
        return read_catalog_mapping(system_id, db, actor)
    return test_mapping(
        SodaMetadataRequest(
            source_system_id=system_id,
            connection=SourceSystemConnectionCreate(
                connector_type="soda",
                host=stored.host,
                port=stored.port,
                username=stored.username,
                connection_options_json=options,
            ),
        ),
        db,
        actor,
    )
