# Business layer Data Explorer

Data Explorer is embedded at `#business-terms/{id}/explorer` for `business_object` and `business_attribute`. The Business Object kind is the catalogue's existing representation of a business entity. Generic Business Terms do not gain another kind or traversal. Overview and Relationships retain their existing routes; the existing Asset Linkage experience remains unchanged.

## API and visibility

`GET /business-terms/{id}/explorer?view=local` returns the complete bounded graph in one authenticated request. `view` accepts `local` (default) or `cross_domain`; other values return HTTP 422. The existing Business and Asset Linkage contracts remain unchanged. All experiences follow canonical product-to-use-case associations. The explorer reuses the Asset Linkage datatype reader and routed-edge geometry helper.

The page supplies its root and request adapter to a route-independent Vue workspace. Nodes include namespaced identity, domain object ID, actual kind, lane, display context and inspector fields. Edges include stable endpoint-based identities, relationship kind and evidence. Lane counts and counts by kind describe distinct visible nodes. Coordinates remain exclusively on the client. The response identifies its scope, completeness and display limits. Exceeding 1,000 query rows, 200 nodes or 400 edges produces an explicit HTTP 422 error, rather than silently truncating paths.

The root uses the existing readable-Term/Collection policy. Logical concepts and their containing Entity and Model must be published; mapping assertions must be active. An unpublished intermediate never yields a shortcut or downstream count. Signed-in human catalogue readers retain existing Asset, Data Product and Use Case visibility, including all Use Case lifecycle states. Logical Model browsing already requires authentication, so anonymous visitors receive a sign-in message in the tab. Only safe Source System identity, datatype and physical context enter the graph; connector settings and arbitrary Asset metadata are not serialized.

## Membership evidence

- Business Object → Logical Entity and Business Attribute → Logical Attribute use their canonical mapping tables, labelled **Represented by**.
- Logical concept → Asset uses its explicit active implementation mapping, labelled **Implemented by**.
- `data_product_asset` refers to an exact Data Product entry, preserving its major-version identity. The display uses that entry's published or proposed version; it never resolves to the latest entry in its family.
- A published release's `schema_snapshot.elements` is authoritative. A registered Asset omitted from that snapshot cannot establish inclusion. Declared columns are resolved by stable Asset ID, with snapshot-local parent names used to identify their table scope.
- Explicit column membership or an authoritative declaration identifying the column yields a direct **Included in** edge. If only a parent Table/View is registered, the graph retains the evidenced **Column of** step within the physical lane, then **Included in** from that parent. The inspector explicitly says this does not establish individual column exposure. An existing declared column projection cannot be expanded to an unlisted column.
- **Registered consumption** links an exact reachable Data Product entry to a Use Case through `data_product_use_case`. One Use Case shared by several Product versions appears once, preserving every incoming edge and root path. The inspector shows its description, business objective, owner and Domain, with a separate **Open use case** action. Registration does not establish actual data access.
- Names, domains, Source Systems and Use Cases do not establish Asset membership. Missing mappings and unlinked Assets retain their partial paths. Shared Product entries have one card and all evidenced incoming paths.

No persistence gap was found and no migration was introduced.

## Authoritative meaning and local adoption

The **View** selector separates two questions:

- **Local lineage** shows the authoritative concept, the selected reference when imported, and mappings belonging only to that selected local ID. Opening an authoritative concept follows its own mappings.
- **Cross-domain lineage** resolves the authoritative concept and reads its authorized direct references in one batch, following mappings from every distinct local ID. Opening an imported concept subtly emphasizes its original branch.

An **Imported into** edge runs from authority to local reference only when `referenced_business_concept_id` records that pointer. Equal names, Collections and Domains never create adoption or implementation edges. Both identities remain in the graph; a reference's mapping is never reassigned to its authority. Archived concepts remain traceable and explicitly marked. Collection visibility applies to both local and authoritative records before nodes, counts or reuse metadata are returned.

Business nodes include their local Collection and Domain, import pointer, authoritative origin and authorized adoption Collections. The response adds `lineage_view`, `selected_business_id` and explicit reachability-based `branch_ids`. The shared imported-origin hover card provides original-item governance and navigation. The authoritative badge provides governance and authorized reuse context.

**Show layers** hides presentation bands and their nodes/incident edges; it never creates shortcut edges across hidden layers. Consumption combines Products and Use Cases. Counts are recomputed from distinct visible nodes, with logical and physical kinds retained. Branch focus filters recorded reachability and has an explicit return action; ordinary card selection does not change the view, layout or zoom. Coverage describes the three mapping layers only, not completeness, compliance or actual access. Missing logical or physical mappings are labelled explicitly.

## Workspace behavior

Custom Vue Flow cards use existing entity icons and semantic theme colors. Business concepts, including imports, remain green. Adoption edges are dashed green; existing mapping, containment and consumption edges remain solid.

The workspace measures rendered cards. Business lineage uses ELK's downward layered layout and stable Domain/Collection branch ordering, then aligns equal semantic depths using measured heights. Collision clearance moves exclusive downstream implementations with their branch, while shared convergence retains ELK placement. Authority is centered above its adoption fan-out. Orthogonal routes connect the resulting card bounds; a mapping that skips a row uses a side corridor when an intervening card would obscure its path or label. Four horizontal bands remain; visible empty bands do not contain fabricated nodes. Local logical and physical names, their containing Entity/Model or physical parent context, remain distinct.

Other Explorer entry points retain their established layout, including horizontal Product/Use Case placement inside Consumption. Terminal Assets and parent Tables remain in the physical band.

Business lineage initially selects the concept in the URL and opens its inspector, including when that concept is an imported reference rather than the authoritative starting point. Cards also select by click or keyboard. The compact, dismissible inspector opens without a permanent sidebar; its Close button stays visible while details, navigation and branch actions share one scroll area. Badge hover/focus opens governance context; Escape dismisses the shared hover card. Pan, zoom controls, percentage, Fit to view and the keyboard-accessible minimap operate on the same snapshot. Root changes abort stale requests and invalidate worker results; unmounting terminates the worker.

The supplied adoption mockup guides graph spacing, colors and alignment. The surrounding Marketplace hero/navigation remain unchanged. Large adoption fan-outs fit to the canvas and can be zoomed or focused to read one implementation. Missing Product/Use Case membership remains absent rather than being inferred from domain ownership.
