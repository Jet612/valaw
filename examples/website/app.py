"""A simple VALORANT stats website built with valaw and aiohttp.

Pages:
    /          Ranked leaderboard for the current act   (?region=eu)
    /status    Server incidents and maintenance          (?region=eu)

Run it:
    pip install -r requirements.txt
    cp .env.example .env   # then add your Riot API key
    python app.py          # and open http://localhost:8080
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from aiohttp import web
from dotenv import load_dotenv

import valaw
from valaw.objects import LeaderboardDto, PlatformDataDto, StatusContentDto, StatusDto
from valaw.objects.content import ActDto
from valaw.objects.ranked import PlayerDto

log = logging.getLogger("valorant-website")
T = TypeVar("T")

SITE_NAME = "Spike Stats"
LEGAL_NOTICE = (
    f"{SITE_NAME} isn't endorsed by Riot Games and doesn't reflect the views or opinions of "
    "Riot Games or anyone officially involved in producing or managing Riot Games properties. "
    "Riot Games, and all associated properties are trademarks or registered trademarks of "
    "Riot Games, Inc."
)
REGIONS = {
    "na": "North America",
    "eu": "Europe",
    "ap": "Asia Pacific",
    "kr": "Korea",
    "br": "Brazil",
    "latam": "Latin America",
}
DEFAULT_REGION = "na"
LEADERBOARD_SIZE = 50
PAGES = {"/": "Leaderboard", "/status": "Server status"}
STATIC_DIR = Path(__file__).parent / "static"


class UserFacingError(Exception):
    """An error whose message is safe to show on the page."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --- Riot API ------------------------------------------------------------------


class RiotService:
    """Wraps a valaw.Client and caches responses for a few minutes.

    valaw already keeps requests under Riot's rate limits and retries 429s. The cache means a
    busy page costs one Riot request every few minutes instead of one per visitor.
    """

    def __init__(self, token: str):
        # This site only calls regional endpoints (content, ranked, status), so the
        # cluster used for account calls doesn't matter here.
        self.client = valaw.Client(token, "americas")
        # Keys are (endpoint, region, ...) and regions are checked first, so these stay small.
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self._locks: defaultdict[tuple, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def close(self) -> None:
        await self.client.close()

    async def _cached(self, key: tuple, ttl: float, fetch: Callable[[], Awaitable[T]]) -> T:
        # One lock per key: visitors who arrive while a value is loading wait here and then
        # find it cached, instead of each asking Riot for the same thing.
        async with self._locks[key]:
            hit = self._cache.get(key)
            if hit is not None and hit[0] > time.monotonic():
                return hit[1]
            value = await fetch()
            self._cache[key] = (time.monotonic() + ttl, value)
            return value

    async def current_act(self, region: str) -> ActDto:
        content = await self._cached(
            ("content", region), 60 * 60, lambda: self.client.GET_getContent(region, "en-US")
        )
        if content.active_act is None:
            raise UserFacingError(
                "Riot isn't reporting an active act right now, so there's no leaderboard yet.",
                status=503,
            )
        return content.active_act

    async def leaderboard(self, region: str) -> tuple[ActDto, LeaderboardDto]:
        act = await self.current_act(region)
        board = await self._cached(
            ("leaderboard", region, act.id),
            5 * 60,
            lambda: self.client.GET_getLeaderboard(act.id, region, size=LEADERBOARD_SIZE),
        )
        return act, board

    async def status(self, region: str) -> PlatformDataDto:
        return await self._cached(
            ("status", region), 2 * 60, lambda: self.client.GET_getPlatformData(region)
        )


def describe_error(exc: BaseException) -> str | None:
    """Turn an exception into a message for the visitor, or None if it's a bug."""
    if isinstance(exc, UserFacingError):
        return str(exc)
    if isinstance(exc, valaw.Exceptions.RiotAPIResponseError):
        if exc.status_code in (401, 403):
            return (
                "Riot refused this site's API key. Development keys expire every 24 hours, "
                "and most VALORANT endpoints need a production key."
            )
        if exc.status_code == 404:
            return "Riot didn't find any data for that."
        if exc.status_code == 429:
            # valaw already waited and retried, so Riot is still limiting the site.
            return "This site is being rate limited by Riot. Try again in a minute."
        if exc.status_code >= 500:
            return "The Riot API is having problems right now. Try again later."
        return "Riot rejected the request."
    return None


# --- Pages ---------------------------------------------------------------------

RIOT = web.AppKey("riot", RiotService)


def region_of(request: web.Request) -> str:
    region = request.query.get("region", DEFAULT_REGION).lower()
    if region not in REGIONS:
        raise UserFacingError(f"Unknown region. Pick one of: {', '.join(REGIONS)}.", status=404)
    return region


async def leaderboard_page(request: web.Request) -> web.Response:
    region = region_of(request)
    act, board = await request.app[RIOT].leaderboard(region)

    rows = "\n".join(leaderboard_row(p) for p in board.players)
    if not rows:
        rows = '<tr><td colspan="5" class="muted">The leaderboard is empty.</td></tr>'
    content = f"""
<h1>{html.escape(REGIONS[region])} leaderboard</h1>
<p class="lede">Top {len(board.players)} of {board.totalPlayers:,} ranked players
in {html.escape(act.name)}. Updated every 5 minutes.</p>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th class="num">#</th><th>Player</th><th>Rank</th>
        <th class="num">Rating</th><th class="num">Wins</th>
      </tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
</div>"""
    return render("Leaderboard", content, path="/", region=region)


def leaderboard_row(player: PlayerDto) -> str:
    if player.tagLine:
        name = html.escape(f"{player.gameName}#{player.tagLine}")
    else:
        # Players who hid their name come back without one. Keep them anonymous.
        name = '<span class="muted">Anonymous player</span>'
    return (
        f'<tr><td class="num">{player.leaderboardRank}</td><td>{name}</td>'
        f"<td>{html.escape(player.tier_name)}</td>"
        f'<td class="num">{player.rankedRating:,} RR</td>'
        f'<td class="num">{player.numberOfWins:,}</td></tr>'
    )


async def status_page(request: web.Request) -> web.Response:
    region = region_of(request)
    data = await request.app[RIOT].status(region)

    entries = [("Incident", s) for s in data.incidents]
    entries += [("Maintenance", s) for s in data.maintenances]
    if entries:
        items = "\n".join(status_item(kind, entry) for kind, entry in entries)
        body = f'<div class="status-list">\n{items}\n</div>'
    else:
        body = '<p class="all-clear">No incidents or maintenance reported.</p>'

    content = f"""
<h1>{html.escape(REGIONS[region])} server status</h1>
<p class="lede">Incidents and maintenance reported by Riot. Updated every 2 minutes.</p>
{body}"""
    return render("Server status", content, path="/status", region=region)


def status_item(kind: str, entry: StatusDto) -> str:
    title = english(entry.titles) or "Untitled"
    latest = max(entry.updates, key=lambda update: update.created_at, default=None)
    message = english(latest.translations) if latest else ""
    detail = entry.incident_severity or entry.maintenance_status or ""

    meta = f'<span class="tag tag-{kind.lower()}">{kind}</span>'
    if detail:
        meta += f" {html.escape(detail.replace('_', ' '))} ·"
    meta += f" since {html.escape(entry.created_at[:10])}"
    message_html = f"\n  <p>{html.escape(message)}</p>" if message else ""
    return (
        f'<article class="status-item">\n  <p class="status-meta">{meta}</p>\n'
        f"  <h2>{html.escape(title)}</h2>{message_html}\n</article>"
    )


def english(texts: list[StatusContentDto]) -> str:
    """The English text from a list of translations, or the first one if there's no English."""
    for text in texts:
        if text.locale.lower().startswith("en"):
            return text.content
    return texts[0].content if texts else ""


def render(title: str, content: str, *, path: str, region: str, status: int = 200) -> web.Response:
    """Wrap a page's content in the shared layout: header, region picker, legal footer."""
    nav = "".join(
        f'<a href="{href}?region={region}"{current(href == path, "page")}>{label}</a>'
        for href, label in PAGES.items()
    )
    regions = "".join(
        f'<a href="{path}?region={code}"{current(code == region)}>{html.escape(name)}</a>'
        for code, name in REGIONS.items()
    )
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} · {html.escape(SITE_NAME)}</title>
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
  <header class="site-header">
    <a class="brand" href="/?region={region}">{html.escape(SITE_NAME)}</a>
    <nav aria-label="Pages">{nav}</nav>
  </header>
  <main>
    <nav class="regions" aria-label="Region">{regions}</nav>
{content}
  </main>
  <footer>{html.escape(LEGAL_NOTICE)}</footer>
</body>
</html>
"""
    return web.Response(text=page, content_type="text/html", status=status)


def current(is_current: bool, kind: str = "true") -> str:
    return f' aria-current="{kind}"' if is_current else ""


@web.middleware
async def error_pages(request: web.Request, handler) -> web.StreamResponse:
    """Show a friendly page for Riot errors and missing pages instead of a stack trace."""
    try:
        return await handler(request)
    except web.HTTPNotFound:
        title, message, status = "Page not found", "That page doesn't exist.", 404
    except web.HTTPException:
        raise
    except Exception as exc:
        title, message, status = "Couldn't load this page", describe_error(exc), 502
        if isinstance(exc, UserFacingError):
            status = exc.status
        if message is None:
            log.exception("Error rendering %s", request.path, exc_info=exc)
            message, status = "Something went wrong loading this page.", 500

    region = request.query.get("region", "").lower()
    content = f'<h1>{html.escape(title)}</h1>\n<p class="lede">{html.escape(message)}</p>'
    return render(
        title,
        content,
        path=request.path if request.path in PAGES else "/",
        region=region if region in REGIONS else DEFAULT_REGION,
        status=status,
    )


# --- App -----------------------------------------------------------------------


def create_app(riot: RiotService) -> web.Application:
    app = web.Application(middlewares=[error_pages])
    app[RIOT] = riot
    app.router.add_get("/", leaderboard_page)
    app.router.add_get("/status", status_page)
    app.router.add_static("/static", STATIC_DIR)
    app.on_cleanup.append(close_riot)
    return app


async def close_riot(app: web.Application) -> None:
    await app[RIOT].close()


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    riot = RiotService(os.environ["RIOT_API_TOKEN"])
    web.run_app(
        create_app(riot),
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8080")),
    )


if __name__ == "__main__":
    main()
