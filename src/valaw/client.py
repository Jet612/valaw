"""The valaw client, with one method per official VALORANT API endpoint."""

### Imports ###
import asyncio
import json
import logging
from collections.abc import AsyncIterator, Mapping
from typing import Any, TypeVar
from urllib.parse import quote, urlencode, urlsplit

import aiohttp
from dataclass_wizard import fromdict

from ._version import __version__
from .objects import (
    AccountDto,
    ActiveShardDto,
    ContentDto,
    LeaderboardDto,
    MatchDto,
    MatchlistDto,
    PlatformDataDto,
    PlayerDto,
    RecentMatchesDto,
)
from .ratelimit import RateLimiter, parse_retry_after

T = TypeVar("T")

log = logging.getLogger("valaw")

### Constants ###
REGIONS = {"ap", "br", "esports", "eu", "kr", "latam", "na"}
"""Set of valid regions."""
CLUSTERS = {"americas", "asia", "esports", "europe"}
"""Set of valid clusters."""
LOCALES = {
    "ar-ae": "ar-AE",
    "de-de": "de-DE",
    "en-gb": "en-GB",
    "en-us": "en-US",
    "es-es": "es-ES",
    "es-mx": "es-MX",
    "fr-fr": "fr-FR",
    "id-id": "id-ID",
    "it-it": "it-IT",
    "ja-jp": "ja-JP",
    "ko-kr": "ko-KR",
    "pl-pl": "pl-PL",
    "pt-br": "pt-BR",
    "ru-ru": "ru-RU",
    "th-th": "th-TH",
    "tr-tr": "tr-TR",
    "vi-vn": "vi-VN",
    "zh-cn": "zh-CN",
    "zh-tw": "zh-TW",
}
"""Dict mapping lowercase locale to its properly-cased form for the API."""

# Riot adds queues over time. These lists mirror the official API docs; when Riot adds a
# new one, add it here too or GET_getRecent / GET_getConsoleRecent will reject it.
QUEUES = {
    "competitive",
    "unrated",
    "spikerush",
    "tournamentmode",
    "deathmatch",
    "onefa",
    "ggteam",
    "hurm",
    "swiftplay",
    "skirmish2v2",
    "skirmishascension1v1",
    "skirmishascension2v2",
    "abilitydraftarena",
    "test",
}
"""Set of valid PC queues."""

CONSOLE_QUEUES = {
    "console_unrated",
    "console_swiftplay",
    "console_hurm",
    "console_competitive",
    "console_deathmatch",
    "console_skirmish2v2",
    "console_skirmishascension1v1",
    "console_skirmishascension2v2",
    "console_abilitydraftarena",
}
"""Set of valid console queues."""

PLATFORM_TYPES = {"playstation", "xbox"}
"""Set of valid platform types."""

USER_AGENT = f"valaw/{__version__} (+https://github.com/Jet612/valaw)"
"""Identifies valaw in requests, so Riot can tell where traffic comes from."""


### Custom Exceptions ###
class Exceptions:
    class InvalidCluster(ValueError):
        """Invalid Cluster. Valid clusters are: americas, asia, esports, europe."""

    class InvalidRegion(ValueError):
        """Invalid Region. Valid regions are: ap, br, esports, eu, kr, latam, na."""

    class RiotAPIResponseError(Exception):
        """Riot API Response Error.

        Raised when Riot responds with an error status code. With rate limiting on (the
        default), a ``429`` is only raised after the client has run out of retries.

        More information about response errors can be found at:
        https://developer.riotgames.com/docs/portal#web-apis_response-codes

        :ivar status_code: The HTTP status code, e.g. ``404`` or ``429``.
        :ivar status_message: Riot's error message.
        :ivar headers: The response headers, for reading ``Retry-After`` or the rate limit
            headers yourself.
        """

        def __init__(
            self,
            status_code: int,
            status_message: str,
            headers: Mapping[str, str] | None = None,
        ):
            self.status_code = status_code
            self.status_message = status_message
            self.headers: Mapping[str, str] = headers if headers is not None else {}
            self.message = f"{status_code} - {status_message}"
            super().__init__(self.message)

        @property
        def retry_after(self) -> float | None:
            """Seconds Riot asked you to wait before retrying, if it said (only on 429s)."""
            return parse_retry_after(self.headers)

    class FailedToParseJSON(Exception):
        """Failed to parse JSON."""

    class InvalidLocale(ValueError):
        """Invalid Locale. Valid locales are: ar-ae, de-de, en-gb, en-us, ..."""

    class InvalidQueue(ValueError):
        """Invalid Queue. Valid queues are: competitive, unrated, spikerush, ..."""

    class InvalidPlatformType(ValueError):
        """Invalid Platform Type. Valid platform types are: playstation, xbox."""

    class InvalidRiotAPIKey(ValueError):
        """Invalid Riot API Key. A Riot API key is required."""


### Helper Functions ###
def _options(values) -> str:
    """Format a set of valid values for an error message, e.g. "ap, br, eu"."""
    return ", ".join(sorted(values))


def validate_region(region: str):
    """Validate the provided region.

    :param region: The region to validate.
    :raises InvalidRegion: If the region is not valid.
    """
    if region.lower() not in REGIONS:
        raise Exceptions.InvalidRegion(f"Invalid region, valid regions are: {_options(REGIONS)}.")


def validate_cluster(cluster: str):
    """Validate the provided cluster.

    :param cluster: The cluster to validate.
    :raises InvalidCluster: If the cluster is not valid.
    """
    if cluster.lower() not in CLUSTERS:
        raise Exceptions.InvalidCluster(
            f"Invalid cluster, valid clusters are: {_options(CLUSTERS)}."
        )


def validate_platform_type(platformType: str):
    """Validate the provided platform.

    :param platformType: The platform type to validate.
    :raises InvalidPlatformType: If the platform type is not valid.
    """
    if platformType.lower() not in PLATFORM_TYPES:
        raise Exceptions.InvalidPlatformType(
            f"Invalid platform type, valid platforms are: {_options(PLATFORM_TYPES)}."
        )


def validate_queue(queue: str, console: bool = False):
    """Validate the provided queue.

    :param queue: The queue to validate.
    :param console: Check against the console queues instead of the PC queues.
    :raises InvalidQueue: If the queue is not valid.
    """
    valid = CONSOLE_QUEUES if console else QUEUES
    if queue.lower() not in valid:
        raise Exceptions.InvalidQueue(f"Invalid queue, valid queues are: {_options(valid)}.")


def validate_key(key: str):
    """Validate the provided key.

    :param key: The key to validate.
    :raises InvalidRiotAPIKey: If the key is missing.
    """
    if key is None or key == "":
        raise Exceptions.InvalidRiotAPIKey("A Riot API key is required.")


def _segment(value: str) -> str:
    """URL-encode a value for use as one path segment, so `/`, `#` and spaces are safe."""
    return quote(value, safe="")


def _url(routing: str, path: str, query: dict[str, Any] | None = None) -> str:
    """Build a Riot API URL, e.g. ``https://na.api.riotgames.com/val/...?size=10``."""
    url = f"https://{routing.lower()}.api.riotgames.com{path}"
    if query:
        url += "?" + urlencode(query)
    return url


async def verify_content(response: aiohttp.ClientResponse):
    """Helper function to verify response content-type and handle the response appropriately.

    :param response: The aiohttp response object.
    :raises FailedToParseJSON: If the content type is not valid.
    :return: Parsed JSON response.
    """
    content_type = (response.headers.get("Content-Type") or "").strip().lower()
    mime_type = content_type.split(";", 1)[0].strip()
    valid_json_types = {"application/json", "text/json"}

    if mime_type in valid_json_types:
        try:
            return await response.json(content_type=None)
        except json.JSONDecodeError as exc:
            raise Exceptions.FailedToParseJSON(
                f"Failed to parse JSON, content-type: {content_type or 'missing'}."
            ) from exc

    # Some responses have a missing or wrong Content-Type but still contain JSON.
    raw_text = await response.text()
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise Exceptions.FailedToParseJSON(
            f"Failed to parse JSON, content-type: {content_type or 'missing'}."
        ) from exc


async def _response_error(response: aiohttp.ClientResponse) -> Exceptions.RiotAPIResponseError:
    """Build a RiotAPIResponseError from an error response, using Riot's message if there is one.

    Riot's errors look like ``{"status": {"message": "Not found", "status_code": 404}}``.
    Anything else (an HTML error page from a proxy, for example) is used as-is.
    """
    try:
        payload = await verify_content(response)
        status = payload.get("status") if isinstance(payload, dict) else None
        message = (status.get("message") if isinstance(status, dict) else None) or str(payload)
    except Exceptions.FailedToParseJSON:
        message = await response.text()
    return Exceptions.RiotAPIResponseError(response.status, message, response.headers)


### Client ###
class Client:
    """The client that connects to the Riot Games API.

    :param token: A Riot Games API key used to authenticate requests.
    :type token: str
    :param cluster: The default cluster for account endpoints: ``americas``, ``asia``,
        ``esports`` or ``europe``. Pick the one nearest your server.
    :type cluster: str
    :param raw_data: Return raw JSON dicts instead of typed objects. Defaults to False.
    :type raw_data: bool
    :param rate_limit: Keep requests under Riot's rate limits automatically and retry
        requests that get a ``429``. Defaults to True. Turn it off if you handle rate
        limiting yourself; a ``429`` then raises ``RiotAPIResponseError`` straight away.
    :type rate_limit: bool
    :param max_retries: How many times to retry a request that gets a ``429`` before
        raising. Only used when ``rate_limit`` is on. Defaults to 3.
    :type max_retries: int
    """

    def __init__(
        self,
        token: str,
        cluster: str,
        raw_data: bool = False,
        *,
        rate_limit: bool = True,
        max_retries: int = 3,
    ):
        """Initialize the client."""
        validate_cluster(cluster)
        validate_key(token)
        if max_retries < 0:
            raise ValueError("max_retries can't be negative.")

        self.token = token
        self.cluster = cluster
        self.raw_data = raw_data
        self.max_retries = max_retries
        self.rate_limiter: RateLimiter | None = RateLimiter() if rate_limit else None
        self._headers = {"X-Riot-Token": self.token, "User-Agent": USER_AGENT}
        self._timeout = aiohttp.ClientTimeout(total=30)
        self.session: aiohttp.ClientSession | None = None

    async def __aenter__(self):
        self._ensure_session()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    def _ensure_session(self) -> aiohttp.ClientSession:
        # The session is created lazily because aiohttp needs a running event loop.
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=self._timeout)
        return self.session

    async def close(self):
        """Close the aiohttp session."""
        if self.session and not self.session.closed:
            await self.session.close()

    async def _request(
        self, method: str, url: str, headers: Mapping[str, str] | None = None
    ) -> Any:
        """Send a GET request and return the parsed JSON body.

        Every request goes through here, so this is where rate limiting happens.

        :param method: The Riot endpoint name, e.g. ``"val-match-v1.getMatch"``. Riot
            counts method rate limits per endpoint, so the rate limiter needs to know it.
        :param url: The full request URL.
        :param headers: Headers to send. Defaults to the client's API key headers.
        :raises RiotAPIResponseError: If Riot responds with an error. A ``429`` is retried
            first when rate limiting is on.
        """
        session = self._ensure_session()
        headers = headers or self._headers
        limiter = self.rate_limiter
        # Rate limits are counted per routing value, which is the URL's subdomain:
        # https://{routing}.api.riotgames.com/...
        routing = (urlsplit(url).hostname or "").split(".", 1)[0].lower()

        retries = 0
        while True:
            if limiter:
                await limiter.acquire(routing, method)

            async with session.get(url, headers=headers) as resp:
                if limiter:
                    limiter.update(routing, method, resp.headers)

                if resp.status < 400:
                    return await verify_content(resp)

                if not (limiter and resp.status == 429):
                    raise await _response_error(resp)

                # Riot says how long to wait in Retry-After. A 429 caused by Riot's own
                # servers being busy may not include it, so back off 1s, 2s, 4s, ...
                delay = parse_retry_after(resp.headers)
                if delay is None:
                    delay = float(2**retries)
                limit_type = resp.headers.get("X-Rate-Limit-Type")
                # Pause other requests that share this limit, even if this request is about
                # to give up, so they don't run into the same 429.
                limiter.block(routing, method, delay, limit_type)

                if retries >= self.max_retries:
                    raise await _response_error(resp)
                log.info(
                    "429 from %s on %s (%s limit), retrying in %.1fs (retry %d of %d)",
                    method,
                    routing,
                    limit_type or "service",
                    delay,
                    retries + 1,
                    self.max_retries,
                )

            # Sleep after leaving `async with` so the connection goes back to the pool.
            retries += 1
            await asyncio.sleep(delay)

    async def _get(
        self, method: str, url: str, dto: type[T], headers: Mapping[str, str] | None = None
    ) -> T | dict:
        """Request ``url`` and return the response as ``dto``, or as a dict if ``raw_data``."""
        data = await self._request(method, url, headers)
        return data if self.raw_data else fromdict(dto, data)

    ##################
    ### ACCOUNT-V1 ###
    ##################

    async def GET_getByPuuid(self, puuid: str, cluster: str | None = None) -> AccountDto | dict:
        """Get account by PUUID.

        :param puuid: The PUUID of the account.
        :type puuid: str
        :param cluster: The cluster to retrieve from. Defaults to self.cluster.
        :type cluster: str, optional
        :rtype: AccountDto | dict
        :raises InvalidCluster: If the provided cluster is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        cluster = cluster or self.cluster
        validate_cluster(cluster)

        return await self._get(
            "account-v1.getByPuuid",
            _url(cluster, f"/riot/account/v1/accounts/by-puuid/{_segment(puuid)}"),
            AccountDto,
        )

    async def GET_getByRiotId(
        self, gameName: str, tagLine: str | None = None, cluster: str | None = None
    ) -> AccountDto | dict:
        """Get account by Riot ID.

        Pass the name and tag separately, or a whole Riot ID as one string::

            await client.GET_getByRiotId("PlayerName", "NA1")
            await client.GET_getByRiotId("PlayerName#NA1")

        :param gameName: The game name of the account, or a whole ``"gameName#tagLine"``.
        :type gameName: str
        :param tagLine: The tag line of the account. Leave out if ``gameName`` includes it.
        :type tagLine: str, optional
        :param cluster: The cluster to retrieve from. Defaults to self.cluster.
        :type cluster: str, optional
        :rtype: AccountDto | dict
        :raises ValueError: If no tag line is given and ``gameName`` doesn't contain one.
        :raises InvalidCluster: If the provided cluster is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        cluster = cluster or self.cluster
        validate_cluster(cluster)
        if tagLine is None:
            # Riot names can't contain "#", so everything after it is the tag.
            gameName, separator, tagLine = gameName.rpartition("#")
            if not separator or not gameName or not tagLine:
                raise ValueError('Pass a tag line, or a Riot ID like "PlayerName#NA1".')

        return await self._get(
            "account-v1.getByRiotId",
            _url(
                cluster,
                f"/riot/account/v1/accounts/by-riot-id/{_segment(gameName)}/{_segment(tagLine)}",
            ),
            AccountDto,
        )

    async def GET_getByAccessToken(
        self, authorization: str, cluster: str | None = None
    ) -> AccountDto | dict:
        """Get the account of the player who signed in with Riot Sign On (RSO).

        :param authorization: The player's RSO access token, with or without the
            ``"Bearer "`` prefix.
        :type authorization: str
        :param cluster: The cluster to retrieve from. Defaults to self.cluster.
        :type cluster: str, optional
        :rtype: AccountDto | dict
        :raises InvalidCluster: If the provided cluster is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        cluster = cluster or self.cluster
        validate_cluster(cluster)

        if not authorization.lower().startswith("bearer "):
            authorization = f"Bearer {authorization}"
        headers = {**self._headers, "Authorization": authorization}
        return await self._get(
            "account-v1.getByAccessToken",
            _url(cluster, "/riot/account/v1/accounts/me"),
            AccountDto,
            headers,
        )

    async def GET_getActiveShard(
        self, puuid: str, cluster: str | None = None
    ) -> ActiveShardDto | dict:
        """Get the VALORANT shard (region) a player's account is active on.

        :param puuid: The PUUID of the account.
        :type puuid: str
        :param cluster: The cluster to retrieve from. Defaults to self.cluster.
        :type cluster: str, optional
        :rtype: ActiveShardDto | dict
        :raises InvalidCluster: If the provided cluster is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        cluster = cluster or self.cluster
        validate_cluster(cluster)

        return await self._get(
            "account-v1.getActiveShard",
            _url(cluster, f"/riot/account/v1/active-shards/by-game/val/by-puuid/{_segment(puuid)}"),
            ActiveShardDto,
        )

    ######################
    ### VAL-CONTENT-V1 ###
    ######################

    async def GET_getContent(self, region: str, locale: str | None = None) -> ContentDto | dict:
        """Get game content (agents, maps, skins, acts, ...), optionally for one locale.

        Passing a locale is recommended: the response is much smaller and faster. Without
        one, every item includes its name in every language under ``localizedNames``.

        :param region: The region to execute against.
        :type region: str
        :param locale: The locale to retrieve data for, e.g. ``"en-US"``. Defaults to all.
        :type locale: str, optional
        :rtype: ContentDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises InvalidLocale: If the provided locale is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)

        query = None
        if locale:
            if locale.lower() not in LOCALES:
                raise Exceptions.InvalidLocale(
                    f"Invalid locale, valid locales are: {_options(LOCALES.values())}."
                )
            query = {"locale": LOCALES[locale.lower()]}

        return await self._get(
            "val-content-v1.getContent",
            _url(region, "/val/content/v1/contents", query),
            ContentDto,
        )

    ####################
    ### VAL-MATCH-V1 ###
    ####################

    async def GET_getMatch(self, matchId: str, region: str) -> MatchDto | dict:
        """Get match by id.

        :param matchId: The match id.
        :type matchId: str
        :param region: The region to execute against.
        :type region: str
        :rtype: MatchDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)

        return await self._get(
            "val-match-v1.getMatch",
            _url(region, f"/val/match/v1/matches/{_segment(matchId)}"),
            MatchDto,
        )

    async def GET_getMatchlist(self, puuid: str, region: str) -> MatchlistDto | dict:
        """Get matchlist for games played by puuid.

        :param puuid: The PUUID of the account.
        :type puuid: str
        :param region: The region to execute against.
        :type region: str
        :rtype: MatchlistDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)

        return await self._get(
            "val-match-v1.getMatchlist",
            _url(region, f"/val/match/v1/matchlists/by-puuid/{_segment(puuid)}"),
            MatchlistDto,
        )

    async def GET_getRecent(self, queue: str, region: str) -> RecentMatchesDto | dict:
        """Get recent matches.

        Returns a list of match ids that have completed
        in the last 10 minutes for live regions and 12 hours
        for the esports routing value. NA/LATAM/BR share a
        match history deployment. As such, recent matches
        will return a combined list of matches from those
        three regions. Requests are load balanced so you may
        see some inconsistencies as matches are added/removed
        from the list.

        :param queue: The queue to retrieve recent matches for.
        :type queue: str
        :param region: The region to execute against.
        :type region: str
        :rtype: RecentMatchesDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises InvalidQueue: If the provided queue is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)
        validate_queue(queue)

        return await self._get(
            "val-match-v1.getRecent",
            _url(region, f"/val/match/v1/recent-matches/by-queue/{_segment(queue.lower())}"),
            RecentMatchesDto,
        )

    #####################
    ### VAL-RANKED-V1 ###
    #####################

    async def GET_getLeaderboard(
        self, actId: str, region: str, size: int = 200, startIndex: int = 0
    ) -> LeaderboardDto | dict:
        """Get leaderboard for the competitive queue.

        :param actId: The act id. Act ids can be found with GET_getContent.
        :type actId: str
        :param region: The region to execute against.
        :type region: str
        :param size: The amount of entries to retrieve, defaults to 200.
        :type size: int
        :param startIndex: The index to start from, defaults to 0.
        :type startIndex: int
        :rtype: LeaderboardDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises ValueError: If the size is not between 1 and 200.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)
        if size > 200 or size < 1:
            raise ValueError("Invalid size, valid values: 1 to 200.")

        return await self._get(
            "val-ranked-v1.getLeaderboard",
            _url(
                region,
                f"/val/ranked/v1/leaderboards/by-act/{_segment(actId)}",
                {"size": size, "startIndex": startIndex},
            ),
            LeaderboardDto,
        )

    ############################
    ### VAL-CONSOLE-MATCH-V1 ###
    ############################

    async def GET_getConsoleMatch(self, matchId: str, region: str) -> MatchDto | dict:
        """Get match console data.

        :param matchId: The match id.
        :type matchId: str
        :param region: The region to execute against.
        :type region: str
        :rtype: MatchDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)

        return await self._get(
            "val-console-match-v1.getMatch",
            _url(region, f"/val/match/console/v1/matches/{_segment(matchId)}"),
            MatchDto,
        )

    async def GET_getConsoleMatchlist(
        self, puuid: str, region: str, platformType: str
    ) -> MatchlistDto | dict:
        """Get matchlist for console games played by puuid.

        :param puuid: The PUUID of the account.
        :type puuid: str
        :param region: The region to execute against.
        :type region: str
        :param platformType: The platform type to retrieve matchlist for.
        :type platformType: str
        :rtype: MatchlistDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises InvalidPlatformType: If the provided platform type is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)
        validate_platform_type(platformType)

        return await self._get(
            "val-console-match-v1.getMatchlist",
            _url(
                region,
                f"/val/match/console/v1/matchlists/by-puuid/{_segment(puuid)}",
                {"platformType": platformType.lower()},
            ),
            MatchlistDto,
        )

    async def GET_getConsoleRecent(self, queue: str, region: str) -> RecentMatchesDto | dict:
        """Get recent console matches.

        Returns a list of match ids that have completed
        in the last 10 minutes for live regions and 12 hours
        for the esports routing value. NA/LATAM/BR share a
        match history deployment. As such, recent matches
        will return a combined list of matches from those
        three regions. Requests are load balanced so you may
        see some inconsistencies as matches are added/removed
        from the list.

        :param queue: The queue to retrieve recent matches for.
        :type queue: str
        :param region: The region to execute against.
        :type region: str
        :rtype: RecentMatchesDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises InvalidQueue: If the provided queue is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)
        validate_queue(queue, console=True)

        return await self._get(
            "val-console-match-v1.getRecent",
            _url(
                region, f"/val/match/console/v1/recent-matches/by-queue/{_segment(queue.lower())}"
            ),
            RecentMatchesDto,
        )

    #############################
    ### VAL-CONSOLE-RANKED-V1 ###
    #############################

    async def GET_getConsoleLeaderboard(
        self, actId: str, region: str, platformType: str, size: int = 200, startIndex: int = 0
    ) -> LeaderboardDto | dict:
        """Get leaderboard for the console competitive queue.

        :param actId: The act id. Act ids can be found with GET_getContent.
        :type actId: str
        :param region: The region to execute against.
        :type region: str
        :param platformType: The platform type to retrieve leaderboard for.
        :type platformType: str
        :param size: The amount of entries to retrieve, defaults to 200.
        :type size: int
        :param startIndex: The index to start from, defaults to 0.
        :type startIndex: int
        :rtype: LeaderboardDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises InvalidPlatformType: If the provided platform type is invalid.
        :raises ValueError: If the size is not between 1 and 200.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)
        validate_platform_type(platformType)
        if size > 200 or size < 1:
            raise ValueError("Invalid size, valid values: 1 to 200.")

        return await self._get(
            "val-console-ranked-v1.getLeaderboard",
            _url(
                region,
                f"/val/console/ranked/v1/leaderboards/by-act/{_segment(actId)}",
                {"size": size, "startIndex": startIndex, "platformType": platformType.lower()},
            ),
            LeaderboardDto,
        )

    async def iter_leaderboard(
        self,
        actId: str,
        region: str,
        platformType: str | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[PlayerDto | dict]:
        """Go through a ranked leaderboard player by player, fetching pages as needed.

        Riot returns at most 200 players per request. This fetches the next page each time
        you reach the end of the current one, so you don't have to track ``startIndex``::

            async for player in client.iter_leaderboard(act_id, "na", limit=1000):
                print(player.leaderboardRank, player.gameName)

        Pages count against your rate limit like any other request, and the whole
        leaderboard can be thousands of players, so set ``limit`` if you don't need it all.

        :param actId: The act id. Use ``content.active_act.id`` for the current act.
        :param region: The region to execute against.
        :param platformType: ``"playstation"`` or ``"xbox"`` for a console leaderboard.
            Leave out for PC.
        :param limit: Stop after this many players. Defaults to the whole leaderboard.
        :return: An async iterator of leaderboard players (dicts if ``raw_data``).
        """
        fetched = 0
        while limit is None or fetched < limit:
            size = 200 if limit is None else min(200, limit - fetched)
            if platformType:
                page = await self.GET_getConsoleLeaderboard(
                    actId, region, platformType, size=size, startIndex=fetched
                )
            else:
                page = await self.GET_getLeaderboard(actId, region, size=size, startIndex=fetched)

            players = page["players"] if self.raw_data else page.players
            total = page["totalPlayers"] if self.raw_data else page.totalPlayers
            if limit is not None:
                players = players[: limit - fetched]  # in case Riot sends more than asked
            for player in players:
                yield player
            fetched += len(players)
            if not players or fetched >= total:
                return

    #####################
    ### VAL-STATUS-V1 ###
    #####################

    async def GET_getPlatformData(self, region: str) -> PlatformDataDto | dict:
        """Get VALORANT status for the given platform.

        :param region: The region to execute against.
        :type region: str
        :rtype: PlatformDataDto | dict
        :raises InvalidRegion: If the provided region is invalid.
        :raises RiotAPIResponseError: If the API response indicates an error.
        """
        validate_region(region)

        return await self._get(
            "val-status-v1.getPlatformData",
            _url(region, "/val/status/v1/platform-data"),
            PlatformDataDto,
        )

    ###########
    ### RSO ###
    ###########

    def create_RSO_link(
        self,
        redirect_uri: str,
        client_id: str,
        response_type: str,
        scopes: list[str],
        login_hint: str | None = None,
        ui_locales: list[str] | None = None,
        state: str | None = None,
    ) -> str:
        """Create a Riot Sign-On Link.

        :param redirect_uri: OAuth2 callback route.
        :type redirect_uri: str
        :param client_id: Client ID of the RSO application.
        :type client_id: str
        :param response_type: OAuth2 response type, should be 'code' for authorization code flow.
        :type response_type: str
        :param scopes: List of scopes to request, must include 'openid' to authenticate, additional scopes are 'cpid', and 'offline_access'.
        :type scopes: List[str]
        :param login_hint: Used to specify hints to pre-populate data on the login page. Formats {regioncode}, {regioncode}|{username}, {regioncode}#{userid}. Defaults to None.
        :type login_hint: str, optional
        :param ui_locales: List of BCP47 language tag values in order of most to least preferred. Defaults to None.
        :type ui_locales: List[str], optional
        :param state: Opaque value provided to authorize the endpoint, the same value will be returned to the redirect_uri. Defaults to None.
        :type state: str, optional
        :return: The constructed Riot Sign-On link.
        :rtype: str
        """
        # Every value is URL-encoded so user input can't inject extra query parameters.
        # Scopes are joined with "+", which the authorize endpoint reads as a space.
        scope = "+".join(_segment(s) for s in scopes)

        login_hint_query = f"&login_hint={_segment(login_hint)}" if login_hint else ""
        ui_locales_query = f"&ui_locales={_segment(' '.join(ui_locales))}" if ui_locales else ""
        state_query = f"&state={_segment(state)}" if state else ""

        return (
            f"https://auth.riotgames.com/authorize"
            f"?redirect_uri={_segment(redirect_uri)}"
            f"&client_id={_segment(client_id)}"
            f"&response_type={_segment(response_type)}"
            f"&scope={scope}"
            f"{login_hint_query}{ui_locales_query}{state_query}"
        )
