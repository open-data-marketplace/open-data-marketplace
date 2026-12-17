"""Check real Issue similarity on a clone with its own provisioned vector index."""

import asyncio

from tests.mcp.http_contract.demo_http import api_database as api_database
from tests.mcp.http_contract.demo_http import api_owner as api_owner
from tests.mcp.http_contract.demo_http import (
    application_catalogue as application_catalogue,
)
from tests.mcp.http_contract.demo_http import records as records
from tests.mcp.http_contract.results import Tools


def test_seeded_issue_similarity(marketplace, records, record_property):
    # Compare one indexed domain Issue with its authoritative seeded identity and title.
    issue = records.issue

    async def verify():
        async with marketplace.connect(human=True) as human:
            tools = Tools(human, await human.list_tools(), record_property)
            matches = await tools.call(
                "data_issue_find_similar",
                title=issue.title,
                description=issue.description,
                data_domain_id=issue.data_domain_id,
                minimum_score=0,
            )
            result = next(item for item in matches["items"] if item["id"] == issue.id)
            assert result["title"] == issue.title
            assert matches["returned_count"] == len(matches["items"])

    asyncio.run(verify())
