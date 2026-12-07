# Check PostgreSQL migration readiness and query performance

Check migration readiness on a representative isolated PostgreSQL installation.
The first release establishes a fresh-install baseline. Exercise fresh setup
and verify that preflight rejects the older intermediate schema even if its
ledger reports the same revision. Qualify retained catalogues separately with
their original release and a reviewed transition plan. For a supported
upgrade, verify retained records, ownership, contract history and timestamps,
and exercise the deployment's backup and restore procedure.
[PostgreSQL baseline](../server/migrations/README.md)

For slow reads, start with the endpoint, its filters and its data volume.
Inspect representative query plans, including estimated and actual rows,
repeated work and index use. Use controlled transactions and time limits for
plan execution. Compare equivalent workloads and verify authorization and
pagination behavior when changing a query.

See [Development](development.md), [Operations](operations-runbook.md) and
[Architecture](solution-architecture.md) for the supported workflows.
