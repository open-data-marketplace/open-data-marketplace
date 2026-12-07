# End-to-End Test: Concurrent Source Scan Submissions from UI, Engineers and Scheduled Jobs

## 1. Objective and execution boundary

Execute an evidence-backed end-to-end test in which **multiple scan requests are
submitted at the same time through three independent channels**:

1. A person using the Marketplace UI.
2. An engineering integration using the authorized public API.
3. A genuinely due scheduled/triggered job.

Prove that accepted requests remain traceable, waiting work is visible, eligible
work progresses, cancellation preserves history, and final metadata stays correct.
A successful submission or a Completed notification alone is insufficient.

This is an **execution prompt**. Execute it only when explicitly asked to run it.
Writing, reviewing or linking this document does not authorize starting services,
creating fixtures, submitting scans or running tests.

Follow the organization of the [Data Steward Data Product lifecycle workflow](end-to-end-data-product-life-cycle-test-data-steward-v1.md):
preparation, numbered scenarios, explicit steps, acceptance checklists, expected
results, evidence and a final assessment. Use the
[engineering Data Product workflow](end-to-end-data-product-life-cycle-test-data-engineer-v1.md)
for the real engineering authentication and application-scoped API conventions.
These references supply workflow patterns, not instructions to execute their
publication, source-mutation or recovery campaigns.

### Implementation independence

Test the observable contract, not a particular queue design. Discover the actual
routes, authorization rules, supported scope, status vocabulary and execution
settings from repository instructions, OpenAPI and the running application.

Do not require a particular table name, message broker, worker claim algorithm,
lease layout, scheduling algorithm, FIFO implementation or number of processes.
Record the effective worker/capacity configuration and keep it unchanged. If a
request and an execution have different identifiers, preserve their relationship.
If documented compatible requests share execution, verify every request's outcome
and cancellation semantics rather than assuming one execution per request.

A queue implementation may change without invalidating this test. Assertions must
still establish durable acceptance, truthful status, authorization, eventual
outcomes, exact metadata and preservation of unrelated work.

## 2. Environment preparation and permissions

### Inspect before acting

Read applicable `AGENTS.md` files, `GLOSSARY.md`, relevant architecture decisions,
current scan/scheduling documentation, existing API/Playwright tests and fixture
utilities. Verify the actual local stack; PostgreSQL is the application database.
Do not copy the older reference prompts' historical MySQL assumptions.

Expected local addresses, subject to verification:

- Marketplace UI: `http://localhost:8080`.
- Unity Catalog REST: `http://localhost:8081/api/2.1/unity-catalog`.
- Unity Catalog UI: `http://localhost:3000`.
- Discover the backend URL and proxy configuration; do not assume an API prefix.

Record code/build identity, migration revision, source connection identities,
policy/scope digests, effective request quotas, capacity settings and available
disk/staging headroom. Define the minimum free-space reserve before execution.
Do not continue accepting work below that reserve.

### Safe setup and service operations

When this prompt is explicitly invoked, you may start/restart named local
Marketplace/Unity services and owned test workers when necessary. First establish
that no other stress test or scan would be disrupted. Preserve active unrelated
work; report a conflict instead of stopping it. Record every restart, reason,
settings and downtime. Never reset provider storage or an application database.

Use dedicated test-owned Sources and uniquely named catalogs/schemas. Prefer a
separate application test environment using the real local Unity provider. Create
only the bounded fixture needed for this protocol through supported tooling.
Inspect seed/simulation defaults before invoking them; do not launch a large seed,
five incremental batches or the earlier 10× stress campaign.

Protect existing Source inventories, historical scans, recoverable staging,
immutable releases, manual annotations, relationships, credentials and original
evidence. Do not reuse protected benchmark Sources for disruptive scenarios.
Do not broaden mappings or grants to make reconciliation pass.

Do not change production application code, statuses, counters, ownership,
checkpoints or expected results to force a PASS. Do not insert queue rows manually.
A migration or infrastructure blocker is not permission to reset data. Apply only
reviewed, necessary local migrations to the intended test environment after
checking unrelated ancestors. Never run resetting tests against live data.

### Participants and fixture manifest

Prepare a manifest containing:

| Participant / fixture | Purpose |
|---|---|
| UI operator | Real signed-in account permitted to submit scans for the test Sources |
| Engineering application A | Real supported API credentials, explicit scan permissions and authorized scope |
| Engineering application B / restricted actor | Prove request privacy and out-of-scope denial |
| Scheduler | Existing configured trigger/job mechanism; not a human request labelled scheduled |
| Source A | Bounded larger test-owned workload long enough to observe waiting work |
| Source B | Independent smaller test-owned workload for cross-Source admission |
| Unrelated reference | Protected data whose relevant state must remain unchanged |

Use existing valid Data Domains and assignments. Do not invent a privileged
"engineer" role. Where the supported engineering pathway uses an External
Application token, test that pathway with its own credentials, not an administrator
session relabelled as engineering. If several engineering authentication mechanisms
exist, declare which one is covered.

Prime any inventory required for the engineering scope-discovery API through an
ordinary authorized scan before the concurrency waves. Record priming separately.
At least one engineering scope should isolate a single table with Columns. If the
API supports only catalog/schema scope, use a dedicated one-table catalog/schema
and describe it honestly; do not claim exact-table selection support.

Read back provider IDs, exact case-sensitive names, types, descriptions,
properties, Columns, positions, nullability and parent relationships. Evaluate
eligibility independently of full provider totals. Snapshot existing Marketplace
IDs, metadata, attributes, relationships, effective assignments, lifecycle and
semantic/operational clocks. Preserve relevant release/compatibility references
where they exist; absence of published Products does not prove compatibility scale.

Choose fixture sizes before the measured waves. Do not fake provider responses,
slow production code or change quotas just to keep work running. If a smaller
fixture cannot expose overlap, enlarge only the owned fixture within the declared
capacity budget before restarting that affected scenario. Label adapter-only
fault coverage separately from live-provider results.

## 3. Test execution and measurement rules

### Use the actual channels

- Use Playwright for sign-in, UI submission, available overview/history/progress,
  cancellation, reload and revisit. Use accessible locators and state-based waits.
- Use independent authenticated API clients for engineering submissions and reads.
  Discover routes and request schemas; do not invent endpoints.
- Configure a real **1,440-minute** schedule using the supported administration
  workflow. Demonstrate one due occurrence now through the normal scheduler entry
  point or its documented isolated test clock/due-trigger hook. Do not wait a day,
  change machine/cluster clocks, forge a scheduled HTTP trigger or force run state.
- A simulated scheduler due instant must affect only the isolated test environment.
  Never advance a shared scheduler and unintentionally enqueue unrelated Sources.
  If no safe due-trigger mechanism exists, mark this channel BLOCKED and continue
  independent UI/API checks; do not substitute a manual scan.
- Reuse existing telemetry/report collection. Do not introduce a monitoring platform
  or per-Asset observation writes.

### Establish real simultaneous submissions

Before execution, declare a launch window, polling cadence, per-request deadline,
scenario deadline, outer deadline and total request budget. A suggested launch
window is **10 seconds**; it is a test coordination bound, not a service SLO.
Choose reasonable deadlines from the fixture and retained evidence, not after
observing a failure. Never mistake an observer timeout for worker failure.

Inspect any existing hourly/day admission limits and remaining allowance. Keep
positive waves within those limits without changing them. Test documented limit
rejections separately: a deliberate rate-limit response is not lost accepted work.
If the configured allowance cannot support the declared waves, report the capacity
blocker rather than raising the limit or inventing unimplemented rate controls.

Use a barrier or equivalent orchestration to release the UI click, engineering
HTTP request and scheduler due event concurrently. Use separate browser/API
contexts and scheduler execution context. Do not await one accepted response
before submitting the next channel and call that simultaneous.

Capture submission-start/response times and the actual UI network request, API
request and scheduler event. Distinguish:

1. Concurrent request submissions.
2. Several accepted requests waiting together.
3. Concurrent execution, where capacity and Source-safety rules permit it.

Sequential application for the same Source can be correct. Overlapping public run
statuses alone do not prove conflicting writes or unsafe execution.

### Validate independently

For significant actions corroborate:

1. UI presentation and behavior.
2. Public submission/status responses and authorization.
3. Durable request/outcome evidence through supported reads or bounded read-only
   diagnostics.
4. Exact provider-to-Marketplace reconciliation.

Use bounded/keyset assurance readers and resumable evidence where inventories are
large. Counts, aggregate hashes and successful status alone are not exact identity
or content proof. Never hold an observer transaction while waiting for a scan.

Capture sanitized console/network errors and failure traces. Validate trace
archives before calling them usable. Trace failure is separate from scan validity.
Never record bearer tokens, cookies, credentials or sensitive provider payloads.

## 4. Detailed test scenarios

### Scenario 1 — Sign in, authorize participants and establish the baseline

**Steps**

1. Verify service health, capacity, absence of competing work and the fixture manifest.
2. Sign in through Playwright; confirm the UI operator's actual capabilities.
3. Authenticate engineering applications using the supported credentials.
4. Discover each application's permitted Source/catalog scope and current revisions.
5. Configure/reopen the daily schedule and confirm persistence.
6. Complete required priming and save exact before-state evidence.
7. Confirm overview/history access without exposing another application's jobs.

**Acceptance criteria**

- [ ] Each participant uses genuine, appropriate authorization.
- [ ] Provider and eligible Marketplace inventories reconcile before measured waves.
- [ ] The 1,440-minute schedule is real and safely triggerable in the test environment.
- [ ] Existing unrelated jobs, fixtures, governance and releases are protected.

**Expected result:** Isolated, authorized, reproducible test ready to run.

**Evidence:** Sign-in/settings screenshots, sanitized scope responses, configuration
manifest, exact inventory and protected-state references.

### Scenario 2 — Simultaneous UI, engineer and scheduled requests for one busy Source

**Steps**

1. Start one ordinary bounded scan of Source A as the declared occupying request.
2. Verify real processing has begun; a queued status alone is insufficient.
3. Release wave A concurrently: UI scan of A, authorized engineering scan of A's
   selected scope, and the due scheduled job for A.
4. Capture actual dispatch/acceptance times and durable identifiers for all three.
5. Inspect available queue/history/progress while the occupying work remains active.
6. Revisit each accepted request through its public status route.

**Acceptance criteria**

- [ ] All three distinct valid requests receive durable acceptance or a documented,
      traceable compatible-coalescing outcome.
- [ ] Occupancy alone does not produce a Source-busy rejection for valid requests.
- [ ] Each request has a stable identity and visible waiting/running/outcome state.
- [ ] Trigger, requested scope and requester attribution are correct and distinct.
- [ ] Submission overlap is proven within the predeclared launch window.
- [ ] Source identity, mapping and reconciliation protections remain effective.

**Expected result:** Three-channel contention is handled without lost requests,
duplicate execution effects or misleading success.

**Evidence:** Timestamped launch timeline, UI screenshots, sanitized responses,
scheduler emission/acceptance evidence and request-to-execution links.

### Scenario 3 — Simultaneous requests for another Source while A has a backlog

**Steps**

1. While A still has accepted unfinished work, release wave B concurrently through
   the same three channels, this time targeting Source B.
2. Keep A's workload, capacity settings and provider quota unchanged.
3. Observe when B is accepted, becomes eligible and starts processing.
4. Inspect ordinary Asset browsing, Source history and status APIs during the load.
5. Track both Sources until every accepted request has a terminal outcome.

**Acceptance criteria**

- [ ] B's valid requests are accepted and remain independently traceable.
- [ ] Eligible smaller work makes progress under the documented admission rules;
      it is not indefinitely stranded behind A's backlog.
- [ ] Ordering/priority follows the actual published contract, not an assumed FIFO.
- [ ] Capacity and provider limits are respected without increasing worker count.
- [ ] No unexplained browser/API errors or unreported timeouts occur.
- [ ] A failure in one request does not silently complete or cancel unrelated work.

**Expected result:** Shared capacity handles cross-Source contention correctly.

**Evidence:** Admission/start timeline, phase observations, responsiveness probes,
terminal outcomes and resource samples. Report unexplained gaps; queue age is not
proof of pure lock waiting or a scheduler defect.

### Scenario 4 — Repeat the mixed-channel burst and verify retries/idempotency

**Steps**

1. With source metadata unchanged, release wave C: another UI request, an engineering
   request and a scheduled occurrence, targeting the declared A/B scopes.
2. Retry an engineering submission using the same supported idempotency identity
   and equivalent payload, including while its result is still pending.
3. Read the original outcome after completion and repeat the same retry.
4. Submit changed intent with the consumed identity and verify the documented conflict.
5. Verify a distinct valid identity is a distinct request, unless documented compatible
   coalescing applies with explicit linkage.
6. Double-click the UI submit action while its first submission is in flight. Test
   the separate deliberate "queue another" action if present.

**Acceptance criteria**

- [ ] The second burst is genuinely concurrent and every accepted request resolves.
- [ ] Retries do not duplicate request identities, Assets, effects or counters.
- [ ] Conflicting idempotency reuse fails clearly and cannot alter the original scope.
- [ ] Accidental duplicate UI submission is prevented according to the UI contract.
- [ ] Deliberate additional requests remain distinguishable from retries.
- [ ] Unchanged identities/content and semantic timestamps remain stable.

If the engineering API lacks idempotency, record the capability gap explicitly;
do not simulate lost acknowledgements by blindly creating duplicate jobs.

**Expected result:** Concurrent repeat submissions and retries preserve exact state.

**Evidence:** Keys represented by safe aliases/digests, request/outcome links,
response comparisons, UI network evidence and exact before/after reconciliation.

### Scenario 5 — Cancel waiting work without deleting history or stopping others

**Steps**

1. Create an additional owned request that is verifiably waiting, while another
   accepted request continues processing.
2. Use the supported UI cancellation/removal action, including confirmation if present.
3. Verify the cancelled request through the API and after browser reload.
4. Prove it never starts applying metadata after cancellation becomes effective.
5. Verify earlier running and unrelated accepted work continues normally.
6. Repeat the cancellation against the same terminal request; verify safe behavior.
7. Cancel the newest waiting request while an older one remains active, then reopen
   the Source page and available global overview.

**Acceptance criteria**

- [ ] Removal from pending work results in a retained Cancelled outcome, not deletion.
- [ ] Original scope, identity and appropriate cancellation attribution remain available.
- [ ] Cancellation cannot revoke another request's execution rights or effects.
- [ ] Older active work remains visible even when the newest request is cancelled.
- [ ] If compatible requests share execution, cancelling one follows the documented
      contract and does not silently cancel other requesters' required work.
- [ ] Only permitted users can cancel; cross-application/job access remains private.

**Expected result:** Waiting work can be withdrawn safely with retained history.

**Evidence:** Before/after UI, cancellation response, retained outcome, continuing
work timeline and exact unchanged metadata. If work starts first, record the race
honestly and exercise another declared waiting request; do not force its status.

### Scenario 6 — Reload, reconnect and inspect all outcomes

**Steps**

1. Close the progress dialog without cancelling its request.
2. Reload/revisit from a fresh browser context during waiting and execution.
3. Disconnect/reconnect the observer through supported browser controls.
4. Inspect successful, running, queued and cancelled requests through available
   overview/history filters, search, detail and pagination.
5. Check global management if implemented; otherwise use the supported per-Source
   views and explicitly report the absence of a consolidated view.
6. Inspect narrow/wide viewports, light/dark themes and keyboard interaction for
   submission, cancellation, confirmation and status controls.

**Acceptance criteria**

- [ ] Browser lifetime does not control background scan lifetime.
- [ ] Reconnection attaches to accepted work rather than submitting replacement scans.
- [ ] Terminal state is available without an observer and survives revisit.
- [ ] Displayed outcomes and request identities agree with durable evidence.
- [ ] Cancel controls are available only where the current contract permits them.
- [ ] Loading/empty/error states are truthful; transport failure is not an empty queue.

**Expected result:** Operators can understand and manage requests across sessions.

**Evidence:** UI/API comparisons, screenshots, keyboard checks and observer-error
records. A mockup is not evidence that a global tab exists or works.

### Scenario 7 — Authorization boundaries and changes while waiting

**Steps**

1. Try unauthenticated, expired/revoked and insufficient-permission submissions.
2. Try another application's jobs and unauthorized Source/catalog/domain scopes.
3. Queue an authorized request in an isolated fixture, then revoke the relevant
   authority through supported administration before it can start.
4. Observe rejection/terminal failure/cancellation according to the documented
   contract and verify that no unauthorized metadata was applied.
5. Where available, verify that an owner who loses administrator rights cannot
   execute an administrator-only scope override but retains ordinary configured
   scan rights granted independently by ownership.
6. Restore only the fixture permissions that were deliberately changed.

**Acceptance criteria**

- [ ] Denied requests cannot enqueue unauthorized work or disclose hidden jobs.
- [ ] Submission-time permission does not override required live authorization.
- [ ] Revocation is effective without corrupting other accepted requests.
- [ ] Public errors are deliberate, sanitized and distinguish acceptance from failure.

If permission changes are deliberately blocked during active work, prove that
contract instead of bypassing it. Classify execution-time revocation coverage as
unsupported/BLOCKED where it could not actually be exercised; do not claim a pass.

**Expected result:** Pending work cannot become a path around authorization.

**Evidence:** Actor/scope matrix, sanitized denials, permission changes, terminal
request records and exact absence of unauthorized imports.

### Scenario 8 — Bounded recovery and final exact reconciliation

**Steps**

1. In an isolated, explicitly owned worker environment, submit one declared recovery
   request and interrupt only its owned worker at an observable safe test point.
2. Follow the application's documented recovery convention: same request/attempt
   recovery, or explicit linked resubmission if that is the supported behavior.
3. Reattach observers; do not force completion or assume a process crash is cancellation.
4. Verify every accepted request from all waves, including cancelled, rejected,
   coalesced and recovered cases, has an explained outcome/link.
5. Reconcile complete eligible Source A/B identity sets and supported metadata,
   Attributes, containment, assignments, lifecycle and existing internal IDs.
6. Compare semantic timestamps independently from permitted observation/evaluation
   clocks. Verify source content did not change unexpectedly.
7. Check retained missing history, manual relationships/annotations, withheld or
   excluded objects, required readiness and relevant immutable release references.
8. Verify no owned work or resources remain indefinitely active; preserve evidence
   and recoverable work if a failure prevents safe cleanup.

**Acceptance criteria**

- [ ] Recovery follows the supported public contract without lost or duplicated effects.
- [ ] Incomplete/cancelled work never falsely marks unvisited Assets missing.
- [ ] Every expected eligible identity and supported field reconciles exactly.
- [ ] Unchanged Asset/relationship IDs, governance and semantic clocks are preserved.
- [ ] Required readiness/downstream outcomes are complete or explicitly failed/pending.
- [ ] Observation-only work creates no unexpected semantic audit growth; other
      expected evidence matches the documented scanner audit contract.
- [ ] Protected unrelated state and provider fixtures remain unchanged.

If worker ownership cannot be isolated, mark the disruption test BLOCKED and keep
all other evidence. Do not kill shared workers to obtain recovery coverage.

**Expected result:** Explained request outcomes and exact, preserved final metadata.

**Evidence:** Recovery timeline, IDs and interruption mechanism, exact field/set
diffs, readiness, audit/history checks and protected-state receipts.

## 5. Performance and cross-scenario acceptance

Record each request separately; never report suite duration as scan execution time.

| Request alias | Channel / actor | Source / scope | Submission start | Accepted | First execution | Terminal | Outcome | Submission latency | Waiting | Execution | Evidence |
|---|---|---|---|---|---|---|---|---:|---:|---:|---|
| | | | | | | | | | | | |

Measure where available:

- Submission latency, errors and actual launch-window overlap by channel/wave.
- Waiting/admission time, execution time and total time to terminal outcome.
- Discovery, staging, validation, comparison, application and finalization costs.
- Requests/bytes/retries, quota waiting/cooldown and provider HTTP time separately.
- SQL/commits/writes, transaction tails, sampled memory/connections and disk growth.
- UI/API responsiveness, status freshness, observer traffic and cancellations.
- Cross-Source progress and relevant capacity/ordering behavior.

Use existing automatic JSON/Markdown performance reports for benchmark/E2E runs.
Compare only compatible fixture/scope/scenario/build/configuration/observer cases;
label cross-build or different-scope timings observational. Do not compare an
engineer one-table scope directly with a whole-Source scan as a speedup.
Unavailable measurements are unavailable, not zero. Inclusive worker/SQL/HTTP
measurements overlap; never add them into an invented wall-time percentage chart.
No fixed speedup or production SLO follows from this functional concurrency test.

Success requires all three channels, proven concurrent submissions for both
same-Source and cross-Source contention, explained durable outcomes, safe waiting
cancellation, exact final state and complete required evidence. A required missing
channel/scenario is BLOCKED, not passed. Do not require every worker to stay busy
or assert fairness from coarse occupancy samples alone.

## 6. Evidence and findings

Create a unique project-root directory:

```text
test-results/source-scan-submissions/<run-id>/
  report.md
  performance.md
  findings.md
  results.json
  manifest.json
  submissions.jsonl
  timeline.jsonl
  screenshots/
  requests/
  jobs/
  reconciliation/
  preservation/
  telemetry/
  logs/
  traces/
```

Keep artifacts out of `docs/`, `client/` and `server/`. Preserve failed attempts;
do not overwrite them with successful reruns. Record request and execution IDs,
public scope, trigger identity, simulated versus real timing, declared budgets,
configuration/build, reconciliation references and any compatible-coalescing links.

Capture at least sign-in, schedule persistence, each simultaneous wave, waiting
work, active work, cancellation/confirmation, older work after newest cancellation,
reload/reconnect, all terminal outcomes, final inventory and any error. Reference
the actual applicable design without overwriting it. Redact secrets and private
payloads, and verify trace archives independently of exact-validity receipts.

Every finding includes ID, severity, scenario/request, actor/scope, expected versus
actual behavior, reproduction, relevant IDs, evidence, confidence and recommendation.
Separate confirmed defects from hypotheses, UX gaps, measurement limits and
unimplemented capabilities. Report P0 integrity/authorization loss, P1 lost work or
failed recovery, P2 admission/performance/status defects and P3 cosmetic issues.

## 7. Final report and completion instructions

Start `report.md` with a concise management assessment, followed by:

1. Actual environment, isolation, actors, fixture and execution settings.
2. Scenario matrix: PASS / FAIL / BLOCKED / SKIPPED, with reasons and evidence.
3. Per-wave submission timeline proving simultaneity and request/outcome accounting.
4. Scheduler proof: real trigger path, 1,440-minute configuration, how due execution
   was exercised, and any clock simulation limitations.
5. Engineering proof: actual credential class, authorized scope, idempotency and privacy.
6. UI management, cancellation, reload/reconnect and accessibility results.
7. Exact metadata, identity, assignment, clock, history and readiness reconciliation.
8. Per-request performance, fairness observations, resource/capacity and telemetry gaps.
9. Findings, remaining risks, cleanup and recovery/handoff instructions.
10. Exact commands executed, failures retained, reruns, skips and untested scope.

Give explicit final answers:

- Were UI, engineering and scheduled requests actually submitted concurrently?
- Were valid busy-Source requests accepted, and can every accepted request be accounted for?
- Did other eligible Sources progress under the declared capacity policy?
- Did cancelling waiting work retain history and leave other work intact?
- Did retries/recovery avoid duplicate effects and unauthorized application?
- Did all eligible metadata and protected reference state reconcile exactly?
- What were submission, waiting and execution times, and which costs are measured?
- Which capabilities/scenarios remain failed, blocked or untested?

Execute only the bounded declared protocol when invoked. Do not launch another
large stress campaign, tune production settings, reset fixtures, silently fix
application defects, commit or push. Continue independent safe checks after a
blocker, preserve unresolved work, and never alter expected results to conceal a
failure. Claim robustness only within the actual tested environment and scope.
