"""Persisted shared Tags and catalogue assignments."""

from app.tags.models.tag import Tag
from app.tags.models.tag_assignment import TagAssignment

__all__ = ["Tag", "TagAssignment"]
