# Demo Logical Data Model seeds

The standard demo pipeline adds ten published Logical Data Models with 76 Entities and 363 Attributes. Four shared portfolios cover Customer/Party, Policy/Contract, Claims and Finance/Accounting; six cover Workforce, Technology, Reinsurance, Risk/Controls, Banking and International operations. Typed definitions and relationships are curated from exact operational tables and columns in `server/scripts/reference_domain_architecture.py` and assembled in `server/scripts/reference_logical_data_models.py`. See [domain architecture and coverage](demo-vertical-linkage-seeds.md) for the complete portfolio and validation contract.

## Prerequisites and execution

Apply the current database migrations and run the existing demo pipeline. Its
reference, DAP and technical Asset phases run before the logical model seed:

```bash
cd server
uv run python -m scripts.seed_demo --confirm
```

The logical model phase runs after the Audit Explorer and Business layer phases. It acknowledges
the exact configured database, refuses production, and can also be run alone:

```bash
uv run python -m scripts.seed_logical_data_models \
  --database-name marketplace --confirm
```

Replace `marketplace` with the exact configured `DB_NAME`. The seed only adds
its declared models and associations; it does not create or alter technical
Assets, Business Terms, or schema. Reruns preserve existing valid records,
report only newly created records, and stop if a seed-owned record has changed
or an identity is ambiguous.

## Technical mappings

Physical mappings are explicit candidates to active tables and columns in the
existing DAP Source Systems. If an optional table or column Asset is absent, the
seed emits a warning and continues without creating that mapping. It never
creates technical Assets to satisfy a mapping. Business Object and Business Attribute mappings are created later by the strict vertical-linkage phase. The complete pipeline requires every domain to meet separate 80% logical and complete physical-chain targets. The curated clean dataset reaches 100%.

## Business Rule portfolio overlay

The standard pipeline runs `scripts.seed_business_rules` immediately after
logical models, before demo user activity. It adds 12 illustrative Business
Rules to each canonical Data Domain (120 logical Rules), using the existing
Domain, glossary, Product, CDE and technical catalogue context. These are
reviewable demo requirements for a fictional insurer. Definitions live in
`server/scripts/reference_business_rules.py`.

```bash
uv run python -m scripts.seed_business_rules \
  --database-name marketplace --confirm
```

The exact configured database must be acknowledged and production is refused.
Each Rule starts at version 1 with no predecessor, a stable semantic
`BR-DEMO-<DOMAIN>-<REQUIREMENT>` key/code, published status and natural-language
expression. Accountability uses the current Domain functional owner, its
canonical seeded lead steward and the existing seed administrator.

The overlay is additive and atomic. Reruns create no versions or duplicate
associations. Curated baseline content, ownership or links cause an explicit
stop and rollback rather than a historical overwrite; later versions remain
untouched. A later version moved to another Domain also stops count validation
without changing that version.

Entity/Attribute links are explicit, model-scoped and require published
seed-owned targets; no parent or containing-entity associations are inferred.
Four Rules per Domain have candidate mappings to existing domain DQ Checks
(33% coverage when all targets exist). Mappings cover actual presence and
uniqueness predicates, not temporal, eligibility, balancing or calculation
controls. Checks are matched by source-qualified Asset identity, provider,
instance and deterministic Check key, then validated against their definition,
name, type, status and Domain. No Check, evidence or scoring data is modified.

Optional absent or conflicting targets emit stable-key warnings while the core
Rule is still seeded. HR, IT, Reinsurance, Risk, Banking and International now have dedicated operational logical portfolios. Existing Rule associations retain their reviewed scope; this redesign does not add unrelated Rule associations merely because new Entities exist. Sparse DQ monitoring remains unchanged.
If optional targets change after a baseline was seeded, rerunning stops rather
than changing that immutable snapshot; use governed versioning to evolve it.

Output reports created Rules and actual per-Domain key/version counts, latest
lifecycle counts, Rules with/without each link type, all-version relationship
counts, rule-type and severity distributions. Expected Domains must retain
10–15 logical Rules; unrelated Rules and catalogue records are preserved.
