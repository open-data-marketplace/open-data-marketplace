# Demo Domain-Aligned Data Products

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

`scripts.seed_domain_data_products` adds 44 synthetic Data Products to the
repository's eighteen canonical Data Domains: two per original Domain and three
per country child of International.
This is additive to the 15 products created by the reference catalogue seed;
it does not rename, replace or relink those records.

## Prerequisites and execution

Run database migrations and the existing reference seed first, then run the
Application Domain/DAP seed and the technical Asset seed documented in
[Demo Application Domains, DAP Source Systems and Technical Assets](demo-application-domain-seeds.md).
The Product seed requires the shared enterprise Unity Catalog and every domain’s
declared catalog, schema and table Assets. Published rules establish each
Asset’s effective Data Domain; platform custody does not determine membership. It does not create domains, users or technical
Assets.

From `server/`, acknowledge the exact configured development database:

```bash
uv run python -m scripts.seed_domain_data_products \
  --database-name marketplace --confirm
```

Replace `marketplace` with the exact configured `DB_NAME`. The command refuses
production, a mismatched database acknowledgement, missing prerequisites or
ambiguous/conflicting product identities.

## Product and technical table plan

Each product uses the existing `DataProductAsset` association and links only
to table Assets from its domain's DAP. The table sets are explicitly declared,
semantically distinct within each domain and disjoint between that domain's
products. The plan distributes all 185 operational tables from the preceding technical
seed; original Products link 4–7 tables and country Products link 3–4. No columns or
Business Terms are linked by this seed. All Products have explicitly declared,
same-domain Use Case associations in `PRODUCT_USE_CASES`; reruns restore missing
declared associations through the shared Product service.

The 15 reference Products use 47 separate synthetic Tables in `*_reference`
catalogues under the original domain-owned DAPs. They never claim the operational Tables
listed below. The following table preserves the original ten-domain plan. Both Product seed paths require each output's Source System Data
Domain to match its Product's Data Domain; unassigned domains are ineligible.

| Data Domain | Data Product | DAP | Technical tables  Recorded Use Cases |
| --- | --- | --- | ---  --- |
| Customer | Customer 360 Profile | `dap_customer` | `customer_profile`, `party_role`, `customer_address`, `household_relationship`, `customer_segment`  Customer 360 View; Customer Retention Insights |
| Customer | Customer Consent & Preferences | `dap_customer` | `contact_preference`, `consent_record`, `interaction_history`, `customer_identifier`, `customer_lifecycle_status`, `contact_point`  Customer Consent Monitoring; Next Best Action |
| Finance | Financial Performance & Planning | `dap_finance` | `cost_center`, `profit_center`, `financial_period`, `trial_balance`, `budget_plan`, `management_report_fact`, `currency_reference`  Group Financial Reporting; Financial Forecasting; Cost Management Insights |
| Finance | General Ledger & Reconciliation | `dap_finance` | `ledger_account`, `journal_entry`, `journal_line`, `account_reconciliation`, `supplier_invoice`, `payment_instruction`  Financial Close Control; Group Financial Reporting |
| Human Resources | Workforce Overview | `dap_hr` | `employee_record`, `organization_unit`, `position_record`, `employment_contract`  Strategic Workforce Planning; Employee Onboarding Insights; Workforce Compliance Monitoring |
| Human Resources | Workforce Capacity & Skills | `dap_hr` | `workforce_capacity`, `absence_summary`, `learning_completion`, `skill_profile`  Strategic Workforce Planning; Talent Mobility |
| Information Technology | Application & Platform Portfolio | `dap_it` | `application_register`, `infrastructure_component`, `platform_inventory`, `environment_register`, `configuration_item`  Application Portfolio Optimisation; Cloud Estate Optimisation |
| Information Technology | Technology Service Operations | `dap_it` | `service_catalogue`, `change_record`, `deployment_event`, `technology_incident`, `service_level_measure`  IT Service Reliability; Technology Risk Monitoring |
| Reinsurance | Reinsurance Treaty Portfolio & Exposure | `dap_reinsurance` | `reinsurance_treaty`, `treaty_counterparty`, `treaty_exposure`, `reinsurance_coverage`, `exposure_allocation`  Reinsurance Portfolio Optimisation; Counterparty Exposure Monitoring; Reinsurance Scenario Analysis |
| Reinsurance | Reinsurance Premiums & Recoveries | `dap_reinsurance` | `ceded_premium`, `ceded_claim`, `recovery_record`, `treaty_transaction`, `treaty_renewal`  Reinsurance Recovery Monitoring |
| Risk | Enterprise Risk Exposure | `dap_risk` | `risk_register_entry`, `risk_assessment`, `risk_exposure`, `key_risk_indicator`, `risk_scenario`  Enterprise Risk Monitoring; Predictive Risk Analytics; Risk Appetite Monitoring |
| Risk | Risk Controls & Incidents | `dap_risk` | `control_register`, `control_test_result`, `operational_risk_incident`, `risk_issue`, `remediation_action`  Operational Risk Monitoring; Risk Appetite Monitoring |
| Banking | Banking Accounts & Products | `dap_banking` | `bank_account`, `banking_product`, `savings_plan`, `bank_customer_relationship`  Savings Personalisation; Payment Monitoring |
| Banking | Mortgage, Lending & Payments | `dap_banking` | `mortgage_contract`, `loan_account`, `payment_order`, `account_transaction`  Mortgage Customer Insights; Mortgage Credit Risk Monitoring; Payment Monitoring |
| Life & Pensions | Life & Pensions Portfolio | `dap_life` | `life_policy`, `policy_version`, `policy_coverage`, `premium_schedule`, `policy_participant`, `policy_status_history`  Life Policy Servicing; Policy Compliance Monitoring |
| Life & Pensions | Life Benefits & Policy Servicing | `dap_life` | `benefit_entitlement`, `beneficiary_nomination`, `life_claim`, `policy_event`, `surrender_request`  Pension Participant Insights; Retirement Planning Insights; Life Policy Servicing |
| Non-Life | Non-Life Policy & Coverage | `dap_nonlife` | `nonlife_policy`, `insured_object`, `coverage_record`, `insured_incident`, `claim_assessment`  Coverage Adequacy Monitoring |
| Non-Life | Non-Life Claims Payments & Reserves | `dap_nonlife` | `claim_record`, `claim_reserve`, `claim_payment`, `recovery_record`, `claim_status_history`, `claim_party`, `claim_exposure`  Claims Triage; Claims Fraud Detection; Claims Settlement Optimisation |
| International | Enterprise Reference Data | `dap_international` | `country_reference`, `shared_status_code`, `localized_label`, `business_calendar`, `regulatory_requirement`, `regional_product`  International Data Governance Monitoring; Cross-Border Customer Insights |
| International | Organizational & Legal Entity Reference | `dap_international` | `business_unit`, `organization_hierarchy`, `legal_entity_reference`, `business_partner`, `regional_operation`, `local_reporting_submission`  International Performance Insights; Country Regulatory Reporting |

These are illustrative business descriptions and product metadata. Each product
is created as an uncertified, subject-oriented product with a deterministic
daily, weekly or monthly refresh frequency. On a fresh seed, the first 17 products
in the table are published through the ordinary application publication workflow
after linking their technical tables. The remaining three stay in Build. Together
with the reference catalogue and eight country portfolios, this gives 59 products:
31 Published, 14 Build, 12 Design and 2 Retired. Each country adds one Published,
one Build and one Design Product. Existing product statuses are preserved on rerun.
No production approval or data refresh is implied.

Country Product names and disjoint table partitions are declared alongside the
original plan in `reference_domain_data_products.py`; their country-specific
Use Cases cover the scenarios in the
[country baseline](demo-application-domain-seeds.md#application-domains-and-catalog-rules).
Their ten tables are shared across three useful outputs, not copied into three
full inventories or additionally assigned to International.

## Ownership, integrity and reruns

Owners are selected only from enabled people with an existing responsibility in
the exact Data Domain. Selection prefers the Data Domain Owner, then Lead Data
Steward, then Steward, with a stable username tie-break. The first two eligible
people are assigned across the domain's Products where available, keeping country
Design Products with the Lead rather than a demo Steward disabled by the later
account-activity phase; if only
one eligible person exists, that person owns both. Each owner creates their
product through the existing Data Product service, so ownership is accepted
without creating an ownership task.

The seed resolves each Data Product's domain through the canonical domain
record. It resolves each table's domain from the table's actual Source System
foreign key, and verifies its marked technical-seed identity and persisted
`catalog → schema → table` `contains` hierarchy. It validates every persisted
product-to-table link and reports a failure with both product and Asset details
if a link crosses domains, uses the wrong DAP or no longer points to a marked
technical table. The report's cross-domain violation count must be zero.

Seeded product definitions carry the marker
`[Marketplace domain-aligned data product demo seed]`. Reruns add only missing
products or missing declared links, preserve valid owner changes and unrelated
catalogue records, and refuse unmarked name collisions, wrong-domain owners,
unexpected product links or tables already assigned to another product. No
existing association is removed or overwritten.

Published Products are never downgraded or relinked on rerun. Their current
immutable declaration is revalidated and compared with the seed definition and
explicit table composition; conflicting changes fail for operator review.
See [Data Product seed publication](demo-data-product-publication-seeds.md) for
all seed paths, provenance rules and historical database verification results.

The CLI calculates its report from persisted rows: each declared product name, owner,
linked table names and DAP per Data Domain, created product/link counts and
cross-domain violations. Business-Term associations are intentionally left to
a later seed phase.

The [domain architecture report](demo-vertical-linkage-seeds.md) uses these operational Products as its implementation backbone and lists unrepresented reference Product tables explicitly. Parent-table context and explicit Column membership are separate measures; this seed declares table outputs only.
