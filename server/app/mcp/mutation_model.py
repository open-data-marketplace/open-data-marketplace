"""Caller-owned retry references contain hashes and identities, never tool payloads."""

from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import String


class UseCaseCreationRequest(Base):
    # Historical references prevent recreation after response loss, credential rotation or resource deletion.
    __tablename__ = "mcp_use_case_request"

    caller_kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    caller_id: Mapped[int] = mapped_column(primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    use_case_id: Mapped[int] = mapped_column(nullable=False)
