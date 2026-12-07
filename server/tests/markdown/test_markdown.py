"""Pure publication contracts and HTTP behavior without a database substitute."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.markdown import router, service
from app.markdown.registry import CATEGORIES
from app.markdown.renderer import (
    URLs,
    escape,
    frontmatter,
    inline,
    paragraph,
    prefers_markdown,
    relative_links,
    value_text,
)


def test_frontmatter_preserves_unicode_and_yaml_sensitive_values() -> None:
    # JSON scalar quoting prevents names from creating forged frontmatter properties.
    values = {
        "name": '客户: "yes"\n---\ncanonical_url: forged',
        "id": 12,
        "empty": None,
    }
    rendered = frontmatter(values)
    lines = rendered.splitlines()
    assert lines[0] == lines[-1] == "---"
    assert json.loads(lines[1].split(": ", 1)[1]) == values["name"]
    assert "id: 12" in lines
    assert 'empty: ""' in lines


def test_stored_text_cannot_create_links_html_tables_or_navigation() -> None:
    # Stored text remains readable data even when it resembles document markup.
    source = "# Forged\n[attack](https://evil.test)\n<script>x</script>\n| forged |\n---\n```"
    rendered = paragraph(source)
    assert all(line.startswith("> ") for line in rendered.splitlines())
    assert "[attack]" not in rendered and "<script>" not in rendered
    assert "\n" not in inline(source)
    assert escape("é 中文") == "é 中文"
    assert paragraph("first\n\nsecond") == "> first\n> \n> second"
    assert inline(None) == ""


def test_urls_and_dates_are_stable() -> None:
    # Opaque identifiers remain encoded and configured mount prefixes remain canonical.
    urls = URLs("https://catalog.example/prefix/")
    assert (
        urls.entity("data-assets", "a/b #é")
        == "/markdown/data-assets/a%2Fb%20%23%C3%A9.md"
    )
    assert (
        urls.canonical(urls.index("tags"))
        == "https://catalog.example/prefix/markdown/tags/index.md"
    )
    assert urls.page("index.md", 2, 100) == "index.md?page=2&page_size=100"
    assert URLs(None).canonical(URLs.entity("business-terms", 73)) == (
        "/markdown/business-terms/73.md"
    )
    assert value_text(datetime(2026, 1, 2, tzinfo=UTC)) == "2026-01-02T00:00:00Z"
    assert value_text(datetime(2026, 1, 2)) == "2026-01-02T00:00:00Z"
    for bad in (
        "",
        "//evil.test",
        "https://user:secret@catalog.test",
        "https://catalog.test?q=x",
    ):
        with pytest.raises(ValueError):
            URLs(bad)


@pytest.mark.parametrize(
    ("accept", "expected"),
    [
        ("*/*", False),
        ("text/markdown", True),
        ("text/markdown;q=0", False),
        ("application/json, text/markdown;q=.5", False),
        ("application/json;q=.2, text/markdown;q=.8", True),
        ("application/json, text/markdown", False),
        ("text/*;q=.8, application/json;q=.1, text/markdown;q=.7", True),
        ("text/markdown;q=bogus", False),
        ("text/markdown;q=2", False),
        ("text/markdown;q=.5, */*;q=.8", False),
    ],
)
def test_media_preferences(accept: str, expected: bool) -> None:
    # Explicit quality and specificity preserve the default JSON contract.
    assert prefers_markdown(accept) is expected


def test_llms_is_small_public_and_conditional() -> None:
    # Discovery is anonymous and includes every registry category without touching MySQL.
    client = TestClient(app)
    result = client.get("/llms.txt")
    assert result.status_code == 200
    assert result.headers["content-type"] == "text/plain; charset=utf-8"
    assert len(result.content) < 4000
    for category in CATEGORIES:
        assert URLs.index(category.slug).lstrip("/") in result.text
    etag = result.headers["etag"]
    cached = client.get("/llms.txt", headers={"If-None-Match": "W/" + etag})
    assert cached.status_code == 304 and not cached.content
    assert cached.headers["cache-control"] == "no-store"
    assert client.get("/api/llms.txt").text == result.text
    assert client.post("/llms.txt").status_code == 405


def test_explicit_documents_and_negotiation_share_representation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rendering is centralized; negotiation keeps JSON authenticated when Markdown is not preferred.
    monkeypatch.setattr(service, "detail", lambda *_args: "# Published\n")
    monkeypatch.setattr(router, "public_urls", lambda: URLs("https://catalog.example"))
    client = TestClient(app)
    explicit = client.get("/markdown/data-products/1.md")
    negotiated = client.get("/api/data-products/1", headers={"Accept": "text/markdown"})
    assert explicit.status_code == negotiated.status_code == 200
    assert explicit.text == negotiated.text
    assert negotiated.headers["content-type"] == "text/markdown; charset=utf-8"
    assert negotiated.headers["vary"] == "Accept"
    assert client.get("/api/data-products/1").status_code == 401
    assert (
        client.get(
            "/api/data-products/1",
            headers={"Accept": "text/markdown;q=.1, application/json"},
        ).status_code
        == 401
    )


def test_detail_renders_without_configured_canonical_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A missing public origin must not prevent agents from reading an entity page.
    monkeypatch.setattr(
        router,
        "settings",
        router.settings.model_copy(update={"marketplace_base_url": ""}),
    )
    monkeypatch.setattr(
        service,
        "detail",
        lambda _db, category, identity, urls, _actor: urls.canonical(
            URLs.entity(category.slug, identity)
        ),
    )

    result = TestClient(app).get("/markdown/business-terms/73.md")

    assert result.status_code == 200
    assert result.text == "/markdown/business-terms/73.md"


def test_relationship_urls_are_relative_to_the_canonical_document() -> None:
    # Relative documents remain navigable when the application is published under a prefix.
    body = "[Asset](/markdown/data-assets/2.md) [Next](/markdown/domains/index.md?page=2&page_size=50)"
    assert (
        relative_links(body, "/markdown/domains/1.md")
        == "[Asset](../data-assets/2.md) [Next](index.md?page=2&page_size=50)"
    )


@pytest.mark.parametrize("slug", ["application-domains", "source-systems"])
def test_application_navigation_requires_sign_in_in_private_mode(
    monkeypatch: pytest.MonkeyPatch, slug: str
) -> None:
    # New navigation follows the deployment's sign-in gate on both dedicated and negotiated URLs.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    client = TestClient(app)
    for prefix in ("", "/api"):
        assert client.get(f"{prefix}/markdown/{slug}/index.md").status_code == 401
        assert client.get(f"{prefix}/markdown/{slug}/1.md").status_code == 401
        assert (
            client.get(
                f"{prefix}/{slug}/1", headers={"Accept": "text/markdown"}
            ).status_code
            == 401
        )
