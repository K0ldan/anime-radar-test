import time

import httpx

SHIKIMORI_API_URL = "https://shikimori.one/api/animes"


class ShikimoriUnavailableError(Exception):
    pass


class ShikimoriClient:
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

    async def search_titles(self, query: str, limit: int = 3) -> list[str]:
        normalized_query = query.strip().casefold()
        if not normalized_query:
            return []

        limit = max(1, min(limit, 5))
        cache_key = f"{normalized_query}:{limit}"
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and now - cached[0] < self.cache_ttl:
            return cached[1].copy()
        self._cache.pop(cache_key, None)

        headers = {
            "Accept": "application/json",
            "User-Agent": "AnimeRadar/1.0 (+https://github.com/K0ldan/anime-radar-test)",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, headers=headers
            ) as client:
                response = await client.get(
                    SHIKIMORI_API_URL,
                    params={"search": query.strip(), "limit": limit},
                )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ShikimoriUnavailableError(
                "Сервис русского поиска Shikimori временно недоступен"
            ) from e

        if not isinstance(data, list):
            raise ShikimoriUnavailableError(
                "Сервис Shikimori вернул неожиданный формат ответа"
            )

        titles = []
        seen = set()
        for item in data:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            title = name.strip()
            if title in seen:
                continue
            seen.add(title)
            titles.append(title)

        if self.cache_ttl > 0 and self.max_cache_size > 0:
            if len(self._cache) >= self.max_cache_size:
                oldest_key = min(self._cache, key=lambda key: self._cache[key][0])
                self._cache.pop(oldest_key, None)
            self._cache[cache_key] = (now, titles.copy())

        return titles
