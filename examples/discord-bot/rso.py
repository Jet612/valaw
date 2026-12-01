"""Riot Sign On (RSO): Discord users link their Riot account by signing in with Riot.

Riot requires VALORANT products to get each player's opt-in through RSO before showing
their match history. This module runs a small web server for the OAuth callback and
remembers which Discord user linked which Riot account.

The flow:
    1. /link gives the Discord user a one-time sign-in URL.
    2. They sign in with Riot, and Riot redirects to the callback.
    3. The callback shows which Discord account the Riot account will be linked to,
       and nothing is saved until the person who signed in confirms. A /link URL
       forwarded to someone else can't silently link their Riot account.

RSO client credentials are issued by Riot after your product has a production key.
"""

from __future__ import annotations

import html
import json
import logging
import secrets
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from riot import RiotService

log = logging.getLogger("valorant-bot.rso")

TOKEN_URL = "https://auth.riotgames.com/token"
STATE_TTL = 10 * 60
"""Seconds a /link sign-in URL, and the confirmation page after it, stay valid."""


@dataclass
class LinkedAccount:
    puuid: str
    game_name: str
    tag_line: str

    @property
    def riot_id(self) -> str:
        return f"{self.game_name}#{self.tag_line}"


@dataclass
class PendingLink:
    """A sign-in in progress for one Discord user."""

    discord_id: int
    discord_name: str
    generation: int
    expires_at: float
    account: LinkedAccount | None = None  # set once Riot says who signed in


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
        self._commit({**self._links, str(discord_id): account})

    def remove(self, discord_id: int) -> bool:
        key = str(discord_id)
        if key not in self._links:
            return False
        self._commit({k: v for k, v in self._links.items() if k != key})
        return True

    def _commit(self, links: dict[str, LinkedAccount]) -> None:
        """Write to disk first, so memory never disagrees with the file if saving fails."""
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: asdict(v) for k, v in links.items()}, indent=2))
        tmp.replace(self.path)
        self._links = links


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
        self.callback_path = urlsplit(redirect_uri).path or "/"
        self.confirm_path = self.callback_path.rstrip("/") + "/confirm"
        self._sign_ins: dict[str, PendingLink] = {}  # OAuth state -> pending link
        self._confirms: dict[str, PendingLink] = {}  # confirmation token -> pending link
        # Bumped by revoke(), so sign-ins started before an /unlink can't save afterwards.
        self._generation: defaultdict[int, int] = defaultdict(int)
        self._runner: web.AppRunner | None = None
        self._session: aiohttp.ClientSession | None = None

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get(self.callback_path, self.callback)
        app.router.add_post(self.confirm_path, self.confirm)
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

    def login_url(self, discord_id: int, discord_name: str) -> str:
        """A one-time Riot sign-in URL for this Discord user."""
        self._drop_expired()
        state = secrets.token_urlsafe(24)
        self._sign_ins[state] = PendingLink(
            discord_id=discord_id,
            discord_name=discord_name,
            generation=self._generation[discord_id],
            expires_at=time.monotonic() + STATE_TTL,
        )
        return self.riot.client.create_RSO_link(
            redirect_uri=self.redirect_uri,
            client_id=self.client_id,
            response_type="code",
            scopes=["openid"],
            state=state,
        )

    def revoke(self, discord_id: int) -> None:
        """Cancel every unfinished sign-in for this user. Call it on /unlink."""
        self._generation[discord_id] += 1
        self._sign_ins = {s: p for s, p in self._sign_ins.items() if p.discord_id != discord_id}
        self._confirms = {t: p for t, p in self._confirms.items() if p.discord_id != discord_id}

    async def callback(self, request: web.Request) -> web.Response:
        if "error" in request.query:
            return page("Sign-in cancelled", "No account was linked. Run /link to try again.")

        pending = self._sign_ins.pop(request.query.get("state", ""), None)
        code = request.query.get("code")
        if not self._is_live(pending) or not code:
            return page("Link expired", "This sign-in link expired. Run /link again.", 400)

        try:
            access_token = await self.exchange_code(code)
            account = await self.riot.client.GET_getByAccessToken(f"Bearer {access_token}")
        except Exception:
            log.exception("RSO sign-in failed for Discord user %s", pending.discord_id)
            return page("Something went wrong", "Riot sign-in failed. Run /link to retry.", 502)

        if not self._is_live(pending):  # the user ran /unlink while we waited on Riot
            return page("Link cancelled", "This sign-in was cancelled. Run /link again.", 400)

        pending.account = LinkedAccount(
            account.puuid, account.gameName or "", account.tagLine or ""
        )
        token = secrets.token_urlsafe(24)
        self._confirms[token] = pending
        return confirm_page(self.confirm_path, token, pending)

    async def confirm(self, request: web.Request) -> web.Response:
        form = await request.post()
        pending = self._confirms.pop(str(form.get("token", "")), None)
        if not self._is_live(pending) or pending.account is None:
            return page("Link expired", "This sign-in link expired. Run /link again.", 400)

        self.links.set(pending.discord_id, pending.account)
        return page("Account linked", f"Linked {pending.account.riot_id}. You can close this tab.")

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

    def _is_live(self, pending: PendingLink | None) -> bool:
        return (
            pending is not None
            and pending.expires_at > time.monotonic()
            and pending.generation == self._generation[pending.discord_id]
        )

    def _drop_expired(self) -> None:
        now = time.monotonic()
        self._sign_ins = {s: p for s, p in self._sign_ins.items() if p.expires_at > now}
        self._confirms = {t: p for t, p in self._confirms.items() if p.expires_at > now}


def page(title: str, message: str, status: int = 200) -> web.Response:
    return html_response(title, f"<p>{html.escape(message)}</p>", status)


def confirm_page(action: str, token: str, pending: PendingLink) -> web.Response:
    assert pending.account is not None
    riot_id = html.escape(pending.account.riot_id)
    discord_name = html.escape(pending.discord_name)
    body = (
        f"<p>Link Riot account <b>{riot_id}</b> to Discord user <b>@{discord_name}</b>?</p>"
        f"<p>Only continue if <b>@{discord_name}</b> is your Discord account. "
        "The linked Discord user can show your VALORANT match history with this bot.</p>"
        f"<form method=post action='{html.escape(action)}'>"
        f"<input type=hidden name=token value='{html.escape(token)}'>"
        "<button type=submit>Link my account</button></form>"
        "<p>Not you? Close this tab and nothing will be linked.</p>"
    )
    return html_response("Confirm account link", body)


def html_response(title: str, body: str, status: int = 200) -> web.Response:
    text = (
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        f"<title>{html.escape(title)}</title>"
        "<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1>{html.escape(title)}</h1>{body}"
    )
    return web.Response(text=text, content_type="text/html", status=status)
