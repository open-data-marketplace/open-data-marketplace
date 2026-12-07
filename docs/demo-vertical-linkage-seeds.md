# Demo domain architecture and vertical linkage

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

The complete demo seed builds a physical-first metadata graph for all eighteen canonical Data Domains. Run every demo phase with:

The separate [AMLR demonstration](demo-amlr-seeds.md) adds authoritative meaning,
country adoptions and deliberately mixed implementation coverage. Only its
explicitly marked concepts are excluded from the complete-portfolio gate;
unfiltered coverage reports and all other concepts retain their existing scope.

```bash
cd server
DB_NAME=marketplace_test uv run python -m scripts.seed_demo --confirm
```

The environment selects the database. The runner refuses production and checks migrations before writing. Earlier phases retain their transactions when a later phase fails. Use the normal application publication services and preserve immutable Product releases and Business Term revisions.

## Physical-first curation

The original operational DAP tables, Product compositions, Use Case consumption, Business definitions, CDEs, DQ Checks and Business Rules were inventoried before revising the models. The earlier sixty `business_projection_*` tables and ten `*_BUSINESS_PROJECTIONS_LDM` models are replaced by meaningful operational implementations. Generic source-reference/effective-date characteristics are replaced with scoped business characteristics. With the eight country portfolios, the Business denominator is 108 Objects and 324 Attributes.

[reference_domain_architecture.py](../server/scripts/reference_domain_architecture.py) declares each Object's domain, actual operational table, logical model/Entity, mapping type, three business characteristics and exact physical fields. Additional operational subjects are Customer contact points, Life policy status history, Non-Life claim parties/exposures and Finance currency reference. Existing DQ evidence selection remains on its original operational tables; new fields do not receive invented passing results.

The portfolio has ten models, 76 Entities and 363 Attributes. Party, Policy, Claims, Finance and Currency identities are reused across contexts. Six dedicated models cover Workforce, Technology, Reinsurance, Risk/Controls, Banking and International operations. Shared model membership is context, not a new Logical Model-to-Data Domain foreign key.

The eight International country portfolios reuse the four shared models and their
existing subjects. They add country-scoped physical implementations and Business
Layer mappings, not eight copied models. The separate Object and Attribute
coverage requirements remain at least 80% in every Domain; all six Objects and
eighteen Attributes per country have declared logical and physical chains.
See the [country inventory](demo-application-domain-seeds.md#application-domains-and-catalog-rules).
Historical validation inventories below predate this country extension.

| Data Domain | Operational tables / columns | Logical portfolio | Scoped Entities / Attributes |
| --- | ---: | --- | ---: |
| Customer | 11 / 106 | Customer & Party | 12 / 59 |
| Finance | 13 / 109 | Finance & Accounting | 9 / 46 |
| Human Resources | 8 / 68 | Workforce | 6 / 26 |
| Information Technology | 10 / 88 | Technology | 6 / 28 |
| Reinsurance | 10 / 85 | Reinsurance | 6 / 28 |
| Risk | 10 / 88 | Risk & Controls | 6 / 27 |
| Banking | 8 / 72 | Banking | 6 / 28 |
| Life & Pensions | 11 / 95 | Policy & Insurance Contract | 9 / 44 |
| Non-Life | 12 / 106 | Policy & Insurance Contract; Claims | 11 / 55 |
| International | 12 / 103 | International Operations; shared Legal Entity | 6 / 27 |

Scoped counts overlap for shared Entities; they must not be summed to obtain catalogue totals. The technical seed contains 105 operational tables and 920 columns, plus catalog/schema/Database containers. Separate reference Product tables remain illustrative catalogue outputs and are explicitly listed as unrepresented in coverage diagnostics.

## Dependencies and complete runner

The registered phases run in this order:

1. Reference/bootstrap: migration verification, Users/Roles, Data Domains and responsibilities, Glossaries/vocabulary, CDEs, reference Products and Use Cases, Tags and Comments.
2. Unity technical discovery and lineage, then Application Domains and DAP Source Systems.
3. Operational DAP Assets, domain Products and their declared Use Case links, Product-Term associations/publication, then Database containment.
4. Domain DQ, dense DQ history, Unity/MySQL DQ, technical Comments and confidentiality classifications.
5. Data Issues (dry-run followed by writes), ODCS Contracts and Audit Explorer events.
6. Business layer, Logical Data Models, Business Rules, the AMLR demonstration, demo account activity, then vertical linkage.

There are 23 top-level phases, including both Data Issue phases. The standard command loads all of them. Compatibility flags cannot omit phases or weaken the final coverage gate.

## Coverage contract

The default diagnostic denominator is every distinct current, published, nonarchived Business Term identity in a domain's Glossaries with `kind=business_object` or `kind=business_attribute` and a published revision. The two kinds are measured separately. Non-seed governed records are included. Immutable revisions, ordinary Terms and CDE designations on ordinary Terms are not additional Objects/Attributes. An empty population is N/A. The runner's strict gate excludes only the marked AMLR demonstration, whose intentional gaps are validated separately; the standalone diagnostic remains unfiltered.

Each domain in the complete portfolio must independently meet **80%** for Object-to-Entity mapping, Attribute-to-Attribute mapping, complete Object physical chains and complete Attribute physical chains. The declared implemented logical portfolio must separately meet 80% Entity and Attribute physical coverage. Missing/retired mappings cannot shrink that portfolio's denominator. The original complete portfolio targets 100% in all six dimensions. The separate AMLR portfolio deliberately demonstrates complete, logical-only and adoption-only coverage without manufacturing mappings for its authoritative concepts.

Only active mappings to published logical concepts count. A complete Attribute chain additionally requires its published `part_of` Object to map to that Attribute's parent Entity, and its physical Column to be contained by a mapped Table in the same active Source System/domain. Datatype ownership and physical value types must agree. EXACT, PARTIAL and SPECIALIZATION describe actual correspondence: a Life insured-role facet remains PARTIAL, a household relationship is not equated with a full Party, and Life benefit coverage is distinct from Non-Life coverage limits.

All domain Products retain explicit table memberships and now have curated Use Case consumption. Product status is preserved: three domain Products remain in Build. Recorded consumption is illustrative discovery metadata, not a statement of approved access or production availability.

**Table membership does not prove explicit Column exposure.** The report separately shows explicit Column membership (currently zero) and parent-table Product context. Neither is silently substituted for the other. Product/Use Case percentages are useful prioritization indicators, not additional 80% gates. Product counts in this report cover Products containing the represented implementation Assets; the fifteen additional reference Products retain their own consumption and appear in the unrepresented-table diagnostics. Four CDEs per domain remain on ordinary Business Terms; none is reclassified just to improve metrics.

## Integrity, ownership and reruns

The linkage phase creates only rows in the four existing mapping tables. Business endpoints resolve by stable seed key and exact Collection/domain/kind; logical endpoints use model/Entity/Attribute codes; physical endpoints use Source System and complete qualified identity. Wrong levels, contradictory direct mappings, conflicting mapping status/type, ambiguous identities, wrong containment and incompatible datatypes abort rather than overwrite curated evidence.

Published Product definitions and Business revisions are immutable. Existing valid records and manual additional mappings are retained. A conflicting seed-owned baseline requires operator review, and user-created records are never deleted. This redesign is validated on a rebuilt disposable `marketplace_test`; rerunning it on the previous projection-based catalogue is not an automatic destructive cleanup or a migration of immutable releases.

A standalone diagnostic is available after the full catalogue is loaded:

```bash
DB_NAME=marketplace_test uv run python -m scripts.demo_architecture_coverage \
  --database-name marketplace_test --output /tmp/demo-coverage.json \
  --snapshot-output /tmp/demo-before.json
```

This command is read-only, insists on the exact test target, and fails if any required dimension is below 80% or a semantic integrity violation exists. Its JSON includes totals/mapped/complete percentages, missing names, scoped logical/physical counts, explicit and parent-table consumption, CDE context, unrepresented Product tables and shared Attributes outside the local physical scope.

To diagnose linkage without retaining proposed mappings:

```bash
DB_NAME=marketplace_test uv run python -m scripts.seed_vertical_linkage \
  --database-name marketplace_test --dry-run
```

Standalone `--allow-partial` is for investigating incomplete prerequisites. It does not permit integrity violations. The complete runner always uses strict coverage.

## Remaining physical and governance scope

The curated business portfolio has no unmapped published Objects or Attributes and no declared implemented logical concepts without physical mappings. That does not mean every physical output has been modeled: **31 operational tables and 47 reference Product copies remain outside the portfolio**. They are explicit future modeling scope, not conceptual-only exclusions from the current business denominator.

| Data Domain | Operational Product tables without logical representation | Unrepresented reference-copy tables |
| --- | --- | ---: |
| Customer | `customer_lifecycle_status` | 7 |
| Finance | `budget_plan`, `management_report_fact`, `payment_instruction`, `profit_center`, `supplier_invoice` | 7 |
| Human Resources | `learning_completion`, `organization_unit` | 4 |
| Information Technology | `configuration_item`, `deployment_event`, `environment_register` | 5 |
| Reinsurance | `exposure_allocation`, `reinsurance_coverage`, `treaty_renewal`, `treaty_transaction` | 4 |
| Risk | `key_risk_indicator`, `risk_exposure`, `risk_issue`, `risk_scenario` | 5 |
| Banking | `bank_customer_relationship`, `banking_product` | 4 |
| Life & Pensions | `life_claim`, `policy_version`, `surrender_request` | 5 |
| Non-Life | `recovery_record` | 4 |
| International | `business_calendar`, `business_partner`, `country_reference`, `localized_label`, `organization_hierarchy`, `shared_status_code` | 2 |

The JSON artifact lists every qualified identity, including the reference copies. The 74 represented operational tables all belong to Products with recorded Use Case consumption. Their 359 distinct represented Columns have parent-table consumption context; none has an explicit Column Product membership. Three domain Products remain in Build. Existing CDEs on ordinary Business Terms and existing sparse Business Rule/DQ associations retain their own governance scope.
