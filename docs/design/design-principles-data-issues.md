# Design principles: Data Issues

Issue navigation, reporting receipts, triage and remediation-planning presentation.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Issue navigation and triage

Data Issue views (All open, Assigned to me, Reported by me and Closed) use the shared page-navigation bar, including its active underline, spacing, hover/focus states and horizontal scrolling on narrow screens. View counts and route selection remain unchanged.

Shared page-navigation counts are plain numbers without borders, circular shapes or filled backgrounds in selected and unselected states. Attention counts retain their semantic text color.

The Data Domain filter uses the same compact searchable tree as Products and Use
Cases. Show only Domains represented by visible issues and their readable ancestor
paths, without adding unrelated catalogue Domains or fabricated counts. Disclosure
and search do not filter results; selecting or clearing a branch immediately applies
its explicit Domain IDs to the list, summaries and export. Preserve the existing
URL state and locked Domain/owner/reporter views. Opening the tree must not apply
normalized draft selections. Filter-option failures remain visible and retryable.

The Data Issue overview hides an empty Remediation actions panel in New and Triage, while retaining load errors and Retry controls. Existing actions remain read-only before planning; Start planning is the Triage entry point for reviewing and adding actions with ownership and target dates. From Planned onward, the panel retains the server-permitted action controls.

During Triage, Start planning is also the single editor for the Accountable owner, priority and target resolution date; the Accountability and Planning panels remain readable summaries without their separate Edit controls. Suggested assignee, problem, analysis and evidence editing remain available under their existing permissions. Severity appears with the assessment in Analysis and acceptance and has a dedicated Edit severity control using the existing scheduling permission. The planning dialog consistently labels the confirmed issue owner Accountable owner. Other lifecycle stages retain their existing editors.

## Report confirmation

- Data Product, Asset (including Data Quality), Business Term, Glossary and Use Case
  reports share a compact bottom-right success receipt, not a full-width banner.
- Lead with a semantic checkmark and “Issue reported”; show the server-confirmed
  Data Domain triage destination next and the complete issue reference as quieter,
  wrapping metadata. Use existing success, surface, typography and spacing tokens
  in both themes.
- Keep the receipt inside narrow viewports and announce its content politely.
  Provide a keyboard-accessible dismiss control without automatically expiring
  the confirmation or changing issue routing.
