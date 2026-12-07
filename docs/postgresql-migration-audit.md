# Plan a Marketplace PostgreSQL deployment

Marketplace uses PostgreSQL 16 or later as its application database. Treat the
application database and external Source System connectors as separate
configuration decisions. Review the supported setup, schema revision and backup
procedures before provisioning or migrating.

- Use [Installation](installation.md) to prepare the database and service account.
- Use [Deployment](deployment.md) and the [Operations runbook](operations-runbook.md)
  to plan migration, supervision and recovery.
- Use [Development](development.md) to check migrations on isolated data.
- Use [PostgreSQL operational checks](postgresql-migration-reaudit.md) to assess
  the migrated installation and investigate read performance.
