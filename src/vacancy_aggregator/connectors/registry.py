"""Platform name -> connector."""

import importlib
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from vacancy_aggregator.config.models import SourceConfig, WebSource
from vacancy_aggregator.connectors.base import Connector, ConnectorError, on_site

# platform -> "module:Class", imported lazily (Playwright/Telethon load only when needed)
_CONNECTORS = {
    "telegram": "vacancy_aggregator.connectors.telegram:TelegramConnector",
    "talanto": "vacancy_aggregator.connectors.talanto:TalantoConnector",
    "hirify": "vacancy_aggregator.connectors.hirify:HirifyConnector",
    "rvc": "vacancy_aggregator.connectors.rvc:RvcConnector",
    "hh": "vacancy_aggregator.connectors.hh:HhConnector",
    "habr": "vacancy_aggregator.connectors.habr:HabrConnector",
    "geekjob": "vacancy_aggregator.connectors.geekjob:GeekjobConnector",
    "getmatch": "vacancy_aggregator.connectors.getmatch:GetmatchConnector",
    "hirehi": "vacancy_aggregator.connectors.hirehi:HirehiConnector",
    # Spec 005 §3.1: articles a post links to, not a source of its own.
    "telegraph": "vacancy_aggregator.connectors.telegraph:TelegraphConnector",
}
_NOT_WEB = ("telegram", "telegraph")  # no search pages


def get_connector(platform: str) -> Connector:
    try:
        module_name, class_name = _CONNECTORS[platform].split(":")
    except KeyError:
        raise ConnectorError(f"неизвестная платформа {platform!r}") from None
    return getattr(importlib.import_module(module_name), class_name)()


def module_of(platform: str) -> str:
    """The connector's module name."""
    return _CONNECTORS[platform].split(":")[0]


def vacancy_ref(platform: str, url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) if `url` is a vacancy page of the platform (spec 005 §3)."""
    module = importlib.import_module(module_of(platform))
    return module.vacancy_ref(url)


def page_platforms() -> list[str]:
    """Platforms with vacancy pages a link may point to: the web ones and telegra.ph."""
    return [p for p in _CONNECTORS if p != "telegram"]


def is_redirect(url: str) -> bool:
    """A redirect link of a web platform that may lead to a vacancy page (spec 005 §3)."""
    for platform, path in _CONNECTORS.items():
        module = importlib.import_module(path.split(":")[0])
        if (
            platform != "telegram"
            and getattr(module, "is_redirect", None)
            and module.is_redirect(url)
        ):
            return True
    return False


def platform_of(url: str | None) -> str | None:
    """The web platform whose vacancy page `url` is."""
    if url:
        for platform in _CONNECTORS:
            if platform != "telegram" and vacancy_ref(platform, url):
                return platform
    return None


def parse_search_url(platform: str, url: str) -> dict[str, Any]:
    """Search params of a pasted search page URL (spec 001 §8.5): a repeated key gives a list,
    values are decoded; params the collector sets itself are dropped, site names of params are
    mapped back to config names (hh `search_period` -> `period`)."""
    if platform not in _CONNECTORS or platform in _NOT_WEB:
        raise ValueError(f"у платформы {platform!r} нет параметров поиска")
    module = importlib.import_module(_CONNECTORS[platform].split(":")[0])
    # hh: regional subdomains (spb.hh.ru); rvc: the site and its app.
    parts = on_site(url, module.BASE)
    if parts is None:
        site = ".".join((urlsplit(module.BASE).hostname or "").split(".")[-2:])
        raise ValueError(f"это не ссылка на {site}")
    service = getattr(module, "SERVICE_PARAMS", ())
    aliases = {site: name for name, site in getattr(module, "PARAM_ALIASES", {}).items()}
    path_params = getattr(module, "path_params", None)
    params: dict[str, Any] = path_params(parts) if path_params is not None else {}
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key in service:
            continue
        key = aliases.get(key, key)
        if key in params:
            prev = params[key]
            params[key] = [*prev, value] if isinstance(prev, list) else [prev, value]
        else:
            params[key] = value
    if platform == "hh" and "area" in params:  # region ids, chosen from the /areas tree in the UI
        area = params["area"] if isinstance(params["area"], list) else [params["area"]]
        params["area"] = [int(a) for a in area if a.isdigit()]
    return params


def _label(value: Any) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def search_urls(source: SourceConfig) -> list[tuple[str, str]]:
    """(label, url) of the first search page of every preset (003 §2.1); none for telegram."""
    if not isinstance(source, WebSource):
        return []
    module = importlib.import_module(_CONNECTORS[source.platform].split(":")[0])
    presets = [p.model_dump(exclude_unset=True) for p in source.param_presets]
    result = []
    for i, params in enumerate(source.search_params()):
        own = presets[i] if presets else {}
        label = "; ".join(f"{k}: {_label(v)}" for k, v in own.items() if v is not None)
        result.append((label or "выдача", module.search_url(params)))
    return result
