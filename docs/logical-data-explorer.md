# Logical Data Model Data Explorer

Entities and Attributes now share a Data Explorer tab with the existing model views. From `#logical-data-models/3/attributes?entity=17`, the tab opens `#logical-data-models/3/explorer?entity=17`. Entity rows also offer a Data Explorer action; Attribute names link to `.../explorer?entity=17&attribute=<id>` for an exact Attribute root. Without a selection, the first published Entity is selected. Empty models remain empty, without fabricated mappings.

The reusable `DataExplorer` workspace, cards, lanes, inspector, controls, and `ExplorerGraph` response are shared with Business Layer exploration. The browser computes layout. The new authenticated `GET /logical-data-models/{model_id}/explorer?entity_id=<id>` or `?attribute_id=<id>` entry delegates to the same physical implementation, exact Product version, column membership and registered consumption traversal. The Business endpoint remains compatible; the shared `root_kind` enum adds `logical_entity` and `logical_attribute`.

Exactly one root must be supplied. Its model, Entity and Attribute ancestors must be published and belong to the requested model; unknown, hidden and mismatched subjects return an opaque 404. Readable Business representations are included through active explicit level-preserving mappings and existing Collection visibility SQL, without expanding other mappings of those Business concepts. Root-only and partial paths remain complete relative to this bounded traversal. Existing Asset and Source System read visibility remains unchanged. Products use their exact associated catalogue identity and publication scope; Use Cases show registered associations, never evidence of actual access.

The existing 200-node, 400-edge and 1,000-row limits apply. Reads are bounded and bulk; graph selection, zooming and panning do not fetch the graph again. A new subject remounts the workspace and aborts old requests. No schema migration, inferred mapping, or new demonstration data was introduced. The supplied Claims Entity has persisted physical and Product mappings, but no visible Business representation or registered Use Case; those lanes remain empty.

## Logical Model AI Mapper

Logical Data Model workspaces offer **AI Mapper** immediately after **Data Explorer**
at `#logical-data-models/{model_id}/ai-mapper`. Select a Database or Table and explicitly
press **Analyze** to enqueue a metadata-only comparison; opening the tab never calls
the provider. The existing model governance rules authorize analysis and review,
independently of Asset custody or private Business concept visibility.

The versioned prompt includes model description, Data Domain ancestry, Application
Domain context, published Entity and Attribute definitions, parent Entities, Source
System context and explicit physical containment paths. Arbitrary Asset metadata,
sample values and connection credentials are excluded. Both axes are batched within
the configured UTF-8 context budget without truncating definitions. Separate batches
and strict structured IDs enforce **Entity → Table** and **Attribute → Column**;
Databases, Schemas and Views are context rather than mapping endpoints.

Each proposal retains an independent Accept/Decline decision. Approval rechecks live
model governance, publication, semantic level, containment and existing implementations
under canonical locks, then records the implementation and decision atomically.
It never replaces an existing implementation or rewrites Business links, including
private or ambiguous Business associations. Imported logical properties are preserved.
Clearing analysis removes only its proposals and decisions, not accepted mappings or
audit history. Saved run IDs restore through `?analysis={id}`. Failed and incomplete
runs are explicit rather than empty success.

The OpenAPI contracts live under
`/logical-data-models/{model_id}/ai-mapping-analyses`: `GET /access`,
`GET /available-assets`, `POST` to enqueue, `GET /{analysis_id}`,
`POST /{analysis_id}/suggestions/{suggestion_id}/accept` or `/decline`, and
`DELETE /{analysis_id}`. Migration `0130_physical_ai_mapping` adds durable proposal
history with restrictive catalogue references and an Entity/Attribute XOR constraint;
clear referencing analyses before deleting their catalogue records.
Migration `0131_merge_mapping_deletion` joins this history with the independent
Source system deletion branch without changing either feature's schema or data.

All three mapper queues share the `python -m scripts.ai_mapping_worker` process
and advisory lock, scheduled by creation time. API startup supervises this worker
automatically. Set `AI_MAPPING_WORKER_AUTOSTART=false` only when supervising the
worker externally; see the [AI mapper reference](../server/app/glossaries/ai_mapping/README.md).
Review history is audited under the requesting
user; accepted canonical assertions also receive the model-governance audit receipt.
