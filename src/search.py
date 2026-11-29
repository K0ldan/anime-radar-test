import re

from src.clients.anilist import AniListClient
from src.clients.shikimori import ShikimoriClient
from src.clients.wikimedia import WikimediaClient, WikimediaUnavailableError
from src.models.anime import Media


class AnimeSearchService:
    def __init__(
        self,
        anilist: AniListClient,
        shikimori: ShikimoriClient,
        wikimedia: WikimediaClient | None = None,
    ):
        self.anilist = anilist
        self.shikimori = shikimori
        self.wikimedia = wikimedia

    async def _search_titles(self, titles: list[str], limit: int) -> list[Media]:
        results = []
        seen_ids = set()
        for title in titles:
            candidates = await self.anilist.search_anime(title, limit=limit)
            for candidate in candidates:
                if candidate.id in seen_ids:
                    continue
                seen_ids.add(candidate.id)
                results.append(candidate)
                if len(results) >= limit:
                    return results
        return results

    async def search(self, query: str, limit: int = 3) -> list[Media]:
        results = await self.anilist.search_anime(query, limit=limit)
        if results or not re.search(r"[а-яё]", query, flags=re.IGNORECASE):
            return results[:limit]

        title_variant = " ".join(query.split()).title()
        if title_variant != query.strip():
            results = await self.anilist.search_anime(title_variant, limit=limit)
            if results:
                return results[:limit]

        if self.wikimedia:
            try:
                titles = await self.wikimedia.search_titles(query, limit=limit)
            except WikimediaUnavailableError:
                titles = []
            if titles:
                results = await self._search_titles(titles, limit)
                if results:
                    return results

        titles = await self.shikimori.search_titles(query, limit=limit)
        return await self._search_titles(titles, limit)
