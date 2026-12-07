# End-to-end Data Use Contract risk, approval, and Unity Catalog deployment test

Run the full workflow with Playwright against a real Marketplace UI, API, and Unity Catalog. Drive business actions through the browser. Use read-only APIs to verify persisted records and deployment evidence. When a failure is within scope, diagnose it, fix the cause, and rerun from setup with fresh fixtures until the workflow passes. Record failed attempts and any blockers. A successful retry must cover the full workflow.

## 1. Select the environment and prepare fixtures

- For a local run, use the local Marketplace and Unity Catalog services. Discover their configured URLs. For a development or test server, use the supplied Marketplace and Unity Catalog endpoints and approved test accounts. Confirm the environment is non-production before making changes. Keep all mutations scoped to test fixtures and redact credentials from evidence.
- Verify that the deployment worker is active and Marketplace has the migration that adds the Data Use Contract `request_risk` column. Use a distinct administrator, requester, Owner A, and Owner B. Give each actor the permissions needed for their step.
- Pick a Data Domain, sharing scenario, and four distinct requestable physical tables discovered from Unity Catalog. Use a unique run identifier. Choose a Confidential or Highly Confidential column on Product A to exclude and a different sensitive column on Product B that supports approved full redaction. Ensure the rest of the final included output resolves to Public or Internal. This includes classifications inherited from tables or products. Identify a separate column each owner can later exclude. If the fixtures support it, also identify one effectively Unclassified column for the Medium check.
- As administrator, verify or configure both the within-domain and cross-domain Marketplace catalogs for the Source registrations and requesting domain. Record the selected catalog for the scenario. All requested sources must resolve to the same Unity Catalog endpoint and deployment catalog.

**PASS criteria.** The chosen environment, actor IDs, domain, four qualified source table names, effective classifications, both catalog assignments, and expected deployment destination are recorded. The setup provides a predictable High-to-Low path. [Local deployment setup](../data-use-contract-owner-workflow.md#unity-catalog-view-deployment)

## 2. Publish both products and create the Use Case Activity

1. Create and publish Product A with two of the four tables and Owner A. Publish Product B with the other two tables and Owner B. Complete any required ownership acknowledgement. Verify the published status, release version, and linked table identities for each product. Download both release YAML files.
2. As the requester, create a Use Case with a name, description, business objective, owner, and domain. Add a Use Case Activity under it. Record both IDs and capture the Activity on the Use Case page.

**PASS criteria.** Two products are Published, each has exactly two intended physical outputs and a different acknowledged owner, and the recorded Activity belongs to the new Use Case.

## 3. Submit the request and verify the live risk score

1. Start a Data Product request. Select both products, the new Use Case, and its Activity. Enter a planned start date, purpose, and justification. Continue to **Review requested data** and verify that all four tables are visible across the two products.
2. Leave both sensitive columns included and unmasked. Verify **High** in the right-hand **Request risk** card. Open Product B’s table and apply the approved full-redaction mask to its sensitive column. Verify the rating stays **High** while Product A’s sensitive column is still exposed.
3. Exclude Product A’s sensitive column while leaving its table included. Verify the score drops to **Low** once all remaining output is Public, Internal, or fully redacted. If the optional Unclassified column is available, include it to verify **Medium** and then exclude it to return to **Low**. Capture each exercised rating and its explanation with an expanded table visible.
4. Submit the request. On the contract overview, confirm both owner decisions are pending. Open and download YAML revision 1. Verify the Activity ID, both product IDs, all four table bindings, the exclusion, and the approved mask ID, version, and parameters. Check the effective access projection for the excluded column. The descriptive schema can still list it. Read the contract through the API after a fresh load and verify `request_risk` is `low`.

**PASS criteria.** The score updates immediately without leaving the review page, and excluding the last unmasked sensitive column lowers the rating for the intended fixture. Revision 1 records the requested restrictions and the server persists the expected request risk. No contract schema exists before approval. Record the optional Medium check separately.

## 4. Approve as the two Product Owners

1. As Owner A, open the approval task. Verify that the editable scope contains exactly Product A’s two tables and that the requester’s exclusion is prefilled. Exclude the additional column, enter the reason, and approve. Download YAML revision 2.
2. Compare revisions 1 and 2. Verify the additional exclusion and reason, confirm the effective projection omits the newly excluded column, and confirm Product B’s scope stays the same. Owner B must still be pending, and the deployment schema must still be absent.
3. As Owner B, open the approval task. Verify that the editable scope contains exactly Product B’s two tables and the requester’s mask is prefilled with the saved configuration. Exclude the additional column, enter the reason, and approve. Download YAML revision 3.
4. Compare revisions 2 and 3. Verify Owner B’s exclusion, the saved mask, and all prior exclusions. Check that both decisions are approved, revision 3 is effective, and earlier YAMLs still match their original downloads. Verify that the stored request risk still describes the original submission.

**PASS criteria.** Each owner reviews only their two editable tables and sees the requester’s decisions prefilled. Each approval creates the expected YAML change. Previous decisions and immutable revisions are preserved, and deployment waits for the final approval.

## 5. Verify automatic deployment

1. Wait for the worker to mark the contract **Implemented** within a recorded timeout. Verify the implemented revision equals the effective revision.
2. In the assigned Marketplace catalog, find `duc__<use_case_name>__<activity_name>` (with the Activity ID appended in case of a naming collision). Cross-check the schema's Use Case and Activity markers. Verify exactly four `vw_<table_name>_<duc_id>` views for this contract, one for each approved product and table pair. Compare each view’s physical dependency, contract and revision markers, output columns, and stored SQL to the effective YAML.
3. Verify the view definitions omit the three excluded columns from their respective outputs and apply full redaction to the masked column. If a compatible SQL engine is available, query the views and verify the returned column names and redacted values. If access is limited to the Unity Catalog metadata API, verify deployment and stored definitions there and mark SQL execution separately as NOT RUN or BLOCKED with the reason.

**PASS criteria.** The final approval triggers deployment without manual provisioning, the intended catalog contains the one dedicated schema, and all four view definitions match the approved scope. SQL execution receives its own result.

## 6. Capture evidence and report results

Store Playwright screenshots, release and revision YAML, revision comparisons, deployment metadata and view definitions, and `report.md` under `test-results/<run-id>/`. Capture both administrator assignments, both published products, the Activity, the changing risk card, both prefilled owner reviews, the implemented contract overview, and the deployed view inventory. Preserve the successful test records for inspection in the authorized environment.

Report the environment, commands executed, fixture IDs, expected catalog, actual catalog and schema, what changed during retries, and the number of scenarios passed, failed, blocked, or not run. Use **PASS** only for an executed scenario with evidence meeting its criteria. Use **FAIL** for observed mismatches, **BLOCKED** when a required prerequisite is unavailable, and **NOT RUN** for an optional check that was not attempted. The overall result is PASS only when every required scenario passes.

| Scenario | Expected result | Actual result | Status | Evidence |
| --- | --- | --- | --- | --- |
| Environment and admin setup | Safe target and both catalog assignments verified | | | |
| Publication and Activity setup | Two owners, four tables, one Use Case Activity | | | |
| Request and risk | High falls to Low and the request stores Low | | | |
| Medium risk check (optional) | Unclassified output produces Medium | | | |
| Owner A | Two tables, prefilled exclusion, and verified revision 2 | | | |
| Owner B | Two tables, prefilled mask, and verified effective revision 3 | | | |
| Automatic deployment | One dedicated schema with four matching views | | | |
| SQL execution (when available) | Queries confirm projected columns and redacted values | | | |
