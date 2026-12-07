# Demo threaded Comments

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.

## Architecture and integration

The checked-in seed definitions are authoritative. No existing database contents
were inspected to design these conversations. Reference seeds declare ten Data
Domains, sixty users (one Owner, one Lead Steward and four Stewards per domain),
200 Business Terms and forty Use Cases. A subsequent scanned-source Product phase
creates fifteen Data Products. The independent Unity Catalog seed declares 353
Assets in a synthetic Customer Analytics Source System; its optional lineage seed
adds Data Flow relationships.

`server/scripts/reference_comments.py` declares the conversations, participants,
original/edit content and fixed timestamps. `server/scripts/seed_comments.py`
resolves those declared identities, checks permissions and persists the discussions.
The existing Tag seed natural-key resolver is shared rather than duplicated.
The Product phase adds business discussions after its existing Tag assignments,
in the same transaction as Product composition. Reference vocabulary has already
committed in the earlier phase, matching the existing failure boundary.

Unity Catalog remains independent: it requires no reference users. Run the final
Comments command after both catalogues exist to add asset discussions and any
missing business discussions. It never classifies or comments on arbitrary Assets
discovered by a scan: only the named, source-defined synthetic paths are eligible.
No API, schema, migration, frontend or permission changes are required.

## Coverage and content

Baseline totals below exclude manually created discussions and include the two
retained deleted placeholders. Normal API comment counts exclude deleted rows.
Counts derive from the seed definitions and are verified by executing those
definitions on isolated MySQL.

| Entity type | Total entities | With discussions | Without discussions | Without (%) | Comments | Roots | Replies |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Data Products | 15 | 6 | 9 | 60% | 27 | 8 | 19 |
| Use Cases | 40 | 14 | 26 | 65% | 34 | 15 | 19 |
| Business Terms | 200 | 50 | 150 | 75% | 80 | 50 | 30 |
| Data Assets | 353 | 75 | 278 | 78.8% | 100 | 75 | 25 |
| Total | 608 | 145 | 463 | 76.2% | 241 | 148 | 93 |

Products discuss customer identifier joins, marketing permission, ledger cut-offs,
risk context, pension privacy and claims reconciliation. Use Cases discuss actual
input dependencies, success criteria and intended decisions. Fifty named Business
Terms distinguish related concepts in their seeded glossary. Asset discussions
cover five declared tables and their seventy columns, using actual qualified paths,
column types and nullable contracts. Most discussions are short; selected Products
and Use Cases contain four-person threads with three reply levels.

Eighteen comments (7.5%) have one previous-body revision and row version 2. Two
parents (0.8%) are soft-deleted: obsolete Customer Profile onboarding guidance and
an incorrect assumption about country filing reviews. Each retains a corrective
reply. Public Comments projections and HTTP responses mask their stored content.

## Participants and authority

Participants resolve through `seed_reference_data.username` using the existing
per-domain person definitions, never generated user IDs. All sixty existing users
participate; technical discussions use Customer-domain Stewards as authenticated
readers. Owner and Lead Steward responses stay in the corresponding business domain.
Each participant is checked through the existing Comments target/read service.
Moderators are the Customer Lead Steward and International Domain Owner, verified
through the same governance decision used by Comments moderation.

The principal seed scripts declare no Custodian memberships or Application Domain
hierarchy. The synthetic Source System has no domain association. Consequently
these seeds do not fabricate Custodian access or moderate Asset discussions. Reader
participation does not imply metadata-edit or moderation permission.

## Identity, chronology and preservation

Each conversation and message has a stable source key. A conversation-key SHA-256
hash anchors its timestamp within a fixed October 2026 interval; message offsets
place parents before replies. Timestamps are UTC-naive to match existing SQLAlchemy
DATETIME conventions and use whole-second precision. Edited snapshots occur two
hours after creation; moderation occurs four hours after creation, after replies.
Do not change existing keys, author slots, parents or creation anchors when adding
more conversations; those values constitute the seed identity contract.

Runtime lookup uses entity type, natural-key-resolved entity ID, author, parent and
creation timestamp. Text alone is never the identity. Matching current content or
immutable revision history verifies original seeded content, allowing normal manual
edits and moderation to survive reruns. Ambiguous or unrelated occupied anchors
fail clearly; they are never overwritten. Permanently erased content without
recognisable history also fails safely rather than being recreated. Existing
seeded rows are not updated, and extra user conversations are untouched.

Target locks serialize concurrent seeds for the same entities. Dependency/read/
moderator checks precede writes. Missing or ambiguous entities/users fail with
instructions; no broken reference is silently skipped. New replies to an existing
deleted parent are refused. Initial messages are inserted before rare edit and
moderation demonstrations are applied, preserving replies without physical deletion.

Repositories, immutable CommentRevision snapshots and existing audit attribution
are reused. Explicit seeded timestamps require coordinated repository/ORM writes:
the ordinary mutation services commit themselves and use runtime timestamps, which
would break the seed transaction and deterministic history. Their read and moderation
authorization checks are reused explicitly. All writes, history and audit events
participate in the caller's transaction; any failure rolls the phase back.

## Execution

Configure a development/demo database and the reference seed's explicit scanned
Source System using the existing installation instructions. Arguments acknowledge
the configured database; they do not choose one. Never run these against production.

```bash
cd server
uv run alembic upgrade head
uv run python -m scripts.seed_reference_data \
  --development-database YOUR_DEMO_DATABASE \
  --source-system-code YOUR_CONFIGURED_DEMO_SOURCE --confirm
uv run python -m scripts.seed_unity_catalog_demo \
  --database-name YOUR_DEMO_DATABASE --confirm
# Optional lineage; Comments do not depend on it.
uv run python -m scripts.seed_unity_catalog_demo_lineage \
  --database-name YOUR_DEMO_DATABASE --confirm
uv run python -m scripts.seed_comments \
  --development-database YOUR_DEMO_DATABASE --confirm
```

Either catalogue branch may run first. The final Comments command requires both.
A clean Product phase creates 141 business comments, thirteen revisions and two
moderation examples. The final command then adds 100 asset comments and five
revisions. Rerunning the final command creates zero records and preserves IDs,
timestamps, versions and content.
