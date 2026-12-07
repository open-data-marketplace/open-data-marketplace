# Try publishing your first Data Product

For an external application with server-managed family identity and automatic
publication on UI ownership acceptance, use the
[application Data Product API](application-data-product-api.md). The walkthrough
below retains the existing generic publication endpoints and explicit UUIDs.

This walkthrough creates an independent **1.0.0** Data Product through the real
API, using [this editable YAML example](design/publishing-examples-odcs/publish-my-first-data-product.yaml).
Use a local development application and disposable catalog Assets. Publication
creates durable release evidence; it is not a dry run.

## 1. Prepare the application and catalog

Start your normal hot-reload development application following
[the installation guide](installation.md). Apply the committed Alembic migrations
to your development database before starting it. Never reset or migrate production
for this exercise.

Choose:

- An enabled human account eligible to own a Data Product, with publication
  authority in the selected Data Domain. Use your own account as the proposed
  owner for the simplest first publication. Administrator access does not let
  you acknowledge somebody else's ownership.
- The exact Data Domain name and numeric ID.
- An active, authorized **table** with an existing, unique Qualified Name.
  Its Source System must belong to the selected Data Domain. Programmatic
  publication currently rejects every other Asset kind, including columns.
- Assets not currently claimed by another Product family. A new independent
  family cannot borrow Assets merely because you own the existing Product.

Inspect the [Data Assets](data-assets.md) detail pages and
[Data Domain](data-domains.md) records for these identities. If your catalog has
only Assets already linked to other Products, choose other existing Assets or
create appropriate disposable catalog records through the normal UI first.
The publishing API will **not** create missing Assets.

From the repository root:

```bash
cp docs/design/publishing-examples-odcs/publish-my-first-data-product.yaml /tmp/my-data-product.yaml
python3 -c 'import uuid; print(uuid.uuid4())'
```

Edit `/tmp/my-data-product.yaml`:

| Field | Your value |
| --- | --- |
| `id` | The new UUID printed above; stable identity for this new family. |
| `name` | A recognizable test Product name. |
| `domain` | Exact existing Data Domain name. |
| `customProperties[0].value.domain_id` | Omit for an external application token: its assigned Data Domain is authoritative. Add the exact numeric ID for human-session or external-agent publication. |
| `customProperties[0].value.owner_reference_kind` | Exact existing username, not a display name. Alternatively, remove this field and use `owner_email_reference_kind: john.doe@example.test`. Provide exactly one reference. |
| `qualified_name` | Exact existing table Qualified Name, including case and punctuation. For example, `dap_catalog://dap_it/technology_operations/technology_inventory/application_register`. |

Keep `version: 1.0.0`, `environment: catalog`, and the profile/standard versions
unchanged. `logical_name` is optional internal documentation: it need not match
the table name, and duplicate labels are allowed. The Qualified Name determines
the Asset identity. Linking a table does not implicitly add its columns as Product
memberships, although publication checks their recorded schema evidence.

The human-login walkthrough below requires you to add `domain_id` to the example.
External application tokens may omit it; an explicitly conflicting ID is rejected.
Owner references must resolve exactly one enabled human account. They nominate
ownership, not bypass the existing acknowledgement workflow.

Every new release must exceed the highest published semantic version in its
Product family: publishing `1.9.0` after `2.0.0` fails, including when targeting the
older major. Existing compatibility and next-version rules still apply. An
identical authorized retry returns its original release rather than publishing
again. Assets already linked to another family cannot be borrowed by creating a
new Product; reuse requires the explicit same-family successor workflow.

The example deliberately supplies **no physical schema assertions**. Marketplace
captures available catalog evidence, reports incomplete evidence and never treats
the YAML as proof of a type, key or constraint. Do not fill unknown metadata with
`[]` or `null`: these assert known absence. An initial release can have warnings;
those gaps can block later patch/minor compatibility. For complete-evidence
examples, see [the validated release sequence](design/publishing-examples-odps/README.md).

ODPS `status: active` is a technical declaration field, **not** Marketplace
ownership acceptance or certification.

## 2. Validate, review, and explicitly publish

Run this from an interactive Linux/macOS terminal. The following Python 3 command
uses only the standard library. It prompts for
your local-login password without echoing it, keeps the session cookie in memory,
submits the original YAML text, prints the validation response, and publishes
**only after you type `PUBLISH`**. It neither creates a repository credential file
nor puts your password in shell history.

Set the URL to your running application. Examples: the usual direct API is
`http://127.0.0.1:8000/api`; a Vite development proxy on port 8074 is
`http://127.0.0.1:8074/api`. Use the same base URL throughout.

```bash
export API_BASE=http://127.0.0.1:8000/api
export PUBLICATION_YAML=/tmp/my-data-product.yaml
python3 - <<'PY'
import getpass
import http.cookiejar
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

base = os.environ["API_BASE"].rstrip("/")
declaration = Path(os.environ["PUBLICATION_YAML"]).read_text(encoding="utf-8")
opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
# The shell supplies the script on stdin; prompts must read the interactive terminal.
sys.stdin = open("/dev/tty", encoding="utf-8")

def api(method, path, payload=None):
    # Preserve the authenticated session and the API's explicit error response.
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "X-Marketplace-CSRF": "1"},
    )
    try:
        with opener.open(request, timeout=60) as response:
            return json.load(response)
    except HTTPError as error:
        print(f"HTTP {error.code}: {error.read().decode('utf-8')}")
        raise SystemExit(1) from None

# The publisher and proposed owner are independently checked by Marketplace.
api("POST", "/auth/login", {
    "username": input("Username: ").strip(),
    "password": getpass.getpass("Password: "),
})
request = {"declaration": declaration}
preview = api("POST", "/data-product-publications/validate", request)
print(json.dumps(preview, indent=2))
if not preview["ready_to_publish"]:
    raise SystemExit("Ownership approval is required; see step 3. Nothing published.")
if input("Review the outputs, owner, warnings and claims. Type PUBLISH to continue: ") != "PUBLISH":
    raise SystemExit("Cancelled. Validation did not publish or claim Assets.")

# Revalidation and claim acquisition happen atomically; previews are advisory.
release = api("POST", "/data-product-publications", {
    **request,
    "expected_revision": preview["expected_revision"],
    "confirmed": True,
})
product_id = release["data_product_id"]
print(json.dumps({
    "product_id": product_id,
    "family_id": release["family_id"],
    "release_id": release["id"],
    "version": release["version"],
    "channel": release["channel"],
}, indent=2))
print(json.dumps(api("GET", f"/data-products/{product_id}/publication-detail"), indent=2))
print(json.dumps(api("GET", f"/data-products/{product_id}/releases/1.0.0/yaml"), indent=2))
PY
```

This login path requires **local authentication**. On an SSO-only deployment,
use your normal signed-in browser session with the interactive API documentation,
or an existing authorized external-agent Bearer token. Do not disable SSO to make
the example work. Bearer tokens are external-agent credentials, not human login
passwords; agent publication requires the human ownership workflow below.

The exact HTTP business contract is:

```http
POST /api/data-product-publications/validate
Content-Type: application/json
X-Marketplace-CSRF: 1

{"declaration": "<the complete YAML file as a JSON-escaped string>"}
```

After reviewing the preview:

```http
POST /api/data-product-publications
Content-Type: application/json
X-Marketplace-CSRF: 1

{
  "declaration": "<the same complete YAML string>",
  "expected_revision": "<expected_revision from validation>",
  "confirmed": true
}
```

Both requests need the authenticated session cookie or a permitted external-agent
`Authorization: Bearer ...` header. Raw `application/yaml` uploads are not this
endpoint's contract. Equivalent parsed JSON belongs inside `declaration`, not at
the request's top level.

## 3. If human ownership approval is required

If `approval_requirements.ownership_draft_required` is true:

1. Submit `POST /api/data-product-publication-drafts` with the same declaration
   and `"confirmed": true`. This creates an **unpublished draft**, not a release.
2. Save the returned `id` as your `data_product_id`.
3. The nominated human owner signs in, opens **My tasks**, and accepts the
   ownership task with a motivation. The equivalent owner-session request is
   `POST /api/data-products/{id}/acknowledge-ownership` with
   `{"motivation": "I accept responsibility for this test Product and its outputs."}`.
4. Validate again, this time with
   `{"declaration": "<same YAML>", "data_product_id": <draft id>}`.
5. Publish that target with the same declaration, `data_product_id`, the **fresh**
   `expected_revision`, and `"confirmed": true`.

Do not rerun the independent-family request after creating its draft; target
the returned Product explicitly. Approval is not a permission bypass: publication
still rechecks ownership, authority, catalog evidence, version and family claims.

## 4. Inspect the result and try retries

Open **Data products**, find your Product, and inspect its **Programmatic**
creation method, current `v1.0.0`, **Publication** details and **Releases** tab.
**View contract** shows the original submitted YAML, separately from normalized
declaration evidence. The release records your authenticated actor and `api`
channel; YAML cannot override either.

Read back:

```http
GET /api/data-products/{product_id}/releases
GET /api/data-products/{product_id}/releases/1.0.0
GET /api/data-products/{product_id}/releases/1.0.0/yaml
GET /api/data-products/{product_id}/releases/1.0.0/drift
```

An identical authorized retry returns the existing immutable release. Changing
content while reusing `1.0.0` conflicts; do not generate a new family UUID to
try to circumvent an Asset claim. A later same-major release targets
`data_product_id` and supplies the expected current version/revision. A new major
targets the explicit family and predecessor instead; follow the
[1.1.0 and 2.0.0 examples](design/publishing-examples-odps/README.md).

| Result | Next action |
| --- | --- |
| `401` | Check the session/token and selected authentication mode. |
| `403` | Check domain publication authority, owner eligibility/nomination and Asset access. |
| `ASSET_FAMILY_CONFLICT` (`409`) | Choose unassigned Assets; an unrelated family cannot share them. |
| Field-level validation error | Follow the returned stable code and document path; check exact identities and containment. |
| Ownership warning | Complete step 3; `confirmed` alone does not accept ownership. |
| Revision/version conflict | Revalidate the current target; never reuse a version with changed content. |

Publication does not execute SQL, run a pipeline, change catalog Assets, certify
the Product, grant consumer access or prove physical runtime compatibility.
Historical references are evidence, not permanent reservations. Shared live
Assets still have one physical schema. See the
[publishing design and limitations](../server/app/data_products/README.md#5-apply-one-publication-policy-across-all-channels).

Delete the local working YAML when finished if it contains private catalog
identifiers; retain release history through normal governed Marketplace operations,
not database cleanup commands.

## Optional Asset description updates

The default walkthrough preserves catalog Asset descriptions. To explicitly set or clear them while publishing, use [the supported Marketplace mapping field and permission rules](data-product-asset-descriptions.md) and [the complete description-update example](design/publishing-examples-odcs/publish-asset-descriptions.yaml). The publisher needs Asset metadata authority separately from publication rights; a publication-only external application cannot acquire those rights from the declaration.
