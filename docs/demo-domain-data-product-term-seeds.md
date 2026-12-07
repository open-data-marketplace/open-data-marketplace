# Demo Data Product–Business Term relationships

`scripts.seed_domain_data_product_terms` adds relationships from the 44
domain-aligned Data Products to existing, published Business Terms in their
own Data Domain. It does not create Products, glossaries or terms. The
declarative relationship plan also leaves intentional gaps to illustrate
different levels of demo metadata coverage; those tiers are synthetic test
fixtures, not assessments of actual enterprise maturity.

## Prerequisites and execution

Run the reference seed first so the canonical Data Domains, public glossaries,
Business Terms and domain stewards exist. Then run the Application Domain/DAP,
technical Asset and domain-aligned Data Product seeds in order:
[Demo Application Domains, DAP Source Systems and Technical Assets](demo-application-domain-seeds.md)
and [Demo Domain-Aligned Data Products](demo-domain-data-product-seeds.md).

From `server/`, acknowledge the exact configured development database:

```bash
uv run python -m scripts.seed_domain_data_product_terms \
  --database-name marketplace --confirm
```

Replace `marketplace` with the exact configured `DB_NAME`. The command refuses
production, a mismatched database acknowledgement, missing Products, or
ambiguous/conflicting prerequisite identities.

The complete `scripts.seed_demo --confirm` runner invokes this phase after the
44 domain Products exist. Standalone execution follows the same dependency order.

## Deterministic maturity and term plan

Maturity is declared per canonical Data Domain. Finance and Banking (the
canonical Banking domain has seed key `bank`) are high maturity. Life & Pensions
and Non-Life are medium-high; Customer, Reinsurance and Risk are medium; Human
Resources, Information Technology and International are low. Each country is
medium tier and explicitly links four valid same-country Terms per Product,
preserving the original twenty-Product plan and its intentional gaps.

The table lists the existing Business Terms assigned by the seed, grouped by
their owning glossary. An empty selection is intentional and represents an
unlinked low-maturity Product.

| Data Domain | Tier | Data Product | Existing glossary: Business Terms |
| --- | --- | --- | --- |
| Customer | medium | Customer 360 Profile | Customer & Party: Person, Prospect, Organisation |
| Customer | medium | Customer Consent & Preferences | Customer & Party: Person, Organisation |
| Finance | high | Financial Performance & Planning | Financial Accounting: Financial Transaction; Financial Position: Asset, Liability, Equity, Reserve, Investment, Financial Position, Solvency Ratio |
| Finance | high | General Ledger & Reconciliation | Financial Accounting: Financial Transaction; Financial Position: Asset, Liability, Equity |
| Human Resources | low | Workforce Overview | Workforce: Employment Contract, Work Assignment |
| Human Resources | low | Workforce Capacity & Skills | Workforce: Absence, Working Hours |
| Information Technology | low | Application & Platform Portfolio | Infrastructure & Cloud: Technology Platform, Infrastructure Component |
| Information Technology | low | Technology Service Operations | No Business Terms assigned |
| Reinsurance | medium | Reinsurance Treaty Portfolio & Exposure | Reinsurance Contracts: Reinsurance, Ceding Company, Retention, Reinsurance Coverage, Reinsurance Premium |
| Reinsurance | medium | Reinsurance Premiums & Recoveries | Reinsurance Risk & Finance: Counterparty, Counterparty Exposure; Reinsurance Contracts: Reinsurance Premium |
| Risk | medium | Enterprise Risk Exposure | Risk Management: Risk Event, Risk Owner; Operational Risk & Compliance: Operational Risk |
| Risk | medium | Risk Controls & Incidents | Operational Risk & Compliance: Operational Risk, Compliance Risk, Fraud Risk; Risk Management: Risk Event |
| Banking | high | Banking Accounts & Products | Savings & Banking: Bank Account, Savings Account, Account Holder, Banking Transaction, Deposit |
| Banking | high | Mortgage, Lending & Payments | Mortgages & Lending: Loan, Principal Amount; Savings & Banking: Bank Account, Account Holder |
| Life & Pensions | medium-high | Life & Pensions Portfolio | Life Insurance: Life Insurance Product; Pensions: Pension Product |
| Life & Pensions | medium-high | Life Benefits & Policy Servicing | Life Insurance: Sum Assured, Life Insurance Product |
| Non-Life | medium-high | Non-Life Policy & Coverage | Non-Life Products: Non-Life Insurance Product, Non-Life Policy, Property Insurance, Motor Insurance, Insured Object |
| Non-Life | medium-high | Non-Life Claims Payments & Reserves | Claims & Coverage: Coverage Limit, Deductible; Non-Life Products: Non-Life Policy, Insured Object |
| International | low | Enterprise Reference Data | No Business Terms assigned |
| International | low | Organizational & Legal Entity Reference | International Organisation: Legal Entity, Operating Entity |

This plan produces shared, semantically appropriate domain terms with
product-specific concepts as well as distinct term sets for the two high-tier
Products in each domain. Its intended distribution includes rich coverage,
moderate and sparse coverage, and an intentionally unlinked Product.

## Relationship lifecycle and reruns

The seed resolves Business Terms through their existing glossary and canonical
Data Domain. It only uses public glossaries and unarchived, published terms. It
does not relink terms already in an open review revision, including the draft
Product relationships from the original reference Product seed. This protects
existing review packages and steward decisions. Missing, private, archived,
draft or in-progress terms are reported; if a high-maturity Product has no
safely publishable term, the seed stops rather than claiming the required
Finance or Banking coverage.

New Product links use the existing Data Product service. As required by the
Business Term workflow, each new relationship is proposed in a working
revision and that relationship-only revision is published by the domain's
Lead Data Steward. Published term content is preserved; the new revision makes
the relationship effective for Product discovery, semantic representations
and maturity KPIs. The existing semantic catalogue invalidation mechanism
queues the affected refreshes; this seed does not add a separate indexer.

Reruns add only missing declared relationships. Published relationships
already present are preserved, as are unrelated Product–Term associations.
Draft, retired or pending-retirement links are not revived or deleted. Every
stored relationship for the declared seeded Products is checked through
`Data Product → Business Term → Glossary`; cross-domain associations stop the
transaction and the successful report has a zero violation count.

The application enforces the same exact-domain boundary on new proposals,
restoring a pending retirement and publishing a draft relationship. Both Product
term selectors search only the saved Product's domain. The original reference
Product seed also rejects preserved cross-domain Term links. Audit all Products,
including the reference Products and all relationship lifecycle states, with
`uv run python -m scripts.audit_product_term_domains` from `server/`.
The 2026-11-05 demo audit found 164 matching links and zero violations; no data
correction or reseed was needed.

## Persisted-state report

The command reports actual persisted rows, not just planned assignments. For
each Product it includes its domain, maturity tier, effective published term
count, term names and owning glossary, plus a coverage label: `covered` (4 or
more), `moderate` (3), `sparse` (1–2) or `unlinked` (0). The summary also gives
the number of resolved Products, relationships created by this run, total
effective Product–Term relationships, Products with and without coverage,
average links per maturity tier, missing/preserved prerequisite diagnostics,
and invalid cross-domain association count.

The report is environment-specific. Run the command against the authorized
development database to observe its actual Product names, glossary terms,
counts and owner-controlled relationship state.
