# Installation branding

Administrators open Settings → Branding & appearance. Identity, Theme and Landing
page edit one shared installation profile. Reset populates a draft with the neutral Marketplace
baseline; Save is required to activate it. Discard and leaving Settings never save
previews. Other sessions revalidate on focus and every minute, and every fresh
page load fetches branding before mounting. The current session updates immediately.
Overlay strength adds a bounded white veil, preserving contrast for the frontpage’s dark text. Local storage is not authoritative. An unavailable bootstrap retains the generated
Marketplace fallback; later revalidation restores the saved profile.

Identity and Landing page fields follow the shared Settings control styling:
rounded, theme-aware surfaces, subtle hover borders and a thin visible focus
outline. Upload buttons share the secondary-action palette, and selected theme
cards use a restrained border and tint independently of keyboard focus.

The public API is `GET /branding/public`; administrator read/update is
`GET/PUT /admin/branding`. PUT requires the loaded `revision`; HTTP 409 means another
administrator saved first. Reload Settings before retrying, reviewing unsaved edits.
The public projection omits updater identities, timestamps and filesystem paths.
Configuration and activation receipts use the existing audit writer in the same
transaction as configuration. The administrator is the audit subject, and
`object_type=branding` identifies installation settings.

Uploads use `POST /admin/branding/assets/{logo|hero|favicon}` with multipart `file`.
Only decoded PNG, JPEG and WebP are accepted (8 MiB maximum, 16–8192 px per side,
20 million pixels; favicon at most 512 px per side). Animation and SVG uploads are
rejected. Trusted bundled SVG remains supported. Images are re-encoded to PNG to
strip metadata and active trailing content, with opaque generated IDs and atomic
writes. Staged images are visible only through administrator preview endpoints.
Save activates selected assets atomically. Public image URLs contain immutable
asset IDs; the storage directory is never mounted as a static directory.

Branding uses local storage when `BRANDING_STORAGE` is unset, blank, or set to
`local`. An unset or blank `BRANDING_STORAGE_DIR` uses `server/var/branding`.
For a custom local path, set it to a persistent writable absolute directory
outside frontend builds and release directories. The local backend uses
`logos/`, `heroes/`, `favicons/` and `staging/` directories. Multiple
backend instances must share the same database and storage. Local storage
requires a shared filesystem with atomic rename support.

To use Azure Blob Storage, provision a dedicated private container. The
storage account can be the same one used for logs or Data Issue evidence.

```dotenv
BRANDING_STORAGE=azure
BRANDING_AZURE_ACCOUNT_URL=https://youraccount.blob.core.windows.net
BRANDING_AZURE_CONTAINER=marketplace-branding
# Optional client ID for a user-assigned managed identity.
# BRANDING_AZURE_CLIENT_ID=
```

As with Data Issue evidence, the backend uses `DefaultAzureCredential`. Give
its identity read, write, and delete access to the branding container.
The application serves images through its existing branding URLs and controls
when they become public. Keep the database and image storage backed up together.
When switching an existing installation, copy the PNGs under `logos/`,
`heroes/`, and `favicons/` to the same relative keys in the destination
before switching backends. Asset IDs and the active profile stay in the database.

Abandoned staged registry assets expire after 24 hours and are cleaned on subsequent
uploads. Operators can also schedule `cd server && uv run python -m
scripts.purge_branding_staging`. Saved and replaced assets are retained so old URLs
keep working; automatic deletion of saved assets is deliberately unsupported.
A process crash before registry commit can leave an unreferenced file; operators
should reconcile such orphan files against the registry during storage maintenance.

Defaults live in `server/app/branding/schemas.py`. The frontend fallback JSON and
TypeScript contracts are generated from that model and FastAPI's OpenAPI schema:

```bash
cd server
uv run python -c 'import json; from pathlib import Path; from app.main import app; from app.branding.schemas import BrandingValues; Path("/tmp/branding-openapi.json").write_text(json.dumps(app.openapi())); Path("../client/src/services/generated/branding_defaults.json").write_text(BrandingValues().model_dump_json(indent=2)+"\n")'
cd ../client
for name in Values Public Update Admin Upload; do
  file=$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')
  OPENAPI_SCHEMA_PATH=/tmp/branding-openapi.json node scripts/generate-domain-type.mjs "Branding$name" "Branding$name" "branding_$file"
done
```

The Identity settings control the organization names, application name, and logo.
Catalogue headings that mention the organization use the configured short name.
The Landing page headline also appears on sign-in, in the Home navigation
description, and in catalogue brand statements. Existing saved profiles keep their values until an administrator
updates them or saves a reset.

`tokens.css` defines shared theme tokens, and `branding-presets.css` coordinates
preset overrides. Orange is the default palette. Semantic warning, error,
success, critical quality, and destructive colors remain independent.

The bundled [ODM mark](../client/public/favicon.svg) is the default logo and favicon.
The ICO endpoint serves the same design for clients that request it directly.
Uploaded logos preserve their aspect ratio within the available header space. The bundled Discover hero has light and dark artwork. An uploaded hero takes precedence in both appearances.

Browser regression checks are in `client/e2e/branding-real.spec.mjs` and opt in with
`BRANDING_REAL=1`. They require a disposable database ending `_test`, seeded users
`branding_admin`/`branding_reader` (test password `BrandingValidation123!`), and test
raster fixtures in `/tmp/branding-fixtures/{logo,hero,favicon}.png`. Run with
`E2E_BASE_URL` pointing to the disposable Vite development application and
`E2E_ARTIFACT_DIR` selecting an output folder outside Git. Never run these against
production or a shared application: they intentionally save global branding.
