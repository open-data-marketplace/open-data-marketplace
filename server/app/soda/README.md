# Soda integration

This module owns Soda Data Cloud connection configuration, datasource and catalog
mapping, quality-evidence collection, check reconciliation, mapping removal, and
live provider-evidence reads. Soda observes existing physical Assets; it does not
discover or create those Assets.

- `client.py`, `connector.py`, and `profile.py` implement provider communication
  and connector registration.
- `configuration.py` defines connection options independently of general Source
  System request schemas. `schemas.py` defines mapping and evidence contracts.
- `mapping_service.py` and `catalog_scope.py` resolve eligible saved mappings.
- `scan_service.py`, `reconciliation.py`, and `mapping_removal.py` apply the
  existing collection, retirement, and removal workflows.
- `evidence.py` reads live Soda evidence for an Asset.
- `router.py` owns the handlers mounted under the existing Source System and
  Data Quality URLs by their parent routers.

Source Systems continues to own saved connections, encrypted credentials, queues,
schedules, and execution leases. Data Quality owns Checks, Results, assessments,
and scoring; Data Issues owns recurring issues and verification evidence.

Soda applies Quality changes through `data_quality.provider_writes`: normalized
Check upserts, observation ingestion, assessment refresh, confirmed retirement,
and mapping-evidence removal. Read-only projections can still query Quality
records. The write operations return stable identities rather than mutable ORM
Checks and do not commit the collector's transaction.

Soda retains provider authorization, physical mapping validation, complete live
inventory checks, source locking, and execution fencing. Quality retains Domain
contribution checks, observation retry identities and ordering, governance fields,
assessment changes, and atomic Issue effects. Collectors lock their entire Asset
batch before applying writes, then commit evidence, counters, and progress together.
An ingestion error can roll back the transaction; that batch must be abandoned.

Existing regression coverage remains in `tests/connectors/test_soda_connector.py`,
`tests/source_systems/test_soda_mapping.py`, and
`tests/data_quality/test_soda_evidence_api.py`, with caller coverage in the
Source System, external application, Quality schema, and outbound-security tests.
The provider write contract is also exercised directly against PostgreSQL in
`tests/data_quality/test_provider_writes.py`.
