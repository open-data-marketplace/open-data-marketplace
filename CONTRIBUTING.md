# Contributing to Open Data Marketplace

Open Data Marketplace welcomes contributions from individuals, enterprises and
technology partners. [Project governance](GOVERNANCE.md) explains who reviews
decisions and how to propose significant changes.

## Set up a workspace

1. Follow [installation](docs/installation.md) and [development validation](docs/development.md). Use PostgreSQL 16 or newer and the repository's locked environments.
2. Keep local credentials in ignored configuration. Use synthetic data for examples, screenshots and tests. Use an isolated PostgreSQL test database for integration and migration checks.
3. Use the [architecture guide](docs/solution-architecture.md) and [domain glossary](GLOSSARY.md) to find the module that owns the workflow. The Vue application is in `client/src/`, FastAPI feature modules are in `server/app/` and operator guidance is in `docs/`.

For a first Vue contribution, [trace a protected page](docs/development.md#trace-a-protected-page) from a local browser fixture through routing, the component and the API.

## Choose the right channel

Start with [Support](SUPPORT.md) to choose between Discussions, Issues and
private reporting. For a first contribution, pick a reproducible defect, a
documentation gap or a scoped [roadmap topic](ROADMAP.md). Check for an existing
issue and share what you intend to change.

## Propose a change or report a bug

Describe the user workflow, the expected outcome and the observed behavior. Include versions and a minimal reproduction with synthetic data. For a feature, explain the user need, affected roles and permissions, alternatives considered, and any compatibility impact. Discuss significant changes to architecture, authorization, persistence, deployment, external APIs or domain rules with maintainers before implementation. Use [private reporting guidance](SECURITY.md) for security issues.

## Submit a pull request

- Keep a PR focused. Describe the affected workflow, report exact validation commands, and include responsive screenshots for visible changes.
- Follow the root [repository instructions](AGENTS.md) and the [client](client/AGENTS.md), [server](server/AGENTS.md) and [docs](docs/AGENTS.md) guides. Use the [domain glossary](GLOSSARY.md) and existing conventions.
- Reuse domain services for shared business rules. Keep API routes focused, enforce authorization on the server, and regenerate client types from OpenAPI when contracts change. Use existing theme roles and accessible controls in the client.
- Preserve existing API, MCP and deployment contracts. Discuss deliberate compatibility changes in the proposal and document migration or transition steps for affected consumers.
- Use Alembic for schema changes. Review constraints, defaults, upgrade paths and existing data, and verify migrations against an isolated PostgreSQL database.
- Add focused regression tests for changed behavior and run the relevant lint, type, build and test commands. Run Playwright for UI changes at affected desktop and mobile sizes in light and dark modes. Explain checks that were unavailable.
- Update the guide that owns the workflow. Record an architecture decision in the relevant documentation for significant changes to persistent models, trust boundaries, integration contracts or system structure. Include the context, options and consequences. Coordinate an ADR location with maintainers when an area has no established convention.

Reviewers may ask for clarification or a smaller change. See the [community standards](CODE_OF_CONDUCT.md).
