# End to End Playwright Test for Glossaries and the Business Layer

## Objective and execution boundary

Execute the eleven scenarios below against the running Marketplace application.
Prove that Glossaries, Business Terms, Collections, Business Objects and virtual
references are created through the UI, saved correctly, and shown consistently
after reloading. Validate relationship restrictions, revision comparisons and local
reference definitions using independently verified record identities.

**Use Playwright for the complete UI workflow.** A success notification or a
successful HTTP response alone is not proof that the correct record was saved.

This is an execution prompt. Execute it only when explicitly asked to run it.
Writing, reviewing or linking this document does not start the test or authorize
creating records.

The numbered scenarios preserve the supplied objects, order and selections:

- Scenario 4 starts from the second Glossary but explicitly selects the first
  Glossary in the creation form. The resulting Business Term belongs to the first
  Glossary. Consequently, scenario 5 creates a same-Glossary relationship.
- Scenario 7 checks **cross-Glossary** relationship restrictions. Disabling these
  switches does not prohibit relationships within the same Glossary.
- Scenario 9 creates a **Business Object**, as specified in the script. Business
  Attributes share the Business layer authoring workflow, but this run does not
  create a separate Business Attribute. Do not report independent Business
  Attribute creation or reference coverage.

## Environment preparation and permissions

1. Read the applicable `AGENTS.md` files, `GLOSSARY.md`, relevant architecture
   decisions, existing Playwright helpers and the current implementation.
2. Verify the non-production Marketplace UI at `http://localhost:8080`. Discover
   the configured API address and Vite proxy prefix rather than assuming them.
3. Use the existing Vue/Vite and FastAPI development services with hot reload. If
   startup is needed within the authorized test environment, use the repository's
   documented development commands. Preserve unrelated running work.
4. Verify PostgreSQL 16+ connectivity and the active migration revision. Use an
   approved read-only connection for persistence verification. Do not reset the
   database, modify schema, or run database-resetting suites against the running
   application database.
5. Sign in with an existing test account allowed to create containers, manage
   Terms and relationships, publish Terms, create virtual references, and edit
   reference definitions in the selected Data Domain. Verify actual capabilities;
   do not invent a role or broaden grants to make a scenario pass.
6. Select an existing eligible Data Domain and use it for all five containers.
   Confirm that the applicable Glossary, Business Term, Collection and Business
   Object contribution settings permit these actions.
7. Verify that the account can manage relationship types and use **Add starter
   relationships** in each new Glossary and Collection. Installing the Starter Kit
   is mandatory within the creation steps in scenarios 1, 2 and 8; do not rely on
   relationship types left over from an earlier run. If installation is unavailable,
   report the affected creation scenario and its dependents as BLOCKED.

Use only uniquely named test records. Preserve existing catalogue data and leave
the new records available for review unless cleanup is explicitly requested.

## Test records and status choices

Generate a unique run marker, such as `E2E-Vocabulary-<timestamp>`, and include it
in every test-created name. Keep a manifest under
`test-results/<run-id>/glossary-business-layer/`.

| Alias | Record | Expected destination or settings |
| --- | --- | --- |
| G1 | First new Glossary | Selected Data Domain; incoming and outgoing enabled |
| G2 | Second new Glossary | Selected Data Domain; incoming and outgoing enabled |
| G3 | Third new Glossary | Selected Data Domain; incoming and outgoing disabled |
| T1 | First new Business Term | G1 |
| T2 | Second new Business Term | G1, selected explicitly while starting from G2 |
| T3 | Third new Business Term | G3 |
| C1 | First new Collection | Selected Data Domain; incoming and outgoing enabled |
| C2 | Second new Collection | Selected Data Domain; incoming and outgoing enabled |
| O1 | Native Business Object | C1 |
| R1 | Virtual reference to O1 | C2; its own ID points to O1's authoritative ID |

Record exact names, descriptions, definitions, IDs, owner IDs, container IDs,
Data Domain IDs, statuses, revision IDs and revision numbers as they become
available. Use distinct original and updated definition text so comparisons can
identify the change unambiguously.

Each of G1, G2, G3, C1 and C2 must also contain the four active Starter Kit
relationship types: `is_a` (**is a kind of**), `part_of` (**is part of**),
`derived_from` (**is derived from**) and `related_to` (**is related to**).
Record their container-scoped IDs, labels, inverse labels and policy settings.
Use G1's `related_to` type for the T2 → T1 assertion in scenario 5.

### Starter Kit setup within each container creation

Immediately after saving each new Glossary or Collection, complete these steps
before considering its creation finished or creating the next container:

1. Open that exact container and select **Relationships**.
2. Click **Add starter relationships**, review the four definitions in the
   confirmation dialog, and confirm with **Add starter relationships**.
3. Wait for the installation response and success notice. Close the preview if it
   remains open, recording unexpected dialog behavior, and reload the container's
   Relationships section.
4. Verify all four keys are present once each and **active**. Compare their labels,
   inverse labels, hierarchical/acyclic settings and self-link policy with the
   authoritative kit preview. Verify the saved rows belong to this container's ID.
5. Confirm the original visibility, domain and incoming/outgoing switches have not
   changed. Adding types must not create Term-to-Term assertions or enable external
   relationships. In particular, G3 must retain both external switches disabled.

For fresh containers, expect four created types and no skipped keys. If a failed
attempt is retried in the same container, reconcile created/skipped outcomes and
verify there are no duplicate keys or overwritten definitions. Preserve unrelated
or retired types; do not rename a new manual type to imitate the kit.

Capture the preview, success notice, reloaded type list and persisted definitions
for **every** new container. The final five-container inventory should contain
twenty distinct container-owned starter type rows, separate from the single
T2 → T1 assertion created later.

Keep the Glossary/Collection **Status** at **Public**. For T1, T2, T3 and O1,
explicitly select **Published** before creation. Record that **Draft** was the
initial Term status and that **Published** was available to the authorized test
account. Keep T2's edit status at **Published** in scenarios 5 and 6 so the saved
changes become published revisions. Do not confuse container visibility
(`public`/`private`) with Term publication (`draft`/`published`).

## Test execution and evidence rules

- Drive creation, editing, relationship submission and imports through the real
  browser UI. Do not mock API responses, insert business records directly, or
  replace UI actions with API writes.
- Reuse existing Playwright utilities. Prefer accessible roles and labels; wait
  for visible state and completed requests instead of arbitrary delays.
- Inspect sanitized UI requests and responses, then verify records after a fresh
  read or reload. Corroborate important saves with bounded, read-only PostgreSQL
  queries using the returned IDs and unique names. Never select "the latest row."
- Keep Glossary/Collection IDs, stable Term IDs, revision IDs, relationship IDs
  and reference IDs distinct. Verify both identity and destination, not just counts.
- Capture screenshots after important operations and preserve failure traces,
  browser errors and relevant failed requests. Redact credentials and cookies.
  Store all screenshots, logs, manifests and reports under the run's
  `test-results/` directory, never under `docs/`, `client/` or `server/`.
- Validate the changed forms at wide and narrow viewports in light and dark
  themes. Include 1440×900, 1920×1080, 768×1024 and 390×844 where applicable.
  Reuse the same records for visual checks rather than creating another fixture
  set. Inspect screenshots against relevant `docs/design/` references without
  overwriting them. Check wrapping, overflow, focus, disabled controls and dialogs.
- Use **Collection** wording and green identity in the Business layer. Glossaries
  and Business Terms retain purple identity. Record remaining terminology defects
  instead of treating an obsolete label as the intended product language.
- Record PASS, FAIL, BLOCKED or NOT RUN for each scenario. Continue independent
  safe checks after a blocker; do not claim dependent scenarios passed.
- Do not silently change the script, fixture destinations, permissions, production
  code or assertions to force a PASS. If the execution request authorizes fixes,
  make focused corrections, run required checks, and repeat affected scenarios.
  Otherwise report defects with evidence and reproduction steps.

## Detailed test scenarios

### Scenario 1 — Create the first two Glossaries with external relationships enabled

**Steps**

1. Open the **Glossaries** overview at `/#glossary` and click **Create Glossary**.
2. Enter G1's unique name and description. Select the prepared Data Domain and
   retain an authorized Owner. Leave the optional parent unset and Status Public.
3. Enable **Allow incoming relationships from other glossaries** and **Allow
   outgoing relationships to other glossaries**. Check their explanatory text.
4. Click **Create glossary**. Find G1 by its exact name, open it and reload.
5. Install and verify G1's Starter Kit through **Relationships → Add starter
   relationships**, following the mandatory setup above.
6. Repeat the complete creation and Starter Kit setup for G2 with a different name
   and description, enabling both relationship settings again.
7. Verify that exactly two new Glossaries with this run marker now exist.

**Acceptance criteria**

- [ ] G1 and G2 have different IDs and the exact submitted metadata and Data Domain.
- [ ] Both saved incoming and outgoing relationship flags are true.
- [ ] Both containers are Public and remain visible after reloading.
- [ ] G1 and G2 each have all four active Starter Kit keys, with distinct
      container-owned type IDs and no Term-to-Term assertions created by installation.
- [ ] The two-record count refers to this run's new Glossaries, not the global total.

**Expected result:** Two distinct persisted Glossaries with both external
relationship directions enabled and the Starter Kit installed in each.

**Evidence:** Creation/settings screenshots, exact IDs, saved fields, both Starter
Kit previews/type lists and count reconciliation.

### Scenario 2 — Create the third Glossary with external relationships disabled

**Steps**

1. Return to the Glossaries overview and click **Create Glossary**.
2. Enter G3's unique name and description and select the same Data Domain.
3. Leave both **Allow incoming relationships from other glossaries** and **Allow
   outgoing relationships to other glossaries** unchecked. Keep Status Public.
4. Click **Create glossary**, open G3 and verify its saved settings after reloading.
5. Install and verify G3's Starter Kit through **Relationships → Add starter
   relationships**. Confirm that installing types leaves both external relationship
   switches disabled and creates no assertions.
6. Verify exactly three new Glossaries for this run: G1, G2 and G3.

**Acceptance criteria**

- [ ] G3 has the exact submitted metadata and a distinct ID.
- [ ] Both relationship flags are false in persisted state.
- [ ] G3 has all four active Starter Kit types without enabling external relationships.
- [ ] G1 and G2 still have both flags enabled.
- [ ] Exactly three run-owned Glossaries exist.

**Expected result:** G3 has the Starter Kit installed while new external
relationships remain disabled.

**Evidence:** G3 settings, Starter Kit preview/type list, three-Glossary inventory
and independent saved-state verification.

### Scenario 3 — Create the first Business Term in the first Glossary

**Steps**

1. Open G1, choose **Add / import → Add business term**.
2. Enter T1's unique name and definition. Explicitly confirm G1 in **Glossary**.
3. Select **Published**, retain a valid Owner, and click **Create business term**.
4. Open T1 and reload. Verify its saved name, definition, publication status and G1
   membership using T1's exact stable ID.

**Acceptance criteria**

- [ ] T1 has kind `business_term` and belongs to G1.
- [ ] The form does not offer a Kind selector for a standard Business Term.
- [ ] Name and definition match the submitted text and status is Published.
- [ ] The initial published revision and its revision number are recorded.

**Expected result:** T1 exists as a published Business Term in G1.

**Evidence:** Term detail, G1 membership, creation payload and saved revision identity.

### Scenario 4 — Start from the second Glossary and select the first Glossary

**Steps**

1. Open G2, choose **Add / import → Add business term**.
2. Enter T2's unique name and definition. Select **G1**, the first Glossary, in the
   **Glossary** field, preserving the supplied script's explicit selection.
3. Select **Published** and click **Create business term**.
4. Open T2 and reload. Verify its name, definition, status and actual destination.
5. Check both container memberships: G1 contains T1 and T2; G2 does not own T2.

**Acceptance criteria**

- [ ] T2 is a separate published Business Term with the exact submitted text.
- [ ] The request and persisted `glossary_id` identify G1, despite starting from G2.
- [ ] No duplicate T2 was created in G2.

**Expected result:** T2 belongs to G1, exactly as selected in the form. This step
does not establish cross-Glossary relationship coverage.

**Evidence:** Selected destination screenshot, T2 ID, request/record destination and both memberships.

### Scenario 5 — Add an outgoing relationship from the last-created Business Term

**Steps**

1. Open T2 and choose **Actions → Edit business term**.
2. In **Relationships**, use **Outgoing relationships** and **Add relationship**.
3. Select G1's active Starter Kit type **is related to** (`related_to`) and T1 as
   the target. Confirm the
   preview identifies T2 as Subject and T1 as target. Leave optional criticality
   unchanged unless the selected type requires otherwise.
4. Click **Create relationship** in the dialog. Confirm the relationship is staged
   as a draft, keep the Term's Status **Published**, and click **Save changes**.
5. Reload T2. Verify the outgoing relationship's exact source, type, target and
   published state. Open T1 and verify the corresponding incoming projection.
6. Record the new published revision number and confirm the Term's name and
   definition were preserved.

**Acceptance criteria**

- [ ] Exactly one intended T2 → T1 relationship is saved and published.
- [ ] The source and target are stable Term IDs, not Glossary or revision IDs.
- [ ] Both endpoint views show the correct direction after reloading.
- [ ] T2 and T1 both belong to G1; this is a same-Glossary relationship.
- [ ] Publication includes the relationship, and earlier immutable revision content is preserved.

**Expected result:** A published outgoing relationship from T2 to T1, with a
corresponding incoming view on T1.

**Evidence:** Relationship dialog/preview, published endpoint views, relationship ID and revision IDs.

### Scenario 6 — Update the definition and compare revisions

**Steps**

1. Open T2 again and choose **Actions → Edit business term**.
2. Replace its definition with the distinct updated text. Keep its name,
   destination and relationship unchanged, retain Status Published, and click
   **Save changes**.
3. Reload T2 and verify the updated definition and saved relationship.
4. Open **Revision history**. Use **Version 1** to open its revision changes
   comparison. Verify that v1 → v2 lists the outgoing T2 → T1 relationship
   under **Term relationships**, with its predicate and target. Verify that the
   comparison response includes the same relationship ID in the added list.
5. Separately compare the adjacent revisions immediately before and after this
   definition edit. Relationship publication in scenario 5 normally already
   created v2, making this edit v3. In that case, also open v2 → v3 and verify the
   definition change there. Record actual revision IDs and numbers; do not claim
   that v1 → v2 contains a later edit or relabel v3 as v2.

**Acceptance criteria**

- [ ] The updated definition persists, while the relationship and other fields remain correct.
- [ ] v1 → v2 shows the relationship added in v2 in the dialog and comparison API.
- [ ] The definition edit appears in its actual adjacent revision comparison.
- [ ] The previous definition remains available in the earlier immutable revision.
- [ ] Revision IDs and revision numbers are not confused with the stable Term ID.

**Expected result:** The definition update and both relevant comparisons are
verified against the actual revision history.

**Evidence:** Updated detail, revision history, v1 → v2 comparison and the definition-edit comparison.

### Scenario 7 — Verify the third Glossary blocks external relationships

**Steps**

1. Open G3 and choose **Add / import → Add business term**.
2. Enter T3's unique name and definition, confirm G3, select Published and click
   **Create business term**. Verify the saved metadata, status and destination.
3. Open T3 and choose **Actions → Edit business term**. Inspect Relationships and
   the target selection workflow. Verify that T1 and T2 in G1 cannot be selected
   for a new outgoing relationship from T3.
4. Verify the incoming restriction as well: inspect the normal target-selection
   workflow from T1 without saving changes, and confirm T3/G3 is not offered as an
   eligible external target. Incoming rows are reverse projections; do not expect
   a separate "create incoming relationship" mutation on T3.
5. Cancel any open relationship dialog and leave the editors through **Cancel**;
   choose **Discard changes** if an unsaved-changes confirmation appears. Reload
   T3 and verify that no relationship or unintended working draft was saved.

**Acceptance criteria**

- [ ] T3 is correctly created as a published Business Term in G3.
- [ ] New outgoing links from G3 to G1 and incoming links from G1 to G3 are unavailable.
- [ ] The inability to select an external target is caused by the configured
      relationship policy, not a missing account permission, failed request or empty fixture.
- [ ] G3's two flags remain false and no forbidden relationship is persisted.
- [ ] Same-Glossary relationships are not incorrectly treated as prohibited.

**Expected result:** G3 blocks new cross-Glossary relationships in both directions;
the inspection is discarded without creating links.

**Evidence:** Target-picker states in both directions, settings, sanitized eligibility responses and unchanged relationship records.

### Scenario 8 — Create the first two Collections

**Steps**

1. Open **Business layer** at `/#business-layer` and use the **Collections** tab.
2. Click **Create collection**. Enter C1's unique name and description and select
   the prepared Data Domain. Keep the optional parent unset and Status Public.
3. Enable **Allow incoming relationships from other Collections** and **Allow
   outgoing relationships to other Collections**. Check the help text refers to
   business objects and attributes in Collections.
4. Click **Create Collection**, open the new container and verify its saved values.
5. Install and verify C1's Starter Kit through **Relationships → Add starter
   relationships**, following the mandatory setup above.
6. Repeat the complete creation and Starter Kit setup for C2 with a different name
   and description and both flags enabled.
7. Verify exactly two run-owned Collections in **Business layer → Collections**,
   including while they are intentionally empty.

**Acceptance criteria**

- [ ] C1 and C2 have distinct IDs, correct metadata, Public visibility and the selected domain.
- [ ] Both records have persistent Collection intent (`is_collection = true`).
- [ ] Both relationship flags are true after a fresh read.
- [ ] C1 and C2 each contain the four active Starter Kit types owned by their
      respective container IDs; installation created no concept-to-concept assertions.
- [ ] Collection creation keeps the green hero and Collection labels, guidance and links.
- [ ] Counts distinguish the two new Collections from existing containers and the three new Glossaries.

**Expected result:** Two distinct Collections have the Starter Kit installed and
are ready to contain Business layer concepts.

**Evidence:** Overview, creation forms, saved settings, both Starter Kit previews/type
lists and the two exact Collection identities.

### Scenario 9 — Create a Business Object in the first Collection

**Steps**

1. Open C1 and choose **Add / import → Add an object or attribute**.
2. Keep **Kind: Business Object**. Enter O1's unique name and authoritative
   definition, explicitly select C1 in **Collection**, and select Published.
3. Click **Create business object**. Open O1 and reload.
4. Verify its name, definition, publication status, Owner, kind and C1 membership.

**Acceptance criteria**

- [ ] O1 has kind `business_object`, belongs to C1 and is not an imported reference.
- [ ] O1 is Published and has the exact submitted authoritative definition.
- [ ] The editor and detail retain green Business layer identity.
- [ ] Choosing a Business Object has not created a separate Business Attribute.

**Expected result:** One native published Business Object exists in C1.

**Evidence:** Kind/destination selections, saved object detail and authoritative identity.

### Scenario 10 — Create and verify a virtual reference in the second Collection

**Steps**

1. Open O1 and choose **Actions → Create virtual reference**.
2. Select C2 by its exact name and ID in **Select target Collection** and click
   **Import**. Verify that the dialog's search, help text and destination labels
   consistently refer to Collections.
3. Open C2 and find O1's imported reference in **Objects & attributes**. Record R1's
   ID separately from O1's ID.
4. Verify the list's **Imported** origin label. Open R1 and verify the **Imported
   reference** badge and source Collection context.
5. Reload and verify that the reference remains in C2 and O1 remains native in C1.

**Acceptance criteria**

- [ ] R1 has its own stable ID, belongs to C2 and references O1's authoritative ID.
- [ ] R1 retains Business Object kind and reflects the authoritative name,
      definition, publication status and governance.
- [ ] Imported origin and source C1 are visible; this is a reference rather than
      a copied native object or a moved source.
- [ ] Exactly one local reference to O1 exists in C2.
- [ ] O1's own content, destination and revision history are unchanged by import.

**Expected result:** C2 contains an imported virtual reference to the original Business Object in C1.

**Evidence:** Target selection, Import response, C2 origin label, R1 detail and the R1 → O1 identity link.

### Scenario 11 — Add a local definition without changing the original

**Steps**

1. Open R1 in C2 and locate **Original definition (authoritative)** and **Local
   definition (domain-specific)**. Verify the original definition matches O1 and
   the empty local panel says no local definition has been provided.
2. Click **Add local definition**. In the reference editor, enter a distinct
   definition explaining the C2-specific context and click **Save changes**.
3. Reopen R1 and reload. Verify both panels are visible together: the authoritative
   original from C1 and the newly saved local definition in C2.
4. Open O1 and verify its original definition, name, Owner, status and revision
   history have not been changed by editing R1.
5. Corroborate that R1 retains its reference pointer and stores the local
   `reference_definition`, while O1 retains its authoritative definition.

**Acceptance criteria**

- [ ] Both definitions appear simultaneously and match the exact expected text.
- [ ] Original and local panels identify the correct Collections, domains and ownership context.
- [ ] The reference still points to O1 and remains labelled Imported/Imported reference.
- [ ] The local edit does not overwrite or independently publish the original meaning.
- [ ] Local definition context is shown as **Not independently versioned**;
      do not expect a separate semantic publication version for this text.
- [ ] The new local definition persists after reloading.

**Expected result:** C2-specific meaning is saved on R1 while O1 remains authoritative and unchanged.

**Evidence:** Before/after paired definition panels, saved local text, reference identity and unchanged source verification.

## Final validation report

Save `report.md` and the manifest in the run's `test-results/` directory. Include:

1. Environment, build/commit identity, account capabilities, domain and artifact location.
2. G1–G3, T1–T3, C1–C2, O1 and R1 identities, saved statuses and exact destinations.
   Include the four active Starter Kit keys and type IDs for each of the five containers.
3. One row per scenario with expected result, observed result, UI evidence,
   request/response evidence, persistence verification and PASS/FAIL/BLOCKED/NOT RUN.
4. The relationship's source/type/target identities and published revision;
   the v1 → v2 comparison and the actual definition-edit revision pair.
5. R1's authoritative pointer, both displayed definitions and proof that O1 was unchanged.
6. Viewports, themes, reference designs, keyboard/dialog states and any visual differences inspected.
7. Defects, blockers, any authorized corrections, exact validation commands and outcomes,
   and checks not run. Do not describe this authored prompt as a completed test run.

Reconcile the final fixture set: **three new Glossaries, three new Business Terms,
two new Collections, one native Business Object, one virtual reference and one
intended T2 → T1 relationship**. Separate native records from references and
published revisions from stable identities. Also reconcile **twenty Starter Kit
type rows**, four per container, without counting them as Term-to-Term relationships.
Explicitly state that no independent
Business Attribute creation was exercised, and that scenarios 4–5 do not create an
allowed cross-Glossary relationship because both Terms were placed in G1.

## Implementation references

- [Domain language and relationship rules](../../GLOSSARY.md)
- [Collection and Glossary creation](../../client/src/components/business_glossary/CreateGlossaryPage.vue)
- [Container labels and relationship switches](../../client/src/components/business_glossary/GlossaryForm.vue)
- [Add and import actions](../../client/src/components/business_glossary/GlossaryTermsActions.vue)
- [Business Term and Business Object editing](../../client/src/components/business_term/BusinessTermEditorPage.vue)
- [Relationship editing and publication](../../client/src/components/relationship/TermRelationshipsSection.vue)
- [Starter Kit confirmation and installation](../../client/src/components/relationship/GlossaryRelationshipTypesPanel.vue)
- [Authoritative Starter Kit definitions](../../server/app/relationships/type_service.py)
- [Revision history](../../client/src/components/business_term/BusinessTermRevisionHistory.vue)
- [Virtual reference target selection and Import action](../../client/src/components/business_term/VirtualReferenceDialog.vue)
- [Original and local definition panels](../../client/src/components/business_term/BusinessDefinitionPanel.vue)
- [Reference persistence and governance](../../server/app/business_terms/reference_service.py)
