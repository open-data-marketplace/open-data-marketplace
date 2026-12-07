# Marketplace shared styling

These instructions apply to this directory and its descendants. Follow root and
client AGENTS.md first, then [the styling guide](README.md) and
[shared design principles](../../../docs/design/design-principles.md).

Use `tokens.css` for design primitives and `themes.css` for semantic light/dark
roles. Existing workspace overrides in `WelcomePage.vue` and branding presets
resolve those roles for the application; preserve that ownership.

The workspace uses calm navy/slate hierarchy and theme-aware surfaces. The selected
brand accent belongs to identity and deliberate brand actions. Entity accents and
semantic success, warning and danger colors have separate meanings. Do not force
navigation, links or buttons to a fixed brand color. Reuse their resolved
semantic roles and existing shared components.

Inspect the relevant retained references under `docs/design/` before UI work.
Keep typography, spacing, borders, radii, shadows, focus and motion in shared
roles. Preserve both themes, visible focus, keyboard access and sufficient
contrast. Avoid arbitrary positioning, negative margins and hard-coded recurring
values. Desktop rails must have usable narrow-screen disclosure; tables scroll
locally. Preserve real API permissions and explicit loading/empty/error states.

Use Vue 3/TypeScript with the existing Python/FastAPI/PostgreSQL application.
Run the root/client validation required for the change, including rendered
Playwright checks for UI work. Write screenshots and all other validation evidence
to task-specific subfolders of project-root `test-results/`, never here or in docs.
