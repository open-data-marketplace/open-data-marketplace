# GitHub Copilot Prompt: Seed Column-Level Lineage for the Unity Catalog Demo Data

## Context

Continue in the current context window. The previous task already created working seed data for a fictional Databricks Unity Catalog source system with this medallion hierarchy:

```text
customer_analytics
├── bronze_crm
├── silver_crm
└── gold_marketing
```

The catalog, schemas, tables, columns, qualified names, external identities, containment relationships, and source-system records already exist and the seed works.

Do **not** rebuild or duplicate that seed.

This task is specifically to seed realistic **column-level lineage / data-flow relationships** between those existing technical assets:

```text
Bronze columns
    -> Silver columns
        -> Gold columns
```

The repository already has a default technical **Data Flow** relationship type. Inspect and reuse the existing metamodel/relationship implementation and the migration/seed code that establishes that relationship type and its allowed asset-type pairs. Do not create a new lineage relationship type if the existing Data Flow relationship is the intended mechanism.

---

# Objective

Seed enough realistic column-level lineage to create a rich demo of the medallion architecture.

The direction must always represent data flowing downstream:

```text
bronze_crm.<table>.<column>
    -> silver_crm.<table>.<column>
        -> gold_marketing.<table>.<column>
```

The lineage should demonstrate:

- direct 1:1 mappings
- renamed columns
- columns propagated through Bronze -> Silver -> Gold
- derived Silver fields
- Gold dimension attributes sourced from Silver
- Gold fact measures sourced from Silver
- Gold dimension/fact keys where a meaningful source mapping exists
- multiple source columns contributing to a derived downstream column where appropriate

However, this is **lineage metadata only**. Do not implement actual transformations, ETL jobs, SQL pipelines, notebooks, Spark jobs, or Databricks workflows.

---

# 1. Inspect the existing implementation first

Before editing code, inspect the repository and the seed created in the immediately preceding task.

Specifically identify:

- the Unity Catalog demo seed module/data structure
- how the seeded source system and assets are looked up
- canonical external qualified names
- deterministic external IDs
- the generic `AssetRelationship` model
- technical relationship APIs/services if relevant
- the existing generic `contains` relationship behavior
- the existing default **Data Flow** relationship type
- `app/assets/default_metamodel.py`
- the canonical Data Flow definition in `seed_default_metamodel(...)`
- allowed source/target asset-type pairs for Data Flow
- how relationship direction is represented
- how relationship metadata/properties are stored
- existing lineage/data-flow tests
- existing seed idempotency patterns

Also inspect migration `0043_data_flow_relationship_type.py` and its underlying seed helper rather than duplicating its metamodel definitions.

Do not assume the relationship code or direction. Establish it from the repository.

---

# 2. Use existing assets, do not recreate them

This lineage seed must resolve and reuse the technical assets produced by the existing Unity Catalog demo seed.

Do NOT create duplicate:

- source systems
- catalogs
- schemas
- tables
- columns
- containment relationships

The task should only add the appropriate data-flow/lineage relationships between existing assets.

Prefer looking assets up using their canonical source-system identity or external qualified name rather than relying on display names alone.

If reusable qualified-name helpers exist in the Unity Catalog connector/seed implementation, use them.

---

# 3. Lineage granularity

Seed **column-level lineage**.

The principal relationships must therefore connect:

```text
column -> column
```

Do not create a second manually maintained set of table-level lineage relationships unless the current application's lineage model explicitly requires them.

If table-level lineage is automatically derived from column-level Data Flow by existing application logic, rely on that implementation.

If the repository requires explicit table-level Data Flow for lineage visualization, inspect that behavior and add only the minimum required relationships. Do not assume this requirement.

The primary source of truth for this seed should remain the column mappings.

---

# 4. Mapping conventions

A mapping definition should conceptually support:

```python
{
    "sources": [
        "bronze_crm.customers.first_name",
        "bronze_crm.customers.last_name",
    ],
    "target": "silver_crm.customers.full_name",
}
```

or whatever declarative structure fits the existing seed code.

Prefer a readable declarative mapping definition rather than hundreds of one-off relationship inserts.

For straightforward mappings, support concise definitions such as:

```python
("bronze_crm.customers.customer_id", "silver_crm.customers.customer_id")
```

Keep the implementation maintainable because more demo lineage will likely be added later.

---

# 5. Bronze -> Silver customer lineage

Seed comprehensive representative lineage for `bronze_crm.customers` -> `silver_crm.customers`.

At minimum include mappings conceptually equivalent to:

```text
bronze_crm.customers.customer_id
    -> silver_crm.customers.customer_id

bronze_crm.customers.external_customer_id
    -> silver_crm.customers.source_customer_id

bronze_crm.customers.first_name
    -> silver_crm.customers.first_name

bronze_crm.customers.last_name
    -> silver_crm.customers.last_name

bronze_crm.customers.first_name ─┐
                                 ├-> silver_crm.customers.full_name
bronze_crm.customers.middle_name ┤
bronze_crm.customers.last_name ──┘

bronze_crm.customers.date_of_birth
    -> silver_crm.customers.birth_date

bronze_crm.customers.customer_type
    -> silver_crm.customers.customer_type

bronze_crm.customers.customer_status
    -> silver_crm.customers.customer_status

bronze_crm.customers.preferred_language
    -> silver_crm.customers.preferred_language_code

bronze_crm.customers.country_code
    -> silver_crm.customers.country_code

bronze_crm.customers.email_address
    -> silver_crm.customers.email_address

bronze_crm.customers.phone_number
    -> silver_crm.customers.phone_number

bronze_crm.customers.source_system
    -> silver_crm.customers.source_system_code

bronze_crm.customers.created_at
    -> silver_crm.customers.source_created_at

bronze_crm.customers.updated_at
    -> silver_crm.customers.source_updated_at
```

Do not fabricate upstream mappings for Silver processing metadata such as `processed_at` if that value is generated by the processing layer rather than copied from Bronze.

Likewise, only map `is_active` if an existing Bronze field provides a credible source for the derivation. If not, leave it as an unmapped derived field for this demo.

---

# 6. Bronze -> Silver accounts

Create representative mappings from:

```text
bronze_crm.accounts
    -> silver_crm.accounts
```

At minimum cover:

```text
account_id -> account_id
account_id -> source_account_id          only if consistent with the seeded model/semantics
account_number -> account_number
account_name -> account_name
account_type -> account_type
industry -> industry_code
website -> website_url
billing_country_code -> country_code
account_status -> account_status
created_at -> source_created_at
updated_at -> source_updated_at
```

Where the seeded `source_account_id` has a better source field than `account_id`, use the actual semantically correct source.

Do not force mappings solely to maximize lineage density.

---

# 7. Bronze -> Silver contacts

Create mappings from:

```text
bronze_crm.contacts
    -> silver_crm.contacts
```

Include representative mappings for:

```text
contact_id
customer_id
account_id
first_name + last_name -> full_name
job_title
department
email_address
phone_number
preferred_contact_method
contact_status
created_at -> source_created_at
updated_at -> source_updated_at
```

If `source_contact_id` exists but no separate Bronze source identifier exists, use the most semantically reasonable existing source only if consistent with the demo model.

---

# 8. Bronze -> Silver leads

Create mappings from:

```text
bronze_crm.leads
    -> silver_crm.leads
```

Include at least:

```text
lead_id -> lead_id
lead_id -> source_lead_id                if appropriate for the demo model
campaign_id -> campaign_id
lead_source -> lead_source
lead_status -> lead_status
lead_score -> lead_score
email_address -> email_address
country_code -> country_code
created_at -> created_date
converted_at -> converted_date
converted_at -> is_converted             as a derived relationship if relationship metadata supports marking derivations
```

The source seed may not contain a Bronze `customer_id` for leads. Do not invent a source mapping if one does not exist.

---

# 9. Bronze -> Silver opportunities

Create mappings from:

```text
bronze_crm.opportunities
    -> silver_crm.opportunities
```

Include at least:

```text
opportunity_id -> opportunity_id
opportunity_id -> source_opportunity_id      if appropriate
account_id -> account_id
contact_id -> primary_contact_id
opportunity_name -> opportunity_name
opportunity_stage -> opportunity_stage
opportunity_type -> opportunity_type
currency_code -> currency_code
estimated_value -> estimated_value
estimated_value + probability_percentage -> weighted_value
probability_percentage -> probability_percentage
expected_close_date -> expected_close_date
actual_close_date -> actual_close_date
opportunity_stage and/or actual_close_date -> is_closed   if appropriate
opportunity_stage -> is_won                                if appropriate
```

Represent transformations only using fields already supported by the relationship model. Do not change the core lineage model just to encode formulas.

---

# 10. Bronze -> Silver activities and campaigns

Also create useful mappings for:

```text
bronze_crm.activities -> silver_crm.activities
bronze_crm.campaigns  -> silver_crm.campaigns
```

For activities include fields such as:

```text
activity_id
customer_id
contact_id
account_id
opportunity_id
campaign_id
activity_type
channel -> activity_channel
activity_date -> activity_timestamp
activity_status
```

For campaigns include:

```text
campaign_id
campaign_name
campaign_type
campaign_status
channel -> channel_code
target_segment
start_date
end_date
budget_amount
currency_code
```

Use the actual seeded column names.

---

# 11. Silver customer-related tables

The Silver seed also contains structures such as:

```text
customer_addresses
customer_preferences
```

Only give them Bronze lineage where a credible source column exists in the Bronze demo data.

For example, if `customer_addresses` was populated conceptually from customer billing/address data but the Bronze customer table does not actually contain those columns, do not invent nonexistent source columns.

The lineage seed should favor correctness and understandable demonstrations over artificially connecting every column.

---

# 12. Silver -> Gold dimensions

Create realistic lineage from the standardized Silver layer into the Gold dimensions.

## `silver_crm.customers` -> `gold_marketing.dim_customer`

Seed representative mappings such as:

```text
silver_crm.customers.customer_id
    -> gold_marketing.dim_customer.customer_id

silver_crm.customers.customer_number
    -> gold_marketing.dim_customer.customer_number

silver_crm.customers.full_name
    -> gold_marketing.dim_customer.full_name

silver_crm.customers.customer_type
    -> gold_marketing.dim_customer.customer_type

silver_crm.customers.customer_status
    -> gold_marketing.dim_customer.customer_status

silver_crm.customers.birth_date
    -> gold_marketing.dim_customer.age_group

silver_crm.customers.preferred_language_code
    -> gold_marketing.dim_customer.preferred_language_code

silver_crm.customers.country_code
    -> gold_marketing.dim_customer.country_code

silver_crm.customers.country_code
    -> gold_marketing.dim_customer.country_name
```

If `customer_segment` is derived from customer attributes available in Silver, connect the most credible contributing source columns. Do not invent new columns.

If `marketing_consent` is logically sourced from `silver_crm.customer_preferences`, map the appropriate consent fields from that table to `gold_marketing.dim_customer.marketing_consent` rather than pretending it comes from `silver_crm.customers`.

For example, appropriate contributing lineage may include:

```text
silver_crm.customer_preferences.email_marketing_consent ─┐
silver_crm.customer_preferences.sms_marketing_consent ───┼-> gold_marketing.dim_customer.marketing_consent
silver_crm.customer_preferences.phone_marketing_consent ──┘
```

Only use columns that actually exist in the successful seed.

Surrogate/SCD management columns such as:

```text
customer_key
valid_from
valid_to
is_current
```

may legitimately have no direct source-column lineage. Do not invent lineage for generated technical fields.

---

# 13. Silver accounts -> Gold account dimension

Map:

```text
silver_crm.accounts
    -> gold_marketing.dim_account
```

Include mappings such as:

```text
account_id -> account_id
account_number -> account_number
account_name -> account_name
account_type -> account_type
industry_code -> industry
country_code -> country_code
country_code -> country_name
is_active -> is_active
```

If `account_segment` is derived from one or more Silver account attributes, add reasonable contributing lineage only from actual source columns.

Do not map generated Gold SCD/surrogate fields unless there is a real Silver source.

---

# 14. Silver campaigns -> Gold campaign dimension

Map:

```text
silver_crm.campaigns
    -> gold_marketing.dim_campaign
```

Include:

```text
campaign_id -> campaign_id
campaign_name -> campaign_name
campaign_type -> campaign_type
campaign_status -> campaign_status
target_segment -> target_segment
start_date -> start_date
end_date -> end_date
budget_amount -> budget_amount
currency_code -> currency_code
```

If `channel_key` is a generated surrogate from `channel_code`, a reasonable lineage relationship may be:

```text
silver_crm.campaigns.channel_code
    -> gold_marketing.dim_campaign.channel_key
```

but only if this style of transformation lineage fits the application's existing Data Flow semantics. Do not add new model features to express it.

---

# 15. Gold channel dimension

Seed lineage into:

```text
gold_marketing.dim_channel
```

Use actual Silver channel-related fields, primarily from:

```text
silver_crm.campaigns.channel_code
silver_crm.activities.activity_channel
```

where semantically appropriate.

Representative examples:

```text
silver_crm.campaigns.channel_code
    -> gold_marketing.dim_channel.channel_code

silver_crm.campaigns.channel_code
    -> gold_marketing.dim_channel.channel_name

silver_crm.activities.activity_channel
    -> gold_marketing.dim_channel.channel_code
```

Avoid nonsensical overmapping. Several source columns may contribute to a conformed dimension attribute where useful for illustrating lineage.

Generated `channel_key` may remain without direct lineage unless the existing data-flow semantics intentionally represent surrogate-key derivation.

---

# 16. Gold date dimension

`gold_marketing.dim_date` is largely generated/calendar-derived.

Do not create fake source lineage for every date attribute.

It is acceptable for `dim_date` columns such as:

```text
day_of_week
day_name
week_number
month_number
month_name
quarter_number
year_number
is_weekend
```

to have no Silver source-column relationship in this seed.

If the application benefits from showing that business dates feed the date dimension, only add mappings if they are semantically sensible and consistent with the model.

---

# 17. Silver -> Gold facts

Create strong representative lineage for the Gold fact tables.

## `fact_campaign_interaction`

Use primarily:

```text
silver_crm.activities
silver_crm.campaigns
```

Representative mappings:

```text
silver_crm.activities.activity_id
    -> gold_marketing.fact_campaign_interaction.campaign_interaction_key
    only if surrogate-key derivation lineage is appropriate

silver_crm.activities.customer_id
    -> gold_marketing.fact_campaign_interaction.customer_key

silver_crm.activities.campaign_id
    -> gold_marketing.fact_campaign_interaction.campaign_key

silver_crm.activities.activity_channel
    -> gold_marketing.fact_campaign_interaction.channel_key

silver_crm.activities.activity_type
    -> gold_marketing.fact_campaign_interaction.interaction_type

silver_crm.activities.activity_timestamp
    -> gold_marketing.fact_campaign_interaction.interaction_timestamp

silver_crm.activities.activity_timestamp
    -> gold_marketing.fact_campaign_interaction.date_key
```

Flags/counts such as `clicked_ind`, `opened_ind`, `responded_ind`, `converted_ind`, and `interaction_count` may derive from `activity_type` / `activity_status`. Add those contributing relationships where they create understandable lineage.

## `fact_lead_conversion`

Use primarily:

```text
silver_crm.leads
```

and relevant campaign/customer/account references when those actual columns exist.

Examples:

```text
lead_id -> lead_id
customer_id -> customer_key
campaign_id -> campaign_key
lead_score -> lead_score
created_date + converted_date -> days_to_conversion
is_converted -> converted_ind
converted_date -> date_key
```

Only map `conversion_value`, `account_key`, `channel_key`, etc. when suitable Silver source fields actually exist.

## `fact_marketing_engagement`

Use primarily:

```text
silver_crm.activities
silver_crm.campaigns
```

Model lineage for the Gold aggregates from source activity concepts, for example:

```text
customer_id -> customer_key
campaign_id -> campaign_key
activity_channel -> channel_key
activity_timestamp -> date_key
activity_type -> impression_count
activity_type -> open_count
activity_type -> click_count
activity_status -> response_count
activity_status -> conversion_count
activity_type + activity_status -> engagement_score
```

These are data-flow dependencies, not transformation formulas. Do not claim exact formula semantics unless the relationship model already stores them.

## `fact_opportunity`

Use primarily:

```text
silver_crm.opportunities
```

with representative mappings:

```text
opportunity_id -> opportunity_id
account_id -> account_key
primary_contact_id and/or related customer fields -> customer_key only if semantically supported
opportunity_stage -> opportunity_stage
estimated_value -> estimated_value
weighted_value -> weighted_value
currency_code -> currency_code
probability_percentage -> probability_percentage
is_won -> won_ind
is_closed -> closed_ind
actual_close_date -> date_key
```

Only map `actual_value` if a credible Silver source exists. Otherwise leave it unmapped.

---

# 18. Preserve the layer direction

All medallion lineage must flow in this direction:

```text
bronze_crm -> silver_crm -> gold_marketing
```

Never create reverse relationships such as:

```text
gold -> silver
silver -> bronze
```

Do not create direct Bronze -> Gold lineage for fields that already flow through Silver. The demo should clearly communicate the medallion architecture.

The expected path is:

```text
Bronze column
   -> Silver column
       -> Gold column
```

This is important because the lineage UI should later be able to traverse the full path across layers.

---

# 19. Relationship metadata

Inspect the existing relationship model before adding metadata.

If Data Flow relationships already support useful generic metadata such as description, source, mapping kind, transformation type, or properties, use it conservatively.

For example, if supported, useful distinctions might be:

```text
direct
renamed
derived
aggregated
```

However:

- do not alter the generic relationship schema merely for this seed
- do not introduce free-form transformation SQL
- do not invent formulas
- do not add Databricks-specific relationship fields

If the relationship model has no mapping-kind concept, simply create the existing Data Flow relationships.

---

# 20. Idempotency

The lineage seed must be fully idempotent.

Running it repeatedly must not duplicate Data Flow relationships.

Use the repository's canonical relationship identity/upsert behavior.

If such helper behavior already exists, reuse it rather than building seed-specific duplicate detection.

---

# 21. Missing assets and defensive validation

Do not silently create assets when a lineage endpoint cannot be found.

Because this seed depends on the previous Unity Catalog demo seed, fail clearly during development/seed validation if required representative assets are missing.

Use a helper conceptually similar to:

```python
require_asset("silver_crm.customers.customer_id")
```

that resolves canonical identity and gives a useful developer-facing error if the expected demo asset does not exist.

Do not expose or create unrelated production behavior for this.

Optional mappings may be skipped only when explicitly classified as optional in the seed definition.

---

# 22. Tests

Add/update tests according to existing repository seed-test conventions.

At minimum verify:

### Bronze -> Silver

```text
bronze_crm.customers.customer_id
    -> silver_crm.customers.customer_id

bronze_crm.customers.external_customer_id
    -> silver_crm.customers.source_customer_id

bronze_crm.customers.first_name
    -> silver_crm.customers.full_name

bronze_crm.customers.last_name
    -> silver_crm.customers.full_name
```

### Silver -> Gold

```text
silver_crm.customers.customer_id
    -> gold_marketing.dim_customer.customer_id

silver_crm.customers.full_name
    -> gold_marketing.dim_customer.full_name

silver_crm.accounts.account_name
    -> gold_marketing.dim_account.account_name

silver_crm.campaigns.campaign_name
    -> gold_marketing.dim_campaign.campaign_name
```

### Fact lineage

Verify several representative mappings into:

```text
fact_campaign_interaction
fact_lead_conversion
fact_marketing_engagement
fact_opportunity
```

### Path continuity

Verify at least one complete two-hop lineage path exists, for example:

```text
bronze_crm.customers.customer_id
    -> silver_crm.customers.customer_id
        -> gold_marketing.dim_customer.customer_id
```

and another renamed/derived path, for example:

```text
bronze_crm.customers.first_name ─┐
                                 ├-> silver_crm.customers.full_name
bronze_crm.customers.last_name ──┘
                                      |
                                      v
                          gold_marketing.dim_customer.full_name
```

### Direction

Assert there are no seeded Gold -> Silver or Silver -> Bronze Data Flow relationships.

### Idempotency

Run the lineage seed twice and verify relationship counts/identities remain stable with no duplicates.

### No duplicate asset creation

Verify the lineage seed does not change the number of technical assets created by the demo asset seed.

---

# 23. Keep this as a separate logical seed step

The existing Unity Catalog demo metadata seed works already.

Prefer keeping lineage as a separate, clearly named seed function/module or clearly separated phase, for example conceptually:

```text
seed_unity_catalog_demo_metadata(...)
seed_unity_catalog_demo_lineage(...)
```

Follow actual project naming conventions.

If the normal demo bootstrap should execute both, invoke lineage only **after** the technical metadata seed so all endpoints are guaranteed to exist.

Do not tightly couple the base metadata definitions to lineage relationship insertion if that makes the seed harder to maintain.

---

# 24. Validation

After implementation, run the normal seed against a clean test/dev database and inspect the resulting lineage.

Validate that:

1. the existing Unity Catalog demo data still seeds successfully;
2. the same technical assets are reused;
3. Bronze columns have Data Flow edges to Silver columns;
4. Silver columns have Data Flow edges to Gold columns;
5. representative end-to-end Bronze -> Silver -> Gold paths exist;
6. direct, renamed and derived mappings are represented sensibly;
7. the graph contains no reverse medallion edges;
8. the graph does not contain accidental containment-as-lineage relationships;
9. no lineage endpoints refer to nonexistent assets;
10. running the seed repeatedly produces no duplicates;
11. no connector code or Databricks REST calls are needed to create the demo lineage;
12. existing migrations, seeds, linting, typing and tests continue to pass.

---

# Acceptance criteria

The completed demo should support lineage paths resembling:

```text
bronze_crm.customers.customer_id
        |
        v
silver_crm.customers.customer_id
        |
        v
gold_marketing.dim_customer.customer_id
```

A renamed path:

```text
bronze_crm.customers.preferred_language
        |
        v
silver_crm.customers.preferred_language_code
        |
        v
gold_marketing.dim_customer.preferred_language_code
```

A multi-source derived path:

```text
bronze_crm.customers.first_name ─────┐
bronze_crm.customers.middle_name ────┼──> silver_crm.customers.full_name
bronze_crm.customers.last_name ──────┘               |
                                                     v
                                  gold_marketing.dim_customer.full_name
```

And analytical paths such as:

```text
bronze_crm.opportunities.estimated_value
        |
        v
silver_crm.opportunities.estimated_value
        |
        v
gold_marketing.fact_opportunity.estimated_value
```

The final result should be a realistic but understandable demo lineage graph showing the progression:

```text
CRM source-oriented Bronze
          ->
standardized Silver
          ->
analytics-oriented Gold
```

Do not attempt to connect every column merely for completeness. Prefer semantically credible lineage that produces a useful demonstration.

Most importantly, reuse the existing generic Data Flow relationship type, existing asset identifiers, existing relationship persistence mechanism, and the successful Unity Catalog demo seed from the current context.

Do not create a parallel lineage model.

Implement the seed, tests, and validation. Do not stop after producing a plan.
