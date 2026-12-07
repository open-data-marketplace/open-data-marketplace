# Comprehensive Client Architecture, Vue Quality & Visual Consistency Review

## Objective

Perform an extensive, application-wide review and improvement of the existing frontend/client.

This is not a superficial cleanup.

The goal is to bring the client to a **high-quality, production-grade standard** across:

1. Vue architecture
2. TypeScript quality
3. Component design and reuse
4. Code consistency
5. Maintainability
6. CSS and styling architecture
7. Accessibility
8. Responsive behavior
9. UX consistency
10. Visual quality and polish
11. Consistency between different pages
12. Alignment with the PNG reference designs stored under the documentation/design folder

The expected result is a frontend that feels like **one professionally designed application**, rather than a collection of individually implemented pages.

The quality bar is high. Aim for a polished enterprise product experience.

---

# Important: Start With an Audit

Do NOT immediately start rewriting components.

First inspect the current client architecture and understand:

- directory structure
- Vue application structure
- routing
- layouts
- shared components
- page components
- composables
- stores/state management
- API/client services
- TypeScript models/interfaces
- styling architecture
- existing design tokens
- CSS variables
- duplicated CSS
- repeated markup
- repeated interaction patterns
- existing linting/type checking
- existing tests
- responsive behavior
- accessibility patterns

Also inspect the PNG designs inside the documentation/design folder.

Determine:

- which application pages have corresponding reference designs;
- which elements are intentionally shared across designs;
- which visual patterns recur;
- where the implementation has drifted from those patterns.

Before making large architectural changes, understand the existing conventions and preserve good patterns that are already present.

---

# 1. Vue Architecture Review

Review the frontend against modern Vue 3 best practices.

Pay particular attention to:

- Vue 3 Composition API
- `<script setup lang="ts">`
- component responsibilities
- component size and complexity
- prop design
- emitted events
- slots
- composables
- reactive state
- computed values
- watchers
- lifecycle hooks
- router usage
- API integration
- error handling
- loading states
- reusable types
- reusable constants
- shared UI behavior

Identify components that are doing too much.

Avoid giant page components containing API access, state management, transformation logic, business logic, presentation, modal handling, filtering and pagination all inside one component.

Extract responsibilities when that materially improves maintainability.

However, do NOT over-engineer the application or create abstractions for trivial one-off behavior. Prefer simple, obvious architecture.

---

# 2. Component Reuse

Perform an application-wide review for duplicated UI implementations.

Look particularly for repeated implementations of:

- page headers
- page titles
- page subtitles
- primary buttons
- secondary buttons
- destructive buttons
- icon buttons
- tabs
- status badges
- cards
- section headers
- empty states
- loading states
- error states
- search fields
- filters
- dropdowns
- forms
- form labels
- validation errors
- tables
- pagination
- confirmation dialogs
- modals
- breadcrumbs
- metadata rows
- avatars
- user references
- ownership displays
- action menus

If the same visual or interaction pattern appears several times, determine whether it should become a shared component or shared styling primitive.

Do not allow pages to independently recreate common controls.

---

# 3. Establish a Consistent Page Layout

All application pages should clearly belong to the same product.

Review every major route/page.

Standardize the fundamental page structure where appropriate:

Page -> Page Header -> Breadcrumb/context -> Title + description -> Page-level actions -> Optional tab/navigation bar -> Main content -> Sections/cards/tables -> Secondary actions

Ensure consistent:

- maximum content width
- horizontal positioning
- page gutters
- vertical spacing
- heading placement
- action placement
- breadcrumb placement
- title/subtitle relationship
- section spacing
- card spacing

Pages should not randomly use different margins or content widths unless there is a genuine UX reason.

---

# 4. Page Headers

Review every page header.

They should consistently use the same hierarchy:

- optional breadcrumb / context
- H1 page title
- supporting description
- primary/secondary actions

Review and standardize font size, font weight, line height, text color, spacing, alignment and button positioning.

Detail pages, browse pages, edit pages and administration pages may have different needs, but pages of the same category should follow the same pattern.

---

# 5. Buttons

Perform a full application review of buttons.

Define and consistently use button variants such as:

- primary
- secondary
- tertiary / ghost
- destructive
- icon
- disabled

Check:

- height
- padding
- border radius
- typography
- icon size
- icon spacing
- border
- color
- hover state
- focus-visible state
- active/pressed state
- disabled state
- loading state

Remove page-specific button styling when a shared button can be used.

The same action type should look the same everywhere.

---

# 6. Tabs

Tabs are particularly important because the Marketplace contains many detail/edit pages using tabbed navigation.

Audit every tab implementation.

Standardize:

- tab height
- text size
- font weight
- spacing
- active color
- inactive color
- active indicator
- hover state
- focus-visible state
- border
- gap between tabs
- relationship between tabs and page content

The application should NOT contain several slightly different tab bars.

If appropriate, create one reusable tabs/navigation component.

Reference the PNG designs for the intended visual appearance.

---

# 7. Forms

Perform a detailed review of all forms.

Standardize:

- labels
- required indicators
- help text
- input height
- border radius
- border colors
- placeholders
- focus states
- disabled states
- select controls
- text areas
- validation messages
- grouped controls
- section spacing

Review edit/create pages carefully.

Forms should feel calm and structured rather than like collections of unrelated fields.

Ensure keyboard usability.

---

# 8. Tables and Lists

Review all tables and browse/list pages.

Standardize:

- header styling
- row height
- cell padding
- text hierarchy
- hover states
- selected state if applicable
- borders
- sorting indicators
- status badges
- inline actions
- empty states
- pagination

Entities such as Data Products, Data Assets, Use Cases, Data Use Contracts, Business Terms, Users and Source Systems should use compatible browsing patterns unless their underlying UX genuinely requires a different presentation.

---

# 9. Cards and Sections

Review card implementations.

Remove variations that appear accidental.

Standardize where appropriate:

- background
- border
- border radius
- padding
- heading spacing
- shadows
- hover behavior
- internal spacing

Avoid excessive card nesting.

The interface should have a clear hierarchy without placing every piece of information inside a separate box.

---

# 10. Typography

Create a clear typography hierarchy.

Review H1, H2, H3, body, secondary body, captions, labels, metadata, links, button text and table text.

Avoid arbitrary font sizes defined independently on individual pages.

Prefer shared tokens/classes/components.

Pay close attention to line height, font weight, muted text color, readability, long descriptions and truncation.

---

# 11. Spacing

Perform a complete spacing consistency review.

Look for random values such as 13px, 17px, 23px and arbitrary margins when a common spacing system could be used.

Establish or improve a predictable spacing scale.

The goal is not to mechanically make all spacing identical. The goal is for similar relationships to use similar spacing throughout the application.

---

# 12. Design Tokens

Where useful, consolidate visual constants into reusable design tokens / CSS variables.

Example only:

```css
:root {
  --color-primary: ...;
  --color-text: ...;
  --color-text-muted: ...;
  --color-border: ...;
  --color-background: ...;
  --color-surface: ...;

  --radius-sm: ...;
  --radius-md: ...;
  --radius-lg: ...;

  --space-xs: ...;
  --space-sm: ...;
  --space-md: ...;
  --space-lg: ...;
  --space-xl: ...;

  --control-height: ...;
  --page-max-width: ...;
}
```

These exact variables are examples only.

Inspect the existing architecture before deciding how this should be implemented.

Do not introduce a second design-token approach if the application already has a good one.

---

# 13. CSS Architecture

Perform a critical review of the CSS.

Find:

- duplicated declarations
- page-specific copies of shared styles
- conflicting selectors
- excessive specificity
- unnecessary `!important`
- inline styling
- dead styles
- inconsistent class naming
- overly broad global selectors
- magic numbers
- duplicated media queries
- inconsistent responsive rules

Prefer maintainable styling over isolated visual patches.

A fix that improves one screenshot but damages the shared architecture is not acceptable.

---

# 14. TypeScript Review

Perform an application-wide TypeScript quality review.

Look for:

- `any`
- unsafe casts
- duplicate interfaces
- weak API typing
- nullable values handled incorrectly
- overly broad types
- duplicated entity models
- inconsistent naming
- unnecessary type assertions
- missing return types where useful
- poorly typed component props/events

Prefer strong types without making the code excessively verbose.

API models and domain entities should have clear ownership and reuse.

---

# 15. Code Quality

Review:

- duplication
- naming
- complexity
- dead code
- unused components
- unused imports
- unnecessary watchers
- unnecessary computed properties
- side effects
- error handling
- async behavior
- API calls
- loading states
- race conditions
- repeated transformation logic
- utility functions
- hard-coded strings/constants

Run the project's existing TypeScript checks, ESLint, formatting validation, tests and other existing frontend validation.

Do not simply suppress linting errors. Fix root causes where practical.

---

# 16. Accessibility

Review accessibility throughout the frontend.

Check:

- semantic HTML
- heading order
- labels
- button semantics
- link semantics
- keyboard navigation
- focus states
- dialogs
- form error association
- contrast
- meaningful icons
- icon-only controls
- ARIA usage where necessary

Do not add unnecessary ARIA when native HTML semantics already solve the problem.

---

# 17. Hover, Focus and Interaction States

A polished UI must have consistent micro-interactions.

Audit buttons, links, cards, table rows, tabs, dropdown options, menus, clickable list items, form controls and icon buttons.

Each interactive element should have intentional default, hover, focus-visible, active and disabled behavior where applicable.

Avoid inconsistent hover effects for the same component type.

---

# 18. Playwright Is Mandatory

Use Playwright extensively for validating the UI.

Do not rely exclusively on reading the source code.

Open the actual application in the browser and inspect the rendered UI.

Visit all important routes.

At minimum cover the major areas of the Marketplace, including where present:

- landing/home
- browse/search pages
- domain pages
- data products
- data product details/edit pages
- business-context tabs
- data assets
- data asset details
- use cases
- use-case details
- Data Use Contract pages
- DUC requests
- DUC details
- approvals / My Tasks
- activity
- users
- user details
- user administration/edit pages
- technical metadata
- source systems
- source-system details
- administration pages

Also discover additional routes from the router rather than assuming the list above is complete.

---

# 19. Compare Against Reference PNG Designs

The documentation/design folder contains PNG reference designs.

Discover all relevant design PNGs.

Create a mapping between:

APPLICATION ROUTE / COMPONENT
<->
REFERENCE PNG

Where a matching design exists, compare the implementation against it using Playwright screenshots.

Validate details such as:

- overall composition
- navigation
- page width
- page padding
- whitespace
- typography
- heading position
- card sizes
- table density
- borders
- colors
- button placement
- button dimensions
- tabs
- icons
- metadata placement
- alignment
- empty space
- section hierarchy

Do not interpret the PNG only approximately.

Use it as a real visual reference.

---

# 20. Screenshot Comparison Workflow

For pages with reference PNGs:

1. Open the target route using Playwright.
2. Set a deterministic viewport.
3. Wait until the page has completed rendering.
4. Ensure transient loading behavior has finished.
5. Capture a full screenshot.
6. Compare it with the relevant PNG from documentation/design.
7. Identify visual differences.
8. Determine whether the difference is intentional, data-dependent, responsive or an implementation defect.
9. Correct genuine defects.
10. Capture the page again.
11. Recompare it.
12. Repeat until the implementation closely matches the intended design.

Prefer automated visual comparison where practical.

Do not optimize solely for pixel similarity if doing so would introduce brittle CSS or incorrect UX.

---

# 21. Cross-Page Visual Consistency

This is one of the MOST IMPORTANT parts of the assignment.

Do not only compare individual pages with their own PNG.

Compare pages **with each other**.

For example compare:

- Data Product Detail
- Data Asset Detail
- Use Case Detail
- User Detail
- Source System Detail

Check whether they use the same patterns for:

- breadcrumbs
- H1
- description
- metadata
- status
- primary actions
- tab bars
- content width
- section headings
- cards

Similarly compare all browse pages.

Similarly compare all create/edit pages.

Similar pages should look and behave like members of the same page family.

---

# 22. Responsive Review

Do not validate only one desktop resolution.

At minimum validate representative:

- desktop
- narrower desktop/laptop
- tablet-style width

The application is primarily designed for enterprise desktop usage, so do not compromise the desktop experience merely to force everything into a mobile-first pattern.

However, layouts should degrade gracefully at narrower widths.

Look especially for horizontal overflow, broken tabs, overlapping actions, tables, filter sidebars, long titles, form layouts and modal sizing.

---

# 23. States

For important reusable components/pages, review relevant UI states.

Where the application supports them, inspect:

- normal
- hover
- focus
- active
- selected
- loading
- empty
- disabled
- validation error
- API error
- long content
- large datasets

A page that looks excellent only with ideal seed data is not sufficient.

---

# 24. Preserve Functionality

This is primarily an architecture, quality and visual consistency exercise.

Do NOT arbitrarily change business behavior.

In particular, preserve existing workflows around:

- Data Products
- Data Assets
- Business Terms
- Use Cases
- Data Use Contracts
- approvals
- technical metadata
- source systems
- users
- domains
- ownership
- roles and responsibilities

When refactoring components, ensure existing functionality continues to work.

---

# 25. Avoid Over-Engineering

Do not blindly create a component for every `<div>`.

Create shared abstractions when they represent a genuine reusable concept.

Good candidates include:

```text
PageHeader
PageTabs
StatusBadge
SectionHeader
EmptyState
SearchField
FilterPanel
BaseButton
BaseModal
EntityAvatar
EntityLink
FormField
```

These are examples, not mandatory names.

Use the architecture already present in the repository as the starting point.

---

# 26. Remove Visual Drift

Actively identify "visual drift".

Examples:

- three versions of the same gray
- several different border colors
- different button heights
- different card radii
- slightly different tab implementations
- inconsistent content widths
- inconsistent H1 spacing
- different metadata font sizes
- inconsistent icon dimensions
- inconsistent table padding
- inconsistent form controls
- different hover behavior between pages

Consolidate these differences unless there is a deliberate UX reason.

---

# 27. Quality Bar

The final frontend should feel:

- professional
- modern
- calm
- spacious
- coherent
- trustworthy
- enterprise-ready
- visually refined

Avoid:

- excessive boxes
- unnecessary shadows
- excessive border usage
- random colors
- overly dense layouts
- inconsistent spacing
- oversized UI controls
- visual noise

Favor strong information hierarchy and deliberate whitespace.

"Technically correct" is not enough.

The application should look excellent.

---

# 28. Validation After Refactoring

After completing the improvements, run all existing client quality gates.

At minimum, where configured:

```bash
npm run type-check
npm run lint
npm run test
npm run build
```

Use the equivalent repository commands if they differ.

Do not assume success.

Actually execute them and resolve regressions caused by the changes.

Then perform another Playwright pass across the important routes.

---

# 29. Regression Testing With Playwright

After shared components/styles are modified, revisit pages that depend upon them.

For example:

Changing tabs means checking ALL important tabbed pages.

Changing the PageHeader means checking ALL major page categories.

Changing buttons means checking browse pages, detail pages, edit pages, modals and administration views.

Shared component changes must not unexpectedly break other routes.

---

# 30. Final Architectural Cleanup

At the end, review the resulting architecture again.

Ask:

- Are page components easier to understand?
- Is duplication reduced?
- Are shared UX patterns actually shared?
- Are component responsibilities clear?
- Are naming conventions consistent?
- Is the CSS easier to maintain?
- Are TypeScript types stronger?
- Are visual constants centralized where appropriate?
- Did we improve rather than merely move complexity?
- Can future pages easily follow the established patterns?

Fix remaining issues where appropriate.

---

# Required Deliverables

At completion, provide a concise implementation report covering:

## Architecture

- important architectural issues discovered
- important refactorings performed
- components introduced/reused
- CSS/design-system improvements
- TypeScript improvements

## Visual Consistency

Summarize consistency improvements made to:

- layouts
- headers
- buttons
- tabs
- forms
- cards
- tables
- typography
- spacing
- interaction states

## Visual Validation

List:

- routes inspected with Playwright
- PNG references used
- major mismatches found
- major visual corrections made

## Quality Validation

Report the actual results of:

- TypeScript/type checking
- ESLint
- tests
- production build
- Playwright checks

Do not claim that a validation passed unless it was actually executed successfully.

## Remaining Issues

Explicitly list anything that still deserves follow-up.

Do not hide technical debt.

---

# Definition of Done

The work is complete only when:

- major routes have been reviewed;
- Vue architecture has been critically reviewed;
- important duplication has been removed;
- page families use consistent layout patterns;
- headings are consistent;
- button variants are consistent;
- tabs are consistent;
- typography is consistent;
- spacing is consistent;
- cards/tables/forms use consistent patterns;
- hover and focus states are coherent;
- relevant pages were visually validated through Playwright;
- existing PNG designs were actively used as visual references;
- visual consistency was checked across pages, not just page-by-page;
- TypeScript validation passes;
- linting has been executed and relevant issues addressed;
- the application builds successfully;
- important workflows still function;
- the final result looks polished and intentional.

---

# Working Principle

Treat this as if you are carrying out a final frontend architecture and UX quality review before presenting the Data Marketplace to senior stakeholders.

Do not settle for:

> "This works."

Aim for:

> "This looks and behaves like a mature, professionally engineered product."

Be critical.

If something is inconsistent, fix it.

If something is duplicated, determine whether it should be shared.

If something looks mediocre compared with the design references, improve it.

If a shared change introduces visual regressions elsewhere, resolve them before finishing.

Pay attention to the final 10% of details. Alignment, whitespace, typography, hover states, borders, icon sizing, visual hierarchy and consistency are what turn a functional frontend into a stunning one.
