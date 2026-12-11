"""Bounded read-only HTTP recovery for catalogue and offline verification clients."""

from collections.abc import Callable, Mapping
from time import sleep
from typing import Protocol


class ThrottledReadResponse(Protocol):
    # Local verification and remote catalogue reads share the application's explicit retry contract.
    @property
    def status_code(self) -> int: ...

    @property
    def headers(self) -> Mapping[str, str]: ...


def read_with_retry_after[T: ThrottledReadResponse](
    read: Callable[[], T], *, wait: Callable[[float], None] = sleep
) -> T:
    # Catalogue verification respects live capacity limits instead of bypassing protection for bulk reads.
    response = read()
    for _ in range(2):
        if response.status_code != 429:
            return response
        try:
            seconds = int(response.headers.get("Retry-After", ""))
        except ValueError:
            return response
        # Marketplace budgets return integer seconds within one minute; other responses remain visible to callers.
        if not 1 <= seconds <= 60:
            return response
        wait(seconds)
        response = read()
    return response
