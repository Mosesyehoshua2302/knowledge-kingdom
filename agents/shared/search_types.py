"""Types shared by every web search provider and the code that calls one."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    published: str | None  # YYYY-MM-DD when the provider knows it
    snippet: str


class SearchProvider(Protocol):
    def search(self, query: str) -> list[SearchResult]: ...
