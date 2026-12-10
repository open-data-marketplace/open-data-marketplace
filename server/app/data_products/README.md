# Data Products — Design and publication principles

This file defines the required behavior of Data Products.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Data Product is a governed, versioned data interface that consumers can discover and request to use. It has an accountable human owner, an accountable Data Domain, explicit output assets, and a published declaration that describes what consumers can rely on.

Publishing a Data Product establishes its interface and makes it discoverable. Permission to consume that data is governed separately through Data Use Contracts and source-level access controls.

## 1. Give each product, major version, and release a distinct identity

| Concept | Responsibility |
| --- | --- |
| Product family | Connects successive major versions of the same Data Product. |
| Product entry | Represents a major version in its publication context. It has its own lifecycle, accountability, asset memberships, and consumer relationships. |
| Product release | Records an immutable publication at a specific semantic version, including its declaration, output schema, and publication evidence. |

Marketplace assigns stable identifiers. Product names are display labels and may change or repeat. Links, integrations, and publication operations use stable identities. Patch and minor releases advance the current release of an existing entry. A new major creates a separate entry linked to its predecessor.

## 2. Govern contributions through the accountable Data Domain

Each Data Product belongs to one accountable Data Domain. Creating, editing, changing ownership, changing memberships, or publishing a Product requires both authority for the action and an enabled Delivery & Consumption capability in that domain. This applies to administrators, application principals, agents, and human contributors. Operations that move an unpublished Product must satisfy the policy of both the current and proposed domains.

Each exposed Data Asset must belong to the Product’s exact Data Domain through its Source System. Assets from an unassigned Source System are ineligible. Upstream input references describe dependencies and are distinct from exposed output memberships. A linked Business Term must belong to a Glossary in the same Data Domain as the Product.

External applications act within the Data Domain registered to their identity. A domain named in a declaration must agree with that registered domain. The publication operation rechecks current authority and governance before committing any changes. Existing release evidence remains readable under the applicable read permissions.

## 3. Block sharing assets across data products

A successor can select a different output scope and reuse eligible predecessor Assets. Reuse is permitted within the same Product family. A separate family cannot claim those Assets. Sharing a physical Asset does not combine the Products’ interfaces or automatically transfer consumers, Data Use Contracts, certification, or approval decisions to the successor.

Shared Assets can block a new release. When publication can assess another published major in the same family that shares an output Asset, a known breaking change in the live catalogue blocks the proposed release.

## 4. Require acknowledgment and explicit human accountability

Each major version requires an accountable Data Product Owner. On the governed major-proposal paths, the nominated owner accepts responsibility through their own Marketplace task. Each successor requires a fresh decision, even when the owner remains the same. Engineering can prepare and submit a declaration and monitor its progress. The nominated owner makes the human decision.

| Workflow | Intended behavior |
| --- | --- |
| Steward-led publication | The steward prepares the Product and its outputs in Marketplace. Once the applicable ownership requirements are met, the steward completes a validated publication. |
| External application — initial or next major | Engineering submits a declaration and receives an unpublished proposal. The nominated owner accepts in Marketplace. Acceptance revalidates the declaration and completes publication atomically. If validation fails, the task remains pending and no release is created. |
| External application — patch or minor | Engineering publishes an eligible increment against the existing entry and expected current version. An unchanged, acknowledged owner does not need to accept again. |
| Published Product ownership transfer | An administrator nominates a new owner. The nominee explicitly accepts, and a subsequent validated minor release activates the transfer. The current owner remains accountable until that release succeeds. |

## 5. Apply one publication policy across all channels

The Marketplace UI, REST API, MCP, native assistant, and reference-data workflows use the same authoritative publication rules. Each channel can guide users through preparation and validation. Marketplace assigns Published status only as part of a successful release.

Publication validates the declaration against the supported Open Data Product Specification (ODPS) schema and the Marketplace profile. It also checks identity, ownership, domain policy, asset eligibility, version progression, and the compatibility evidence required for the proposed change. A validation preview is advisory. Publication rechecks the proposal against current state before committing it.

Physical outputs resolve to recorded Assets using exact, case-sensitive qualified names. Missing, ambiguous, or ineligible references block publication. Display labels document the interface and can be edited independently of physical identity.

- Only table Assets can be added as Data Product outputs, including when creating a new major. Existing non-table memberships can be retained. Recorded columns provide schema evidence for a table without creating separate output memberships.

A publisher with separate Asset metadata authority may explicitly update Asset descriptions as part of publication. An omitted description preserves the existing Asset metadata. Publication authority alone gives no authority to alter source Asset metadata.

## 6. Use semantic versions to protect consumers

| Change | Release | Intended behavior |
| --- | --- | --- |
| Initial publication | `1.0.0` | Establishes the first published interface and schema baseline. |
| Metadata correction | Patch, such as `1.0.1` | Updates descriptive information while preserving the published interface and schema baseline. |
| Backwards-compatible addition | Minor, such as `1.1.0` | Adds compatible outputs or capabilities after validation. |
| Accepted ownership transfer | Minor | Records the new accountable owner while preserving the existing interface commitments. |
| Breaking interface change | Next major, such as `2.0.0` | Creates a separate successor entry with a fresh ownership decision and its own published baseline. |

New releases progress in semantic order across the *Product family*. A declaration using an existing version is an idempotent retry only if it matches the previously accepted operation and the caller remains authorized. Changed content at the same version conflicts. A changed proposal awaiting ownership acceptance must be resolved explicitly because it changes what the owner was asked to accept.

Published output memberships are protected after first publication, including after containment or retirement.

The publication lifecycle moves forward. A published entry may remain Published, become Contained, or become Retired. A Contained entry can become Retired, and retirement is final. A successor can begin in Build while its predecessor retains its own lifecycle.

## 7. Preserve each release as immutable evidence

Every successful publication creates an immutable release containing the semantic version, ODPS declaration, stored YAML, expected output schema, publication checks, and publication provenance. The release and any associated membership, ownership, or current-release changes commit together. A failed operation leaves the previous published state intact.

The YAML shown or downloaded for a release comes from that release’s evidence. Where the publication path accepts original YAML as the release artifact, Marketplace preserves it verbatim. Where Marketplace generates a declaration or adds server-assigned identity, it stores the normalized publication artifact. Any historical YAML generated from immutable release evidence is labelled accordingly. If declaration evidence is missing, the interface shows that it is unavailable.

A metadata-only release carries forward the previous schema baseline. This prevents a description edit from silently adopting structural drift. A release that changes the interface requires the schema evidence applicable to that change.

## 8. Assess compatibility against the current published interface

A completed metadata scan assesses the latest published release of each affected Product entry using observations from the scanned Source System. The baseline includes the promised tables or views and their eligible direct columns, or the explicitly published columns for a column-only projection. Each assessment records the release, Source System, scan, and the evidence behind its findings.

| Compatibility | Meaning |
| --- | --- |
| Not assessed | The current release has no scan assessment yet. |
| Compatible | Every output Source System has sufficient current evidence and no breaking differences. |
| Broken | At least one Source System has demonstrated a backwards-incompatible change to the published interface. |
| Unknown | Coverage or schema evidence is insufficient to establish compatibility. |

Removing or renaming a promised table or column, changing a recorded type, or adding a required column under the breaking-change policy can make the current interface Broken. Partial scans, access restrictions, exclusions, and unrequested populations do not establish removal. Incomplete evidence cannot clear a previously demonstrated break. Recovery requires sufficient fresh evidence from the affected Source System, and the overall release becomes Compatible once every output Source System meets that standard.

For unstructured releases, scan compatibility reports whether the published OKF
bundle locations and both direct marker files are available. An interrupted or
denied listing leaves that evidence unverified. A later successful scan of the
restored bundles clears the availability finding. This assessment does not
evaluate Markdown content or the producer's validation evidence.

Compatibility is separate from the Product lifecycle. A Product can remain Published while its compatibility is Broken. Scans update assessment evidence without changing the published interface, release version, ownership, or business metadata. Publishing a new release resets compatibility to Not assessed for that release. Earlier findings remain available in history.

Permanent Source System deletion also marks a Published Product Broken if it removes an Asset promised by the current release. That finding records removal from the Marketplace catalogue, not deletion from the external platform, so it has no scan run ID. Retaining the Assets or removing only links outside the published interface does not change compatibility.

## 9. Make publication and compatibility understandable

A consumer should be able to identify the current release, its owner and domain, the outputs it promises, and any known compatibility issues. Product history should show how releases relate, who published them where provenance exists, and what was checked at publication. Current scan findings should identify the affected outputs and the difference between expected and observed structure.

Publication-time checks and current scan findings answer different questions. The first records the evidence available when a release was approved. The second describes what Marketplace has observed against that release since publication. Historical evidence remains subject to its own read permissions and does not confer access to live Assets.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Governance | Human, application, and agent workflows respect domain contribution settings, exact-domain memberships, and independent permissions. |
| Ownership | Each governed major has a fresh human decision. An ownership transfer takes effect only after acceptance and a successful release. |
| Publication | Validation, release creation, YAML storage, and state updates are consistent across channels. Concurrent or repeated submissions leave one authoritative result. |
| Versioning | Patch and minor changes preserve existing interface commitments. A successor preserves its predecessor’s release history and consumer relationships. |
| Compatibility | Complete scans detect breaking changes and verified recovery. Incomplete scans preserve uncertainty. Findings are tied to the exact release assessed. |
| Consumer experience | The catalogue and Product detail distinguish lifecycle, current release, compatibility, and consumer access. Historical YAML and publication evidence remain retrievable. |