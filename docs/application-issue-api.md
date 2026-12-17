# Application Issue APIs

External applications can read and report Issues, add evidence and update progress in their exact accountable Data Domain. Existing registrations and permission presets receive no new grants automatically. Select these grants in Settings → External apps; newly introduced permissions start disabled.

| Permission | Operations | Prerequisite |
| --- | --- | --- |
| `issue_read` | List/search Issues, read detail, list/search evidence and download retained evidence attachments | None |
| `issue_create` | Create an Issue | `issue_read` |
| `issue_evidence_write` | Append evidence | `issue_read` |
| `issue_workflow_write` | Edit narrative/planning fields and perform progress commands | `issue_read` |

These are independent application grants. They do not inherit the registration administrator's roles or require unrelated catalogue read grants. Issue read access includes compact linked subject identities under the visibility rules below. The previous unavailable `issue_write` placeholder conferred no access and is replaced by the three explicit write grants.

## Discovery and scope

`GET /application/issues` accepts `search`, `status`, `category`, `severity`, `priority`, `offset` and `limit`. Search matches title or description using a literal, case- and accent-insensitive substring. Results use ascending Issue ID order. `limit` defaults to 50 and is bounded to 1–100; `offset` must be non-negative. Responses contain `domain_id`, `total`, `offset`, `limit` and `items`.

`GET /application/issues/{issue_id}` returns the governed Issue detail and current `version`. The human UI's `allowed_actions` is empty for applications; application permissions and available endpoints are described by OpenAPI instead.

An Issue must belong to the application's exact Data Domain. Every primary, affected and root-cause subject must also be readable: retained scan-eligible Assets in their effective domain, published Products, public ordinary Glossaries and current published unarchived Terms with public reference sources. Data Domains, Source Systems, Application Domains, Use Cases and Data Use Contracts are restricted to the same domain context; a Source System linked through a readable Asset can supply its compact identity even when that Asset overrides the Source's default domain. No connection configuration is exposed. An Issue with any hidden linked subject is excluded before totals and pagination. Hidden and missing Issues both return 404. Related/duplicate Issue IDs are omitted when that target is hidden.

## Intake and retries

`POST /application/issues` requires a UUID `Idempotency-Key` header and returns 201. Send the existing Issue intake fields—title, description, optional severity/priority, expected state, business impact, category, acceptance criteria, target date, suggested assignee, evidence URL and subjects. Do not send `data_domain_id`: the credential determines it. A suggested assignee remains a suggestion and must belong to the current responsibility roster; it does not assign ownership. Primary Product/Asset routing and generated Source/Application Domain context reuse the human intake rules.

```bash
curl "$BASE_URL/application/issues" \
  -H "Authorization: Bearer $APPLICATION_TOKEN" \
  -H "Idempotency-Key: $IDEMPOTENCY_KEY" \
  -H "Content-Type: application/json" \
  --data '{"title":"Incorrect balance","description":"The retained totals differ from the expected account balance."}'
```

Reuse the key and identical input after an uncertain response. A different payload with the same application/key returns 409. Retries recheck current credentials, visibility and contribution availability. Keys are scoped to the application, including across its credentials. The original reporter is not impersonated: the Issue's human `reporter` is null, while immutable creation events, revisions and audit records retain the application's ID and name.

## Evidence

`GET /application/issues/{issue_id}/evidence` supports the same bounded paging and literal `search` on the explanation. `POST` to that path accepts the existing evidence contract with `expected_version`, `evidence_type`, `explanation` and optional action ID, external HTTP(S) URL, published Business Term revision ID or quality result ID. Verification evidence must have a durable source; a quality result used for verification must pass. Referenced Terms and checked Assets must already be Issue subjects. Private/unpublished revisions and foreign quality results are hidden before evidence totals and cannot be submitted.

`GET /application/issues/{issue_id}/evidence/{evidence_id}/attachment` downloads existing retained files through the same private storage and content checks as human downloads. No storage key is returned. Application file upload is not provided in this phase; applications can append narrative, URL, published revision and scoped quality-result evidence. A null human `submitted_by` identifies machine-submitted evidence; the evidence timeline event and immutable revision record the application actor.

## Progress and human decisions

All updates require the current Issue `expected_version`; stale versions return 409. Read the Issue again after any evidence or progress write, because child changes also advance its version.

| Endpoint | Allowed change |
| --- | --- |
| `PATCH /application/issues/{issue_id}` | Title, description, expected state, business impact, root cause, acceptance criteria, resolution summary, target date and suggested assignee |
| `PATCH /application/issues/{issue_id}/planning` | Severity, priority and target date |
| `POST /application/issues/{issue_id}/start-triage` | NEW → TRIAGE; only `expected_version` is required |
| `POST /application/issues/{issue_id}/start` | PLANNED → IN_PROGRESS |
| `POST /application/issues/{issue_id}/block` | Record a blocking reason |
| `POST /application/issues/{issue_id}/unblock` | Clear the block with a reason |
| `POST /application/issues/{issue_id}/submit-for-verification` | IN_PROGRESS → VERIFICATION after a resolution summary and completed/cancelled action outcomes |

Progress commands other than start-triage require a reason. Closed Issues reject edits/evidence. Existing transition rules still apply. Applications cannot set status directly, assign owners, approve plans, approve verification, close/reopen Issues, mark duplicates or accept risk. Those decisions remain in the human workflow. Adding `VERIFICATION` evidence and submitting for verification do not approve verification.

After an Application starts triage, a responsible User can plan the Issue through
`POST /data-issues/{issue_id}/plan`. The human
`POST /data-issues/{issue_id}/complete-triage` operation starts from a NEW Issue,
so use it when the User is handling triage from the beginning.

All writes respect contribution pauses and recheck live application/credential grants through commit. Reads remain available while contributions are paused. Invalid/inactive credentials return 401; missing grants and contribution pauses return 403; missing/hidden context returns 404; stale versions, conflicting retries and invalid states return 409; invalid input returns 422. Responses use `Cache-Control: no-store`.

The full Swagger reference at `/docs`, the Developer portal's Issues group and exported application OpenAPI derive supported callers, required permissions, domain conditions and human decisions from backend metadata. The portal includes example request bodies for every Issue write.
