// Walkthrough content links to deployed operations; request bodies remain owned by backend OpenAPI.
export interface DeveloperGuideStep {
  title: string
  paragraphs: string[]
  operation?: string
  query?: Record<string, string | number>
  expected?: string
}

export interface DeveloperWalkthrough {
  id: string
  label: string
  title: string
  intro: string
  steps: DeveloperGuideStep[]
}

export const developerWalkthroughs: DeveloperWalkthrough[] = [
  {
    id: 'asset-description',
    label: 'Update Asset descriptions',
    title: 'Update an Asset description',
    intro:
      'Find a retained Asset, replace or clear its live catalogue description and verify the saved value. The application remains the audit actor.',
    steps: [
      {
        title: 'Enable description access',
        paragraphs: [
          'Select asset_read and asset_metadata_write in Settings → External apps. New write permissions start disabled. Set BASE_URL and APPLICATION_TOKEN. The Asset must be readable and scan-eligible in the application’s exact effective Data Domain, with catalogue contributions enabled. This grant does not assign ownership, edit technical fields or publish a Product.',
        ],
      },
      {
        title: 'Find the retained Asset',
        operation: 'list-assets',
        query: { search: 'accounts', asset_type: 'table' },
        paragraphs: [
          'Replace the illustrative search or type filter, inspect the Qualified Name and Source identity, and save the selected items[].id as ASSET_ID. Continue with offset/limit until offset + items.length reaches total when needed. Use the Asset ID, not a catalog inventory ID or Source System ID.',
        ],
        expected:
          '200 OK: the selected retained Asset belongs to the token’s exact domain. Search results do not grant rights outside that scope.',
      },
      {
        title: 'Review the current description',
        operation: 'get-asset',
        paragraphs: [
          'Set ASSET_ID and read its current description before replacing it. This endpoint needs no ETag or expected_version. Coordinate concurrent authors: a later successful description write can replace an earlier value.',
        ],
        expected:
          '200 OK: retain the current description and Asset identity so you can reconcile an uncertain write response.',
      },
      {
        title: 'Set or clear the description',
        operation: 'update-asset-description',
        paragraphs: [
          'Replace description in the backend-provided JSON example with the intended text, up to 1,000 characters. Surrounding whitespace is trimmed. Send JSON null to clear the value; an empty or whitespace-only string stores an empty string. The description field is required and unrelated fields are rejected. Quoted JSON heredocs do not expand shell variables.',
        ],
        expected:
          '200 OK: the metadata receipt includes id, description and updated_at. Ownership, Qualified Name, technical metadata and historical Product declarations remain unchanged; ordinary steward-maintained field rules apply.',
      },
      {
        title: 'Verify and reconcile retries',
        operation: 'get-asset',
        paragraphs: [
          'Read the same ASSET_ID and compare the saved description. After a timeout, read before retrying rather than overwriting intervening changes blindly. Repeating the same value still needs permission but adds no duplicate semantic history. Invalid credentials return 401; missing grants or paused contributions 403; missing/foreign/scan-excluded Assets 404; persistence conflicts 409; invalid or unsupported fields 422.',
        ],
        expected:
          '200 OK: the live catalogue serves the intended description. Asset changes, previous-state history and application audit attribution commit together.',
      },
    ],
  },
  {
    id: 'catalog-scanning',
    label: 'Scan an authorized catalog',
    title: 'Scan an authorized catalog',
    intro:
      'Select persisted authorized Unity Catalog scope, queue one metadata scan and inspect its completed readiness evidence. Scanning does not publish a Data Product.',
    steps: [
      {
        title: 'Arrange the Source and scan grants',
        paragraphs: [
          'A Source administrator must configure the Unity Catalog connection and published scan scope first. Select catalog_scan_scope_read, catalog_scan_submit and catalog_scan_job_read for the External application; add asset_read if you want to inspect retained Assets afterward. Set BASE_URL and APPLICATION_TOKEN. These grants do not configure Sources, broaden provider privileges or grant Product publication.',
        ],
      },
      {
        title: 'Choose a current authorized catalog',
        operation: 'list-scan-scope',
        paragraphs: [
          'Read all required pages with offset/limit and total. Save source_system_id, catalog_id and scope_revision from the same selected item. Scope listing uses persisted inventory and reports live_existence_verified: false; it does not contact the provider or prove that the remote catalog still exists. Do not construct IDs from a catalog name.',
        ],
        expected:
          '200 OK: each item describes authorized scope in the application’s exact Data Domain. An empty page grants no scan authority; ask the Source administrator to review discovery, policies and domain assignment.',
      },
      {
        title: 'Submit one catalog with a retained retry key',
        operation: 'queue-catalog-scan',
        paragraphs: [
          'Set IDEMPOTENCY_KEY to a new nonblank key of at most 128 characters and retain it with the original body. Replace source_system_id, catalog_id and expected_scope_revision in the quoted JSON itself. After an uncertain response, retry the same body and key; do not silently substitute a newly read scope revision. The application credential, not a human session, submits the job.',
        ],
        expected:
          '202 Accepted: save the public id as JOB_ID, plus status_url or Location. Retry-After: 5 recommends five seconds between polls. Identical retries return the original job, with 202 while active and 200 when terminal; changed content under that key returns 409.',
      },
      {
        title: 'Poll the application’s own job',
        operation: 'get-catalog-scan',
        paragraphs: [
          'Set JOB_ID to the returned public UUID, not an internal Source scan-run ID. Poll status_url or this endpoint while status is queued or running, respecting Retry-After. Only the submitting application can read the job. Keep its original credential valid through execution: rotation, expiry or revocation can prevent later commits, even though a valid rotated token may poll the registration’s retained job.',
        ],
        expected:
          '200 OK: inspect metadata outcome, target_observed, complete and committed counts separately from lineage status. Terminal status is succeeded, partially_succeeded, failed or cancelled. Already committed valid batches may remain after a later failure.',
      },
      {
        title: 'Assess readiness and handle conflicts',
        operation: 'get-catalog-scan',
        paragraphs: [
          'Use readiness.ready_for_publication_validation, not lifecycle status or a count alone. Readiness is historical completed-catalog evidence; it reserves no Assets and still requires current Product publication validation. A lineage-only failure can leave metadata ready; partial metadata cannot. A completely scanned empty catalog can still have no publishable table.',
          'On 409 SCAN_SCOPE_CHANGED, refresh scope before preparing a new submission. SOURCE_BUSY means another Source run is active and does not expose that job or consume this key. Invalid credentials return 401; missing grants 403; missing/hidden scope 404; invalid input 422; rate limits 429 with Retry-After. Do not retry every failure as a new independent job.',
        ],
        expected:
          '200 OK: readiness and sanitized error codes explain the next action. With asset_read, inspect retained Assets separately using source_system_id and catalog_id filters; job counts are not an Asset list.',
      },
    ],
  },
  {
    id: 'manual-assets',
    label: 'Maintain Manual Assets',
    title: 'Maintain Manual Source Assets',
    intro:
      'Create and maintain physical metadata on an existing Manual Source using its explicit source-specific application grant. Stable Asset IDs survive supported renames.',
    steps: [
      {
        title: 'Obtain the Manual Source grant',
        paragraphs: [
          'Ask a Marketplace administrator to configure an active Manual Source and grant this registration manual_asset_maintenance:{source_system_id}. The application, Source and maintained Assets must share the exact Data Domain. This is a separate per-source grant; global API permissions and Product publication grants do not replace it or become prerequisites. Set BASE_URL, APPLICATION_TOKEN and SOURCE_CODE to the supplied Source code, such as legacy_claims.',
        ],
      },
      {
        title: 'Read existing Manual Assets',
        operation: 'read_assets_manual_sources__source_code__assets_get',
        paragraphs: [
          'List bounded pages using limit and after_id. Continue with the returned next_after_id until it is null; Manual maintenance uses a cursor, not offset/total. Save existing global_asset_name, id and opaque version values before changing anything. An archived locator still reserves its name, so check existing records before creating another.',
        ],
        expected:
          '200 OK: a page contains items and next_after_id. IDs identify Marketplace Assets; global names identify the selected Manual Source and exact current path.',
      },
      {
        title: 'Create a Table or View',
        operation: 'create_asset_manual_sources__source_code__assets_post',
        paragraphs: [
          'The example creates a Table named Policies. Replace every legacy_claims occurrence in the JSON global_asset_name with SOURCE_CODE; the quoted JSON does not expand shell variables. A global name has the form legacy_claims::manual://legacy_claims/Policies, or legacy_claims::manual://legacy_claims/schema/audit/Policies for a schema-qualified Table. Names are case-sensitive and each identifier segment needs canonical UTF-8 percent encoding.',
          'Use asset_type view for a View. To create a Column instead, use asset_type column, append its name to the parent path and supply parent_global_asset_name. Only Columns accept data_type, nullable and positive ordinal_position. The per-source grant cannot create a Source or govern another Source’s Assets.',
          'After an uncertain creation response, look up the same global name before retrying. Compare the returned identity and content; a name conflict alone does not prove that your request created the existing record.',
        ],
        expected:
          '201 Created: retain id, global_asset_name and version. A duplicate locator, including an archived one, returns 409; creation has no idempotency-key contract.',
      },
      {
        title: 'Read one current locator',
        operation: 'read_assets_manual_sources__source_code__assets_get',
        query: { global_asset_name: 'legacy_claims::manual://legacy_claims/Policies' },
        paragraphs: [
          'Replace the example query value with the full returned global_asset_name. Let the HTTP client encode the complete query parameter; retain canonical percent escapes inside the locator. Exact lookup returns one Asset rather than a page. Refresh this read before an edit and copy version exactly without parsing or incrementing it.',
        ],
        expected:
          '200 OK: use the returned current global_asset_name and version for the next mutation. The version is an opaque body field, not an If-Match header.',
      },
      {
        title: 'Apply a version-guarded metadata edit',
        operation: 'update_asset_manual_sources__source_code__assets_patch',
        paragraphs: [
          'Replace global_asset_name, version and description in the backend example with the current values and intended edit. Omitted metadata fields preserve their values; explicit null clears an optional field. Supply Column-only metadata only for a Column. A stale version returns 409: reread and reconcile rather than replaying stale edits.',
        ],
        expected:
          '200 OK: save the new version before another change. The application is the audit actor; read back the same locator after an uncertain response.',
      },
      {
        title: 'Rename with identity preserved',
        operation: 'relocate_asset_manual_sources__source_code__assets_relocate_post',
        paragraphs: [
          'For an intentional rename or move, use the current locator and version, plus new_global_asset_name. A Column also supplies its intended parent_global_asset_name. Renaming a Table or View updates its Column locators atomically while retaining Asset IDs. Use the returned locator and version for future reads and edits.',
        ],
        expected:
          '200 OK: identity is preserved. Archive Columns before archiving their parent; archive/restore use their separate reference operations with current versions. Invalid credentials return 401, missing grants or paused contributions 403, hidden/missing records 404, stale/inactive/conflicting state 409 and invalid locators or fields 422.',
      },
    ],
  },
  {
    id: 'asset-ownership',
    label: 'Update Asset ownership',
    title: 'Update Asset ownership',
    intro:
      'Find an Asset and a human User ID, assign an explicit Data Owner, then verify the saved assignment. Use an External application token; the application remains the audit actor.',
    steps: [
      {
        title: 'Enable the required access',
        paragraphs: [
          'In Settings → External apps, select asset_read, asset_ownership_write and domain_responsibility_read. These permissions start disabled. Set BASE_URL to the API base URL and APPLICATION_TOKEN to the application token. The Asset must be scan-eligible in the application’s exact effective Data Domain, and catalogue contributions must be enabled.',
        ],
      },
      {
        title: 'Find the Asset',
        operation: 'list-assets',
        query: { search: 'accounts', asset_type: 'table' },
        paragraphs: [
          'Select this request in the example panel. Replace the search text or Asset type as needed. Save the selected items[].id as ASSET_ID; use IDs and Qualified Names to distinguish similar names. For paginated reads, advance offset until offset + items.length reaches total.',
        ],
        expected:
          '200 OK: items contains only readable in-domain Assets. Save the numeric Asset ID, not its Source System ID or Qualified Name.',
      },
      {
        title: 'Look up the human owner',
        operation: 'list-domain-responsibilities',
        paragraphs: [
          'Find the intended person by display_name and roles. Save items[].user_id as OWNER_ID, not an assignment-row ID. The roster lists current domain responsibilities; it is a lookup aid, not an ownership eligibility rule. The Asset API accepts an existing human User ID even when that User has no domain role.',
        ],
        expected:
          '200 OK: each person has user_id, display_name and roles. No email or account-management authority is exposed.',
      },
      {
        title: 'Assign the explicit Data Owner',
        operation: 'update-asset-ownership',
        paragraphs: [
          'Set ASSET_ID in your shell. In the backend-provided JSON example, replace data_owner_id with the numeric OWNER_ID before running it. JSON inside the quoted heredoc does not expand shell variables. This request changes ownership only; description updates require the separate asset_metadata_write grant and endpoint.',
        ],
        expected:
          '200 OK: data_owner_id equals the chosen User ID and data_owner_since records the assignment date. Repeating the same owner preserves that date; null clears the explicit assignment and restores normal inherited ownership without rewriting descendants.',
      },
      {
        title: 'Verify and handle failures',
        operation: 'get-asset',
        paragraphs: [
          'Read the same ASSET_ID and verify its explicit data_owner_id. No ETag or expected_version is required by these Asset endpoints. Reconcile the current value after an uncertain response before retrying. A 403 means missing current grants or paused contributions; 404 covers hidden/missing Assets or a missing User; 409 indicates a persistence conflict; 422 means invalid input.',
        ],
        expected:
          '200 OK: the saved explicit owner matches the update. Ownership metadata does not grant User permissions or publish a Data Product.',
      },
    ],
  },
  {
    id: 'create-glossary-term',
    label: 'Create a Glossary and Term',
    title: 'Create a Glossary and draft Term',
    intro:
      'Create a public Glossary with an accountable human owner, then create its first draft Business Term. Creation does not publish the Term.',
    steps: [
      {
        title: 'Enable authoring and choose owners',
        operation: 'list-domain-responsibilities',
        paragraphs: [
          'In Settings → External apps, select glossary_read, glossary_write, business_term_create_draft and domain_responsibility_read. Set BASE_URL and APPLICATION_TOKEN. Choose existing human Users from the domain roster and save their user_id values for glossary_owner_id and business_term_owner_id. Authoring follows the application’s exact Data Domain and requires enabled Glossary/Term contributions.',
        ],
        expected:
          '200 OK: the roster supplies human User IDs. The human owner remains accountable; the application is recorded as the author.',
      },
      {
        title: 'Check for an existing Glossary',
        operation: 'list-glossaries',
        query: { search: 'Account vocabulary' },
        paragraphs: [
          'Search by name or description before creating a container. Results contain public ordinary Glossaries in this exact Data Domain. Reuse an appropriate existing items[].id as GLOSSARY_ID, or proceed to creation. Read all pages when needed using offset, limit and total.',
        ],
        expected:
          '200 OK: an empty items array means no visible match, not that no private or foreign Glossary exists.',
      },
      {
        title: 'Create the public Glossary',
        operation: 'create-glossary',
        paragraphs: [
          'Replace name, description and the numeric glossary_owner_id in the JSON example. Do not send a domain, privacy, Collection or hierarchy field: this endpoint creates an ordinary public Glossary in the token’s Data Domain. Save the returned id as GLOSSARY_ID.',
        ],
        expected:
          '201 Created: status is public, domain_id matches the application and glossary_owner_id matches the chosen human. Glossaries use public/private visibility rather than a publication lifecycle.',
      },
      {
        title: 'Maintain the Glossary metadata when needed',
        operation: 'edit-glossary',
        paragraphs: [
          'Set GLOSSARY_ID and provide both name and description in the PUT example. This replaces only that metadata projection; it cannot change the owner, domain, privacy, hierarchy or Collection status. A newly created Glossary can be used immediately without this optional update.',
        ],
        expected:
          '200 OK: the returned name and description match the request. This operation has no ETag or idempotency-key contract; reconcile an uncertain result with the Glossary detail read.',
      },
      {
        title: 'Create the first draft Term',
        operation: 'create-draft-term',
        paragraphs: [
          'Replace glossary_id with the saved numeric GLOSSARY_ID and business_term_owner_id with the chosen human User ID. Supply a name and definition; descriptive properties are optional. Keep status as draft. Set numeric IDs in the JSON itself; the quoted heredoc does not expand shell variables.',
        ],
        expected:
          '201 Created: save id as TERM_ID and retain working_revision_id. The receipt has status draft and creator_application_id; it is evidence of creation, not publication.',
      },
      {
        title: 'Review the draft and decide publication separately',
        operation: 'get-term-workspace',
        paragraphs: [
          'Optional: grant business_term_read_draft with its glossary_read prerequisite, set TERM_ID, and read the working content and ETag. Ordinary Term search/detail remains published-only, so a newly created draft will not appear there. Without draft-read access, retain the creation receipt and have an authorized human review the Term in Marketplace.',
          'Editing existing content additionally requires business_term_write. Application publication separately requires glossary_publish plus draft-read access, the current If-Match ETag and the exact working revision_id. That explicit publish grant authorizes publication without a separate human approval. Pending relationship or Product-link proposals use the human workflow.',
        ],
        expected:
          '200 OK with an ETag when draft-read is granted. Creation has no idempotency-key contract: after an uncertain POST, reconcile in Marketplace before retrying blindly. Missing grants or paused contributions return 403; hidden targets return 404; duplicate conflicts return 409; invalid fields or owners return 422.',
      },
    ],
  },
  {
    id: 'edit-publish-term',
    label: 'Edit and publish a Term',
    title: 'Edit and publish Term content',
    intro:
      'Read a native Business Term workspace, save a content draft and publish that exact revision. Editing and publication are separately granted application operations.',
    steps: [
      {
        title: 'Choose access and a known Term',
        paragraphs: [
          'Set BASE_URL, APPLICATION_TOKEN and TERM_ID from a creation receipt or published discovery. Select glossary_read and business_term_read_draft; add business_term_write for editing and glossary_publish for publication. Publication does not require the edit grant or a separate human approval. The Term must be current, unarchived and native to an ordinary public Glossary in the application’s exact Data Domain.',
        ],
      },
      {
        title: 'Read the workspace and response headers',
        operation: 'get-term-workspace',
        paragraphs: [
          'Use curl -i with this request to inspect response headers. Save the ETag header, including its quotes, as ETAG. The body returns the current draft or published baseline, revision_id and working_revision_id. Read the current content before replacing it; ordinary published discovery does not expose a pending draft.',
        ],
        expected:
          '200 OK with ETag. working_revision_id is null when only a published baseline exists; that baseline cannot be republished as a new draft.',
      },
      {
        title: 'Save the replacement content',
        operation: 'edit-term-draft',
        paragraphs: [
          'Set ETAG to the current header value. Replace name, definition and properties in the backend example; PUT replaces the whole content projection and omitted properties become an empty list. Ownership, hierarchy, kind, Glossary and status fields are unsupported. The quoted JSON heredoc does not expand shell variables.',
        ],
        expected:
          '200 OK: save the new ETag and working_revision_id. Published content remains served until publication. Saving identical content may reuse the current revision, so always use the returned pointers.',
      },
      {
        title: 'Publish the exact draft',
        operation: 'publish-term',
        paragraphs: [
          'Set ETAG from the latest workspace response and replace the JSON revision_id with its numeric working_revision_id. Pending relationship or Product-link proposals return 409 and require the human workflow; this permission publishes content only. Draft creation/editing does not itself publish.',
        ],
        expected:
          '200 OK: published_revision_id identifies the selected revision, working_revision_id becomes null and a fresh ETag is returned. The application is the publisher; the human Term Owner stays accountable.',
      },
      {
        title: 'Verify served content and reconcile conflicts',
        operation: 'get-term',
        paragraphs: [
          'Confirm the published projection matches the intended content. Missing If-Match returns 428, malformed headers 400 and stale ETags 412. On a conflict or uncertain write, read the workspace again and compare both content and pointers before retrying; do not automatically publish a different person’s intervening draft. Hidden targets return 404, unsupported archived/kind state or pending proposals 409, missing grants or paused contributions 403 and invalid fields 422.',
        ],
        expected:
          '200 OK: published discovery now serves the saved definition. A successful publication has no current working draft; blindly repeating the publication POST is not an idempotent retry contract.',
      },
    ],
  },
  {
    id: 'issue-progress',
    label: 'Report Issues and progress',
    title: 'Report an Issue and submit progress',
    intro:
      'Report an exact-domain Issue, append investigation evidence and submit remediation for human verification. Applications cannot assign accountability or make approval decisions.',
    steps: [
      {
        title: 'Enable Issue access and check visibility',
        paragraphs: [
          'Set BASE_URL and APPLICATION_TOKEN. Select issue_read and issue_create; add issue_evidence_write and issue_workflow_write for evidence and progress. Each write grant requires issue_read. The Issue and every linked subject must be readable in the application’s exact Data Domain. These grants do not inherit an administrator’s human roles.',
        ],
      },
      {
        title: 'Report with a durable request key',
        operation: 'create-issue',
        paragraphs: [
          'Set IDEMPOTENCY_KEY to a new UUID and retain it with the original input. Replace the illustrative title and description. Do not send data_domain_id, owner or status: the token sets the domain and humans assign accountability. Reuse the same UUID and identical body after an uncertain response; different input under that key returns 409. Save id as ISSUE_ID and the current version.',
        ],
        expected:
          '201 Created: retain the Issue ID and version. The human reporter is null; creation events and revisions attribute the application. This receipt does not approve remediation.',
      },
      {
        title: 'Append investigation evidence',
        operation: 'add-issue-evidence',
        paragraphs: [
          'Replace expected_version with the Issue’s current version and supply an explanation. The example appends narrative INVESTIGATION evidence; supported HTTP(S) URLs, published Term revisions and scoped Quality Results can provide durable evidence. Applications cannot upload files. Read the Issue again after adding evidence because child changes also advance its version.',
        ],
        expected:
          '201 Created: retain the evidence ID. A stale expected_version returns 409. Adding evidence does not verify the Issue or close it.',
      },
      {
        title: 'Start work after human planning',
        operation: 'start-issue',
        paragraphs: [
          'Humans confirm the accountable owner and approve the remediation plan. Once the Issue is PLANNED, replace expected_version with its current version and supply a reason to start IN_PROGRESS. Starting triage is separately available through the reference; it does not assign an owner or approve the plan.',
        ],
        expected:
          '200 OK: status becomes IN_PROGRESS. Read the Issue again for its latest version before recording more progress.',
      },
      {
        title: 'Record remediation progress',
        operation: 'edit-issue',
        paragraphs: [
          'During remediation, replace expected_version and resolution_summary in this request. Narrative and planning edits do not assign an owner, approve a plan or directly set status.',
        ],
        expected:
          '200 OK: read the Issue again for its latest version and lifecycle before the next write. Complete or cancel assigned actions through the human workflow; application progress grants expose no action-update endpoint.',
      },
      {
        title: 'Submit for human verification',
        operation: 'submit-for-verification-issue',
        paragraphs: [
          'Use the current expected_version and a reason. Submission requires IN_PROGRESS, a resolution summary and every action DONE or CANCELLED with its required outcome. Human verifiers decide whether to close or return work; applications cannot approve verification, close/reopen, mark duplicates or accept risk.',
        ],
        expected:
          '200 OK: status becomes VERIFICATION. This is a review handoff, not proof that remediation was approved.',
      },
      {
        title: 'Read the current result before retrying',
        operation: 'get-issue',
        paragraphs: [
          'Check version, status and evidence after every uncertain write. Evidence and progress commands have no idempotency-key contract; reconcile before repeating them. allowed_actions is the human UI projection and stays empty for applications: use the documented application endpoints and lifecycle rules. Missing grants or paused contributions return 403; hidden context 404; stale versions or invalid transitions 409; invalid fields or incomplete outcomes 422.',
        ],
        expected:
          '200 OK: the current Issue records progress and human decisions without granting the application approval authority.',
      },
    ],
  },
  {
    id: 'relationships-lineage',
    label: 'Read relationships and lineage',
    title: 'Read relationships and lineage',
    intro:
      'Inspect direct Asset relationships, bounded persisted technical lineage and published Business Term assertions. Structural containment and semantic assertions do not imply data movement.',
    steps: [
      {
        title: 'Enable the independent read grants',
        paragraphs: [
          'Select asset_read, asset_relationship_read and lineage_read for technical reads; select glossary_read and glossary_relationship_read for semantic reads. Set BASE_URL and APPLICATION_TOKEN. Every root and neighbor must satisfy the application’s exact Data Domain and catalogue visibility. These grants do not enable graph writes, scans, source configuration or live provider calls.',
        ],
      },
      {
        title: 'Choose a retained table Asset',
        operation: 'list-assets',
        query: { search: 'accounts', asset_type: 'table' },
        paragraphs: [
          'Save a readable table’s items[].id as ASSET_ID. Use offset and limit to continue discovery until offset + items.length reaches total. Table-level lineage also supports view and dataset Collection roots; column roots require column level, and Dataset Collections support dataset level only.',
        ],
        expected:
          '200 OK: use the Asset ID, not its Source System ID. Scan-excluded, foreign and unassigned Assets stay outside the application boundary.',
      },
      {
        title: 'Inspect direct structural relationships',
        operation: 'list-asset-relationships',
        query: { direction: 'outgoing', relationship_type_code: 'contains' },
        paragraphs: [
          'Set ASSET_ID and select the relationship request. direction is relative to that root; incoming, outgoing and both are supported. The contains example identifies children and supplies structural context. Read additional pages with offset/limit. target_asset_type_codes filters the stored target even for incoming requests.',
        ],
        expected:
          '200 OK: items contains compact endpoints and relationship types; total counts only edges with two visible endpoints. Containment is not evidence of lineage, Product membership or ownership transfer.',
      },
      {
        title: 'Read downstream technical lineage',
        operation: 'get-asset-lineage',
        query: { direction: 'downstream', level: 'table', depth: 3 },
        paragraphs: [
          'Request up to three persisted data_flow hops in this example. direction can be upstream, downstream or both; depth is bounded to 1–5. There is no provider parameter or live fallback. A table/view at column level starts from its readable contained columns.',
        ],
        expected:
          '200 OK: inspect nodes, directed edges, truncated, scope_limited and scope_domain_id. Even truncated: false is only the readable domain subset; a missing edge does not prove that no dependency exists. Hidden bridges are not traversed.',
      },
      {
        title: 'Find published Business Terms',
        operation: 'list-terms',
        query: { search: 'Account' },
        paragraphs: [
          'Save a published Term’s id as TERM_ID and its glossary_id as GLOSSARY_ID. Search uses the canonical published name/definition even when a working draft exists. Private Glossaries, unpublished/archived/noncurrent Terms and hidden referenced sources are excluded.',
        ],
        expected:
          '200 OK: published discovery supplies stable Term and Glossary IDs. Draft authoring access does not broaden this published graph.',
      },
      {
        title: 'Read the published assertions',
        operation: 'list-term-relationships',
        query: { direction: 'both' },
        paragraphs: [
          'Set TERM_ID. Read each assertion’s subject, object and relationship type in their stored direction. Use direction and repeated relationship_type_ids to narrow results, and offset/limit for paging. Proposed and retired assertions remain hidden.',
        ],
        expected:
          '200 OK: only published assertions with two readable endpoints contribute to items and total. Semantic relationships do not become technical data-flow edges.',
      },
      {
        title: 'Explain types and handle bounded access',
        operation: 'list-relationship-types',
        paragraphs: [
          'Set GLOSSARY_ID to read type keys, labels and inverse labels. include_retired=true can explain retained assertions without granting maintenance. Across these reads, 401 means an invalid credential, 403 a missing grant, 404 a hidden/missing root, and 422 an unsupported root/level or filter. An empty page means no visible matching relationships, not a complete enterprise impact assessment.',
        ],
        expected:
          '200 OK: type vocabulary explains assertions. Lineage is limited to 500 nodes and 1,000 edges and reports truncation; ordinary relationship pages use limit 1–100.',
      },
    ],
  },
]
