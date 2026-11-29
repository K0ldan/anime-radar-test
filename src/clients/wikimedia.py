import re
import time
from typing import Any

import httpx

WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
RU_WIKIPEDIA_API_URL = "https://ru.wikipedia.org/w/api.php"


class WikimediaUnavailableError(Exception):
    pass


class WikimediaClient:
    def __init__(
        self,
        timeout: float = 8.0,
        cache_ttl: float = 900.0,
        max_cache_size: int = 100,
    ):
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self.max_cache_size = max_cache_size
        self._cache: dict[str, tuple[float, list[str]]] = {}

    async def _get_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise WikimediaUnavailableError(
                "Сервис Wikimedia временно недоступен"
            ) from e
        if not isinstance(data, dict):
            raise WikimediaUnavailableError(
                "Сервис Wikimedia вернул неожиданный формат ответа"
            )
        return data

    def _cached_titles(self, cache_key: str) -> list[str] | None:
        cached = self._cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < self.cache_ttl:
            return cached[1].copy()
        self._cache.pop(cache_key, None)
        return None

    def _remember(self, cache_key: str, titles: list[str]) -> None:
        if self.cache_ttl <= 0 or self.max_cache_size <= 0:
            return
        if len(self._cache) >= self.max_cache_size:
            oldest_key = min(self._cache, key=lambda key: self._cache[key][0])
            self._cache.pop(oldest_key, None)
        self._cache[cache_key] = (time.monotonic(), titles.copy())

    async def search_titles(self, query: str, limit: int = 3) -> list[str]:
        normalized_query = query.strip().casefold()
        if not normalized_query:
            return []
        limit = max(1, min(limit, 5))
        cache_key = f"{normalized_query}:{limit}"
        cached = self._cached_titles(cache_key)
        if cached is not None:
            return cached

        headers = {
            "Accept": "application/json",
            "User-Agent": "AnimeRadar/1.0 (+https://github.com/K0ldan/anime-radar-test)",
        }
        async with httpx.AsyncClient(
            timeout=self.timeout, headers=headers
        ) as client:
            wikidata = await self._get_json(
                client,
                WIKIDATA_API_URL,
                {
                    "action": "wbsearchentities",
                    "search": query.strip(),
                    "language": "ru",
                    "uselang": "ru",
                    "type": "item",
                    "limit": limit,
                    "format": "json",
                },
            )
            search_results = wikidata.get("search", [])
            entity_ids = [
                item["id"]
                for item in search_results
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            ]
            if entity_ids:
                entities_data = await self._get_json(
                    client,
                    WIKIDATA_API_URL,
                    {
                        "action": "wbgetentities",
                        "ids": "|".join(entity_ids),
                        "props": "labels",
                        "languages": "en",
                        "format": "json",
                    },
                )
                entities = entities_data.get("entities", {})
                titles = []
                for entity_id in entity_ids:
                    entity = entities.get(entity_id, {})
                    label = entity.get("labels", {}).get("en", {}).get("value")
                    if isinstance(label, str) and label.strip() and label not in titles:
                        titles.append(label.strip())
                if titles:
                    self._remember(cache_key, titles)
                    return titles

            wikipedia = await self._get_json(
                client,
                RU_WIKIPEDIA_API_URL,
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": query.strip(),
                    "srnamespace": 0,
                    "srlimit": limit,
                    "format": "json",
                    "utf8": 1,
                },
            )
            pages = wikipedia.get("query", {}).get("search", [])
            page_ids = [
                str(page["pageid"])
                for page in pages
                if isinstance(page, dict) and page.get("pageid") is not None
            ]
            if not page_ids:
                self._remember(cache_key, [])
                return []

            links_data = await self._get_json(
                client,
                RU_WIKIPEDIA_API_URL,
                {
                    "action": "query",
                    "pageids": "|".join(page_ids),
                    "prop": "langlinks",
                    "lllang": "en",
                    "lllimit": "max",
                    "format": "json",
                },
            )
            linked_pages = links_data.get("query", {}).get("pages", {})
            titles = []
            for page_id in page_ids:
                page = linked_pages.get(page_id, {})
                for link in page.get("langlinks", []):
                    title = link.get("*")
                    if not isinstance(title, str):
                        continue
                    title = re.sub(r"\s*\([^)]*\)$", "", title).strip()
                    if title and title not in titles:
                        titles.append(title)

        self._remember(cache_key, titles)
        return titles
