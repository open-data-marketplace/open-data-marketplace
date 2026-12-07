# Unity Catalog scanning: functional design

## Purpose

Unity Catalog scanning gives Marketplace a reliable, governed inventory of the
technical data Assets people can discover and use. It connects the structure
reported by a Source system with Marketplace's Data Domains, curated knowledge,
Data Products and dependency information.

The scanner reads metadata. It does not read business-table records, download
file contents or change objects in the connected environment. Successful
scanning does not grant anyone permission to use the underlying data.

The design balances three responsibilities:

- Reflect what the Source actually reports, including the limits of that evidence.
- Preserve the identity, stewardship and history of existing Marketplace Assets.
- Import only the scope approved by administrators and narrowed by authorized teams.

## Connection choices and their meaning

Marketplace offers two Unity Catalog Source choices. They share the same
mapping, ownership, identity and lifecycle rules.

| Source choice | Way of working | What the operator needs to consider |
| --- | --- | --- |
| Unity Catalog (REST) | Reads structural metadata from the Unity Catalog service. Supports compatible standalone and hosted installations. | Basic inventory does not require a SQL warehouse. Available objects and detail depend on the deployment and the configured identity's access. |
| Unity Catalog Databricks-native | Uses the selected Databricks SQL warehouse to enumerate structural metadata. Unity Catalog service responses supply the provider identities needed to recognize objects reliably. | Requires warehouse access as well as workspace metadata access. A warehouse failure remains a failed native discovery; it does not silently switch to a different inventory method. |

Optional enrichment and runtime lineage can also use a warehouse on a compatible
REST Source. These extend that Source's existing inventory rather than creating
a second registration or a duplicate hierarchy.

Neither choice promises complete visibility or universal performance superiority.
Marketplace respects the capabilities and permissions of the actual environment.
Objects visible through one provider interface may have different detail or
visibility through another.

The operator supplies and maintains the Source's connection and credentials.
Credentials remain private. An explicitly controlled local installation may
permit anonymous access; hosted connections use the configured authenticated
access. A connection test establishes reachability and the access it actually
checks, not permission to inspect every object or proof of a complete inventory.
For a Databricks-native Source, the configuration test lists the SQL warehouses
visible to the configured identity, selects the first if there is no visible
current choice, and verifies execution on the selected warehouse. The picker
shows the warehouse name, ID, and state. Changing the selection requires testing
again before saving. For a REST Source on a Databricks workspace, the same test
can populate the picker without starting a warehouse for metadata-only setup.
If no warehouse is available, the optional selection can remain empty and a
successful REST test still permits saving.

## Decide the business scope before scanning

### Administrator catalog mappings

Administrators decide which catalogs Marketplace may scan and how their Assets
are assigned to Data Domains.

A catalog is eligible only when it matches a published Include mapping and is
not excluded. An inclusion can assign a Data Domain; an inclusion without a
Data Domain is explicitly Enterprise shared. Exclusions have no target Domain.

Names can be selected exactly or through supported patterns. A pattern can apply
to future catalogs, even when it currently matches none. Distinct mappings must
not overlap, including when their actions or Domains agree. Marketplace requires
the ambiguity to be resolved rather than choosing a winning rule.

A catalog with no matching mapping needs review and is not scanned. An empty
selection, no Include mappings or an Exclude-only configuration never means
“scan everything.” A request may narrow the published scope, but cannot enlarge it.

### Team Filter Groups

A Filter Group lets an authorized team narrow the scope inherited from a
published Include mapping. Teams can exclude catalogs, schemas or tables and
their descendants. They cannot change the inherited Data Domain, include an
administrator-excluded catalog or extend the administrator's authority.

All applicable exclusions combine. Removing one exclusion does not restore an
object while another still applies. A group follows its linked mapping's
matching catalogs, including future matches. Changing that mapping must not
silently broaden or disconnect the team's filters.

### Review and publication

Catalog-name discovery supports these decisions without importing the full
hierarchy. It can take place independently while a metadata scan is running.
An unavailable listing is reported as unavailable; it is not shown as an empty
inventory.

The mapping experience distinguishes catalogs that need review, are included,
are excluded or have conflicting mappings. Its coverage indicator measures how
many catalogs have an Include or Exclude decision. It does not measure imported
Assets or prove that the Source is completely visible. Search and team filters
do not change that mapping-coverage measure.

Edits remain provisional until an authorized publication succeeds. Marketplace
validates the complete proposed configuration, including overlaps, team-filter
relationships and concurrent edits. A failed publication preserves the previous
published configuration and the draft. Conflicts prevent publication; undecided
catalogs can remain for later review.

Publishing mappings does not start a scan or immediately rewrite existing Asset
assignments. The next metadata scan applies the published decisions to eligible
observations. Unsaved team-filter edits likewise have no execution effect.

## What the inventory represents

The ordinary data hierarchy is a Source system containing Catalogs, then Schemas,
then Tables or Views and their Columns. Optional Volume discovery adds Volumes
and their Directory and File contents.

Supported physical table kinds are represented as Tables, and supported view
kinds as Views, while retaining the provider's more specific classification.
An unknown kind is reported rather than silently treated as a Table.

Column metadata includes available names, types, native type descriptions,
nullability, order and numeric details. An unavailable value remains unavailable;
it is not invented as zero, false or an empty definition. View definitions can
be collected when requested and available, but are treated as descriptive
metadata rather than instructions to execute.

A discovered catalog name is not the same as an imported hierarchy. Likewise,
a provider supporting additional object types does not mean Marketplace imports
them automatically.

## How a metadata scan proceeds

### 1. Accept and identify the request

An authorized operator, schedule or application requests a scan. Marketplace
records the accepted work so its progress and outcome remain traceable. Acceptance
means the request is queued; it does not mean the scan has finished successfully.
Equivalent requests may reuse eligible existing work instead of creating
unnecessary duplicate processing.

### 2. Establish the permitted working scope

The scan uses an identified version of the published mappings, team filters,
connection and requested Asset types. Current execution authority is checked
throughout processing, including before results become effective.

If relevant access or configuration changes, affected work cannot continue under
outdated assumptions. A new scan may be required to use the current settings.
Removing an exclusion does not silently expand a scan already in progress.

### 3. Discover eligible metadata

Marketplace works through the approved hierarchy, applying exclusions before
traversing excluded descendants. It does not import excluded objects merely to
record that they were excluded.

The selected Source choice determines how structural facts are obtained. For
Databricks-native scans, the warehouse-reported structure determines which objects
are being discovered. Other Source responses confirm their identity; they do not
add objects outside that structure or conceal a warehouse discovery failure.

Warehouse reads may combine a bounded set of already approved schemas in the same
catalog. Each schema retains its own coverage outcome; combining reads never
turns incomplete or restricted visibility into proof of absence.

Every relevant part of the selection carries its own coverage outcome. A healthy
schema can provide useful observations while another schema is inaccessible.
Finishing the visible results is distinct from proving that those results are
complete and unfiltered.

### 4. Validate identities and relationships

Before applying identity changes, Marketplace checks that the collected evidence
is consistent. Provider identity, Source context and the verified parent hierarchy
establish which existing Asset an observation belongs to. Ambiguous or conflicting
evidence is held back or prevents completion; names alone are not used to guess
which object should be replaced.

### 5. Apply observations without resetting governance

New eligible objects become Marketplace Assets. Existing objects retain their
identity and receive supported technical updates. Parent relationships follow
the verified hierarchy.

Technical observations remain distinguishable from curated Marketplace content.
The scan respects explicit business assignments, steward-owned definitions,
manual relationships and existing governance history. Provider ownership or
privileges are observations about the Source, not instructions to reassign
Marketplace business ownership or grant Marketplace permissions.

### 6. Reconcile only what the evidence supports

Marketplace distinguishes changed metadata, unchanged observations, exclusion,
limited visibility and proven absence. It considers an Asset missing only when
complete, authorized evidence establishes absence within the relevant scope.

### 7. Finalize and explain the result

The scan completes its required identity, coverage and readiness checks and
assesses relevant Data Product compatibility. Assets from already confirmed
parts may be visible before the whole scan finishes. A plausible Asset count
alone does not establish that the scan is ready or complete.

The result reports what was observed, updated or retained, which parts could not
be verified, and why. Optional enrichment and lineage have their own outcomes;
their status must remain distinguishable from structural inventory readiness.

Compatibility assessment uses confirmed technical facts and qualified coverage.
A failed or restricted read cannot certify that an existing Data Product still
meets its release, and cannot by itself prove that promised Assets were removed.
Published release baselines and manually maintained relationships are preserved.

## Identity, renames and historical continuity

A provider's stable identifier takes precedence over a display name where that
identifier is available. A verified rename or move can therefore update the
Asset's name or position without breaking its history, Product references or
curated relationships.

The same name appearing later with a different provider identity is not assumed
to be the old object returning. Losing a previously available identity also does
not justify merging by name. Source context and namespace boundaries remain part
of identity; separate Source registrations are not automatically merged because
their hostnames or catalog names happen to match.

These rules apply to rescans and recovery as well as first imports. Repeated
observations must not create duplicate Assets or duplicate supporting evidence.

## Visibility, exclusion and absence are different decisions

| Situation | Marketplace interpretation |
| --- | --- |
| Metadata was observed and its identity is valid | Record the observation and apply permitted technical changes. |
| The object is excluded or outside the request | Do not traverse or refresh its Asset metadata. Preserve its retained identity and governance. |
| Access was denied or the provider exposes only limited metadata | Report the visibility limit and retain previously known objects that could not be verified. |
| A read failed, was interrupted or reached a processing limit | Keep the affected coverage incomplete. Do not interpret the missing remainder as an empty result. |
| An optional capability is unsupported or not requested | Report that distinction without claiming that the corresponding metadata does not exist. |
| Complete, authorized discovery proves an object absent | Mark the retained object missing according to lifecycle rules, preserving history and references. |

Permission-filtered hosted listings can finish successfully while visibility
remains unverified. This can produce a partial outcome even when every positively
observed Asset was imported correctly. Warehouse results do not remove that
uncertainty merely because a metadata request completed.

Exclusion changes scan eligibility, not source availability. It does not mark
an Asset missing, restore a previously missing Asset or refresh an unvisited
Asset's last-seen time. Excluded Assets are omitted from ordinary discovery and
new-selection experiences, with an explicit way to include them in relevant
views. Authorized direct access and existing governance references remain
subject to their normal permissions. Exclusion itself is not access control.

When an exclusion is removed, a later authorized scan reconciles against the
retained identity. Permanent removal requires a separate authorized cleanup with
dependency checks; it is not a consequence of an incomplete scan.

## Optional enrichment, file inventory and lineage

### Additional technical and governance metadata

Where configured and permitted, enrichment adds supported details such as
constraints, provider tags, reported privileges and available definitions to
existing eligible Assets. It does not create a parallel Catalog, Schema, Table
or Column hierarchy, or use unresolved matches to invent Assets.

Enrichment preserves explicit existing values and curated content. Missing
supplementary values are not instructions to clear earlier facts. Provider tags
remain distinguishable from manual labels, and provider privileges do not become
Marketplace access rights.

Provider audit observations are an independent optional source of operational
evidence, distinct from Marketplace's own audit history. Collection is scoped,
minimized and subject to retention limits; it is not a collection of raw business
records or a copy of every provider request.

### Volumes, directories and files

Volume and file discovery require explicit enablement and their own access.
Available file metadata can include names, location, size, modification time and
containment. Discovery lists contents without downloading the files themselves.

The connection must support the relevant managed file access, or the explicitly
configured local shared-storage arrangement. A reported storage location alone
is not permission to browse arbitrary storage. Traversal has limits, and reaching
a limit or being denied access leaves the affected area incomplete.

### Independent lineage refresh

Lineage describes dependencies between existing eligible Assets. It can be
requested and scheduled independently after structural metadata has established
the relevant identities. A metadata scan does not implicitly refresh lineage,
and a lineage refresh does not require rediscovering the whole hierarchy.

Supported evidence can come from provider-declared dependencies and, on
compatible Databricks connections, observed table-level or column-level runtime
events. Both ends of a relationship must resolve to eligible Assets within the
same Source. Excluded, ambiguous or unknown endpoints are reported rather than
turned into placeholder Assets or guessed links.

Different observations can support the same visible dependency while retaining
their provenance. Missing or partial observations do not delete earlier or manual
relationships. Stored view definitions are not parsed to invent dependency claims.

Historical event collection uses bounded periods, allows for reporting delays
and overlaps completed periods to avoid losing late observations. Only complete
accepted work advances its progress boundary. An empty successful period is not
proof that no dependencies exist.

## Reliable execution and recovery

Work is bounded so that large environments cannot cause unlimited processing.
Only the currently authorized execution can make results effective. A superseded
or cancelled execution must not publish late results after ownership has changed.

Confirmed progress is kept separate from work still in flight. Where validated
progress is available, a recovery can reuse it; otherwise processing may need to
restart. Repeating work preserves identity and avoids duplicate results. An
unfinished unit is never treated as successfully completed merely because some
objects were returned.

Cancellation stops further work and prevents later unauthorized updates. Previously
confirmed observations and history are retained. Leaving a screen only stops
watching progress; it does not cancel the underlying request.

An operator can distinguish queued and running work from complete, partial,
failed and cancelled outcomes. Useful explanations identify the affected scope,
visibility limits and recoverable problems without exposing credentials or
sensitive provider responses.

## Performance without weakening meaning

The goal is to make the approved inventory usable sooner, including on unchanged
rescans. Marketplace narrows reads early, collects related metadata together,
reuses short-lived observations within their valid scope and avoids unnecessary
repeat updates. These efficiencies cannot replace evidence that an object was
actually observed or that the relevant part of the scope was completely covered.

Independent catalogs may be processed alongside one another when enabled and
within shared Source and provider capacity. Identity consistency and final
readiness still require a complete view of the relevant evidence. Increased
parallelism must not weaken authorization, make absence assumptions or permit
conflicting Source updates.

An unchanged rescan still checks the Source. It is not a promise that the provider
supplies only changes since the last scan. Unchanged business metadata remains
unchanged, while observation information can advance for objects genuinely seen.

Operational assessment considers waiting, discovery, validation, application and
finalization together. Fast provider reads or matching object counts alone do
not establish a fast, correct, usable inventory. Optional work is assessed
separately where it continues independently.

## Example: a governed Customer inventory

An administrator includes catalogs matching a Customer naming pattern and assigns
them to the Customer Data Domain. An authorized team adds a Filter Group that
excludes sandbox schemas. Publication makes those decisions effective for future
scans without immediately starting one.

The next scan imports eligible Catalogs, Schemas, Tables, Views and Columns that
the configured identity can actually inspect. Sandbox descendants remain outside
the scan. A future catalog matching the published pattern inherits the mapping
and applicable team filters.

If the provider renames a Table while keeping its identity, Marketplace preserves
its Asset and existing references. If access to a schema is later denied, the
next scan reports limited coverage and retains the unseen Assets; it does not
declare them deleted or treat their Data Products as newly verified.

A later independent lineage refresh can add confirmed dependencies between the
imported Assets. Publishing a Data Product or deploying an approved sharing
arrangement remains a separate governed action; a scan does not perform it.
