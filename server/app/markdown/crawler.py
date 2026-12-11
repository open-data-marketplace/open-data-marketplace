"""Read-only crawler validates the complete published metadata graph."""

import json
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urljoin, urlsplit

from app.core.http_retry import read_with_retry_after

LINK = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)\)")
ENTITY = re.compile(r"/markdown/([^/]+)/(\d+)\.md$")


class CrawlResponse(Protocol):
    # Both real HTTP and in-process clients expose this minimal read-only response contract.
    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    @property
    def headers(self) -> Mapping[str, str]: ...


class CrawlClient(Protocol):
    # Transport independence lets the same crawler verify tests and a running development API.
    def get(self, url: str, /) -> CrawlResponse: ...


@dataclass
class CrawlResult:
    # Keep identities independently of links to detect orphaned catalogue records.
    documents: int = 0
    links: int = 0
    entities: set[tuple[str, int]] = field(default_factory=set)
    canonical_urls: set[str] = field(default_factory=set)


def crawl(client: CrawlClient) -> CrawlResult:
    # Visited tracking terminates cycles while still validating every link occurrence.
    queue = deque(["/llms.txt"])
    visited: set[str] = set()
    result = CrawlResult()
    while queue:
        path = queue.popleft()
        if path in visited:
            continue
        visited.add(path)
        response = read_with_retry_after(lambda target=path: client.get(target))
        assert response.status_code == 200, (
            path,
            response.status_code,
            response.text[:300],
        )
        result.documents += 1
        body = response.text
        link_body = body
        assert response.headers["content-type"].startswith(
            "text/plain" if path == "/llms.txt" else "text/markdown"
        ), path
        if path != "/llms.txt":
            assert body.startswith("---\n"), path
            front, separator, content = body[4:].partition("\n---\n")
            assert separator and len(re.findall(r"^# ", content, re.MULTILINE)) == 1, (
                path
            )
            link_body = content
            metadata = {
                key: json.loads(value)
                for line in front.splitlines()
                for key, value in [line.split(": ", 1)]
            }
            match = ENTITY.fullmatch(urlsplit(path).path)
            if match:
                assert metadata["id"] == int(match[2]), path
                canonical = metadata["canonical_url"]
                assert canonical not in result.canonical_urls, (path, canonical)
                assert urlsplit(canonical).path.endswith(urlsplit(path).path), path
                result.canonical_urls.add(canonical)
                result.entities.add((match[1], int(match[2])))
        for target in LINK.findall(link_body):
            # Links must remain inside the generated publication namespace.
            parsed = urlsplit(target)
            assert not parsed.scheme and not parsed.netloc, (path, target)
            resolved = urljoin(path, target)
            assert resolved.startswith(("/markdown/", "/llms.txt")), (path, target)
            result.links += 1
            queue.append(resolved)
    return result
