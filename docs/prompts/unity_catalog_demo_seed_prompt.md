# GitHub Copilot Prompt: Seed Databricks Unity Catalog Demo Metadata

## Objective

Create realistic **demo/test seed data** for the Databricks Unity Catalog technical metadata model already implemented in this application.

The seed must create:

- 1 Unity Catalog source system
- 1 catalog: `customer_analytics`
- 3 schemas representing a medallion-style architecture:
  - `bronze_crm`
  - `silver_crm`
  - `gold_marketing`
- several realistic tables per schema
- realistic columns and technical data types for every table
- the normal catalog -> schema -> table -> column containment relationships

Do not connect to Databricks. This is database seed data for demonstration/testing only.

Do not implement lineage in this task.

---

## 1. Inspect the existing implementation first

Before editing code, inspect the repository and understand:

- existing seed/bootstrap architecture
- source-system seeds
- technical asset seeds
- asset types
- relationship types
- the implemented `unity_catalog` connector
- Unity Catalog mapping/qualified-name helpers
- `DiscoveredAsset` identity conventions
- how external IDs are represented
- how source systems are linked to assets
- containment relationships
- metadata/attribute storage
- idempotent seed conventions
- existing MySQL/demo seeds that provide useful patterns

Reuse the existing seed infrastructure and canonical Unity Catalog identity/qualified-name logic wherever possible.

Do not introduce a separate seeding framework.

The seeded metadata must look like metadata that could have been produced by the actual Unity Catalog connector.

---

## 2. Source system

Create one fictional demo source system approximately representing:

```text
Name: Customer Analytics Unity Catalog
Code: databricks_customer_analytics
Connector type: unity_catalog
Description: Customer and marketing analytics platform containing CRM data organized using a medallion architecture.
```

Use only fields actually supported by the existing source-system model.

If connection configuration is mandatory, use clearly fictional/local placeholder configuration.

Never add:

- real Databricks credentials
- real access tokens
- production URLs
- secrets that resemble real secrets

The seeded system is for metadata demonstration only and does not need to pass a live connection test.

---

## 3. Catalog

Create exactly one catalog:

```text
customer_analytics
```

Description:

```text
Customer analytics catalog containing CRM ingestion, standardized customer data and curated marketing analytics datasets.
```

It must contain exactly these three demo schemas:

```text
bronze_crm
silver_crm
gold_marketing
```

The hierarchy must be:

```text
Customer Analytics Unity Catalog
└── customer_analytics
    ├── bronze_crm
    ├── silver_crm
    └── gold_marketing
```

---

# 4. Bronze CRM

`bronze_crm` represents CRM data close to the operational source structure.

Description:

```text
Raw CRM metadata representing source-oriented customer, account, lead, opportunity, campaign and interaction structures.
```

Create at least these tables:

```text
customers
contacts
accounts
leads
opportunities
activities
campaigns
```

Use realistic CRM structures and technical types.

### `customers`

```text
customer_id                  BIGINT      NOT NULL
external_customer_id         STRING
first_name                   STRING
middle_name                  STRING
last_name                    STRING
email_address                STRING
phone_number                 STRING
mobile_number                STRING
date_of_birth                DATE
customer_status              STRING
customer_type                STRING
preferred_language           STRING
country_code                 STRING
created_at                   TIMESTAMP
updated_at                   TIMESTAMP
source_system                STRING
```

### `contacts`

```text
contact_id                   BIGINT      NOT NULL
customer_id                  BIGINT
account_id                   BIGINT
first_name                   STRING
last_name                    STRING
job_title                    STRING
department                   STRING
email_address                STRING
phone_number                 STRING
mobile_number                STRING
contact_status               STRING
preferred_contact_method     STRING
created_at                   TIMESTAMP
updated_at                   TIMESTAMP
```

### `accounts`

```text
account_id                   BIGINT      NOT NULL
account_number               STRING
account_name                 STRING
account_type                 STRING
industry                     STRING
website                      STRING
phone_number                 STRING
billing_address_line1        STRING
billing_address_line2        STRING
billing_city                 STRING
billing_postal_code          STRING
billing_country_code         STRING
account_status               STRING
created_at                   TIMESTAMP
updated_at                   TIMESTAMP
```

### `leads`

```text
lead_id                      BIGINT      NOT NULL
campaign_id                  BIGINT
first_name                   STRING
last_name                    STRING
company_name                 STRING
job_title                    STRING
email_address                STRING
phone_number                 STRING
lead_source                  STRING
lead_status                  STRING
lead_score                   INT
country_code                 STRING
created_at                   TIMESTAMP
converted_at                 TIMESTAMP
updated_at                   TIMESTAMP
```

### `opportunities`

```text
opportunity_id               BIGINT      NOT NULL
account_id                   BIGINT
contact_id                   BIGINT
opportunity_name             STRING
opportunity_stage            STRING
opportunity_type             STRING
lead_source                  STRING
currency_code                STRING
estimated_value              DECIMAL(18,2)
probability_percentage       DECIMAL(5,2)
expected_close_date          DATE
actual_close_date            DATE
created_at                   TIMESTAMP
updated_at                   TIMESTAMP
```

### `activities`

```text
activity_id                  BIGINT      NOT NULL
customer_id                  BIGINT
contact_id                   BIGINT
account_id                   BIGINT
opportunity_id               BIGINT
activity_type                STRING
activity_subject             STRING
activity_date                TIMESTAMP
activity_status              STRING
channel                      STRING
campaign_id                  BIGINT
created_by                   STRING
created_at                   TIMESTAMP
updated_at                   TIMESTAMP
```

### `campaigns`

```text
campaign_id                  BIGINT      NOT NULL
campaign_name                STRING
campaign_type                STRING
campaign_status              STRING
channel                      STRING
start_date                   DATE
end_date                     DATE
target_segment               STRING
budget_amount                DECIMAL(18,2)
currency_code                STRING
created_at                   TIMESTAMP
updated_at                   TIMESTAMP
```

Populate ordinal position and nullability if supported by the current metadata model.

---

# 5. Silver CRM

`silver_crm` represents cleaned, standardized and consolidated CRM structures.

Description:

```text
Standardized and consolidated CRM structures prepared for reusable customer-oriented consumption.
```

Create at least:

```text
customers
contacts
accounts
leads
opportunities
activities
campaigns
customer_addresses
customer_preferences
```

Silver must not simply duplicate Bronze. Make the progression visible through standardized naming, consistent technical types, processing fields and derived/normalized concepts.

### `customers`

```text
customer_id                  BIGINT      NOT NULL
source_customer_id           STRING
customer_number              STRING
full_name                    STRING
first_name                   STRING
last_name                    STRING
birth_date                   DATE
customer_type                STRING
customer_status              STRING
preferred_language_code      STRING
country_code                 STRING
email_address                STRING
phone_number                 STRING
is_active                    BOOLEAN
source_system_code           STRING
source_created_at            TIMESTAMP
source_updated_at            TIMESTAMP
processed_at                 TIMESTAMP
```

### `contacts`

Include realistic standardized fields such as:

```text
contact_id
source_contact_id
customer_id
account_id
full_name
job_title
department
email_address
phone_number
preferred_contact_method
contact_status
is_active
source_created_at
source_updated_at
processed_at
```

### `accounts`

```text
account_id
source_account_id
account_number
account_name
account_type
industry_code
website_url
country_code
account_status
is_active
source_created_at
source_updated_at
processed_at
```

### `leads`

```text
lead_id
source_lead_id
campaign_id
customer_id
lead_source
lead_status
lead_score
email_address
country_code
created_date
converted_date
is_converted
processed_at
```

### `opportunities`

```text
opportunity_id
source_opportunity_id
account_id
primary_contact_id
opportunity_name
opportunity_stage
opportunity_type
currency_code
estimated_value
weighted_value
probability_percentage
expected_close_date
actual_close_date
is_closed
is_won
processed_at
```

### `activities`

Include approximately:

```text
activity_id
source_activity_id
customer_id
contact_id
account_id
opportunity_id
campaign_id
activity_type
activity_channel
activity_timestamp
activity_status
processed_at
```

### `campaigns`

Include approximately:

```text
campaign_id
source_campaign_id
campaign_name
campaign_type
campaign_status
channel_code
target_segment
start_date
end_date
budget_amount
currency_code
is_active
processed_at
```

### `customer_addresses`

Include approximately:

```text
customer_address_id
customer_id
address_type
address_line1
address_line2
city
postal_code
country_code
is_primary
valid_from
valid_to
processed_at
```

### `customer_preferences`

Include approximately:

```text
customer_id
preferred_language_code
preferred_channel
email_marketing_consent
sms_marketing_consent
phone_marketing_consent
personalization_consent
consent_updated_at
processed_at
```

Choose reasonable `STRING`, `BIGINT`, `INT`, `DECIMAL`, `BOOLEAN`, `DATE`, and `TIMESTAMP` types for these fields.

---

# 6. Gold Marketing

`gold_marketing` represents curated analytical structures for marketing analytics.

Description:

```text
Curated dimensional structures for marketing, campaign, engagement and conversion analytics.
```

Use a recognizable dimensional model with `dim_` and `fact_` table prefixes.

Create at least:

```text
dim_customer
dim_account
dim_campaign
dim_channel
dim_date
fact_campaign_interaction
fact_lead_conversion
fact_marketing_engagement
fact_opportunity
```

### `dim_customer`

```text
customer_key                 BIGINT      NOT NULL
customer_id                  BIGINT
customer_number              STRING
full_name                    STRING
customer_type                STRING
customer_status              STRING
age_group                    STRING
preferred_language_code      STRING
country_code                 STRING
country_name                 STRING
customer_segment             STRING
marketing_consent            BOOLEAN
valid_from                   TIMESTAMP
valid_to                     TIMESTAMP
is_current                   BOOLEAN
```

### `dim_account`

```text
account_key                  BIGINT      NOT NULL
account_id                   BIGINT
account_number               STRING
account_name                 STRING
account_type                 STRING
industry                     STRING
country_code                 STRING
country_name                 STRING
account_segment              STRING
is_active                    BOOLEAN
valid_from                   TIMESTAMP
valid_to                     TIMESTAMP
is_current                   BOOLEAN
```

### `dim_campaign`

```text
campaign_key                 BIGINT      NOT NULL
campaign_id                  BIGINT
campaign_name                STRING
campaign_type                STRING
campaign_status              STRING
channel_key                  BIGINT
target_segment               STRING
start_date                   DATE
end_date                     DATE
budget_amount                DECIMAL(18,2)
currency_code                STRING
```

### `dim_channel`

```text
channel_key                  BIGINT      NOT NULL
channel_code                 STRING
channel_name                 STRING
channel_group                STRING
is_digital                   BOOLEAN
```

### `dim_date`

```text
date_key                     INT         NOT NULL
calendar_date                DATE
day_of_week                  INT
day_name                     STRING
week_number                  INT
month_number                 INT
month_name                   STRING
quarter_number               INT
year_number                  INT
is_weekend                   BOOLEAN
```

### `fact_campaign_interaction`

```text
campaign_interaction_key     BIGINT      NOT NULL
date_key                     INT
customer_key                 BIGINT
campaign_key                 BIGINT
channel_key                  BIGINT
interaction_type             STRING
interaction_count            BIGINT
clicked_ind                  BOOLEAN
opened_ind                   BOOLEAN
responded_ind                BOOLEAN
converted_ind                BOOLEAN
interaction_timestamp        TIMESTAMP
```

### `fact_lead_conversion`

```text
lead_conversion_key          BIGINT      NOT NULL
date_key                     INT
customer_key                 BIGINT
account_key                  BIGINT
campaign_key                 BIGINT
channel_key                  BIGINT
lead_id                      BIGINT
lead_score                   INT
days_to_conversion           INT
converted_ind                BOOLEAN
conversion_value             DECIMAL(18,2)
currency_code                STRING
```

### `fact_marketing_engagement`

```text
marketing_engagement_key     BIGINT      NOT NULL
date_key                     INT
customer_key                 BIGINT
campaign_key                 BIGINT
channel_key                  BIGINT
impression_count             BIGINT
open_count                   BIGINT
click_count                  BIGINT
response_count               BIGINT
conversion_count             BIGINT
engagement_score             DECIMAL(10,4)
```

### `fact_opportunity`

```text
opportunity_key              BIGINT      NOT NULL
date_key                     INT
customer_key                 BIGINT
account_key                  BIGINT
campaign_key                 BIGINT
opportunity_id               BIGINT
opportunity_stage            STRING
estimated_value              DECIMAL(18,2)
weighted_value               DECIMAL(18,2)
actual_value                 DECIMAL(18,2)
currency_code                STRING
probability_percentage       DECIMAL(5,2)
won_ind                      BOOLEAN
closed_ind                   BOOLEAN
```

---

# 7. Make the medallion progression obvious

The demo metadata should intentionally tell this story:

```text
BRONZE
Source-oriented
Operational CRM structures
Close to source naming
        ↓
SILVER
Cleaned and standardized
Consistent naming/types
Reusable customer structures
        ↓
GOLD
Analytics-oriented
Dimensional structures
Business-facing marketing analytics
```

Do not make Bronze, Silver and Gold three copies of the same metadata.

A user browsing the catalog should immediately recognize the purpose of each layer.

---

# 8. Containment relationships

Create only normal technical containment relationships using the application's existing relationship model:

```text
catalog contains schema
schema contains table
table contains column
```

For example:

```text
customer_analytics
└── bronze_crm
    └── customers
        ├── customer_id
        ├── external_customer_id
        ├── first_name
        └── ...
```

Reuse the existing generic `contains` relationship type or equivalent.

Do not introduce Databricks-specific containment relationship types.

---

# 9. Qualified names and identity

The seed must use exactly the same qualified-name and identity conventions as the implemented Unity Catalog connector.

Inspect that implementation rather than guessing.

If the connector currently uses the following convention:

```text
unity_catalog://<source_system_code>/<catalog>
unity_catalog://<source_system_code>/<catalog>/<schema>
unity_catalog://<source_system_code>/<catalog>/<schema>/<table>
unity_catalog://<source_system_code>/<catalog>/<schema>/<table>/<column>
```

then representative values would be:

```text
unity_catalog://databricks_customer_analytics/customer_analytics
unity_catalog://databricks_customer_analytics/customer_analytics/bronze_crm
unity_catalog://databricks_customer_analytics/customer_analytics/bronze_crm/customers
unity_catalog://databricks_customer_analytics/customer_analytics/bronze_crm/customers/customer_id
```

But do not assume this is still the exact implementation. Inspect the code first.

Prefer importing/reusing canonical qualified-name and identity helpers from the Unity Catalog connector's mapping module rather than duplicating the logic in seed code.

A technical asset inserted by this seed and the same object later discovered through the actual connector should resolve to the same canonical identity wherever the architecture intends this.

Use deterministic external IDs consistent with the connector.

Do not randomly generate technical source identity on every seed run.

---

# 10. Descriptions and metadata

Add short realistic descriptions for:

- catalog
- schemas
- tables

Examples:

```text
customers:
Raw customer records originating from the CRM source.

silver_crm.customers:
Standardized customer records prepared for reusable downstream consumption.

dim_customer:
Customer dimension used by curated marketing analytics datasets.

fact_marketing_engagement:
Customer marketing engagement measurements by date, campaign and channel.
```

Where the existing technical asset model supports useful connector-specific metadata, populate it conservatively and consistently with what the actual Unity Catalog connector would emit.

Do not dump fictitious REST responses into `metadata_json`.

---

# 11. No lineage

This task must NOT create lineage.

Although the demo logically implies flows such as:

```text
bronze_crm.customers
    -> silver_crm.customers
    -> gold_marketing.dim_customer
```

do not create those relationships yet.

Likewise, do not seed column-level lineage.

Only create structural containment:

```text
catalog
    -> schema
        -> table
            -> column
```

Lineage will be implemented/seeding separately.

---

# 12. Seed implementation style

Follow existing repository seed conventions first.

Prefer a maintainable declarative model rather than hundreds of repetitive statements, for example:

```python
UNITY_CATALOG_DEMO = {
    "catalog": "customer_analytics",
    "schemas": [
        {
            "name": "bronze_crm",
            "tables": [
                {
                    "name": "customers",
                    "columns": [...],
                },
            ],
        },
    ],
}
```

Then use small helper functions to create/update assets and containment relationships through the existing persistence/seed architecture.

Do not sacrifice clarity merely to reduce line count.

---

# 13. Idempotency

The seed must be idempotent.

Running it multiple times must not create duplicate:

- source systems
- catalogs
- schemas
- tables
- columns
- containment relationships

Use the canonical deterministic technical identity rather than names alone where that matches existing behavior.

If a seeded object already exists, follow current repository seed conventions for safely updating or preserving it.

---

# 14. Validation and tests

After implementation, validate at minimum:

```text
1 source system
1 catalog
3 schemas

bronze_crm
  7+ tables
  columns on every table

silver_crm
  9+ tables
  columns on every table

gold_marketing
  9+ tables
  columns on every table
```

Tests should verify representative objects rather than brittle exact total column counts unless current seed tests use exact counts intentionally.

At minimum test:

- source system exists
- `customer_analytics` exists
- `bronze_crm`, `silver_crm`, and `gold_marketing` exist
- representative Bronze tables exist
- representative Silver tables exist
- every required Gold dimension/fact exists
- tables contain columns
- representative column names/types are correct
- hierarchy/containment is correct
- qualified names use the canonical Unity Catalog implementation
- identities are deterministic
- running the seed again does not duplicate the hierarchy
- no lineage relationships are introduced
- no real credentials/secrets are stored

Run existing relevant seed and metadata tests as a regression check.

---

# Acceptance criteria

The resulting test/demo hierarchy should resemble:

```text
Customer Analytics Unity Catalog
└── customer_analytics
    │
    ├── bronze_crm
    │   ├── customers
    │   │   ├── customer_id
    │   │   ├── external_customer_id
    │   │   ├── first_name
    │   │   ├── last_name
    │   │   └── ...
    │   ├── contacts
    │   ├── accounts
    │   ├── leads
    │   ├── opportunities
    │   ├── activities
    │   └── campaigns
    │
    ├── silver_crm
    │   ├── customers
    │   ├── contacts
    │   ├── accounts
    │   ├── leads
    │   ├── opportunities
    │   ├── activities
    │   ├── campaigns
    │   ├── customer_addresses
    │   └── customer_preferences
    │
    └── gold_marketing
        ├── dim_customer
        ├── dim_account
        ├── dim_campaign
        ├── dim_channel
        ├── dim_date
        ├── fact_campaign_interaction
        ├── fact_lead_conversion
        ├── fact_marketing_engagement
        └── fact_opportunity
```

The final implementation must:

1. use the existing seed infrastructure;
2. use the existing generic technical metadata model;
3. align identity and qualified names with the actual `unity_catalog` connector;
4. contain realistic CRM-oriented Bronze metadata;
5. contain standardized Silver metadata;
6. contain dimensional Gold marketing metadata;
7. include meaningful columns and technical data types for every table;
8. create only normal hierarchy/containment relationships;
9. be idempotent;
10. contain no real credentials;
11. create no lineage yet; and
12. leave existing seeds/tests working.

First inspect the repository and existing Unity Catalog connector implementation. Then implement the smallest clean solution consistent with the current architecture. Do not stop after writing a plan; implement and validate the seed.
