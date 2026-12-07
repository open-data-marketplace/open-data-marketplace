# End-to-End Test: Engineering Data Product Publication via External Application API

## 1. Objective

Execute a comprehensive end-to-end test of the **Data Product engineering publication pathway** using an External Application, an application-scoped authentication token, the Marketplace REST API, Unity Catalog, and Playwright.

Unlike the Data Steward pathway, this workflow is primarily API-driven.

The test must demonstrate that an engineering team can:

1. Register an External Application with a specific Data Domain.
2. Authenticate using its generated token.
3. Discover existing Data Products and available assets.
4. Receive clear validation errors for invalid publication requests.
5. Submit a new Data Product for ownership acknowledgement.
6. Monitor acknowledgement and publication status through the API.
7. Have the proposed owner acknowledge ownership through the UI.
8. Complete initial publication using the engineering API.
9. Publish metadata-only and backward-compatible revisions.
10. Discover newly created Unity Catalog tables through an application-authorized scan.
11. Add those tables to subsequent Data Product releases.
12. Detect breaking source-system changes through rescanning.
13. Preserve published ODPS YAML specifications and immutable release baselines.

**The objective is to prove that the engineering publication pathway works correctly, securely, and consistently from end to end.**

Execute the tests against the actual application. Do not merely inspect code or generate test scripts.

---

# 2. Technical context

## Application stack

- Frontend: Vue 3, TypeScript, Vite.
- Backend: FastAPI, Pydantic v2, SQLAlchemy, MySQL.
- Authentication: External Application token authentication.
- Source-system integration: Local Unity Catalog.
- API publication standard: ODPS YAML.
- Browser automation: Playwright.
- Backend testing: pytest.
- API interaction: Playwright APIRequestContext or equivalent.

## Reference implementation

Inspect the following example:

`docs/examples/publish-application-data-product.yaml`

Also inspect:

- Existing External Application APIs.
- Application token authentication and domain authorization.
- Data Product publication code of conduct.
- Engineering publication endpoints.
- Ownership acknowledgement workflow.
- ODPS generation and validation.
- Publication baseline and versioning implementation.
- Source System scan API.
- Scan queue, worker, and domain mapping logic.
- Existing pytest and Playwright tests.

The existing implementation and API contracts are authoritative.

Do not invent endpoints or assume that endpoint names match the descriptions below. Discover the actual endpoints from the source code and OpenAPI specification.

External applications currently have 16 endpoints, grouped below. All require an application bearer token and enforce the application’s assigned Data Domain. Scanning additionally requires explicit scan permissions.

1. Initiate and monitor catalog scans
Method	Endpoint	Used for
GET	/application/scan-scope	Discover authorized catalogs, their Source System/catalog IDs, Qualified Names and scope revisions.
POST	/application/catalog-scan-jobs	Queue a scan of an authorized catalog. Requires Source System ID, catalog ID, expected scope revision and Idempotency-Key. Returns 202 while active.
GET	/application/catalog-scan-jobs/{job_id}	Poll scan status, completion, discovery counts, metadata/lineage outcomes and readiness for publication validation.
Scanning is currently limited to authorized Unity Catalog catalogs.

2. Discover Assets and existing Product usage
Method	Endpoint	Used for
GET	/application/assets	Browse retained Assets with pagination and source, catalog, parent, type, name, exact Qualified Name and allocation filters. Includes compact direct Product usage and family claims.
GET	/application/assets/{asset_id}	Inspect one Asset, its direct parents, Product memberships, family claim and advisory publication eligibility.
Discovery includes databases, schemas, tables, views, columns and other catalog types. Programmatic Product publication currently accepts tables only.

3. Discover, create and update Data Products
These are the recommended endpoints for new integrations.

Method	Endpoint	Used for
GET	/application/data-products	Discover Published Product entries in the application’s domain. Includes identity, descriptions and ownership, but no Assets or YAML.
GET	/application/data-products/{product_id}	Read Product details, explicit Assets, ownership acknowledgement, lifecycle status, current version and current release/YAML. Also reads pending drafts.
POST	/application/data-products	Create an independent Product family and ownership draft. Requires Idempotency-Key; returns 202 with its numeric Product ID.
POST	/application/data-products/{product_id}/validate	Preview a proposed update’s validation, compatibility and ownership requirements without publishing.
PUT	/application/data-products/{product_id}	Publish a patch/minor increment (200), or stage the immediate next major with a new Product entry ID and ownership task (202).
Ownership workflow: each major’s first release requires the proposed owner to accept through My tasks in the UI. Acceptance automatically publishes the staged declaration and creates its YAML/release. Engineering polls Product detail; no second PUT is needed. Later patch/minor releases do not repeat acknowledgement while ownership remains unchanged.

4. Existing publication and release-history APIs
These remain available to application tokens.

Method	Endpoint	Used for
POST	/data-product-publication-drafts	Create an unpublished ownership draft using the existing explicit-family-UUID declaration contract. Legacy drafts retain a separate publication step.
POST	/data-product-publications/validate	Validate a declaration using explicit Product/family/predecessor targeting.
POST	/data-product-publications	Publish an authorized, acknowledged declaration or increment through the existing contract. Cannot bypass fresh acknowledgement for a new major.
GET	/data-products/{product_id}/releases	Retrieve paginated immutable release history.
GET	/data-products/{product_id}/releases/{version}	Retrieve a specific release’s declaration, schema evidence, validation and provenance.
GET	/data-products/{product_id}/releases/{version}/yaml	Retrieve the exact stored YAML for a specific release.
Typical engineering sequence
Discover scan scope → submit scan → poll job → browse Assets and allocation → stage Product → owner accepts in UI → poll published Product → release increments.

Application tokens cannot manage Settings registrations, change Source configuration, acknowledge human ownership, use MCP, or access general human-only REST endpoints. The separate Product compatibility/drift endpoints currently do not accept application tokens.

---

# 3. Environment preparation and permissions

## Permission to start and restart services

You are explicitly authorized to start or restart the following local services when necessary.

### Unity Catalog

- Find the local Unity Catalog installation.
- Inspect its directory for startup scripts and Docker Compose configuration.
- Start or restart Unity Catalog using the existing scripts.
- Expected API: `http://localhost:8081`.
- Expected UI: `http://localhost:3000`.
- Verify connectivity before testing.

### Marketplace

- Check whether the frontend and backend are running.
- Start or restart either service as required.
- Expected Marketplace URL: `http://localhost:8080`.
- Inspect project configuration to determine the actual backend endpoint.
- Verify database connectivity and API availability.

Do not recreate databases or erase persistent application data.

## Test preparation

Before running tests:

1. Verify Unity Catalog connectivity.
2. Verify Marketplace connectivity.
3. Verify that an administrator account is available.
4. Verify that a valid proposed Data Product Owner exists.
5. Verify that the Banking Data Domain exists.
6. Verify that sufficient Unity Catalog test tables exist.
7. Identify suitable tables that are not linked to unrelated Data Product families.
8. Verify the current API contract.
9. Identify existing test fixtures and reusable helpers.

Use a unique test run identifier and distinct Data Product names to avoid collisions.

Use a dedicated test catalog or namespace where possible.

Do not modify unrelated Data Products or production data.

---

# 4. Execution principles

## API-first engineering workflow

All engineering operations must use the External Application token.

This includes:

- Discovering Data Products.
- Retrieving Data Product details.
- Creating ownership drafts.
- Reading acknowledgement status.
- Publishing releases.
- Updating published Data Products.
- Triggering authorized Source System scans.
- Reading scan progress and results.

The only business workflow that must use the UI is the proposed Data Product Owner's acknowledgement.

Administrator setup must also use the UI where supported.

## Authentication and authorization

The engineering API must authenticate the External Application itself.

Do not substitute administrator credentials for engineering requests.

Verify that:

- The token identifies the correct External Application.
- The application is assigned to Banking.
- The token cannot operate outside its assigned domain.
- The application cannot impersonate another identity.
- All engineering API requests are correctly audited.

## Important lifecycle distinction

The initial major release requires owner acknowledgement.

The expected lifecycle is:

1. Engineering application submits a creation request.
2. API returns `202 Accepted` with an ownership draft identifier.
3. Proposed owner acknowledges ownership through the UI.
4. Engineering application observes the acknowledgement through the API.
5. Engineering application publishes the initial release using the documented `PUT /{id}` workflow.
6. Data Product becomes Published at version `1.0.0`.

If the current implementation automatically publishes after acknowledgement, record that behavior as a deviation from the expected contract.

Subsequent patch and minor releases must not require another ownership acknowledgement.

---

# 5. Detailed test scenarios

## Scenario 1 — Configure Unity Catalog and Banking mapping

### Steps

1. Sign in as an administrator through Playwright.
2. Navigate to Source Systems.
3. Register or reuse the local Unity Catalog connection.
4. Verify connection health.
5. Configure the mapping rule `banking_*`.
6. Associate matching catalogs or schemas with the Banking Data Domain.
7. Save the mapping rule.
8. Query Unity Catalog directly to establish the source inventory.
9. Trigger a scan through the Marketplace UI.
10. Wait for completion.
11. Open the Data Assets overview.
12. Verify newly discovered tables and their Data Domain assignments.

### Acceptance criteria

- [ ] Unity Catalog is connected.
- [ ] Mapping rule exists and is persisted.
- [ ] Matching assets are mapped to Banking.
- [ ] Nonmatching assets are excluded.
- [ ] Schema and table counts reconcile.
- [ ] Qualified names match Unity Catalog.
- [ ] No incorrect duplicates exist.
- [ ] Scan completes without critical errors.

Record the following:

| Asset type | Unity Catalog | Marketplace before | New assets | Marketplace after |
|---|---|---|---|---|
| Catalogs | | | | |
| Schemas | | | | |
| Tables | | | | |

Use the connector's actual asset hierarchy and mapping semantics.

**Expected:** Banking assets are available for engineering publication.

---

## Scenario 2 — Register an External Application

### Steps

1. Remain signed in as administrator.
2. Navigate to External Applications in Settings.
3. Create a new External Application.
4. Assign it to the Banking Data Domain.
5. Provide a unique application name, such as `Banking Engineering E2E`.
6. Generate an authentication token.
7. Record its expiration and permitted scope.
8. Store the token securely for subsequent API tests.
9. Verify the External Application appears in the overview.
10. Verify the application is associated with Banking.

### Acceptance criteria

- [ ] Administrator can register an External Application.
- [ ] Application is assigned to Banking.
- [ ] Authentication token is generated.
- [ ] Token expiration is recorded.
- [ ] Application identity and domain scope persist.
- [ ] Token works against authorized API endpoints.
- [ ] Token is rejected when invalid.
- [ ] Token has no administrator privileges.

### Security requirements

Never print the complete token in:

- Screenshots.
- Test reports.
- Console output.
- API logs.
- Playwright traces.
- Committed test artifacts.

Store the token in a temporary secret fixture or environment variable.

Use a masked identifier for reporting.

**Expected:** An application-scoped token is available for Banking engineering operations.

---

## Scenario 3 — Discover Data Products using the application API

### Steps

Using the External Application token:

1. Call the Data Product discovery endpoint.
2. Inspect the returned JSON.
3. Confirm the response contains Data Products belonging to Banking.
4. Verify that overview responses contain product metadata but omit linked assets.
5. Request details for one accessible Data Product.
6. Verify that the detail response includes linked assets and applicable release evidence.
7. Attempt to retrieve a Data Product from a different domain.

### Acceptance criteria

- [ ] Authorized discovery succeeds.
- [ ] Responses are scoped to Banking.
- [ ] Overview includes IDs, names, descriptions, and ownership details.
- [ ] Overview excludes asset details.
- [ ] Detail endpoint returns linked assets.
- [ ] Published release details are available where applicable.
- [ ] Cross-domain access is rejected without disclosing protected details.
- [ ] Invalid or expired tokens are rejected.

**Expected:** External Applications can discover only authorized Data Products.

---

# 6. Negative API validation tests

## Scenario 4 — Validate incorrect engineering publication requests

Before submitting a valid Data Product, intentionally execute multiple invalid API requests.

Use the existing YAML example as the basis for payload construction.

Create a separate assertion and evidence record for every negative test.

### Validation matrix

| # | Invalid request | Expected behavior |
|---|---|---|
| V01 | Unknown asset qualified name | Reject with clear asset-not-found error |
| V02 | Asset belongs to another Data Domain | Reject with domain mismatch error |
| V03 | Asset type is not Table | Reject with unsupported asset type error |
| V04 | Asset already belongs to another Data Product family | Reject with asset ownership conflict |
| V05 | Unknown owner username | Reject with owner-not-found error |
| V06 | Unknown owner email | Reject with owner-not-found error |
| V07 | Missing both owner reference mechanisms | Reject with ownership validation error |
| V08 | Conflicting owner username and email | Reject according to the documented owner-reference rules |
| V09 | Invalid ODPS YAML | Reject with useful validation details |
| V10 | Missing mandatory product metadata | Reject with field-specific errors |
| V11 | Invalid semantic version | Reject with version validation error |
| V12 | Version lower than latest published release | Reject with version regression error |
| V13 | Duplicate asset references | Reject or normalize according to the documented contract |
| V14 | Unauthorized Data Domain specified | Reject with authorization error |
| V15 | Invalid or expired application token | Reject authentication |
| V16 | Missing required idempotency key | Reject with actionable error |
| V17 | Reuse idempotency key with different payload | Reject conflicting request |
| V18 | Attempt update of another application's unauthorized product | Reject authorization |
| V19 | Attempt initial publication before acknowledgement | Reject or leave unpublished, according to the API contract |
| V20 | Attempt an incompatible change as a minor revision | Reject with compatibility/versioning error |

### Qualified-name validation

Test using a nonexistent asset such as:

`dap_catalog://dap_it/technology_operations/technology_inventory/nonexistent_table`

The API must:

- Identify the invalid qualified name.
- Explain why publication cannot proceed.
- Return an appropriate client error.
- Avoid creating a partial Data Product.
- Avoid creating a publication release or baseline.

Also test a valid qualified name whose asset belongs to a different Data Domain.

### Asset reuse validation

Prepare an asset already linked to another published Data Product family.

Attempt to include it in the new product.

Expected result:

- Request rejected.
- Conflicting asset identified.
- Error explains that the asset belongs to another Data Product family.
- No unintended changes are persisted.

Reuse within the same family across major versions must remain supported.

Do not use unrelated existing products as disposable test fixtures.

### Owner validation

Test both supported ownership reference mechanisms:

- `owner_reference_kind: username`
- `owner_email_reference_kind` using the documented payload structure

Verify that username and email resolution identify existing users.

Do not assume both mechanisms can be provided simultaneously.

### Logical name validation

Verify that `logical_name` is preserved where supported but is not used to determine asset identity.

The qualified name must remain authoritative.

### User-friendly error requirements

Every rejected request must have:

- An appropriate HTTP 4xx status.
- A stable machine-readable error code where supported.
- A human-readable explanation.
- A field reference or affected identifier when appropriate.
- No internal stack trace.
- No sensitive database details.
- No partial publication side effects.

An HTTP 500 response to an ordinary invalid business request is a test failure.

### Example expected error structure

The actual API schema is authoritative, but error quality should be comparable to:

```json
{
  "code": "ASSET_NOT_FOUND",
  "message": "The asset could not be found in the Marketplace.",
  "field": "assets[0].qualified_name",
  "details": {
    "qualified_name": "example://missing_table"
  }
}
```

Do not change the API response format solely to match this example.

**Expected:** All invalid requests are rejected safely with understandable errors.

---

# 7. Valid publication and ownership workflow

## Scenario 5 — Create a valid Data Product ownership draft

### Steps

Using the External Application token:

1. Prepare a valid ODPS YAML payload.
2. Select at least two scanned Banking tables.
3. Use their exact qualified names.
4. Assign an existing proposed Data Product Owner.
5. Supply a unique idempotency key.
6. Submit the creation request.
7. Inspect the HTTP response.
8. Retrieve the created entry using the returned identifier.
9. Inspect its ownership and publication status.

### Acceptance criteria

- [ ] Request is accepted.
- [ ] HTTP status is `202 Accepted`.
- [ ] Response contains the ownership draft ID.
- [ ] Product identity is assigned by the backend.
- [ ] Backend derives domain from the application token.
- [ ] Product belongs to Banking.
- [ ] Proposed owner is resolved correctly.
- [ ] Linked assets are correct.
- [ ] Product is not yet published.
- [ ] No finalized publication release exists before acknowledgement.
- [ ] Repeating the same request with the same idempotency key does not create a duplicate.

### Important

Do not assume the initial `202` means publication succeeded.

It means the request was accepted and an ownership draft was created.

**Expected:** Valid ownership draft awaiting acknowledgement.

---

## Scenario 6 — Query the ownership status

### Steps

1. Retrieve the newly created Data Product using the application token.
2. Inspect its ownership status.
3. Inspect publication status.
4. Check whether a release and ODPS baseline exist.

### Acceptance criteria

- [ ] API returns the correct Data Product.
- [ ] Ownership is not acknowledged.
- [ ] Product remains unpublished.
- [ ] No finalized release has been generated.
- [ ] API response clearly identifies the required next action.
- [ ] Ownership status is machine-readable.

**Expected:** Awaiting owner acknowledgement.

---

## Scenario 7 — Owner acknowledges through the UI

### Steps

1. Open a separate Playwright browser session.
2. Sign in as the proposed Data Product Owner.
3. Navigate to the relevant ownership acknowledgement workflow.
4. Find the pending Data Product.
5. Inspect the proposed ownership and product details.
6. Acknowledge ownership.
7. Verify the UI confirms successful acknowledgement.
8. Verify the acknowledgement is persisted.

### Acceptance criteria

- [ ] Proposed owner can find the request.
- [ ] Correct Data Product is displayed.
- [ ] Ownership acknowledgement succeeds.
- [ ] Acknowledgement records the correct user.
- [ ] Timestamp and audit information are stored.
- [ ] Unrelated users cannot acknowledge the request.
- [ ] No duplicate acknowledgement is required.

**Expected:** Data Product ownership acknowledged.

Capture screenshots before and after acknowledgement.

---

## Scenario 8 — Engineer verifies acknowledgement and publishes v1.0.0

### Steps

Using the same External Application token:

1. Query the Data Product.
2. Verify that ownership acknowledgement is visible.
3. Inspect the acknowledged owner.
4. Invoke the documented `PUT /{id}` publication workflow.
5. Wait for publication completion.
6. Query the Data Product again.
7. Retrieve the generated ODPS YAML.
8. Retrieve publication baseline details.
9. Verify published asset schemas against Unity Catalog.

### Acceptance criteria

- [ ] API reports ownership acknowledged.
- [ ] Engineer can complete initial publication.
- [ ] Product status becomes Published.
- [ ] Version is `1.0.0`.
- [ ] ODPS YAML is generated.
- [ ] Publication baseline is created.
- [ ] YAML accurately represents all linked tables.
- [ ] Qualified names match source assets.
- [ ] Column names and data types match scanned metadata.
- [ ] Product origin identifies the engineering/API pathway.
- [ ] Owner acknowledgement evidence is preserved.
- [ ] No duplicate ownership acknowledgement is required.

### Baseline validation

Record:

- Product entry ID.
- Product family ID.
- Version.
- Release ID.
- Publication timestamp.
- YAML content hash.
- Baseline content hash.
- Linked assets.
- Ownership details.

**Expected:** Successfully published Data Product version `1.0.0`.

---

# 8. Engineering revision workflow

## Scenario 9 — Metadata-only update to v1.0.1

### Steps

Using the External Application token:

1. Retrieve the published Data Product.
2. Record its current description and release metadata.
3. Submit an update changing only the description.
4. Use the documented path-based update endpoint.
5. Complete the required publication action.
6. Retrieve the updated product.
7. Inspect the ODPS YAML and baseline.
8. Compare versions `1.0.0` and `1.0.1`.

### Acceptance criteria

- [ ] Description is updated.
- [ ] Version becomes `1.0.1`.
- [ ] Product remains Published.
- [ ] No ownership acknowledgement is required.
- [ ] Existing assets remain unchanged.
- [ ] YAML reflects the new description.
- [ ] Schema baseline remains logically equivalent.
- [ ] Previous release remains immutable.
- [ ] Publication audit history is correct.

**Expected:** Metadata-only update produces patch version `1.0.1`.

---

## Scenario 10 — Add a scanned table and publish v1.1.0

### Steps

1. Retrieve the existing Data Product through the API.
2. Identify an additional Banking table scanned in Scenario 1.
3. Verify that the table is not linked to another Data Product family.
4. Add the table to the linked assets.
5. Preserve all existing assets.
6. Publish the revision.
7. Query the updated Data Product.
8. Inspect YAML and baseline changes.

### Acceptance criteria

- [ ] New table is successfully added.
- [ ] Existing tables remain linked.
- [ ] Version becomes `1.1.0`.
- [ ] Product remains Published.
- [ ] No new acknowledgement is required.
- [ ] ODPS YAML contains the new table.
- [ ] Added table schema matches Unity Catalog.
- [ ] New baseline reflects the additional asset.
- [ ] Earlier baselines remain immutable.
- [ ] Version history is preserved.

**Expected:** Backward-compatible asset addition produces minor version `1.1.0`.

---

# 9. Application-triggered source scanning

## Scenario 11 — Add a new table to Unity Catalog

### Steps

1. Select the catalog/schema containing the product's existing assets.
2. Record its current table inventory.
3. Create one additional test table in Unity Catalog.
4. Use a unique table name.
5. Include several columns with representative data types.
6. Verify the table exists directly in Unity Catalog.
7. Confirm the table belongs to the namespace mapped to Banking.
8. Confirm the new table is not yet present in Marketplace.

### Acceptance criteria

- [ ] Table is created successfully.
- [ ] Table is visible through the Unity Catalog API.
- [ ] Qualified name is recorded.
- [ ] Column definitions are available.
- [ ] Table belongs to the Banking mapping scope.
- [ ] Marketplace has not yet ingested the new table.

**Expected:** Unity Catalog contains one new table awaiting ingestion.

---

## Scenario 12 — Trigger scanning using the External Application API

### Steps

Using the Banking External Application token:

1. Discover the authorized Source System or catalog scan target.
2. Submit a scan request for the catalog containing the new table.
3. Include the required idempotency key.
4. Record the returned scan request or job identifier.
5. Poll the documented status endpoint.
6. Wait for completion.
7. Retrieve scan results.
8. Query Marketplace assets.
9. Locate the new table.
10. Verify its metadata and Data Domain.

### Acceptance criteria

- [ ] External Application can submit an authorized scan.
- [ ] Scan request is persisted.
- [ ] Scan returns a trackable identifier.
- [ ] Polling reports meaningful progress and terminal status.
- [ ] Scan worker completes successfully.
- [ ] New table is discovered.
- [ ] Qualified name matches Unity Catalog.
- [ ] Column metadata matches the source.
- [ ] New asset belongs to Banking.
- [ ] Existing assets are not duplicated.
- [ ] Scan can be traced to the External Application identity.

### Authorization requirements

The application may scan only catalogs for which it has the required domain authorization.

Verify:

- All relevant namespaces within the requested scan scope belong to Banking, according to the application's scan authorization policy.
- Unauthorized catalog scans are rejected.
- A mixed-domain scan cannot bypass domain restrictions.
- The worker revalidates authorization at execution time.
- Revoked or expired application authorization cannot be used to execute an unauthorized queued scan.
- Provider-ID moves between catalogs do not bypass domain restrictions.
- Repeated submissions using the same idempotency key do not create duplicate jobs.
- Failure responses explain why a scan was rejected.

Run at least one deliberate cross-domain scan rejection test without modifying unauthorized data.

**Expected:** Application-scoped scan discovers the new Banking table while enforcing domain boundaries.

---

## Scenario 13 — Add the newly scanned table and publish v1.2.0

### Steps

1. Retrieve the published Data Product.
2. Query the newly scanned table.
3. Verify its qualified name and Data Domain.
4. Update the Data Product through the External Application API.
5. Add the new table.
6. Preserve all previously linked tables.
7. Publish the revision.
8. Retrieve updated product details.
9. Inspect version history, YAML, and baseline.

### Acceptance criteria

- [ ] Newly scanned asset is available through the API.
- [ ] Asset can be linked to the existing product.
- [ ] Existing linked assets are preserved.
- [ ] Version becomes `1.2.0`.
- [ ] Product remains Published.
- [ ] No new ownership acknowledgement is required.
- [ ] ODPS YAML includes the new table.
- [ ] Schema matches Unity Catalog.
- [ ] New publication baseline is created.
- [ ] Earlier releases remain immutable.

**Expected:** Data Product version `1.2.0` includes the newly created and scanned table.

---

# 10. Breaking-change detection

## Scenario 14 — Rename a published Unity Catalog table

### Steps

1. Select a table belonging to Data Product `1.2.0`.
2. Record its exact qualified name and schema.
3. Confirm the table appears in the published baseline.
4. Rename the table directly in Unity Catalog.
5. Verify the original name no longer exists.
6. Verify the new name exists.
7. Preserve the table's columns and data types where supported.
8. Record before-and-after metadata.

### Acceptance criteria

- [ ] Unity Catalog rename succeeds.
- [ ] Original qualified name is no longer available.
- [ ] New qualified name is visible.
- [ ] The renamed table can be identified.
- [ ] Published baseline still references the original contract.

**Expected:** The source system contains a breaking change relative to the published Data Product.

---

## Scenario 15 — Trigger scan and verify Broken status

### Steps

Using the External Application token:

1. Trigger a new scan of the affected catalog.
2. Record the scan request ID.
3. Wait for successful scan completion.
4. Retrieve scan results.
5. Verify the renamed table is discovered.
6. Query the affected Data Product.
7. Inspect its compatibility status.
8. Retrieve the relevant compatibility findings.
9. Inspect ODPS YAML and publication baseline.
10. Verify that no publication revision occurred.

### Acceptance criteria

- [ ] Scan request is authorized.
- [ ] Scan completes successfully.
- [ ] Renamed table is detected.
- [ ] Original qualified name is no longer considered valid.
- [ ] Product compatibility becomes Broken.
- [ ] API exposes the Broken state.
- [ ] Compatibility finding identifies the affected asset.
- [ ] Finding explains why the contract is broken.
- [ ] Data Product remains at version `1.2.0`.
- [ ] Published YAML remains unchanged.
- [ ] Publication baseline remains unchanged.
- [ ] No automatic major version is created.
- [ ] Product is not silently repaired.

### Important lifecycle distinction

The publication lifecycle and compatibility status may be separate.

A Data Product can remain Published at version `1.2.0` while its schema compatibility is Broken.

Validate both states independently.

**Expected:** The engineering API accurately reports that the published Data Product is broken following the source-system rename.

---

# 11. Additional authorization and reliability tests

In addition to the main lifecycle, test these critical engineering API behaviors.

## Token security

- Invalid token returns authentication failure.
- Expired token is rejected.
- Revoked token is rejected.
- Token cannot access another Data Domain.
- Token cannot perform administrator-only actions.
- Token cannot acknowledge ownership on behalf of the owner.
- Tokens are not leaked in API errors or logs.

## Idempotency

- Repeating a creation request does not create duplicate drafts.
- Reusing an idempotency key with changed content is rejected.
- Repeated authorized scan requests are handled according to the documented idempotency contract.
- Concurrent repeated requests do not create duplicate releases.
- Failed requests do not leave inconsistent publication state.

## Publication consistency

- Engineering releases are attributed to the External Application.
- Published versions are immutable.
- Every release has the correct ODPS YAML and baseline.
- Asset reuse restrictions are enforced.
- Semantic versioning rules are enforced.
- No update can silently remove published assets.
- No update can silently rename a published asset.
- A major version follows the documented family-successor rules.

## Auditability

Verify that audit evidence identifies:

- External Application.
- Operation performed.
- Affected Data Product.
- Timestamp.
- Relevant request or scan identifier.
- Publication version, if applicable.

The UI ownership acknowledgement must be attributed to the actual user, not the External Application.

---

# 12. Versioning acceptance matrix

| Operation | Expected version | Ownership acknowledgement | Expected compatibility |
|---|---|---|---|
| Create ownership draft | Not yet published | Pending | Not applicable |
| Owner acknowledges | Not yet published | Acknowledged | Not applicable |
| Initial publication | 1.0.0 | Complete | Healthy |
| Update description | 1.0.1 | Not required again | Healthy |
| Add existing scanned table | 1.1.0 | Not required again | Healthy |
| Scan newly created UC table | 1.1.0 | Not required again | Healthy |
| Add newly scanned table | 1.2.0 | Not required again | Healthy |
| Rename published table | 1.2.0 | Not required again | Pending next scan |
| Scan breaking change | 1.2.0 | Not required again | Broken |

All actual transitions must match the expected rules.

---

# 13. Playwright and pytest implementation

## Playwright coverage

Create or extend Playwright tests covering:

- Administrator sign-in.
- Source System configuration.
- Banking mapping rule.
- Asset discovery.
- External Application registration.
- Token-based API requests.
- Negative API validation.
- Ownership draft creation.
- Owner acknowledgement through the UI.
- Initial publication.
- Patch revision.
- Minor revisions.
- API-triggered scanning.
- Breaking-change detection.

Use Playwright APIRequestContext for authenticated engineering requests where appropriate.

Use separate browser contexts for administrator and Data Product Owner.

Avoid exposing authentication tokens in traces or screenshots.

## Pytest coverage

Inspect existing unit and integration tests.

Verify that all relevant validation rules have test coverage, particularly:

- Qualified-name resolution.
- Domain authorization.
- Table-only restriction.
- Username and email owner resolution.
- Asset family ownership.
- Version validation.
- Publication immutability.
- Idempotency.
- Domain-scoped scan authorization.
- Ownership acknowledgement rules.

Add missing tests where necessary.

Do not alter business behavior merely to satisfy the end-to-end tests.

## Test reliability

- Use stable selectors.
- Avoid hard-coded sleep statements.
- Wait for asynchronous scans.
- Use bounded polling with clear timeout errors.
- Preserve API request and response evidence with secrets redacted.
- Capture Playwright traces on failure.
- Record relevant backend logs.
- Make tests rerunnable where practical.
- Restore renamed Unity Catalog objects after collecting breaking-state evidence, without altering published release history.
- Keep the test outcome based on the observed Broken state before cleanup.

---

# 14. Evidence and reporting

Create a dedicated directory:

```text
test-results/
  engineering-data-product-e2e/
    <run-id>/
      report.md
      findings.md
      results.json
      screenshots/
      api/
      yaml/
      baselines/
      comparisons/
      logs/
      traces/
```

## Required evidence

Capture and preserve evidence for:

1. Banking Source System configuration.
2. Domain mapping rule.
3. Initial asset scan.
4. External Application registration.
5. Token authentication success.
6. Cross-domain authorization rejection.
7. Every negative API validation test.
8. Initial ownership draft response.
9. Unacknowledged ownership status.
10. UI ownership acknowledgement.
11. Acknowledged status returned by the API.
12. Initial publication `1.0.0`.
13. ODPS YAML and baseline.
14. Description revision `1.0.1`.
15. Asset addition `1.1.0`.
16. New Unity Catalog table.
17. Application-triggered scan.
18. Newly discovered table.
19. Asset addition `1.2.0`.
20. Unity Catalog table rename.
21. Breaking-change scan.
22. Broken Data Product status.
23. Final YAML and baseline integrity verification.

For API tests, record:

- HTTP method.
- Endpoint.
- Sanitized request payload.
- HTTP status.
- Sanitized response body.
- Expected versus actual result.
- Timestamp.
- Evidence path.

Never include complete tokens or credentials.

---

# 15. Final test report

Generate `report.md`.

## A. Executive summary

Include:

- Overall result: PASS / FAIL / BLOCKED.
- Number of scenarios executed.
- Number passed.
- Number failed.
- Number blocked.
- Number of negative validation tests.
- Number of validation tests passed.
- Number of P0/P1/P2/P3 findings.
- Final Data Product version.
- Final observed compatibility state.
- Whether the engineering pathway meets acceptance criteria.

## B. Scenario results

| # | Scenario | Expected result | Status |
|---|---|---|---|
| 1 | Unity Catalog and mapping | Assets correctly mapped | |
| 2 | External Application | Token registered | |
| 3 | Product discovery | Domain-scoped access | |
| 4 | Negative API tests | All invalid requests rejected | |
| 5 | Create ownership draft | HTTP 202 | |
| 6 | Query acknowledgement | Pending | |
| 7 | Owner acknowledges in UI | Acknowledged | |
| 8 | Initial publication | Published 1.0.0 | |
| 9 | Description update | Published 1.0.1 | |
| 10 | Add scanned table | Published 1.1.0 | |
| 11 | Create Unity Catalog table | Table exists | |
| 12 | API scan | New table discovered | |
| 13 | Add new table | Published 1.2.0 | |
| 14 | Rename UC table | Breaking change introduced | |
| 15 | Scan renamed table | Compatibility Broken | |

Use only:

- PASS
- FAIL
- BLOCKED
- NOT RUN

## C. API validation results

Provide a separate result for every validation case V01–V20.

Include expected and actual HTTP statuses, error messages, and side-effect verification.

## D. Asset reconciliation

Compare Unity Catalog and Marketplace inventories before and after each scan.

## E. Publication history

Show:

| Version | Operation | Assets | YAML valid | Baseline valid |
|---|---|---|---|---|
| 1.0.0 | Initial publication | | | |
| 1.0.1 | Description change | | | |
| 1.1.0 | Add table | | | |
| 1.2.0 | Add newly scanned table | | | |

## F. Compatibility findings

Explain:

- Which table was renamed.
- Original and new qualified names.
- How scanning detected the change.
- Which compatibility rule failed.
- Whether the API reported Broken correctly.
- Whether published YAML and baseline remained immutable.

## G. Defects and recommendations

Assign severity:

- P0 — Critical: Security bypass, data corruption, or publication integrity failure.
- P1 — High: Core engineering publication, validation, authorization, or scanning failure.
- P2 — Medium: Incorrect errors, inconsistent responses, incomplete evidence, or recoverable workflow issues.
- P3 — Low: Minor usability or presentation issues.

For each finding include reproduction instructions and evidence links.

## H. Evidence index

Provide links to all relevant artifacts.

## I. Final recommendation

Conclude whether the engineering publication pathway is ready for production based on this test's scope.

Do not claim full production readiness solely because this workflow passes.

---

# 16. Overall acceptance criteria

The test passes only if all the following requirements are satisfied.

### Source integration

- [ ] Unity Catalog registration and connectivity work.
- [ ] Banking mapping works correctly.
- [ ] Scanned tables match the source.
- [ ] Application-triggered scanning works.
- [ ] Domain authorization is enforced during scanning.

### External Application

- [ ] Application registration works.
- [ ] Token authentication works.
- [ ] Banking scope is enforced.
- [ ] Unauthorized operations are rejected.
- [ ] Engineering actions are auditable.

### API validation

- [ ] Invalid qualified names are rejected.
- [ ] Cross-domain assets are rejected.
- [ ] Non-table assets are rejected.
- [ ] Cross-family asset reuse is rejected.
- [ ] Unknown owners are rejected.
- [ ] Invalid versions are rejected.
- [ ] Invalid publication payloads are rejected.
- [ ] Errors are understandable and actionable.
- [ ] Rejected requests produce no unintended side effects.

### Ownership and publication

- [ ] Initial creation returns an ownership draft.
- [ ] Engineer can query pending acknowledgement.
- [ ] Owner can acknowledge in the UI.
- [ ] Engineer can query completed acknowledgement.
- [ ] Engineer can publish version `1.0.0`.
- [ ] ODPS YAML is correct.
- [ ] Published baseline is correct.

### Revision management

- [ ] Metadata-only update produces `1.0.1`.
- [ ] Adding a table produces `1.1.0`.
- [ ] Adding another table produces `1.2.0`.
- [ ] Subsequent revisions do not require new ownership acknowledgement.
- [ ] Published releases remain immutable.

### Breaking-change detection

- [ ] Table rename is discovered through scanning.
- [ ] Published Data Product becomes Broken.
- [ ] API returns the correct compatibility state.
- [ ] Compatibility finding identifies the affected table.
- [ ] Product version remains `1.2.0`.
- [ ] Published YAML and baseline remain unchanged.

### Evidence

- [ ] All scenarios are executed.
- [ ] All results are documented.
- [ ] Screenshots are available.
- [ ] API evidence is available.
- [ ] YAML and baseline comparisons are available.
- [ ] Findings are recorded.
- [ ] Final PASS/FAIL report is generated.

---

# 17. Execution instructions

**Execute the complete test from beginning to end.**

Follow this order:

1. Inspect the implementation and API contracts.
2. Start or restart the required services.
3. Verify Unity Catalog and Marketplace connectivity.
4. Implement or extend the automated tests.
5. Execute the administrative setup.
6. Execute negative API validation tests.
7. Execute ownership and initial publication.
8. Execute patch and minor revisions.
9. Execute application-triggered scanning.
10. Execute breaking-change detection.
11. Verify YAML and baseline immutability.
12. Collect all evidence.
13. Run relevant unit and integration tests.
14. Generate the final report.

### Important constraints

- Do not modify production business logic unless separately authorized.
- Do not bypass API validation.
- Do not use administrator authentication for engineering operations.
- Do not manually change database records to force a passing status.
- Do not delete unrelated data.
- Do not mark a scenario PASS without evidence.
- Do not suppress API errors.
- Do not treat HTTP 202 as proof of publication.
- Do not automatically repair the broken contract before recording the failure state.
- Do not reveal application tokens in reports.
- Do not stop at the first noncritical failure.

If an earlier failure blocks a dependent scenario, mark it BLOCKED and continue with independent tests.

Document any infrastructure restart or manual intervention.

## Final deliverable

Provide:

1. An overall PASS / FAIL / BLOCKED conclusion.
2. A table covering all 15 scenarios.
3. A separate validation matrix covering V01–V20.
4. Exact versions observed throughout the lifecycle.
5. Asset-count reconciliation results.
6. The final compatibility result.
7. All P0/P1/P2/P3 findings.
8. Links to screenshots, API responses, YAML files, baselines, logs, and traces.
9. A recommendation on readiness of the engineering publication pathway.

**Success means demonstrating that the engineering team can safely manage the complete Data Product lifecycle using an External Application token, while ownership, authorization, validation, versioning, and source compatibility are enforced by the Marketplace.**