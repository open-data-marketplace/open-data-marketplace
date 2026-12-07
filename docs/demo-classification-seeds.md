# Demo confidentiality assignments

`scripts.reference_classifications` declares 50 deterministic decisions exclusively
against existing seed definitions. `scripts.seed_classifications` resolves those
natural keys during execution; no database inventory determines the plan. It creates
no catalogue entities, relationships, users or classification reference values.

| Direct target | Count |
| --- | ---: |
| Data Asset (17 tables, 5 columns) | 22 |
| Domain CDE | 12 |
| Data Product | 10 |
| Global Tag | 6 |

| Level | Count |
| --- | ---: |
| Public | 4 |
| Internal | 17 |
| Confidential | 21 |
| Highly Confidential | 8 |

CDEs cover all ten reference Data Domains: two Customer, two Information Technology,
and one each Finance, Human Resources, Reinsurance, Risk, Banking, Life & Pensions,
Non-Life and International. One Product per domain is selected. All technical Assets
come from the existing Customer Analytics Unity Catalog hierarchy; their source's
Data Domain is not altered. Global Tags have no artificial domain scope.

Most columns have no direct assignment. Customer contact/birth/address columns have
higher direct decisions than their table; operational tables may have an Internal
direct decision but inherit Confidential through Personal Data or a linked Product.
Calendar/channel reference data can be Public. GDPR remains ordinary metadata and
is not automatically labelled Highly Confidential. CDE criticality remains separate
from confidentiality (for example Service Availability is Internal).

## Run after the existing seeds

Apply Alembic head first, then run the existing reference, technical, Product, CDE
and Tag phases in their documented order. The existing reference CLI's final phase
accepts `--classification-administrator-username` (defaults to its explicit
`--cde-administrator-username`). The Unity Catalog CLI accepts the same optional
classification administrator so later technical metadata can fill missing targets.
After any independently executed entity phases, use the standalone command:

```bash
cd server
uv run python -m scripts.seed_classifications \
  --development-database YOUR_DEMO_DATABASE \
  --administrator-username YOUR_EXISTING_ADMINISTRATOR --confirm
```

The source seeds create only global Guests with domain responsibilities, **not a
global administrator**. This seed requires an explicitly identified, already enabled
global administrator. It never creates an account, promotes a demo person or chooses
an arbitrary administrator from a running database. Without this prerequisite the
reference CLI reports that its optional classification phase is unavailable.
Production execution is rejected.

The caller owns the transaction. All assignments and normal audit receipts commit
or roll back together. A locked administrator identity serializes reruns using that
identity; the existing target unique constraint remains authoritative. Existing
assignments, including manually changed seeded decisions, retain their level,
creator, timestamps and row version. Missing targets produce explicit diagnostics
and are safely skipped; ambiguity, invalid reference values, authorization errors
and unexpected database failures abort rather than being hidden. An operator can
rerun after missing dependencies are installed. Fixed reference records are only
validated and read; never initialized or repaired by this demo seed.

## Inheritance demonstrations and source limitations

The existing engine resolves all effective values; the seed stores only direct
assignments. Tests execute the complete source sequence and batch resolver.
See [the classification inheritance model](classifications.md) for the full
five-rule contract, publication boundaries and explanation semantics.

* **Table → columns:** customer columns inherit table labels; five selected identity
  fields demonstrate a higher direct decision.
* **Product → Assets:** Confidential Customer Profile and other Products propagate
  through their existing Asset memberships, even when an Asset is directly Internal.
* **Tag → Asset / CDE / Product:** Personal Data, Sensitive Data and Reference Data
  reuse existing links; Tag → Product → Assets demonstrates transitive propagation.
  Multiple table, Product and Tag origins combine by highest rank.
* **Database → tables/columns is unavailable in the source seeds.** Their root is an
  Asset of type `catalog`, followed by `schema`, not `database`. Namespace transparency
  does not make a catalog a database-classification origin. No database is manufactured
  and the existing engine is not changed.
* **CDE → Term → Assets (including Tag → CDE → Assets) is unavailable until a genuine
  semantic association is published independently.** Existing Product-Term seed links
  are explicitly draft. The resolver correctly requires published mappings and a
  published Product. This seed never approves/publishes links merely for a demo.

Consequently this strict source-only dataset demonstrates three of the five
inheritance rules, not all five. Direct CDE labels and Tag → CDE inheritance still
work. Existing engine integration tests cover the unavailable rules with separate
isolated fixtures; that is not evidence that those paths exist in the demo seeds.
Definitions without applicable assignments remain calculated Unclassified, not Public.
Classifications are metadata governance labels and do not grant/revoke data access.
