# Business Glossary Excel import/export

Excel editing reuses the existing Business Term revision, ownership and publication
services. Export and preview never change Terms. Commit applies the entire reviewed
workbook in one transaction, retaining stable Term IDs and existing relationships,
Tags, CDE designations and other dependencies. Missing rows never delete Terms.
Taxonomy import remains a separate, unchanged workflow.

## API workflow

Paths below are backend paths; use the deployment's normal `/api` proxy prefix
where applicable. All operations require an authenticated, enabled User.

| Method | Path under `/glossaries/{glossary_id}` | Purpose |
| --- | --- | --- |
| GET | `/export/excel` | Download all readable Terms, independently of UI pagination |
| GET | `/import-template/excel` | Download an empty, glossary-bound template |
| GET | `/excel-import-options` | Read authorized deployment upload, row and expiry limits |
| POST | `/excel-imports` | Multipart `file` upload; return 201 with staged validation |
| GET | `/excel-imports/{import_id}` | Review session; `offset=0&limit=100`, maximum 500 |
| PATCH | `/excel-imports/{import_id}/rows/{row_id}` | Correct staged fields and revalidate the workbook |
| GET | `/excel-imports/{import_id}/errors/excel` | Download original rows plus an Errors worksheet |
| POST | `/excel-imports/{import_id}/commit` | Revalidate and atomically apply the reviewed proposal |

Downloads follow existing glossary read permissions. Managers receive the current
working revision where one exists; readers receive published content instead of
private working changes. Upload, remediation and commit require the glossary's
existing exact-domain management authority. A session belongs exclusively to its
original uploader, even when another administrator can manage the glossary.
Authority is checked again on every operation and at commit.

For example, using the application's normal authentication headers/cookies:

```bash
curl "$BASE/glossaries/12/export/excel" -b cookies.txt -o glossary.xlsx
curl -i "$BASE/glossaries/12/excel-imports" -b cookies.txt \
  -F 'file=@glossary.xlsx;type=application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
curl "$BASE/glossaries/12/excel-imports/$IMPORT_ID" -b cookies.txt
curl -X PATCH "$BASE/glossaries/12/excel-imports/$IMPORT_ID/rows/$ROW_ID" \
  -b cookies.txt -H 'Content-Type: application/json' -H 'If-Match: "1"' \
  -d '{"owner_email":"steward@example.test"}'
curl -X POST "$BASE/glossaries/12/excel-imports/$IMPORT_ID/commit" \
  -b cookies.txt -H 'If-Match: "2"'
```

Use the actual `ETag` returned by upload, GET or remediation, rather than assuming
these example versions. Missing `If-Match` returns 428, stale session versions 412.
Term concurrency conflicts and blocking validation return 409 without Term changes.
Review the updated session after a rejected commit. Expired sessions return 410;
another uploader's or glossary's session returns 404.

Validation contains total/new/updated/unchanged/invalid/conflict counts and
paginated rows with original values, current staged values, proposed field changes,
and stable issue codes with field names and readable explanations. PATCH accepts
`name`, `definition`, `status`, `owner_email` or `properties` (a list of
`{"name":"...","value":"..."}` objects). Dependent duplicate checks are rerun
across all staged rows. Original values and technical identities cannot be patched.
Alternatively, correct the workbook and upload a new session.

Commit returns counts and Term IDs, the import UUID and a durable
`audit_record:<id>` receipt. Repeating commit on the same unexpired committed
session returns its original result without duplicates. GET also returns
`commit_result`. A different upload is a new operation, not an idempotency retry.

## Workbook contract

The workbook contains **Business Terms**, **Instructions**, and hidden **Reference
Data** sheets. Keep the headers and reference metadata. Start with a fresh export
or template from the target glossary; workbooks are signed for that glossary.

| Column | Contract |
| --- | --- |
| Business Term ID | Immutable internal integer; blank means create |
| Business Term Name | Required; existing model's 255-character limit |
| Definition | Existing editable meaning; maximum 65,535 UTF-8 bytes |
| Status | `draft` or `published`; dropdown supplied |
| Owner Email | Editable User identity; never matched by display name |
| Owner Name | Informational only; changes are ignored with a warning |
| Properties JSON | Repeatable existing Term properties; JSON array of name/value objects |
| Row Version | Hidden/protected concurrency metadata |
| Revision ID | Hidden/protected editing revision identity |
| Archived | Protected archive state; archived Terms are read-only |
| Identity Token | Hidden signature binding the protected row metadata |

The model has no separate Description attribute. Unrepresented attributes are
preserved. IDs cannot move Terms across glossaries. Duplicate IDs, staged duplicate
names, conflicting existing names and protected metadata edits block commit. Name
conflict detection is conservative about case and accents. Signed metadata is
validated server-side; worksheet locking is not an authorization control.

For existing rows, blank Owner Email preserves ownership; new rows require an
existing owner. Email matching trims whitespace, ignores case and requires exactly
one existing User. Unknown or ambiguous addresses are rejected. Users are never
created. The existing model does not enforce email uniqueness, so ambiguity must
be remediated outside import. Existing owner reassignment remains administrator-only;
non-administrators creating Terms must select themselves under existing rules.

Blank Status retains an existing row's editing-revision status; new rows default
to `draft`. Publication uses existing authority and validators. Saving a published
Term as Draft opens/updates a private working revision; it does not unpublish the
public revision. Existing validation permits an empty Definition; Excel does not
impose a different publication policy. Pending relationship or Product–Term
additions/removals must be reviewed in the normal editor before Excel publication,
because the workbook does not represent those proposals.

Blank or absent Properties JSON preserves existing properties. `[]` explicitly
clears them. Existing property count/length validation applies. There is no bulk
deletion, archiving, glossary move or relationship editing.

## Security, bounds and retention

Only `.xlsx` is accepted. Formula cells, macros, external links, embedded objects,
unexpected ZIP parts, malformed XML, XML entities, unsupported sheets/columns and
unbounded expanded archives are rejected. Generated workbooks encode every
user-controlled string as literal text, including formula-like strings in reports.
Excel cells cannot exceed 32,767 characters; exports that cannot represent source
content fail clearly rather than truncate it. Oversized glossaries also fail as a
whole; exports never silently omit the tail of a glossary.

| Environment setting | Default | Allowed range |
| --- | --- | --- |
| `GLOSSARY_EXCEL_MAX_UPLOAD_BYTES` | 10 MiB | 1 KiB–50 MiB |
| `GLOSSARY_EXCEL_MAX_EXPANDED_BYTES` | 64 MiB | 1 KiB–256 MiB |
| `GLOSSARY_EXCEL_MAX_ROWS` | 5,000 | 1–20,000 |
| `GLOSSARY_EXCEL_SESSION_HOURS` | 24 | 1–168 |

Source content, workbook expansion and raw multipart uploads are bounded before
processing. ZIP parts must be stored or use Deflate compression. The XML
preflight rejects DTDs and limits each part to 64 levels and
1,000,000 elements. Worksheet rows are limited to 64 columns, including sparse
cells and informational sheets. The Business Terms sheet also has its own column
contract. Export uses bulk revision/property/User loading. Preview inserts staged
rows in bounded batches; review responses are paginated. Commit locks current
glossary content and rechecks row versions, User identities, scope and lifecycle
authority before using existing services with caller-owned transactions.

Migration **0074_glossary_excel_imports** adds only temporary session/row tables.
Original ZIP files are never stored. Original and remediated cell values are stored
until expiry and cleanup; normal content-free audit records and aggregate receipts
survive cleanup. Uploads opportunistically remove expired sessions. Schedule this
command hourly to enforce retention during idle periods:

```bash
cd server
uv run python -m scripts.purge_excel_imports --database-name "$DB_NAME" --confirm
```

The command requires the exact configured database name and removes only expired
session payloads in bounded batches. It never deletes Terms or audit history.
Changing the application's encryption/signing key invalidates older workbooks;
download a fresh export if signatures no longer validate.

## Marketplace UI

The Glossary's Business Terms toolbar provides **Import / Export** beside **Add
business term**. Readers can export; managers can also open the existing taxonomy
import or the four-step Excel workflow. Upload and Validate stage proposals only.
Review shows server-provided changes, resolved owners, warnings and publication
requests. **Import changes** is the only action that commits catalogue changes.
Complete displays the server receipt and refreshes the glossary's Terms and counts.

Client types are generated from OpenAPI using `npm run generate:glossary-excel-types`
in `client/` (supports the existing `OPENAPI_SCHEMA_URL`/`OPENAPI_SCHEMA_PATH` options).
The opt-in `e2e/glossary-excel.spec.mjs` exercises the real API. Supply
`MARKETPLACE_EXCEL_UI_FIXTURE` with an isolated test fixture JSON containing
`glossary_id`, `token`, `reader_token` and `admin_email`, and
`MARKETPLACE_EXCEL_UI_WORKBOOK` with its edited export: four existing Terms plus
a fifth proposed Term on Excel row 6 with an unknown owner email. Use fresh
fixtures for reruns; this workflow deliberately commits the reviewed import.
