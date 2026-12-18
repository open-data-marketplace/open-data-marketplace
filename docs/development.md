# Development and Validation

[Documentation index](README.md) · [Project overview](../README.md)

Follow [Installation and Local Development](installation.md) first. If you provisioned Python through an approved managed environment, keep `--no-sync` on commands that should reuse it.

## Installer validation

The [guided installer](installation.md#guided-first-install-ubuntu-and-macos) checks configuration and basic startup. Application linting, type checking, tests and builds remain the separate checks below.

From the repository root, check installer syntax and its regression tests:

```bash
bash -n scripts/first-install.sh
bash -n scripts/tests/first-install.test.sh
bash scripts/tests/first-install.test.sh
```

The regression tests require the installed Python dependencies in
`server/.venv` and a supported Node.js. They verify terminal prompts,
secret preservation, database diagnostics, occupied ports and process cleanup.
They use temporary files, simulated database responses and loopback listeners.

To check a real existing installation without installing, migrating or starting services, run:

```bash
bash scripts/first-install.sh --check
```

For a full local installation and startup check, run
`bash scripts/first-install.sh --smoke-test`. It installs packages, applies
pending migrations to the configured local development database and stops the
servers after verification. Use `--skip-python-install` to reuse an existing
Python environment. To verify startup on an already prepared environment, run
`npm run dev -- --smoke-test` from the project root. If another application
owns a default port, add `--api-port 18000 --client-port 18080`. Run the smoke
test on the platform you intend to support.

## Frontend Validation

Run frontend checks from `client/`:

```bash
npm run lint
npm run lint:css
npm run type-check
npm run format:check
npm run test
npm run build
```

ESLint uses the JavaScript and TypeScript recommended rules and Vue essential
correctness rules. TypeScript files and both Vue TypeScript script styles also
use TypeScript's project service for focused checks: `await-thenable`,
`no-floating-promises`, `no-misused-promises`, `no-duplicate-type-constituents`,
and `no-unnecessary-type-assertion`. Prettier handles formatting separately;
`vue-tsc` remains the type checker.

Use `npm run lint:fix` for automatic ESLint fixes and `npm run format` for
Prettier formatting. The existing `npm run typecheck` alias is retained.
Prettier skips generated OpenAPI types, lock files, dependencies, and build/test
artifacts; regenerate API types rather than editing their formatting manually.
Vue files retain semicolons so formatting preserves compilable multi-statement
template event handlers; standalone TypeScript keeps the existing semicolon-free style.

Stylelint checks CSS files and Vue
`<style>` blocks with standard and Vue-compatible configurations, retaining
correctness rules without enforcing naming or formatting preferences.
Use `npm run lint:css:fix` to apply supported CSS fixes.

Changes to rendered UI also require Playwright validation in the running
development application, including screenshot comparison with applicable
references in `docs/design/`. See [AGENTS.md](../AGENTS.md#mandatory-validation)
for required visual checks and reporting.

### Trace a protected page

Use **My tasks → Data Use Contract approvals** as a read-only example. Start in
`client/` with the locked dependencies and Playwright Chromium available. In
one terminal run `npm run dev -- --host 127.0.0.1 --port 18626 --strictPort`.
In another terminal in the same directory run the following Bash command.

```bash
E2E_BASE_URL=http://127.0.0.1:18626 npm run test:e2e -- e2e/tasks/my-tasks.spec.mjs -g "owner-scoped independent tasks" --output=../test-results/foundations/walkthrough
```

The [fixture and scenario](../client/e2e/tasks/my-tasks.spec.mjs) supply a
private session, products and a synthetic approval queue. No API server,
account or seed data is needed. The test visits `/#my-tasks?owner_id=88`,
opens the approvals tab and checks five rows and one queue request. Neither
`owner_id` nor `user_id` should reach the API. No decision is submitted.

1. **Entry and return.** [WelcomePage](../client/src/components/application/WelcomePage.vue)
   links to `#my-tasks`, lazy-loads `MyTasksPage` and passes the current user
   and route query. Check both `protectedRoute` (anonymous access) and
   `safeReturnRoute` (validated sign-in destination) in
   [applicationAccess](../client/src/services/applicationAccess.ts).
   Keep the [breadcrumb](../client/src/components/shared/breadcrumbRoutes.ts)
   and [layout registration](../client/src/components/shared/marketplaceLayouts.ts)
   aligned with the route.
2. **Rendering and state.** [MyTasksPage](../client/src/components/tasks/MyTasksPage.vue)
   uses MarketplacePage for the frame and [TaskTable](../client/src/components/tasks/TaskTable.vue)
   for rows. Follow `changeQuery` through the shell's `navigate` handler and
   back to `routeQuery`. Search, domain, page and sort belong in the URL.
   `loadRows` ignores stale responses. Exercise empty and retry states with
   the same spec's queue fixtures.
3. **Contract and authority.** [listMyPendingReviews](../client/src/services/dataUseContracts.ts)
   serializes the filters and returns the generated
   [DataUseContractPendingReviewPage](../client/src/services/generated/data_use_contract_pending_review_page.ts).
   The [FastAPI handler](../server/app/data_use_contracts/router.py)
   `list_my_pending_reviews` derives the reviewer from `CurrentUser` on
   `GET /data-use-contracts/pending-reviews/me`. A hidden link cannot enforce
   ownership. Update OpenAPI first for contract changes and regenerate with
   `npm run generate:my-task-types` in the configured development environment.
4. **Before contributing.** For a new page run `npm run audit:layouts`, the
   frontend checks above and the [browser gate](../client/e2e/README.md).
   Verify anonymous denial, authorized deep links, Back, loading and retry,
   keyboard access, both themes and narrow layouts. Check the
   [payload report](frontend-performance.md) for accidental eager imports.

### Technical Metadata navigation

[Technical Metadata destinations](../client/src/components/technical_metadata/destinations.ts)
own the section and Source System tab names. Use `sourceList`, `createSource`
or `sourceRoute(17, 'history')` without a leading hash. Add the hash for an
anchor and append query state separately. The short overview URL and the
explicit `/overview` bookmark open the same tab. The shell still resolves
`admin/source-systems` and `admin/technical-metadata` before parsing.

Keep labels in the navigation components. For a new tab, add a round trip
in [destinations.test.ts](../client/src/components/technical_metadata/destinations.test.ts),
check the public allowlist in applicationAccess and review the capability
in WelcomePage. A recognized path alone grants no access. Delegated Filter
Groups use group permissions. Anonymous history uses public reads, while
the signed-in history and relationships checks require scan access.
The API remains responsible for authorization.

The shell checks [agent readiness](../client/src/services/agentReadiness.ts)
without loading the conversation transport. Keep chat history and streaming
imports in the on-demand workflow. The frontend loading browser test guards
this boundary.

### Mapping selections and display values

[Mapping options](../client/src/components/business_glossary/mappingOptions.ts)
turn authorized results into picker labels, paths, badges and icons for
glossaries, Collections and Logical Data Models. Preserve result order and
pass the search signal through to the service. An empty scope leaves Analyze
disabled. Keep saved scope labels independent of later searches.

Use [shared presentation](../client/src/utils/presentation.ts) for the name
and day displays shared by Use Cases, contracts, tasks and Critical Data
Elements. A missing profile name falls back to the username. Choose a date
format by the field's meaning and leave wire values intact.

| Field | Display contract |
| --- | --- |
| Calendar day | `2026-01-01` stays 1 January in both Los Angeles and Tokyo. Use the viewer's locale and medium date. |
| Instant shown as a day | `2026-01-01T00:15:00` from the UTC API and `2025-12-31T19:15:00-05:00` both display 31 December in Los Angeles and 1 January in Tokyo. |
| Asset timestamps | [parseUtcTimestamp](../client/src/utils/relativeDateTime.ts) respects supplied offsets. Asset details show local date and short time. Ownership shows the UTC day in the viewer's locale. History keeps the original datetime and shows British date and time with a UTC label. |
| Business Term information | Keep British day, month, year and local hour and minute. The card treats an unzoned value as local, unlike the UTC API helper. Omit missing or invalid values. |

Check optional fields before formatting. Do not turn a missing date into
today or the Unix epoch. Run the following in Bash from `client/`.

```bash
for zone in America/Los_Angeles Asia/Tokyo; do
  TZ=$zone npm run test -- src/utils/{presentation,relativeDateTime}.test.ts src/components/{asset/AssetHistory,business_term/BusinessTermDetailPage}.test.ts
done
```

### Standalone modules with test consumers

These modules have no identified runtime importer in this client. Retain
their tested contracts until a maintainer confirms retirement or integration.
Use the active entry points below for changes to the running application.

| Module and current consumer | Reason to retain | Active implementation |
| --- | --- | --- |
| [HomeDomainTiles tests](../client/src/components/discover/HomeDomainTiles.test.ts) | Standalone multi-page Domain tile search, selection and retry examples | [MarketplaceHome](../client/src/components/discover/MarketplaceHome.vue) builds its own Domain cards. |
| [AssetProvenanceSection tests](../client/src/components/asset/AssetProvenanceSection.test.ts) | Manual and discovered origin examples, optional provenance and safe external links | [DataAssetDetailPage](../client/src/components/asset/DataAssetDetailPage.vue) renders the current metadata. |
| [maturityAnalytics tests](../client/src/services/maturityAnalytics.test.ts) | Request examples for overlap, sources and contract diagnostics, including cancellation signals | [DataManagementMaturityPage](../client/src/components/data_management_maturity/DataManagementMaturityPage.vue) loads overview and coverage via dataManagementMaturity. |

### Focused checks for policy and catalog changes

The [request risk examples](../client/src/components/data_use_contract/requestRisk.examples.json)
are shared by the rendered request preview and server calculation. Keep expected
levels explicit. Only the server determines submitted risk. Run
`npm run test -- src/components/data_use_contract/RequestDataUseContractPage.test.ts`
from `client/` and `uv run pytest tests/data_use_contracts/test_request_risk.py`
from `server/` in a full checkout. Include both tests when changing exclusions,
classification fallback, redaction versions or bundle decisions.

For the [catalog workspace](../client/src/services/catalogWorkspace.ts), compare
`npm run type-check` with `npm run type-check -- --noUncheckedIndexedAccess`.
The latter is advisory and exits nonzero for other modules. Inspect diagnostics
for `src/services/catalogWorkspace.ts` specifically. The pilot addressed 12
diagnostics with two local changes. Eight followed a bounded pair lookup
(now iterating entries) and four assumed a nonempty pattern group (now
constructed with a first member). Neither required suppression or a public
type change. Run `npm run test -- src/services/catalogWorkspace.test.ts` to
protect ordering and the 100-conflict and 10,000-comparison limits. Before
expanding, estimate the number of distinct assumptions in the next module
and test missing values separately from proven invariants.

## Backend Validation

The default development and CI profile is `uv sync --locked --group dev`.
It runs the backend checks without the optional model runtime. Use
`uv sync --locked --group dev --extra model-runtime` on a supported platform to
exercise the native Transformers and tokenizer test. The test uses a local
fixture and needs no model weights. Run it explicitly from `server/` with
`uv run --no-sync pytest -rs tests/semantic_index/model_runtime/test_embedding_model_runtime.py::test_cli_native_offline_fixture`.
An optional-runtime skip in the default profile is expected.

Run from `server/` after installing the locked development dependencies:

```bash
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync pyright
uv run --no-sync pytest
```

Ruff checks application code, migrations, scripts, and tests for Python errors,
unused imports/variables, import ordering, Python 3.12 improvements, and suspicious
constructs. Use `uv run --no-sync ruff check . --fix` for safe fixes and
`uv run --no-sync ruff format .` for formatting. Pyright uses basic checking against the
project's `.venv`, including API, ORM, migrations, scripts, and test code.
PostgreSQL integration tests require an isolated database ending in `_test` and run
sequentially; do not use the application or production database.
Baseline round trips, catalogue-wide governance tests, and destructive
metamodel/seed tests create unique fixture-owned schemas inside that database.
The role needs schema creation privileges, ICU and the trusted `unaccent`
extension, not `CREATEDB`. Fixtures refuse unsafe reset targets and remove only
schemas they created; they never erase another module's
immutable release or assessment evidence.

The locked profile installs the declared Python adapter packages. SQL Server
adapter and full-registry tests also need the host's **ODBC Driver 18 for SQL
Server**. Installing `pyodbc` alone does not provide that native driver. Live
external MySQL tests additionally require `MYSQL_TEST_URL` pointing to an
isolated MySQL database whose name ends in `_test`. Use `pytest -rs` to see
which optional provider and driver tests skipped.

## Isolated Asset capacity benchmark

[The Asset benchmark](../server/scripts/benchmark_assets.py) measures the actual
Assets router, authentication, synchronous session lifecycle and Pydantic response
serialization. It excludes unrelated workers/model providers and hosting/proxy
overhead; it retains the schema startup guard. It is not a production load test.

Provision a **separate empty PostgreSQL 16+ instance**, with the `marketplace`
role, a dedicated loopback port, and `cluster_name=marketplace-f05-benchmark`.
Do not reuse the normal application/test service or reset a populated catalogue.
The benchmark requires the exact database name `marketplace_asset_capacity_test`
or `marketplace_asset_small_test`, `ENV=test`, disabled dotenv, and the existing
five-second application statement budget. Its seed refuses populated Asset tables.

For example, using existing native binaries on Linux, from the repository root:

```bash
umask 077
mkdir -p test-results/f05-assets/socket
# Supply a new fixture-only password, not retained application credentials.
read -rs PGPASSWORD
export PGPASSWORD
printf '%s\n' "$PGPASSWORD" > test-results/f05-assets/postgres-password
PG_BIN=/usr/lib/postgresql/16/bin
"$PG_BIN/initdb" -D "$PWD/test-results/f05-assets/postgres" \
  --username=marketplace --pwfile="$PWD/test-results/f05-assets/postgres-password" \
  --auth-host=scram-sha-256 --auth-local=scram-sha-256
"$PG_BIN/pg_ctl" -D "$PWD/test-results/f05-assets/postgres" \
  -l "$PWD/test-results/f05-assets/postgres.log" \
  -o "-h 127.0.0.1 -p 55485 -k $PWD/test-results/f05-assets/socket -c cluster_name=marketplace-f05-benchmark -c track_io_timing=on" start
"$PG_BIN/createdb" -h 127.0.0.1 -p 55485 -U marketplace marketplace_asset_capacity_test
```

Set `DB_USER=marketplace`, `DB_PASSWORD` to that fixture password,
`DB_HOST=127.0.0.1`, `DB_PORT=55485`, `DB_NAME=marketplace_asset_capacity_test`,
`ENV=test`, `PYTHON_DOTENV_DISABLED=1`, `DB_SELECT_TIMEOUT_MS=5000`, and a valid
**fixture-only** `ENCRYPTION_KEY` using the installation key instructions.
Keep the installed environment and corporate CA configuration; do not independently
resolve dependencies or disable TLS validation.

```bash
cd server
uv run --no-sync alembic upgrade head
uv run --no-sync python -m scripts.benchmark_assets --seed 1000000 --run population
uv run --no-sync python -m scripts.benchmark_assets --samples 100 --concurrency 5 --run baseline-warm
uv run --no-sync python -m scripts.benchmark_assets --samples 100 --concurrency 1 --run baseline-single
uv run --no-sync python -m scripts.benchmark_assets --samples 30 --concurrency 1 \
  --warmups 0 --condition pool-cold --run baseline-pool-cold
```

Use a new run name every time. Optional `--postgres-pid` samples the owned native
PostgreSQL process group; it verifies the command's fixture data directory before
reading process metrics. Raw SQL, bound synthetic parameters, request samples,
query plans and configuration stay in root `test-results/f05-assets/`.
The deterministic population includes 40 Sources, ten domains, repeated column
names, databases/schemas/tables/files, variable-width metadata, containment and
lineage edges, all lifecycle states, and excluded scan-ineligible retained Assets.
Exact distributions are recorded rather than assuming every retained row is visible.

No existing Asset endpoint latency SLA was found. Before optimization, the
benchmark records these **provisional** targets for this isolated HTTP boundary:

| Workload | Target |
| --- | --- |
| Ordinary/empty/selective pages | p95 at most 1,000 ms |
| Deep offsets and broad substring pages | p95 at most 3,000 ms |
| Primary concurrency | five requests, existing five connections/zero overflow |
| Application peak RSS, excluding model providers | at most 1 GiB |
| Every application statement | existing 5,000 ms, with no errors/timeouts |

Warm runs use three unmeasured warmups. `pool-cold` recreates application connections
without flushing PostgreSQL or OS caches; this is **not disk-cold**. Genuine
PostgreSQL shared-buffer-cold probes require restarting only the disposable
instance between trials. Never flush OS caches in a shared environment.
After each owned-instance restart, probe one workload without reading the Asset
population first, using the original seed receipt:

```bash
uv run --no-sync python -m scripts.benchmark_assets --samples 1 --concurrency 1 \
  --warmups 0 --condition buffers-cold --workloads deep \
  --population-record ../test-results/f05-assets/population/configuration.json \
  --run buffers-cold-deep-1
```

Repeat with fresh run names and a restart between samples. These probes are
shared-buffer-cold, **not disk-cold**; the operating-system cache is uncontrolled.
The default workload set includes difficult two-character present/absent patterns
(`short-substring` and `short-empty`); keep failures in the report. Unknown
`--workloads` names fail rather than silently dropping a requested case.

Nearest-rank p50/p95 include failed requests and carry sample counts/duration.
Runs below 100 samples are diagnostic comparisons, not capacity qualification.
Pool acquisition includes queue waiting, connection establishment and pre-ping;
warm acquisitions on existing connections bound queue-wait cost.
PostgreSQL summed RSS includes shared mappings and is not unique physical RAM.
Keep failed receipts and difficult workloads. Changes to pagination or exact
total-count contracts require separate product decisions.

The measured million-Asset configuration meets these targets for the original
twelve workloads, but two-character searches (`id` and `zx`) still reach the
statement timeout at concurrency five. The full fourteen-workload qualification
therefore fails; do not omit those cases or describe the result as universal
million-Asset capacity. All fourteen pass on the 5,000-Asset comparison fixture.

Asset inventory pages first select narrow identities in the existing name/ID
order, then hydrate only the requested page. Substring filters retain the four
independently escaped, case/accent-folded fields; indexed branches use SQL `UNION`
to avoid duplicate counts. One- and two-character searches retain a single OR
predicate because four separate branches cannot prune ordinary short trigram
patterns. This is query selection, not a minimum search-length restriction.
Only these substring reads temporarily use at least
16 MiB `work_mem` per executor node to avoid measured lossy bitmap rechecks.
Larger operator settings are preserved. A connection savepoint restores the
setting after success or failure without flushing pending ORM work; the statement
timeout remains five seconds. This is not a 16 MiB whole-request memory cap:
parallel workers/nodes multiply PostgreSQL memory, separately from application RSS.

The relationship/index baseline phase includes one four-expression trigram GIN
and one small `(scan_eligible, source_system_id)` B-tree. Both mirror the owning
Asset model. The existing migration runner is deliberately transactional, so
these are **regular, writer-blocking builds**. Drain scan/import/API writers
before the explicit operator migration and activate only after preflight passes.
At one million synthetic Assets the initial GIN build took about 147 seconds and
used approximately 810 MiB; measure your retained metadata and maintenance window.
Do not assume the runtime five-second budget is a migration construction deadline.
Failure rolls back DDL and revision together. The fresh-install baseline cannot
be downgraded beneath retained business data. An online/concurrent migration capability would
require separate release-runner design; do not bypass its transaction protection.

### Eligible Asset page ordering

`GET /api/assets` applies visibility, eligibility and all filters before selecting
an ordered page of IDs. It counts the same predicate exactly, then hydrates only
that page. Ordering remains the database column's existing `name` collation,
with `id` as the deterministic tie breaker. Missing/historical Assets remain
included unless a lifecycle filter excludes them. Scoped-agent membership is
part of both the page and count predicates; enrichment must never become a
post-pagination authorization filter.

The relationship/index baseline phase includes the partial B-tree
`asset (name, id) WHERE scan_eligible IS TRUE`. A name-only index cannot bound
first-page work when tens of thousands of Columns have the same name: it must
visit the entire equal-name group before sorting by ID. The combined index
supplies both ordering keys without changing case/accent or provider-identity
semantics. Listing hydration suppresses the default eager Domain relationship:
`AssetRead` returns stored Domain IDs and does not serialize a Domain object.
Details and other Domain consumers retain their existing loading behavior.
Exact counts and filtered/search plans remain separate work; a small page size
does not bound the cost of an exact count or arbitrary later offset.

The index costs about 66.5 MiB for the inspected 1.79-million-Asset retained
population, and adds normal B-tree maintenance/WAL costs, including non-HOT
observation updates. Build size is not a storage ceiling: allow normal MVCC and
index-maintenance headroom after observations. Do not assume it is write-free. Deployment uses regular,
transactional DDL: first establish an idle scan/import/API writer queue, retain
the configured statement/lock budgets, and allow the migration to fail and roll
back rather than raising operational timeouts. Catalogue readers can continue.

The former scanner-only and feature branches are now one five-revision
[fresh-install baseline](../server/migrations/README.md). Install an empty
catalogue with `uv run alembic upgrade head`; API and workers must use that
matching artifact. Retired branch-specific upgrade/downgrade commands are no
longer supported. A retained installation needs its own transition and rollback
plan; never reset or stamp it into the new history.

Validate this contract with real PostgreSQL listing and migration tests in a
separate disposable test database, never the running application database:

```bash
cd server
DB_NAME=marketplace_perf03_test uv run pytest tests/assets/test_listing_order_postgresql.py tests/migrations/test_asset_listing_order.py
```

## Pull request and release CI

[Marketplace CI](../.github/workflows/ci.yml) runs on pull requests targeting
`main` and on pushes to `main`. Every pull request runs the application checks,
including documentation-only changes:

- **Backend:** Python 3.12, locked uv development dependencies, Ruff lint and
  formatting, and Pyright with a 4 GiB Node heap. CI runs all of `server/tests`
  across independent jobs. Long demo and seed groups run separately from the
  application suite. Each job runs pytest sequentially against its own
  PostgreSQL 16 `marketplace_test` service.
- **Client:** Node 24, locked npm dependencies, ESLint, Stylelint, Prettier,
  TypeScript checking, Vitest and the production build. CI gives the Vue
  type-check step a 4 GiB Node heap.

The **Required application checks** job succeeds only when the client and
all backend groups succeed. In the public repository, require pull requests into `main` and
require this status check from GitHub Actions. Allow one workflow run to
register the check before selecting it in the repository's branch rules.
[Configuring required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging)

For release validation, open **Actions → Marketplace CI → Run workflow** and
select the branch or tag pointing to the release commit. Manual dispatch
requires the workflow on the default branch and also runs the [PostgreSQL
concurrency workflow](../.github/workflows/postgresql-concurrency.yml), which
can be dispatched independently. The four concurrency suites run sequentially
against distinct, initially empty databases on a separate PostgreSQL 16 service.
Before announcement, verify that **Required application checks** and **Backend
release receipt** both passed on the exact candidate commit. The latter requires
the backend suite and a valid concurrency receipt. Record [Linux Docker
acceptance](docker-deployment.md#acceptance-and-evidence) and any applicable
browser and provider qualification separately.

### Required concurrency selection

Manual runs always execute all concurrency checks. Automatic application CI
uses the disposable database for routine PostgreSQL integration tests. The
standalone concurrency suites remain opt-in for release validation.

The retained [selector](../server/scripts/ci_concurrency_policy.py), unused by
manual CI, protects Product publication, Data Use Contract owner/revision
workflows and Data Quality projection writes when invoked with revisions. It
inspects imports in **both exact base and head revisions**, covering owning-domain
modules, their transitive collaborators, package initializers and callers of
canonical publication/Contract/Quality workflow interfaces (including caller dependencies). This
module-level selection is deliberately conservative; similar-looking business
logic is not moved or shared. Removed/renamed dependencies remain covered by the
base snapshot. Opaque dynamic imports within protected dependencies require
concurrency for Python changes instead of pretending the graph is complete.
Private file-local availability probes with verified literal arguments resolve
external driver packages without treating them as arbitrary application imports;
exported, rebound or unresolved loader helpers remain conservative.
The four protected test modules and their helpers are included.
Publication/Contract/Quality CLI callers and their helpers are included too.
Application composition/global fixture setup are explicit guarded boundaries, not reasons
to expand every unrelated route; common infrastructure callers likewise do not
become protected solely by using a shared authentication helper.
Model/DTO consumers alone are not treated as workflow callers. The explicit
workflow-interface roots are recorded alongside the selector and reviewed with
the current concurrency cases; new protected entry points must use those owning
interfaces or update that policy deliberately.

Core/authentication/authorization infrastructure, migrations, dependency
configuration, shared test setup and the gate scripts/workflows also require
execution under the revision-based selector. Frontend, documentation and
unrelated Python changes outside the protected graph do not require concurrency
under that selector; manual CI does not use this exemption.
An absent concurrency decision fails the receipt.

Required execution calls the existing isolated workflow, not a second runner or
parallel reset matrix. Its output is published only after all four migration
summaries and actual JUnit testcase identities/outcomes are verified. Failed,
cancelled, skipped or absent required execution cannot yield `REQUIRED_PASS`.
The retained receipt verifier also supports a distinct `NOT_REQUIRED` decision
for revision-based selection, never a claim that skipped concurrency passed;
manual CI always requires execution.

The concurrency contract is defined in
[`scripts/ci_concurrency.py`](../server/scripts/ci_concurrency.py):

| Suite            | Dedicated database                            | Required opt-in                       | Expected collected / passed / skipped |
| ---------------- | --------------------------------------------- | ------------------------------------- | ------------------------------------- |
| Publication      | `marketplace_ci_publication_concurrency_test` | Database-name guard                   | 4 / 4 / 0                             |
| DUC owners       | `marketplace_ci_duc_owner_concurrency_test`   | `RUN_DUC_OWNER_CONCURRENCY_TEST=1`    | 3 / 3 / 0                             |
| DUC revision API | `marketplace_ci_duc_api_concurrency_test`     | `RUN_DUC_API_CONCURRENCY_TEST=1`      | 2 / 2 / 0                             |
| Data Quality     | `marketplace_ci_quality_concurrency_test`     | `RUN_DATA_QUALITY_CONCURRENCY_TEST=1` | 5 / 5 / 0                             |

Every gate requires zero failures/errors and checks the exact testcase identities,
not only the total or pytest exit code. Missing/malformed reports, collection changes,
skips, xfails and strict xpasses fail the gate. Review legitimate additions together
with the contract and workflow labels; do not lower counts to bypass a failed check.
The races use the application's PostgreSQL `READ COMMITTED` isolation and retain
stale ORM observations across independent commits. They do not qualify PostgreSQL
`REPEATABLE READ`, where concurrent updates can require whole-transaction retry.
Legacy `_mysql.py` filenames remain compatibility selectors, not database requirements.
Later suites are attempted even if an earlier suite fails, provided service preparation
succeeded and the job has not been cancelled. No step uses `continue-on-error`.

The runner verifies `CI=true`, `ENV=test`, `PYTHON_DOTENV_DISABLED=1`, a loopback host,
the exact schema and opt-in. It refuses existing tables/views instead of resetting a
schema or deleting retained race evidence. Each invocation migrates its own fresh schema
and runs only its named suite. Migration and pytest command budgets are 180s and 120s;
those limits leave room for later suites and artifact upload within the job budget.

For local reproduction, provision **PostgreSQL 16+** and have its administrator
create the four dedicated `_test` databases named below, owned by the test role,
with ICU and `unaccent` available. Set the protected database credentials,
test-only encryption key, loopback endpoint, `CI=true`, `ENV=test` and
`PYTHON_DOTENV_DISABLED=1`. From `server/`, use the same runner, for example:

```bash
DB_NAME=marketplace_ci_publication_concurrency_test \
  uv run --no-sync python -m scripts.ci_concurrency --suite publication
DB_NAME=marketplace_ci_duc_owner_concurrency_test RUN_DUC_OWNER_CONCURRENCY_TEST=1 \
  uv run --no-sync python -m scripts.ci_concurrency --suite duc-owner
DB_NAME=marketplace_ci_duc_api_concurrency_test RUN_DUC_API_CONCURRENCY_TEST=1 \
  uv run --no-sync python -m scripts.ci_concurrency --suite duc-revision
DB_NAME=marketplace_ci_quality_concurrency_test RUN_DATA_QUALITY_CONCURRENCY_TEST=1 \
  uv run --no-sync python -m scripts.ci_concurrency --suite data-quality
uv run --no-sync python -m scripts.ci_concurrency --verify-all
```

Do not point these commands at an application database. Repeating a gate against its
populated schema is deliberately rejected; use a new disposable instance. The fixtures
retain committed immutable history within each schema, and no resetting fixture runs
concurrently against a shared schema.

JUnit, command logs and expected/actual JSON summaries are uploaded from
`server/test-results/concurrency/` even when a suite fails, with fourteen-day retention.
The workflow uses no repository secrets, production credentials, corporate registry,
paid OpenAI/Entra/Qdrant service or model downloads. Optional real-service/model checks
remain opt-in in the broad job; these skips do not exempt any concurrency gate case.
No deployment or Docker image build is performed. Actual GitHub runner duration and
artifact delivery still require a hosted workflow run; local validation is not that run.

Require **Required application checks** on pull requests into `main`. Review
changes to the workflow and concurrency policy when they affect that check.
**Required concurrency receipt** runs on manual dispatch and is evaluated by
**Backend release receipt** for the release candidate.
[Launch verification](community-launch.md)

### Optional service and model validation

The normal [backend validation](#backend-validation) command still uses a separately
migrated `_test` database and sequential pytest. CI disables local dotenv files, model
load/download and live-provider smoke flags. See [server/README.md](../server/README.md)
for Qdrant/model provisioning and explicit real-service opt-ins. These checks are separate
from the mandatory concurrency contract. Never enable destructive migration suites on an
application database; their fixtures require their documented dedicated names/flags.

### Isolated migration round trips

Migration tests create uniquely named empty schemas inside the configured
PostgreSQL `_test` database. Alembic runs through a connection with the matching
`search_path`; the application engine preserves URL options and `PGOPTIONS`
while enforcing UTC and timeout budgets. Seed bootstrap discovery selects that
same application schema. Fixtures clean up only their own schemas, preserving
other modules' immutable evidence. Keep these tests sequential and never grant
the test role access to production data.

### Exact Asset counts and shared search membership

Asset inventory totals remain exact PostgreSQL snapshot counts, including the same
eligibility, filter and scoped-agent predicates used for page membership. Human
catalog visibility remains global. The non-search count uses non-null
`Asset.created_at` rather than an optimistic index-only count: unchanged scans can
clear visibility-map bits while updating observation clocks. This chooses a heap
aggregate on the measured local schema, trading some warm-cache speed for more
predictable recently-updated behavior. It is not a cached or estimated total and
must be remeasured if indexes or physical layout change.

Search materializes eligible matching IDs and names once and shares them between
its exact count and ordered page. Matching/escaping/collation are unchanged; the
selected page is hydrated in the same statement/snapshot. Empty and out-of-range
pages retain their exact total. Only page hydration is bounded by the page size;
substring matching and exact totals can still inspect the full eligible inventory.
The existing request-local search memory budget remains in effect. No new durable
search index, counter, permission cache or scanner write is introduced.

The Asset browser's Data Quality projection states eligibility on its outer page
query and orders non-null names directly, preserving name/ID ties and nullable
sorting for other columns. A successfully calculated exact zero total skips only
the empty page query; its unfiltered summary is preserved. Stored Domain IDs do
not require a second automatic Domain hydration when the projection already joins
Domain explicitly. Regression tests cover these contracts in
`tests/assets/test_count_search_postgresql.py` and
`tests/data_quality/test_overview_order_postgresql.py`.

The Source System browser computes descendant counts and hierarchy from the
requested page or selected container. Forward and reverse recursive traversal
retain original parent/child orientation and use distinct reachability to
terminate cycles and avoid counting duplicate manual paths. Eligibility and
source membership apply to both endpoints at every step. This uses the existing
relationship source/target indexes, avoiding a whole-source transitive closure
for a page of leaf Columns. Large requested subtrees still require exact work;
page size alone does not bound reachable descendants. See
`tests/source_systems/test_source_browser_paths_postgresql.py` for independent
graph and former-query equivalence checks. No new index or migration is needed.

Source header totals aggregate eligible, authorized Assets by numeric type ID before
joining the small result to public type codes. All custom types still contribute
to the overall total, even when the technical breakdown has no corresponding
field. Historical/missing membership and scoped-agent predicates are unchanged.
`tests/source_systems/test_source_type_counts_postgresql.py` compares the former
code-grouping results and checks live membership removal. This avoids repeated
text-code comparison per Asset without a cached total or additional index.

The consolidated baseline creates final Filter Group tables, memberships,
policies, provenance columns and partial uniqueness indexes directly. It does
not execute the historical development-group reset, recreate obsolete grants,
or backfill existing catalogue data. The migration suite checks all five phases,
complete empty-schema reversal, retained-data refusal and exact schema round
trip in fixture-owned PostgreSQL schemas.
