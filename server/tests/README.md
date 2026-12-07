# Server tests

Tests mirror their owning `app/` package where possible, including subpackages
such as `connectors/unity_catalog/` and `semantic_index/retrieval/`.
Cross-domain tests live with the capability they exercise. Application-wide
startup, API contract, and health tests remain at the root. Tests for `scripts/`
and Alembic migrations live in `scripts/` and `migrations/` respectively.

Shared fixtures, test helpers, and fixture data remain at the root so domain
folders inherit the same isolation and fixture behavior. Legacy `_mysql` names
remain unchanged; application database tests require isolated PostgreSQL.

From `server/`, select folders, files, or individual cases:

```bash
uv run pytest tests/source_systems tests/connectors/unity_catalog
uv run pytest tests/data_products/test_product_detail.py
uv run pytest tests/core/database/test_postgresql_errors.py::test_unique_and_invariant_failures_are_not_transaction_retries
```

Follow the validation scope in `AGENTS.md`; folder selection must also account
for affected callers. Use `uv run pytest` when the full suite is required.
Archived validation reports retain the flat test paths used for their runs.
