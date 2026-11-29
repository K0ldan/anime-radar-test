import re

from src.clients.anilist import AniListClient
from src.clients.shikimori import ShikimoriClient
from src.models.anime import Media


class AnimeSearchService:
    def __init__(self, anilist: AniListClient, shikimori: ShikimoriClient):
        self.anilist = anilist
        self.shikimori = shikimori

    async def search(self, query: str, limit: int = 3) -> list[Media]:
        results = await self.anilist.search_anime(query, limit=limit)
        if results or not re.search(r"[а-яё]", query, flags=re.IGNORECASE):
            return results[:limit]

        normalized_query = " ".join(query.split())
        candidates = [normalized_query.title()]
        words = sorted(
            (word for word in normalized_query.split() if len(word) >= 3),
            key=len,
            reverse=True,
        )
        candidates.extend(words[:3])
        seen = {query.strip()}
        for candidate in candidates:
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            results = await self.anilist.search_anime(candidate, limit=limit)
            if results:
                return results[:limit]

        titles = await self.shikimori.search_titles(query, limit=limit)
        unique_results = []
        seen_ids = set()
        for title in titles:
            candidates = await self.anilist.search_anime(title, limit=limit)
            for candidate in candidates:
                if candidate.id in seen_ids:
                    continue
                seen_ids.add(candidate.id)
                unique_results.append(candidate)
                if len(unique_results) >= limit:
                    return unique_results

        return unique_results
