# Demo Business layer seed

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

This phase is included in `scripts.seed_demo --confirm` and can also run on its own. It adds **108 Business Objects, 324 Business Attributes, eighteen Collections and 540 published Business Term relationships** on a fresh overlay: exactly six Objects and eighteen Attributes for each of the eighteen canonical Data Domains. “Business domain” here means the existing Data Domain, not Application Domain. The eight country children of International reuse existing canonical subjects and shared logical models.

## Copy and paste

The [complete demo seed](installation.md#database-migrations-and-demo-data) already includes this phase. To preview or rerun it separately, use these commands from the repository root. Use the exact configured `DB_NAME` in place of `marketplace` if different:

```bash
cd server
uv run --no-sync alembic upgrade head
uv run --no-sync python -m scripts.seed_business_layer --database-name marketplace --dry-run
uv run --no-sync python -m scripts.seed_business_layer --database-name marketplace --confirm
```

The database argument acknowledges the configured database; it never selects another database. Both modes reject production. Dry-run exercises the real services and validation inside one transaction and rolls back its rows. Reported additions in dry-run are proposed, not persisted; MySQL may still consume auto-increment numbers. No development data is loaded merely by installing this script.

The complete runner executes this phase after Audit Explorer and before Logical Data Models, Business Rules, demo user activity and strict [vertical linkage](demo-vertical-linkage-seeds.md). It requires the eighteen canonical Data Domains, their enabled Lead Data Stewards, and the reference Glossaries and named Business Terms. Optional technical connections, new accounts and new responsibilities are unnecessary. Missing or ambiguous reference Domains and conflicting prerequisite identities abort the overlay. Unrelated manually maintained Domains are preserved without inventing models for them.

## Context and model

The plan was grounded in the live development Data Domain descriptions and vocabulary, and in the existing reference catalogue and domain Data Product/DAP seed definitions. The inspected seeds include the complete runner, bootstrap/reference, Application Domain/DAP and technical Asset phases, domain Products and Product–Term links, Database hierarchy, Data Quality/history, CDEs, Tags, classifications, Comments, Data Issues, ODCS Contracts, Audit Explorer and user activity. Their existing output and ordering are preserved.

Each domain gets a public Collection named **<Data Domain> Business Model**. All Objects and Attributes are created through the shared Business Term services, owned and published by an existing enabled Lead Data Steward in the exact domain. Definitions describe business meaning, effective dates and realistic operational rules. Attribute properties include synthetic examples and explicit demo context. These are catalogue definitions; they do not install executable insurance, banking or HR rules.

| Data Domain | Six Business Objects |
| --- | --- |
| Customer | Customer Profile; Customer Relationship Record; Customer Consent Record; Contact Preference Record; Customer Interaction Record; Customer Household |
| Finance | Ledger Account Record; Accounting Journal Entry; Accounting Journal Line; Financial Reporting Period; Cost Centre Record; Account Reconciliation Record |
| Human Resources | Workforce Person Record; Employment Agreement Record; Workforce Position Record; Workforce Assignment Record; Workforce Absence Record; Workforce Skill Profile |
| Information Technology | Application Portfolio Record; Technology Platform Record; Managed Configuration Item; Technology Service Record; Technology Change Record; Technology Incident Record |
| Reinsurance | Reinsurance Treaty Record; Reinsurance Counterparty Record; Treaty Coverage Layer; Ceded Premium Record; Ceded Claim Record; Reinsurance Recovery Record |
| Risk | Enterprise Risk Register Entry; Risk Assessment Record; Risk Control Record; Control Assessment Record; Operational Risk Incident Record; Risk Remediation Record |
| Banking | Banking Account Record; Savings Account Record; Mortgage Agreement Record; Loan Account Record; Bank Payment Order; Booked Banking Transaction |
| Life & Pensions | Life Policy Record; Life Policy Participant Record; Life Policy Coverage Record; Life Premium Schedule; Beneficiary Nomination Record; Pension Entitlement Record |
| Non-Life | Non-Life Policy Record; Insured Property Record; Non-Life Coverage Record; Non-Life Claim Record; Non-Life Claim Reserve; Non-Life Claim Payment |
| International | International Business Unit Record; International Legal Entity Record; Country Operation Record; Regional Product Record; Local Regulatory Requirement Record; Country Reporting Submission |

Every model contains eighteen explicitly defined characteristics, three per Object. Examples include Consent Purpose Code and Consent Decision Status for Customer, Journal Debit/Credit Amounts for Finance, Assigned Weekly Hours and Assignment Full-Time Equivalent for HR, Monthly Service Availability for IT, Treaty Attachment and Recovery Amounts for Reinsurance, Control Effectiveness and Residual Risk for Risk, Mortgage Principal and Loan-to-Value for Banking, Monthly and Annualized Premium for Life & Pensions, Claim Reserves and Payments for Non-Life, and Local Reporting Currency and Country Submission Period for International.

The complete names, definitions, examples, object assignments and directed relationship plans are reviewable in [reference_business_layer.py](../server/scripts/reference_business_layer.py). Monetary examples and organizational codes are fictional. No personal records or usable financial routing details are inserted.

## Relationships

Each domain starts with 30 new assertions:

- Eighteen Attribute → Object `part_of` assertions: an attribute is a characteristic of its modeled entity. The inverse display reads “has part”.
- Five meaningful Object → Object assertions, such as Savings Account `is_a` Banking Account, Journal Line `part_of` Journal Entry, Recovery `related_to` Ceded Claim, and Booked Transaction `derived_from` Payment Order.
- Six Object → existing Business Term `related_to` assertions, resolved by exact Data Domain and reference Glossary. Existing reference terms may be draft or published; their states and review packages remain untouched. Existing CDE designations on those identities remain attached.
- One Attribute → Attribute assertion per domain: `derived_from` for an actual calculation/input dependency, or `related_to` for contextual associations. A dependency can identify one input without claiming it is the entire calculation; definitions explain the full formula where applicable.

The script uses the four existing glossary-local Starter Kit types (`is_a`, `part_of`, `derived_from`, `related_to`), created only in its own new Collections. It does not add a separate relationship system or change the types or flags of an existing reference Glossary. Cross-Collection references honor both existing permission flags. Assertions are created as proposals and published in exact relationship-only working revisions, following normal authorization and history rules.

## Preservation, transactions and reruns

The overlay creates its own records instead of promoting or reclassifying any of the original 200 reference Terms. Earlier Products, Asset mappings, CDEs, quality histories, Comments, Tags, classifications, Data Issues and Contracts are neither reseeded nor changed. Existing reference Term revision pointers and ownership stay intact. The normal audit and semantic invalidation mechanisms apply to new catalogue writes.

A stable seed key is stored in immutable revision properties. Reruns resolve that key across revision history, so a steward's rename or removal of seed properties in a later revision does not cause a duplicate. A marked Collection is scoped to its domain. Unmarked namesakes, moved seed identities or conflicting relationship semantics stop the transaction rather than being adopted or overwritten.

All changes across all eighteen domains use one transaction; a conflict in the final domain rolls back earlier additions. Domain locks serialize this overlay against another concurrent invocation. A clean rerun creates zero records, types, relationships or revisions. Missing assertions may be added using relationship-only revisions, while archived or reclassified records, open working reviews, retired predicates and draft/retired/pending-retirement assertions are preserved and reported. Other users' drafts are never published. Content or lifecycle decisions can therefore reduce effective counts on later runs; the report distinguishes additions, preserved decisions and actual current contents.

The JSON result includes the `dry_run` flag, creation counts, diagnostics, per-domain Object/Attribute names and published outgoing relationship counts. The fresh target is six Objects, eighteen Attributes and 30 assertions per domain. No schema migration or dependency change is needed beyond the existing `0114_business_layer` migration.

## Operational architecture alignment

The scoped blueprint in `reference_domain_architecture.py` retains six Objects and eighteen Attributes per domain while replacing generic projection characteristics with real operational meanings. Loan-to-Value belongs to the Mortgage Agreement; Loan Account characteristics describe its balance, reference and repayment state. Non-Life case reserve excludes expense reserves, and Life benefit coverage retains its own meaning. The [coverage contract](demo-vertical-linkage-seeds.md#coverage-contract) includes all current published Objects/Attributes, including non-seed records; it never uses only this blueprint as the business denominator.
