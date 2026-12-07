# Business Values

A Business Value is a benefit belonging to a Use Case. On Use Case Details, the compact card above Related information shows benefits, estimates and impact. Recurring estimates include their period; one-off estimates are labelled explicitly. Qualitative benefits have no numeric estimate. Estimates are not verified business results.

Readers can inspect saved benefits. In public access mode, anonymous visitors can read a Use Case's saved benefits through `GET /api/public/use-cases/{id}/business-values`. This endpoint checks the parent Use Case's public visibility, returns the same benefit fields and ID ordering as authenticated reads, and returns 404 for a missing parent or an empty list for an existing parent with no benefits. Private deployments still require sign-in.

Existing Use Case editors in the exact Data Domain can add, edit, delete and request suggestions. These operations remain authenticated; public reads grant no editing or AI-generation authority. Named Use Case ownership alone does not grant editing authority. Deletion is confirmed inside the same popup. Edit and delete requests use the last-read row version; a conflicting edit can reload the current benefit for review.

## Reviewed AI suggestions

Propose with AI opens the same popup and focuses the four-line prompt. Suggest with AI returns up to five transient proposals. Select a proposal to fill the form, review or change its attributes, then explicitly choose Add benefit. Closing, cancelling, selecting or generating suggestions never saves a benefit. Additional requests retain saved benefits and the unsaved form. Accepted suggestions use `AI_GENERATED`; new manual benefits use `MANUAL`. Editing preserves their provenance.

The authenticated `POST /use-cases/{id}/business-values/suggest` endpoint accepts `{"prompt":"Suggest business benefits based on this use case."}`. It uses the existing configured Agents SDK model, disabled tracing/provider storage, bounded generation capacity, timeout and expensive-request throttle. Context comes from the authorized Use Case name, description, objective, Data Domain, curated and contract-related products, and existing benefits. Authentication/context reads finish before provider work; permissions and current benefits are rechecked before delivery. No conversation or Business Value is created by generation. Temporary generation-capacity leases use the existing shared infrastructure.

Output is validated with the existing benefit rules, limits proposals to five, and suppresses duplicate or substantially similar names against current benefits and earlier proposals. The model also receives instructions against semantic overlap. Quantitative proposals need an exact amount/unit quote from Use Case or product context; unsupported measurements become qualitative with an explicit evidence limitation. Estimates serialize as exact decimal strings, including scientific-notation normalization. LLM credentials remain on the server.

Provider/schema failures return sanitized 502 errors, timeout 504, unavailable/busy provider 503 and exhausted shared capacity 429. Invalid author input returns 422. Authentication, scope and missing-parent checks preserve existing 401/403/404 behavior. The UI retains unsaved input and exposes retry states.

## Review benefits on a Use Case

Open **Use Case Details** and select the Business Value card to review the
saved benefits. If you have edit authority, use the same form to enter a
benefit manually or review a suggestion before saving.

![Business Value popup with saved benefits and the edit form](screenshots/business-value-popup.png)

![AI suggestions and a benefit ready for review](screenshots/business-value-ai-suggestions.png)
