from agents.company_researcher import search
from agents.shared import search_types


def test_both_import_paths_give_the_same_classes():
    assert search.SearchResult is search_types.SearchResult
    assert search.SearchProvider is search_types.SearchProvider


def test_null_provider_still_satisfies_the_protocol():
    provider: search_types.SearchProvider = search.NullSearchProvider()
    assert provider.search("acme") == []
    assert search.search_web(provider, "acme") == []
