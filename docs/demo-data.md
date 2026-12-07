# Demo catalogue

Use the full demo to explore Catalogue discovery, publication, quality history,
Data Issues and approvals. The data is synthetic. Use a disposable local
development database such as `marketplace_demo`, separate from your usual
catalogue and the databases used for integration tests.

## Load and verify the demo

1. Create a database owned by the local Marketplace role. Set its name in
   `server/.env`, check any shell overrides and apply the migrations.
   [Local database setup](installation.md#postgresql) · [Migrations](installation.md#database-migrations-and-demo-data)
2. Run the seed interactively from `server/`.

   ```bash
   uv run --no-sync python -m scripts.seed_demo --confirm
   ```

3. Save the initial `john.doe` administrator password when it is printed. The
   seed displays it once, after account creation. Keep the output containing
   the password out of persistent logs. Reruns preserve the existing password.
4. Wait for `Complete demo seed finished successfully.` before signing in.
   Look for Data Domains, Business Glossaries, Use Cases and Data Products.
   A successful migration or scan alone does not establish demo completion.

The runner uses the effective application database settings and refuses
production mode. It needs a valid and stable encryption key, a PostgreSQL role
with a nonblank password, and local discovery access to the configured
database. No API process or separate scan worker is needed for this command.
The Unity examples are synthetic. A live external Unity server is optional for
connector experiments. [Local Unity environment](unity-catalog.md#install-unity-catalog-locally-with-its-ui)

## Phase reference

The current runner has 22 top-level phases. It prints a UTC timestamp,
the phase name and the elapsed duration. The [runner](../server/scripts/seed_demo.py)
defines the order. The table helps identify what a phase does.

| Phase | Script | What it adds or verifies |
| --- | --- | --- |
| 1 | `seed_reference_data` | Bootstrap account, configured PostgreSQL discovery, base catalogue, Tags, CDEs and business discussions. Defers ODCS contracts. |
| 2 | `seed_unity_catalog_demo` | Synthetic metadata and Asset Tags in the Customer Data Domain. |
| 3 | `seed_unity_catalog_demo_lineage` | Sample Unity lineage. |
| 4 | `seed_application_domains_and_daps` | [Application Domains and the shared Unity Catalog Source System](demo-application-domain-seeds.md). |
| 5 | `seed_dap_technical_assets` | Unity Catalog Asset inventory and delegated exclusions. |
| 6 | `seed_domain_data_products` | [Domain Products and their outputs](demo-domain-data-product-seeds.md). |
| 7 | `seed_domain_data_product_terms` | [Relationships between Products and Terms](demo-domain-data-product-term-seeds.md). |
| 8 | `seed_domain_data_quality` | [Domain monitoring and quality evidence](demo-domain-data-quality-seeds.md). |
| 9 | `seed_domain_data_quality_history` | Denser history for the same Domain Assets. |
| 10 | `seed_data_quality` | Quality evidence for Unity and the configured PostgreSQL Source System. |
| 11 | `seed_comments` | [Technical Asset discussions](demo-comment-seeds.md). |
| 12 | `seed_classifications` | [Confidentiality examples](demo-classification-seeds.md) for the completed catalogue. |
| 13 | `seed_data_issues --dry-run` | Checks the [Data Issue scenario](demo-data-issue-seeds.md) prerequisites. |
| 14 | `seed_data_issues` | Writes the synthetic Issues. |
| 15 | `seed_data_use_contract_odcs` | [ODCS contracts and approval history](demo-data-use-contract-odcs-seeds.md). |
| 16 | `seed_audit_explorer` | [Synthetic events](audit-explorer.md#demo-catalogue-events) linked to catalogue records. |
| 17 | `seed_business_layer` | [Business Objects, Attributes and Collections](demo-business-layer-seeds.md). |
| 18 | `seed_logical_data_models` | [Logical model portfolio and mappings](demo-logical-data-model-seeds.md). |
| 19 | `seed_business_rules` | [Business Rule examples](business-rules.md). |
| 20 | `seed_amlr` | [Synthetic AMLR demonstration](demo-amlr-seeds.md). |
| 21 | `seed_demo_user_activity` | Demo login dates and account states. |
| 22 | `seed_vertical_linkage` | Checks [Business, Logical and physical coverage](demo-vertical-linkage-seeds.md). |

Phase 15 adds the base set of Data Use Contracts plus one Approved, one
Proposed and one Rejected contract per country in the demo portfolio. See the
[fresh-catalogue regression](../server/tests/scripts/test_seed_bootstrap_mysql.py)
for the expected distribution. The runner stops on the first failure.
Previously completed phases retain their data.

## Recover or rerun

- Check the effective database and stable encryption key first. If you have
  already registered this database under another Source System code, supply
  `--source-system-code CODE`. The code identifies the configured source.
- For a failed discovery, inspect scan history and resolve the connection or
  permissions problem. Let an active scan finish before retrying. The reference
  seed can use its own worker, or wait for an existing worker that claims the
  job first.
- Resolve the first failed phase and rerun the same command. Existing accounts
  and immutable publication evidence are preserved. Scan and quality execution
  history may advance.
- Run a standalone seed only for its documented prerequisites and purpose.
  Use the relevant phase guide for standalone options. Keep alternate test
  fixtures and the International-only demo fixture in separate databases.

The runner's order and argument contracts are tested by
[seed runner tests](../server/tests/scripts/test_seed_demo.py). The
[seeded-catalogue test guide](../server/README.md#gated-migration-and-seeded-catalogue-tests)
describes the fresh-database integration test and its opt-in configuration.
