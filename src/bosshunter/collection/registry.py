"""Platform collector registry."""

from __future__ import annotations

from collections.abc import Callable

from bosshunter.collection.base import Collector


def _normalize_platform(platform: object) -> str:
    # Platform ids are strings, but a malformed key can arrive as another
    # type (e.g. an unquoted numeric YAML mapping key) or with surrounding
    # whitespace. Normalize identically on every path so the same platform
    # cannot be registered under one form and looked up under another.
    return str(platform).strip()


class CollectorRegistry:
    def __init__(self, factories: dict[str, Callable[[], Collector]] | None = None):
        self._factories = {
            _normalize_platform(platform): factory
            for platform, factory in dict(factories or {}).items()
        }

    def register(self, platform: str, factory: Callable[[], Collector]) -> None:
        self._factories[_normalize_platform(platform)] = factory

    def get(self, platform: str) -> Collector:
        # Only the lookup may raise KeyError for an unregistered platform.
        # Calling the factory inside the try would swallow a KeyError raised
        # by the factory itself (e.g. missing config key) and misreport it
        # as "platform not registered".
        try:
            factory = self._factories[_normalize_platform(platform)]
        except KeyError as exc:
            raise ValueError(f"未注册的采集平台：{platform}") from exc
        return factory()

    def platforms(self) -> tuple[str, ...]:
        return tuple(self._factories)
