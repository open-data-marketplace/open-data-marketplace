"""Register discussion identities and retained edit snapshots together."""

from app.comments.models.comment import Comment
from app.comments.models.comment_revision import CommentRevision

__all__ = ["Comment", "CommentRevision"]
