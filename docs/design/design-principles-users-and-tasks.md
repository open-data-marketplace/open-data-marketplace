# Design principles: Users and tasks

Profile sections, scoped issue collections and assigned approval decisions.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## User detail sections

- Keep the user identity hero visible when switching sections. Overview shows
  About, domain responsibilities and all non-empty ownership previews.
- Roles & responsibilities and each ownership tab show only their corresponding
  section, at full content width. Switching back to Overview restores the summary.
- Use accessible tabs with selected state, associated panel semantics, arrow keys,
  Home and End. Omit tabs for empty responsibilities and ownership collections.
- Preserve the existing View all collection routes and server-side pagination.
  Those routes show only the selected complete collection, without duplicate
  previews; switching tabs and back retains the loaded collection page.
- Signed-in visitors also see Data issues at `#users/<id>/data-issues`.
  Keep the user hero and reuse the My issues list, counts, sorting, pagination,
  export and right-side filters without a second hero. Like My issues, this
  collection means issues reported by the person, not issues assigned to them.
  Send the route user's fixed `reporter_id` to the existing list, summary and
  export APIs; show Reported by as locked. Filter query parameters survive refresh,
  reset never removes the reporter scope, and changing users clears old results
  while the new collection loads. Anonymous visitors must sign in for this tab.

## My tasks approval queue

- Keep the existing shell and replace only the top My products shortcut with
  My tasks. Use one row per assigned approval association, not per contract.
- Use three accurate summary cards, a server-backed search/domain/sort toolbar,
  a compact internally scrollable table and concise role/mechanics guidance.
  Stack summary cards, filters and guidance on narrow screens.
- Days pending is a neutral UTC calendar-day age, not an implied SLA. Approved
  and rejected summaries explicitly say all time. Do not invent policy links.
- Review purpose and justification in the native confirmation dialog. Trap focus,
  initially focus Cancel, restore the trigger after cancellation, and focus the
  page heading after refreshing a completed task. Require a nonblank rejection
  reason; reserve destructive styling for the final rejection action.
- Disable duplicate decisions, surface authorization errors in the dialog, and
  refresh stale tasks with explicit conflict feedback rather than retrying them.

## Related documentation

See [user administration](../user-administration.md), [directory pagination](../user-directory-pagination.md) and [My tasks](../my-tasks.md) for current authorization, pagination and decision contracts.
