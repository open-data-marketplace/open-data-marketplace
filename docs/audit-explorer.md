# Audit Explorer

Open **Settings → Audit Explorer** as an administrator to investigate a change.
Start with a subject, actor or text search. Refine the time range and filters,
then expand an event to inspect related subjects and permitted field changes.
Open a subject timeline to follow related events, or export the filtered view
for further analysis.

## Design and architecture

Use the supplied Foto 1.jpg as visual authority. Keep the Settings modal,
existing navigation entries and Audit log intact. Vue components own interaction,
a local composable owns request state, the existing API transport owns session
handling, and generated OpenAPI types describe server contracts. No new library.

## Search and pagination contract

Administrator browser sessions only; all responses (including errors) are
`Cache-Control: no-store`. Search/filter/detail/export reads create no mutation
receipts. Authentication refusals retain the application's security logging.

New reads live below `/admin/audit-log`: `/records`, `/records/{id}`,
`/statistics`, `/subjects`, `/export`. Details accept the receipt's numeric ID or
UUID event ID. Legacy receipts use their numeric ID and are never backfilled.

Search uses exact event/subject/actor identifiers and literal current-name
matches. Name lookup is restricted to at most 10,000 candidate events in the
selected period and their referenced entity IDs; broader text searches return
422 with instructions to narrow filters. Protected JSON and free-text event
payloads are never searched. Current names are labels, not historical evidence;
deleted names are not searchable. Legacy canonical identity is inferred only for
known root physical tables, never child IDs. Unknown legacy subjects remain
unclassified rather than acquiring invented identities.

A date window defaults to the last 30 days and is limited to 366 days. Naive
input dates are rejected; UTC offsets are accepted. The upper bound is exclusive.
Signed, administrator-bound cursors expire after one hour, preserve the original
window and maximum receipt ID, and bind the filters. Ordering is timestamp DESC,
receipt ID DESC. Receipts allocated above the initial maximum ID, including
backdated inserts, are excluded until refresh. A transaction which allocated a
lower ID before the first search but commits later may become visible on a later
request; this is a stateless insertion ceiling, not a retained cross-request MVCC
snapshot. Previously visible immutable events retain stable cursor ordering. Retention deletion may remove events; current-name changes may change
text matches. Cursor navigation never uses OFFSET. KPI aggregates and a page are
read in the same database transaction; the cursor ceiling applies to totals too.

Statistics count distinct canonical (type, ID) subjects across primary and linked
associations; anonymous/unknown actors are excluded, other actors use typed stable
IDs. Legacy NULL source/outcome remain unknown and are not silently called API or
success. Export rejects more than 5,000 matches, retains IDs/UTC timestamps and
uses the same filters/snapshot. CSV cells are quoted and spreadsheet formulas
neutralized. JSON retains structured redaction and missing-state markers.

## API contracts

All endpoints are GET reads under `/admin/audit-log`, require an enabled human
Administrator browser session and reject bearer credentials. Every response,
including 401, 403, 404 and 422, has `Cache-Control: no-store`.

| Endpoint | Contract |
| --- | --- |
| `/records` | `AuditExplorerPage`: items, SQL statistics, next cursor, root snapshot, effective date window and submitted filters. `limit` defaults to 25 and is capped at 100. |
| `/records/{identifier}` | One `AuditExplorerEntry`, by numeric receipt ID or UUID; 404 when absent. Includes safe retained fields, current labels and every linked subject. |
| `/statistics` | `event_count`, `subjects_changed`, `unique_actors`, `latest_event_at`; accepts the same filters and optional `snapshot`. |
| `/subjects` | All 14 `{value,label}` canonical subject options; administrator-only. |
| `/export` | Same filters, optional `snapshot`, and `format=csv|json`. Attachment download; rejects more than 5,000 matching events. |

Shared query parameters: `q`, `subject_type`, `subject_id`, `actor_kind`,
`actor_id`, `operation`, `source`, `outcome`, `data_domain_id`,
`application_domain_id`, `date_from`, `date_to`. Subject/actor IDs require their
corresponding type. Search additionally accepts `cursor` and `limit`.

Backend vocabularies, not the illustrative prompt values, determine choices:

- Actors: user, agent, application, assistant, system, anonymous.
- Actions: create, update, delete, import, publish, approve, reject, assign,
  unassign, enable, disable, revoke, restore, authenticate, authorize.
- Sources: api, mcp, import, worker, system, assistant. API events are not labelled
  UI because the retained source does not prove a browser origin.
- Outcomes: success, failure, denied. Legacy NULL remains unknown; it is included
  by All outcomes, not by the default Succeeded filter.

Exact numeric identifiers and event UUIDs bypass bounded name discovery. Other
text searches inspect at most 10,000 candidate receipts and current names fetched
by their finite referenced IDs. Human name search includes current display/full
name and username; independent actors retain their own typed identities. No
LIKE scan of JSON, historical descriptions or protected values is performed.

A subject filter matches primary **or linked** subjects. Statistics count all
canonical subjects affected by the matching events, not just the selected subject.
Primary associations are deduplicated against the primary subject columns. Actor
statistics count distinct `(actor_kind, stable identity)` pairs and exclude
anonymous/unknown identities. Deleted actors with retained IDs remain countable.

## UI behavior

Table is the default; timeline groups the same page by local date. Switching views
keeps filters, snapshot and expansion. Search submits on Enter or Search; every
filter submission resets pagination. Clear filters resets identities, domains,
source/outcome and text, returning to a 30-day window with all outcomes. Previous
navigation reuses the original snapshot instead of resetting the insertion ceiling.
Superseded requests are aborted and ignored; a failed request does not display
zero KPIs or relabel old results. Error states provide Retry search.

Domain dropdowns reuse existing bounded `/domains` and `/application-domains`
endpoints (100 suggestions each). More filters supports exact subject, actor and
historical domain IDs; it explains current-name search and timezone limits. This
keeps deleted or out-of-suggestion identities accessible without loading whole
identity directories. Both domain selectors are searchable within those suggestions.

Expanded rows share one details component with timeline. Before, after, absent,
NULL, not captured, omitted-too-large and redacted values remain distinct. Large
values have an explicit Show full value disclosure; the underlying evidence is
not truncated. The old value uses neutral chrome, new values use semantic green,
and removed values have a labelled before value with muted red treatment.
Revision pointers display their recorded type/ID/hash instead of duplicating
revision documents. Identifier copying reports success or provides manual-copy
recovery. Linked chips filter by typed stable identity; arbitrary database text
never becomes a navigation route.

## Security and retention

Authorization is repeated in reusable read services, before queries, as well as
using the existing browser-session dependency. External applications and MCP
credentials cannot access any explorer endpoint. Snapshot signatures are scoped
to this feature, administrator ID, exact filters and expiry; they do not grant
access without a current authorized session. Invalid/tampered/stale cursors return
422 and instruct the administrator to refresh.

The writer's retention policy is preserved. Read-time field-policy checks fail
closed for private/unregistered fields and reject copied revision content;
nested secret-key redaction also applies to metadata and exports. Credential
references identify credential records only. CSV quotes every cell and prefixes
spreadsheet formula/control-character cells. JSON preserves retained state markers.
Exports use the submitted filters and original snapshot, never an unrestricted
catalogue dump. Errors remain deliberate HTTP errors rather than internal SQL or
exception details.

## Demo catalogue events

The [demo catalogue](demo-data.md) includes synthetic audit events for
Business Terms, Data Use Contracts, Data Products and Use Cases. Search
for `Demo Audit Explorer` to find example external actors. Use the Customer
Data Domain or a subject filter to investigate related human events. The
examples are labelled as synthetic and do not change the underlying catalogue
records. Running the seed again adds only missing examples.

## Boundaries and known limitations

- Current-name searches cannot recover historical names of deleted entities.
  Canonical/physical stable IDs remain available. Child-only legacy receipts are
  not assigned invented canonical subjects.
- Name searches above 10,000 candidate receipts require narrower filters; exact
  numeric IDs and UUIDs remain available. Search windows are capped at 366 days;
  export is capped at 5,000 events. There is no background export job.
- The insertion ceiling excludes later-allocated receipts, including backdated
  inserts. Previously allocated transactions that commit late can become visible;
  retention deletion can remove records, and current-name edits can change text
  matches. There is no retained cross-request database transaction. Refresh begins
  a new ceiling.
- Existing revision UIs do not expose one verified common deep-link contract for
  all retained revision types. References are shown; linked subjects offer safe
  explorer filtering. Full revision documents are not duplicated.
- Production-scale query performance is not proven by the small fixture plan.
- The ordinary development catalogue remains blocked by migration 0099's existing
  publication-data prerequisite. It was not repaired, reset or relabelled. Browser
  and database validation use isolated catalogues.
