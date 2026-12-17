# Marketplace MCP Agent Demo

[Marketplace guide](README.md) → [MCP Support and Discovery](mcp.md) → Agent Demo

The standalone demo shows how an external AI agent can discover Marketplace metadata and request Data Product access through MCP. Its Streamlit interface connects to Marketplace with an External agent token, and the OpenAI Agents SDK selects tools and generates an answer from their results. The demo runs separately from the built-in **Ask the Agent** experience and retrieves catalogue data exclusively through MCP.

![Marketplace MCP Agent demo illustration showing the disconnected workspace, connection form, chat area and tools panel.](screenshots/marketplace-mcp-agent-demo.png)

_Replacement capture from 27 October 2026 at a desktop viewport of 1536 × 1100 in the light theme. It shows the redesigned demo workspace in a disconnected state, with a blank token field and no active tool executions. This replacement does not preserve the historical 22 October live MCP transcript shown in earlier revisions._

## Before you start

You need Python 3.12, uv, a configured Marketplace development server, a public OpenAI or Azure OpenAI API key with access to a tool-calling model, and a valid Marketplace External agent token. Follow [Installation and Local Development](installation.md) for Marketplace's database, environment and migration setup. The demo does not provision that infrastructure.

An administrator creates the MCP credential in **Settings → Server settings → External agents**:

1. Give the agent a name and description, select its domain, choose **Reader**, and enable the agent.
2. Explicitly grant `data_product_search` for the search in this guide. Add `data_product_get` to inspect a result. For related Use Case questions, grant the relevant read tools, such as `use_case_search` and `data_management_list_related_entities`. Every role starts with no selected permissions.
3. Select **Register agent**. Registration creates a stable identity without credentials. On the saved registration, select **Generate credential**, choose an expiry appropriate for the demonstration and copy the token when it is shown once. Existing secrets cannot be recovered from their stored hashes.

Use **Developer portal → MCP reference** for current registered tool names, JSON Schemas,
grant prerequisites, supported callers and domain restrictions. The reference is generated
from the backend registry; it does not execute tools or reveal a caller's credentials.

The OpenAI API key and the Marketplace MCP token serve different purposes. Keep the OpenAI key in the demo's process configuration; enter the Marketplace token in the UI.

## Install and configure the demo

From the repository root:

```bash
cd demo
uv venv --python 3.12
uv pip sync --require-hashes --only-binary=:all: --python .venv/bin/python requirements.lock.txt
cp -n .env.example .env
```

Create `.env` only if you do not already have a configured local file. Set these values in `demo/.env`, which is ignored by Git:

```dotenv
MARKETPLACE_AGENT_PROVIDER=openai
OPENAI_API_KEY=<your OpenAI API key>
OPENAI_MODEL=gpt-5.4-mini
MARKETPLACE_AGENT_MAX_RETRIES=2
```

`gpt-5.4-mini` was used for the historical 22 October live run documented in this guide. Use a model available to your OpenAI account that supports the Responses API tool-calling workflow. The demo reads its own configuration; it does not automatically load `server/.env`. Restart the demo after changing the key or model.

For **Azure mode**, use the endpoint and API key for your Azure OpenAI resource:

```dotenv
MARKETPLACE_AGENT_PROVIDER=azure_openai
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com
AZURE_OPENAI_API_KEY=<your-azure-openai-api-key>
AZURE_OPENAI_MODEL=gpt-5.1
AZURE_OPENAI_API_VERSION=2025-04-01-preview
MARKETPLACE_AGENT_MAX_RETRIES=2
```

Use the resource endpoint or gateway root. Do not append deployment paths or
`/openai`. The adapter handles Azure Chat Completions, API-key authentication and
GPT-5 completion-token limits; the MCP tools and their authorization are unchanged.
There is no automatic credential fallback between modes. OAuth is not implemented.
Retries (0–5) respect provider retry headers and backoff within the turn deadline.
Keep keys in the ignored local
environment file, restrict access with `chmod 600 demo/.env` from the repository
root, and never disable TLS verification.

The demo also allows three total attempts for MCP connection setup, tool discovery
and tool requests before showing an error. Authentication and explicit demo
errors fail immediately; the operation deadline can end retries sooner.

Start the configured Marketplace API from the repository root in one terminal:

```bash
cd server
uv run uvicorn app.main:app --reload
```

Start the demo from the repository root in another terminal:

```bash
cd demo
.venv/bin/streamlit run app.py
```

Run Streamlit from `demo/` so its theme and local-server settings apply. Open [the demo at http://127.0.0.1:8500](http://127.0.0.1:8500). Use Streamlit's Settings menu to switch between the configured light and dark themes.

## Connect and search for a Data Product

1. Enter the deployment's exact **MCP Server URL**. The default local mounted transport is `http://127.0.0.1:8000/mcp/`, including the trailing slash. A deployment can change `MCP_PATH`.
2. Paste your Marketplace token into the masked **MCP Access Token** field and click **Connect**.
3. Inspect **Available MCP Tools**. Expand a tool to read its description, input schema and whether the demo permits its execution.
4. Enter this example question:

   > Search for data products matching 'customer'. Show up to three names, IDs, and short descriptions from Marketplace.

5. Watch the streamed answer and expand **Agent Activity**. In the historical live run, the SDK selected `search_data_products`, Marketplace completed the call, and OpenAI generated the final answer from the returned metadata.
6. Ask a follow-up, such as “Tell me more about the first product.” A token with the product-detail grant lets the agent retrieve its available details. Questions about related Use Cases also need the appropriate tool grants.

In historical runs, result counts are examples from the local demonstration catalogue, not records included in the demo's code. Searching another catalogue, domain or wording can return different results or no matches. The scoped `search_data_products` tool uses catalogue keyword matching; this demo does not reproduce the built-in agent's hybrid retrieval experience.

### What the connection and tool panels mean

**Connected** means MCP initialization and discovery succeeded with the token. Marketplace rejects expired, revoked, disabled or unconfigured tokens during discovery, so they fail at **Connect** rather than on their first call.

The tool list comes from the server and contains only the tools granted to this agent token. A tool can still be excluded by the demo's own safety policy. The demo offers its reviewed read tools and access-request preparation to the model. Submission requires the explicit review button; newly advertised tools are not automatically enabled.

Marketplace enforces token validity and grants on every actual call. The scoped Data Product search and detail tools respect the agent's domain and role. A denied call, for example an entity outside the agent's domain, shows an error for that question but keeps the connection, token and conversation. The demo does not expose an authoritative role/domain inspector, so it shows **Access is governed by the connected Marketplace token**. See [MCP Support and Discovery](mcp.md) for the broader server catalogue and each capability's scope rules.

## Demonstrate different access permissions

1. Connect with Token A and ask the Data Product question above.
2. Click **Disconnect**. The demo clears the credential, discovered tools, activity and conversation.
3. Enter Token B with a different domain or tool grants, reconnect, and ask the same question.
4. Compare the actual returned products, permission errors and the advertised tool list, which reflects each token's grants.

Editing and committing either the URL or token also invalidates the previous connection and clears its context; press Enter after an edit before reconnecting. Previous results from Token A are not reused for Token B. After an administrator changes grants on an existing token, reconnect to clear earlier conversation context too.

## Session behavior and privacy

In Azure mode, questions and authorized tool results go to the configured Azure OpenAI endpoint.

The demo keeps six completed question/answer pairs in the current Streamlit session. It does not save conversations to a database. Each operation owns and closes its MCP connection and provider client; **Disconnect** invalidates the saved connection configuration. Restarting the demo clears its in-memory conversation state.

Questions are limited to 4,000 characters. Each question has a 120-second deadline, up to eight model turns and eight tool calls, and a 12,000-character answer limit. Narrow the question if an execution limit is reached.

The OpenAI key remains server-side. The MCP token is sent to Marketplace as a Bearer header, held in session memory and excluded from model context and activity logs. Questions and retrieved metadata are sent to OpenAI for generation; SDK tracing and model-response storage are disabled by the demo. Streamlit transmits the masked input to its Python process, so use HTTPS and access control if hosting beyond local development.

Loopback HTTP(S) endpoints work by default. For a trusted remote deployment, configure its exact HTTPS origin in `DEMO_TRUSTED_MCP_ORIGINS`, for example `https://marketplace.example:8443`. Other remote origins, embedded credentials, query parameters and redirects are rejected. Never put a token in the URL.

## Troubleshooting

| Symptom                                                          | Next step                                                                                                                                   |
| ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| Connection refused or timed out                                  | Check that Marketplace is running and the URL identifies its MCP transport. For the default local mount, include the final `/`.             |
| Marketplace cannot start because its database revision is behind | Follow the [migration procedure](installation.md#database-migrations-and-demo-data) for the configured database, then restart the API.      |
| Chat is disabled                                                 | Establish a connection and configure both `OPENAI_API_KEY` and `OPENAI_MODEL`. Restart after configuration changes.                         |
| Authentication failed or connection expired                      | Check token expiry, revocation, agent enablement and domain/role configuration, then reconnect with an active credential.                   |
| Tool failed or an entity is not visible                          | Check the token's explicit tool grants and the capability's scope. Missing and forbidden entities may share a sanitized error.              |
| A discovered tool is excluded                                    | Its name or read-only annotation is outside the demo's reviewed policy; visibility does not enable execution.                               |
| OpenAI rejects the key, model or quota                           | Verify the key and account's model access, or resolve the provider's rate/quota limit. Keep raw credentials out of screenshots and reports. |

For installation details and offline validation commands, see the [demo README](../demo/README.md). For the internal conversational experience, see [Ask the Agent](agentic-chat.md).

## Request a Data Product

An administrator must grant `request_data_product_access.prepare` and
`request_data_product_access.submit`, alongside product and Use Case search tools.
Apply migration `0072_agent_access_requests` before enabling those actions. The requested
Use Case and all products must belong to the agent’s assigned domain.

1. Ask the demo to search for a product and request access for an existing Use Case.
   Include a purpose, business justification, start date and optional end date.
2. Inspect **Review access request**, including the named product, Use Case and approval owner.
3. Select **Confirm and submit request**. The model cannot confirm on your behalf.
4. The receipt shows the contract reference and pending owner approval. A failed submission
   can be retried using the saved review; it will not create a duplicate contract.
5. The product owner opens Marketplace **My tasks**. The request is attributed to the
   external agent and can be approved or rejected through the existing owner workflow.

Submission and approval record governed usage; they do not provision source access.
Changing the MCP token or endpoint clears pending reviews and receipts with the conversation.

The following full-page captures show a local MCP submission for Customer Profile
Data Product and the Customer Retention Insights Use Case. The external agent
prepared the request and submitted it after confirmation. The owner sees the
same contract, `DUC-0055`, in the Data Use Contract approvals tab in My tasks.

![Data Use Contract submitted through MCP by the external agent](screenshots/marketplace-mcp-access-request.png)

![Product owner receiving the external agent’s request in My tasks](screenshots/marketplace-agent-owner-approval.png)
