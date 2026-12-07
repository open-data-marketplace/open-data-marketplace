# Solution architecture diagram

This schematic maps the implemented runtime components and feature modules. Boxes inside the Python application are modules, not independent microservices. Related modules are grouped to keep the diagram readable; arrows show major call/data flows, not every internal dependency.

[Open the zoomable SVG graphic](solution-architecture.svg). The editable Mermaid source is below.

```mermaid
flowchart TB
    subgraph callers["People and integration clients"]
        person["Marketplace user / anonymous visitor"]
        apps["External applications"]
        assistants["External MCP assistants"]
        crawlers["Markdown / AI catalogue readers"]
    end

    subgraph client["Web client - Vue 3 / TypeScript / Vite"]
        shell["Application shell, hash navigation<br/>Sign-in, public discovery, personal workspace"]
        pages["Catalogue, governance and administration pages<br/>Ask the Agent / maturity assistant"]
        shared["Shared components, composables and theme tokens<br/>Vue Flow / D3 / ELK diagrams"]
        services["API service modules / session and CSRF handling<br/>Generated TypeScript request and response types"]
        shell --> pages
        pages --> shared
        pages --> services
    end

    subgraph server["Python application - FastAPI / Pydantic v2 / Uvicorn"]
        subgraph interfaces["HTTP and tool interfaces"]
            rest["REST routers / OpenAPI schema<br/>Public and authenticated API projections"]
            chat["Chat and maturity assistant APIs<br/>Streamed chat events"]
            mcp["FastMCP / Streamable HTTP<br/>Tool discovery and execution"]
            markdown["Markdown publishing<br/>Approved catalogue projections"]
            static["Optional built-client hosting<br/>Health endpoint"]
        end

        security["Shared identity and authorization<br/>Users, OIDC, roles, domain responsibilities<br/>External agents, applications and scoped credentials"]
        safeguards["Request safeguards<br/>CSRF, rate limits, validation, safe errors<br/>Audit attribution, TLS and credential encryption"]

        subgraph domain["Shared domain services and SQLAlchemy models"]
            direction LR
            subgraph meaning["Business and logical meaning"]
            direction TB
            domains["Data Domains<br/>Application Domains"]
            business["Glossaries / Business Terms / relationships<br/>Critical Data Elements / taxonomy imports<br/>Excel editing and collection mapping"]
            logical["Logical Data Models<br/>Entities, Attributes, types and relationships<br/>Business-to-logical and physical mappings"]
            maturity["Data Management Maturity<br/>Metrics, analytics and domain briefings"]
            domains ~~~ business ~~~ logical ~~~ maturity
            end
            subgraph catalogue["Technical catalogue and offerings"]
            direction TB
            assets["Assets / metamodel / technical lineage<br/>Attributes, containment and ownership"]
            products["Data Products / Families / Releases<br/>Publication, ownership tasks, favorites<br/>Scan compatibility assessments"]
            usecases["Use Cases / Business Values<br/>Strategic Drivers"]
            sources["Source systems / connections / scan policies<br/>Schedules, mapping groups and scoped grants<br/>Catalogue editing and scan history"]
            assets ~~~ products ~~~ usecases ~~~ sources
            end
            subgraph governance["Governance and shared context"]
            direction TB
            contracts["Data Use Contracts<br/>Access-request reviews / per-product approvals<br/>Immutable ODCS revisions"]
            quality["Business Rules / Data Quality<br/>Checks, executions, results and assessments"]
            issues["Data Issues<br/>Subjects, actions, evidence and revision history"]
            context["Tags / classifications / comments<br/>Activity / audit explorer / branding"]
            contracts ~~~ quality ~~~ issues ~~~ context
            end
        end

        subgraph ai["AI orchestration and investigation"]
            agents["OpenAI Agents SDK / native Python tools<br/>Discovery and maturity assistants<br/>Generation admission / conversations / citations"]
            investigations["Investigation orchestration<br/>Scope, evidence and finding receipts"]
            generation["Generation provider adapters<br/>OpenAI / Azure OpenAI"]
        end

        subgraph background["Durable background processing"]
            queues["PostgreSQL-backed job and proposal records<br/>Claims, progress, retries and worker heartbeats"]
            scanworker["Metadata scan worker / scheduler<br/>Discovery, reconciliation and lineage import"]
            mappingworker["AI mapping worker<br/>Terms to Assets / business to logical<br/>Logical to physical Assets"]
            indexworker["Semantic indexing worker<br/>Representation builder / refresh and removal"]
            controller["Worker supervisors<br/>Semantic service administration"]
        end

        subgraph search["Search and semantic runtime"]
            keywords["Catalogue keyword search"]
            hybrid["Hybrid retrieval / ranking<br/>Current-record authorization and hydration"]
            embeddings["Embedding service / backend selection<br/>Local Qwen3-Embedding-0.6B<br/>or Azure OpenAI embeddings"]
            modelmanager["Local embedding model manager<br/>Artifact validation, loading and release"]
            vectorclient["Qdrant vector-store adapter"]
        end

        connectors["Connector registry and source adapters<br/>MySQL / MariaDB / PostgreSQL / SQL Server<br/>Oracle / MongoDB / DuckDB-Quack / Unity Catalog"]
        persistence["SQLAlchemy 2.x / shared sessions and transactions<br/>Model registry / startup migration-revision check"]
    end

    subgraph stores["Authoritative and derived storage"]
        postgres[("PostgreSQL 16+<br/>Catalogue, governance, revisions, jobs<br/>Conversations, investigations and audit receipts")]
        qdrant[("Qdrant<br/>Derived semantic vectors")]
        files[("Local files<br/>Model artifacts / branding")]
        evidence[("Private issue evidence<br/>Local storage or Azure Blob Storage")]
    end

    subgraph external["Configured external dependencies"]
        oidc["OIDC identity providers<br/>Microsoft / Google"]
        llm["OpenAI / Azure OpenAI<br/>Generation APIs"]
        hostedembeddings["Azure OpenAI<br/>Embedding API - optional"]
        platforms["Source databases and catalogues<br/>Metadata, lineage and supported explorer reads"]
    end

    subgraph engineering["Build, schema and validation"]
        openapi["OpenAPI-based TypeScript generation"]
        migrations["Alembic migrations"]
    end

    person --> shell
    apps --> rest
    assistants --> mcp
    crawlers --> markdown
    services -->|"REST / session cookie"| rest
    services -->|"Chat / streamed events"| chat
    static -.->|"Packaged deployment"| shell
    rest --> security
    chat --> security
    mcp --> security
    markdown --> security
    security --> safeguards
    security -->|"OIDC sign-in"| oidc
    safeguards --> domain
    chat --> agents
    mcp --> domain
    mcp -->|"Authorized search tools"| hybrid
    markdown --> domain
    agents --> domain
    agents --> hybrid
    agents --> investigations
    agents --> generation
    maturity --> investigations
    generation --> llm
    domain --> persistence
    investigations --> persistence
    agents -->|"Conversations / capacity leases"| persistence
    sources --> queues
    business --> queues
    logical --> queues
    domain -->|"Eligible metadata changes"| queues
    queues --> scanworker
    queues --> mappingworker
    queues --> indexworker
    controller -.-> scanworker
    controller -.-> mappingworker
    controller -.-> indexworker
    controller -.-> modelmanager
    scanworker --> connectors
    scanworker --> domain
    sources --> connectors
    assets -->|"Supported data exploration"| connectors
    connectors --> platforms
    mappingworker --> generation
    mappingworker -->|"Proposals for human review"| domain
    indexworker --> embeddings
    indexworker --> vectorclient
    indexworker --> persistence
    hybrid --> keywords
    hybrid --> embeddings
    hybrid --> vectorclient
    hybrid --> persistence
    keywords --> persistence
    embeddings --> modelmanager
    embeddings --> hostedembeddings
    modelmanager --> files
    vectorclient --> qdrant
    persistence --> postgres
    queues --> persistence
    issues --> evidence
    context -->|"Branding assets"| files
    rest -.->|"Schema contract"| openapi
    openapi -.-> services
    migrations -->|"Explicit schema upgrades"| postgres

    classDef clientNode fill:#e0f2f1,stroke:#00695c,color:#003d33
    classDef interfaceNode fill:#e3f2fd,stroke:#1565c0,color:#0d3765
    classDef domainNode fill:#fff8e1,stroke:#a47100,color:#513800
    classDef aiNode fill:#ede7f6,stroke:#6a1b9a,color:#38104f
    classDef workerNode fill:#fff3e0,stroke:#bf5600,color:#633000
    classDef searchNode fill:#e8f5e9,stroke:#2e7d32,color:#17451b
    classDef securityNode fill:#fce4ec,stroke:#ad1457,color:#600c31
    classDef storageNode fill:#eceff1,stroke:#455a64,color:#263238
    class shell,pages,shared,services clientNode
    class rest,chat,mcp,markdown,static,openapi interfaceNode
    class domains,business,logical,assets,products,usecases,contracts,quality,issues,sources,maturity,context domainNode
    class agents,investigations,generation aiNode
    class queues,scanworker,mappingworker,indexworker,controller workerNode
    class keywords,hybrid,embeddings,modelmanager,vectorclient searchNode
    class security,safeguards securityNode
    class postgres,qdrant,files,evidence,persistence,migrations storageNode
```

**Reading notes**

- **PostgreSQL is authoritative.** Qdrant contains derived search representations, not permissions or business records. Source platforms retain their business data, including externally connected MySQL systems.
- **AI backends are configurable.** Local Qwen and hosted Azure embeddings are alternatives. Generation is configured independently. The built-in assistants use native tools, not an internal MCP connection.
- **Background processes are distinct.** Scanning and AI mapping are supervised by the API by default. Semantic service controls manage explicitly requested starts; standalone worker operation is also supported.
- **Domain associations are not inferred from these arrows.** For model relationships, see the [concise overview](solution-architecture.md#domain-models-and-relationships). Approval records do not themselves provision source access.
- **Connector availability depends on installed drivers and configuration.** Local development helpers and test fixtures are not production runtime services.
- **Engineering tooling:** Vite builds the client; uv manages Python environments. Client checks use Vitest, ESLint, Stylelint, vue-tsc and Playwright; server checks use Pytest, Ruff and Pyright. Excel import staging is stored in PostgreSQL, not the local file store.

## Regenerating the graphic

Keep the fenced Mermaid source and SVG together. Extract the fence and render it with
Mermaid CLI (the current graphic uses 11.12.0, with its wide layout compared against the previous SVG):

````bash
mkdir -p test-results/architecture
sed -n '/^```mermaid$/,/^```$/p' docs/solution-architecture-diagram.md \
  | sed '1d;$d' > test-results/architecture/source.mmd
NODE_USE_SYSTEM_CA=1 npm_config_strict_ssl=true \
  PUPPETEER_SKIP_DOWNLOAD=true npm exec --yes \
  --package=@mermaid-js/mermaid-cli@11.12.0 -- \
  mmdc -i test-results/architecture/source.mmd -o docs/solution-architecture.svg
````

Use the established registry and trusted CA configuration, never disabled TLS
verification. When using an existing headless browser, supply its configuration
with `-p <puppeteer-config.json>`. Inspect the rendered graphic before committing.

## Code anchors

- [Application composition and lifecycle](../server/app/main.py), [client hosting](../server/app/core/frontend.py) and [ORM model registry](../server/app/core/database/model_registry.py).
- [Client entry point](../client/src/main.ts), [application shell](../client/src/App.vue), [API services](../client/src/services/) and [Vite configuration](../client/vite.config.ts).
- [MCP tools](../server/app/mcp/tools/), [agent providers](../server/app/agent/providers.py), [investigations](../server/app/investigations/) and [semantic runtime](../server/app/semantic_index/).
- [Connector registry](../server/app/connectors/registry.py), [evidence storage](../server/app/data_issues/evidence_storage.py) and [Alembic migrations](../server/migrations/).
