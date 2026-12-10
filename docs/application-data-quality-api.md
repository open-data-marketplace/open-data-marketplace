# External application Data Quality API

## Publishing application-owned Checks and Results

Here a **quality rule** means a Data Quality Check attached to an existing
physical Asset, not a governed Business Rule. Its Marketplace `id` identifies
the target for Results; it differs from the producer's `external_check_id`.

Administrators independently opt applications into four additional permissions:

| Permission                    | Operation                                                  |
| ----------------------------- | ---------------------------------------------------------- |
| `data_quality_check_read`     | List/read Checks in the application's Data Domain          |
| `data_quality_check_create`   | Create the application's own Checks                        |
| `data_quality_result_read`    | Read Check result history in the application's Data Domain |
| `data_quality_result_publish` | Publish Results for the application's own Checks           |

Select these in Settings → External apps under API permissions. Result publication
appears in the **Publish** column; Check creation remains under **Write**.
The permission code `data_quality_result_publish` and existing grants are unchanged;
legacy `scan_permissions` configuration remains supported. Operations use the
application bearer token. Existing registrations gain no permissions
automatically. Reads include Soda and other applications' domain-owned Checks;
publishing cannot impersonate them. Check reads do not embed Results, so
Check-read permission does not imply Result-read permission.

### Discover Checks and Results

- `GET /application/data-quality/checks?offset=0&limit=50`
- `GET /application/data-quality/checks/{check_id}`
- `GET /application/data-quality/checks/{check_id}/results?offset=0&limit=50`

Check listing optionally accepts `asset_id` and `search`. Ownership is applied
before totals and pagination; pages are bounded to 100 items. Results include
current and archived observations, newest first. Foreign and missing Check IDs
return the same 404 response. `can_publish_results` indicates whether this token
may publish against a Check; every write still revalidates authorization.

### Register a Check

`POST /application/data-quality/checks`

```json
{
  "asset_id": 123,
  "external_check_id": "account-id-required",
  "name": "Account identifier is required",
  "definition": "Every account must have an identifier",
  "check_type": "completeness",
  "severity": "high",
  "weight": "1.00",
  "freshness_interval_hours": 24
}
```

The Asset must be active or deprecated and currently belong to the application's
Data Domain. No Assets or governed Business Rules are created. The server sets
provider `external_application` and instance
`external-application:{application_id}`. Body-supplied provider, instance,
application and domain authority is rejected.

The response contains the Marketplace Check `id`. New registrations return 201;
identical retries of the same application/Asset/external Check identity return
200 with that same ID. Changed definitions return 409 `QUALITY_CHECK_CONFLICT`,
never an implicit update. The existing Check identity constraint does not allow
case/accent variants as separate registrations; reuse the exact external Check
ID. Token rotation does not change application ownership.

### Publish an immutable Result

`POST /application/data-quality/checks/{check_id}/results`

```json
{
  "external_result_id": "pipeline-run-2026-11-21-account-id",
  "outcome": "pass",
  "executed_at": "2026-11-21T14:00:00Z",
  "measured_value": "100.00",
  "measured_unit": "percent",
  "threshold_json": { "minimum": 100 },
  "message": "All accounts have identifiers"
}
```

`external_result_id`, `outcome` and timezone-aware `executed_at` are required.
Outcomes are `pass`, `warn`, `fail` and `error`. Optional fields include structured
`measured_value_json`, `threshold_json`, `message`, `data_timestamp` and
`measured_unit`. The Check ID comes from the URL. Applications cannot supply
execution IDs, ingestion runs, mapping snapshots or provider metadata.

Only active Checks owned by this application on active/deprecated Assets in its
current Data Domain accept publication. Registration, token, permission, Check
and Asset ownership are revalidated under locks; Source defaults affecting
Asset ownership are also serialized.

New observations return 201 with the Result and a server-created observation
execution. Identical retries of the same external Result ID for the same Check
return 200 with the original Result. Different evidence returns 409
`QUALITY_RESULT_CONFLICT`. UTC-equivalent timestamps and equivalent numeric
scales count as the same submission; Result IDs are case-sensitive.

The shared ingestion pipeline maintains current/archived Results, recalculates
Asset assessments and retains existing quality issue-intake behavior. Older
observations remain in history without replacing newer current Results. A push
does not contact Soda or start a Source System scan.

## Collecting Soda evidence

External Applications can collect the latest Soda checks and evaluations for one
existing Unity Catalog by name. This uses the existing quality scan queue and
operational metrics, not a new ingestion registry. It does not execute Soda checks,
scan physical metadata, create Assets, change mappings or create governance rules.

## Permissions and scope

An administrator independently opts into these registration-level permissions in
**Settings → External apps → Data quality permissions**:

| Permission                   | Operation                                     |
| ---------------------------- | --------------------------------------------- |
| `data_quality_mapping_read`  | Read the application's catalog mappings       |
| `data_quality_scan_submit`   | Queue one mapped catalog's quality collection |
| `data_quality_scan_job_read` | Poll this application's own quality jobs      |

These permissions are disabled by default and are independent of publication and
the existing catalog metadata-scan permissions. Application tokens inherit the
registration's current grants. Only an explicit application bearer token is
accepted; neither a browser cookie nor an External Agent can substitute.

The token's registered Data Domain is authoritative. Reads list only retained
Marketplace Catalog Assets in that domain, under configured active Soda/Unity
Catalog connections. Unknown or unmapped Soda datasources without a verified
domain are omitted rather than exposed globally. An owned Marketplace catalog
without one eligible Soda mapping is listed as excluded, with no datasource UUID.
Physical Asset names, exact Qualified Names, ownership and scan eligibility remain
authoritative; no display-name or cross-source fallback is used.

## Read mappings

`GET /application/data-quality/mappings?offset=0&limit=50`

Limit is 1–100. Domain filtering precedes totals and pagination. The response
contains `domain_id`, `items`, `total`, `offset` and `limit`. Each item supplies:

- `catalog_name`: the exact Unity Catalog name, derived from its Qualified Name.
- `catalog_asset_id`, Soda `source_system_id`, and `target_source_system_id`.
- `datasource_id` and cached `datasource_name`, or null when excluded.
- `status`: `included` or `excluded`.
- `label`: **Included in scans** or **Excluded from scans**.

For example, owned `bank` can be Included in scans while owned
`excluded_demo` is Excluded from scans. The endpoint is local and makes no Soda calls.

## Queue one catalog

`POST /application/data-quality/scan-jobs`

Send the application bearer token and this JSON body:

```json
{ "catalog_name": "bank_frtdl_dev" }
```

Extra authority, application IDs, domain IDs and datasource UUIDs are forbidden.
Names are exact and case-sensitive. Missing or foreign catalogs return the same
404 `QUALITY_SCOPE_UNAVAILABLE`; an owned catalog without exactly one eligible
mapping, including ambiguous catalog names across configured sources, returns
409 `QUALITY_MAPPING_UNAVAILABLE`. Invalid input returns 422 and missing grants
return 403. Another active run on the Soda Source System does not reject the
request: the accepted quality job waits in the shared Source scan queue.
Equivalent, never-started jobs may share an execution only for the same
application, credential, original domain, catalog and authorization revision.
Each logical submission remains recorded separately.

202 returns a restricted job with numeric `id`, `status_url`, the resolved catalog,
target Source System and single datasource UUID, timestamps and shared quality
metrics. `Location` provides the polling path and `Retry-After: 5` recommends five
seconds between reads. Submission does not certify that collection has completed.
There is no request-level retry receipt: retrying while a run is active conflicts;
a later POST starts a new collection. Persisted result-level identities still
prevent replay from duplicating accepted evaluations.

## Poll owned work

`GET /application/data-quality/scan-jobs/{id}`

Only the submitting registration, in its original current domain with the current
read grant, can poll. Valid replacement tokens of that registration can read
completed work. Responses expose lifecycle status, committed quality `metrics`
and sanitized `QUALITY_SCAN_FAILED` or `SCAN_CANCELLED` codes, never raw
configuration, diagnostics, provider payloads or worker leases.

Missing/foreign jobs and mappings that are no longer available return uniform 404. These application endpoints reuse authenticated per-application budgets,
no-store responses and existing request throttling.

## Collection guarantees

The queued run pins the application's ID, submitting credential, original domain,
catalog Asset, datasource UUID and a private configuration/ownership fingerprint
in the shared run scope. Current credentials, grants, mapping and catalog ownership
are rechecked before reading Soda, at each batch boundary and before terminal
success, including scans with no observations. Expiring, rotating or revoking the
submitting credential prevents later commits; already valid committed batches
remain. A changed connection/mapping requires a new request.

Datasource identity is resolved through Soda, datasets are filtered by its
authoritative `datasourceName`, and checks by `datasourceId`, using the documented
[dataset](https://docs.soda.io/apis/rest-api/datasets.md) and
[check](https://docs.soda.io/apis/rest-api/checks.md) query parameters.
Local exact-scope guards still reject unrelated or cross-dataset responses.
Only eligible Table/View/Column checks in the original application's Data Domain
can be retained. Both the subject and parent Table/View are rechecked before
writing; an Asset that changed domains is skipped, never imported for another
domain. Latest available evaluations and existing result-level idempotency,
assessment/scoring, contribution restrictions, leases and shared metrics remain
unchanged.

## Link Soda checks to Business Rules

Administrators can configure a Soda Source System connection with a check attribute
that contains a standard code. Add `business_rule_mapping` to the Soda
`connection_options_json` sent to `PATCH /source-systems/{system_id}/connection`,
alongside the connection's existing target Source System and datasource selections.

```json
{
  "attribute": "Standard",
  "standard_codes": {
    "DQ-01": ["customer-id-required", "customer-id-format"]
  }
}
```

For example, a Soda check with `"attributes": {"Standard": "DQ-01"}` supplies
evidence for the existing Business Rules with the listed `rule_key` values. The
attribute name and code match exactly. An explicit `null` clears the configuration.

An administrator-initiated scan adds missing links to new versions of the current
rules, retaining past snapshots. Repeated scans reuse links already present.
Unknown or retired rules and disallowed edits are counted in scan diagnostics.
Changing the mapping affects future scans. Existing links can be removed through
Business Rule editing. Application-authenticated scans continue to collect quality
evidence under their existing grants.

## Preview a Soda import

In the Soda Source System's **Data Sources** tab, administrators can choose
**Preview import** on a mapped catalog. The read-only endpoint is
`GET /source-systems/{system_id}/soda/datasources/{datasource_id}/import-preview`.
It fetches the selected datasource's current checks and evaluates their saved
catalog mapping. The response contains check names, Asset paths, evaluation
decisions and Business Rule link counts. It excludes raw provider payloads and
failed-row samples. The preview writes no checks, results, links or scan runs.
A later scan evaluates the latest provider data and current mappings again.

## Reconcile Soda checks

In **Data Sources**, an administrator can select **Reconcile checks** on a mapped
catalog to list active Marketplace checks missing from Soda. The comparison uses
the saved datasource UUID and catalog, and includes older checks when their most
recent retained evaluation verifies that mapping.

The preview endpoint is
`POST /source-systems/{system_id}/soda/datasources/{datasource_id}/reconciliation/preview`.
Send an empty object for a live inventory, or supply `snapshot_check_ids` for a
read-only comparison with a supplied inventory. In a snapshot comparison, absence
means **Missing from this snapshot** and carries no retirement confirmation.

To retire checks, confirm the live review in the UI or submit its `confirmation`
to `POST /source-systems/{system_id}/soda/datasources/{datasource_id}/reconciliation/retire`.
Marketplace fetches the complete inventory again and rejects the request if the
scope or candidate set changed, a Soda scan is active, or the inventory cannot be
verified. Retirement deprecates the checks in place, refreshes affected Asset
assessments, and preserves evaluations, Business Rule links and issue evidence.
