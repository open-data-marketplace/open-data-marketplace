# Frontend delivery and cold-load measurements

Measured on 21 October 2026. Page-level downloads replace the previous eager page imports in `WelcomePage.vue`. The authenticated shell is also deferred until authentication succeeds. Technical Metadata sections download separately; glossary graphs and technical lineage download only when their tabs open. Settings and the agent are separate downloads.

Shared dependencies are grouped by the entries that use them (`entriesAware`). This matters: automatic splitting initially placed a shared bundler helper inside the lineage chunk, causing the shell to download the graph despite its dynamic import. The production manifest budget checks include transitive static imports to catch that regression.

Slow downloads announce a loading state. A failed module download offers an explicit page reload, with a warning about unsaved changes. Browser module caching can preserve a failed import, so retrying the same import alone does not reliably recover it. Reloads are never automatic.

## Payload

The figures below include the authenticated Discover page and all of its static dependencies, rather than only the entry file. KB and MB are decimal. Browser gzip transfer figures differ slightly from Vite's estimates because the benchmark serves gzip using its Node runtime.

| Delivered content                                      |             Before |    After |
| ------------------------------------------------------ | -----------------: | -------: |
| Discover JavaScript, uncompressed                      |           2,527 KB |   207 KB |
| Discover JavaScript, browser gzip transfer             |           747.6 KB |  76.4 KB |
| Discover CSS, uncompressed                             |           535.1 KB |  68.1 KB |
| Discover CSS, browser gzip transfer                    |            65.1 KB |  13.6 KB |
| Discover static resources, compressed text plus images |           4.835 MB | 0.300 MB |
| Sign-in JavaScript, build gzip estimate                | All pages included |  37.5 KB |
| Sign-in CSS, build gzip estimate                       | All pages included |   6.8 KB |

The five photographs retain their original 1536 × 1024 dimensions and composition. WebP encoding used Pillow's quality 82 and method 6. At the time of this measurement, the original PNGs were retained as source artwork and the application referenced the WebP versions.

| Photograph          | PNG bytes | WebP bytes |
| ------------------- | --------: | ---------: |
| `background`        | 2,363,767 |    161,884 |
| `hero_dataproducts` | 1,812,553 |     58,922 |
| `hero_domains`      | 1,767,698 |     34,598 |
| `hero_glossary`     | 1,810,904 |     46,926 |
| `hero_usecases`     | 1,657,441 |     46,248 |
| Total               | 9,412,363 |    348,578 |

The lineage panel still has an approximately 1.6 MB uncompressed / 499 KB gzip chunk, primarily its graph/layout dependencies. Vite continues to report its large-chunk warning. It is excluded from initial browsing and asset overview loads; its first use still incurs that download. This work does not optimize the layout algorithm or move it to a worker.

## Cold-load comparison

Three isolated, cold-cache runs per profile, in headless Chrome 155.0.8059.86 using Playwright and CDP throttling. Results are medians. The Node benchmark serves the actual build files over HTTP with gzip for HTML, JavaScript, CSS and SVG, and with the same compression policy for both versions. APIs use deterministic empty-catalogue fixtures and an authenticated administrator. Backend, identity provider, DNS and TLS latency are not measured.

| Profile | Viewport / DPR | Download / latency | CPU slowdown |
| ------- | -------------- | ------------------ | ------------ |
| Desktop | 1440 × 900 / 1 | 10 Mbps / 40 ms    | 1×           |
| Mobile  | 390 × 844 / 2  | 1.6 Mbps / 150 ms  | 4×           |

| Profile | First contentful paint before → after | Largest contentful paint before → after |
| ------- | ------------------------------------: | --------------------------------------: |
| Desktop |                     0.956 s → 0.232 s |                       4.288 s → 0.968 s |
| Mobile  |                     5.408 s → 0.732 s |                      26.044 s → 3.468 s |

The benchmark waits for the authenticated heading, two animation frames, decoded inline images, and network idle before sampling. Screenshots were captured as an additional rendering check. An earlier experiment stopped before large mobile photographs completed and understated the baseline; those preliminary results are excluded. `settledMs` is a diagnostic including idle/screenshot overhead, not a user interaction metric. Resource byte totals sum completed static resources' encoded bodies and exclude HTTP headers, HTML and stubbed APIs.

These are simulated device/network profiles on a shared development host, not measurements on physical phones or production field data. Host CPU contention, gzip/Brotli configuration, browser version and catalogue content affect timings. The mobile LCP remains above 2.5 seconds in this profile; deployment measurement and real-device checks remain necessary before claiming a production performance target.

Run the benchmark below to produce new raw samples and requested resource lists for a specific build.

## Repeat the checks

From `client/`, with the project's Node/npm environment and an available Chromium installation:

```bash
npm run build
npm run check:payload
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/absolute/path/to/chrome npm run measure:cold-load -- /absolute/path/to/build > cold-load.json
```

The executable variable is optional when Playwright's browser is already installed. On Windows set the equivalent environment variable before invoking npm. The measurements above used Windows Chrome and Node with the workspace exposed through WSL; no browser dependency was installed by this change. Optionally set `COLD_LOAD_SCREENSHOTS` to an absolute filename prefix to capture each run.

The measurement command creates a temporary loopback-only compressed artifact server and closes it afterwards. Continue using `npm run dev` for development and interactive UI checks. Retain the baseline build separately before rebuilding to compare two versions.

`npm run build` now enforces these budgets automatically:

- Sign-in: JavaScript ≤ 50,000 gzip bytes, CSS ≤ 10,822 gzip bytes.
- Discover including shell and shared dependencies: JavaScript ≤ 101,863 gzip bytes, CSS ≤ 25,000 gzip bytes.
- Each photographic build asset: WebP, ≤ 180,000 bytes.
- Initial pages must exclude the graph panels, Settings and administrator page entries.

The [payload checker](../client/scripts/check-payload.mjs) sums per-file gzip
sizes once per initial load and prints deltas from a fixed reviewed baseline.
Sign-in CSS (10,694 bytes) and Discover JS (101,735 bytes) each allow 128
bytes for small changes such as hashed preload references. This allowance
does not roll forward with each build. Sign-in JS and Discover CSS retain
their existing caps. Review meaningful growth even below the limit.

To assess a budget change, run two clean `npm run build` passes with the
same lockfile, recording Node versions. Compare `dist/.vite/manifest.json`,
static imports, CSS and reported gzip deltas. Investigate changed dependencies
before revising the baseline. The [prebuild test](../client/scripts/initial-payload.test.mjs)
checks that an indirect static import of the lineage panel or a shared chunk
referencing the ELK worker fails even if the bytes fit. Dynamic graph imports
remain deferred. Recheck existing output with `npm run check:payload`.

## Validation

Executed from `client/`:

- `npm run lint`: PASS.
- `npm run lint:css`: PASS.
- `npm run format:check`: PASS.
- `npm run type-check`: PASS.
- `npm run test -- --maxWorkers=2`: PASS, 82 files / 663 tests.
- `npm run build`: PASS, including the production payload budgets. The deferred lineage chunk retains the size warning described above.
- `npm run check:payload`: PASS.
- Playwright `frontend-loading.spec.mjs` and `technical-lineage.spec.ts`: PASS, 5 tests.

Playwright used the running Vite development application with deterministic API fixtures. Checked Discover, Domains, Glossaries, Data Products and Use Cases at 1536, 1024 and 390 px wide, in light/dark themes, including empty states and horizontal overflow. Checked sign-in at 1536 and 390 px in both themes; verified it does not download the authenticated shell. Checked deferred administrator navigation, section downloads, the loading/error/reload interaction at wide/narrow sizes in both themes, reload hover and keyboard focus states, and the existing lineage canvas inspection flow.

Screenshots were visually inspected against `screenshots/welcome.png` and the existing page design references (`screenshots/data-domains-overview.png`, `screenshots/glossary-overview.png`, `screenshots/use-cases-overview.png`, `screenshots/sign-in.png`), with before/after Discover artifact screenshots at desktop/mobile sizes. Artwork remains legible after compression; composition, theme surfaces, typography, spacing and responsive layout remain consistent with the existing application. The concept references contain different sample content and feature artwork; those existing differences were preserved. The suite does not replace real-device, live-backend or production field validation.

Backend and database files were not changed for this work, so backend validation and migrations are not applicable. Other ongoing workspace changes were preserved.
