# End-to-End Playwright Test: Unstructured Data Product Lifecycle, OKF, Unity Catalog Integration & Recovery

## 1. Objective

Execute a comprehensive end-to-end test of the newly introduced unstructured Data Product lifecycle within Open Data Marketplace, starting with Unity Catalog metadata ingestion and ending with automatic recovery from a breaking source-system change.

This test is the unstructured equivalent of the existing structured Data Product lifecycle end-to-end test.

Instead of Delta tables and columns, use Open Knowledge Format (OKF) knowledge bundles stored within Databricks Unity Catalog volumes.

The test must validate that:

1. Unity Catalog volumes, directories and files are discovered and correctly mapped to the Banking Data Domain.
2. Qualifying OKF knowledge bundles are correctly identified.
3. Only directories or volume roots containing both mandatory marker files are eligible for unstructured Data Product creation.
4. Newly discovered knowledge bundles can be used to create and publish an unstructured Data Product.
5. Publication generates a valid ODPS YAML specification and immutable publication baseline.
6. Metadata-only changes correctly increment the patch version.
7. Backward-compatible additions of knowledge bundles correctly increment the minor version.
8. Breaking changes to published knowledge bundle locations are detected during rescanning.
9. Breaking changes are reflected in the Data Product's compatibility status.
10. Restoring the original knowledge bundle allows the Data Product to recover automatically.
11. All important business operations work through the Marketplace user interface.
12. Every test step produces verifiable results and evidence.

**Use Playwright to execute the entire Marketplace workflow against the running application.**

Do not merely inspect the code or write tests. Actually execute the tests, interact with the application and verify the results.

## 2. Environment preparation and permissions

### Applications

The environment consists of:

- Open Data Marketplace frontend.
- Open Data Marketplace backend.
- PostgreSQL database.
- Marketplace background scanning workers.
- Databricks Unity Catalog.
- Existing structured and unstructured demo fixtures.
- Playwright for browser automation.

Inspect the repository to confirm the actual technology stack, configuration and startup procedures.

### Databricks environment

Use the existing Databricks workspace and credentials previously provided in this conversation.

The environment should already contain unstructured demo fixtures created using the OKF knowledge bundle seed generator.

These fixtures should include:

- Multiple catalogs and schemas.
- Unity Catalog volumes.
- Multiple knowledge bundles within volumes.
- Nested directories.
- Markdown documents.
- Root `index.md` files.
- `okf-validation.json` evidence files.
- Positive and negative knowledge bundle discovery scenarios.

Reuse the existing fixtures wherever possible.

Do not recreate the Databricks environment or delete existing data.

If the required fixtures are missing, use the existing unstructured seed generator to prepare the necessary test assets.

Prefer the actual Databricks environment over the local open-source Unity Catalog installation for this test.

Only use the local Unity Catalog installation if it demonstrably supports all required volume, directory, file and metadata scanning operations.

### Permission to start and restart services

You are explicitly authorized to start or restart the Marketplace frontend, backend and background workers when required.

- Locate the existing startup scripts and development configuration.
- Inspect the running services.
- Start or restart services using the documented project commands.
- Verify that the frontend, backend and workers are operational.
- Verify PostgreSQL connectivity.
- Verify that all required database migrations have been applied.

The Marketplace application is expected at:

```text
http://localhost:8080
```

Inspect the actual configuration before assuming which processes serve the frontend and backend.

If a local Unity Catalog installation is used, you may start or restart it using its existing scripts or Docker Compose configuration.

Do not reset or recreate the Marketplace database.

Do not reset or recreate Unity Catalog persistent storage.

### General rules

- First inspect the repository, README files, existing Playwright tests and relevant application code.
- Locate the original structured Data Product lifecycle end-to-end test.
- Reuse its test infrastructure, authentication helpers and verification utilities.
- Determine the actual application workflows and validation rules.
- Follow the existing Marketplace UI whenever possible.
- Use direct API calls only for setup, independent verification or external Databricks modifications that cannot be performed through the Marketplace UI.
- Do not bypass Marketplace authorization or publication validation.
- Do not change production code simply to make a failing test pass.
- Do not delete existing user data.
- Use a uniquely named unstructured test Data Product.
- Prefer dedicated test-owned knowledge bundles.
- Record any necessary deviations from the expected workflow.

### Prerequisites

Before testing, verify:

- Marketplace database connectivity.
- Marketplace frontend and backend availability.
- Background scanning worker availability.
- Databricks Unity Catalog connectivity.
- Playwright availability.
- Authentication credentials for users with the necessary roles.
- At least one Banking Data Domain.
- Sufficient permissions to register Source Systems, manage mapping rules and publish Data Products.
- Existing Banking-related catalogs or schemas.
- At least three independently selectable OKF knowledge bundles within the Banking Data Domain.
- Valid producer-generated OKF validation evidence for the positive fixtures.

The intended domain mapping pattern is `banking_*`.

Inspect the actual catalog and schema names and the existing mapping-rule semantics before configuring the rule.

Do not silently use the misspelled `bainking_*` pattern unless that is genuinely the name of the test data.

If the existing Banking fixtures use a different naming convention, adapt the mapping rule accordingly and document the reason.

If prerequisites are missing, attempt safe setup using existing project mechanisms and report unresolved blockers.

Never expose Databricks credentials, tokens or secrets in source code, screenshots, logs or test reports.

## 3. Test execution rules

### Playwright requirements

Use Playwright for all Marketplace UI interactions.

- Use accessible roles, labels and stable locators.
- Avoid arbitrary timeouts and fixed delays.
- Wait for visible UI state changes.
- Wait for complete scanning and asynchronous validation operations.
- Verify both frontend state and persisted backend state.
- Capture screenshots after important operations.
- Enable tracing on failures.
- Record browser console errors.
- Capture relevant network failures and HTTP errors.
- Preserve test artifacts.

Reuse the existing Playwright test conventions.

Use deterministic fixtures where appropriate and make the tests reproducible.

### Important validation principle

**Never accept a successful UI notification as proof that an operation succeeded.**

For every significant action, validate:

1. What the UI displays.
2. What the backend persisted.
3. What the generated ODPS YAML contains.
4. What the publication baseline contains.
5. Whether the result matches the expected business rules.

Where backend verification is available, use it to corroborate the UI rather than replace the UI test.

### Knowledge bundle definition

An unstructured Data Product asset is an OKF knowledge bundle represented by a Unity Catalog volume root or directory containing both of the following files directly within that root:

```text
index.md
okf-validation.json
```

All descendant files and directories are implicitly part of the knowledge bundle.

For example:

```text
/Volumes/banking_data/gold/knowledge/
    lending-policies/
        index.md
        okf-validation.json
        definitions/
            loan.md
            borrower.md
        policies/
            eligibility.md
            affordability.md

    credit-risk/
        index.md
        okf-validation.json
        definitions/
            credit-risk.md
        procedures/
            risk-assessment.md

    mortgage-guidelines/
        index.md
        okf-validation.json
        policies/
            mortgage-eligibility.md

    incomplete-bundle/
        index.md

    raw-documents/
        document.md
```

In this example, the following are qualifying knowledge bundle candidates:

- `lending-policies`
- `credit-risk`
- `mortgage-guidelines`

The following are not qualifying knowledge bundle candidates:

- `incomplete-bundle`
- `raw-documents`
- Ordinary descendant directories without their own mandatory marker files.

The presence of validation evidence establishes that an evidence artifact exists. It does not independently prove successful OKF validation.

Where evidence assessment is implemented, verify the actual assessment results and applicable publication gates.

Do not bypass publication requirements.

### Metadata-only scanning boundary

Marketplace must not retrieve or process the contents of business knowledge documents during scanning, asset discovery or publication.

The scanner may retrieve supported technical metadata, directory listings and validation evidence where required by the implemented evidence assessment capability.

Independent test verification may inspect synthetic test files or calculate fixture hashes when necessary to establish that source content has been preserved.

Keep independent test verification separate from the Marketplace scanning implementation.

## 4. Detailed test scenarios

### Scenario 1 — Sign in to Marketplace

#### Steps

1. Open Marketplace using Playwright.
2. Navigate to the sign-in page.
3. Authenticate using a valid test account.
4. Wait until authentication completes.
5. Verify the landing page loads.
6. Confirm the logged-in user has access to Source Systems and Data Products.
7. Verify that the user has the appropriate data steward permissions.

#### Acceptance criteria

- [ ] Authentication succeeds.
- [ ] The authenticated user is correctly identified.
- [ ] Marketplace loads without critical errors.
- [ ] Source Systems navigation is accessible.
- [ ] Data Products navigation is accessible.
- [ ] The user has sufficient permissions for the complete unstructured Data Product workflow.

**Expected result:** Authenticated session ready for testing.

**Evidence:** Screenshot of Marketplace after signing in.

---

### Scenario 2 — Register or reuse Databricks Unity Catalog

#### Steps

1. Open Source Systems.
2. Inspect existing Unity Catalog Source Systems.
3. Identify whether the intended Databricks environment is already configured.
4. If a suitable Source System exists, verify and reuse it.
5. Otherwise, register the Databricks Unity Catalog connection using the existing connector.
6. Configure its connection details using the previously supplied credentials.
7. Configure the appropriate REST or Databricks-native adapter.
8. Verify that volume, directory and file scanning is enabled where applicable.
9. Save the Source System.
10. Test connectivity.
11. Verify that the configuration is persisted.

Do not create a duplicate Source System for the same environment unnecessarily.

#### Acceptance criteria

- [ ] Databricks Unity Catalog can be registered or an existing suitable connection reused.
- [ ] Connectivity verification succeeds.
- [ ] The Source System appears in the overview.
- [ ] Connection details persist.
- [ ] Required metadata scanning capabilities are enabled.
- [ ] Volume and directory enumeration permissions are sufficient.
- [ ] No connection-related errors occur.

**Expected result:** Databricks Unity Catalog is configured and ready for scanning.

**Evidence:** Source System overview and connection details, with credentials redacted.

---

### Scenario 3 — Configure Banking Data Domain mapping

#### Steps

1. Open the Source System mapping-rule configuration.
2. Inspect the existing mapping rules.
3. Add or reuse a mapping rule for `banking_*`.
4. Map matching catalogs or schemas to the Banking Data Domain.
5. Verify the exact matching semantics.
6. Verify whether the pattern is evaluated against catalogs, schemas or qualified names.
7. Save the rule.
8. Verify that the rule appears in the configuration.
9. Reload the page and verify persistence.

Ensure that the mapping rules also correctly apply to descendant volumes, directories and files.

#### Acceptance criteria

- [ ] The mapping rule is created or reused successfully.
- [ ] The rule matches the intended Unity Catalog namespaces.
- [ ] Matching volumes belong to the Banking Data Domain.
- [ ] Matching directories belong to the Banking Data Domain.
- [ ] Matching files belong to the Banking Data Domain.
- [ ] Qualifying knowledge bundle roots inherit or receive the correct domain assignment according to the existing model.
- [ ] Nonmatching assets are not incorrectly mapped.
- [ ] The mapping rule persists after reloading.

**Expected result:** Correct Banking Data Domain mapping for unstructured metadata assets.

**Evidence:** Screenshot of the mapping rule and its settings.

---

### Scenario 4 — Scan Unity Catalog and validate unstructured asset counts

#### Steps

1. Query Databricks Unity Catalog directly to establish an independent reference inventory.
2. Enumerate matching catalogs and schemas.
3. Enumerate all relevant volumes.
4. Recursively enumerate directories and files.
5. Identify directories and volume roots containing both mandatory marker files.
6. Record qualified names and stable identifiers where available.
7. Record the existing Marketplace asset inventory.
8. Initiate a Source System scan through Marketplace.
9. Wait for the scan to reach its final terminal state.
10. Wait for all associated background jobs and persistence operations.
11. Inspect scan results and errors.
12. Open the Data Assets overview.
13. Filter assets by Source System and Banking Data Domain.
14. Compare discovered assets against the independent Databricks inventory.
15. Verify qualifying knowledge bundle candidates through the existing asset discovery API.

#### Physical metadata reconciliation

Validate:

- Catalogs.
- Schemas.
- Volumes.
- Directories.
- Nested directories.
- Files.
- Markdown files.
- Root and nested index files.
- Validation evidence files.
- Parent-child relationships.
- Canonical qualified names.
- Source system associations.
- Domain assignments.

Handle all source API pagination correctly.

Do not accept aggregate counts alone as evidence of completeness.

#### Knowledge bundle eligibility reconciliation

Independently identify all qualifying knowledge bundle roots.

Verify that Marketplace correctly distinguishes:

- Volume-root bundles.
- Direct child directory bundles.
- Deeply nested bundles.
- Multiple sibling bundles.
- Directories missing `index.md`.
- Directories missing `okf-validation.json`.
- Directories containing only ordinary Markdown files.
- Directories with mandatory marker files located in different descendants.
- Missing or deleted metadata entities.

Only roots containing both mandatory marker files directly within the same root should appear as qualifying candidates.

Where evidence assessment is implemented, distinguish candidate discovery from publication eligibility.

#### Acceptance criteria

- [ ] Scan completes successfully.
- [ ] Expected catalogs and schemas are discovered.
- [ ] Expected volumes are discovered.
- [ ] Expected directories and nested directories are discovered.
- [ ] Expected files are discovered.
- [ ] Qualified names match Unity Catalog.
- [ ] Parent-child relationships are correct.
- [ ] Matching assets belong to the Banking Data Domain.
- [ ] No unexpected duplicate assets are created.
- [ ] Counts and identities reconcile against the source inventory.
- [ ] Qualifying knowledge bundle candidates are correctly identified.
- [ ] Non-qualifying directories do not appear in the unstructured asset selection API.
- [ ] No business Markdown document contents are retrieved by Marketplace.

#### Count reconciliation

Record actual results:

| Asset type | Unity Catalog source | Marketplace before | Newly created | Marketplace after | Result |
|---|---|---|---|---|---|
| Catalogs | | | | | |
| Schemas | | | | | |
| Volumes | | | | | |
| Directories | | | | | |
| Files | | | | | |
| Markdown files | | | | | |
| Index files | | | | | |
| Validation evidence files | | | | | |
| Qualifying knowledge bundle roots | | | | | |

Distinguish source totals from newly inserted Marketplace records.

Existing assets may be updated or reused instead of inserted.

Validate asset identity and membership, not only numerical counts.

**Expected result:** All supported, authorized and in-scope unstructured metadata assets are correctly represented in Marketplace, and qualifying OKF bundles are discoverable.

**Evidence:** Scan results, asset overview, counts, independent inventory and reconciliation output.

---

### Scenario 5 — Create and publish unstructured Data Product v1.0.0

#### Objective

Create an unstructured Data Product containing at least two independently selectable OKF knowledge bundles.

Reserve a third qualifying bundle for the subsequent minor version test.

Prefer three disjoint sibling knowledge bundles within the same volume or related volumes.

Do not select overlapping parent and child bundle roots.

#### Steps

1. Navigate to Data Products.
2. Create a new Data Product with a unique test name.
3. Select `Unstructured` in the Data format dropdown.
4. Assign the product to the Banking Data Domain.
5. Complete all mandatory product metadata.
6. Assign a valid Data Product Owner.
7. Open Add data assets.
8. Verify that the unstructured asset browser is displayed.
9. Verify that qualifying OKF knowledge bundle roots appear instead of Delta tables.
10. Verify that catalog, schema, volume and directory information is displayed.
11. Verify that ordinary non-qualifying directories are excluded.
12. Search for a known knowledge bundle.
13. Verify source system filtering.
14. Select at least two qualifying knowledge bundles.
15. Complete the asset review and motivation steps.
16. Save the Data Product.
17. Reopen the product.
18. Verify its format, assets and metadata.
19. Start the publication workflow.
20. Complete the required validation steps.
21. Explicitly acknowledge ownership and publication responsibilities.
22. Complete publication.
23. Open the published Data Product.
24. Inspect the generated ODPS YAML.
25. Inspect the stored publication baseline.

Suggested test product name:

```text
E2E Banking Knowledge Product - <run-id>
```

#### Acceptance criteria

- [ ] Data Product creation succeeds.
- [ ] Data format is Unstructured.
- [ ] The selected knowledge bundles are linked correctly.
- [ ] Catalog, schema, volume and directory identities are correct.
- [ ] Individual Markdown files are not treated as independently selected product assets.
- [ ] Non-qualifying directories cannot be selected.
- [ ] Existing asset exclusivity rules are respected.
- [ ] Ownership acknowledgement is required and recorded.
- [ ] Publication succeeds only after required validation.
- [ ] Publication status is Published.
- [ ] Version is `1.0.0`.
- [ ] ODPS YAML is generated and valid.
- [ ] ODPS YAML contains the correct knowledge bundle references.
- [ ] Publication baseline is created.
- [ ] Baseline accurately represents the published bundle scope.
- [ ] No unexpected validation errors occur.

#### ODPS verification

Inspect the actual ODPS specification and Marketplace extension schema used by the project.

Verify all applicable fields, including:

- Product identity.
- Product version.
- Product description.
- Data Domain.
- Ownership information.
- Data format.
- Output ports.
- Knowledge bundle asset kinds.
- Canonical qualified names.
- Volume and directory identities.
- Knowledge format.
- Entry point reference.
- Validation evidence reference.

An illustrative declaration may contain:

```yaml
apiVersion: v1.1.0
kind: DataProduct
name: Banking Knowledge Product
version: 1.0.0

customProperties:
- property: marketplace
  vendor: marketplace
  value:
    data_format: unstructured

outputPorts:
- name: catalog
  customProperties:
  - property: marketplace
    vendor: marketplace
    value:
      elements:
      - kind: directory
        logical_name: lending-policies
        qualified_name: unity_catalog://demo/banking_data/gold/knowledge/lending-policies
        format: okf
        entry_point: index.md
        validation_evidence: okf-validation.json

      - kind: directory
        logical_name: credit-risk
        qualified_name: unity_catalog://demo/banking_data/gold/knowledge/credit-risk
        format: okf
        entry_point: index.md
        validation_evidence: okf-validation.json
```

This example is illustrative and intentionally abbreviated.

Use the actual implemented declaration schema and canonical asset identities.

Do not hardcode the example values or require fields that are not part of the implemented specification.

Verify that:

- Each selected knowledge bundle is represented exactly once.
- Individual descendant Markdown files are not enumerated as separate output port elements.
- No artificial table or column definitions are generated.
- Evidence presence is not incorrectly presented as successful validation.

Compare the declaration against the actual Unity Catalog metadata and Marketplace asset inventory.

#### Baseline verification

Confirm that the stored publication baseline represents the published knowledge bundle scope and can be used for future compatibility validation.

Inspect the actual implemented baseline model.

Verify applicable information such as:

- Published asset identifiers.
- Canonical qualified names.
- Volume and directory identities.
- Knowledge format.
- Mandatory marker file references.
- Validation evidence references or fingerprints, where implemented.

Record baseline identity, timestamp, version and content hash where available.

Do not require the baseline to contain individual Markdown document contents.

Do not assume that an immutable publication baseline makes the physical knowledge bundle contents immutable.

**Expected result:** Published unstructured Data Product `1.0.0` with valid ODPS YAML and immutable publication baseline.

**Evidence:** Product details, format selection, asset selection, ownership acknowledgement, published version, YAML and baseline.

---

### Scenario 6 — Metadata-only update: v1.0.1

#### Steps

1. Open the published unstructured Data Product.
2. Start the supported edit or revision workflow.
3. Modify only the product description.
4. Preserve the Unstructured data format.
5. Preserve all selected knowledge bundles.
6. Save or publish the revision according to the existing workflow.
7. Reload the Data Product.
8. Inspect its displayed version.
9. Inspect the new ODPS YAML.
10. Inspect the publication baseline.
11. Compare the result with version `1.0.0`.

#### Acceptance criteria

- [ ] Description is updated.
- [ ] Version becomes `1.0.1`.
- [ ] Data Product remains Published.
- [ ] Data format remains Unstructured.
- [ ] No knowledge bundles are added or removed.
- [ ] No canonical asset references change.
- [ ] ODPS YAML reflects the updated description and version.
- [ ] Existing knowledge bundle references remain unchanged.
- [ ] No new compatibility findings are introduced.
- [ ] Previous version evidence remains accessible.
- [ ] The published bundle baseline remains logically equivalent to the previous baseline.
- [ ] Historical declarations remain immutable.

The implementation may store a new version-specific baseline record or reuse an equivalent immutable snapshot.

Determine the intended design and verify that no published baseline is rewritten incorrectly.

**Expected result:** Metadata-only change produces patch version `1.0.1`.

**Evidence:** Updated description, version, YAML comparison and baseline comparison.

---

### Scenario 7 — Backward-compatible knowledge bundle addition: v1.1.0

#### Objective

Verify that adding another independent knowledge bundle to an existing unstructured Data Product follows the established minor versioning rules.

#### Steps

1. Open the Data Product.
2. Start another revision.
3. Open Add data assets.
4. Select an additional qualifying OKF knowledge bundle from the scanned Unity Catalog assets.
5. Preserve all existing linked knowledge bundles.
6. Verify that the new bundle does not overlap with existing bundle roots.
7. Verify that the new bundle is not assigned to another independent Data Product family.
8. Complete the asset review and motivation steps.
9. Save or publish the revision.
10. Reload the Data Product.
11. Inspect its version.
12. Inspect the ODPS YAML.
13. Inspect the publication baseline.
14. Compare versions `1.0.1` and `1.1.0`.

Example:

```text
Version 1.0.0

lending-policies
credit-risk

Version 1.0.1

lending-policies
credit-risk

Version 1.1.0

lending-policies
credit-risk
mortgage-guidelines
```

#### Acceptance criteria

- [ ] Newly selected knowledge bundle is added.
- [ ] Existing knowledge bundles remain linked.
- [ ] Version becomes `1.1.0`.
- [ ] Patch component resets to zero.
- [ ] Data Product remains Published.
- [ ] Data format remains Unstructured.
- [ ] ODPS YAML includes the new knowledge bundle.
- [ ] ODPS YAML preserves the existing bundle references.
- [ ] New bundle identity matches Unity Catalog.
- [ ] Publication baseline reflects the expanded published bundle scope.
- [ ] Previous version baselines remain immutable.
- [ ] No existing knowledge bundle is removed or replaced.
- [ ] No overlapping ownership or incompatible asset association is introduced.

#### Compatibility verification

Compare the published versions:

- `1.0.0` — initial knowledge bundle scope.
- `1.0.1` — metadata-only changes.
- `1.1.0` — additional knowledge bundle.

Confirm that changes are classified according to the established versioning rules.

Distinguish additive declaration compatibility from semantic compatibility of the underlying knowledge content.

Adding an independent bundle should not be treated as a breaking change to existing published asset references.

Do not claim that the semantic compatibility of individual Markdown documents has been assessed unless such a capability actually exists.

**Expected result:** Compatible knowledge bundle addition produces minor version `1.1.0`.

**Evidence:** Asset comparison, version history, YAML diff and baseline diff.

---

### Scenario 8 — Introduce a breaking change in Unity Catalog

#### Objective

Simulate a source-system change that invalidates a published knowledge bundle reference.

The unstructured equivalent of renaming a published source table is renaming or moving the root directory of a published OKF knowledge bundle.

Use an isolated, test-owned knowledge bundle.

Do not modify unrelated knowledge bundles or entire shared volumes.

#### Preparation

Identify one directory-root knowledge bundle referenced by the published Data Product.

For example:

```text
Original location:

/Volumes/banking_data/gold/knowledge/credit-risk/

Temporary location:

/Volumes/banking_data/gold/knowledge/credit-risk-e2e-renamed/
```

Record:

- Original fully qualified path.
- Canonical asset URI.
- Marketplace asset identifier.
- Volume identity.
- Relative directory path.
- Complete descendant directory and file inventory.
- Root `index.md` metadata.
- Validation evidence metadata.
- File hashes where safely available from synthetic fixtures.
- Published baseline reference.

Confirm that the bundle appears in the `1.1.0` published baseline.

Determine the supported Databricks mechanism for safely moving or renaming the directory.

Do not assume that a native atomic directory rename API exists.

If a direct rename is unsupported, use an appropriate supported operation that safely relocates the test-owned directory while preserving all contents.

Before removing the original test-owned directory, verify that the relocated copy is complete and recoverable.

Prepare and document the restoration procedure before introducing the breaking change.

#### Steps

1. Record the original product publication and compatibility states.
2. Record the original ODPS YAML and publication baseline.
3. Rename or safely relocate the selected knowledge bundle directory.
4. Confirm directly in Databricks that the original path is no longer available.
5. Confirm that the relocated bundle exists.
6. Verify that its complete directory and file hierarchy is preserved.
7. Verify that both mandatory marker files remain present at the relocated root.
8. Return to Marketplace.
9. Open Source Systems.
10. Trigger a rescan.
11. Wait until scanning completes.
12. Wait for asynchronous compatibility assessment where applicable.
13. Inspect the metadata asset inventory.
14. Verify that the relocated directory is discovered.
15. Open the published Data Product.
16. Inspect compatibility status and findings.
17. Inspect the ODPS YAML.
18. Inspect the published baseline.

#### Acceptance criteria

- [ ] Knowledge bundle rename or relocation succeeds.
- [ ] Original source directory path disappears.
- [ ] Relocated knowledge bundle exists.
- [ ] Its directory and file contents are preserved.
- [ ] Both mandatory marker files remain present at the relocated root.
- [ ] Marketplace rescan completes successfully.
- [ ] Relocated knowledge bundle is discovered.
- [ ] Previously scanned asset is reconciled according to the connector's identity rules.
- [ ] The original published knowledge bundle reference no longer resolves.
- [ ] The published Data Product detects the incompatible source change.
- [ ] Data Product compatibility status becomes Broken, or the documented equivalent for a missing published asset.
- [ ] A meaningful compatibility finding identifies the affected knowledge bundle.
- [ ] Published version remains `1.1.0`.
- [ ] Published ODPS YAML is not silently rewritten.
- [ ] Published baseline is not modified.
- [ ] No automatic major version is created.
- [ ] No unrelated Data Product is affected.

#### Critical validation

Distinguish between:

- The Data Product's publication lifecycle state.
- Its physical asset availability.
- Its declaration compatibility state.
- Its knowledge content compatibility state.
- Its OKF validation evidence status.

If the application models these separately, verify that the Data Product remains Published while the missing published bundle causes its compatibility or availability assessment to become broken.

The breaking state must reflect actual evidence that a published asset reference is no longer available.

It must not merely reflect a failed scan, temporary connection issue or permission failure.

Do not claim that semantic knowledge compatibility has been assessed.

If the current implementation does not support detecting missing published unstructured assets, record this as a functional defect rather than changing the expected outcome to pass the test.

**Expected result:** Renaming or relocating a referenced OKF knowledge bundle causes the published Data Product to detect a breaking source change.

**Evidence:** Databricks before/after inventory, scan execution, relocated asset, compatibility finding, product status, YAML and baseline.

---

### Scenario 9 — Restore the original Unity Catalog knowledge bundle

#### Steps

1. Return to Databricks Unity Catalog.
2. Restore the modified knowledge bundle to its exact original directory path.
3. Verify that the original canonical qualified name is restored.
4. Verify that the original directory hierarchy is restored.
5. Verify that all original files are present.
6. Verify that the root `index.md` is present.
7. Verify that `okf-validation.json` is present.
8. Verify that the restored file contents match the original fixture inventory.
9. Remove any temporary relocation artifacts owned by this test, after verifying successful restoration.
10. Return to Marketplace.
11. Open Source Systems.
12. Trigger another scan.
13. Wait for scan completion.
14. Wait for asynchronous compatibility assessment where applicable.
15. Inspect the Data Assets overview.
16. Verify the restored knowledge bundle.
17. Open the Data Product.
18. Inspect compatibility status.
19. Inspect the ODPS YAML.
20. Inspect the published baseline.
21. Verify publication history.

#### Acceptance criteria

- [ ] Original knowledge bundle path is restored.
- [ ] Original directory and file hierarchy is restored.
- [ ] Original mandatory marker files are restored.
- [ ] Original fixture contents are preserved.
- [ ] Marketplace scan completes successfully.
- [ ] Restored asset is correctly reconciled.
- [ ] No incorrect duplicate assets remain active.
- [ ] Original published asset references resolve correctly.
- [ ] Breaking compatibility finding is resolved.
- [ ] Data Product automatically returns to its pre-change healthy availability and compatibility assessment.
- [ ] Published lifecycle state remains Published.
- [ ] Published version remains `1.1.0`.
- [ ] Published ODPS YAML remains consistent with the published declaration.
- [ ] Publication baseline remains unchanged.
- [ ] No unnecessary revision or republication is required.
- [ ] Historical publication versions remain available.

If compatibility recovery depends on a documented asynchronous validation job, wait for that job to finish.

Do not manually change the Data Product status or edit database records to force a pass.

Where semantic knowledge compatibility is not implemented, recovery should restore the original availability and compatibility assessment without falsely claiming semantic validation.

**Expected result:** Restoring the original knowledge bundle automatically resolves the missing-asset incompatibility without changing the published Data Product version.

**Evidence:** Restored Databricks bundle, scan result, asset inventory, recovered product status, YAML and baseline.

## 5. Additional unstructured-specific validation

In addition to the nine primary scenarios, execute targeted checks for behavior unique to unstructured Data Products.

### A. Mandatory marker file removal and recovery

Using a separate isolated test-owned bundle, or the published test bundle after Scenario 9 has completed:

1. Record the original knowledge bundle state.
2. Temporarily relocate `index.md` outside the bundle.
3. Execute a Marketplace scan.
4. Verify that the directory no longer qualifies as an OKF knowledge bundle candidate.
5. Verify that the published product reports the applicable availability, eligibility or compatibility finding.
6. Restore `index.md`.
7. Rescan and verify recovery.
8. Repeat the procedure for `okf-validation.json`.
9. Restore the original bundle and execute a final scan.

The physical directory and its remaining files should continue to exist in the metadata inventory even when the directory no longer qualifies as a knowledge bundle.

Do not confuse physical metadata discovery with knowledge bundle eligibility.

Preserve the exact original marker file contents.

### B. Asset exclusivity

Verify that:

- A knowledge bundle assigned to the test Data Product cannot be assigned to another independent Data Product family.
- A descendant bundle cannot be independently assigned to another family if it overlaps with an already assigned parent bundle.
- A parent bundle cannot be independently assigned if an overlapping descendant belongs to another family.
- Unrelated sibling bundles remain available.
- Similar directory names do not incorrectly trigger overlap detection.
- Reuse across versions of the same product family remains supported.

Use existing positive and negative demo fixtures.

Verify both UI behavior and persisted backend validation.

### C. Volume-root and nested-directory support

Verify that the unstructured asset browser correctly handles:

- Knowledge bundles located directly at the root of a volume.
- Knowledge bundles located in direct child directories.
- Deeply nested knowledge bundles.
- Multiple independent bundles within the same volume.
- Identically named bundles in different volumes.

Verify that canonical asset identities distinguish all these cases correctly.

### D. Unchanged rescan and idempotency

Execute an additional scan against the unchanged source environment.

Verify that:

- No duplicate volumes are introduced.
- No duplicate directories are introduced.
- No duplicate files are introduced.
- No duplicate knowledge bundle candidates are introduced.
- Existing product associations remain intact.
- Existing published versions remain unchanged.
- Compatibility findings are not incorrectly recreated.
- Restored asset references remain resolvable.

### E. Validation evidence boundaries

Using the existing negative seed fixtures, verify the distinction between:

- Missing validation evidence.
- Present but unassessed evidence.
- Successfully assessed evidence.
- Failed validation evidence.
- Malformed evidence.
- Unsupported evidence versions.
- Stale evidence, where supported.

Only assert evidence assessment capabilities that are actually implemented.

Do not allow the presence of `okf-validation.json` alone to be interpreted as proof of successful validation.

Do not implement centralized Markdown content validation as part of this test.

## 6. Cross-scenario acceptance criteria

In addition to individual scenarios, verify the following overarching requirements.

### Data integrity

- No duplicate assets are introduced during rescanning.
- Asset identity and qualified names remain consistent.
- Domain mappings are correctly applied.
- Volume, directory and file relationships remain correct.
- Knowledge bundle eligibility is calculated correctly.
- No unrelated Data Products are modified.
- Existing historical publication records remain intact.
- Existing structured metadata remains unaffected.

### Publication integrity

- Published releases are immutable.
- ODPS YAML correctly represents the corresponding release.
- Publication baselines represent the correct knowledge bundle scope.
- Historical versions remain available.
- Source scanning never silently changes published declarations.
- Individual Markdown files are not incorrectly represented as independently published assets.
- Validation evidence is not misrepresented.

### Versioning integrity

| Operation | Expected version | Expected availability or compatibility |
|---|---|---|
| Initial publication | 1.0.0 | Healthy published asset scope |
| Description update | 1.0.1 | Unchanged |
| Add an independent OKF bundle | 1.1.0 | No breaking asset-reference change |
| Rename published bundle directory | 1.1.0 | Broken |
| Restore original bundle directory | 1.1.0 | Original healthy assessment restored |

Version changes must follow the project's established semantic versioning and publication rules.

Do not confuse product declaration compatibility with semantic compatibility of knowledge contents.

### Recovery integrity

- Breaking changes are detected after source synchronization.
- The application explains the affected knowledge bundle and cause.
- Restoration is detected through normal scanning.
- Compatibility or availability recovers without manual database edits.
- Recovery does not generate a new publication version.
- Historical YAML and baseline snapshots remain unchanged.

### User experience

- Operations are accessible through the intended UI.
- Data format is clearly displayed.
- The unstructured asset browser displays the correct bundle hierarchy.
- Catalog, schema, volume and directory information is visible.
- Status and progress indicators are accurate.
- Scan completion is clearly communicated.
- Publication errors are understandable.
- Compatibility findings identify affected assets.
- No critical browser console errors occur.

### Metadata-only architecture

- Marketplace does not retrieve business Markdown document contents.
- Individual files are not parsed during product creation or publication.
- OKF validation remains delegated to producing teams.
- Only supported evidence metadata is retrieved where applicable.
- No unnecessary Databricks content access is introduced.

## 7. Test evidence and artifacts

Create a dedicated test-results directory with a unique run identifier.

Suggested structure:

```text
test-results/
  unstructured-data-product-e2e/
    <run-id>/
      report.md
      findings.md
      results.json
      screenshots/
      yaml/
      baselines/
      inventories/
      comparisons/
      logs/
      traces/
      recovery/
```

### Required screenshots

Capture evidence for at least:

1. Successful sign-in.
2. Databricks Unity Catalog Source System configuration.
3. Banking Data Domain mapping rule.
4. Initial source scan.
5. Discovered volumes, directories and files.
6. Unstructured Data Product creation.
7. Data format dropdown.
8. Unstructured asset browser.
9. Selected OKF knowledge bundles.
10. Ownership acknowledgement.
11. Initial publication `1.0.0`.
12. Initial ODPS YAML.
13. Description revision `1.0.1`.
14. Addition of knowledge bundle `1.1.0`.
15. Knowledge bundle rename or relocation.
16. Rescan after the breaking change.
17. Broken Data Product status.
18. Restored knowledge bundle.
19. Recovery scan.
20. Recovered Data Product status.
21. Final publication version history.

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
- Added knowledge bundle.
- Source knowledge bundle relocation.
- Recovery to the original published bundle scope.
- Historical declaration immutability.

Where practical, calculate hashes of the stored YAML and baseline snapshots to demonstrate that source scanning did not rewrite them.

### Inventory evidence

Preserve machine-readable inventories containing:

- Original Databricks metadata inventory.
- Initial Marketplace metadata inventory.
- Qualifying knowledge bundle inventory.
- Inventory after the breaking change.
- Inventory after restoration.
- Final reconciliation results.

Record the source and method of each evidence item.

Redact credentials, tokens and other secrets.

## 8. Findings and defect reporting

Maintain `findings.md` throughout execution.

For every finding, record:

- Finding ID.
- Scenario.
- Severity: P0, P1, P2 or P3.
- Expected behavior.
- Actual behavior.
- Reproduction steps.
- Relevant screenshots.
- Log or trace references.
- Suspected cause, clearly identified as a hypothesis if unconfirmed.
- Recommended resolution.

### Severity definitions

- **P0 — Critical:** Data corruption, unauthorized publication, conflicting asset ownership or loss of published contract integrity.
- **P1 — High:** Core scanning, knowledge bundle discovery, publication, versioning, compatibility detection or recovery fails.
- **P2 — Medium:** Incorrect validation feedback, incomplete metadata, inconsistent state or recoverable workflow problems.
- **P3 — Low:** Minor UI issues or noncritical inconsistencies.

Do not fix application defects during this test unless separately authorized.

Document defects with reproducible evidence.

Do not modify expected outcomes, bypass validation or weaken assertions merely to obtain a successful test result.

Continue independent scenarios after nonblocking failures.

Always prioritize restoration of modified test-owned source fixtures.

## 9. Final test report

Create `report.md` containing the following sections.

### A. Executive summary

State:

- Overall result: PASS / FAIL / BLOCKED.
- Databricks environment tested, excluding secrets.
- Marketplace environment tested.
- Number of scenarios executed.
- Number passed.
- Number failed.
- Number blocked.
- Critical findings.
- Whether the complete unstructured Data Product lifecycle works as expected.

### B. Scenario results

Use the following table:

| # | Scenario | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|
| 1 | Sign in | Authenticated | | | |
| 2 | Configure Databricks Unity Catalog | Connected | | | |
| 3 | Domain mapping | Banking mapping correct | | | |
| 4 | Scan unstructured assets | Counts and identities match | | | |
| 5 | Initial publication | Published v1.0.0 | | | |
| 6 | Description update | Published v1.0.1 | | | |
| 7 | Add OKF knowledge bundle | Published v1.1.0 | | | |
| 8 | Rename source knowledge bundle | Broken compatibility | | | |
| 9 | Restore source knowledge bundle | Original assessment restored | | | |

Use only these status values:

- PASS
- FAIL
- BLOCKED
- NOT RUN

Do not mark unexecuted or partially verified scenarios as PASS.

Report the additional unstructured-specific validation scenarios separately.

### C. Asset reconciliation

Present exact Databricks Unity Catalog versus Marketplace counts.

Include:

- Catalogs.
- Schemas.
- Volumes.
- Directories.
- Files.
- Markdown files.
- Index files.
- Validation evidence files.
- Qualifying knowledge bundle roots.

Explain all discrepancies.

### D. Knowledge bundle eligibility

Document:

- Qualifying bundles discovered.
- Non-qualifying directories excluded.
- Volume-root bundles.
- Nested bundles.
- Missing marker file scenarios.
- Evidence assessment results where applicable.
- Asset exclusivity verification.

### E. Publication version history

Document:

- Version `1.0.0`.
- Version `1.0.1`.
- Version `1.1.0`.
- Operations performed.
- Publication status.
- Knowledge bundle associations.
- Associated YAML and baseline evidence.
- Historical declaration immutability.

### F. Compatibility validation

Explain:

1. Which source knowledge bundle was renamed or relocated.
2. Its original canonical qualified name.
3. Its temporary location.
4. Which incompatibility was detected.
5. Why the change is breaking.
6. Which compatibility finding was generated.
7. How the original knowledge bundle was restored.
8. Whether the Data Product recovered automatically.
9. Whether the original published YAML and baseline remained unchanged.

Distinguish physical asset availability from semantic knowledge compatibility.

### G. Findings

Include all issues, grouped by severity.

Clearly distinguish:

- Confirmed application defects.
- Infrastructure problems.
- Permission limitations.
- Unsupported Databricks capabilities.
- Deliberately deferred Marketplace functionality.
- Unverified scenarios.

### H. Evidence index

List clickable relative paths to:

- Screenshots.
- Logs.
- Traces.
- ODPS YAML files.
- Publication baselines.
- Inventory reconciliation reports.
- YAML comparisons.
- Recovery evidence.

### I. Final recommendation

Conclude whether the observed implementation is ready for release from the perspective of the tested unstructured Data Product lifecycle.

Clearly distinguish passing this end-to-end workflow from broader production readiness.

## 10. Execution expectations

1. **Execute the complete workflow.** Do not stop after test creation.
2. Inspect the existing implementation before making assumptions.
3. Locate and reuse the original structured Data Product lifecycle test.
4. Start or restart Marketplace services where necessary.
5. Use the actual Databricks environment and previously supplied credentials.
6. Use the actual Marketplace user interface for business workflows.
7. Validate source metadata independently against Databricks Unity Catalog.
8. Verify knowledge bundle eligibility.
9. Verify published ODPS YAML structurally and semantically.
10. Verify publication baselines and immutability.
11. Verify exact version transitions.
12. Confirm breaking-change detection for published knowledge bundle references.
13. Confirm automatic recovery.
14. Keep test actions isolated from unrelated data.
15. Preserve relevant test assets and evidence for investigation.
16. Restore relocated knowledge bundles and marker files even if an earlier assertion fails, where safely possible.
17. Implement restoration using appropriate test teardown or equivalent recovery