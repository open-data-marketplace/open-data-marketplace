"""Render stored catalogue text as data, never as document structure."""

import json
import posixpath
import re
from datetime import UTC, date, datetime
from enum import Enum
from urllib.parse import quote, urlencode, urlsplit


def value_text(value: object) -> str:
    # Use stable, readable scalar values for metadata and frontmatter.
    if value is None:
        return ""
    if isinstance(value, datetime):
        return (
            value.replace(tzinfo=value.tzinfo or UTC)
            .astimezone(UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def escape(value: object) -> str:
    # Entity-encode punctuation so stored links, HTML, headings and fences stay literal.
    text = value_text(value).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        f"&#{ord(char)};" if char in "\\`*_{}[]<>()#+-.!|>&~=:" else char
        for char in text
        if char == "\n" or ord(char) >= 32
    )


def inline(value: object) -> str:
    # Names and table cells cannot introduce another row or heading.
    return " ".join(escape(value).split())


def paragraph(value: object) -> str:
    # Quote every physical line, preserving paragraphs without allowing forged navigation.
    return "\n".join("> " + line for line in escape(value).split("\n"))


def frontmatter(values: dict[str, object]) -> str:
    # JSON quoted strings are valid YAML scalars, including Unicode and embedded newlines.
    rows = ["---"]
    for key, value in values.items():
        scalar = value if isinstance(value, (int, bool)) else value_text(value)
        rows.append(f"{key}: {json.dumps(scalar, ensure_ascii=True)}")
    return "\n".join([*rows, "---", ""])


def table(rows: list[tuple[str, object]]) -> str:
    # Omit absent fields instead of inventing catalogue metadata.
    return "\n".join(
        [
            "| Property | Value |",
            "|---|---|",
            *(
                f"| {inline(key)} | {inline(value)} |"
                for key, value in rows
                if value is not None and value != ""
            ),
        ]
    )


class URLs:
    def __init__(self, base: str | None):
        # Canonicals depend on operator configuration, never an untrusted Host header.
        if base is None:
            self.base = ""
            return
        parsed = urlsplit(base)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise ValueError(
                "MARKETPLACE_BASE_URL must be an absolute HTTP(S) application URL"
            )
        self.base = base.rstrip("/")

    @staticmethod
    def entity(category: str, identity: object) -> str:
        # Encode opaque stable identifiers without interpreting names as paths.
        return (
            f"/markdown/{quote(category, safe='')}/{quote(str(identity), safe='')}.md"
        )

    @staticmethod
    def index(category: str) -> str:
        # Every category uses the same discovery convention.
        return f"/markdown/{quote(category, safe='')}/index.md"

    @staticmethod
    def page(path: str, page: int, page_size: int) -> str:
        # Carry the chosen page size through all next/previous links.
        return path + "?" + urlencode({"page": page, "page_size": page_size})

    def canonical(self, path: str) -> str:
        # Preserve an optional application mount prefix in public URLs.
        return self.base + path


def link(name: object, path: str) -> str:
    # Only application-generated paths become Markdown link destinations.
    return f"[{inline(name)}]({path})"


def prefers_markdown(accept: str) -> bool:
    # Explicit Markdown must beat JSON under specificity and quality; wildcards keep JSON.
    ranges: list[tuple[str, float]] = []
    for part in accept.lower().split(","):
        bits = [bit.strip() for bit in part.split(";")]
        quality = 1.0
        for parameter in bits[1:]:
            if parameter.startswith("q="):
                try:
                    quality = float(parameter[2:])
                except ValueError:
                    quality = 0
        ranges.append((bits[0], quality if 0 <= quality <= 1 else 0))
    explicit = [q for media, q in ranges if media == "text/markdown"]
    if not explicit:
        return False

    def quality_for(media: str) -> float:
        # More specific media ranges override wildcard exclusions and preferences.
        for candidate in (media, media.split("/")[0] + "/*", "*/*"):
            matches = [q for name, q in ranges if name == candidate]
            if matches:
                return max(matches)
        return 0

    return max(explicit) > 0 and quality_for("text/markdown") > quality_for(
        "application/json"
    )


def entity_api_path(path: str) -> tuple[str, int] | None:
    # Only existing detail reads participate in negotiation; other APIs keep their contract.
    match = re.fullmatch(r"/(?:api/)?([^/]+)/(\d+)", path)
    return (match[1], int(match[2])) if match else None


def relative_links(document: str, source: str) -> str:
    # Document-relative navigation preserves a public deployment prefix and avoids /api aliases.
    def destination(match: re.Match[str]) -> str:
        # Only generated internal Markdown destinations are rewritten; stored text is escaped.
        target = urlsplit(match[1])
        path = posixpath.relpath(target.path, posixpath.dirname(source))
        return "](" + path + ("?" + target.query if target.query else "") + ")"

    return re.sub(r"\]\((/markdown/[^)]+)\)", destination, document)
