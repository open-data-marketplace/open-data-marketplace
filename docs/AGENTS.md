# Documentation guidance

## Purpose

`docs/` provides lasting context for users and coding agents. Explain how
Marketplace works, how to set it up and use it, and the architecture, contracts
and domain rules needed to change it correctly. Follow the repository
[AGENTS.md](../AGENTS.md) and [domain glossary](../GLOSSARY.md).

Extend an existing guide when possible. Describe current behavior, distinguish
proposals from implemented features, and keep instructions useful beyond the
task that produced them. A useful discovery from testing belongs in the relevant
guide as a concise explanation, not as a copied execution transcript.

## Screenshots and design references

- Documentation screenshots illustrate a maintained guide: setup steps,
  application behavior, navigation, forms or workflows. Link each retained image
  from its owning documentation and explain what it helps the reader understand.
- Prefer `docs/screenshots/` for these illustrations. Remove obsolete or unused
  images when updating their guide. Avoid duplicate viewport/theme galleries
  unless they teach something the guide actually discusses.
- `docs/design/` holds approved designs, supplied mockups, original references
  such as Welcome, and the design guidance needed to make pages look consistent.
  Preserve referenced originals. Follow `design/design.md`,
  `design/design-principles.md` and the relevant mockups when changing the UI.
- A screenshot captured after implementation is test evidence; it does not
  become a design reference merely by being placed in `docs/design/` or named
  "reference". Do not overwrite an original mockup with a rendered capture.
- Some existing root guides link illustrations at older `design/` or
  `*-evidence/` paths. Keep a required illustration at its existing path when its
  owning guide is outside the authorized edit scope. Moving an illustration and
  updating its guide must happen together.
- Functional examples and maintained API/domain references are documentation,
  even when machine-readable. Preserve files consumed by guides or tests; do
  not mistake declaration examples or current contract schemas for test output.

## Execution artifacts belong outside docs

Use the **project-root `test-results/` directory**, which is git ignored, for
temporary or generated work. Give each task a distinct subdirectory. This includes:

- Playwright captures, screenshot comparisons and before/after evidence;
- test reports, logs, receipts, traces, coverage and migration-run output;
- benchmarks, profiling results and performance measurements;
- review evidence, audit inventories, intermediate analysis, scratch notes and
  implementation-progress reports.

`docs/` is not a dumping archive for these artifacts. Do not create new evidence,
benchmark, dated review or test-result trees here. Do not use documentation as
the default destination for tool output. Check older scripts and commands before
running them: override artifact paths or redirect output into root `test-results/`
when their historical defaults would repopulate `docs/`.

Promote only deliberately maintained knowledge or a useful guide illustration
into documentation. Keep execution history and large evidence matrices in
`test-results/`; do not commit that directory or weaken its ignore rule.

## Editing and verification

- Respect the requested scope. When root documentation is protected, leave its
  existing files byte-for-byte unchanged; do not silently rewrite them to tidy
  historical links.
- Before removing a screenshot or mockup, inspect references from the root
  guides and design guidance. Keep images that still support those documents.
- Before moving or deleting other files, check documentation links and code/test
  consumers. Retain useful setup examples, schemas and architectural guidance.
- Verify retained image/reference paths, relative links and example-file
  consumers. Report historical evidence links affected by an authorized cleanup
  when their owning documents must remain unchanged.
- Documentation-only changes need documentation and reference checks, rather
  than unrelated application test suites. Follow the repository validation rules
  when application behavior or test code also changes.
