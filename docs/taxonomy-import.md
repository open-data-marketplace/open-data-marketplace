# Importing Taxonomies

[Marketplace guide](README.md) → [Business Glossaries](glossaries.md) → Importing Taxonomies

Taxonomy import helps Data Stewards bring an existing vocabulary into a glossary without re-entering every concept and relationship. The application validates an uploaded Turtle (`.ttl`) file, previews how it maps into the catalogue and imports eligible content as drafts for review.

An administrator or a user with the appropriate active responsibility in the glossary's exact domain can validate and import. Read access to a glossary or named ownership alone is insufficient. See [Roles and Responsibilities](roles-and-responsibilities.md).

## Prepare the vocabulary

Choose the destination glossary and check that its business scope matches the vocabulary. Each Turtle file can contain up to **10 MiB** and **20,000 parsed RDF statements**, including repeated statements and those generated for nested expressions. Split larger or deeply nested vocabularies before importing. The importer reads the uploaded file without retrieving external ontologies or following `owl:imports` links. Anonymous RDF expressions appear as unnamed nodes in diagnostics.

Review the source's language and naming before importing. The importer prefers English labels and definitions, then untagged text, then the first available value. A missing name can fall back to the source identifier's local name. A missing definition receives a neutral generated description and a warning. These fallbacks still need business review.

| Source content                                     | Marketplace interpretation                                                     |
| -------------------------------------------------- | ------------------------------------------------------------------------------ |
| OWL/RDFS classes and SKOS concepts                 | Business Terms in the destination glossary.                                    |
| Labels and definitions                             | Proposed term names and definitions.                                           |
| Subclass assertions                                | Hierarchical `is_a` relationships.                                             |
| SKOS broader and narrower assertions               | Hierarchical `broader` relationships, oriented to the broader concept.         |
| SKOS related assertions                            | A symmetric `related` relationship type.                                       |
| Object and generic RDF properties                  | Distinct relationship types.                                                   |
| Datatype properties, domain and range declarations | Property-schema metadata; they do not create term relationships by themselves. |

Full source identifiers preserve identity. Two concepts or properties with the same label are not automatically merged. `owl:Thing` represents the universal class and does not become a Business Term; its subclass edges are omitted with a warning.

## Validate before importing

1. Open the destination glossary and choose **Import taxonomy**.
2. Select or drop a `.ttl` file. File selection starts validation.
3. Review the discovered concepts, relationship types and planned relationships.
4. Read both warnings and blocking errors, including the affected source identifiers and proposed resolutions.
5. Resolve external references and decide whether to skip terms marked archaic.
6. Validate again after changing the file or any resolution option.
7. When validation is ready, review the final plan and choose the import-draft action.

Validation does not create catalogue records. It prepares a signed preview tied to the file, options and saved state. If that state changes before import, the application can reject the preview; validate again rather than submitting an old plan repeatedly.

## Resolve external references

Some assertions refer to concepts that are not defined in the uploaded vocabulary. Choose an explicit treatment for each unresolved reference:

| Choice                  | Consequence                                                                                       |
| ----------------------- | ------------------------------------------------------------------------------------------------- |
| Map to an existing term | Supply the ID of a readable, non-archived Business Term. A target may belong to another glossary. |
| Create reference        | Create a draft term whose definition identifies the external source.                              |
| Skip                    | Omit the reference and assertions involving it.                                                   |

An assertion's subject must belong to the selected glossary. Saved mappings cannot be remapped or skipped during a repeat import; a previous create-reference choice reuses its saved binding. Copying a similar label from another glossary is not a substitute for choosing the correct identity.

Terms marked archaic are included by default. Opt into skipping them when that matches the intended vocabulary scope, and review the resulting plan again.

## Interpret diagnostics

**Syntax** problems concern the Turtle file itself. **Mapping** problems concern unresolved references or policy conflicts. **Unsupported** diagnostics identify source constructs the application cannot represent. **Information** diagnostics explain other import choices.

Unsupported equivalence, restrictions and similar statements are warned and skipped. The importer does not turn them into inferred business rules. Hierarchy cycles block import and require correction. A valid parse therefore does not by itself mean the vocabulary can be imported without review.

## Review the result and publish

Import writes the accepted changes in one transaction. A failed import rolls back that transaction. After a connection error or uncertain response, inspect the glossary before repeating an import.

The result reports created and reused terms and relationship types, created and skipped relationships, warnings and errors. New terms and term assertions remain drafts. Review their meaning and direction, then follow [Business Term publication](business-terms.md#revise-and-publish-a-definition) and the [glossary relationship workflow](glossaries.md#create-and-review-term-relationships).

Repeating an import reuses saved identities and skips duplicate assertions. It preserves reviewed content and existing relationship-type settings. It does not publish drafts or reopen pending or completed relationship retirements. A retired predicate can remain recorded as source metadata while refusing new assertions.

Implementation and integration details are available in the [taxonomy import reference](../server/README.md#owlrdf-taxonomy-import) and [input and preview schemas](../server/app/taxonomy/schemas.py).
