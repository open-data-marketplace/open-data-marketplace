"""Shared eligibility rules for creating relationships between glossary terms."""

from app.glossaries.model import Glossary


def can_create_relationship_between(source: Glossary, target: Glossary) -> bool:
    """Keep same-glossary links unchanged and require both cross-glossary grants."""
    return source.id == target.id or (
        source.allow_outgoing_cross_glossary_relationships
        and target.allow_incoming_cross_glossary_relationships
    )
