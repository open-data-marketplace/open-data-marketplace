# Open Data Marketplace MCP Agent Demo

A standalone external agent: Streamlit → authenticated Marketplace MCP → OpenAI
Agents SDK. It imports no Marketplace services and accesses no database.

## Run locally

Requires Python 3.12, uv, a running Marketplace API, an administrator-issued,
enabled/configured agent token, and either a public OpenAI or Azure OpenAI
API key with tool-calling model access.

From the repository root:

```bash
cd demo
uv venv --python 3.12
uv pip sync --require-hashes --only-binary=:all: --python .venv/bin/python requirements.lock.txt
cp -n .env.example .env
# Edit demo/.env using one of the provider configurations below.
chmod 600 .env
.venv/bin/streamlit run app.py
```

Run from `demo/` so `.streamlit/config.toml` applies. Open
http://127.0.0.1:8500. Streamlit watches saved files for changes.
Actual model access can only be verified with a valid provider key.
Credentials are independent:
generation key in the process environment or ignored `demo/.env`; Marketplace URL and
MCP token exclusively in the UI. No automatic MCP connection occurs.

The runtime lock pins all transitive packages and checks their download hashes.
When changing the direct dependencies, regenerate the lock from the repository root
and review the resulting versions before committing it.

```bash
uv pip compile --universal --python-version 3.12 --generate-hashes --no-header --no-annotate --output-file demo/requirements.lock.txt demo/requirements.txt
```

### Mode 1: public OpenAI

Set these values in the demo's own `.env`:

```dotenv
MARKETPLACE_AGENT_PROVIDER=openai
OPENAI_API_KEY=<your-public-OpenAI-key>
OPENAI_MODEL=gpt-5.4-mini
MARKETPLACE_AGENT_MAX_RETRIES=2
```

This is the default mode when `MARKETPLACE_AGENT_PROVIDER` is omitted. Use a model
available to your account that supports Responses API tool calling and streaming.

### Mode 2: Azure OpenAI

Obtain the endpoint, deployment name, and API key from your Azure OpenAI resource.
Configure:

```dotenv
MARKETPLACE_AGENT_PROVIDER=azure_openai
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com
AZURE_OPENAI_API_KEY=<your-azure-openai-api-key>
AZURE_OPENAI_MODEL=gpt-5.1
AZURE_OPENAI_API_VERSION=2025-04-01-preview
MARKETPLACE_AGENT_MAX_RETRIES=2
```

Supply the resource endpoint or gateway root, without `/openai`, deployment paths
or query parameters. The adapter uses Azure Chat Completions, deployment routing,
`api-key` authentication and `max_completion_tokens` for GPT-5 compatibility.
OAuth bearer tokens and client secrets are not supported as API keys.
Keep TLS verification enabled and use approved corporate CA trust.

The standalone adapters in `providers.py` import no Marketplace services.
They keep the MCP workflow provider-agnostic. Provider keys/models are separate,
with no automatic fallback. Both key and model must be set for the selected mode.
The demo does not read `server/.env`; configure `demo/.env` separately.
Restart Streamlit after changing provider settings; exported environment variables
take precedence over the file.

Retries are configurable from 0 to 5, default two after the initial attempt.
The SDK retries 429, transient connections, 408/409 and 5xx with retry headers
and backoff, inside the existing 120-second turn deadline.

Start an already configured Marketplace development API in a separate terminal:

```bash
cd server
uv run uvicorn app.main:app --reload
```

Follow the [server setup](../server/README.md) for MySQL, environment configuration
and migrations. This demo does not provision Marketplace infrastructure.

## Try different permissions

1. In Marketplace, an administrator opens **Settings → Server settings → External
   agents**. Create/configure an enabled agent with one domain, a domain role and
   explicit metadata tool grants. Copy its token when displayed once.
2. Enter the actual Streamable HTTP endpoint (default
   `http://127.0.0.1:8000/mcp/`; deployments can change `MCP_PATH`) and Token A.
3. Click **Connect**. Inspect **Available MCP Tools**, including descriptions and
   input schemas, then ask “Find data products related to customer retention.”
4. Inspect actual tool names/outcomes in **Agent Activity** and the streamed answer.
   Ask “Are there existing Use Cases related to those products?”
5. Disconnect, paste Token B with different domain/grants, reconnect, and ask the
   same question. All previous history, schemas and receipts are cleared. Editing
   either credential field also invalidates the previous connection.

Marketplace advertises only the tools granted to the connecting agent token.
`tools/list` authenticates the token, so an inactive token fails at Connect. Each
`tools/call` validates the Bearer token (SHA-256 digest, active expiry/revocation,
enabled/configured independent identity), checks explicit tool grants and role,
and scopes SQL reads to the exact assigned domain before counts/pagination and
relationship expansion. Issuer administrator rights are never inherited.
Auth failures inside tools are sanitized MCP error results, often over HTTP
200. The mounted transport root needs the trailing `/`: the local application returns
405 for POST `/mcp` and initializes successfully at `/mcp/`.
The server obscures missing versus forbidden entities; the demo cannot always
distinguish them. A denied tool call fails only that question; the connection,
token and conversation are kept. Only an authentication failure clears them.

All granted tools are displayed. Agent execution uses the reviewed read-tool names
with `readOnlyHint=true`, plus `data_product_execute_access_request` for preparation. The model
cannot submit, even if it supplies `confirmed=true`. The demo displays the actual saved
review and submits through MCP only when a person clicks **Confirm and submit request**.
The same saved key is retained for safe retries after uncertain responses.
Unexpected tools are excluded. This policy does not grant server permissions. Scope identity is not
exposed by an MCP introspection capability, so no role/domain claim is invented.
Search tools currently perform catalogue keyword matching, not hybrid retrieval.
See the [MCP contract](../docs/mcp.md).

## Lifecycle and privacy

Each operation opens and closes its own SDK MCP session on a single event loop.
No SDK clients, background tasks or event loops survive a Streamlit rerun. Each
question rediscovers tools and uses current credentials. Disconnect clears the
in-memory credential and masked widget. Nothing is persisted to disk or browser
storage by the demo. Streamlit transmits widget values to its Python process:
use locally; remote hosting requires HTTPS and access control.

Loopback HTTP(S) is allowed. Remote endpoints require an exact HTTPS origin in
`DEMO_TRUSTED_MCP_ORIGINS`, e.g. `https://marketplace.example:8443` (comma-separated).
Only add origins controlled by a trusted operator: that operator is responsible
for their DNS/network routing, including any private deployment addresses.
Alternatively, explicitly opt in to trusting **any HTTPS origin**:

```dotenv
DEMO_TRUSTED_MCP_ORIGINS=*
```

This disables the host allowlist, including for private network destinations.
Only connect to servers you trust: the entered server receives your MCP token.
Partial host wildcards such as `https://*.example.com` are not supported.
HTTP LAN addresses, userinfo, query strings, fragments and redirects remain
rejected even with `*`. TLS verification stays enabled; MCP ignores environment
proxy settings. Restart Streamlit after changing this setting; exported environment
variables take precedence over the demo's `.env`.

Tool metadata/results and questions are sent to the selected generation provider.
The MCP token is only an HTTP header to Marketplace; known credentials are redacted
from questions, discovered schemas and tool results. SDK tracing is disabled per
run and model storage is disabled. Arguments/results are absent from activity and
SDK network diagnostics are suppressed. No third-party tracing is configured.

Only six completed question/answer pairs are retained in session memory (not raw
tool transcripts). Source names/IDs/links in answers support follow-up questions.
Each question has a 120-second deadline, eight model turns, at most eight tool calls,
30-second MCP operation timeout, 1,600 output tokens per model response and a
12,000-character answer limit. Questions are limited to 4,000 characters. Failed
turns are not retained. A transport/authentication failure clears the connection
and conversation; reconnect to retry. Permission changes within the same token are
checked on each call by Marketplace; reconnect after changing grants to clear
previous conversation context too.

MCP connection setup, discovery and tool requests allow three total attempts
(the first request and two retries) before reporting a failure. Authentication
and explicit demo errors are reported immediately. The existing operation and
question deadlines still apply, so a timeout may end the retries early.

The layout adapts the Ask the Agent reference using Marketplace's Segoe UI stack,
forest green `#185c3a`, orange `#f39200`, pale green message surfaces, neutral canvas,
subtle borders and 12px cards from `client/src/styles/tokens.css` and `themes.css`.
Use Streamlit’s Settings menu to select the configured light/dark themes.
A compact connection form replaces conversation navigation; the rail shows tools
and receipts. It intentionally does not reproduce result cards or internal chat
features unsupported by this tiny external client.

## Troubleshooting

- **Connection refused / timeout:** check the API process and exact configured MCP
  path, including its trailing slash; no Vue dev server is needed. Redirects are
  rejected: enter the final URL.
- **401 / Authentication failed / Connection expired:** token may be revoked,
  expired, disabled or missing domain/role configuration. Reconnect with an active
  token. Marketplace does not distinguish these cases to callers.
- **403 / tool failure / entity not visible:** check explicit tool grants and domain
  assignment, as well as tool input schema. An empty authorized result is valid.
- **No tools:** inspect server configuration. No reviewed read-only tools means
  the agent cannot run; visible tools may still lack execution grants.
- **Missing generation configuration:** set the selected provider's key and model,
  plus the Azure endpoint when applicable, then restart.
- **Provider failure, rate limit or unsupported model:** check model access, API key,
  quota and network connectivity; retry later. Raw provider exceptions are hidden.

## Tests (no credentials or database)

```bash
cd demo
uv pip install --python .venv/bin/python pytest ruff pyright
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright --pythonpath .venv/bin/python agent.py app.py providers.py
.venv/bin/pytest -q
```

Tests cover fake MCP/runner boundaries and Streamlit reruns, plus the real Agents
SDK runner and Streamable HTTP lifecycle against a synthetic loopback MCP fixture.
They do not prove production token authorization or a paid OpenAI response. For a live smoke
check, use your own authorized local server/token, connect, ask a question with a
valid OpenAI key, and verify a tool receipt plus grounded answer. Repeat with a
restricted token. Never use production credentials in automated tests.

## Request access through MCP

Apply server migrations through `0072_agent_access_requests`. In External agents settings,
explicitly enable `data_product_search`, `use_case_search`,
`data_product_execute_access_request.prepare`, `data_product_execute_access_request.submit`, and optionally
`data_product_list_access_requests`. Preparation and submission stay within the assigned domain.

Ask the agent to find a Data Product and request it for an existing Use Case. Supply
purpose, justification, start date, and optional end date. Inspect the returned product,
Use Case, approval owner, purpose and dates, then select **Confirm and submit request**.
The receipt identifies the submitted DUC; it is awaiting owner approval and does not
provision access. **Dismiss review** clears the local pending review without submitting.
The product owner signs in to Marketplace and opens **My tasks** to review the request,
which shows an agent icon in a circle beside the independent agent name.
