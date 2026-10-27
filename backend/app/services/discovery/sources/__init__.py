"""Discovery sources by platform. Tests swap in fakes with `use_sources`."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app.services.discovery.types import Source

_FACTORIES: dict[str, Callable[[], Source]] = {}
_overrides: dict[str, Source] | None = None
_instances: dict[str, Source] = {}


def _register() -> None:
    from app.services.discovery.sources.career_sites import CareerSitesSource
    from app.services.discovery.sources.jobspy_sources import IndeedSource, NaukriSource
    from app.services.discovery.sources.linkedin import LinkedInSource

    _FACTORIES.update(
        linkedin=LinkedInSource, naukri=NaukriSource, indeed=IndeedSource, career_sites=CareerSitesSource
    )


# Platforms the agent can search today. The others can be connected, but searching them comes later.
DISCOVERY_PLATFORMS: frozenset[str] = frozenset({"linkedin", "naukri", "indeed", "career_sites"})


def get_source(platform: str) -> Source:
    if _overrides is not None:
        return _overrides[platform]
    if not _FACTORIES:
        _register()
    if platform not in _instances:
        _instances[platform] = _FACTORIES[platform]()
    return _instances[platform]


@contextmanager
def use_sources(sources: dict[str, Source]) -> Iterator[None]:
    global _overrides
    previous, _overrides = _overrides, sources
    try:
        yield
    finally:
        _overrides = previous
