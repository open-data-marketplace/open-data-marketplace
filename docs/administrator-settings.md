# Administrator Settings

[Marketplace guide](README.md) → Administrator Settings

Sign in as an Administrator, open the profile dropdown in the navigation bar and
choose **Settings**. The dialog opens on **Overview**, with a short introduction
and clickable cards explaining each tool. Choose a card or a navigation option to
open that section without closing Settings. Navigation stays on the left; on a narrow screen it sits
above the selected section. Use the close button to return to the marketplace.
Scroll within Settings to reach the lower content. The header and close button
remain visible, including on short or narrow screens.

![Settings Overview introducing the available administrator tools.](screenshots/settings-overview.png)

## Choose a section

| Settings option | What it provides |
| --- | --- |
| **Overview** | Start here for an introduction and shortcuts to each Settings section. |
| **External agents** | Manage external-agent identities, allowed tools and credentials. Generate temporary or permanent tokens, configure access, rotate credentials, change expiry, revoke tokens and clean up inactive entries. See [external agent credentials](mcp.md#external-agent-credentials). |
| **Semantic services** | Check the standalone indexing worker's live status, Qwen model configuration and indexed counts for Data Products, Use Cases and Business Terms. Available Start controls use the configured services. See [semantic service administration](semantic-indexing.md#administrator-settings). |
| **Domain statistics** | Review user, Data Product, Use Case, glossary, Business Term and Data Use Contract counts across domains. Use **Refresh statistics** to update the overview. See [the operations runbook](operations-runbook.md#inspect-domain-statistics). |
| **Audit log** | Review successful catalogue changes by people and external agents, including timestamps, actions and affected records. See [the audit view](audit-and-retention.md#administrator-audit-view). |
| **MCP log** | Review recorded MCP tool calls by people and external agents, including successful, denied and failed calls. Follow the steps below. |

## View and filter the MCP log

Choose **MCP log** in the Settings dialog. The newest calls appear first, ordered
by timestamp descending, with receipt ID descending when timestamps match. Each
page shows up to **100 entries**. Timestamps use your browser's local timezone,
which is displayed above the table.

![Administrator Settings showing the MCP log, filters, pagination and recorded tool calls.](screenshots/mcp-log-settings.png)

_Desktop view with the log filtered to **External agents**, showing synthetic
Demo agent records. Names, counts and results depend on your environment._

Each entry shows the timestamp, tool name and optional action, the recorded
username/email or agent name/ID, and the result. **Succeeded**, **Denied** and
**Failed** badges appear alongside the HTTP status and execution time in
milliseconds. Expand **View call details** to see the correlation ID, receipt ID
and recorded Domain ID, where available.

1. Select **Filters** to open the filter controls.
2. Choose an **Outcome** and **Caller type**, or keep their default values to
   include all outcomes and callers.
3. Enter a username, email, agent name or exact numeric Agent ID in **User or
   agent**. Optionally enter part of a tool name in **Tool name**.
4. Select **Apply filters**, or press Enter in either search field. The results
   return to page one. Filters combine, so each entry must match every supplied
   criterion. Text searches ignore letter case and treat wildcard characters
   literally.
5. Use **Next**, **Previous** or a page number to browse the matching entries.
   The active filters remain applied across pages.

Use **Reset** to clear all filters and return to the newest entries. Use
**Refresh log** to reload the current page with the applied filters. An empty
result means no entries match; adjust or reset the filters. If loading fails,
use **Retry MCP log**.

The MCP log preserves the caller names and emails recorded when each call
occurred. It excludes prompts, arguments, credential secrets and tool results.
Reading the log does not modify it or create another invocation receipt.

The **Audit log** follows the same filtering and pagination pattern, with an
action filter for Create, Update or Delete. Its names and emails reflect current
profiles, while the MCP log shows recorded identity snapshots. Use the Audit log
to inspect successful changes and the MCP log to inspect tool-call outcomes.

See [the MCP log API reference](mcp.md#administrator-mcp-log) for the administrator
endpoint and query parameters.
