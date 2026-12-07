# Open Data Marketplace

<img src="client/public/favicon.svg" alt="" width="64" height="64">

**Discover. Govern. Share. Reuse.**

Open Data Marketplace (ODM) is an independent open-source project for enterprise data discovery, governance and sharing, built for the Agentic Era. It grew from a simple observation: working with enterprise data is often more complicated than it needs to be. ODM takes a lightweight approach, focusing on doing the basics well and making everyday tasks clear and approachable. Its ambition is to provide a focused foundation that organizations can build on, adapt and extend to their own needs. A modular architecture and open industry standards support that freedom while keeping the core simple.

![Open Data Marketplace home in the Blue theme, with search and entry points for the catalogue](docs/screenshots/marketplace-home-blue.png)

[See the Marketplace](#see-the-marketplace) · [Worked example](#from-data-discovery-to-governed-access) · [Local setup](#getting-started) · [Documentation](docs/README.md) · [Contributing](CONTRIBUTING.md)

## Our vision

We see a future in which metadata management agents take over much of the routine discovery, curation and maintenance work performed by data stewards today. A catalogue must be ready for agents to do that work, with clear context, explicit permissions and accountable ownership. ODM is built for that future: a [Markdown layer](docs/markdown-publishing.md) makes metadata readable by agents, and [MCP tools](docs/mcp.md) and documented APIs let them act through supported workflows while preserving governance and human accountability.

Trustworthy data needs a clear purpose, an accountable owner and visible evidence of quality. ODM connects reusable data assets and products to business definitions and use cases. A team can understand how data was produced, see who makes decisions about its use and follow an access request through review.

Open contracts and documented APIs let teams automate publication, record decisions and integrate with the platforms they already use. Contributors can build adapters and evaluate them against shared expectations for authorization, reproducibility and auditability. Configured AI assistants can help people find data and prepare a request for review. The same catalogue permissions apply to assisted discovery. [Current capabilities](#platform-capabilities) · [Proposed roadmap](ROADMAP.md)

## Project Origins

Piethein Strengholt, author of *Data Management at Scale* and *Building Medallion Architectures*, founded Open Data Marketplace after years of work in enterprise data management, governance, data products and data architecture. ODM puts that experience into practice through a platform that organizations can adopt, extend and improve together. [Data Management at Scale](https://www.oreilly.com/library/view/data-management-at/9781098138851/) · [Building Medallion Architectures](https://www.oreilly.com/library/view/building-medallion-architectures/9781098178826/)

ODM is an independent initiative. It welcomes contributions from individuals, enterprises and technology partners. [Project governance](GOVERNANCE.md)

## More than a data catalog

A catalog organizes and describes metadata. ODM connects that work with product publication, governed requests and decisions about how data can be shared and reused. The goal is to make governance part of everyday work through visible ownership, versioned declarations, quality evidence and approval workflows.

## Guiding principles

| Principle | What it means for ODM |
| --- | --- |
| Open source | Favor transparency, collaboration and the ability to inspect and extend the platform. |
| Community participation | Use feedback and contributions from practitioners to shape priorities. |
| Enterprise engineering | Treat security, reliability, scalability, auditability and governance as design requirements. |
| Business value first | Tie discovery and governance to decisions, consumption and reuse. |
| Active governance | Put decisions and controls in the workflows where people publish and request data. |
| Simplicity | Make common tasks understandable while keeping policy and permissions explicit. |
| Open standards and interoperability | Use open contracts and integrate with existing metadata ecosystems. |
| Governed AI assistance | Give people and AI agents permission-scoped, citable access to metadata through the application and programmatic interfaces. |
| Vendor neutrality | Keep core workflows separate from provider adapters and describe the configuration each integration requires. |

## Platform capabilities

### Available in the current implementation

| Area | Capabilities |
| --- | --- |
| Discovery and context | Search Data Products, datasets, Business Terms and Use Cases. Browse glossaries, technical Assets, relationships and lineage. |
| Governance | Organize metadata into Data Domains, assign ownership and stewardship, classify sensitive Assets and designate Critical Data Elements. Inspect governance maturity, activity and audit history. |
| Use Case management | Create Use Cases, define their Activities and business objectives, record Business Value, and link supporting Data Products. |
| Data Product publication | Publish immutable, versioned ODPS declarations, compare releases, and detect breaking changes with pre-publication compatibility checks. |
| Governed access | Manage Data Use Contracts and owner approvals. Scope access by table, column and row, and deploy views that enforce the approved scope on configured Unity Catalog sources. |
| Quality and issue management | Record quality checks and evidence, inspect outcome history and track Data Issues through remediation. |
| Metadata integrations | Register Source Systems, scan supported providers and match observations to catalogue Assets. Publish public Markdown metadata where disclosure policy allows. |
| Programmatic access | Use the FastAPI OpenAPI interface and permission-scoped MCP tools. Provider-backed discovery and hybrid semantic search are available when configured. |

### Experimental and configuration-dependent

Provider-backed AI mapping and draft generation, assisted catalogue workflows and some integration profiles require additional services, evaluated model behavior or provider-specific verification. Use an isolated environment to assess these workflows before adopting them for an enterprise deployment. [Ask the Agent](docs/agentic-chat.md) · [MCP](docs/mcp.md) · [Semantic indexing](docs/semantic-indexing.md)

ODM can deploy approved projections as views on configured Unity Catalog sources. Deployment requires an eligible source connection and destination catalog assignment. Databricks also requires a SQL warehouse. Consumer grants remain a separate source-system operation. [Unity Catalog view deployment](docs/data-use-contract-owner-workflow.md#unity-catalog-view-deployment)

### Proposed

Risk-informed reviews, data minimization guidance and broader policy-aware provisioning are roadmap topics. [Proposed roadmap](ROADMAP.md)

## See the Marketplace

![Marketplace gallery showing the Use Cases portfolio, an ODPS release comparison, and a Data Use Contract approval with a column excluded](docs/screenshots/readme-marketplace-gallery.png)

[Use Cases overview](docs/screenshots/readme-use-case-overview.png) · [ODPS release comparison](docs/screenshots/readme-data-product-odps-changes.png) · [Data Use Contract owner review](docs/screenshots/readme-data-use-contract-approval.png)

- **Create Use Cases.** Define the business objective, owner and Activities. Link supporting Data Products and record the expected Business Value. [Use Cases](docs/use-cases.md)
- **Version Data Products and detect breaking changes.** Compare stored Open Data Product Specification (ODPS) declarations across releases. Compatibility checks flag changes such as removing a published field and require a new major version for breaking changes. [Data Product publication](docs/data-product-publication-ui.md#governed-changes)
- **Manage Data Use Contracts and fine-grained access.** Review requests, narrow the approved scope by table or column, and apply supported column masks and row filters. Approval records the decision in a new Open Data Contract Standard (ODCS) revision. [Owner review and access policies](docs/data-use-contract-owner-workflow.md#access-policies)
- **Deploy secure views into Unity Catalog.** For an eligible source and destination catalog, deploy a view that enforces approved column projections, supported masks and row filters at query time. An authorized operator grants consumers access to the view in Unity Catalog. [Unity Catalog view deployment](docs/data-use-contract-owner-workflow.md#unity-catalog-view-deployment)

## From data discovery to governed access

**Discover and request.** For the synthetic **Netherlands claims reporting** Use Case, a reporting team needs claim volumes and statuses for its Dutch portfolio. It opens **Claims Operations**, selects **Request access**, and chooses the Use Case's **Monthly claims report** Activity. Submitting the request creates a Data Use Contract and saves the requested scope as Revision 1 in Open Data Contract Standard (ODCS) v3.2.0. [Request access](docs/data-use-contracts.md#submit-a-request)

**Review what changes.** The requester can narrow the scope before submitting. In this example, the team requests all four columns in `claims`. The assigned Data Product Owner can further restrict their product's tables, columns and rows within the requested scope. The owner excludes `claimant_email`, adds a `country_code` filter for `NL`, and gives a reason. **Approve usage** records the changes and decision together in an immutable revision. The **Changes** view compares the stored YAML for the two selected revisions. [Owner review](docs/data-use-contract-owner-workflow.md#owner-review-and-finalization) · [Contract YAML comparison](docs/contract-yaml-changes.md)

**Requested (Revision 1) → Approved (Revision 2).** Abridged excerpt from the stored ODCS YAML. The changes are within the ODM-specific `marketplace/contractScope` custom property. The standard ODCS schema still describes the requested column.

```diff
         column_asset_id: 7
-        action: include
+        action: exclude
@@
-      row_filters: []
+      row_filters:
@@
-    filter_previews: []
+    filter_previews:
@@
+      where_preview: WHERE (`country_code` = :p0)
+      parameters:
+        p0: NL
```

The approved scope keeps `claim_id`, `claim_status` and `country_code` for Dutch claims and excludes `claimant_email` from the output. This is data minimization applied to a specific reporting purpose. The decision stays with the contract so the reporting team and owner can review it later.

**Enforce the approved scope at the source.** With a configured Unity Catalog source and destination catalog, ODM queues, deploys and verifies a view over the approved columns and rows. The saved credential needs source read and destination view creation permissions. Databricks also requires a usable SQL warehouse. An authorized operator grants the intended consumer access to the view. Any direct permissions on the underlying table continue to apply. This demo stops at approval. [Unity Catalog view deployment](docs/data-use-contract-owner-workflow.md#unity-catalog-view-deployment)

## Architecture

A Vue 3 and TypeScript client uses Vite for development and calls a FastAPI API. The server validates HTTP contracts with Pydantic, persists canonical metadata and governance state through SQLAlchemy and PostgreSQL, and manages database changes with Alembic. Domain-focused services share authorization, ownership and publication rules across the UI, API and MCP surface.

Provider adapters handle external metadata reads. The API can supervise durable background workloads, including scans and mapping jobs. Optional Qdrant indexing and configured model providers support semantic retrieval and assisted workflows. The production server can serve the built client alongside the API.

```mermaid
flowchart LR
    Browser[Vue and TypeScript client] --> API[FastAPI and domain services]
    Clients[API and MCP clients] --> API
    API --> DB[(PostgreSQL)]
    API --> Workers[Supervised background workers]
    Workers --> Sources[Metadata source adapters]
    Workers --> DB
    API --> Search[(Optional Qdrant)]
    Workers --> Search
    API --> Providers[Optional model providers]
```

OpenAPI drives generated TypeScript contracts. Connector boundaries keep external systems separate from the canonical catalogue, while shared authorization and transaction boundaries apply regardless of the caller. [Architecture overview](docs/solution-architecture.md) · [Deployment guide](docs/deployment.md)

## Authentication

Use local accounts or configure single sign-on with Microsoft Entra ID or
Google. A deployment can configure one of these two tested OIDC providers.
[Supported providers and sign-in modes](docs/oidc-authentication.md#supported-providers)

## Getting started

Install uv, Node.js with npm, curl and PostgreSQL 16 or newer. From the
Marketplace source directory, run the guided installer after creating a local
PostgreSQL role and database. [Prerequisites and database setup](docs/installation.md)

```bash
bash scripts/first-install.sh
```

The installer selects Python 3.12 through uv, installs locked dependencies,
applies migrations and starts both development servers. Open the address it
prints. If a port is busy, choose another with `--api-port` or `--client-port`.
Follow the installation guide to create the first local administrator.

After setup, run `npm run dev` from the project root to start the API and
client again. [Local startup and port options](docs/installation.md#run-locally)

- [Load a synthetic demo catalogue](docs/demo-data.md) in a separate disposable database.
- [Package and deploy](docs/deployment.md) the built application, including the [Linux Docker reference](docs/docker-deployment.md).
- [Validate changes](docs/development.md) with the project checks and isolated database tests.

## Contribute

You can help improve the client and server, build metadata connectors, test interoperability with open standards, or strengthen security, reliability, accessibility and performance. Tutorials, synthetic examples, reproducible bug reports and feedback from enterprise evaluations help shape the roadmap.

Use **Issues** for reproducible bugs and concrete enhancements. Use **Discussions**, where available, for questions and early ideas. [Contribution guide](CONTRIBUTING.md) · [Support](SUPPORT.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Private vulnerability reporting](SECURITY.md)

## Project status and license

The project is in its initial release phase. See the [changelog](CHANGELOG.md) for user-facing changes and the [roadmap](ROADMAP.md) for proposals. Provider-specific requirements are documented in the [deployment guide](docs/deployment.md).

ODM uses the [MIT license](LICENSE). Bundled third-party material carries the notices below.

## Third-party notices

- **Connector icons.** Connectors use a shared database glyph from the Lucide component library. Provider names identify supported integrations.
- **FOAF test fixture.** The Friend of a Friend (FOAF) vocabulary is credited to Dan Brickley and Libby Miller. The upstream specification and accompanying RDF documentation use Creative Commons Attribution 1.0 Generic. [Fixture attribution](server/tests/fixtures/README.md) · [CC BY 1.0 license](https://creativecommons.org/licenses/by/1.0/)
- **Microsoft sign-in logo.** The Microsoft logo is a trademark of the Microsoft group of companies. The sign-in option uses the official Microsoft symbol provided for app integrations. [Microsoft sign-in branding guidelines](https://learn.microsoft.com/en-us/entra/identity-platform/howto-add-branding-in-apps) · [Microsoft trademark and brand guidelines](https://www.microsoft.com/en-us/legal/intellectualproperty/trademarks)
- **Bitol schemas.** The bundled Open Data Contract Standard (ODCS) and Open Data Product Standard (ODPS) schemas are licensed under Apache License 2.0. [ODCS license](server/app/data_use_contracts/odcs/LICENSE) · [ODPS license](server/app/data_products/odps/LICENSE)
