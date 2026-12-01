"""Riot Sign On (RSO): Discord users link their Riot account by signing in with Riot.

Riot requires VALORANT products to get each player's opt-in through RSO before showing
their match history. This module runs a small web server for the OAuth callback and
remembers which Discord user linked which Riot account.

RSO client credentials are issued by Riot after your product has a production key.
"""

from __future__ import annotations

import html
import json
import secrets
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from riot import RiotService

TOKEN_URL = "https://auth.riotgames.com/token"
STATE_TTL = 10 * 60
"""Seconds a /link sign-in URL stays valid."""


@dataclass
class LinkedAccount:
    puuid: str
    game_name: str
    tag_line: str

    @property
    def riot_id(self) -> str:
        return f"{self.game_name}#{self.tag_line}"


class LinkStore:
    """Maps Discord user IDs to linked Riot accounts, saved to a JSON file.

    Fine for one bot process. Use a real database if you run several.
    """

    def __init__(self, path: Path):
        self.path = path
        self._links: dict[str, LinkedAccount] = {}
        if path.exists():
            raw = json.loads(path.read_text())
            self._links = {user_id: LinkedAccount(**data) for user_id, data in raw.items()}

    def get(self, discord_id: int) -> LinkedAccount | None:
        return self._links.get(str(discord_id))

    def set(self, discord_id: int, account: LinkedAccount) -> None:
        self._links[str(discord_id)] = account
        self._save()

    def remove(self, discord_id: int) -> bool:
        removed = self._links.pop(str(discord_id), None) is not None
        if removed:
            self._save()
        return removed

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: asdict(v) for k, v in self._links.items()}, indent=2))
        tmp.replace(self.path)


class RSOServer:
    """Builds sign-in links and handles Riot's OAuth callback."""

    def __init__(
        self,
        riot: RiotService,
        links: LinkStore,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        host: str = "0.0.0.0",
        port: int = 8080,
    ):
        self.riot = riot
        self.links = links
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.host = host
        self.port = port
        self._pending: dict[str, tuple[int, float]] = {}  # state -> (discord id, expiry)
        self._runner: web.AppRunner | None = None
        self._session: aiohttp.ClientSession | None = None

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get(urlsplit(self.redirect_uri).path or "/", self.callback)
        return app

    async def start(self) -> None:
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        self._runner = web.AppRunner(self.app())
        await self._runner.setup()
        await web.TCPSite(self._runner, self.host, self.port).start()

    async def close(self) -> None:
        if self._runner:
            await self._runner.cleanup()
        if self._session:
            await self._session.close()

    def login_url(self, discord_id: int) -> str:
        """A one-time Riot sign-in URL tied to this Discord user."""
        now = time.monotonic()
        self._pending = {s: v for s, v in self._pending.items() if v[1] > now}
        state = secrets.token_urlsafe(24)
        self._pending[state] = (discord_id, now + STATE_TTL)
        return self.riot.client.create_RSO_link(
            redirect_uri=self.redirect_uri,
            client_id=self.client_id,
            response_type="code",
            scopes=["openid"],
            state=state,
        )

    async def callback(self, request: web.Request) -> web.Response:
        if "error" in request.query:
            return page("Sign-in cancelled", "No account was linked. Run /link to try again.")

        pending = self._pending.pop(request.query.get("state", ""), None)
        code = request.query.get("code")
        if pending is None or pending[1] < time.monotonic() or not code:
            return page("Link expired", "This sign-in link expired. Run /link again.", 400)

        discord_id, _ = pending
        try:
            access_token = await self.exchange_code(code)
            account = await self.riot.client.GET_getByAccessToken(f"Bearer {access_token}")
        except Exception:
            return page("Something went wrong", "Riot sign-in failed. Run /link to retry.", 502)

        linked = LinkedAccount(account.puuid, account.gameName or "", account.tagLine or "")
        self.links.set(discord_id, linked)
        return page("Account linked", f"Linked {linked.riot_id}. You can close this tab.")

    async def exchange_code(self, code: str) -> str:
        """Trade the authorization code from the callback for an access token."""
        assert self._session is not None, "call start() first"
        async with self._session.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
            },
            auth=aiohttp.BasicAuth(self.client_id, self.client_secret),
        ) as resp:
            resp.raise_for_status()
            return (await resp.json())["access_token"]


def page(title: str, message: str, status: int = 200) -> web.Response:
    body = (
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        f"<title>{html.escape(title)}</title>"
        "<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>"
    )
    return web.Response(text=body, content_type="text/html", status=status)
