from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import TYPE_CHECKING
from typing import Literal as LiteralType
from urllib.parse import unquote, urlsplit

from app.taxonomy.schemas import TaxonomyImportIssue

if TYPE_CHECKING:
    from rdflib import Graph, Literal, URIRef

RDFS_CLASS = "http://www.w3.org/2000/01/rdf-schema#Class"
RDFS_SUBCLASS = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
RDFS_COMMENT = "http://www.w3.org/2000/01/rdf-schema#comment"
RDFS_DOMAIN = "http://www.w3.org/2000/01/rdf-schema#domain"
RDFS_RANGE = "http://www.w3.org/2000/01/rdf-schema#range"
OWL_CLASS = "http://www.w3.org/2002/07/owl#Class"
OWL_THING = "http://www.w3.org/2002/07/owl#Thing"
OWL_OBJECT_PROPERTY = "http://www.w3.org/2002/07/owl#ObjectProperty"
OWL_TRANSITIVE_PROPERTY = "http://www.w3.org/2002/07/owl#TransitiveProperty"
OWL_SYMMETRIC_PROPERTY = "http://www.w3.org/2002/07/owl#SymmetricProperty"
OWL_INVERSE_OF = "http://www.w3.org/2002/07/owl#inverseOf"
SKOS_BROADER = "http://www.w3.org/2004/02/skos/core#broader"
SKOS_NARROWER = "http://www.w3.org/2004/02/skos/core#narrower"
SKOS_RELATED = "http://www.w3.org/2004/02/skos/core#related"
DC_DESCRIPTION = "http://purl.org/dc/terms/description"
MAX_RDF_STATEMENTS = 20_000
BUILTIN_TYPE_SETTINGS: dict[str, dict[str, object]] = {
    RDFS_SUBCLASS: {
        "key": "is_a",
        "label": "Is a",
        "inverse_label": "Has subtype",
        "description": (
            "Indicates that the subject term is a specialization of the object term."
        ),
        "hierarchical": True,
        "acyclic": True,
        "allow_self": False,
    },
    SKOS_BROADER: {
        "key": "broader",
        "label": "Broader",
        "inverse_label": "Narrower",
        "description": "Links a term to a concept with a broader meaning.",
        "hierarchical": True,
        "acyclic": True,
        "allow_self": False,
    },
    SKOS_RELATED: {
        "key": "related",
        "label": "Related to",
        "inverse_label": "Related to",
        "description": "Indicates a non-hierarchical semantic relationship between terms.",
        "hierarchical": False,
        "acyclic": False,
        "allow_self": False,
    },
}


@dataclass(frozen=True)
class ParsedTerm:
    source_uri: str
    name: str
    definition: str


@dataclass(frozen=True)
class ParsedRelationshipType:
    source_uri: str
    key: str
    label: str
    description: str
    inverse_label: str | None = None
    hierarchical: bool = False
    acyclic: bool = False
    allow_self: bool = False


@dataclass(frozen=True)
class ParsedRelationship:
    subject_source_uri: str
    relationship_type_key: str
    object_source_uri: str
    symmetric: bool = False
    predicate_uri: str = ""
    source_subject_uri: str = field(default="", compare=False)
    source_object_uri: str = field(default="", compare=False)

    @property
    def statement_subject(self) -> str:
        return self.source_subject_uri or self.subject_source_uri

    @property
    def statement_object(self) -> str:
        return self.source_object_uri or self.object_source_uri


@dataclass(frozen=True)
class ParsedProperty:
    source_uri: str
    key: str
    label: str
    kind: LiteralType["object", "datatype", "rdf"]
    domains: list[str]
    ranges: list[str]
    archaic: bool


@dataclass
class ParsedTaxonomy:
    terms: list[ParsedTerm] = field(default_factory=list)
    relationship_types: list[ParsedRelationshipType] = field(default_factory=list)
    relationships: list[ParsedRelationship] = field(default_factory=list)
    warnings: list[TaxonomyImportIssue] = field(default_factory=list)
    errors: list[TaxonomyImportIssue] = field(default_factory=list)
    properties: list[ParsedProperty] = field(default_factory=list)


class RdfSyntaxError(ValueError):
    pass


class RdfLimitError(ValueError):
    """The Turtle input exceeded the supported parser budget."""


def unique_property_key(uri: str, base: str, occupied: set[str]) -> str:
    if base and base not in occupied:
        return base
    digest = sha256(uri.encode()).hexdigest()
    for length in range(12, 61, 4):
        candidate = f"{(base or 'property')[: 63 - length]}_{digest[:length]}"
        if candidate not in occupied:
            return candidate
    raise ValueError("Unable to allocate a unique property key.")


def select_language_value(values: list[Literal]) -> str | None:
    """Select an English value, then an untagged value, then the first literal."""
    if not values:
        return None
    for value in values:
        if value.language and value.language.lower().split("-")[0] == "en":
            return str(value).strip() or None
    for value in values:
        if not value.language:
            return str(value).strip() or None
    return str(values[0]).strip() or None


def local_name(uri: str) -> str:
    parsed = urlsplit(uri)
    candidate = parsed.fragment or parsed.path.rstrip("/").rsplit("/", 1)[-1]
    if not candidate and ":" in uri:
        candidate = uri.rsplit(":", 1)[-1]
    candidate = unquote(candidate).replace("_", " ").replace("-", " ")
    candidate = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", candidate)
    return " ".join(candidate.split()).strip()


def _key_for(uri: str, label: str) -> str:
    base = local_name(uri) or label
    base = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", base)
    key = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").lower()
    if not key:
        return ""
    if not key[0].isalpha():
        key = f"relationship_{key}"
    return key[:64].rstrip("_")


def _literal_values(graph: Graph, subject: URIRef, predicate: URIRef) -> list[Literal]:
    from rdflib import Literal

    return sorted(
        [
            value
            for value in graph.objects(subject, predicate)
            if isinstance(value, Literal)
        ],
        key=lambda value: (value.language or "", str(value), str(value.datatype or "")),
    )


def _property_type(
    graph: Graph, property_uri: URIRef, parsed: ParsedTaxonomy
) -> ParsedRelationshipType:
    from rdflib import RDFS, URIRef
    from rdflib.namespace import OWL

    uri = str(property_uri)
    built_in = BUILTIN_TYPE_SETTINGS.get(uri)
    if built_in is not None:
        return ParsedRelationshipType(source_uri=uri, **built_in)  # type: ignore[arg-type]

    label = select_language_value(_literal_values(graph, property_uri, RDFS.label))
    if not label:
        label = local_name(uri)
        if label:
            parsed.warnings.append(
                TaxonomyImportIssue(
                    message=f"Relationship property has no label; using “{label}”.",
                    resource=uri,
                )
            )
    if not label:
        parsed.errors.append(
            TaxonomyImportIssue(
                message="Relationship property has no usable label or URI name.",
                resource=uri,
                resolution="Add an rdfs:label literal to this property.",
            )
        )
        label = "Imported relationship"

    description = select_language_value(
        _literal_values(graph, property_uri, RDFS.comment)
    )
    if not description:
        description = f"Imported relationship type for {label}."

    inverse_label = None
    inverse_uri = min(
        (
            node
            for node in graph.objects(property_uri, OWL.inverseOf)
            if isinstance(node, URIRef)
        ),
        key=str,
        default=None,
    )
    if isinstance(inverse_uri, URIRef):
        inverse_label = select_language_value(
            _literal_values(graph, inverse_uri, RDFS.label)
        ) or local_name(str(inverse_uri))
        if not inverse_label:
            inverse_label = None

    key = _key_for(uri, label)
    if len(label) > 255:
        parsed.errors.append(
            TaxonomyImportIssue(
                message="Relationship type label exceeds 255 characters.",
                resource=uri,
                resolution="Shorten the rdfs:label literal to at most 255 characters.",
            )
        )
    if inverse_label and len(inverse_label) > 255:
        parsed.errors.append(
            TaxonomyImportIssue(
                message="Relationship inverse label exceeds 255 characters.",
                resource=uri,
                predicate=str(OWL.inverseOf),
                object=str(inverse_uri),
                resolution="Provide an inverse property label of at most 255 characters.",
            )
        )
    return ParsedRelationshipType(
        source_uri=uri,
        key=key,
        label=label,
        description=description,
        inverse_label=inverse_label,
    )


class RdfTaxonomyParser:
    def parse_turtle(
        self, content: bytes, *, skip_archaic_terms: bool = False
    ) -> ParsedTaxonomy:
        from rdflib import RDF, RDFS, BNode, Graph, URIRef
        from rdflib.exceptions import ParserError
        from rdflib.namespace import DCTERMS, OWL, SKOS
        from rdflib.plugins.parsers.notation3 import BadSyntax

        class BoundedGraph(Graph):
            emitted = 0

            def add(self, triple):
                # Count parser output, including anonymous restrictions and repeated statements.
                self.emitted += 1
                if self.emitted > MAX_RDF_STATEMENTS:
                    raise RdfLimitError(
                        "The taxonomy exceeds the 20,000-statement limit."
                    )
                return super().add(triple)

        def display(node: object) -> str:
            # Anonymous expressions are diagnostic context only and never become catalogue IDs.
            return "[anonymous RDF node]" if isinstance(node, BNode) else str(node)

        graph = BoundedGraph()
        try:
            graph.parse(data=content, format="turtle")
        except RdfLimitError:
            raise
        except RecursionError as error:
            raise RdfLimitError(
                "The taxonomy exceeds the supported nesting depth."
            ) from error
        except (BadSyntax, ParserError, ValueError, UnicodeDecodeError) as error:
            raise RdfSyntaxError("The uploaded file is not valid Turtle.") from error
        # Stable diagnostic text avoids expensive blank-node canonicalization of unsupported expressions.
        ordered = sorted(graph, key=lambda triple: tuple(map(display, triple)))

        parsed = ParsedTaxonomy()
        status_predicate = URIRef(
            "http://www.w3.org/2003/06/sw-vocab-status/ns#term_status"
        )
        archaic = {
            subject
            for subject, value in graph.subject_objects(status_predicate)
            if str(value).lower() == "archaic"
        }
        if skip_archaic_terms:
            for subject in sorted(archaic, key=display):
                parsed.warnings.append(
                    TaxonomyImportIssue(
                        message="Archaic term skipped by request.",
                        resource=display(subject),
                        category="information",
                        predicate=str(status_predicate),
                        object="archaic",
                        resolution="Disable skip archaic terms to include it.",
                    )
                )
        class_uris = {
            subject
            for class_type in (OWL.Class, URIRef(RDFS_CLASS), SKOS.Concept)
            for subject in graph.subjects(RDF.type, class_type)
            if isinstance(subject, URIRef)
            and str(subject) != OWL_THING
            and not (skip_archaic_terms and subject in archaic)
        }

        by_uri: dict[str, ParsedTerm] = {}
        for resource in sorted(class_uris, key=str):
            uri = str(resource)
            label = select_language_value(
                _literal_values(graph, resource, SKOS.prefLabel)
            ) or select_language_value(_literal_values(graph, resource, RDFS.label))
            if not label:
                label = local_name(uri)
                if label:
                    parsed.warnings.append(
                        TaxonomyImportIssue(
                            message=f"Class has no label; using “{label}”.",
                            resource=uri,
                        )
                    )
            if not label:
                parsed.errors.append(
                    TaxonomyImportIssue(
                        message="Class has no usable label or URI name.",
                        resource=uri,
                        resolution="Add a skos:prefLabel or rdfs:label literal to this class.",
                    )
                )
                continue

            definition = (
                select_language_value(_literal_values(graph, resource, SKOS.definition))
                or select_language_value(
                    _literal_values(graph, resource, DCTERMS.description)
                )
                or select_language_value(_literal_values(graph, resource, RDFS.comment))
            )
            if not definition:
                definition = f"Imported concept: {label}."
                parsed.warnings.append(
                    TaxonomyImportIssue(
                        message="No definition found; a neutral definition will be used.",
                        resource=uri,
                    )
                )
            if len(label) > 255:
                parsed.errors.append(
                    TaxonomyImportIssue(
                        message="Business term name exceeds 255 characters.",
                        resource=uri,
                        resolution="Shorten the class label to at most 255 characters.",
                    )
                )
            if len(definition.encode("utf-8")) > 65_535:
                parsed.errors.append(
                    TaxonomyImportIssue(
                        message="Business term definition exceeds the database limit.",
                        resource=uri,
                        resolution="Shorten the class definition to at most 65,535 UTF-8 bytes.",
                    )
                )
            term = ParsedTerm(uri, label, definition)
            by_uri[uri] = term

        parsed.terms = list(by_uri.values())
        declared_properties = {
            subject
            for property_type in (
                OWL.ObjectProperty,
                OWL.DatatypeProperty,
                RDF.Property,
                OWL.TransitiveProperty,
                OWL.SymmetricProperty,
            )
            for subject in graph.subjects(RDF.type, property_type)
            if isinstance(subject, URIRef)
            and not (skip_archaic_terms and subject in archaic)
        }

        unsupported_predicates = {
            OWL.equivalentClass,
            OWL.equivalentProperty,
            OWL.sameAs,
            OWL.disjointWith,
            OWL.unionOf,
            OWL.intersectionOf,
            OWL.complementOf,
            OWL.onProperty,
            OWL.someValuesFrom,
            OWL.allValuesFrom,
        }
        custom_predicates = {
            predicate
            for subject, predicate, obj in graph
            if predicate
            not in (
                RDF.type,
                RDFS.subClassOf,
                SKOS.broader,
                SKOS.narrower,
                SKOS.related,
                RDFS.label,
                RDFS.comment,
                SKOS.prefLabel,
                SKOS.definition,
                DCTERMS.description,
                OWL.inverseOf,
                RDFS.domain,
                RDFS.range,
            )
            and predicate not in unsupported_predicates
            and not (skip_archaic_terms and predicate in archaic)
            and subject in class_uris
            and obj in class_uris
            and isinstance(predicate, URIRef)
        }
        property_uris = declared_properties | custom_predicates
        type_by_uri: dict[str, ParsedRelationshipType] = {}
        occupied = {str(settings["key"]) for settings in BUILTIN_TYPE_SETTINGS.values()}
        for property_uri in sorted(property_uris, key=str):
            relationship_type = _property_type(graph, property_uri, parsed)
            key = unique_property_key(
                str(property_uri), relationship_type.key, occupied
            )
            occupied.add(key)
            relationship_type = replace(relationship_type, key=key)
            kind = (
                "datatype"
                if (property_uri, RDF.type, OWL.DatatypeProperty) in graph
                else "object"
                if (property_uri, RDF.type, OWL.ObjectProperty) in graph
                else "rdf"
            )
            if (property_uri, RDF.type, OWL.DatatypeProperty) in graph and (
                property_uri,
                RDF.type,
                OWL.ObjectProperty,
            ) in graph:
                parsed.errors.append(
                    TaxonomyImportIssue(
                        message="A property is declared as both object and datatype property.",
                        resource=str(property_uri),
                        predicate=str(RDF.type),
                        object=str(OWL.DatatypeProperty),
                        resolution="Choose one property classification in the source ontology.",
                    )
                )
            parsed.properties.append(
                ParsedProperty(
                    str(property_uri),
                    key,
                    relationship_type.label,
                    kind,
                    sorted(
                        display(value)
                        for value in graph.objects(property_uri, RDFS.domain)
                    ),
                    sorted(
                        display(value)
                        for value in graph.objects(property_uri, RDFS.range)
                    ),
                    property_uri in archaic,
                )
            )
            if kind != "datatype":
                type_by_uri[str(property_uri)] = relationship_type

        relationships: set[ParsedRelationship] = set()
        recognized_predicates = {
            RDF.type,
            RDFS.subClassOf,
            SKOS.broader,
            SKOS.narrower,
            SKOS.related,
            RDFS.label,
            RDFS.comment,
            SKOS.prefLabel,
            SKOS.definition,
            DCTERMS.description,
            OWL.inverseOf,
            RDFS.domain,
            RDFS.range,
            status_predicate,
        } | property_uris
        for subject, predicate, obj in ordered:
            unsupported_value = predicate in property_uris and (
                str(predicate) not in type_by_uri or not isinstance(obj, URIRef)
            )
            unsupported_type = predicate == RDF.type and obj in {
                OWL.Restriction,
                OWL.InverseFunctionalProperty,
                OWL.FunctionalProperty,
                OWL.TransitiveProperty,
            }
            if (
                predicate in unsupported_predicates
                or predicate not in recognized_predicates
                or unsupported_value
                or unsupported_type
                or (
                    predicate
                    in (RDFS.subClassOf, SKOS.broader, SKOS.narrower, SKOS.related)
                    and not isinstance(obj, URIRef)
                )
            ):
                parsed.warnings.append(
                    TaxonomyImportIssue(
                        message="Unsupported RDF statement; no equivalence merge or assertion will be created.",
                        resource=display(subject),
                        category="unsupported",
                        subject=display(subject),
                        predicate=str(predicate),
                        object=display(obj),
                        resolution="Retain it in the source ontology; this importer skips the statement.",
                    )
                )

        for subject, predicate, obj in ordered:
            if predicate in unsupported_predicates:
                continue
            if not isinstance(subject, URIRef) or not isinstance(obj, URIRef):
                continue
            if str(subject) not in by_uri:
                continue
            if skip_archaic_terms and (obj in archaic or predicate in archaic):
                continue
            if predicate == RDFS.subClassOf and str(obj) == OWL_THING:
                parsed.warnings.append(
                    TaxonomyImportIssue(
                        message="Subclass of owl:Thing omitted: owl:Thing is the universal class, not a business term.",
                        resource=str(subject),
                        category="information",
                        subject=str(subject),
                        predicate=str(predicate),
                        object=str(obj),
                        resolution="No action needed; retain the universal superclass in the source ontology.",
                    )
                )
                continue

            if predicate == RDFS.subClassOf:
                edge = ParsedRelationship(
                    str(subject), "is_a", str(obj), predicate_uri=str(predicate)
                )
            elif predicate == SKOS.broader:
                edge = ParsedRelationship(
                    str(subject), "broader", str(obj), predicate_uri=str(predicate)
                )
            elif predicate == SKOS.narrower:
                edge = ParsedRelationship(
                    str(obj), "broader", str(subject), predicate_uri=str(predicate)
                )
            elif predicate == SKOS.related:
                edge = ParsedRelationship(
                    str(subject),
                    "related",
                    str(obj),
                    symmetric=True,
                    predicate_uri=str(predicate),
                )
            elif str(predicate) in type_by_uri:
                type_info = type_by_uri[str(predicate)]
                symmetric = (predicate, RDF.type, OWL.SymmetricProperty) in graph
                edge = ParsedRelationship(
                    str(subject),
                    type_info.key,
                    str(obj),
                    symmetric=symmetric,
                    predicate_uri=str(predicate),
                )
            else:
                continue
            edge = replace(
                edge, source_subject_uri=str(subject), source_object_uri=str(obj)
            )
            if edge.symmetric and edge.object_source_uri < edge.subject_source_uri:
                edge = replace(
                    edge,
                    subject_source_uri=edge.object_source_uri,
                    object_source_uri=edge.subject_source_uri,
                )
            relationships.add(edge)

        for uri in (RDFS_SUBCLASS, SKOS_BROADER, SKOS_RELATED):
            if any(
                rel.relationship_type_key == BUILTIN_TYPE_SETTINGS[uri]["key"]
                for rel in relationships
            ):
                setting = BUILTIN_TYPE_SETTINGS[uri]
                type_by_uri[uri] = ParsedRelationshipType(source_uri=uri, **setting)  # type: ignore[arg-type]

        parsed.relationship_types = sorted(
            type_by_uri.values(), key=lambda item: (item.key, item.source_uri)
        )
        parsed.relationships = sorted(
            relationships,
            key=lambda item: (
                item.relationship_type_key,
                item.subject_source_uri,
                item.object_source_uri,
            ),
        )
        for issues, informational in ((parsed.warnings, True), (parsed.errors, False)):
            for issue in issues:
                if issue.predicate != "import":
                    continue
                issue.predicate = (
                    RDFS_LABEL if "label" in issue.message else RDFS_COMMENT
                )
                issue.object = issue.resource or "missing literal"
                if informational:
                    issue.category = "information"
                    issue.resolution = "Review the fallback value in the preview, or provide an explicit label/definition."
        return parsed
