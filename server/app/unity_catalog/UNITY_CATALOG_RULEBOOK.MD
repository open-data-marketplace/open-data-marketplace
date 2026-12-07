# Unity Catalog Rulebook

This file defines the required behavior of the Unity Catalog integration.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## 1. Connection and access

- Unity Catalog is configured as a Source System by an administrator.
- For now, provider access uses token-authenticated HTTP(S) REST APIs only.
- Provider access is read-only. Never modify provider objects or query business data.
- Credentials must remain secret and must not appear in browser responses, logs or evidence.
- Import supported metadata and optional lineage only where permitted interfaces and permissions provide it. Distinguish unsupported, inaccessible, partial and empty results.

## 2. Administrator Mapping rules

- Mapping rules determine catalog scan eligibility and optionally assign included catalogs to a Data Domain.
- A catalog is eligible only when it matches a published Include rule and no published Exclude rule.
- Shared connections default to scanning only catalogs with a published Include and a Data Domain assignment. **Scan all catalogs and assets** admits accessible catalogs without mappings; those catalogs remain Unassigned unless a published rule provides ownership. Explicit exclusions and Filter Group filters still apply. Directly Domain-owned connections keep their existing all-catalog scope.
- Empty scope must never fall back to scanning everything.
- Include without a domain means explicit Enterprise shared.
- Exclude rules have no target domain.
- Exact matching supports one or multiple literal catalog names. Glob matching supports documented patterns.
- Valid rules may match zero current catalogs and apply to future catalogs.
- Distinct Mapping rules must not overlap, even with identical actions or domains. No rule takes precedence.
- Validate overlaps against current catalogs and possible future matches.

## 3. Team Filter Groups

- Filter Groups contain exclusion filters linked to published Include mappings.
- Authorized teams may exclude catalogs, schemas or tables and their descendants using Exact or Glob matching.
- Filters may only narrow administrator-approved scope. They cannot assign domains or restore administrator-excluded scope.
- A group follows its linked mapping’s matching catalogs, including future matches.
- Applicable exclusions combine: any active exclusion excludes the object.
- Removing one filter does not restore eligibility while another exclusion remains.
- Mapping changes must not silently broaden or orphan Filter Groups.
- Filter activation occurs only through a successful, authorized save/publication operation. Unsaved changes have no execution effect.

## 4. Editor and publication

- Load complete catalog inventory and saved configuration before presenting final classifications.
- Show loading, failure, partial and empty states accurately.
- Reuse frontend inventory during local interactions. Rediscover only on explicit refresh, connection changes or a new configuration session.
- Stage rule changes the local draft only.
- Backend validation is authoritative and checks the complete change set, permissions and configuration revision.
- Publication is atomic. Failure preserves the previous published configuration and the user’s draft.
- Reject stale concurrent edits rather than silently overwriting them.
- Do not start a metadata scan automatically after publication.

## 5. Catalog classification

- Needs review: no matching Mapping rule.
- Included: exactly one matching Include rule.
- Excluded: exactly one matching Exclude rule.
- Conflicts: multiple matching Mapping rules.
- All: complete discovered inventory.
- Classifications are mutually exclusive.
- Only Needs review permits catalog selection.
- Coverage is `(Included + Excluded) / total catalogs`, independent of search and pagination.
- Schema/table filters do not change catalog Mapping coverage.
- Conflicts block publication; unresolved catalogs do not require 100% coverage before publication.

## 6. Discovery and execution

- Apply exclusions as early as possible, before discovering excluded descendants.
- Do not import excluded metadata merely to record an exclusion.
- Record scope, exclusions, reasons and effective configuration revisions as operational coverage evidence.
- Each scan uses revision-qualified scope and live execution authorization.
- Newly effective exclusions must prevent subsequent affected commits. Removing exclusions must not silently expand an already-running scan.
- Preserve bounded processing, cancellation, ownership fencing, atomic receipts, checkpoints and recovery.
- Never infer completion from Asset counts alone. Required readiness and finalization must pass.

## 7. Retained Assets and visibility

- Exclusion changes scan eligibility; it does not prove source deletion.
- Preserve previously imported IDs, metadata, domains, relationships and history.
- Store effective eligibility separately from source availability, with exclusion reason and configuration revision.
- Do not mark excluded or unvisited Assets missing, restore previously missing Assets, or refresh their last-seen timestamps.
- Hide excluded Assets from default discovery/search/new-selection results; provide an explicit option to show them.
- Preserve authorized direct links and existing Product/governance references.
- Apply visibility consistently across UI, counts, pagination, REST, MCP and search indexes.
- Exclusion is not an access-control mechanism.
- Removing exclusion resumes reconciliation against existing identities.
- Mark an object missing only when complete, authorized discovery proves absence.
- Permanent deletion requires a separate explicit, authorized cleanup with dependency checks.

## 8. Metadata, lineage and downstream integrity

- Preserve provider identity, namespace and case-sensitive locator semantics.
- Respect steward-owned fields and existing assignment authority.
- Metadata fingerprints do not replace scope, authorization or lineage checks.
- Partial discovery, permission loss or absent lineage observations must not delete relationships or certify current compatibility.
- Preserve manually maintained relationships and immutable release baselines.
- Distinguish semantic changes from operational observation timestamps.

## 9. Testing and acceptance

- Test real UI workflows with Playwright and real backend validation/persistence.
- Verify exact identities, metadata, descendants, assignments, relationships, lifecycle and readiness against independent provider evidence.
- Test empty scope, exclusions, filter removal, future patterns, conflicts, concurrent edits, failures and recovery.
- Fix discovered defects and rerun the complete defined acceptance suite on the final unchanged implementation.
- Never weaken assertions, alter expected data to fit bugs, hide failures or report unexecuted tests as passed.
- Protect unrelated Sources, provider objects and retained evidence. Cleanup and destructive tests require explicit scope authorization.