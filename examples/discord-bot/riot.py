"""Riot API access for the bot: caching, concurrency limits, and 429 retries around valaw."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import valaw
from valaw.objects import ContentDto, LeaderboardDto, MatchDto, PlatformDataDto

T = TypeVar("T")

RETRY_DELAYS = (2, 5)
"""Seconds to wait before each retry after a 429. Two retries, then give up."""


class UserFacingError(Exception):
    """An error whose message is safe to show directly to the Discord user."""


class TTLCache:
    """A tiny in-memory cache where each entry expires after `ttl` seconds."""

    def __init__(self, ttl: float, maxsize: int = 1024):
        self.ttl = ttl
        self.maxsize = maxsize
        self._data: dict[Any, tuple[float, Any]] = {}

    def get(self, key: Any) -> Any | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at < time.monotonic():
            del self._data[key]
            return None
        return value

    def set(self, key: Any, value: Any) -> None:
        if len(self._data) >= self.maxsize:
            # Drop the entry that expires soonest.
            del self._data[min(self._data, key=lambda k: self._data[k][0])]
        self._data[key] = (time.monotonic() + self.ttl, value)


class RiotService:
    """Wraps a valaw.Client with the things every bot needs.

    - Caches responses that rarely change (content, regions, matches, leaderboards).
    - Limits how many requests are in flight at once.
    - Retries rate-limited (429) requests with a short backoff.
    """

    def __init__(self, token: str, cluster: str = "americas", max_concurrency: int = 10):
        self.client = valaw.Client(token, cluster)
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._content = TTLCache(ttl=60 * 60)  # game content changes once per patch
        self._regions = TTLCache(ttl=60 * 60)
        self._matches = TTLCache(ttl=60 * 60, maxsize=512)  # finished matches never change
        self._leaderboards = TTLCache(ttl=5 * 60)
        self._status = TTLCache(ttl=2 * 60)

    async def close(self) -> None:
        await self.client.close()

    async def _call(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Run one API call under the concurrency limit, retrying on 429."""
        for delay in (*RETRY_DELAYS, None):
            try:
                async with self._semaphore:
                    return await fn()
            except valaw.Exceptions.RiotAPIResponseError as exc:
                if exc.status_code != 429 or delay is None:
                    raise
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def _cached(self, cache: TTLCache, key: Any, fn: Callable[[], Awaitable[T]]) -> T:
        value = cache.get(key)
        if value is None:
            value = await self._call(fn)
            cache.set(key, value)
        return value

    # --- Account ---------------------------------------------------------

    async def region_for(self, puuid: str) -> str:
        """The VALORANT region (shard) a player's account is active on, e.g. "na"."""
        shard = await self._cached(
            self._regions, puuid, lambda: self.client.GET_getActiveShard(puuid)
        )
        return shard.activeShard.lower()

    # --- Content ---------------------------------------------------------

    async def content(self, region: str = "na") -> ContentDto:
        return await self._cached(
            self._content, region, lambda: self.client.GET_getContent(region, "en-US")
        )

    async def current_act_id(self, region: str) -> str:
        content = await self.content(region)
        for act in content.acts:
            if act.isActive and act.type.lower() == "act":
                return act.id
        raise UserFacingError("Riot didn't report an active act right now.")

    async def map_name(self, map_path: str) -> str:
        content = await self.content()
        for item in content.maps:
            if item.assetPath and item.assetPath.lower() == map_path.lower():
                return item.name
        return "Unknown map"

    async def agent_name(self, character_id: str) -> str:
        content = await self.content()
        for item in content.characters:
            if item.id.lower() == character_id.lower():
                return item.name
        return "Unknown agent"

    # --- Matches ---------------------------------------------------------

    async def last_match(self, puuid: str, region: str) -> MatchDto:
        matchlist = await self._call(lambda: self.client.GET_getMatchlist(puuid, region))
        if not matchlist.history:
            raise UserFacingError("No recent matches found for that player.")
        latest = max(matchlist.history, key=lambda entry: entry.gameStartTimeMillis)
        return await self._cached(
            self._matches,
            latest.matchId,
            lambda: self.client.GET_getMatch(latest.matchId, region),
        )

    # --- Ranked ----------------------------------------------------------

    async def leaderboard(self, region: str, size: int) -> LeaderboardDto:
        act_id = await self.current_act_id(region)
        return await self._cached(
            self._leaderboards,
            (region, act_id, size),
            lambda: self.client.GET_getLeaderboard(act_id, region, size=size),
        )

    # --- Status ----------------------------------------------------------

    async def status(self, region: str) -> PlatformDataDto:
        return await self._cached(
            self._status, region, lambda: self.client.GET_getPlatformData(region)
        )


def describe_error(exc: BaseException) -> str | None:
    """Turn an exception into a message for the user, or None if it's a bug."""
    if isinstance(exc, UserFacingError):
        return str(exc)
    if isinstance(exc, valaw.Exceptions.RiotAPIResponseError):
        if exc.status_code == 400:
            return "Riot rejected that request as invalid."
        if exc.status_code in (401, 403):
            return (
                "Riot refused the bot's API key. Development keys expire every 24 hours, "
                "and most VALORANT endpoints need a production key."
            )
        if exc.status_code == 404:
            return "Riot didn't find any data for that."
        if exc.status_code == 429:
            return "The bot is being rate limited by Riot. Try again in a minute."
        if exc.status_code >= 500:
            return "The Riot API is having problems right now. Try again later."
    if isinstance(exc, valaw.Exceptions.InvalidRegion):
        return "That player's account is on a region the official API doesn't serve."
    return None
