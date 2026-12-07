# Contract YAML changes

The Data Product contract and Data Use Contract (DUC) viewers now share YAML/Changes modes, a unified document renderer, exact-line comparison, expandable context, section counts, change navigation and a responsive modal shell. DUC search remains available in both modes. The former DUC overview comparison banner, standalone/compact semantic comparison presentation and close-and-compare event are removed. The Revisions section retains immutable history and opens revisions in the modal. No comparison action changes the route.

## Release and revision history

The viewers read retained declarations and revisions through the existing authorized APIs.

- `GET /data-products/{id}/release-summaries?offset=…&limit=20` returns compact metadata in descending numeric semantic-version order, with release ID as a tie breaker. The viewer serializes pagination, deduplicates versions and advances the server offset independently of the deduplicated list. It reads only until the selected release and its next older release are known.
- `GET /data-products/{id}/releases/{version}/yaml` authorizes the selected historical release and returns its retained `yaml_text`, filename, release metadata, sections and recorded checks. The base and target each use this existing endpoint.
- `GET /data-use-contracts/{id}/revisions?offset=…&limit=25` authorizes the Contract and returns descending revision numbers. The modal owns its history pages independently of the parent workspace's partial choices.
- `GET /data-use-contracts/{id}/revisions/{revision_id}?include_document=true` authorizes the Contract before returning the selected persisted revision, including exact `odcs_yaml`, validation status and ODCS version. `parent_revision_id` supplies the immediate predecessor; ordered paginated history is the fallback for parentless later revisions.

Backend endpoints, permissions, lifecycle decisions, persistence and generated API types are unchanged. The now-unused frontend semantic-comparison wrapper was removed; the backend comparison capability and its generated contract remain available for other API consumers. No dependencies were added.

## How comparison works

`components/contracts/ContractViewMode.vue`, `ContractYamlDocument.vue` and `contractViewer.css` provide common presentation. `DataProductYamlDialog.vue` owns release selection, recorded checks and publication metadata. `OdcsYamlDialog.vue` owns revision selection, validation context, search query and a viewer-session artifact cache. It retains the accessible modal name “Open Data Contract · YAML” while showing the new “Data use contract” heading.

`services/contractYamlDiff.ts` compares the exact artifact lines without YAML parsing or serialization. Shared prefixes/suffixes are trimmed before a bounded Myers alignment of the remaining lines. Its cost follows the number of edits rather than the area between distant changes, so a few exclusions and a version update do not make an otherwise unchanged schema appear rewritten. Consecutive added/removed lines form one change group. Paired lines highlight the differing middle words while preserving identical token prefixes/suffixes and every original whitespace character. Vue renders only escaped text bindings.

CRLF and CR are normalized to LF for comparison only; final-newline edits receive an explicit notice. Copy/download always use the untouched target string and target filename. Empty persisted strings remain valid artifacts; absent strings are unavailable. Target, base and history failures are separate, including 403 messages. Independent request generations invalidate stale target/base/history work. An explicit base choice cancels any automatic predecessor lookup waiting on another history page. Switching modes reuses the loaded target, and DUC revision cache entries are discarded on reopening or changing Contracts.

For a legacy DUC comparison where exactly one revision lacks `effective_access`, the viewer defaults to a clearly labelled **derived comparison**. It calculates only the missing allowlist from that revision's recorded column and table policies, respecting exclusions and retaining masked columns. Both recorded JSON documents are rendered with consistent key ordering and formatting for this comparison only. Its notice explicitly identifies comparison-only line numbers and the normalization of formatting; **Compare exact stored YAML** restores the original artifact comparison. Missing recorded column policies produce an explicit notice and retain exact comparison. Neither stored revision nor YAML mode, Copy YAML or downloads is modified. Comparisons where both revisions already have the list, or neither has it, remain exact.

Product sections use each release's server anchors. DUC sections use actual top-level persisted ODCS keys, including schema/Data assets and Marketplace properties rather than inventing screenshot-only access-policy or obligation fields. Removed lines use base anchors; added lines use target anchors. Duplicate or invalid section anchors omit their counts. Unattributed lines are excluded from section totals, so attributed totals can be smaller than the overall count. This is a textual comparison and does not replace semantic compatibility or validation evidence.

Both viewers use pressed-state mode buttons, labeled selectors, real disclosure buttons with `aria-expanded`, old/new line gutters and explicit plus/minus markers. Change navigation wraps, announces its position and scrolls without animation. Expanding/collapsing retained context keeps keyboard focus on the control and preserves the editor scroll coordinates. The native shared dialog retains Escape handling, keyboard containment and opening-control focus restoration.

DUC search covers the entire clean YAML, revealing matching lines beyond the initial render window. Changes search covers displayed comparison rows, including both additions and removals and any expanded context. Match counts describe matching lines. Enter/Shift+Enter and next/previous buttons navigate matches. The query survives revision and mode switches within the session.

## Bounded rendering and limitations

Alignment retains at most 1,000,000 frontier cells and performs at most 1,000,000 frontier/line-comparison steps. Rewrites exceeding either budget fall back to one coarse removed/added region with an explicit message; every line remains represented. Large documents with sparse edits retain precise comparisons. Paired-line word highlighting is limited to 512 combined characters. Each document initially renders at most 1,000 lines/items, with controls to reveal more; navigation and YAML search reveal distant destinations automatically. Very large rewrites therefore have coarser grouping, and exceptionally long lines retain full-row highlighting without word emphasis. Large source strings still reside in browser memory.

Long lines scroll inside the document. On short mobile screens the modal body also scrolls so the document retains usable height and Close remains available. The screenshot comparison is visual, not a pixel-equality claim: current theme tokens, actual persisted schema keys, exact filenames, two line-number gutters and real calculated counts take precedence over illustrative screenshot content. Navigation and summary sit in the document header instead of duplicating them across the toolbar and sidebar. Existing publication checks remain available.

![ODPS viewer with additions, removals and stored release details](screenshots/readme-data-product-odps-changes.png)
