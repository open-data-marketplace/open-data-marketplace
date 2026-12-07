# Unity Catalog

Marketplace imports technical metadata from OSS Unity Catalog and Databricks
Unity Catalog. It records Assets, containment and supported lineage so people can
find and govern data. The scan records metadata and leaves business rows and file
contents at the source. Use [Source Systems](source-systems.md) to register and
manage a connection.

- [Install Unity Catalog locally with its UI](#install-unity-catalog-locally-with-its-ui)
- [Register and scan a Source System](#register-and-scan-a-source-system)
- [Interpret scan coverage and missing Assets](#interpret-scan-coverage-and-missing-assets)
- [Asset identity](#asset-identity)
- [Field ownership](#field-ownership)
- [Lineage and governed access](#lineage-and-governed-access)
- [Scan execution and recovery](#scan-execution-and-recovery)
- [Monitor and tune scans](#monitor-and-tune-scans)

## Register and scan a Source System

1. Register the Unity Catalog connection and configure its provider endpoint and
   credentials. For Databricks, check the [source permissions required for
   scanning](application-catalog-scanning.md#databricks-unity-catalog-source-permissions).
2. Review and publish the source mappings that include the relevant catalogs
   and schemas. Confirm Data Domain assignments and any delegated scopes.
3. Start a metadata scan and review its status and scope history. A selected
   scope narrows the request while published exclusions and permission checks
   continue to apply. Separately delegated or explicitly included schemas may
   be discovered while enumerating their catalog.
4. Open the resulting Assets to inspect technical metadata, ownership and
   lineage. Use [Source Systems](source-systems.md) for the controls and
   [Technical Catalogue Configuration](technical-catalogue-configuration.md)
   for the Asset metamodel.

External Applications with explicit grants can list eligible catalogs, submit
a scan for one catalog and poll their own job through the
[scanning API](application-catalog-scanning.md). The API rechecks eligibility
at submission and execution.

## Interpret scan coverage and missing Assets

Coverage belongs to the actual catalog or schema population and requested Asset
types. A complete empty listing is evidence of absence only when the listing is
authoritative for that scope. Databricks may omit an empty result array. A
continuation token still requires another page. Cancellation, repeated tokens,
malformed data, missing column metadata or denied access can prevent coverage.

A partial run can retain successfully observed metadata and reconcile qualifying
complete sibling scopes. Incomplete, pending, excluded or conflicting scopes
cannot establish that unseen Assets are missing. Authoritative evidence that a
container disappeared can also cover its retained discovered descendants.
A stable identity observed at a new path prevents treating the old path as a
deleted container. Narrow scans preserve unrelated coverage.

Reconciliation applies only to eligible source-owned identities and respects
manual lifecycle intent. A recorded missing transition can restore the earlier
active or deprecated state if the same identity reappears. Archived Assets
remain archived. Missing status preserves the record and its governance history.

## Asset identity

Marketplace binds a Unity identity to the registered Source System. Native IDs
are case-sensitive and distinct for catalogs, schemas and objects. Tables and
views share the object namespace. A qualified name is a locator that can change.

- A supported same-ID rename, move or compatible table/view conversion retains
  the Asset ID and its governance context. An incompatible retained attribute
  or relationship blocks type evolution.
- A different ID at the same name is a different Asset. Marketplace preserves
  the previous record and does not adopt manual Assets by name.
- Columns use a verified parent identity and an explicit provider column ID
  when supplied, otherwise the exact column name. A name-only column rename
  creates a new Asset. Replacing the parent creates new child identities.
- Objects without native IDs use scoped locators. A confirmed missing transition
  ends continuity. Without a stable ID, an unobserved delete and recreation at
  the same name cannot be distinguished from continuous presence.
- Contradictory claims are withheld. Legacy identities can be upgraded only
  with retained native identity evidence or verified parent containment.

## Field ownership

| Metadata | Scan behavior |
| --- | --- |
| Provider name, locator, type and containment | Refresh from eligible observations of the verified identity. |
| Column types, nullability and related attributes | Refresh reported values. Omission preserves prior optional values and explicit null clears an optional value where supported. |
| Asset Definition | Source comments refresh source-owned descriptions. Omission preserves, null clears and returned whitespace is retained. An authorized change makes the Definition stewardship-owned. Legacy text with unknown provenance is preserved. |
| Display name, Data Owner and explicit Data Domain assignment | Preserve Marketplace decisions. Published policies recalculate inherited assignments and eligibility. |
| View SQL | Enabled collection records supplied definitions. Disabling collection preserves stored values and stops the scan from parsing or refreshing SQL. |
| Manual lifecycle and lineage | Preserve manual decisions and independent relationship evidence. |

The most recent observed provider description is separate from the steward
Definition. [Programmatic publication](data-product-asset-descriptions.md) can
update an Asset description with its own authority and provenance rules.
Marketplace audits authorized governance changes. Routine scan observations
are recorded in scan history and do not generate per-Asset Change audit events.

## Lineage and governed access

Lineage references resolve only to current eligible source Assets. An explicit
ID can identify a renamed endpoint. Name-only references require unique observed
identities. References do not create Assets. Provider evidence remains additive,
and incomplete or empty provider results preserve earlier manual and provider
relationships. See [Source lineage collection](source-lineage-collection.md).

For governed access, an approved Data Use Contract can queue Unity view
deployment. Marketplace applies the saved exclusions, masks and row filters and
records deployment readiness after verifying the destination views. Administrators
configure a destination within the supported Domain and sharing scope. See
[Unity Catalog view deployment](data-use-contract-owner-workflow.md#unity-catalog-view-deployment)
for assignments, permissions and recovery.

## Scan execution and recovery

Marketplace pins the requested scope, published policy and applicable execution
settings to the run. Workers check current authority and ownership before
committing. In staged discovery, durable page receipts and observations allow
work to resume from committed cursors without repeating committed mutations.
Discovery checks identity across the relevant retained inventory before applying
observations. The comparison phase classifies changes and evaluates missing
candidates using bounded windows. An unchanged observation can still require
policy evaluation.

Application commits bounded groups and records progress with their receipts.
Finalization checks the applied state, reconciles qualified missing candidates,
and records coverage, lineage and compatibility outcomes. Publication and
application-scanning readiness rely on the current generation's completed
evidence. A completed page, successful write batch or stale terminal count
alone does not establish readiness.

Workers coordinate with expiring leases, fenced commits and shared provider
limits. A takeover preserves committed work and rechecks mutable evidence under
its own attempt. Pause new intake and let owned work reach a safe boundary
before changing settings or restarting workers. Keep active and recoverable
staging available and use supported retention workflows for terminal runs.
See [Scan requests](scan-request-queue.md) and
[Source scan execution](source-scan-execution.md).

## Monitor and tune scans

Read coverage, retry and pending indicators first. Then use
[Scan telemetry](scan-telemetry.md) to identify provider waits, discovery,
comparison, application or finalization costs. Worker-seconds across concurrent
processes differ from wall-clock duration. Quota waits and claim occupancy are
separate from active provider requests.

| Tuning area | Representative settings |
| --- | --- |
| Discovery mode and concurrency | `SYNC_UNITY_DISCOVERY_MODE`, `UNITY_STAGING_DISCOVERY_RUN_LIMIT`, `UNITY_STAGING_DISCOVERY_SOURCE_LIMIT`, `UNITY_STAGING_DISCOVERY_GLOBAL_LIMIT` |
| Provider rate and discovery work per claim | `UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND`, `UNITY_STAGING_DISCOVERY_QUANTUM_PAGES`, `UNITY_STAGING_DISCOVERY_QUANTUM_BYTES`, `UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS` |
| Comparison, application and finalization | `UNITY_STAGING_COMPARISON_MODE`, `UNITY_STAGING_COMPARISON_BATCH_SIZE`, `UNITY_STAGING_APPLICATION_MODE`, `UNITY_STAGING_FINALIZATION_BATCH_SIZE` |
| Enumeration-only receipt grouping | `UNITY_STAGING_ENUMERATION_REPLAY_COUNT`, `UNITY_STAGING_ENUMERATION_REPLAY_BYTES`, `UNITY_STAGING_ENUMERATION_REPLAY_SECONDS`, `UNITY_STAGING_ENUMERATION_REPLAY_EXCLUDED_CATALOGS` |

See [Unity staging settings](../server/app/core/config.py) for limits and defaults.
Legacy discovery is the default. Concurrent catalog discovery is opt-in for
staged runs via `UNITY_STAGING_CONCURRENT_CATALOGS`. Tune against equivalent inventories and lifecycle states, record
the starting configuration and change one limit at a time. Compare coverage and
terminal content along with duration and resource use. Apply configuration
changes to new runs and preserve pinned settings for recoverable runs.

## Install Unity Catalog locally with its UI

[Documentation index](README.md) · [Marketplace installation](installation.md)

This setup uses:

| Service                | URL                                           |
| ---------------------- | --------------------------------------------- |
| Marketplace (existing) | <http://localhost:8080>                       |
| Unity Catalog API      | <http://localhost:8081/api/2.1/unity-catalog> |
| Unity Catalog UI       | <http://localhost:3000>                       |

Prerequisites: Docker with Compose v2 or later, Git, and curl.

If Marketplace already runs on another port, keep its existing configuration. These examples reserve host port `8080` for Marketplace.

In Marketplace's Unity Catalog wizard, step 2 (**Unity Catalog (REST) connection**)
groups request starts per second, view-definition collection, lineage import and
automatic scans in **Advanced options (optional)**. This panel is collapsed by
default; click its heading to show or hide all options without clearing values.
Protocol (HTTPS or HTTP for local development) is directly available between
Authentication and Bearer token, outside the optional panel.
An empty request rate inherits
the operator default. Disabling automatic scans retains the polling interval;
scheduled runs still require the scheduler. Stored bearer credentials are reused
when the token is left blank. These settings do not change discovery or scanner
behavior, and other connector wizards retain their existing layout.

### 1. Download the server environment

```bash
mkdir -p ~/unity-catalog-demo
cd ~/unity-catalog-demo

curl -fsSL https://docs.unitycatalog.io/env/unitycatalog.tar.gz | tar -xz

cd uc-docs-env/unitycatalog
```

### 2. Change the server's host port

Edit `modules/unity-catalog/compose.yaml` and change:

```yaml
ports:
  - "8080:8080"
```

To:

```yaml
ports:
  - "8081:8080"
```

Keep `expose` and the healthcheck on port `8080`. Only the host port changes, leaving Marketplace on `8080`.

These environment files are generated; downloading or regenerating them may overwrite this change.

### 3. Start Unity Catalog

```bash
docker compose up -d --wait
docker compose ps -a
```

The `unitycatalog-mounts` helper exiting with code `0` is expected.

Verify the API:

```bash
curl -i http://localhost:8081/api/2.1/unity-catalog/catalogs
```

Wait for startup if the connection initially resets.

The base path `/api/2.1/unity-catalog` returns 404 by itself. Use an endpoint such as `/catalogs`.

### 4. Download the matching UI source

Download the source archive that matches the version of the Unity Catalog
server image in `modules/unity-catalog/compose.yaml`. For the example server
0.7.0, use the v0.7.0 source archive. Extract it as
`~/unity-catalog-demo/unitycatalog-source` so its `ui/Dockerfile` is available
to Compose. [Unity Catalog 0.7.0 release](https://github.com/unitycatalog/unitycatalog/releases/tag/v0.7.0)

### 5. Add the UI service

```bash
cd ~/unity-catalog-demo/uc-docs-env/unitycatalog

cat > compose.override.yaml <<'EOF'
services:
  unitycatalog-ui:
    build:
      context: ../../unitycatalog-source/ui
      args:
        PROXY_HOST: unitycatalog
    ports:
      - "3000:3000"
    environment:
      HOST: "0.0.0.0"
      BROWSER: "none"
    depends_on:
      unitycatalog:
        condition: service_healthy
    restart: unless-stopped
EOF
```

If `compose.override.yaml` already exists, merge this service into it rather than replacing other local services.

The UI connects internally to `http://unitycatalog:8080`. The host API remains available on `8081`. The matching UI [Dockerfile](https://github.com/unitycatalog/unitycatalog/blob/v0.7.0/ui/Dockerfile) configures that proxy through the `PROXY_HOST` build argument.

To use another UI host port, change `"3000:3000"` to, for example, `"3001:3000"`.

### 6. Build and start the UI

```bash
docker compose up -d --build unitycatalog-ui
docker compose logs -f --tail=100 unitycatalog-ui
```

After compilation finishes, open:

<http://localhost:3000>

Press Ctrl+C to stop following logs; the container keeps running.

Browse the initial sample data under **unity → default → tables**.

### 7. Verify catalogs, schemas, and tables

```bash
curl 'http://localhost:8081/api/2.1/unity-catalog/catalogs'

curl 'http://localhost:8081/api/2.1/unity-catalog/schemas?catalog_name=unity'

curl 'http://localhost:8081/api/2.1/unity-catalog/tables?catalog_name=unity&schema_name=default'
```

### Troubleshooting

The UI can load even when the server is stopped. Check both services:

```bash
cd ~/unity-catalog-demo/uc-docs-env/unitycatalog

docker compose ps -a
docker compose logs --tail=100 unitycatalog
docker compose logs --tail=100 unitycatalog-ui
```

To start the existing server container:

```bash
docker compose start unitycatalog
```

If it exits again, inspect the failure:

```bash
docker inspect unitycatalog \
  --format 'Exit={{.State.ExitCode}} Error={{.State.Error}} Path={{.Path}} Args={{json .Args}}'
```

### Data persistence

The supplied configuration mounts `/tmp/uc-docs` for data files, but does not explicitly mount the server's metadata database.

Before recreating or removing the server container, back up its metadata and configure persistent database storage. Avoid `docker compose down` until this is addressed.

### Scan volumes and files

In Unity Catalog setup, open **Advanced options (optional)** and select
**Scan volumes and files**. The scan imports metadata and records `Contains`
relationships between schemas, volumes, directories and files, including empty
directories. It reads file names and metadata only.

For a local, anonymous HTTP connection on loopback, register volumes with
`file://` locations beneath `server/var/unity-volumes/` on the Marketplace
server. Create that directory and share it with the OSS Unity Catalog server
when each runs in a separate container. Databricks connections use the workspace
Files API with the configured credentials.

Apply the Marketplace Alembic migrations, then run a Source System scan with a
published Include rule for the catalog that contains the volumes.


#### Reconciliation against the local fixture

For a direct, authorization-disabled OSS fixture, set
`UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT=8081` in the Marketplace worker
environment. Apply it only to the actual fixture port. The worker accepts this
inventory attestation only for anonymous HTTP on `localhost` or `127.0.0.1`.
A lost or failed listing and explicit browse-only or incomplete metadata still
prevent absence reconciliation for the affected population.

Leave the setting unset for a proxy or a permissions-filtered provider. Such a
source can import observed metadata. Unseen Assets are preserved when the
provider cannot establish authoritative coverage.
