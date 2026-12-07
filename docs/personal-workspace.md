# Personal Workspace

[Marketplace guide](README.md) → Personal Workspace

Personal features help you return to useful records and continue work. The marketplace currently combines browser-local preferences, personal activity records and saved server-side requests. These have different persistence and access rules.

## Bookmark a Data Product

Open a [Data Product](data-products.md) and choose **Add to favorites**. The control changes to **Added to favorites**; select it again to remove the bookmark. If saving the preference fails, the page displays an error.

Favourites are stored in the current browser's local storage. They do not synchronise between devices, are not keyed to an individual signed-in account, and can disappear when browser storage is cleared. On a shared browser, do not treat them as a private account-level collection.

The profile menu's **My data products** destination opens the live Data Products catalogue with **Ownership → My data products** selected. It lists products where you are the assigned Data Product Owner, not your favourites or products you have requested access to. The filter applies across all result pages and can be combined with the other catalogue filters. Clear the Ownership filter or select **Clear all** to browse the full catalogue. The same shortcut is available in **All Marketplace sections**. Ownership is metadata, not approved access.

## Return through Recent activity

The home page includes a personal recent-activity preview. Open **Recent activity** for the fuller feed. Recorded event types include items viewed, items opened, additions to favourites and selections from search.

1. Select **Last 7 days**, **Last 30 days**, **Last 90 days** or **All time**.
2. Search the feed or choose an activity-type filter.
3. Page through the matching entries.
4. Follow a record link to reopen available content.

The summary cards reflect your selected date range. The row search and activity-type filter narrow the feed independently, so card totals can differ from the number of visible rows. Counts represent recorded events, not necessarily distinct records or people.

Activity is not a complete audit of every possible action. In particular, a browser-local favourite is not proof that a corresponding server activity event was recorded. An empty feed means no matching activity was returned; it does not establish that you have never used the marketplace.

The personal feed is scoped to the signed-in user. Old entries do not grant permanent access to a record, and their links can become unavailable if content changes or permissions are removed. The feed is not a substitute for approval decisions, term revision records or scan history.

## Keep requests and decisions separate

[My Requests](my-requests.md) contains your submitted contracts. [My Tasks](my-tasks.md) contains pending product approvals assigned to you. Both are server-backed business workflows, separate from bookmarks and demonstration saved cards.

A favourite does not submit a request. Viewing a record does not approve it. Use the contract workflow whenever you need a recorded decision for a particular business use.

## Appearance and conversations

Choose **Appearance** in the profile menu to choose Light, Dark or System appearance. Like favourites, this preference is local to the browser.

[Agent conversation history](agentic-chat.md#conversation-history-and-stopping) is stored for its signed-in conversation owner. Restoring a conversation and deleting one follow the chat's own rules; clearing browser preferences does not constitute deletion of saved conversations.

Local and OpenID sign-in use the same marketplace session rules. Sign-out ends the account's marketplace sessions, while Microsoft or Google sessions remain active. See [OpenID session behaviour](oidc-authentication.md#sessions-and-signing-out).

See [Getting Started](getting-started.md) for sign-in and sign-out, or [Troubleshooting](troubleshooting.md) when expected personal information is missing.
