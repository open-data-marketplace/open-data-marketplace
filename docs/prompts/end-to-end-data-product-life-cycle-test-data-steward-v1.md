# End-to-End Playwright Test: Data Product Lifecycle, Unity Catalog Integration & Recovery

## 1. Objective

Execute a comprehensive end-to-end test of the Marketplace Data Product lifecycle, starting with Unity Catalog ingestion and ending with recovery from a breaking source-system change.

The test must validate that:

1. Unity Catalog metadata is discovered and correctly mapped to the Banking Data Domain.
2. Newly discovered assets can be used to create and publish a Data Product.
3. Publication generates a valid ODPS YAML specification and immutable baseline.
4. Metadata-only changes correctly increment the patch version.
5. Backward-compatible schema additions correctly increment the minor version.
6. Breaking changes in Unity Catalog are detected during rescanning.
7. Breaking changes are reflected in the Data Product's compatibility status.
8. Restoring the original source schema allows the Data Product to recover.
9. All important operations work through the Marketplace user interface.
10. Every test step produces verifiable results and evidence.

**Use Playwright to execute the entire workflow against the running application.**

Do not merely inspect the code or write tests. Actually run the tests, interact with the application, and verify the results.

---

## 2. Environment preparation and permissions

### Applications

The environment consists of:

- Marketplace frontend: Vue 3, TypeScript, Vite.
- Marketplace backend: FastAPI, SQLAlchemy, PostgreSQL.
- Local Unity Catalog server and UI.
- Playwright for browser automation.

### Permission to start and restart services

You are explicitly authorized to start or restart the following services when required:

**Unity Catalog**

- Locate the existing Unity Catalog installation.
- Inspect its directory for the available startup/restart script and Docker Compose configuration.
- Use the existing scripts or Compose configuration to start or restart the server.
- The expected API endpoint is `http://localhost:8081`.
- The Unity Catalog UI is expected at `http://localhost:3000`.
- Verify that both services are operational before proceeding.
- Do not recreate Unity Catalog or reset its persistent data.

**Marketplace frontend and backend**

- Check whether the Marketplace frontend and backend are running.
- Start or restart either service if necessary.
- Use the project's existing startup scripts and documented commands.
- The Marketplace application is expected at `http://localhost:8080`.
- Inspect configuration before assuming which process serves the frontend or backend.
- Verify that API endpoints and the frontend are functioning.
- Do not reset or recreate the Marketplace database.

Restarting services is allowed throughout testing if required to recover from infrastructure problems.

### General rules

- First inspect the repository, README files, existing Playwright tests, and relevant application code.
- Reuse existing test utilities and authentication helpers.
- Determine the actual application workflows and validation rules.
- Follow the existing UI whenever possible.
- Use direct API calls only for setup, independent verification, or external Unity Catalog modifications that cannot be performed through the UI.
- Do not bypass Marketplace authorization or publication validation.
- Do not change production code simply to make a failing test pass.
- Do not delete existing user data.
- Use a uniquely named test Data Product to avoid collisions.
- Prefer dedicated test catalogs and assets.
- Record any necessary deviations from the expected workflow.

### Prerequisites

Before testing, verify:

- Marketplace database connectivity.
- Unity Catalog connectivity.
- Playwright availability.
- Authentication credentials for a user with the necessary roles.
- At least one Banking Data Domain.
- Sufficient permissions to register Source Systems, manage mapping rules, and publish Data Products.
- The existence of suitable `banking_*` catalogs or schemas in Unity Catalog.

For the direct, authorization-disabled OSS Unity Catalog fixture on loopback,
set `UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT` to the actual fixture port in
the isolated Marketplace worker environment. Follow the
[local fixture inventory guidance](../unity-catalog.md#reconciliation-against-the-local-fixture)
so that publication can use complete column discovery from that source.

The intended mapping pattern is `banking_*`. Inspect the actual catalog names and mapping-rule semantics before configuring the rule. Do not silently use the misspelled `bainking_*` pattern unless that is genuinely the name of the test data.

If prerequisites are missing, attempt safe setup using existing project mechanisms and report unresolved blockers.

---

## 3. Test execution rules

### Playwright requirements

Use Playwright for all Marketplace UI interactions.

- Use accessible roles, labels, and stable locators.
- Avoid arbitrary timeouts and fixed delays.
- Wait for visible UI state changes and scan completion.
- Verify both frontend state and persisted backend state.
- Capture screenshots after important operations.
- Enable tracing on failures.
- Record browser console errors.
- Capture relevant network failures and HTTP errors.
- Preserve the test artifacts.

Use test fixtures where appropriate and make tests reproducible.

### Important validation principle

**Never accept a successful UI notification as proof that an operation succeeded.**

For every significant action, validate:

1. What the UI displays.
2. What the backend persisted.
3. What the generated ODPS YAML contains.
4. What the publication baseline contains.
5. Whether the result matches the expected business rules.

Where backend verification is available, use it to corroborate the UI rather than replace the UI test.

---

# 4. Detailed test scenarios

## Scenario 1 — Sign in to Marketplace

### Steps

1. Open Marketplace using Playwright.
2. Navigate to the sign-in page.
3. Authenticate using a valid test account.
4. Wait until authentication completes.
5. Verify the landing page loads.
6. Confirm the logged-in user has access to Source Systems and Data Products.

### Acceptance criteria

- [ ] Authentication succeeds.
- [ ] The authenticated user is correctly identified.
- [ ] Marketplace loads without critical errors.
- [ ] Source Systems navigation is accessible.
- [ ] Data Products navigation is accessible.
- [ ] The user has sufficient permissions for the complete workflow.

**Expected result:** Authenticated session ready for testing.

**Evidence:** Screenshot of the Marketplace after signing in.

---

## Scenario 2 — Register local Unity Catalog

### Steps

1. Open Source Systems.
2. Locate the option to add a Source System.
3. Register the local Unity Catalog connection using the existing connector.
4. Configure its connection details.
5. Save the Source System.
6. Test connectivity.
7. Verify that the connection is persisted.

If an equivalent local Unity Catalog connection already exists, determine whether it can safely be reused rather than creating a duplicate.

### Acceptance criteria

- [ ] Unity Catalog can be registered or an existing suitable connection reused.
- [ ] Connectivity verification succeeds.
- [ ] The Source System appears in the overview.
- [ ] Connection details persist.
- [ ] No connection-related errors occur.

**Expected result:** Unity Catalog is registered and ready for scanning.

**Evidence:** Source System overview and connection details.

---

## Scenario 3 — Configure Banking Data Domain mapping

### Steps

1. Open the Source System mapping-rule configuration.
2. Add a mapping rule for `banking_*`.
3. Map matching catalogs or schemas to the Banking Data Domain.
4. Verify the exact matching semantics, including case sensitivity and whether the pattern is evaluated against catalogs, schemas, or qualified names.
5. Save the rule.
6. Verify that the rule appears in the configuration.

### Acceptance criteria

- [ ] The mapping rule is created successfully.
- [ ] The rule matches the intended Unity Catalog namespaces.
- [ ] Matching assets are assigned to Bank.
- [ ] Nonmatching assets are not incorrectly mapped.
- [ ] The mapping rule persists after reloading.

**Expected result:** Correct domain mapping configuration.

**Evidence:** Screenshot of the mapping rule and its settings.

---

## Scenario 4 — Scan Unity Catalog and validate asset counts

### Steps

1. Query Unity Catalog directly to establish a baseline inventory.
2. Count matching catalogs, schemas, tables, and views as applicable.
3. Record qualified names and stable identifiers.
4. Record the existing Marketplace asset inventory.
5. Initiate a Source System scan through Marketplace.
6. Wait for the scan to reach a terminal state.
7. Inspect scan results and errors.
8. Open the Data Assets overview.
9. Filter assets by Source System and Banking Data Domain.
10. Compare discovered assets against the Unity Catalog source inventory.

### Acceptance criteria

- [ ] Scan completes successfully.
- [ ] Expected schemas are discovered.
- [ ] Expected tables are discovered.
- [ ] Expected views are discovered where supported.
- [ ] Qualified names match Unity Catalog.
- [ ] Matching assets belong to Bank.
- [ ] No unexpected duplicate assets are created.
- [ ] Counts are consistent with the source inventory.

### Count reconciliation

Record:

| Asset type | Unity Catalog source | Marketplace before | Newly created | Marketplace after | Result |
|---|---|---|---|---|---|
| Catalogs | | | | | |
| Schemas | | | | | |
| Tables | | | | | |
| Views | | | | | |

Distinguish source totals from newly inserted Marketplace records. Existing assets may be updated or reused instead of inserted.

Validate asset identity and membership, not only numerical counts.

**Expected result:** All eligible Unity Catalog assets are represented correctly in Marketplace.

**Evidence:** Scan results, asset overview, counts, and comparison output.

---

## Scenario 5 — Create and publish Data Product v1.0.0

### Steps

1. Navigate to Data Products.
2. Create a new Data Product with a unique test name.
3. Assign it to the Banking Data Domain.
4. Complete mandatory metadata.
5. Assign a valid Data Product Owner.
6. Select at least two newly scanned tables, preferably from the same schema.
7. Save the Data Product in Build while the nominated owner reviews the ownership task.
8. Verify the selected assets and metadata. Confirm the scan completed column discovery and recorded table-to-column relationships for those assets.
9. Have the nominated owner acknowledge ownership in **My tasks** and confirm the acknowledgement persisted.
10. Reopen the Data Product editor, select **Published** in the status field, and save.
11. Verify that the publication request succeeds and returns status `published` with current version `1.0.0`.
12. Reload the Data Product. Verify the visible v1.0.0 badge, persisted Published status and exactly one release in history.
13. Inspect the generated ODPS YAML.
14. Inspect the stored publication baseline.

### Acceptance criteria

- [ ] Data Product creation succeeds.
- [ ] Selected scanned assets are linked correctly.
- [ ] Ownership acknowledgement is required and recorded.
- [ ] The publication request succeeds after the required validation.
- [ ] The reloaded Data Product has status `published` and current published version `1.0.0`.
- [ ] Release history contains exactly one release and it belongs to this Data Product at version `1.0.0`.
- [ ] ODPS YAML is generated and valid.
- [ ] ODPS YAML contains correct asset references.
- [ ] Schema definitions match the actual scanned tables, including columns and data types where represented by the ODPS contract.
- [ ] Publication baseline is created.
- [ ] Baseline accurately represents the published schema.
- [ ] No unexpected validation errors occur.

### ODPS verification

Inspect the actual ODPS specification used by the project.

Verify all applicable fields, including:

- Product identity and version.
- Product description.
- Data Domain.
- Ownership information.
- Asset qualified names.
- Tables and schemas.
- Column names.
- Column data types.
- Required structural metadata.

Compare this information against Unity Catalog and the Marketplace asset inventory.

### Baseline verification

Confirm that the stored baseline represents the published schema and can be used for future compatibility validation.

Record baseline identity, timestamp, version, and a content hash where available.

**Expected result:** Published Data Product `1.0.0` with valid ODPS YAML and baseline.

Treat an HTTP 422, a product still in Build, or an empty release history as a
failed Scenario 5. Capture the validation response and the saved status. A
completed ownership task is an intermediate milestone. Scenarios 6 through 9
require the successfully published baseline.

**Evidence:** Product details, asset selection, ownership acknowledgement, published version, YAML, and baseline.

---

## Scenario 6 — Metadata-only update: v1.0.1

### Steps

1. Open the published Data Product.
2. Start the supported edit/revision workflow.
3. Modify only the description.
4. Save or publish the revision according to the existing workflow.
5. Reload the Data Product.
6. Inspect its displayed version.
7. Inspect the new ODPS YAML.
8. Inspect the publication baseline.
9. Compare the result with version `1.0.0`.

### Acceptance criteria

- [ ] Description is updated.
- [ ] Version becomes `1.0.1`.
- [ ] Data Product remains Published.
- [ ] No table or column definition changes.
- [ ] ODPS YAML reflects the updated description and version.
- [ ] Asset references remain unchanged.
- [ ] Schema compatibility remains valid.
- [ ] Previous version evidence remains accessible.
- [ ] The published schema baseline remains logically equivalent to the previous baseline.

The implementation may store a new version-specific baseline record or reuse an equivalent immutable schema snapshot. Determine the intended design and verify that no published baseline is rewritten incorrectly.

**Expected result:** Metadata-only change produces patch version `1.0.1`.

**Evidence:** Updated description, version, YAML comparison, and baseline comparison.

---

## Scenario 7 — Backward-compatible schema addition: v1.1.0

### Steps

1. Open the Data Product.
2. Start another revision.
3. Select an additional table from the recently scanned Unity Catalog assets.
4. Preserve all existing linked tables.
5. Save or publish the revision.
6. Reload the Data Product.
7. Inspect its version.
8. Inspect the ODPS YAML.
9. Inspect the publication baseline.
10. Compare versions `1.0.1` and `1.1.0`.

### Acceptance criteria

- [ ] Newly selected table is added.
- [ ] Existing tables remain linked.
- [ ] Version becomes `1.1.0`.
- [ ] Patch component resets to zero.
- [ ] Product remains Published.
- [ ] ODPS YAML includes the new table.
- [ ] ODPS YAML preserves the existing table definitions.
- [ ] New table schema matches Unity Catalog.
- [ ] Publication baseline reflects the new published schema.
- [ ] Previous version baselines remain immutable.
- [ ] No incompatible changes are introduced.

### Compatibility verification

Compare the published versions:

- `1.0.0` — initial schema.
- `1.0.1` — metadata-only changes.
- `1.1.0` — additional table.

Confirm that changes are classified according to the established versioning rules.

**Expected result:** Compatible asset addition produces minor version `1.1.0`.

**Evidence:** Asset comparison, version history, YAML diff, and baseline diff.

---

## Scenario 8 — Introduce a breaking change in Unity Catalog

### Objective

Simulate a source-system change that invalidates the published Data Product contract.

### Steps

1. Identify one table referenced by the published Data Product.
2. Record its original fully qualified name, schema, columns, and provider identifier.
3. Confirm that the table appears in the `1.1.0` published baseline.
4. Use the local Unity Catalog API or UI to rename the table.
5. Keep the renamed table within the same relevant catalog/schema, if supported.
6. Confirm directly in Unity Catalog that:
   - The original table name is no longer available.
   - The renamed table exists.
   - Its schema is preserved.
7. Return to Marketplace.
8. Open Source Systems.
9. Trigger a rescan.
10. Wait until scanning completes.
11. Inspect the asset inventory.
12. Open the Data Product.
13. Inspect compatibility status and findings.
14. Inspect the ODPS YAML and published baseline.

### Acceptance criteria

- [ ] Unity Catalog table rename succeeds.
- [ ] Original source table name disappears.
- [ ] Renamed table exists in Unity Catalog.
- [ ] Marketplace rescan completes.
- [ ] Renamed table is discovered.
- [ ] Previously scanned asset is reconciled according to the connector's identity rules.
- [ ] The published Data Product detects the incompatible change.
- [ ] Data Product compatibility status becomes Broken.
- [ ] A meaningful compatibility finding explains the affected table.
- [ ] Published version remains `1.1.0`.
- [ ] Published ODPS YAML is not silently rewritten.
- [ ] Published baseline is not modified.
- [ ] No automatic major version is created.

### Critical validation

Distinguish between:

- The Data Product's publication lifecycle state.
- Its source/schema compatibility state.

If the application models these separately, verify that the Data Product remains published while its compatibility becomes Broken.

The broken state must reflect actual evidence of contract incompatibility, not merely a failed scan or temporary connection issue.

**Expected result:** Renaming a referenced table makes the published Data Product incompatible.

**Evidence:** Unity Catalog before/after, scan execution, renamed asset, compatibility finding, status, YAML, and baseline.

---

## Scenario 9 — Restore the original Unity Catalog table

### Steps

1. Return to Unity Catalog.
2. Rename the modified table back to its exact original name.
3. Verify that the original qualified name is restored.
4. Verify that the original column definitions and types remain unchanged.
5. Return to Marketplace.
6. Open Source Systems.
7. Trigger another scan.
8. Wait for scan completion.
9. Inspect the Data Assets overview.
10. Verify the restored table.
11. Open the Data Product.
12. Inspect compatibility status.
13. Inspect the ODPS YAML.
14. Inspect the published baseline.
15. Verify publication history.

### Acceptance criteria

- [ ] Original table name is restored.
- [ ] Restored table schema matches the original.
- [ ] Marketplace scan completes successfully.
- [ ] Restored asset is correctly reconciled.
- [ ] No incorrect duplicate assets remain active.
- [ ] Original asset references resolve correctly.
- [ ] Breaking compatibility finding is resolved.
- [ ] Data Product automatically returns to a healthy/compatible state.
- [ ] Published lifecycle state remains Published.
- [ ] Published version remains `1.1.0`.
- [ ] ODPS YAML remains consistent with the published contract.
- [ ] Publication baseline remains unchanged.
- [ ] No unnecessary revision or republication is required.

If compatibility recovery depends on a documented asynchronous validation job, wait for that job to finish. Do not manually change the Data Product status to force a pass.

**Expected result:** Restoring the source schema automatically restores compatibility without changing the published Data Product version.

**Evidence:** Restored Unity Catalog table, scan result, asset inventory, recovered product status, YAML, and baseline.

---

# 5. Cross-scenario acceptance criteria

In addition to individual scenarios, verify these overarching requirements.

## Data integrity

- No duplicate assets are introduced during rescanning.
- Asset identity and qualified names remain consistent.
- Domain mappings are correctly applied.
- No unrelated Data Products are modified.
- Existing historical publication records remain intact.

## Publication integrity

- Published releases are immutable.
- ODPS YAML correctly represents the corresponding release.
- Publication baselines represent the correct schema.
- Historical versions remain available.
- Source scanning never silently changes published contracts.

## Versioning integrity

| Operation | Expected version | Expected compatibility |
|---|---|---|
| Initial publication | 1.0.0 | Healthy |
| Description update | 1.0.1 | Healthy |
| Add a table | 1.1.0 | Healthy |
| Rename published source table | 1.1.0 | Broken |
| Restore original table | 1.1.0 | Healthy |

Version changes must follow the project's established semantic versioning and publication rules.

## Recovery integrity

- Breaking changes are detected after source synchronization.
- The application explains the cause.
- Restoration is detected through normal scanning.
- Compatibility recovers without manual database edits.
- Recovery does not generate a new publication version.

## User experience

- Operations are accessible through the intended UI.
- Status and progress indicators are accurate.
- Scan completion is clearly communicated.
- Publication errors are understandable.
- Compatibility findings identify affected assets.
- No critical browser console errors occur.

---

# 6. Test evidence and artifacts

Create a dedicated test-results directory with a unique run identifier.

Suggested structure:

```text
test-results/
  data-product-e2e/
    <run-id>/
      report.md
      findings.md
      results.json
      screenshots/
      yaml/
      baselines/
      comparisons/
      logs/
      traces/
```

### Required screenshots

Capture evidence for at least:

1. Successful sign-in.
2. Unity Catalog Source System registration.
3. Domain mapping rule.
4. Initial source scan.
5. Discovered assets and counts.
6. Data Product creation.
7. Ownership acknowledgement.
8. Initial publication `1.0.0`.
9. Initial ODPS YAML.
10. Description revision `1.0.1`.
11. Addition of table `1.1.0`.
12. Unity Catalog rename.
13. Rescan after the breaking change.
14. Broken Data Product status.
15. Restored Unity Catalog table.
16. Recovery scan.
17. Recovered Data Product status.

Use descriptive filenames with scenario numbers.

### YAML and baseline evidence

Preserve the relevant generated specifications and baseline snapshots for:

- Version `1.0.0`.
- Version `1.0.1`.
- Version `1.1.0`.
- Broken compatibility state.
- Recovered compatibility state.

Create readable comparisons demonstrating:

- Description-only change.
- Added table.
- Source-table rename.
- Recovery to the original published schema.

Record the source and method of each evidence item. Redact credentials, tokens, and other secrets.

---

# 7. Findings and defect reporting

Maintain `findings.md` throughout execution.

For every finding, record:

- Finding ID.
- Scenario.
- Severity: P0, P1, P2, or P3.
- Expected behavior.
- Actual behavior.
- Reproduction steps.
- Relevant screenshots.
- Log or trace references.
- Suspected cause, clearly identified as a hypothesis if unconfirmed.
- Recommended resolution.

### Severity definitions

- **P0 — Critical:** Data corruption, unauthorized publication, or loss of published contract integrity.
- **P1 — High:** Core publication, versioning, scanning, compatibility detection, or recovery fails.
- **P2 — Medium:** Incorrect validation feedback, incomplete metadata, inconsistent state, or recoverable workflow problems.
- **P3 — Low:** Minor UI issues or noncritical inconsistencies.

Do not fix application defects during this test unless separately authorized. Document them with reproducible evidence.

---

# 8. Final test report

Create `report.md` containing the following sections.

## A. Executive summary

State:

- Overall result: PASS / FAIL / BLOCKED.
- Number of scenarios executed.
- Number passed.
- Number failed.
- Number blocked.
- Critical findings.
- Whether the entire Data Product lifecycle works as expected.

## B. Scenario results

Use the following table:

| # | Scenario | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|
| 1 | Sign in | Authenticated | | | |
| 2 | Add Unity Catalog | Connected | | | |
| 3 | Domain mapping | Bank mapping correct | | | |
| 4 | Scan assets | Counts and identities match | | | |
| 5 | Initial publication | Published v1.0.0 | | | |
| 6 | Description update | Published v1.0.1 | | | |
| 7 | Add table | Published v1.1.0 | | | |
| 8 | Rename source table | Broken compatibility | | | |
| 9 | Restore source table | Healthy compatibility | | | |

Use only these status values:

- PASS
- FAIL
- BLOCKED
- NOT RUN

Do not mark unexecuted or partially verified scenarios as PASS.

## C. Asset reconciliation

Present exact Unity Catalog versus Marketplace counts and explain discrepancies.

## D. Publication version history

Document the versions, operations, publication status, and associated YAML/baseline evidence.

## E. Compatibility validation

Explain:

1. Which source table was renamed.
2. Which incompatibility was detected.
3. Why the change is breaking.
4. Which compatibility finding was generated.
5. How the original table was restored.
6. Whether the Data Product recovered automatically.

## F. Findings

Include all issues, grouped by severity.

## G. Evidence index

List clickable relative paths to screenshots, logs, traces, ODPS YAML files, and baseline comparisons.

## H. Final recommendation

Conclude whether the observed implementation is ready for production from the perspective of this tested workflow.

Clearly distinguish passing this end-to-end workflow from broader production readiness.

---

# 9. Execution expectations

1. **Execute the complete workflow.** Do not stop after test creation.
2. Inspect the existing implementation before making assumptions.
3. Start or restart Unity Catalog and Marketplace services where necessary.
4. Use the actual Marketplace user interface for the business workflows.
5. Validate source metadata against Unity Catalog.
6. Verify published ODPS YAML structurally and semantically.
7. Verify publication baselines and immutability.
8. Verify exact version transitions.
9. Confirm breaking-change detection.
10. Confirm automatic compatibility recovery.
11. Keep test actions isolated from unrelated data.
12. Preserve relevant test assets and evidence for investigation.
13. Restore the renamed Unity Catalog table even if an earlier assertion fails, where safely possible.
14. Continue independent scenarios after nonblocking failures.
15. Never hide failing assertions or modify expected outcomes to make tests pass.
16. Record any infrastructure restarts and their reasons.
17. Record any manual intervention necessary to complete the workflow.
18. Provide a final PASS/FAIL/BLOCKED outcome for every scenario.

### Completion criteria

The test is considered fully successful only when:

- All nine scenarios pass.
- All expected versions are correct.
- Unity Catalog and Marketplace inventories reconcile.
- ODPS YAML and baselines are validated.
- A real breaking source change causes the expected incompatibility.
- Restoring the source change automatically resolves the incompatibility.
- Published contract history remains intact.
- All required evidence and the final report are available.

**A successful Playwright execution alone is insufficient. Functional acceptance criteria must also pass.**

---

# 10. Final instructions

Start by inspecting the repository and the running services.

Then:

1. Prepare and validate the environment.
2. Implement or extend the Playwright test suite.
3. Execute all nine scenarios in sequence.
4. Capture screenshots and supporting evidence.
5. Analyze all observed failures.
6. Generate the final Markdown report.
7. Present a concise summary with overall status, scenario results, findings, and evidence locations.

Do not ask for confirmation to restart the local Unity Catalog, Marketplace frontend, or backend. This permission is explicitly granted.

Do not perform destructive database resets, delete unrelated assets, or overwrite historical published versions.

**The objective is to establish demonstrable evidence that the complete Data Product publication, versioning, breaking-change detection, and recovery lifecycle works correctly from end to end.**
