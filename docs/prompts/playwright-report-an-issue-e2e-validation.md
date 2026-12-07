# GitHub Copilot Prompt: End-to-End Validation of "Report an issue"

## Objective

Perform a full end-to-end validation of the new **Report an issue** capability using Playwright.

The feature is available from these entity/detail levels:

1. Data Product
2. Business Term
3. Data Asset
4. Data Quality
5. Use Case
6. Glossary

Do not merely inspect the implementation or run superficial UI tests. Actually use each **Report an issue** flow through the browser, submit representative issues, validate the created records in the database, identify defects, fix them, and repeat the relevant tests until the complete flow works correctly.

The most important validation is that every reported issue is linked to the **correct entity type and exact entity key/ID** from which the issue was raised.

---

# 1. Start by understanding the implementation

Before testing, inspect the existing implementation to understand:

- frontend routes for all six entity types
- detail-page components
- Report an issue button/component
- issue-reporting popup/modal
- API calls used by the popup
- request/response models
- FastAPI endpoints involved
- SQLAlchemy models
- issue/entity relationship model
- database tables and foreign/reference keys
- existing test helpers and fixtures

Do not assume field names, table names, IDs, relationship names, or API paths. Determine them from the actual codebase.

Do not create a parallel implementation if reusable components already exist.

---

# 2. Test environment safety

Use the application's configured development/test environment.

Before creating records, identify a reliable marker for all E2E-created issues, for example a title prefix such as:

`[E2E Report Issue]`

Use a unique suffix where useful so records can be unambiguously found in the database.

Do not delete or modify existing representative seed/demo records simply to make the tests pass.

Do not use production systems or production data.

---

# 3. Test every Report an issue entry point

Using Playwright, test **Report an issue** from each of these pages:

- Data Product detail page
- Business Term detail page
- Data Asset detail page
- Data Quality detail page
- Use Case detail page
- Glossary detail page

For every entity type, select a real representative record already available in the local/test application.

Prefer records that contain enough meaningful information to create a realistic issue.

Do NOT use generic test content such as:

- Test issue
- Test description
- Foo
- Lorem ipsum
- Something is wrong

The submitted issue must make sense for the actual entity visible on screen.

---

# 4. First capture the source entity identity

Before clicking **Report an issue**, determine the exact source entity shown on the screen.

Capture enough information to validate the relationship later, including where available:

- entity type
- entity display name
- route/URL identifier
- frontend entity key
- API/backend ID
- UUID or primary key
- domain
- glossary or parent context

The exact fields depend on the existing implementation.

Do not assume the display name is the database key.

The purpose is to prove later that the issue is related to the exact record from which **Report an issue** was launched.

---

# 5. Validate the popup itself

For every entity type:

1. Navigate to the detail page.
2. Confirm **Report an issue** is visible.
3. Click the button.
4. Confirm the popup opens.
5. Verify that no console exception or failed frontend state prevents its use.
6. Verify the popup visually follows the existing Marketplace design.
7. Verify appropriate source/entity context is shown or carried by the form.
8. Verify mandatory fields are identifiable.
9. Verify controls, dropdowns, text areas, buttons, scrolling and closing behavior work.
10. Verify the popup is usable at the current Playwright viewport.

Also test any meaningful conditional controls currently implemented in the issue-reporting form.

Do not change the intended product design merely because the test is inconvenient.

---

# 6. Create realistic issue information from page context

For every source record, read the information visible on the page before filling the popup.

Generate representative issue information specific to that entity.

Use the entity name and its visible business/metadata context naturally in the reported issue.

## Data Product example pattern

If the Data Product concerns customer or policy information, create an issue that realistically relates to that product, for example incomplete mandatory attributes, stale product data, inconsistent output, unclear usage expectations, or another plausible problem supported by the page context.

## Business Term example pattern

Use a realistic semantic/governance issue, such as ambiguity in the definition, conflicting meaning, missing ownership, unclear calculation rules, or inconsistent use, but only where the actual term context makes this reasonable.

## Data Asset example pattern

Use a realistic metadata/technical-data issue related to the actual asset, such as missing metadata, schema-related concerns, refresh/timeliness concerns, lineage/context problems, or data-quality concerns that fit what is observable on screen.

## Data Quality example pattern

Create an issue based on the actual DQ rule/check/result shown. Use the real check name and visible result/context. Do not invent a failed condition if the screen shows the opposite.

## Use Case example pattern

Use the actual use case objective, data usage, business value, or linked products to formulate a realistic issue affecting the use case.

## Glossary example pattern

Use the actual glossary context to formulate a realistic governance/content issue such as missing coverage, unclear scope, or inconsistent glossary content where supported by what is visible.

Do not fabricate page facts. Base issue content on information available in the UI.

---

# 7. Fill and submit the full form

For each entity type, fill all mandatory Report an issue fields and any optional fields that are useful for producing a complete representative record.

Where the form contains fields such as these, populate them meaningfully:

- title / issue name
- description / problem statement
- observed outcome
- expected outcome
- business impact
- issue type
- severity
- domain
- source/entity relationship
- additional context

Use the actual fields that exist in the implementation. Do not add fields solely because they appear in this prompt.

Submit the issue through the normal UI.

Do not insert the issue directly into the database as a substitute for exercising the browser flow.

---

# 8. Validate successful submission in the UI

After submission, validate the behavior intended by the current implementation.

Where applicable verify:

- the modal closes successfully
- a success message/notification appears
- the page remains functional
- the issue appears in any relevant issue list or relationship section
- the newly created issue can be opened if the current application exposes that flow

Do not invent UI expectations that are not part of the existing application. Inspect the implementation to determine the intended result.

---

# 9. Validate the database after EVERY submission

This is mandatory.

After each issue is created through the browser, query the configured development/test database directly using the repository's existing database tooling or a safe database client available in the development environment.

Do not infer database correctness from an HTTP 200/201 response or from a success toast.

Locate the newly created issue using the unique E2E marker and verify the persisted values against the values submitted in the browser.

Validate all corresponding persisted fields supported by the implementation, including especially:

- issue primary key
- issue name/title
- description/problem
- issue type
- severity
- status
- domain key/ID
- creator/reporter where applicable
- created timestamp presence
- source entity type
- source entity key/ID
- relationship/reference records
- any affected-entity table
- any polymorphic entity key/type columns

The persisted text should correspond to what was entered through the popup. Do not accept truncated, swapped, silently dropped, incorrectly mapped, or overwritten values unless truncation/transformation is explicitly intended by the model.

---

# 10. Critical relationship/key validation

The most important part of this task is validating the entity relation for all six types.

For each reported issue, prove that the database relationship points to the exact source record used in the Playwright test.

Validate independently:

## Data Product

`reported issue -> exact Data Product key/ID`

The stored value must be the actual Data Product identifier expected by the backend/database model, not accidentally:

- the display name
- domain ID
- product type ID
- another product's ID
- route slug when a UUID is required

## Business Term

`reported issue -> exact Business Term key/ID`

Pay particular attention to confusion between:

- business term ID
- glossary ID
- parent term ID
- term name

## Data Asset

`reported issue -> exact Data Asset key/ID`

Validate against the actual asset record and not an asset type, source system, dataset name, or related parent key unless that is explicitly the designed relationship.

## Data Quality

`reported issue -> exact Data Quality entity/check/result key used by the implementation`

Inspect the model carefully because DQ pages may expose several identifiers, such as a check, definition, execution/result, product or asset.

Prove that Report an issue uses the intended DQ identifier.

## Use Case

`reported issue -> exact Use Case key/ID`

Do not confuse the Use Case key with IDs of linked Data Products, domains or owners.

## Glossary

`reported issue -> exact Glossary key/ID`

Do not accidentally store a Business Term ID when the issue was raised at Glossary level.

---

# 11. Build a validation matrix during the test

Maintain test output/results equivalent to:

| Entity type | Source entity | Source key | Popup opened | Submitted | Issue ID | Stored entity type | Stored entity key | Fields correct | Result |
|---|---|---|---|---|---|---|---|---|---|
| Data Product | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| Business Term | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| Data Asset | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| Data Quality | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| Use Case | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| Glossary | ... | ... | ... | ... | ... | ... | ... | ... | ... |

This can be produced by the automated test/reporting layer rather than manually maintained.

A test does not pass unless both UI submission and database verification pass.

---

# 12. Detect cross-entity mapping defects

Specifically check for copy/paste or shared-component problems where one entity type might accidentally use another entity type's key.

Examples of failures to detect:

- Business Term passes `glossary.id`
- Glossary passes a term ID
- Data Product passes a domain ID
- Data Asset passes source-system ID
- Use Case passes a linked Data Product ID
- Data Quality passes Data Product ID while the model expects a DQ check/result ID
- route parameter is passed instead of the actual database identifier
- frontend sends an identifier under the wrong request field
- backend maps two different entity types to the same relationship discriminator
- entity type is correct but entity ID is stale from a previously opened modal

Also test opening/closing Report an issue on more than one entity consecutively to detect stale component state.

---

# 13. Validate payloads where useful

Use Playwright network inspection where helpful to inspect the issue creation request.

Compare four things:

1. source entity shown in browser
2. API request payload
3. API response
4. database record/relationship

These must all describe the same entity relationship.

If something differs, determine exactly where the mapping becomes incorrect.

---

# 14. Correct all defects encountered

This is not a report-only task.

If a defect is found:

1. determine the root cause
2. correct the implementation
3. keep the fix as small and consistent with the existing architecture as possible
4. avoid unrelated refactoring
5. rerun the failed Playwright scenario
6. rerun database verification
7. run relevant regression tests

Potential fixes may involve frontend components, type definitions, API payload mapping, backend schemas/routes/services/models or relationship handling if the existing flow is actually incorrect.

Database migrations should only be introduced if a genuine structural defect makes one unavoidable. Do not create migrations merely to make a test easier.

Do not weaken assertions to accommodate a defect.

---

# 15. Add automated regression coverage

Where the repository has an established Playwright test suite, add maintainable automated tests for these scenarios.

Prefer shared helpers for common behavior, but preserve entity-specific assertions for keys and relationship types.

Tests should make failures diagnostically useful. A relationship failure should show at least:

- entity type
- expected source key
- actual stored source key
- created issue identifier when available

Do not create six nearly identical large tests if the project conventions support a clean parameterized approach.

However, do not over-generalize away the entity-specific validation.

---

# 16. Database validation must be deterministic

Do not validate by querying "the latest issue".

Identify each test-created issue using a unique marker generated for the specific test run and/or the ID returned by the application.

This prevents false positives if several issues exist in the database.

When relationship data lives in separate tables, join/query those tables explicitly.

When UUIDs and numeric IDs coexist, compare the identifier actually defined by the relationship model.

---

# 17. Run a final clean end-to-end pass

After fixes, run all six flows again from the browser:

1. Data Product -> Report an issue -> submit -> DB verify
2. Business Term -> Report an issue -> submit -> DB verify
3. Data Asset -> Report an issue -> submit -> DB verify
4. Data Quality -> Report an issue -> submit -> DB verify
5. Use Case -> Report an issue -> submit -> DB verify
6. Glossary -> Report an issue -> submit -> DB verify

Also perform a stale-state regression check by opening Report an issue for one entity, closing it, navigating to another entity/type and opening the popup again. Confirm the second entity's identifiers and content are used.

The task is not complete if any flow is only partially validated.

---

# 18. Final validation report

At completion, provide a concise report containing:

## Tested entities

For each of the six entity types provide:

- entity used
- exact source identifier/key used by the relationship
- created issue ID
- persisted entity type
- persisted entity key
- database verification result
- PASS / FAIL

## Defects found

For every defect:

- symptom
- root cause
- files/components changed
- correction made
- regression validation performed

## Final status

Explicitly state whether all six flows now pass:

**UI -> API -> database -> correct source entity relationship**

Do not report success merely because Playwright completed without an exception.

---

# Acceptance criteria

The task is complete only when:

- all six Report an issue buttons have been exercised using Playwright
- every popup opens and is usable
- representative, entity-specific issue information is entered based on actual page content
- every issue is submitted through the real UI
- every created issue is independently found in the database
- persisted form values match the submitted values
- Data Product issues reference the correct Data Product key
- Business Term issues reference the correct Business Term key
- Data Asset issues reference the correct Data Asset key
- Data Quality issues reference the correct intended DQ key
- Use Case issues reference the correct Use Case key
- Glossary issues reference the correct Glossary key
- entity type/discriminator values are correct
- no stale entity ID is reused between modal invocations
- UI, API payload and database references agree
- defects encountered during testing are corrected rather than ignored
- relevant tests are rerun after corrections
- regression coverage is added where consistent with the repository's test structure
- all six final end-to-end scenarios pass
- a concise final validation matrix/report is produced

Be rigorous. The goal is not to demonstrate that the modal can open. The goal is to prove that **Report an issue works correctly end to end for every supported Marketplace entity type and persists the correct entity relationship and issue information in the database.**
