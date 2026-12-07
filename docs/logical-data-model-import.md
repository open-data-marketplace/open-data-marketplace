# Logical Data Model import

The Logical Data Models overview offers **Import → DBML** to people with Data Domain governance responsibility (Steward, Lead Data Steward or Data Domain Owner), Application Domain ownership, or a Data Custodian assignment. Each team can select only its exact assigned domains; Application Domain hierarchy inheritance and Data Engineer assignments do not grant logical-model import authority. Administrators may select any domain. A single eligible domain of each kind is prefilled; multiple eligible domains require selection.

Both `data_domain_id` and `application_domain_id` are optional individually. Every create/import or update request requires at least one; both may be supplied. Either responsible team may update model contents. Unchanged domain links outside that person's authority remain visible and disabled in the form. Setting, removing or replacing a link requires authority over its current and selected domains. Existing unassigned models can be assigned and updated by administrators.

The configuration page uses the shared Marketplace frame, hero, gutters and form controls. It supports creating a new model or selecting an explicit existing published model. The entered name, description and domain links are applied on confirmation; file project metadata does not override them.

## Model deletion

The overview replaces the redundant **Browse entities →** link with a right-aligned
trash button. The model name still opens its Entities. A shared HTML confirmation
dialog names the model and explains that its Entities, Attributes, Data Types and
owned Relationships will be permanently removed. Cancel and Escape do not send a
deletion request; success refreshes totals and corrects pagination.

`DELETE /logical-data-models/{model_id}` returns 204 without a response body.
Deletion requires an enabled administrator or authority over **every** assigned
Data Domain and Application Domain, since it removes those assignments as well as
the contents. Only administrators may delete legacy unassigned models.
The existing import-options contract exposes `can_delete` for each managed model;
the server rechecks authority independently when deleting.

The model and its contents are locked and removed in one audited transaction.
One content-free deletion receipt retains the model ID and removed-object counts
under its assigned domains (or the administrator for an unassigned model).
Restrictive references from business/physical mappings, Business Rules, other
models, or other retained records block deletion with 409 and roll back all
removals. Linked business concepts, Assets, other models and audit history remain.
Missing models return 404; missing authority returns 403. The existing 15,000-object
interactive import limit also applies to deletion. No schema changes are required.

- **Merge:** update matching objects and add new objects, retaining missing objects.
- **Synchronize:** also remove objects absent from the file.
- **Replace:** remove existing contents and create fresh logical object identities, preserving the model container.

Entity codes match exact schema-qualified Table names. Attribute codes match exact column names within their Entity. Named Refs match Relationship names; unnamed Refs receive a deterministic endpoint identity. Renames are additions plus removals under Synchronize, and additions with retained old objects under Merge. Matched file values are applied even if unchanged; the preview calls these matched updates. Non-file annotations and mappings are preserved on matched objects.

The initial adapter accepts UTF-8 `.dbml` files up to 1 MB, with at most 500 Tables, 10,000 columns and 2,000 Refs. Entity and Attribute definitions retain a 60,000-byte UTF-8 import budget each. Model descriptions retain both their 20,000-character and 60,000-byte request budgets; the file limit is 1,000,000 UTF-8 bytes as well as characters. These are reviewed-import payload limits, not PostgreSQL TEXT limits. It supports quoted identifiers, Table aliases, notes, numeric type parameters, primary/foreign identifier flags, nullability, composite primary indexes, Enums and inline/standalone/composite Refs. Enums become model-scoped Logical Data Types. Physical defaults, indexes and display settings have no imported logical equivalent and produce warnings. Unsupported structural constructs block review; no remote file or SQL execution occurs. Only endpoints within the uploaded file are supported. DBML comments, including extra logical semantics in Marketplace exports, are not reconstructed as annotations.

Review lists additions, matched updates, removals and retained objects. Removals referenced by business or physical mappings, Business Rules, retained relationships or other models are blocked rather than cascaded. Removal requires explicit confirmation. Imported records are published immediately upon final confirmation. A signed review expires after 30 minutes and binds the person, file, options and current model snapshot; a changed or expired review must be repeated. Confirmation locks target rows, rechecks permissions and dependencies, then writes model contents and a content-free audit receipt for its assigned domains (Data Domain primary when both are present) in one transaction. Replaying a successful Create confirmation cannot create a duplicate container.

API contracts are documented by FastAPI OpenAPI:

- `GET /logical-data-models/import/options`
- `POST /logical-data-models/import/preview`
- `POST /logical-data-models/import/commit`

The browser prefixes these paths with `/api` through the existing client service. Request/response types are generated using `client/scripts/generate-domain-type.mjs` from the OpenAPI schema. Migration `0119_logical_model_domain` adds a nullable, indexed Data Domain foreign key; existing models remain Unassigned and their contents are preserved.

Migration `0120_logical_model_app_domain` adds a nullable, indexed Application Domain foreign key with restrictive deletion. It preserves existing models without inferring ownership. The minimum-one-domain rule is enforced by the import request contract, including updates; legacy unassigned database rows remain readable.
