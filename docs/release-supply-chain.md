# Release supply-chain review

Reviewed on 5 December 2026 for ODM-08. The reviewed scope is the first
**source-only** release, including the Streamlit demo source and its lock.
Keep installed environments, compiled frontend output, wheels, images,
downloaded drivers, downloaded models and volumes outside that export.
Retain notices for bundled third-party material. [Bundled material notices](../README.md#third-party-notices)

## First public release

Publish the reviewed source export. Keep the prebuilt Linux image, standalone
frontend bundles, wheels, model weights, native SDKs and downloaded Unity
artifacts out of the first release. Build recipes, lockfiles, notices and
reviewed documentation images belong in the source review.

Run the export guard from the review checkout against the **exact unpacked
public selection**, before adding Git metadata. Marketplace CI also runs it
against the tracked source tree.

```bash
python3.12 scripts/check-source-export.py "$EXPORT_DIR"
```

The guard requires the dependency lockfiles and rejects local environment
files, generated directories, symlinks, common distribution formats and binary
signatures. The checked-in `.env.example` templates are allowed. Review the
manifest separately for unusual or renamed files and verify that retained
images and documents are approved. Run the guard before initializing the new
repository and again against an archive of the proposed first commit. This
second check catches a file omitted by ignore rules during staging.

## Advisory coverage

The Python counts are CPython 3.12 wheel-only install plans. Linux uses x86-64
with glibc. macOS uses arm64 and a 14.0 deployment floor for Torch. The npm
counts apply the platform constraints recorded in the lock. A frontend bundle
or server artifact requires its own inventory if distributed separately.

| Surface | Linux | macOS | Results |
| --- | ---: | ---: | --- |
| Client production dependency tree | 27 | 27 | Zero npm audit and OSV matches |
| Client development and build tree | 290 | 290 | Zero npm audit and OSV matches |
| Server runtime | 123 | 121 | Zero exact-version PyPI or OSV matches |
| Server with development group | 129 | 127 | Zero exact-version PyPI or OSV matches |
| Server with optional local model runtime | 135 | 133 | Zero exact-version PyPI or OSV matches. See Torch below. |
| Standalone Streamlit demo runtime | 57 | 56 | Zero exact-version PyPI or OSV matches |

The union query covered 472 npm and PyPI coordinates, including platform
alternatives in both locks. Version-specific PyPI metadata covered 156
coordinates, including the public Torch version used for comparison with the
Linux CPU wheel. Wheel plans verify dependency and wheel selection.
Package databases have limited coverage of embedded native libraries.
[npm audit](https://docs.npmjs.com/cli/commands/npm-audit) · [OSV batch API](https://google.github.io/osv.dev/post-v1-querybatch/) · [PyPI JSON API](https://docs.pypi.org/api/json/)

## Redistribution dispositions

| Component | Source release and separate distribution |
| --- | --- |
| npm and PyPI packages | Publish dependency references in the lockfiles. The npm development graph includes MPL-2.0 and alternative licenses including EPL-2.0 or GPL-3.0-or-later. If distributing a build, check the selected wheels and emitted JavaScript and CSS, keep applicable notices and review any source availability obligations. Registry metadata describes declared licenses. The exact files govern redistribution. |
| MySQL Connector/Python 26.10.0 | The exact installed wheel's license declares GPLv2, an additional linking permission and the Universal FOSS Exception 1.0. Operators install it from the lock. Review the exception and the bundled libraries before distributing a preinstalled backend. [Oracle license text](https://github.com/mysql/mysql-connector-python/blob/trunk/LICENSE.txt) |
| psycopg and psycopg-binary 3.3.9 | Both declare LGPL-3.0-only. For binaries, preserve licenses, determine applicable LGPL obligations and inventory libpq and other linked or embedded libraries for the target wheel. |
| pyodbc and Microsoft ODBC Driver | pyodbc 5.5.0 declares MIT-0. Microsoft ODBC Driver is a separate operator-installed dependency. Before bundling it, review the Microsoft terms for the exact OS, driver and installer. Inventory the driver manager and its libraries. [Microsoft driver downloads and platform details](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server) |
| oracledb and Oracle Instant Client | The oracledb 26.2.0 wheel declares UPL-1.0 or Apache-2.0. Preserve its license, NOTICE and third-party licenses if redistributed. Treat the optional Oracle Instant Client as a separate review of the exact distribution terms. [Oracle Instant Client distribution agreement](https://www.oracle.com/downloads/licenses/instant-client-lic.html) |
| Qwen embedding model | The example pins revision 97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3, declared Apache-2.0 by the publisher. Keep the weights outside the source export. A model distribution requires exact file hashes, attribution and a separate tokenizer and runtime review. [Pinned model snapshot](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/tree/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3) |

## Exceptions outside the package-only results

- **Torch CPU.** The exact 2.15.0+cpu and public 2.15.0 versions returned zero
  OSV matches. PyTorch identifies 2.15.0 as the fix for GHSA-v32g-mr63-3j83.
  Older records with Git-only boundaries or legacy CUDA version labels cannot
  all be mapped to the CPU wheel by version alone. For a bundled model runtime,
  verify the exact CPU wheel, upstream build provenance and remaining
  applicability. [PyTorch advisory](https://github.com/pytorch/pytorch/security/advisories/GHSA-v32g-mr63-3j83)
- **Qdrant.** The old documented 1.19.2 example fell within a critical
  distributed-mode advisory's affected range. The example now uses 1.20.3 and
  checks the publisher's SHA-256 before extraction. OSV returned matches for
  25 of 884 registry coordinates in the upstream Cargo lock, including
  maintenance notices. Qualify the exact production binary and assess which
  dependencies and features it includes before bundling or deploying it.
  [Qdrant advisory](https://github.com/qdrant/qdrant/security/advisories/GHSA-frc7-44gm-99qq) · [Qdrant 1.20.3 release](https://github.com/qdrant/qdrant/releases/tag/v1.20.3)
- **Unity Catalog development environment.** In the cached arm64 images, OSV
  returned matches for 3 of 16 Alpine package coordinates in the server and 88
  of 194 Debian coordinates in the UI. The UI reported Node 18.20.8 and OSV
  matched 43 of its 1,374 installed npm coordinates. The Java
  build cache returned matches for 72 of 869 Maven coordinates. Cache membership
  does not establish runtime classpath reachability. Keep this environment on
  loopback with synthetic data. Exclude built images, JAR caches, downloaded
  checkouts and volumes. Before distributing Unity images, rebuild on
  supported bases, scan the final digests and review the runtime classpath
  and shipped licenses. [Unity Catalog upstream release](https://github.com/unitycatalog/unitycatalog/releases/tag/v0.7.0) · [Alpine support periods](https://alpinelinux.org/releases/)
- **PostgreSQL and host software.** The cached arm64 PostgreSQL CI image
  returned OSV matches for 30 of 96 Debian source package coordinates. Those
  results apply to the cached image. Review the fresh CI image by digest and
  independently inventory the chosen deployment database, OS, Python and
  native packages. [PostgreSQL security advisories](https://www.postgresql.org/support/security/)
- **ODM Linux image candidate.** A 5 December Trivy 0.77.0 scan of the
  previous amd64 archive reported no critical or secret matches and 47 high
  Debian package matches across 11 advisories. Its database recorded no fix
  for those matches. This receipt identifies the earlier archive only. Review
  the current Debian status and document a disposition for each high advisory
  before distributing a binary. Build and scan the exact new archive and
  review its licenses and notices, including the bundled frontend.
- **Build infrastructure.** Marketplace CI and the qualification workflows pin
  third-party actions to commit SHAs and the PostgreSQL service to an image
  digest. Record the pins and hosted runner image actually used when qualifying
  public CI. The Python and npm receipts cover project dependencies. Review
  hosted runner images and action code separately.

## Verify the exact release candidate

1. Record the source export digest, hashes of dependency inputs, OS,
   architecture and exact interpreter and tool versions. Compare the export
   with the reviewed publishable file list. Check the export for environments,
   compiled packages, binary archives and downloaded models.
2. Run `npm sbom --package-lock-only --sbom-format cyclonedx` from `client/`
   for the build tree and repeat with `--omit=dev`. Run `npm audit --json`.
   Apply platform constraints or enumerate a clean install for each target.
3. From `server/`, run `uv export --locked --offline --no-emit-project
   --format cyclonedx1.5` with `--no-dev`, `--group dev`, and
   `--no-dev --extra model-runtime` in separate runs. Export each profile again
   with `--format pylock.toml`. Use `uv pip sync --dry-run --require-hashes
   --only-binary=:all: --python-platform <target> --target <empty-dir>
   <pylock-file>` to determine each target's wheel set. Repeat against
   `demo/requirements.lock.txt` for the demo. Specify the target interpreter
   and, for Apple wheels, the macOS deployment floor.
4. Run the exact-version OSV check from the review checkout. Pass the exported
   source directory as the first argument and keep the JSON receipt outside
   the export.

   ```bash
   python3.12 scripts/review-source-dependencies.py "$EXPORT_DIR" \
     test-results/release/source-advisories.json
   ```

   The receipt hashes the manifests and locks and inventories their public
   package coordinates. Resolve any matches and investigate an incomplete
   receipt. Use `--offline` to inventory without contacting OSV. That mode
   records `inventory-only`. The union covers all lock variants. Use steps 2
   and 3 to establish the actual target contents, and retain version-specific
   license evidence for each profile.
5. For each binary or image being published, inventory the actual assembled
   files. Scan image layers and OS packages by digest, native libraries by build
   and version, and bundled Java, JavaScript and model files from the artifact
   itself. For the Linux ODM image, the acceptance workflow records the
   archive SHA-256, Trivy version and database metadata, vulnerability and
   license reports, a CycloneDX SBOM and a redacted secret finding count.
   Review the licenses and notices against the exact artifact before approval.
   PostgreSQL and Nginx are separately pinned deployment images. Inventory
   and scan the exact platform digests if including them in a distribution
   or qualifying the full deployment. Keep approvals scoped to the artifacts
   and target platforms actually reviewed.

### Approve a binary distribution separately

For Linux, download `docker-acceptance` from the exact native workflow run and
verify the receipt files with `sha256sum -c binary-review-sha256.txt` from its
`security/` directory. Compare the original archive's SHA-256 with
`binary-review-subject.json`. Record the reviewed image ID, platform, source
revision, workflow revision and the advisory database date. If publishing to
a registry, record the published platform manifest digest and verify it resolves
to the reviewed image configuration and layers. Requalify each rebuilt artifact.

The workflow records `pending-binary-review` even when the operational drills
pass. To approve distribution, complete these checks for that exact subject:

1. Review `advisory-review.tsv` and the full vulnerability report. Resolve
   applicable Critical findings before distribution. Resolve applicable High
   findings or record a time-limited exception with a reviewer, rationale and
   mitigations. Investigate Unknown severity results. Check current upstream or
   distribution advisories for fixes, especially when Trivy's fixed version is empty.
2. Verify the SBOM covers the files actually shipped, including OS packages,
   wheel-embedded libraries, emitted frontend bundles, and any optional
   artifacts. Add inventory evidence for gaps. Verify license and notice files
   inside the artifact and satisfy any redistribution obligations. The ODM
   image includes the project MIT license. Third-party terms are reviewed separately.
3. Keep the reviewed archive hash, provenance, report checksums, dispositions,
   reviewer and approval date together. Repeat the review for each target, for
   deployment images included alongside ODM, and for newly bundled components.

### Secret and disclosure review

Scan the exact source-only export and any reachable Git history independently,
locally and without contacting providers. Run a trusted Gitleaks binary with
`--redact=100 --ignore-gitleaks-allow --max-archive-depth 2 --max-decode-depth 3`
in both scans:

```bash
gitleaks dir --redact=100 --ignore-gitleaks-allow --max-archive-depth 2 --max-decode-depth 3 "$EXPORT_DIR"
gitleaks git --log-opts='--all --full-history' --redact=100 --ignore-gitleaks-allow --max-archive-depth 2 --max-decode-depth 3 "$SOURCE_CHECKOUT"
```

Record the scanner version, date, exact export digest, scan exit status and
disposition of each match. Keep the report outside the export. Record only the
finding category, relative path, line and disposition. Review fixture values,
hostnames, identity and subscription IDs, screenshots and embedded files
independently. Inspect binary metadata and visible image content. Verify that
the export omits repository metadata, ignored local files, credential mounts,
OS sidecars and generated evidence. Repeat the inventory and the secret scan
after sanitization. If history is retained, independently review its findings
before transferring it.

If a value might be a live secret, stop publication and have its owner revoke
or rotate it. Review downstream copies, logs and access records without using
the value in a request. Remove it from the candidate and keep credential values
out of reports, tickets and logs. Review any copy of a released artifact
separately.

Match the reviewed inputs and rerun the relevant checks against the sanitized
export before publication. Review each binary or image separately.
