# Demo Critical Data Elements

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

## Source data and execution order

The existing `scripts.seed_reference_data` definitions are authoritative: 18 Data
Domains, 108 fictional people, 41 public ordinary glossaries and 360 ordinary Business Terms. The
reference seed creates the Domain Owner, Lead Data Steward and four Stewards for
each domain. All 108 accounts deliberately retain their global Guest role.

`reference_cdes.py` selects existing Terms by domain key, declared glossary name and
Term name. It contains no database-generated identifiers and never discovers its
plan by inventorying a running database. For example, Finance and Banking have
different Terms called Account Balance; the glossary/domain key prevents ambiguity.

The reference CLI now executes:

1. Mandatory John Doe Administrator creation, local PostgreSQL Source System registration and successful persisted discovery.
2. Existing atomic Users → Domains/responsibilities → Glossaries/Terms → Use Cases phase.
3. Atomic CDE phase after that catalogue commits.
4. Existing Data Products/Tags/business Comments phase, reusing bootstrap discovery.
5. Existing optional Unity Catalog technical demo and technical Comments commands.

CDEs need no technical source connection. Their standalone command requires only
the reference catalogue. `seed(db)` retains its established catalogue-only behavior;
the CLI registers the extra phase rather than changing existing seed helpers and
Product/Comment transactions. A CDE failure rolls back its entire phase while
preserving the previously committed catalogue. Production mode is rejected before
reference CLI writes and by the CDE seeder itself.

## Enterprise authority

The complete reference CLI now creates the independent bootstrap Administrator
John Doe before the reference catalogue and reuses `john.doe` for all **80** CDE
examples by default. `--cde-administrator-username` may select another existing,
enabled Administrator. The 108 governance reference users retain their Guest roles.

The standalone CDE command does not bootstrap accounts. Without an explicit
`--administrator-username` it creates **72 domain CDEs** and reports eight
enterprise examples unavailable. A supplied Administrator is used only for
enterprise creation/approval; its identity and role are never changed.

- Do not promote a seeded Guest account: the reference seed intentionally refuses
  conflicting account-wide roles on rerun. Use an independently established operator
  administrator, or retain the strict source-users-only/domain-only mode.

This is an explicit deployment prerequisite, not an implicit privilege escalation.
The isolated integration/browser tests use their own test-authentication administrator;
that fixture is not a new demo account created by either seed script.

## Dataset

| Scope | Count |
| --- | ---: |
| Customer | 4 |
| Finance | 4 |
| Human Resources | 4 |
| Information Technology | 4 |
| Reinsurance | 4 |
| Risk | 4 |
| Banking | 4 |
| Life & Pensions | 4 |
| Non-Life | 4 |
| International | 4 |
| Each of Belgium, Czechia, Greece, Hungary, Poland, Romania, Slovakia and Spain | 4 |
| Enterprise (administrator supplied) | 8 |
| Total with enterprise prerequisite | 80 |

Enterprise examples: Customer Identifier, Financial Transaction, Solvency Ratio,
Legal Entity, Risk Appetite, Application, Worker and Account Holder. Only Customer
Identifier and Legal Entity also have domain designations. The full plan covers
78 distinct Terms, leaving **282/360 (78.3%)** without any CDE. Domain-only mode covers
72 Terms, leaving **288/360 (80%)** undesignated. No Terms, Domains or Users are added
to reach a numerical target.

| Attribute | Full plan (80) | Domain-only (72) |
| --- | ---: | ---: |
| CRITICAL | 20 | 18 |
| HIGH | 40 | 36 |
| MEDIUM | 20 | 18 |
| APPROVED | 58 | 52 |
| PROPOSED | 18 | 16 |
| RETIRED | 4 | 4 |

The 18 existing Domain Owners are accountable for their own domain's records and
relevant enterprise concepts. Four different existing lead/steward participants per
domain supply **72 distinct stewards**. Domain leads perform domain decisions under
the actual publication policy; enterprise decisions require the explicitly supplied
administrator. Responsibility changes or disabled participants fail clearly before
CDE writes rather than granting additional rights.

Each designation has its own business reasoning and impact. Retired examples describe
previously prioritized controls while preserving their historical approval. The plan
uses a deterministic reference date, **24 October 2026**, and whole-second UTC-naive
history consistent with the existing seed conventions. Creation precedes approval by
two days and retirement by fourteen days. SQLAlchemy inserts each new proposal,
then flushes its authorized historical decisions so row versions are 1/2/3 for
proposed/approved/retired examples. HTTP lifecycle services commit, so the seed uses
the existing policy, schemas, model and repository within its caller's transaction;
it does not alter the live API or add a new lifecycle/audit framework.

The original ten-domain plan has six overdue reviews, twelve within 30 days, twenty-four later
reviews and six without a review date. These dates do not move on rerun; the live
Due for review statistic naturally changes as calendar time passes.

## Run

Apply existing migrations, then use the documented reference seed command. The
mandatory bootstrap scan completes before the reference catalogue and CDE phases;
connector failure therefore prevents both phases from starting.

For the complete reference workflow with enterprise examples:

```bash
cd server
uv run python -m scripts.seed_reference_data \
  --development-database YOUR_DEMO_DATABASE --confirm \
  --cde-administrator-username YOUR_EXISTING_ADMIN_USERNAME \
  --source-system-code YOUR_CONFIGURED_DEMO_SOURCE
```

After the reference catalogue already exists, run only CDEs:

```bash
uv run python -m scripts.seed_critical_data_elements \
  --development-database YOUR_DEMO_DATABASE --confirm \
  --administrator-username YOUR_EXISTING_ADMIN_USERNAME
```

For the standalone CDE command only, omit the administrator option for 72 domain
records and eight explicit unavailable diagnostics. The complete reference command
uses John Doe when the option is omitted. Database acknowledgement must match the
configured `DB_NAME`; it does not select a different database. Production is rejected.
No seed command resets or deletes records.

The natural identity is `(business_term_id, data_domain_id)` with SQL `IS NULL` for
enterprise scope. Existing manual, edited, approved or retired designations are
preserved verbatim; retirement never frees uniqueness. Required source names must
resolve exactly once. Missing/ambiguous/archived dependencies and missing authority
stop the transaction with a diagnostic. Domain locks serialize seed plans, while
MySQL's generated-scope unique index remains authoritative for races with other
writers. Unexpected integrity failures propagate and roll back the phase.
