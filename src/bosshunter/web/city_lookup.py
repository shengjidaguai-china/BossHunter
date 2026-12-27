"""Platform city catalog lookup for custom search locations."""

from collections.abc import Iterable
from typing import Any

import httpx

from bosshunter.cities import valid_boss_city_code


CITY_CATALOG_URL = "https://www.zhipin.com/wapi/zpCommon/data/city.json"


class CityLookupError(RuntimeError):
    """Raised when a platform city cannot be resolved safely."""


def _normalize_name(value: object) -> str:
    return "".join(str(value or "").split()).casefold()


def _iter_city_entries(value: object) -> Iterable[dict[str, Any]]:
    # Iterative DFS: a malformed deeply nested catalog must not exhaust the
    # Python call stack (RecursionError) while walking the payload.
    stack: list[object] = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get("name") and current.get("code") is not None:
                yield current
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))


def lookup_city(name: str) -> dict[str, str]:
    """Resolve a city name through the platform's published city catalog."""
    normalized_name = _normalize_name(name)
    if not normalized_name:
        raise CityLookupError("城市名称不能为空")

    try:
        response = httpx.get(
            CITY_CATALOG_URL,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise TypeError("city catalog payload must be an object")
        # Same success convention as cities.validate_city_payload: a non-zero
        # code is a platform error (e.g. risk control), so its payload must
        # not be trusted and must not be misreported as an unknown city.
        if payload.get("code") != 0:
            raise TypeError("city catalog payload is not a success response")
        zp_data = payload.get("zpData")
        if not isinstance(zp_data, (dict, list)):
            raise TypeError("city catalog zpData must be an object or list")
        entries = _iter_city_entries(zp_data)
        for entry in entries:
            if _normalize_name(entry.get("name")) == normalized_name:
                code = valid_boss_city_code(entry.get("code"))
                if code:
                    return {"name": str(entry["name"]).strip(), "code": code}
    except httpx.TimeoutException as exc:
        raise CityLookupError("城市目录查询超时，请稍后重试") from exc
    except (httpx.HTTPError, ValueError, TypeError, KeyError, RecursionError) as exc:
        # RecursionError: response.json() itself recurses on deeply nested JSON.
        raise CityLookupError("城市目录查询失败，请检查网络后重试") from exc

    raise CityLookupError(f"未找到城市“{name.strip()}”，请确认名称")
