# Pinned official ODCS schema

- Generation standard: ODCS v3.2.0, JSON Schema draft 2019-09.
- Immutable upstream release commit: `f0bdad95346905d500be5ef4b2c2d9b1d95223b7`.
- Source: https://github.com/bitol-io/open-data-contract-standard/blob/f0bdad95346905d500be5ef4b2c2d9b1d95223b7/schema/odcs-json-schema-v3.2.0.json
- SHA-256: `edb41f33ec46e84780e99872ab2bd67f074959d2bf3e9c9fc54e61f8982b0d93`.
- License: upstream Apache 2.0, included unchanged in `LICENSE`.

Both schema files are unmodified copies. Do not format or silently replace them.
`PinnedODCSValidator` verifies the digest and prevents remote schema retrieval.

The retained v3.1.0 pin is commit `b9d3ffc5aabe9e058afe4469cabe5a218fe9946d`,
SHA-256 `2cb7dd6fe43344d2233e0406438622681dc3ebadcf8f0d606a15b40c8f6752c0`.
It validates existing v3.1 revisions without rewriting historical documents.
Receipts identify the actual schema used, rather than attributing the latest pin
to an older document. Generation always uses v3.2.0.

Marketplace metadata uses official v3.2 `customProperties` entries with
`vendor: marketplace`. Typed policies are also persisted in revision sidecars;
semantic validation requires both copies to agree. See
[the generation and upgrade guide](../../../../docs/data-use-contract-generation.md).
