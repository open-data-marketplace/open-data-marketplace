# Browser regression checks

Specs mirror their owning folder under `src/components/` where possible.
Cross-component checks live with the main workflow or in `shared/`; reusable
fixtures stay in `fixtures/`. Keep snapshot directories beside their specs.

Select folders or individual specs from `client/`:

```bash
npm run test:e2e -- e2e/data_product
npm run test:e2e -- e2e/source_system/source-scan-progress.spec.mjs
```

Run the development application and point Playwright at its Vite URL:

```bash
E2E_BASE_URL=http://127.0.0.1:8095 \
E2E_ARTIFACT_DIR=/tmp/marketplace-browser-evidence \
npm run test:e2e -- --update-snapshots=none
```

Use an isolated test API/database for live integration fixtures. Recorded
catalogue tests intercept their API reads; unknown requests remain errors. Tests
that require an explicit live session or disposable domain fixture remain opt-in.
When a local proxy is configured, include localhost and 127.0.0.1 in `NO_PROXY`.

Capture new evidence outside `docs/design/`. Reference designs must not be
replaced by a test run. Review intentional screenshot baseline changes against
the rendered application and current design contract before updating an image.
Use Linux Chromium for checks with committed `-linux.png` baselines. When the
browser runs in a container, serve the development app on a loopback URL inside
that container or use HTTPS so browser APIs that require a secure context still
work.

Some historical audits depended on captures that were never versioned. Their
original comparisons cannot be recreated from today's application. Current
functional, accessibility, color and responsive checks still run. To enable the
historical comparisons, provide their original inputs explicitly:

| Input                           | Purpose                                                                                                                                                                                   |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ORANGE_THEME_NATIVE_RESPONSES` | Additional recorded API responses; optional because versioned page-header and hero fixtures are the default.                                                                              |
| `ORANGE_THEME_ROUTE_CAPTURE`    | Original route inventory for the application-wide orange-theme audit.                                                                                                                     |
| `ORANGE_THEME_STYLE_BASELINE`   | Original style measurements associated with that route inventory.                                                                                                                         |
| `ENTITY_COLOR_BASELINE_ROOT`    | Absolute directory containing original `measurements/before/` and `screenshots/before/` captures. Without it, current entity checks run with an explicit unavailable-baseline annotation. |
| `MARKETPLACE_PHASE1_SESSION`    | Session fixture required by the opt-in historical layout audit.                                                                                                                           |
| `MARKETPLACE_PHASE1_BASELINE`   | Original layout measurements; defaults to the historical audit path when a session is supplied.                                                                                           |

Unavailable historical comparisons are not passing pixel-regression evidence.
Do not manufacture inputs or copy current screenshots into historical baselines.

Live Source System create/scan acceptance tests require
`MARKETPLACE_SOURCE_ACCEPTANCE=1`, an explicit loopback `*_test` MySQL
configuration and an API using that same isolated database. They remain opt-in
when those fixtures are not configured; the default run never discovers a local
database connection implicitly.

The current screenshot baselines follow the Calm Enterprise workspace contract:
neutral entry actions, entity-colored content icons, adaptive navigation and
account destinations in the profile disclosure. Original designs under
`docs/design/` remain separate from these executable regression baselines.
