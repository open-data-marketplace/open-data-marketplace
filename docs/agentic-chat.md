# Ask the Agent: conversational discovery

[Marketplace guide](README.md) → Ask the Agent

**Ask the Agent** helps you discover and understand marketplace content by describing your business need in ordinary language. Marketplace AI searches existing metadata, inspects relevant records and explains its findings with links to the catalogue.

Use it to explore [Data Products](data-products.md), [Use Cases](use-cases.md) and [Business Terms](business-terms.md). It can prepare governed access-request reviews for human submission. For a Data Issue comment or reply, ask the Assistant for draft text, then review and post it yourself in the issue’s comment form.

This guide explains the user experience and the end-to-end agentic flow. Companion pages explain [semantic indexing and retrieval](semantic-indexing.md) and the [MCP integration](mcp.md).

## Start a conversation

The standalone page uses the shared full-width gradient hero, sparkle identity and integrated overlay breadcrumb. Its conversation history and chat workspace align with the same responsive content gutters as other Marketplace pages. Embedded assistants retain their compact layout without a second hero or breadcrumb.

Opening or refreshing **Ask the Agent** starts with an empty conversation. Previous conversations remain in history and can be selected to continue them. A new conversation is saved when you send its first question; the embedded maturity assistant resumes an account-owned conversation from that same history.

1. When signed in and AI generation is available, select the sparkle-shaped **Ask the Agent** launcher beside Search and Help in the marketplace header (also available on mobile).
2. Describe what you want to find. Include the business outcome, domain and kind of content where useful.
3. Select **Send question** or press Enter. Use Shift+Enter for a new line.
4. Review the answer, its citations and the retrieved source cards.
5. Open relevant catalogue records to assess their full definitions and ownership before deciding what to use.

Questions can be asked in English or Dutch. For example:

- “Which published Data Products describe customer profiles and interactions?”
- “Find active Use Cases about customer retention and explain their expected value.”
- “What is the definition of Customer, and which related Business Terms are recorded?”
- “Compare the definitions and update frequency of these two products.”

Follow-up questions can refer to earlier sources: “Which of these are in the Customer domain?” or “Show the recorded Business Term links for the first product.” Use **New chat** or **New conversation** when you want a separate discovery task.

## The live experience

![Ask the Agent conversation with a generated answer about business value in similar Use Cases, with citations, source cards and saved history.](screenshots/agentic-chat.png)

_Screenshot from the running development application, captured at a desktop viewport of 1536 × 1024 in the light theme. The shown conversation asks about business value in similar Use Cases and displays a completed, sourced answer from the existing demonstration catalogue._

The main areas support different parts of your investigation:

| Area                       | How to use it                                                                                                                          |
| -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| **Conversation**           | Read your question, the generated answer and its numbered source references. Responses can arrive progressively while the agent works. |
| **Retrieved source cards** | Review records the tools supplied during the turn. **View product**, term and Use Case actions open the underlying catalogue pages.    |
| **In this conversation**   | Inspect sources already discussed, select an entity and expand its available source details.                                           |
| **Saved conversations**    | Return to your own earlier chats. The page groups recent and older conversations; narrower screens provide a History control.          |
| **Suggested questions**    | Refine the investigation using a suggested follow-up. Selecting a suggestion can submit another question.                              |
| **Message composer**       | Add your next question. The field supports up to 4,000 characters.                                                                     |

In this screenshot, the answer summarizes patterns across five similar Use Cases. Source cards include broader evidence gathered during discovery; their presence does not mean the agent recommends every record or confirms every record meets every implied filter. Read the answer and the individual source metadata together.

## Understand the answer and its sources

Marketplace AI generates an explanation from the metadata delivered by its tools. The catalogue remains the source of record.

A numbered citation connects a statement to a source identity, such as a particular Data Product. The application constructs the destination link from verified structured source information. The language model does not supply arbitrary destination URLs.

Agent explanations render common Markdown formatting such as emphasis, headings and nested lists. Citation links are created only when a marker matches an authorized structured source; unsafe HTML and link protocols are not rendered as executable content.

Three distinctions matter when interpreting an answer:

| Finding                               | What it establishes                                                                                                                              |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| **A relevant search match**           | The record matched the question by wording, semantic meaning or business context. It is a candidate to investigate.                              |
| **A recorded relationship**           | The marketplace stores an explicit connection between the identified records. The agent can inspect that connection through a relationship tool. |
| **A suitability or reuse suggestion** | The agent interprets the metadata in light of your question. Confirm the interpretation with the record and responsible people.                  |

A similar description does not create a relationship. A citation is evidence of attribution to an available source, not an automated fact-check of every sentence. Certification, quality, ownership and permitted use must be supported by the actual records; the agent is instructed not to invent them.

The chat tools discover products, Use Cases and terms and inspect recorded technical lineage. Product details expose linked asset IDs; `get_lineage` accepts a table or column asset ID, direction, depth (1–5) and level. Asset citations open the corresponding Data Asset. Empty and truncated graphs describe recorded coverage, not proof of completeness. Two bounded governance tools additionally read disabled-owner and direct stewardship assignments, returning only names, stable IDs, current assignments and `User.is_disabled` status—not full User profiles or login history. They do not query Source System connection settings or Data Use Contracts. Use [Data Assets](data-assets.md), [Technical Lineage](technical-lineage.md), [Source Systems](source-systems.md) and [Data Use Contracts](data-use-contracts.md) for those tasks.

For ownership continuity, ask which Source systems have linked active Assets with disabled effective Data Owners. The tool distinguishes direct from nearest inherited ownership and keeps unowned Assets separate. For stewardship continuity, ask about direct Data Steward and Lead Data Steward assignments on Data Domains; parent and child responsibilities are not combined. Both use a default threshold of two, expose the threshold and filters in their evidence, and link results to the relevant Source system or Data Domain. The current User model has only enabled/disabled state, so the answer must say that a separate inactive status is unavailable rather than infer one from last login.

## How the agentic flow works

“Agentic” means that the model can choose from a bounded set of discovery tools, inspect their results and decide whether another permitted read is useful before answering. There is one discovery agent; this implementation does not delegate to a team of specialist agents.

```mermaid
sequenceDiagram
    actor User
    participant Chat as Marketplace chat
    participant Agent as Marketplace AI
    participant Tools as Discovery tools
    participant Search as Hybrid retrieval
    participant Records as Current catalogue
    User->>Chat: Ask a business question
    Chat->>Agent: Authenticated question and bounded history
    Agent->>Tools: Search relevant content
    Tools->>Search: Question and permitted filters
    Search->>Records: Load and authorise candidates
    Records-->>Search: Current records and curated links
    Search-->>Tools: Ranked results and match evidence
    Tools-->>Agent: Bounded source context
    opt More detail would help
        Agent->>Tools: Inspect a record or recorded relationships
        Tools->>Records: Authorised read
        Records-->>Agent: Source metadata via tools
    end
    Agent-->>Chat: Stream explanation and source references
    Chat->>Records: Recheck sources before final completion
    Chat-->>User: Completed answer and catalogue links
```

The sequence has these practical steps:

1. **Establish identity.** The application uses your signed-in session, checks conversation ownership and derives permitted retrieval context on the server. Model arguments cannot choose your role or impersonate another person.
2. **Restore useful context.** It loads a bounded window of completed earlier turns and renews the visibility of their sources. This supports follow-ups without passing the entire chat history indefinitely.
3. **Run discovery.** The model normally searches first. The [hybrid retrieval service](semantic-indexing.md#how-a-question-becomes-ranked-results) combines meaning-based and keyword discovery.
4. **Inspect where useful.** The agent may read product details, Use Case objectives, term context or direct curated relationships. One sufficient search can be enough; more calls are not required for appearance's sake.
5. **Build a bounded evidence set.** Only records actually delivered to the model within the context budget become registered sources. Raw vectors and full diagnostics are not placed into that context.
6. **Generate and stream.** The application sends actual tool progress, source updates and answer text to the page. Progress is based on real execution events.
7. **Validate and finish.** The server checks citation identities and output constraints, reloads sources to check current visibility and metadata, then saves the completed answer and its sources.

### The ten tools available to Marketplace AI

| Native chat tool        | Purpose                                                                                                                                                     |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `search_marketplace`    | Search Data Products, Use Cases and Business Terms using the configured retrieval mode, normally Hybrid. Supports entity-type and actual domain-ID filters. |
| `get_data_product`      | Inspect the current definition and selected details, including type, update frequency, certification and owner information.                                 |
| `get_use_case`          | Inspect the scenario's current metadata, business objective and expected value.                                                                             |
| `get_business_term`     | Inspect the current term, glossary context and available synonyms or abbreviations.                                                                         |
| `find_related_entities` | Read direct curated relationships, with direction and relationship-type filters. Chat traversal is limited to one hop per tool call.                        |

`get_access_request_status` reads the signed-in user’s own submitted Data Use Contracts and current per-product approval decisions. It supports contract lookup or paginated status-filtered history. Administrators and product approvers do not gain access to another requester’s history through this tool. The same service is available to external MCP clients; independent agents see only their own agent-attributed requests when granted access. Their separate MCP prepare/submit grants do not change the built-in assistant’s prepare-only confirmation flow.

`search_source_systems` finds Source systems by name or Application owner name/username and provides source IDs for `search_assets`.

`search_assets` finds technical Assets by source system name/ID, Data Product name/ID or asset name. It returns definitions, ownership with inheritance/conflicts, source/product context and supported lineage levels. The agent uses returned Asset IDs with `get_lineage`, asks to disambiguate name matches when needed, and preserves pagination/context limits. Product filters follow direct links only.

`get_lineage` inspects explicit upstream/downstream table or column dependencies and returns citable Asset sources.

The tools call existing Python application services. They do not issue MCP HTTP requests to the same application. See [how chat and MCP differ](mcp.md#how-mcp-and-the-built-in-chat-relate).

### Save an access request review

The agent can help gather the details for an access review. To save it, send a message with the line `Save this access request review` followed immediately by a single JSON code block. Replace these example values with your confirmed Activity, Products, purpose, justification and dates.

````markdown
Save this access request review
```json
{
  "use_case_activity_id": 21,
  "data_product_ids": [3],
  "purpose": "Analyze retention",
  "justification": "Compare quarterly retention across customer groups",
  "start_date": "2027-01-01"
}
```
````

Include `end_date` in the same format if needed. Open the saved **Review access request** card, check the scope and approval owners, then select **Submit request** to create a Data Use Contract.

## Conversation history and stopping

Conversations belong to the signed-in user and are stored on the server. Refreshing the page restores available history; it is not just a browser-local transcript. The listing and restored turn history are bounded to recent records.

**Stop response** cancels the active request. Navigating away, switching conversations or starting a new chat also stops the current streamed request. Failed and cancelled turns keep the user's question but do not retain a partial answer as a completed response.

A broken stream may offer a retry. The retry logic checks whether the previous request already completed before creating another turn, reducing accidental duplicates. There is no automatic endless replay. Only one response may run in a conversation at a time.

To remove history, use the chat's delete action or **Clean all** and review the confirmation. Confirmation permanently removes the selected chat, or all chats belonging to you, including their messages. Deleting a chat does not delete any catalogue source records.

Before restoring or reusing a completed answer, the server reloads its sources
and rechecks supporting evidence. If access or evidence changes, the chat asks
you to ask again and omits that question and answer from provider history.
During a running turn, the assistant checks the browser session before provider
calls and before delivery. It also checks evidence before later model steps can
reuse earlier tool results. Tool progress may appear while the assistant works.
Source cards and answer text appear after the final checks.

The maturity assistant sends earlier browser questions as context. It relies on
server-owned evidence for findings and omits earlier browser answers from provider
requests.

## Boundaries, privacy and operational limits

Built-in chat sends the question, selected prior messages and tool results to the configured generation provider (OpenAI or Azure OpenAI). What the provider receives depends on the capability used.

| Capability | Data sent to the configured provider | Marketplace persistence |
| --- | --- | --- |
| Catalogue discovery, governance and Data Issue reads | Bounded results from authorized records, such as descriptions, relationships, issue details and quality evidence. | Chat history and supporting evidence can be stored in Marketplace. |
| Draft a Data Issue comment or reply | Text you share in chat and relevant authorized issue details returned by read tools. | Chat may retain the draft. Only you can post it from the Data Issue comment form. |
| Prepare a Data Product access request | Information supplied in chat, such as purpose and justification, plus selected records and tool results. | The Assistant can save an access-request review. The requester submits it separately. |
| Validate or publish a Data Product | The declaration you supply in chat and validation or release results returned by tools. | Validation is read-only. The Assistant offers publication only for an explicit instruction and a JSON or YAML declaration in the current request. The write requires an exact declaration match and current publication authority. Publication calls are never automatically retried. |
| Semantic indexing and retrieval | Local Qwen embeddings keep embedding input local. When the Azure OpenAI embedding backend is selected, it receives the metadata text to index and the query text to embed. | The semantic index stores vectors and associated index metadata. Chat and embedding providers are configured separately. |
| External MCP tools | An external client's own model provider may receive the tool arguments and results the client passes to it. | Marketplace retains records and audits for supported actions. The external client manages its own chat history. |

Built-in generation requests set `store=false` and Agents SDK tracing is disabled. Provider-side logging and retention depend on the provider, deployment and agreement. These generation settings do not govern the Azure OpenAI embedding backend or external MCP clients. Deleting a Marketplace chat removes its local messages. Published records and submitted requests follow their own lifecycle.

Generated text is escaped in the interface. The Assistant treats retrieved
descriptions and tool output as untrusted data. Use Case inspiration exposes
read-only tools. In Marketplace chat, the requester confirms and submits
access-request reviews through the review page. Discovery tools provide
catalogue evidence without executing SQL against business data.

Default execution limits include eight SDK turns, 16 tool calls, a retrieval limit of ten per search, 20 prior history messages, a 20,000-character tool-context budget and a 120-second response timeout. Deployment settings can change these values. An SDK turn is an internal model/tool step, not a limit of eight user messages in a conversation.

## When discovery cannot complete

| Situation                                        | Meaning and next step                                                                                                          |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------ |
| **Marketplace AI unavailable**                   | Generation is disabled or provider configuration is missing. Ordinary catalogue browsing can remain available.                 |
| **Busy, timeout or provider connection failure** | Retry later or narrow the question. These are not proof that the catalogue has no relevant data.                               |
| **Discovery limit reached**                      | Ask a more specific question so the agent can work within its tool and execution budgets.                                      |
| **Incomplete or degraded discovery**             | If semantic search is unavailable, the agent retries with authorized keyword search against current catalogue metadata. Matches may be less complete because meaning-based ranking is unavailable; review the limitation and inspect records directly. |
| **No relevant records**                          | Rephrase the need, specify the domain or browse the catalogue. The agent should not invent an answer to fill the gap.          |
| **Old answer no longer available**               | Metadata or source visibility changed. Ask again to use current records.                                                       |

If an error includes a reference identifier, provide that identifier to the application operator. It supports diagnosis without needing to publish the question or source content in logs.

## Configuration and service checks

Application operators configure generation on the server, separately from the semantic worker.
`MARKETPLACE_AGENT_PROVIDER=openai` (the default) uses public OpenAI Responses, with
`OPENAI_API_KEY` and `OPENAI_MODEL` (default `gpt-5.4-mini`).
`MARKETPLACE_AGENT_PROVIDER=azure_openai` uses Azure Chat Completions with
`AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_MODEL` (default
`gpt-4.1-mini`) and `AZURE_OPENAI_API_VERSION` (default `2025-04-01-preview`).
Models are deployment choices, not claims about the latest or best available model.
There is no automatic failover or credential sharing between providers.

Set `AZURE_OPENAI_ENDPOINT` to the Azure resource or compatible gateway root.
The adapter sends the `api-key` header and adds the deployment path and API
version. Set `AZURE_OPENAI_MODEL` to the name of an enabled deployment.
Chat, business-benefit suggestions, Use Case context drafts and Business term
definitions all use this same selection. Restart the server after changing it.

`MARKETPLACE_AGENT_MAX_RETRIES` defaults to two retries after the first attempt
(range 0–5). The SDK retries rate limits (429), transient connection failures,
408/409 and 5xx responses using backoff and provider retry headers. Chat and
business-benefit generation retain their overall execution deadlines; one-shot
drafts use the configured timeout per attempt. Exhausted failures remain explicit,
sanitized errors. Provider quota may be shared across clients using the same
credential. Retries do not schedule token quotas. Keep provider credentials in
the ignored server environment or a secret manager.

| Configuration family                       | What it controls                                                                                                      |
| ------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| `OPENAI_API_KEY`, `OPENAI_MODEL`           | Server-side generation credentials and model selection. Secrets never belong in the browser bundle or tool arguments. |
| `AZURE_OPENAI_*`                          | Azure/gateway endpoint, API version, separate credentials and deployment selection. |
| `MARKETPLACE_AGENT_*`                      | Whether chat is enabled, execution limits, streaming, retrieval mode and context budgets.                             |
| `EMBEDDING_MODEL_*`, `EMBEDDING_SERVICE_*` | The pinned local embedding artifact, runtime and document/query encoding policy.                                      |
| `QDRANT_*`                                 | Derived vector storage and connection policy.                                                                         |
| `SEMANTIC_*`                               | Background indexing, job claims, retries and representation limits.                                                   |
| `RETRIEVAL_*`                              | Candidate limits, ranking, relationship expansion and retrieval timeouts.                                             |
| `MCP_*`                                    | The separate external discovery endpoint and its request/traversal limits.                                            |

See the [server environment template](../server/.env.example) for the exact supported settings. Changing configuration requires the relevant process to reload it; it does not rebuild vectors automatically.

The chat service provides these authenticated checks:

- `GET /agent/readiness` reports configuration readiness without making a generation request. Ready means the provider is configured, not that a live call has succeeded.
- `GET /agent/diagnostics` is administrator-only and reports the selected model, registered tools and retrieval, embedding and vector readiness.
- Conversation APIs under `/agent/conversations` create, list, restore and remove owner-scoped chats. Message submission streams events through an authenticated POST rather than exposing credentials in a URL.

Before enabling generation through a production proxy, exercise the configured
provider with synthetic catalogue records and separate reader accounts. Verify
that retrieval stays within each account's permissions. Remove access to one
record or revoke a session during a turn, then confirm that stale cards and
prose do not reach the browser or a subsequent provider request. Put an
instruction-like sentence in a test record and confirm it cannot enable
publication or any write in Use Case inspiration. Check the streamed response
through the actual HTTPS ingress, along with the
[MCP ingress acceptance checks](deployment.md#mcp-http-ingress). Record result
codes and correlation IDs without retaining prompts, tool payloads or credentials.

In the development browser these routes use the same-origin `/api` prefix.
Event types cover message start, tool progress, checked sources, answer deltas
and terminal completion or failure. IDs and sequence numbers let the client
reject mixed or out-of-order events. The browser receives answer deltas only
after the server has validated the full answer and its evidence.

The screenshot above verifies one real generation call in the currently retained demonstration conversation. It does not establish every model, prompt, fallback or recovery scenario, and no catalogue permissions or business records were changed to produce it.

## From discovery to governed use

Use the agent to identify candidates and understand business meaning. Open the relevant [Data Product](data-products.md), confirm its [domain](data-domains.md) and owner, and explain your intended outcome in a [Use Case](use-cases.md). Submit a [Data Use Contract](data-use-contracts.md) when requesting the use of products. Chat cannot perform the approval or provision access on your behalf.

For service-level detail, continue to [Semantic Indexing and Retrieval](semantic-indexing.md) and [MCP Discovery](mcp.md). Implementation references are the [agent instructions](../server/app/agent/prompts.py), [orchestrator](../server/app/agent/service.py), [native tools](../server/app/agent/tools.py) and [backend operational guide](../server/README.md#ask-the-agent-conversational-marketplace-ai).

`search_source_systems` is registered for Marketplace AI as well as MCP. It accepts
system name and/or Application owner name/username, returns bounded pages of safe
catalogue metadata, and registers `[source_system:ID]` citations with clickable
Source system cards. Stored conversations revalidate these sources against current
metadata. The agent can follow a returned source ID with `search_assets`, then
`get_lineage`; Application ownership remains distinct from technical Asset ownership.
