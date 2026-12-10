# Seed Unity Catalog demo tags

The seed targets the ten existing `*_portfolio01` demo catalogs listed in the script. It uses the Databricks workspace REST API and creates ordinary, direct tag assignments. It checks governed tag definitions and relevant ABAC policy references before proposing assignments. It identifies OKF volumes by listing directory names and bundle markers through the Files API.

Set `DATABRICKS_HOST` to the HTTPS workspace origin and supply `DATABRICKS_TOKEN` through your existing environment or secret manager. Run from the repository root using the server Python environment.

```bash
seed_dir=test-results/unity-tag-seed
mkdir -p "$seed_dir"
server/.venv/bin/python test_unity_catalog/seed_databricks_tags.py dry-run \
  --manifest "$seed_dir/manifest.json" --report "$seed_dir/dry-run.json"
server/.venv/bin/python test_unity_catalog/seed_databricks_tags.py apply \
  --manifest "$seed_dir/manifest.json" --report "$seed_dir/apply.json"
server/.venv/bin/python test_unity_catalog/seed_databricks_tags.py verify-only \
  --manifest "$seed_dir/manifest.json" --report "$seed_dir/verify-only.json"
```

Review the dry run for planned assignments, conflicts, skipped governed keys and API errors. Use the same selection arguments for dry run and apply. Repeat `--catalog` or `--schema` to narrow discovery. Use `--seed` and `--catalog-count`, `--schema-count`, `--table-count`, `--view-count`, `--column-count`, or `--volume-count` to adjust the selection. Counts are upper bounds. Ancestors are selected separately from children. Preserve the manifest between runs and run one writer per manifest. Pass a new report path for each rerun if you want to retain prior evidence. An existing equal assignment is unchanged, and an existing different value is reported as a conflict. An ambiguous write is reported as an error and never added to cleanup ownership.

## Controlled changes for incremental scanning

Choose a single seeded demo table from the manifest. In Databricks CLI with workspace authentication configured, set `entity` to its fully qualified name. Confirm that `odm_scan_fixture` is absent on that table and is neither governed nor referenced by workspace policies before use. Run the Marketplace scan between operations to observe each change.

```bash
databricks entity-tag-assignments list tables "$entity"
databricks entity-tag-assignments create tables "$entity" odm_scan_fixture --tag-value initial
databricks entity-tag-assignments update tables "$entity" odm_scan_fixture tag_value --tag-value updated
databricks entity-tag-assignments delete tables "$entity" odm_scan_fixture
```

Deleting the temporary key restores the initial state. For a test that deliberately removes a manifest assignment, record its original value, delete just that key, and run `apply` with the original scope and seed. The script recreates the missing assignment and refreshes its cleanup receipt. A deliberately edited value is preserved as a conflict on rerun. Use the CLI update command with the original value to restore it. An edited receipt remains ineligible for automatic cleanup even after its original value is restored. [Databricks CLI tag commands](https://docs.databricks.com/aws/en/dev-tools/cli/reference/entity-tag-assignments-commands)

## Cleanup

Review and back up the manifest before cleanup. Cleanup deletes each recorded assignment only if the live value, updater and timestamp match its creation receipt. Missing assignments are removed from the manifest. A changed assignment remains in place and is reported for review. Avoid concurrent edits to the same tags during cleanup because Databricks exposes separate read and delete requests. The temporary scanning key above is outside the seed manifest and can be removed with the explicit CLI delete command.

```bash
server/.venv/bin/python test_unity_catalog/seed_databricks_tags.py cleanup \
  --manifest "$seed_dir/manifest.json" --report "$seed_dir/cleanup.json" \
  --confirm-cleanup
```

Tag assignment responses represent direct tags. Databricks documents inheritance from catalog and schema to descendants for ABAC evaluation, with columns excluded from that inheritance. Volume tags describe the whole volume, so an OKF tag does not classify each file within mixed-content volumes. [Databricks tag behavior](https://docs.databricks.com/aws/en/database-objects/tags)
