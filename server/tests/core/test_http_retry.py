"""Read-only catalogue verifiers respect bounded HTTP throttling without weakening server limits."""

from dataclasses import dataclass

import pytest

from app.core.http_retry import read_with_retry_after


@dataclass
class Response:
    # Keep the transport contract independent of real sockets and credentials.
    status_code: int
    headers: dict[str, str]


def test_read_retries_after_the_advertised_budget_recovery():
    # A finite catalogue read can continue after a temporary refusal without losing its response type.
    responses = iter([Response(429, {"Retry-After": "5"}), Response(200, {})])
    waited = []
    result = read_with_retry_after(lambda: next(responses), wait=waited.append)
    assert result.status_code == 200 and waited == [5]


@pytest.mark.parametrize("value", ["", "invalid", "0", "-1", "61"])
def test_invalid_or_unbounded_retry_hints_remain_visible(value):
    # Unexpected upstream retry metadata must not cause unbounded waiting or hide a real refusal.
    waited = []
    response = Response(429, {"Retry-After": value})
    assert read_with_retry_after(lambda: response, wait=waited.append) is response
    assert waited == []


def test_continuously_busy_reads_have_a_bounded_retry_count():
    # Verification stops after two recovery attempts when the shared service remains saturated.
    waited = []
    calls = []

    def read():
        # Observe attempts through the response contract without making outbound requests.
        calls.append(True)
        return Response(429, {"Retry-After": "1"})

    assert read_with_retry_after(read, wait=waited.append).status_code == 429
    assert len(calls) == 3 and waited == [1, 1]


def test_remote_crawler_import_does_not_require_database_credentials():
    # A remote documentation verifier must remain usable without configuring the application database.
    import os
    import subprocess
    import sys

    env = {key: value for key, value in os.environ.items() if not key.startswith("DB_")}
    env["PYTHON_DOTENV_DISABLED"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", "from app.markdown.crawler import crawl"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
