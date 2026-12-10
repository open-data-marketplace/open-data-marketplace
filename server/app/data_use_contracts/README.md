# Data Use Contracts

This file defines the required behavior of Data Use Contracts.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Data Use Contract (DUC) records the data a consumer requests, the terms each accountable Data Product Owner approves, and the formal declaration that results. Marketplace preserves this history as immutable revisions using the Open Data Contract Standard (ODCS).

The contract gives consumers, owners, and auditors a shared record of what was requested, what is under review, what was approved, and what access was implemented at the source. Approval establishes the terms of permitted use. Provisioning and enforcement have their own lifecycle and evidence.

## 1. Preserve the consumer’s original request

Submitting an access request creates the contract, its first validated declaration, and the approval assignments for all selected Data Products. These records are created together so a failed submission leaves no partial contract or approval assignment.

The first revision is the baseline for subsequent review. It records the selected Products and the physical data scope requested by the consumer. Owners can narrow the scope or attach conditions within that boundary. Expanding the boundary requires an explicit request from the consumer.

Each revision preserves both the validated ODCS document and the YAML generated from it. Viewing, copying, or downloading a revision uses its stored YAML so the same artifact can be retrieved after subsequent decisions or application upgrades.

## 2. Assign approval authority per selected Data Product

Each selected Data Product has an independent approval assignment. Marketplace records the accountable Product Owner when the request is submitted. The recorded assignment determines who can review and change the scope for that Product within the request boundary. Shared contract terms follow their own amendment rules. Administrative overrides are explicit operations with separate authorization.

A predecessor and successor can expose the same physical asset. When both Products are selected, each retains its own scope, policies, and approval decision. A shared table therefore has one inventory identity and can appear in multiple Product-specific contract scopes. Every selected Product requires its own approval.

## 3. Bind the contract to exact physical identities

Each table and column in a contract must resolve to an exact physical identity. Marketplace uses stable Source System and Asset identities together with the connector’s canonical qualified name. Every reference must exist, resolve unambiguously, and be valid for the selected Product.

The same binding rules apply to the original request, later addenda, and policy validation. A column-only request may reference its containing table for context. Its permitted scope remains limited to the requested columns.

## 4. Define the permitted output explicitly

The descriptive schema preserves the original request, including relevant keys and relationships. Reviewed policies define the permitted output. Downstream provisioning must use the effective access allowlist together with the applicable row filters and masks.

| Policy | Intended behavior |
| --- | --- |
| Table access | Requested tables are included by default. Excluding a table removes it from the effective output and preserves its recorded column decisions. Re-including the table restores those decisions to the proposed scope for review. |
| Column access | Include, exclude, and mask decisions determine which columns appear in the output and how their values may be exposed. |
| Row filtering | A validated set of predicates determines which rows may be returned. When predicates are translated to SQL, filter values are passed as bound parameters. |
| Masking | A policy references a registered, versioned mask with defined input and output behavior. |

A table exclusion takes precedence over its column decisions. The contract must contain some effective output before it can be approved. Scope changes are saved as validated addenda before owners approve the revised terms.

The ODCS declaration carries the effective allowlist and policies in the Marketplace contract scope extension. Excluded tables are absent from the allowlist. The stored document and its YAML artifact carry the same policy representation.

## 5. Append a revision for each committed change or decision

The contract is the stable workflow record. Its revisions are immutable snapshots. A committed addendum or approval appends a revision that records the resulting declaration.

Marketplace assigns the revision number and lifecycle status on the server. ODCS `version` identifies the declaration revision. ODCS `apiVersion` identifies the version of the standard used to validate the document.

A decision can advance the revision even when the access policies stay the same. For example, an initial request followed by three independent approvals produces four revisions. If each owner first saves an addendum, the same workflow produces seven. Identical authorized retries return the original result, and unchanged draft proposals produce no additional revision.

Marketplace validates, hashes, and serializes the same final document. The revision, associated decision, and affected contract pointers commit together. Stale revision checks and concurrency controls protect against one reviewer overwriting another reviewer’s work.

## 6. Bind approvals to the terms each owner reviewed

An approval applies to the access terms an owner reviewed for their Product. The approval fingerprint covers physical bindings, output scope, policy parameters, classifications, and applicable shared terms. Document version and lifecycle labels are managed independently. An unrelated owner’s decision can therefore advance the document version while an earlier approval remains valid for unchanged terms.

When the last required approval arrives, Marketplace revalidates the access terms against every required decision. If they still match, it appends the formal declaration, marks the contract approved, and advances the effective revision pointer in one transaction. The formal ODCS declaration has `status: active`.

A pending amendment preserves the existing effective declaration and implemented access evidence. The effective declaration advances when the amendment is approved. Implemented access advances when the source-level change is evidenced. Historical decisions retain the fingerprint and terms recorded when they were made.

## 7. Make each stage of access visible

The contract workspace should let consumers, owners, and auditors answer four questions.

1. What did the consumer originally request?
2. What is currently under review?
3. Which terms are formally approved?
4. Which access has been implemented at the source?

Each question can point to different evidence. Historical revisions are read-only and can be compared by stable Product, table, and column identity. Comparisons highlight changes to access terms, such as a removed table or a stricter row filter. Version and lifecycle labels remain visible as document metadata. A decision-only revision can appear in history without showing an access change.

Implemented access requires evidence that approved policies were applied at the source. Until that evidence exists, the workspace represents the contract as approved and shows implementation according to its own status.

## Persistence and migration principles

| Record | Responsibility |
| --- | --- |
| Contract | Stable workflow identity and pointers to the current and formally effective revisions. |
| Product approval assignment and decision | Accountable reviewer, decision, and evidence of the Product scope reviewed. |
| Revision | Immutable ODCS document and YAML artifact, lifecycle metadata, policy snapshot, and integrity evidence. |
| Implemented access evidence | Record of access applied at the source, with its own lifecycle. |

Database changes must preserve historical declarations, decisions, hashes, timestamps, and recorded lifecycle labels. A migration may reconstruct missing YAML from immutable historical JSON when its provenance can be established. The reconstructed artifact represents the historical declaration. Its provenance must remain distinguishable from an original stored export. If evidence is unavailable, the workspace shows that state explicitly.

## Verification expectations

| Layer | What it should demonstrate |
| --- | --- |
| Domain and API | Physical bindings resolve exactly. Owners can act only within their assigned scope. Shared assets preserve independent Product decisions. Policy precedence, retries, and final approval behave consistently. |
| Database and migration | Failed writes roll back atomically. Historical revisions remain immutable. Concurrent decisions update pointers safely. Migrations preserve historical evidence. |
| Browser | Consumers and owners can submit, review, narrow, approve, compare, and export a contract. YAML downloads match the stored artifacts for current and historical revisions. |
| End-to-end | The full workflow operates through real authentication, authorization, persistence, approval, and export. |
## OKF bundle consumption

Consumer requests can include structured products and published OKF products in
one Data Use Contract. The request selector supports server-side format
filtering. For each unstructured product, preview captures the exact published
release and its bundle roots from publication evidence and persisted catalogue
metadata. A new review includes the complete inventory by default. Saving a
draft retains its fingerprint and decisions, and editing it rotates the
confirmation key so a stale tab cannot submit a changed request.

A bundle policy is a complete Include or Exclude decision over one published
root. An included root covers all descendants. A request requires an included
bundle for each unstructured product. Conflicting decisions over overlapping
roots, file paths, and relational policies on bundles are rejected. Product
owners can narrow the original requester scope and record a reason through the
ordinary owner approval workflow. Each approved unstructured product must
retain a bundle. Owners who intend to deny the entire product use rejection.

ODCS stays at v3.2.0. Bundle-bearing contracts use Marketplace extension v2.
Their `schema` contains real `volume` and `directory` objects without column
properties. The existing `assetIdentity` property records the canonical
source, namespace and volume. The `knowledgeFormat` property records the two
marker references and recursive inclusion. The `contractScope` extension
preserves the published release identity, full inventory, decisions and
derived `effective_bundles` allowlist alongside structured `effective_access`.
Structured generation remains on v1, and retained v1 bundle receipts remain
readable without rewriting their YAML. Excluded bundles remain visible in
the descriptive inventory and revision history. Contract readers use the
captured revision rather than the current catalogue release.

Approved bundle-bearing contracts, including mixed contracts, remain blocked
from physical deployment. The existing SQL deployment path is available to
structured-only contracts. Bundle deployment requires a separate provisioner
that understands the `effective_bundles` boundary and can return evidence for
that individual scope. Whole-volume privileges cannot enforce independently
governed directory exclusions.

Requesters can amend bundle decisions against the current approved revision.
The previous effective scope remains unchanged until reapproval. The existing
full amendment API can submit changed bundle bindings against the authoritative
current publication for a participating product. The browser amendment editor
changes decisions against the captured release. Changing participating Products
still requires a new usage request.
