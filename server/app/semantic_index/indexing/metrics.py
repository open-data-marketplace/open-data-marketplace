from typing import Protocol


class IndexingMetrics(Protocol):
    def record(self, event: str, value: float = 1) -> None: ...


class NoopMetrics:
    def record(self, event: str, value: float = 1) -> None:
        pass
