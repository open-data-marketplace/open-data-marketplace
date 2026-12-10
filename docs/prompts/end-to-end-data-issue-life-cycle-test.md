# GitHub Copilot Prompt: Full End-to-End Data Issue Lifecycle Validation

## Objective

Perform a complete end-to-end implementation validation of the Data Issue lifecycle using Playwright, the real frontend, the real API layer, and the configured development/test database.

The lifecycle must work completely through these statuses, in this exact order:

```text
NEW
  -> TRIAGE
  -> PLANNED
  -> IN_PROGRESS
  -> VERIFICATION
  -> CLOSED
```

This is **not** a frontend-only test anymore.

The goal is to prove that a user can create/use a representative Data Issue and walk it through the complete lifecycle from `NEW` to `CLOSED`, with all information entered in the dialogs correctly persisted and returned by the backend.

If defects, missing endpoints, incorrect payload mappings, missing database attributes, broken transitions, or inconsistent dialog implementations are encountered, **fix them as part of this task** and rerun the affected scenarios.

Use Playwright for the browser workflow and direct database inspection for persistence validation.

Do not weaken tests to accommodate defects.

---

# 1. Lifecycle to validate

Validate this complete state machine:

```text
NEW
  -> TRIAGE
  -> PLANNED
  -> IN_PROGRESS
  -> VERIFICATION
  -> CLOSED
```

Also validate the negative verification path where practical:

```text
VERIFICATION
  -> IN_PROGRESS
```

when verification fails and the issue must return to remediation.

Then confirm the issue can subsequently return to Verification and successfully reach `CLOSED`.

---

# 2. Understand the current implementation first

Before changing code, inspect the repository and determine the actual implementation for:

- Data Issue model
- issue status enum/state representation
- SQLAlchemy models
- Pydantic request/response models
- Alembic migrations
- FastAPI issue endpoints
- issue service/repository layer
- frontend issue types/interfaces
- Data Quality Issue detail page
- status action/button logic
- `TriageDialog`
- `PlanningDialog`
- `InProgressDialog`
- `VerificationDialog`
- issue refresh/query logic
- remediation action implementation
- evidence implementation
- audit/history/status transition implementation if present
- Playwright test infrastructure
- test/development database access

Do not assume names or API paths from this prompt if the repository already uses different internal names.

Use the user-facing terminology and field names specified below, while respecting existing architectural conventions.

---

# 3. Test environment and test record

Use the configured non-production development/test environment.

Create or select one representative issue that can safely be walked through the complete lifecycle.

Use a unique E2E marker such as:

```text
[E2E Lifecycle <unique-id>]
```

The marker must allow the issue to be located deterministically through both the API and database.

Do not identify the record merely as "the latest issue".

Use realistic representative issue content based on the Marketplace seed/demo data. Do not use meaningless content such as `foo`, `test`, or `lorem ipsum`.

Example issue theme if suitable for available data:

> Inconsistent or missing treaty identifiers affect validation of reinsurance recovery information.

Adapt the content to the actual source entity used by the test.

---

# 4. Establish baseline persistence

Before beginning lifecycle transitions, identify the issue record in the database and record:

- issue ID / UUID / key
- current status
- title/name
- description/problem
- source/affected entity type
- source/affected entity key
- data domain
- severity
- priority if already present
- reporter/creator where present
- created timestamp

Use the actual schema.

This becomes the baseline against which later updates are validated.

---

# 5. NEW state

Start with an issue in:

```text
NEW
```

Using Playwright, open the issue detail page.

Validate:

- the status displayed in the UI is NEW
- the correct detail page loads
- the correct issue/entity relationship is shown
- the expected action for beginning triage is available
- existing issue information agrees with the API and database

Capture a screenshot for diagnostic purposes using the repository's existing test-output conventions.

Do not change the issue directly in the database to advance the lifecycle.

All lifecycle movement must happen through the application's UI/API flow.

---

# 6. NEW -> TRIAGE

Open the previously implemented Triage dialog from the UI.

Use the actual trigger currently implemented, for example **Start triage**.

Validate that `TriageDialog` is visually and functionally consistent with the design established earlier:

- large modal
- dark overlay
- single-step form
- no Intake / Refinement / Validation wizard
- left form area
- right contextual sidebar
- Marketplace typography and colors
- consistent labels, inputs and footer

## Triage fields

Validate and populate the implemented triage fields, including where present:

- Is this a data quality issue?
- What type of issue is this? when applicable
- Issue type
- Is this a new issue?
- Related to existing issue when applicable
- Brief description of the issue
- Affected data domain
- Affected data product / entity
- Observed outcome
- Expected outcome
- Business impact
- Severity
- Responsible data domain
- Suggested responsible person / responsible owner
- Supporting evidence where supported

Use representative values based on the issue/source data.

Do not submit generic placeholder information.

## Persist triage

The lifecycle is now expected to work end to end, so connect/fix the backend persistence if it is still missing.

After triage submission:

1. capture the outgoing API request
2. validate the request payload
3. validate the response
4. refresh/reload the issue
5. query the database directly
6. prove all intended triage information persisted correctly

Validate the resulting status according to the actual lifecycle implementation. The workflow must consistently represent completion of triage and progression toward planning.

If the existing API/database cannot store required triage information:

- add the necessary schema/model attributes
- create a proper Alembic migration
- update Pydantic schemas
- update service/repository mapping
- update API responses
- update frontend types and API mapping

Do this only for genuine lifecycle data requirements.

Do not store important structured lifecycle information in arbitrary JSON or notes merely to avoid a proper schema change unless the existing architecture deliberately uses that model.

---

# 7. Triage -> PLANNED

From the appropriate post-triage state, click the Planning action and open:

```text
PlanningDialog
```

Validate the dialog against the design established earlier.

## Planning fields

Populate and persist:

- Remediation approach
- Responsible domain
- Responsible owner
- Responsible team, if used
- Priority
- Target resolution date
- Remediation actions
- Dependencies / blockers
- Dependency/blocker description when applicable
- Planning notes

### Remediation actions

Create at least two representative remediation actions.

For each action validate persistence of the implemented fields, such as:

- Action
- Owner
- Target date
- completion state if represented

Use realistic actions related to the issue.

Example pattern:

1. Correct the identifier mapping in the affected data flow.
2. Re-run the related DQ validation against the affected records.

Use actual issue context rather than blindly copying these examples.

## Save for Planned

The Planning dialog primary action must be:

**Save for Planned**

Submitting it must result in:

```text
PLANNED
```

Validate through:

- Playwright/UI
- API request and response
- refreshed issue API/read model
- direct database query

Prove that all planning fields were persisted accurately.

Verify that no triage information was unintentionally lost or overwritten.

---

# 8. PLANNED -> IN_PROGRESS

In the PLANNED state, test the simple execution-start flow.

Click the current action that opens:

```text
InProgressDialog
```

The trigger may currently be labelled **Start in progress** per the frontend implementation.

Validate that the dialog remains intentionally simple and read-only.

It must show the planning summary using the established field names:

- Responsible owner
- Target resolution date
- Priority
- Remediation actions

There must be no duplicate planning form.

The primary action must be:

**Start remediation**

On confirmation, connect/fix the backend transition so the issue moves to:

```text
IN_PROGRESS
```

Validate:

- API transition request
- response status/data
- issue detail status after refresh
- database status
- start/remediation timestamp if the domain model includes one
- audit/history entry if the application has status history

Do not require users to re-enter Planning fields.

Confirm all previously captured Planning information remains intact.

---

# 9. IN_PROGRESS remediation execution

Validate the issue can actually represent remediation work before Verification.

Inspect the existing application behavior for remediation actions.

If remediation actions support completion, use the normal UI to mark the representative actions completed before requesting Verification.

Validate action completion through UI, API and database.

If the lifecycle requires all remediation actions to be complete before Verification, enforce that rule consistently in both UI and backend.

Do not invent this rule if the actual product design deliberately allows partial completion. Align with the existing repository/domain implementation and keep behavior internally consistent.

Ensure the issue still retains:

- Remediation approach
- Responsible domain
- Responsible owner
- Priority
- Target resolution date
- remediation actions
- dependency/blocker information
- planning notes

---

# 10. IN_PROGRESS -> VERIFICATION

Use the lifecycle action **Verification** to open:

```text
VerificationDialog
```

Validate the dialog against the design established earlier:

- Verify resolution title
- left verification form
- right contextual sidebar
- Issue summary
- Acceptance criteria
- Remediation actions
- Expected outcome
- consistent overlay, typography, layout, cards and buttons

## Verification fields

Populate and persist:

- Verification result
- Verification method
- Verification notes
- Verification evidence where supported
- Additional comments

Use the established values for Verification method:

- Data quality check
- Data comparison
- Manual validation
- Business validation
- Technical validation
- Other

For the successful lifecycle path, use:

```text
Verification result = Passed
```

Use representative notes that explicitly relate to the issue and expected outcome.

Example pattern:

> Re-ran the relevant completeness and consistency checks against the affected records. Results are within the expected thresholds and the affected identifiers now reconcile with the agreed outcome.

Adapt this to actual issue context.

---

# 11. Verification persistence and VERIFICATION status

The lifecycle includes the explicit state:

```text
VERIFICATION
```

Ensure the application's state model can represent this status correctly.

If the existing implementation jumps directly from IN_PROGRESS to CLOSED when opening/submitting Verification, correct the lifecycle so the explicit VERIFICATION state is represented appropriately.

The exact moment at which the issue enters VERIFICATION should be consistent with the application's interaction model, but it must be observable and persisted as a real lifecycle state.

Validate:

- frontend status
- API representation
- database status
- verification data persistence

Do not leave the VERIFICATION state as frontend-only if the target lifecycle explicitly defines it as a status.

---

# 12. VERIFICATION -> CLOSED successful path

With:

```text
Verification result = Passed
```

use the primary action:

**Verify and resolve**

The backend must persist the verification information and transition the issue to:

```text
CLOSED
```

Validate the final state through:

1. Playwright UI
2. issue detail refresh
3. issue GET/read endpoint
4. direct database query
5. status/audit history if implemented

Validate persisted verification data including fields implemented by the final model, for example:

- Verification result
- Verification method
- Verification notes
- Additional comments
- verifier / verified by if captured by the application
- verification timestamp if implemented
- verification evidence metadata if evidence persistence exists

Do not fabricate identity/timestamps in tests. Validate what the actual backend records.

---

# 13. CLOSED state validation

Once CLOSED, verify that the issue detail page presents a coherent read-only history of the lifecycle.

Validate that information from previous phases remains available and correct:

## Original/New issue

- issue identity
- source/affected entity
- initial description

## Triage

- classification
- Issue type
- Expected outcome
- Business impact
- Severity
- ownership/domain information

## Planning

- Remediation approach
- Responsible owner
- Responsible domain
- Priority
- Target resolution date
- remediation actions
- blockers/dependencies
- Planning notes

## Verification

- Verification result
- Verification method
- Verification notes
- Additional comments
- evidence where persisted

The issue must not lose earlier lifecycle information as later dialogs update it.

---

# 14. Negative path: failed verification

In addition to the successful lifecycle, validate the failed verification path using a separate issue or safely repeatable test fixture.

Walk the issue to VERIFICATION and select:

```text
Verification result = Failed
```

The primary action must become:

**Return to remediation**

Supply meaningful Verification notes describing why verification failed.

Submit through the UI.

Validate that the issue returns to:

```text
IN_PROGRESS
```

Validate through UI, API and database.

Ensure:

- the Planning information is preserved
- remediation actions are preserved
- the failed verification attempt is not silently lost if the domain model supports verification history/audit
- the user can continue remediation
- the issue can later re-enter VERIFICATION
- a subsequent Passed result can transition it to CLOSED

If verification attempts/history are required to avoid overwriting important audit data, implement the minimum clean data model needed and add an Alembic migration.

---

# 15. Status transition rules

Inspect and centralize status transition validation if it is currently scattered or missing.

The backend must reject invalid transitions rather than relying only on hidden frontend buttons.

At minimum validate the intended lifecycle transitions:

```text
NEW -> TRIAGE
TRIAGE -> PLANNED
PLANNED -> IN_PROGRESS
IN_PROGRESS -> VERIFICATION
VERIFICATION -> CLOSED
VERIFICATION -> IN_PROGRESS   # failed verification
```

Test representative invalid transitions directly against the API, for example:

```text
NEW -> CLOSED
PLANNED -> CLOSED
NEW -> IN_PROGRESS
```

They must fail with an appropriate client error according to existing API conventions.

Do not over-engineer a new state-machine framework if a clear service-level transition validator fits the existing architecture.

---

# 16. Database/schema review

During the E2E test, identify any lifecycle data that exists only in temporary frontend state or is dropped by the API.

Where required for a fully working lifecycle, add well-named database attributes/relationships.

Potential areas to inspect include:

- triage classification
- Issue type
- Expected outcome
- Business impact
- Responsible domain
- Responsible owner
- Remediation approach
- Responsible team
- Priority
- Target resolution date
- Dependencies / blockers
- Planning notes
- remediation actions
- action owner
- action target date
- action completion state/date
- Verification result
- Verification method
- Verification notes
- Verification comments
- verification timestamp/user
- lifecycle/status history

This is an inspection checklist, not an instruction to add every field blindly.

Only add attributes genuinely required by the implemented dialogs and lifecycle.

For database changes:

1. update SQLAlchemy model(s)
2. create proper Alembic migration(s)
3. update Pydantic request/response schemas
4. update repository/service mapping
5. update endpoints
6. update frontend API types
7. update dialog payload mapping
8. add/update automated tests
9. verify migration upgrades cleanly against the configured development/test database

Do not manually alter the database schema outside migrations.

---

# 17. API consistency

Review the API design across all lifecycle dialogs.

Avoid six unrelated one-off payload conventions if the existing architecture can cleanly support consistent lifecycle operations.

Ensure:

- field names are consistent between frontend and backend
- enum values are consistent
- dates have one established representation
- null/optional behavior is explicit
- validation errors are useful
- transition errors are explicit
- response models return the saved information needed to refresh the page
- IDs/foreign keys use the correct entity identifiers

Fix missing or incorrect API behavior encountered during testing.

Do not introduce incompatible breaking changes where a backward-compatible correction is practical.

---

# 18. Dialog consistency review

As part of the E2E walkthrough, visually compare all workflow dialogs discussed and implemented in this feature:

## TriageDialog

Purpose:

> Understand and classify the issue.

## PlanningDialog

Purpose:

> Define how the issue will be resolved, who is responsible and when resolution is expected.

## InProgressDialog

Purpose:

> Confirm the start of execution of the agreed remediation plan.

## VerificationDialog

Purpose:

> Confirm whether remediation solved the problem and achieved the agreed outcome.

Ensure visual consistency across all dialogs for:

- overlay darkness
- border radius
- shadow
- header spacing
- icon treatment
- heading hierarchy
- supporting text
- label typography
- input/select heights
- textarea styling
- required-field marker
- character counter styling
- sidebar background
- context-card styling
- buttons
- primary teal color
- secondary actions
- footer height/separator
- X/close control
- validation messages
- responsive behavior

Keep intentional differences:

- Triage is a substantive form.
- Planning is a substantive form plus remediation actions.
- InProgressDialog is a small read-only confirmation dialog.
- Verification is a substantive verification form with read-only resolution context.

Do not make InProgressDialog unnecessarily large just for visual uniformity.

---

# 19. Playwright test implementation

Add maintainable Playwright regression coverage for the complete lifecycle.

Prefer a test structure similar to:

```text
create/open NEW issue
  -> complete triage
  -> assert TRIAGE data/state
  -> complete planning
  -> assert PLANNED
  -> start remediation
  -> assert IN_PROGRESS
  -> complete remediation actions as required
  -> open verification
  -> assert VERIFICATION
  -> verify Passed
  -> assert CLOSED
```

Create reusable Playwright helpers for repetitive dialog mechanics where appropriate, for example:

- `openTriageDialog`
- `fillTriage`
- `openPlanningDialog`
- `fillPlanning`
- `startRemediation`
- `openVerificationDialog`
- `fillVerification`

Do not hide important lifecycle assertions inside overly generic helpers.

Each transition must have explicit status assertions.

---

# 20. Validate browser -> API -> database on every transition

For every lifecycle transition, compare:

1. values shown/entered in the browser
2. outgoing API payload
3. API response
4. refreshed frontend state
5. persisted database values

The lifecycle does not pass if only the UI changes.

Use deterministic lookups based on the test issue ID/unique marker.

Validate specifically:

| Transition | Required validation |
|---|---|
| NEW -> TRIAGE | Triage data reaches backend and database correctly |
| TRIAGE -> PLANNED | Planning data and remediation actions persist |
| PLANNED -> IN_PROGRESS | Status transition persists without losing planning data |
| IN_PROGRESS -> VERIFICATION | Verification state is represented and previous data remains intact |
| VERIFICATION -> CLOSED | Verification result persists and final status is CLOSED |
| VERIFICATION -> IN_PROGRESS | Failed verification returns to remediation correctly |

---

# 21. Refresh/reload resilience

After every successful lifecycle transition:

1. reload the browser page
2. refetch the issue
3. confirm the status remains correct
4. confirm entered information remains visible

This catches fake frontend-only status transitions and unsaved local state.

The full lifecycle must survive page reloads.

---

# 22. Fix defects encountered

This task explicitly includes fixing defects.

For every defect:

1. reproduce it reliably
2. identify the root cause
3. fix the smallest correct architectural layer
4. add/update regression coverage
5. rerun the failing scenario
6. rerun relevant upstream/downstream lifecycle steps

Examples include:

- incorrect status mapping
- dialog submits but data is discarded
- frontend and backend field names differ
- enum values do not match
- date serialization errors
- owner/domain ID mapping errors
- remediation actions not persisted
- issue refresh loses fields
- Verification skips the VERIFICATION status
- Closed issue loses prior planning values
- failed verification closes the issue incorrectly
- stale dialog state from previous issue
- backend accepts invalid lifecycle transitions
- modal uses inconsistent field names
- missing database columns
- incorrect nullable/default behavior

Do not simply document these failures. Correct them.

---

# 23. Regression checks

After fixes, run relevant existing tests for:

- backend issue APIs
- SQLAlchemy/Pydantic schema mapping
- lifecycle/status transitions
- remediation actions
- frontend unit/component tests where present
- Playwright Data Issue tests

Do not make unrelated existing tests pass by weakening their assertions.

---

# 24. Final lifecycle matrix

Produce a concise final validation report containing a lifecycle matrix equivalent to:

| Step | From | To | Dialog/action | UI | API | DB | Reload survives | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | NEW | TRIAGE | TriageDialog | PASS | PASS | PASS | PASS | PASS |
| 2 | TRIAGE | PLANNED | PlanningDialog / Save for Planned | PASS | PASS | PASS | PASS | PASS |
| 3 | PLANNED | IN_PROGRESS | InProgressDialog / Start remediation | PASS | PASS | PASS | PASS | PASS |
| 4 | IN_PROGRESS | VERIFICATION | Verification | PASS | PASS | PASS | PASS | PASS |
| 5 | VERIFICATION | CLOSED | Verify and resolve | PASS | PASS | PASS | PASS | PASS |

Also report the negative path:

| From | Result | To | Result |
|---|---|---|---|
| VERIFICATION | Failed | IN_PROGRESS | PASS/FAIL |

Use actual test results rather than pre-filling PASS.

---

# 25. Final defect report

For each defect found, report:

- lifecycle step
- symptom
- root cause
- files/components changed
- API/model/database changes where applicable
- migration added where applicable
- regression test added/updated
- final result

Keep the final report concise but specific.

---

# Acceptance and success criteria

This task is successful only when the Data Issue lifecycle is **fully end to end working**.

The final implementation must satisfy all of the following:

## Lifecycle

- NEW is represented correctly.
- NEW can progress into TRIAGE.
- TRIAGE information is persisted.
- TRIAGE can progress to PLANNED.
- Planning information is persisted.
- Remediation actions are persisted correctly.
- PLANNED can progress to IN_PROGRESS.
- IN_PROGRESS is persisted after reload.
- IN_PROGRESS can progress to VERIFICATION.
- VERIFICATION is a real persisted lifecycle status.
- Verification information is persisted.
- Passed verification can progress to CLOSED.
- CLOSED is persisted after reload.
- Failed verification can return to IN_PROGRESS.
- The issue can subsequently be verified again and closed.

## Data

- all required dialog data reaches the backend
- all intended persisted fields reach the database
- API responses return saved information correctly
- reload/refetch does not lose entered values
- database relationships use the correct keys
- dates and enums are mapped correctly
- prior lifecycle data is not overwritten by later steps

## Backend

- missing lifecycle APIs are implemented where required
- incorrect APIs are corrected
- backend transition validation prevents invalid state changes
- required database attributes are added where genuinely necessary
- all schema changes use Alembic migrations
- Pydantic and SQLAlchemy models remain aligned

## Frontend

- TriageDialog works against the backend
- PlanningDialog works against the backend
- InProgressDialog performs the real transition
- VerificationDialog works against the backend
- field names remain consistent with the established designs
- dialog styling is consistent across the lifecycle
- intentional dialog-size differences are preserved
- no stale state leaks between dialogs/issues

## Playwright

- Playwright walks through the entire lifecycle
- every dialog is actually opened and used
- the full successful path reaches CLOSED
- the failed verification path returns to IN_PROGRESS
- every transition is asserted
- each major persistence step is checked against the database
- the lifecycle survives browser reloads
- meaningful screenshots/traces are available through normal test artifacts on failure

## Quality

- defects encountered are fixed, not merely reported
- tests are rerun after each material correction
- relevant regression coverage is added
- no assertions are weakened to hide failures
- unrelated application behavior is not changed unnecessarily

The ultimate success criterion is simple:

> A representative Data Issue can be taken through **NEW -> TRIAGE -> PLANNED -> IN_PROGRESS -> VERIFICATION -> CLOSED** entirely through the Marketplace UI, with all required dialog information persisted correctly through the API into the database, surviving page reloads, enforcing valid lifecycle transitions, and presenting a consistent user experience across all lifecycle dialogs.
