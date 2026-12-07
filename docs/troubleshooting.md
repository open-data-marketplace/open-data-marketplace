# Troubleshooting and Common Questions

[Marketplace guide](README.md) → Troubleshooting

Start with the page's current message, your signed-in identity and the exact record involved. A hidden action, an empty result and a loading failure have different causes. The checks below describe current application behaviour and who can help resolve it.

## Local installation and startup

On Ubuntu and macOS, start with the [guided installation](installation.md#guided-first-install-ubuntu-and-macos). Run commands from the repository root. For an existing setup, `bash scripts/first-install.sh --check` checks prerequisites, configuration, database access, migration revision and installed client packages without installing, migrating or starting services.

| Installer message or situation | Next step |
| --- | --- |
| Prerequisite unavailable on PATH | The tool may already be installed through a version manager. Open your normal terminal, activate its environment and rerun before installing anything. Automated shells may have a different PATH. |
| NVM default cannot be activated or Node version is unsupported | The installer tries an existing NVM default when Node/npm are unavailable or unsupported. Run `nvm use` in your normal terminal to select an installed supported version, then rerun there. If none is installed, Node 24 LTS, version 24.15.0 or newer, is the documented setup route. The script does not download Node. |
| Python or npm package installation fails | Check interpreter availability, registry access and certificate trust. For a managed environment with interpreter downloads disabled, make Python 3.12 available to uv. If the Python dependencies are already provisioned, use `--skip-python-install`. [Server setup](installation.md#server-setup) |
| No interactive terminal and no `server/.env` | Run the script directly in Terminal, or create the configuration using [Server Setup](installation.md#server-setup) before rerunning. |
| Missing setting or invalid encryption key | Edit `server/.env` as directed. For an existing installation, restore its original encryption key; replacing it can make saved credentials unreadable. |
| Conflicting shell overrides | Unset only the variables named by the installer in the current terminal, then rerun. For example, use `unset DB_NAME` if it names `DB_NAME`. Unset `PYTHON_DOTENV_DISABLED` or the legacy `DOTENV_DISABLED` flag if reported. |
| Configuration file permissions are too broad | Run `chmod 600 server/.env`, then rerun the installer. |
| Production mode or remote database rejected | Use a local development configuration with `ENV=DEVELOPMENT`. Follow [Deployment](deployment.md) for hosted installations. |
| PostgreSQL connection fails | Start PostgreSQL 16+, [create the database and role](installation.md#postgresql), and verify the host, port (normally 5432), database, username and password in `server/.env`. Explicit old `DB_PORT=3306` values must be changed. |
| Database migration check fails | Check the reported migration error. The normal installer applies pending migrations; `--check` only checks them. Back up existing local data before rerunning the normal installer. |
| Migration fails with a value-too-long error for `version_num` | Alembic revision IDs must fit its 32-character version column. Correct an unapplied migration's ID before retrying. PostgreSQL migration DDL is transactional; inspect the reported failure and current revision before retrying. Never stamp an unverified schema. |
| A selected port is busy | Leave the existing service running and choose alternate ports. For example, run `bash scripts/first-install.sh --api-port 18000 --client-port 18080`. The installer aligns the API target and prints the resulting URLs. |
| API, client or proxy does not become ready | Inspect `api.log` and `client.log` in the private temporary directory printed by the script. Correct the reported startup failure and rerun. Review logs for sensitive details before sharing them. |
| Application stops after closing Terminal | Keep the installer terminal open while using the application. Ctrl+C stops both servers. `--smoke-test` deliberately stops them after checking startup. |
| AI answers or discovered metadata are unavailable after setup | Configure [AI and semantic services](semantic-indexing.md), [metadata workers](operations-runbook.md) and optional [demo data](installation.md#database-migrations-and-demo-data) separately. The installer validates basic application connectivity. |

## Permissions and account changes

| Situation                               | Check and next step                                                                                                                                                                                                                    |
| --------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Sign-in fails                           | Use the method associated with your account. Local passwords apply only to local accounts and permitted modes; externally authenticated accounts use Microsoft or Google. Contact the appropriate administrator for password recovery. |
| A management destination is missing     | Check the platform role. User administration and Technical Metadata require Administrator access.                                                                                                                                      |
| I own a product but cannot edit it      | Named ownership does not grant domain editing authority. Check responsibility in the product's exact domain.                                                                                                                           |
| I can draft but cannot publish a term   | Publication requires the appropriate Lead, Data Domain Owner or administrator authority.                                                                                                                                               |
| A parent-domain role does not work here | Responsibilities do not automatically extend to child domains. Check the content's actual domain.                                                                                                                                      |
| A user cannot be deleted                | Resolve retained ownership and references. Administrators cannot delete themselves.                                                                                                                                                    |
| Saving reports a conflict               | Refresh the current record and inspect what changed before retrying. Do not assume a completed action was rolled back solely because the next screen failed.                                                                           |

See [Roles and Responsibilities](roles-and-responsibilities.md) and [User Administration](user-administration.md). An application operator can diagnose a service error; assigning a business responsibility remains a governance decision.

## OpenID Connect sign-in

| Situation                                                       | Check and next step                                                                                                                                                   |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The local password form is missing                              | OpenID-only mode deliberately hides it and disables the local login and registration APIs. Use the configured provider button.                                        |
| The provider button is missing                                  | Check whether the deployment is Local-only or its provider metadata failed to load. Use the page's retry control and ask the operator to check configuration.         |
| The provider recognises me but the marketplace denies access    | Check marketplace suspension, automatic-provisioning policy and the existence of a stable provider identity. Provider access is not itself marketplace access.        |
| Provider sign-in creates another account with the same email    | Email is profile information, not a linking key. Ask the administrator to review the actual identity and assignments; do not assume existing content was transferred. |
| Sign-in expires, is cancelled or reports a generic failure      | Start a fresh sign-in from the marketplace. The browser-bound attempt expires after ten minutes and is single-use. Keep the same configured hostname.                 |
| The provider reports a redirect mismatch                        | The operator must match the exact callback scheme, hostname, port and path registered with the provider.                                                              |
| Sign-out is followed by sign-in without another password prompt | Marketplace sign-out leaves the provider session active. This is separate from the marketplace's account-wide session revocation.                                     |
| A profile edit changes back at sign-in                          | Profile synchronisation can refresh available names and email from the provider. Correct the authoritative profile or review the sync policy.                         |

See [OpenID Connect and Single Sign-On](oidc-authentication.md) for user behaviour and the [operator checks](operations-runbook.md#operate-openid-connect-sign-in). Do not include provider callback query strings, tokens, cookies or client secrets in a support report.

## Search and agent answers

If global search returns no matches, clear filters and try a known name or shorter wording. Check the content category and glossary visibility. Do not assume global keyword search and the agent's semantic retrieval produce the same ranking or support every same category.

If a newly published record is missing from semantic answers, allow for asynchronous indexing and check eligibility. An operator can inspect queued jobs and model or vector-service availability. Editing a record does not immediately prove its derived vectors are current.

When an agent response is incomplete, inspect its cited sources and displayed status, refine the question, or use catalogue search directly. Sources must still be accessible when opened. An answer is not a permission grant or proof of complete catalogue coverage.

See [Search and Discovery](search-and-discovery.md), [Ask the Agent](agentic-chat.md#when-discovery-cannot-complete) and [Semantic Indexing and Retrieval](semantic-indexing.md).

## Requests and approvals

| Situation                                                | Explanation and next step                                                                                                                            |
| -------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| I cannot find a submitted request                        | Clear My requests filters and check the saved contract reference. A failed confirmation load can follow a successful submission.                     |
| My task queue is empty                                   | Clear filters and check the approval owner captured at submission. Current product ownership does not reassign old tasks.                            |
| Another owner approved but the contract is still Pending | Each included product needs its own approval.                                                                                                        |
| The contract is Rejected despite other approvals         | One rejected product keeps the overall contract Rejected. Review the reason and discuss a correctly scoped new request if necessary.                 |
| The decision dialog is stale                             | Another permitted actor may have completed the approval. Refresh; completed decisions cannot be overwritten.                                         |
| My contract is Approved but the source denies access     | Approval records governed use. Coordinate technical access in the source platform separately.                                                        |
| I cannot edit or cancel a contract                       | The current page has no editing or cancellation control. Supported API updates are limited to specified fields while every approval remains pending. |

Follow [My Requests](my-requests.md), [My Tasks](my-tasks.md) and [Data Use Contracts](data-use-contracts.md).

## Source discovery and lineage

A successful connection test does not perform a scan. The API starts and supervises the metadata worker by default; continuous workers include a scheduler thread, so no separate scheduler process is required. Scheduled scans also need a saved enabled schedule. Ask the operator to inspect worker availability and scheduler-role logs when work remains queued or due scans do not appear. Externally supervised deployments can disable automatic worker startup.

If a scan fails, inspect its stored outcome and safe diagnostics before starting another. A failed or incomplete scan does not establish that unseen objects were deleted. **Missing** is a reconciliation result, while **Archived** is a catalogue state; neither alone proves that the underlying data was removed.

If lineage is empty, check the chosen Asset, table or column level, direction and requested depth. The catalogue may contain structural relationships without recorded `data_flow` edges. Table-level exploration does not infer table dependencies from column edges. A truncated graph is incomplete; a requested three-hop depth does not guarantee three hops exist.

See [Source Systems](source-systems.md), [Data Assets](data-assets.md) and [Technical Lineage](technical-lineage.md).

## Taxonomy import

A syntax error requires correcting the Turtle file. A mapping conflict requires resolving references or incompatible policy choices. Unsupported statements can generate warnings and be skipped. Review the actual import plan rather than treating every warning as a failure.

Changing a file or options invalidates the earlier preview. If the catalogue changed or import reports a stale preview, validate again. New terms and assertions remain drafts after a successful import; publication is a separate review step.

See [Importing Taxonomies](taxonomy-import.md).

## Favourites, history and external assistants

Favourites and appearance preferences are browser-local. They do not synchronise across devices, and My products is not currently a complete listing of live favourites. Personal activity is a recorded feed, not a complete audit. See [Personal Workspace](personal-workspace.md).

An MCP client must authenticate tool execution with the current application session. Successful protocol discovery alone does not prove authenticated reads work. No protocol resources or templates are currently registered; use the advertised tools. The current registry includes seven discovery tools and one governed access-request tool. See [MCP Support and Discovery](mcp.md).

## Provide a useful support report

Record the page or record reference, time, expected action, displayed message and whether retrying changed the result. Include an available correlation or reference identifier. Explain which domain or owner assignment you expected to apply.

Share only the information needed to diagnose the issue. Session cookies, passwords, model-provider credentials and source connection secrets do not belong in a support message. Operators can follow the [Operations Runbook](operations-runbook.md) for service-level investigation.
