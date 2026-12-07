# Demo Application Domains and enterprise Unity Catalog

The complete demo preserves eighteen Data Domains, their Application Domains and
owner responsibilities, while replacing their synthetic `dap_*` Source Systems
with **Enterprise Unity Catalog demo** (`unity_catalog_domain_demo`). The shared
source uses the registered `databricks_unity_catalog` connector type and has no
live connection or credentials. Technology and IT Services owns the platform;
its source default Data Domain is empty. Published catalog inclusions provide
Asset assignments independently of platform custody.

## Application Domains and catalog rules

| Data Domain | Application Domain | Published catalog pattern |
| --- | --- | --- |
| Customer | Customer Applications | `customer_*` |
| Finance | Finance and Accounting | `finance_*` |
| Human Resources | Workforce Management | `hr_*` |
| Information Technology | Technology and IT Services | `it_*` |
| Reinsurance | Reinsurance Management | `reinsurance_*` |
| Risk | Risk Management | `risk_*` |
| Banking | Banking Services | Exact names for the Banking demo catalogs |
| Life & Pensions | Life and Pensions Administration | `life_*` |
| Non-Life | Non-Life Insurance Management | `nonlife_*` |
| International | International Business Management | `international_*` |
| Belgium | Belgium Business Applications | `be_*` |
| Czechia | Czechia Business Applications | `cz_*` |
| Greece | Greece Business Applications | `gr_*` |
| Hungary | Hungary Business Applications | `hu_*` |
| Poland | Poland Business Applications | `pl_*` |
| Romania | Romania Business Applications | `ro_*` |
| Slovakia | Slovakia Business Applications | `sk_*` |
| Spain | Spain Business Applications | `es_*` |

Each logical inclusion combines scan admission and Data Domain assignment. A
mandatory source exclusion keeps `banking_quarantine` outside the Banking
inclusion while retaining its Data Domain assignment. Three Filter Groups delegate Banking, Customer and Finance exclusions to explicit
existing demo users, each connected to exactly one stable inclusion key.
[Delegated source mappings](delegated-source-mappings.md#offline-enterprise-demo-inventory)
describes retained exclusion fixtures, unmatched catalogs and their verification.
On an existing demo using the earlier Banking wildcard, the normal Filter Group
guard still protects connected scope when the seed attempts to replace the rule.

## Execution and repeat runs

Apply the complete migration chain and run `scripts.seed_demo --confirm` against
an explicitly configured development database. The reference Product phase
ensures Application Domains and the published source policy before importing
its dedicated reference catalogs. Later phases reuse those stable identities.
The original standalone Unity/CRM and PostgreSQL sources remain intact.

The historical script names remain supported:

```bash
uv run python -m scripts.seed_application_domains_and_daps --database-name marketplace --confirm
uv run python -m scripts.seed_dap_technical_assets --database-name marketplace --confirm
```

The first requires existing canonical domains, owners and the bootstrap
administrator. It preserves Application Domain ownership and publishes the
administrator policy through normal validation, preview and publication. The
second imports Catalog → Schema → Table → Column metadata, then creates explicit
Mapping group memberships and publishes exclusions through delegated services.
Neither contacts Unity Catalog. Both reject production and incorrect database
acknowledgements. They reuse seed identities rather than creating duplicate
sources, Assets, policies or memberships on repeat runs.

The core eighteen domain portfolios retain 185 Tables and 1,560 Columns, including
existing maturity gaps in descriptions and ownership. Dedicated reference
Product outputs and delegation fixtures add separate catalogs. Synthetic
inventory receipts establish declared schema completeness without claiming a
remote scan. Products, quality checks, contracts and logical mappings keep their
links to exact table identities. The retired Database hierarchy phase is a
read-only compatibility validator; it never reparents Tables out of Schemas.

Use a fresh disposable PostgreSQL database for acceptance of this replacement;
there is no automatic deletion or migration of a previously seeded DAP catalog.
After any acceptance failure, fix the dependency, reset that disposable database
and rerun migration and the entire demo seed from the beginning.
