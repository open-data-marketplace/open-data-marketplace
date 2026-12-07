import hashlib
import json
import re
from html.parser import HTMLParser

from pydantic import JsonValue

FORMAT_VERSION = "marketplace-representation-v2"
# Version 2 retains this byte budget so existing representation hashes and model inputs stay stable.
MAX_TEXT_BYTES = 65535


class PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"p", "br", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def plain(value: str) -> str:
    parser = PlainText()
    parser.feed(value)
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()


def normalize(value: str, maximum: int) -> str:
    """Retain section lines but remove incidental spacing before stable truncation."""
    lines = [
        re.sub(r"[^\S\n]+", " ", line).strip()
        for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    normalized = "\n".join(line for line in lines if line)[:maximum].rstrip()
    # Apply the versioned representation budget once so hashing, embedding and stored text agree.
    return (
        normalized.encode("utf-8")[:MAX_TEXT_BYTES]
        .decode("utf-8", errors="ignore")
        .rstrip()
    )


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def content_hash(
    entity_type: str,
    embedding_type: str,
    text: str,
    *,
    maximum: int,
    related_limit: int,
    version: str = FORMAT_VERSION,
    metadata: dict[str, JsonValue] | None = None,
) -> str:
    # Filter metadata must refresh even when an entity's narrative is unchanged.
    return digest(
        {
            "format": version,
            "entity_type": entity_type,
            "embedding_type": embedding_type,
            "maximum": maximum,
            "related_limit": related_limit,
            "text": text,
            "metadata": metadata,
        }
    )
