"""Public search-provider abstractions and registry exports.

上层代码通过统一接口使用搜索 API，不与具体厂商耦合。
"""

from app.search.providers import (
    ConfiguredJsonSearchProvider,
    HttpSearchProvider,
    InMemorySearchProvider,
    SearchProvider,
    SearchProviderRegistry,
)

__all__ = [
    "HttpSearchProvider",
    "ConfiguredJsonSearchProvider",
    "InMemorySearchProvider",
    "SearchProvider",
    "SearchProviderRegistry",
]
