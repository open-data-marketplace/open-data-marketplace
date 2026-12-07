# Open Data Marketplace

Open Data Marketplace helps teams find, understand and request data. Choose
a guide based on what you want to do.

| I want to… | Start here |
| --- | --- |
| Use an existing Marketplace | [Sign in and find data](getting-started.md) |
| Run Marketplace locally | [Install and sign in](installation.md) |
| Explore examples | [Load the demo catalogue](demo-data.md) |
| Host or operate Marketplace | [Deployment](deployment.md) · [Operations](operations-runbook.md) |
| Build, test or contribute | [Development checks](development.md) · [Architecture](solution-architecture.md) · [Contributing](../CONTRIBUTING.md) |
| Get support or propose a change | [Support](../SUPPORT.md) · [Governance](../GOVERNANCE.md) |

![Marketplace home showing search and catalogue entry points](screenshots/marketplace-home-blue.png)

[Project overview](../README.md) · [Security reporting](../SECURITY.md)

## What you can find

| Concept                                 | What it helps you understand                                                                                                                                                                                                                                        |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Data Product**                        | A discoverable collection of data assets, with a definition, owner, domain, update frequency, lifecycle status and certification status. See [Data Products](data-products.md).                                                                                     |
| **Data domain**                         | The business area in which data is managed, with accountable ownership and stewardship responsibilities. See [Data Domains](data-domains.md).                                                                                                                       |
| **Business glossary and Business Term** | A shared vocabulary that explains business concepts and their relationships. See [Business Glossaries](glossaries.md). See [Business Terms](business-terms.md). Linked terms give [business meaning to a Data Product](data-products.md#maintain-business-context). |
| **Use Case**                            | The business challenge or outcome for which data is needed, including its objective and expected value. See [Use Cases](use-cases.md).                                                                                                                              |
| **Data asset**                          | A technical object, such as a table, view or column, described in the catalogue. See [Data Assets](data-assets.md). See [how assets form a Data Product](data-products.md#link-and-remove-data-assets).                                                             |
| **Data Use Contract (DUC)**             | A record governing the use of one or more Data Products by one Use Case, including purpose, justification, dates and owner decisions. See [Data Use Contracts](data-use-contracts.md).                                                                              |

Source platforms and metadata discovery are covered in [Source Systems](source-systems.md).

## Start with your business need

1. **Find relevant data.** Search the marketplace or open **Data products** and narrow the catalogue by domain, type, lifecycle status or certification.
2. **Understand what it offers.** Read the definition, review linked assets and business terms, and identify the responsible owner. Follow the [product assessment guide](data-products.md#assess-a-data-product).
3. **Explain the intended use.** Use **Request access** to submit a Data Use Contract for a Use Case. Follow its progress in **My requests**.
4. **Keep the catalogue useful.** If you have the relevant domain responsibility, maintain product descriptions and asset links. Business Term links follow the term's review and publication process. See [maintaining Data Products](data-products.md#create-or-edit-a-data-product).

## Ask in business language

[Ask the Agent](agentic-chat.md) lets you describe a business need, refine it through follow-up questions and inspect the catalogue sources behind an answer. It supports discovery of Data Products, Use Cases and Business Terms, and can prepare an access-request review for your explicit submission.

For data management and integration teams, [Semantic Indexing and Retrieval](semantic-indexing.md) explains how meaning-based discovery is prepared and ranked; [MCP Support and Discovery](mcp.md) describes the separate interface for compatible external assistants.

## Responsibilities and access

See [Roles and Responsibilities](roles-and-responsibilities.md) for the full guide to platform roles, domain governance, named owners and request-specific duties.

All signed-in users can browse Data Products. Creating and editing products requires an assigned responsibility in the product's own domain, or administrator access. A Data Product Owner is the named person responsible for the product; that ownership alone does not grant catalogue editing rights.

Data Stewards maintain business context within their assigned domains. Lead Data Stewards and Data Domain Owners also have publication authority for Business Terms. Administrators manage product certification and deletion. Product owners review the Data Use Contract approvals assigned to them in **My tasks**.

Finding a product, seeing a **Certified** badge and receiving approval for a particular use are separate steps. Read [lifecycle and certification](data-products.md#understand-lifecycle-and-certification) before relying on those indicators.

## In this guide

### Find, understand and request data

- [OpenID Connect and single sign-on](oidc-authentication.md#supported-providers): the tested Microsoft Entra ID and Google configurations, account provisioning and sessions.
- [Getting Started](getting-started.md): sign-in, navigation, first discovery and account basics.
- [Search and Discovery](search-and-discovery.md): search categories, filters, results and differences from conversational discovery.
- [From Discovery to Governed Use](governed-data-use.md): a complete journey from business need through decisions and practical access arrangements.
- [My Requests](my-requests.md): find submitted contracts, read progress and follow up.
- [My Tasks](my-tasks.md): review and decide product approvals assigned to you.
- [Personal Workspace](personal-workspace.md): favourites, activity, appearance and persistence limits.
- [Audit history and retention](audit-and-retention.md): durable change attribution, content exclusions and record lifecycle rules.
- [Troubleshooting](troubleshooting.md): common issues and the relevant next step.

### Catalogue subjects and governance

- [Roles and Responsibilities](roles-and-responsibilities.md): account roles, domain responsibilities, named owners and approval duties.
- [Data Domains](data-domains.md): business scope, domain ownership, stewardship and related catalogue content.
- [Data Products](data-products.md): discovery, assessment, requests, ownership and maintenance.
- [Try programmatic publication](try-programmatic-publication.md): editable YAML, authenticated API validation, explicit publication and ownership approval.
- [Publish and revise a Data Product](data-product-publication-ui.md): create working Products, publish releases and manage outputs.
- [Data Assets](data-assets.md): technical objects, provenance, ownership and lineage.
- [Logical Data Model diagrams](logical-data-model-diagrams.md): published-only ERD data, boundary references, Attribute-pair relationships, cardinality semantics and graph-size limits.
- [Tags and Tagging](tags.md): find related content across entity types, assign shared labels and manage the global catalogue.
- [Comments and Conversations](comments.md): start discussions, reply, edit your messages and moderate within your authorized scope.
- [Confidentiality Classifications](classifications.md): browse classified content, manage direct assignments and understand effective levels and inheritance.
- [Technical Lineage](technical-lineage.md): upstream sources, downstream dependencies and the interactive lineage canvas.
- [Source Systems](source-systems.md): source registration, connectivity, discovery and scan history.
- [Business Glossaries](glossaries.md): shared vocabularies, relationship types and the graph of published Business Terms.
- [Business Terms](business-terms.md): shared definitions, relationships, draft revisions and publication.
- [Use Case portfolio overview](use-case-overview.md): strategic priorities, stored Business Value and potential dependency quality exposure.
- [Use Cases](use-cases.md): business objectives, separate Business Value benefits, [strategic assessments](use-case-strategy.md) and supporting data.
- [Data Use Contracts](data-use-contracts.md): requests, approval progress, owner decisions and administrator overrides.

### Administration, operations and assisted discovery

- [Audit Explorer](audit-explorer.md): investigate retained events, related subjects and permitted field changes.
- [Administrator Settings](administrator-settings.md): open the Settings dialog, manage agent access, monitor services and review statistics, audit history and MCP calls.
- [User Administration](user-administration.md): maintain accounts, domain assignments and ownership transitions.
- [Importing Taxonomies](taxonomy-import.md): validate Turtle vocabularies, resolve references and import drafts for review.
- [Technical Catalogue Configuration](technical-catalogue-configuration.md): Asset Types, technical Relationship Types and Attribute Definitions.
- [Operations Runbook](operations-runbook.md): local service commands, workers, scheduling, diagnostics and recovery.
- [Ask the Agent](agentic-chat.md): conversational discovery, sources, history and the agentic flow.
- [Semantic Indexing and Retrieval](semantic-indexing.md): background indexing, embeddings, hybrid ranking and operational checks.
- [MCP Support and Discovery](mcp.md): available tools, resource support, integration, authentication and limits.
- [Markdown publishing for AI agents](markdown-publishing.md): anonymous catalogue discovery, entity documents, public visibility, architecture, HTTP behavior and crawler validation.
- [Marketplace MCP Agent Demo](marketplace-mcp-agent-demo.md): run the standalone external agent, search Data Products and demonstrate scoped token access.

### Installation and development

- [Guided first install for Ubuntu and macOS](installation.md#guided-first-install-ubuntu-and-macos): one Bash command for prerequisite checks, package installation, configuration, migrations and verified startup.
- [Local installation](installation.md): prerequisites, PostgreSQL, manual setup and first sign-in.
- [Unity Catalog](unity-catalog.md): local setup, source registration, scan coverage, Asset identity, lineage and recovery.
- [Demo catalogue](demo-data.md): load the synthetic data and verify completion.
- [Demo Logical Data Model seeds](demo-logical-data-model-seeds.md): the additive logical model portfolio, pipeline order and optional technical mappings.
- [Local installation troubleshooting](troubleshooting.md#local-installation-and-startup): missing tools, configuration errors, database access and startup failures.
- [Development and Validation](development.md): frontend and backend checks, isolated database tests and pull request CI.
- [Data Quality consistency and Data Issue versions](data-quality-consistency-versioning.md): transaction guarantees, immutable history and assessment reconciliation.
- [Data Issue demo history and seed safety](data-issue-seed-versioning-validation.md): historical seed scenarios and safe legacy handling.
- [Deployment](deployment.md): serving the built client, HTTPS and process configuration.
- [Feature Implementation Reference](feature-implementation.md): routes, generated API types and contract-flow implementation notes.

### Further reference

- [Domain glossary](../GLOSSARY.md): the project's full vocabulary, including detailed governance rules.
- [Tags implementation reference](tags-reference.md): Tag API contracts, assignment permissions, persistence and filtering.
- [Comments implementation reference](comments-reference.md): discussion APIs, revisions, moderation and retention.

The instructions describe current application behavior. Unless a page states otherwise, screenshots in this guide were captured from the running development application using the existing demonstration catalogue, at a desktop viewport of 1536 × 1024 in the light theme. Names, records, counts and available actions depend on your environment and permissions.
