# Upper-page regression fixtures

Run `npm run dev`, then `npm run test:visual` from `client/` (set `E2E_BASE_URL`
when Vite uses another port). This uses the existing Playwright configuration and
browser fixture. No backend, account creation, seeds or database access is needed.

`page-header-responses.json` contains existing demo response bodies captured from
the established isolated inspection snapshot on 24 October 2026. No cookies,
headers or credentials are retained. Unknown API requests fail the test instead
of reaching a real API. These responses model presentation, not authorization tests.

Ten real application routes cover standard/wide overview, entity detail,
photographic vocabulary, technical detail and result workspace patterns. Geometry
runs at 1440/1920/2560 light, 1440 dark and 390 light. Twenty Linux Chromium raster
baselines cover deterministic initial states at 1440×900 and 1920×1080, with the
clock fixed and animations disabled. Native interaction tests remain separate.

The current baselines cover framed Entity Hero, floating breadcrumb, and shared
navigation patterns. Superseded branded snapshots were retired. Use
`--update-snapshots` for an intentional visual change after reviewing the
affected states, then rerun without update mode.

## Orange theme visual baselines

The `orange-*` snapshots exercise the generic Orange theme at 1440px and
1920px. The same browser tests check layout on narrow screens and in dark
mode. Refresh current snapshots with Linux Chromium and rerun without update
mode to confirm them.
