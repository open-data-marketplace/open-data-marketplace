# Design principles: Authentication

Dedicated sign-in composition and supported authentication controls.

Read the [design philosophy](design.md) and [shared principles](design-principles.md) first. Shared typography, theme roles, accessibility and responsive rules apply throughout. Dimensions from original mockups describe proportions; use existing tokens and shared controls. Display only implemented, authorized capabilities and real API data.

## Sign-in composition

Sign-in uses a dedicated split composition, approximately 46% photographic brand panel and 54% pale form canvas. The left panel contains approved brand identity and readable messaging. The right holds a white bordered form card roughly 480–520px wide with generous padding.

Fields have visible labels and consistent icons. Password visibility, keep-signed-in, recovery, and secondary sign-in appear only when supported. The primary submit uses the filled primary-action treatment. Microsoft branding uses approved assets when that provider is implemented. Support and legal links remain quiet but readable.

Expired-session recovery uses a near-even split, with the session-reset action and
helper text aligned above the form card as one responsive composition. A warm alert
emphasizes signing in with the same account to preserve the current page and unsaved
changes. Public session clearing remains a secondary, restrained destructive action;
its loading, failure and retry states stay visible without submitting the sign-in form.

## Narrow screens

Prioritize the form in a single column and reduce decorative imagery. Keep labels, recovery actions and supported secondary sign-in readable without horizontal overflow.

## Related documentation

See [installation](../installation.md) and [OIDC authentication](../oidc-authentication.md) for configured authentication behavior.
