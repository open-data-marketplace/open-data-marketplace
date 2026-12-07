from hashlib import sha256
from pathlib import Path

import pytest

pytest.importorskip("rdflib")

from app.taxonomy import rdf_parser
from app.taxonomy.rdf_parser import RdfLimitError, RdfTaxonomyParser

parser = RdfTaxonomyParser()


def test_parser_enforces_statement_budget(monkeypatch) -> None:
    # Two ordinary triples fit exactly and the same vocabulary is rejected at a smaller limit.
    content = b"""@prefix ex: <https://example.test/> .
    ex:Customer a <http://www.w3.org/2002/07/owl#Class> ; ex:note "Example" ."""
    monkeypatch.setattr(rdf_parser, "MAX_RDF_STATEMENTS", 2)
    assert parser.parse_turtle(content).terms[0].name == "Customer"
    monkeypatch.setattr(rdf_parser, "MAX_RDF_STATEMENTS", 1)
    with pytest.raises(RdfLimitError, match="statement limit"):
        parser.parse_turtle(content)


def test_parses_classes_languages_fallbacks_and_subclass_edges() -> None:
    taxonomy = parser.parse_turtle(
        b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        ex:Parent a owl:Class ;
          skos:prefLabel "Parent"@fr, "Parent concept"@en ;
          skos:definition "English definition"@en .
        ex:child_term a rdfs:Class ; rdfs:subClassOf ex:Parent .
        """
    )

    terms = {term.source_uri: term for term in taxonomy.terms}
    assert terms["https://example.test/Parent"].name == "Parent concept"
    assert terms["https://example.test/Parent"].definition == "English definition"
    assert terms["https://example.test/child_term"].name == "child term"
    assert terms["https://example.test/child_term"].definition == (
        "Imported concept: child term."
    )
    assert [
        (edge.subject_source_uri, edge.relationship_type_key, edge.object_source_uri)
        for edge in taxonomy.relationships
    ] == [("https://example.test/child_term", "is_a", "https://example.test/Parent")]
    assert any("no label" in warning.message.lower() for warning in taxonomy.warnings)
    assert any(
        "no definition" in warning.message.lower() for warning in taxonomy.warnings
    )


def test_normalizes_skos_directions_and_deduplicates_symmetric_related_edges() -> None:
    taxonomy = parser.parse_turtle(
        b"""
        @prefix ex: <https://example.test/> .
        @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        ex:A rdf:type skos:Concept .
        ex:B rdf:type skos:Concept .
        ex:C rdf:type skos:Concept .
        ex:A skos:narrower ex:B ; skos:related ex:B .
        ex:B skos:related ex:A ; skos:broader ex:C .
        """
    )

    assert {
        (edge.subject_source_uri, edge.relationship_type_key, edge.object_source_uri)
        for edge in taxonomy.relationships
    } == {
        ("https://example.test/B", "broader", "https://example.test/A"),
        ("https://example.test/B", "broader", "https://example.test/C"),
        ("https://example.test/A", "related", "https://example.test/B"),
    }
    assert len(taxonomy.relationships) == 3
    assert {item.key for item in taxonomy.relationship_types} == {"broader", "related"}


def test_reads_custom_object_property_metadata_without_dereferencing_imports() -> None:
    taxonomy = parser.parse_turtle(
        b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:ontology owl:imports <https://unavailable.invalid/remote.ttl> .
        ex:A a owl:Class ; rdfs:label "A" .
        ex:B a owl:Class ; rdfs:label "B" .
        ex:owns a owl:ObjectProperty, owl:SymmetricProperty ;
          rdfs:label "Owns"@en ;
          rdfs:comment "A custom relation." ;
          owl:inverseOf ex:ownedBy .
        ex:ownedBy rdfs:label "Owned by"@en .
        ex:A ex:owns ex:B .
        ex:B ex:owns ex:A .
        """
    )

    relationship_type = next(
        item for item in taxonomy.relationship_types if item.key == "owns"
    )
    assert relationship_type.label == "Owns"
    assert relationship_type.description == "A custom relation."
    assert relationship_type.inverse_label == "Owned by"
    assert len(taxonomy.relationships) == 1
    assert taxonomy.relationships[0].symmetric


def test_reports_unsupported_statements_and_rejects_invalid_turtle() -> None:
    taxonomy = parser.parse_turtle(
        b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:A a owl:Class ; rdfs:label "A" ; ex:unknown "ignored" .
        """
    )
    assert any(
        "unsupported" in warning.message.lower() for warning in taxonomy.warnings
    )

    with pytest.raises(Exception, match=r".+"):
        parser.parse_turtle(b"this is not valid Turtle [")


FOAF_STYLE = (Path(__file__).parents[1] / "fixtures" / "foaf_style.ttl").read_bytes()
FOAF = (Path(__file__).parents[1] / "fixtures" / "foaf.ttl").read_bytes()


def test_exact_user_supplied_foaf_file_parses_without_identity_loss() -> None:
    assert (
        sha256(FOAF).hexdigest()
        == "3bb63097042f217c14e63c7642d3bec61ca0d664d080eb79ea7a83c9e29bda6a"
    )
    parsed = parser.parse_turtle(FOAF)
    assert not parsed.errors
    assert len(parsed.terms) == 15
    assert len(parsed.properties) == 62
    assert len(parsed.relationships) == 9
    assert {
        kind: sum(item.kind == kind for item in parsed.properties)
        for kind in ("object", "datatype", "rdf")
    } == {
        "object": 33,
        "datatype": 27,
        "rdf": 2,
    }
    by_uri = {item.source_uri: item for item in parsed.properties}
    family = by_uri["http://xmlns.com/foaf/0.1/familyName"]
    archaic_family = by_uri["http://xmlns.com/foaf/0.1/family_name"]
    assert family.kind == archaic_family.kind == "datatype"
    assert family.key != archaic_family.key
    assert not family.archaic and archaic_family.archaic
    assert len({item.key for item in parsed.properties}) == 62
    assert all(
        item.source_uri != "http://www.w3.org/2002/07/owl#Thing"
        for item in parsed.terms
    )
    assert any(
        issue.object == "http://www.w3.org/2002/07/owl#Thing"
        for issue in parsed.warnings
    )
    assert any(
        issue.predicate.endswith("#equivalentClass") and issue.category == "unsupported"
        for issue in parsed.warnings
    )
    assert parsed == parser.parse_turtle(FOAF)


def test_exact_foaf_archaic_option_skips_only_requested_terms() -> None:
    parsed = parser.parse_turtle(FOAF, skip_archaic_terms=True)
    assert not parsed.errors
    assert "http://xmlns.com/foaf/0.1/familyName" in {
        item.source_uri for item in parsed.properties
    }
    assert "http://xmlns.com/foaf/0.1/family_name" not in {
        item.source_uri for item in parsed.properties
    }
    assert all(not item.archaic for item in parsed.properties)


def test_foaf_style_syntax_and_property_identity_classification() -> None:
    taxonomy = parser.parse_turtle(FOAF_STYLE)
    assert not taxonomy.errors
    properties = {item.source_uri: item for item in taxonomy.properties}
    namespace = "http://xmlns.com/foaf/0.1/"
    assert properties[namespace + "familyName"].kind == "datatype"
    assert properties[namespace + "family_name"].kind == "rdf"
    assert properties[namespace + "knows"].kind == "object"
    assert (
        properties[namespace + "familyName"].key
        != properties[namespace + "family_name"].key
    )
    assert len({item.key for item in properties.values()}) == 3
    assert namespace + "familyName" not in {
        item.source_uri for item in taxonomy.relationship_types
    }
    assert properties[namespace + "familyName"].domains == [namespace + "Person"]
    assert properties[namespace + "familyName"].ranges == [
        "http://www.w3.org/2001/XMLSchema#string"
    ]
    assert len(taxonomy.relationships) == 2
    assert all(
        edge.predicate_uri.endswith("subClassOf") for edge in taxonomy.relationships
    )
    assert taxonomy.properties == parser.parse_turtle(FOAF_STYLE).properties


def test_universal_class_equivalence_and_unsupported_diagnostics() -> None:
    taxonomy = parser.parse_turtle(FOAF_STYLE)
    assert all(
        term.source_uri != "http://www.w3.org/2002/07/owl#Thing"
        for term in taxonomy.terms
    )
    assert all(
        edge.object_source_uri != "http://www.w3.org/2002/07/owl#Thing"
        for edge in taxonomy.relationships
    )
    thing = next(
        issue for issue in taxonomy.warnings if issue.object.endswith("#Thing")
    )
    assert thing.category == "information"
    equivalent = next(
        issue
        for issue in taxonomy.warnings
        if issue.predicate.endswith("#equivalentClass")
    )
    assert equivalent.category == "unsupported"
    assert equivalent.subject == "http://xmlns.com/foaf/0.1/Person"
    assert equivalent.object == "https://external.example/Person"
    for issue in taxonomy.warnings:
        assert all(
            (
                issue.subject,
                issue.predicate,
                issue.object,
                issue.source_uri,
                issue.resolution,
            )
        )


def test_skipping_archaic_terms_is_explicit_and_opt_in() -> None:
    included = parser.parse_turtle(FOAF_STYLE)
    skipped = parser.parse_turtle(FOAF_STYLE, skip_archaic_terms=True)
    assert len(included.properties) == 3
    assert len(skipped.properties) == 2
    assert any("Archaic term skipped" in issue.message for issue in skipped.warnings)


def test_equivalence_never_becomes_a_custom_relationship() -> None:
    taxonomy = parser.parse_turtle(b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        ex:A a owl:Class ; owl:equivalentClass ex:B .
        ex:B a owl:Class .
    """)
    assert len(taxonomy.terms) == 2
    assert not taxonomy.relationship_types
    assert not taxonomy.relationships


def test_blank_node_diagnostics_are_deterministic() -> None:
    content = b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:A a owl:Class ; rdfs:subClassOf [ a owl:Restriction ; owl:onProperty ex:p ] .
    """
    assert (
        parser.parse_turtle(content).warnings == parser.parse_turtle(content).warnings
    )


def test_datatype_assertions_and_unsupported_characteristics_are_reported() -> None:
    content = b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        ex:A a owl:Class ; ex:name "Literal value" .
        ex:name a owl:DatatypeProperty, owl:FunctionalProperty .
    """
    parsed = parser.parse_turtle(content)
    assert parsed.properties[0].kind == "datatype"
    assert not parsed.relationships
    assert any(issue.object == "Literal value" for issue in parsed.warnings)
    assert any(
        issue.object.endswith("#FunctionalProperty") for issue in parsed.warnings
    )


def test_property_cannot_be_both_object_and_datatype() -> None:
    parsed = parser.parse_turtle(b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        ex:name a owl:DatatypeProperty, owl:ObjectProperty .
    """)
    assert parsed.errors[0].category == "mapping"
    assert "both object and datatype" in parsed.errors[0].message
