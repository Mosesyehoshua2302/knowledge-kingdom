"""Web search for the Company Researcher.
`search_web` is the only way the agent reaches the web. v1 ships the null
provider, so a run uses the JD alone and every news item comes out unknown.
A real provider is a later decision: write a class with `search(query)`, and
choose it where the agent is built. Nothing here reads a setting from the
environment.
"""
from agents.shared.search_types import SearchProvider, SearchResult

__all__ = ["NullSearchProvider", "SearchProvider", "SearchResult", "search_web"]


class NullSearchProvider:
    """No provider is configured. Finds nothing."""
    def search(self, query: str) -> list[SearchResult]:
        return []
def search_web(provider: SearchProvider, query: str) -> list[SearchResult]:
    """Run one search. A provider that fails counts as finding nothing, so the brief says unknown."""
    try:
        results = provider.search(query)
    except Exception:
        return []
    return [r for r in results if isinstance(r, SearchResult) and r.url]
