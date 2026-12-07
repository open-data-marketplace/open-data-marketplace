# Solution architecture

## Overview

Open Data Marketplace connects business meaning, technical metadata and governed data use. A Vue web client calls a modular Python application. PostgreSQL is the authoritative catalogue. Source platforms retain the underlying business data.

```text
Browser / Vue client ── REST + streamed chat ──┐
External applications ── authenticated APIs ──┼── FastAPI / shared domain services ── PostgreSQL
External assistants ── MCP / FastMCP ─────────┘                │
                                              Workers, AI providers and Qdrant
                                                             │
                                               Source-system connectors
```

See the [detailed Mermaid component diagram](solution-architecture-diagram.md) for all runtime areas and integrations.

## Client

The client uses **Vue 3, TypeScript and Vite**. Vue components implement pages and interactions; composables hold reusable reactive behavior; service modules handle API calls. Shared CSS tokens support consistent light/dark themes and responsive layouts. Vue Flow, D3 and ELK support graph and diagram views.

The browser calls `/api` using the marketplace session. TypeScript request/response types are generated from **FastAPI's OpenAPI schema**, keeping the server contract authoritative. Chat streams progress, sources and answer text to the UI. During development, Vite proxies API requests to Python; in a packaged deployment, FastAPI can also serve the built client.

## Server and persistence

The server uses **Python 3.12+, FastAPI, Pydantic v2 and Uvicorn**. Feature modules group HTTP routes, validation schemas, application services and persistence models around catalogue and governance concepts. REST endpoints, native assistant tools and MCP tools reuse domain services rather than maintain separate business rules.

**SQLAlchemy 2.x** maps the relational model to **PostgreSQL 16+**. Association tables represent many-to-many links; foreign keys and constraints protect identities and relationships. **Alembic** manages schema evolution, and startup checks that the database matches the deployed migrations. Operators apply migrations explicitly before activating a release; startup never upgrades or stamps a database. See [release preflight and migration ownership](deployment.md). Durable database-backed queues support metadata scanning, AI mapping and semantic indexing. Scan and AI-mapping workers are supervised by the API by default; semantic services have their own runtime controls.

Data Product publication keeps authorization, locking and release writes in the
publication service. The UI adapter translates steward selections into the shared
publication request. Schema evidence uses the publication service's session to
check physical Asset identities and coverage before a release is written.

Source System synchronization owns the scan lease and batch transactions.
Asset and relationship application operates within the worker's fenced batch.
The ordinary scan and staged Unity finalization use the same coverage logic to
record what was observed under the pinned scan policy.

## APIs and MCP

- **REST APIs** support catalogue browsing, governance workflows, administration and external-application integrations, including metadata scanning and Data Product publication. Pydantic models define validated inputs and outputs. Interactive API documentation is available at `/docs` in development. The reference production proxy blocks interactive documentation and raw OpenAPI routes. [Reference deployment](docker-deployment.md)
- **Model Context Protocol (MCP)** exposes structured tools through **FastMCP**, using Streamable HTTP at `/mcp` by default. Compatible external assistants can search, inspect relationships and perform explicitly authorized actions, including governed access requests.
- **Built-in chat is separate from MCP:** it uses the OpenAI Agents SDK with native Python tools and a configured generation provider. Both interfaces enforce marketplace permissions through shared services.

## Domain models and relationships

These are persisted catalogue models, distinct from the AI models described below.

| Model group                              | Main relationships                                                                                                                                                                                                                                                                |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Data Domains and Application Domains** | Separate governance accountability from application context. Data Domains form a hierarchy and carry user responsibilities. Source systems link technical metadata to its application context.                                                                                    |
| **Glossaries and Business Terms**        | A glossary contains many terms. Terms can represent Business Objects or Business Attributes, have typed relationships and retain separate working/published revisions. Critical Data Elements designate governed terms.                                                           |
| **Logical Data Models**                  | A model links to a Data Domain, Application Domain, or both. It contains Entities, Attributes, data types and relationships. Business Objects map to Entities; Business Attributes map to Attributes. Explicit mappings connect these to physical Assets.                         |
| **Source systems and Assets**            | A Source system supplies typed Assets such as databases, schemas, tables and columns. Explicit Asset relationships describe containment and lineage.                                                                                                                              |
| **Data Products**                        | A Product explicitly groups Assets and links to Business Terms and Use Cases. A Product Family groups environment/major-version entries; each entry retains immutable published Releases. Containment alone does not imply Product membership.                                    |
| **Use Cases and Data Use Contracts**     | A Use Case records purpose and Business Values. Each Contract belongs to one Use Case and covers multiple Products through per-product approval records. Immutable revisions distinguish current, approved and implemented terms. A discovery link is not permission to use data. |
| **Rules, quality and issues**            | Domain-owned Business Rules apply to logical Entities/Attributes and link to Data Quality Checks. Each Check targets one Asset and retains execution results. Data Issues link affected catalogue subjects to remediation actions, evidence and revision history.                 |

Users provide ownership, stewardship and approval accountability. Tags, classifications, comments and audit records add shared context across catalogue subjects.

## AI, security and engineering

Generation uses a separately configured provider. Semantic retrieval combines keyword matching with local **Qwen3-Embedding-0.6B** or hosted **Azure OpenAI** embeddings and **Qdrant** vectors. Vectors are derived indexes, not authoritative records; results are reloaded and authorized against PostgreSQL. AI mapping proposes links for review rather than silently changing the catalogue.

Local sign-in or a connection to Microsoft Entra ID or Google establishes a Marketplace session. Server-side roles, domain responsibilities and resource-specific rules govern access, and external agents and applications use separately scoped credentials. Anonymous discovery exposes only approved projections. [Supported OIDC providers](oidc-authentication.md#supported-providers)

Source-system access is provisioned separately from contract approval.

Validation uses **Vitest, ESLint, Stylelint, vue-tsc and Playwright** for the client; **Pytest, Ruff and Pyright** for Python, with isolated PostgreSQL integration tests. External MySQL source connectors remain supported. See [development](development.md), [MCP](mcp.md), [AI discovery](agentic-chat.md) and [semantic indexing](semantic-indexing.md) for details.
