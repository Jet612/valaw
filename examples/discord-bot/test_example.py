"""Offline tests for the Discord bot example's Riot and RSO logic.

Run from the repository root:
    python -m unittest discover -s examples/discord-bot -p "test_*.py"
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import riot
import rso
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import valaw
from valaw.objects import AccountDto, MatchlistDto, MatchlistEntryDto

REDIRECT_URI = "https://bot.example/rso/callback"
AUTH_CODE = "auth-code-xyz"


def rate_limited() -> valaw.Exceptions.RiotAPIResponseError:
    return valaw.Exceptions.RiotAPIResponseError(429, "Rate limit exceeded")


class TTLCacheTests(unittest.TestCase):
    def test_entries_expire(self):
        cache = riot.TTLCache(ttl=10)
        with patch.object(riot.time, "monotonic", return_value=100.0):
            cache.set("key", "value")
        with patch.object(riot.time, "monotonic", return_value=105.0):
            self.assertEqual(cache.get("key"), "value")
        with patch.object(riot.time, "monotonic", return_value=111.0):
            self.assertIsNone(cache.get("key"))

    def test_evicts_when_full(self):
        cache = riot.TTLCache(ttl=60, maxsize=2)
        for key in ("a", "b", "c"):
            cache.set(key, key)
        self.assertEqual(len(cache._data), 2)
        self.assertEqual(cache.get("c"), "c")


class RiotServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        patcher = patch.object(riot, "RETRY_DELAYS", (0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service = riot.RiotService("RGAPI-test")
        self.addAsyncCleanup(self.service.close)

    async def test_retries_429_then_succeeds(self):
        fn = AsyncMock(side_effect=[rate_limited(), rate_limited(), "ok"])
        self.assertEqual(await self.service._call(fn), "ok")
        self.assertEqual(fn.await_count, 3)

    async def test_gives_up_after_retries(self):
        fn = AsyncMock(side_effect=rate_limited())
        with self.assertRaises(valaw.Exceptions.RiotAPIResponseError):
            await self.service._call(fn)
        self.assertEqual(fn.await_count, len(riot.RETRY_DELAYS) + 1)

    async def test_other_errors_are_not_retried(self):
        fn = AsyncMock(side_effect=valaw.Exceptions.RiotAPIResponseError(403, "Forbidden"))
        with self.assertRaises(valaw.Exceptions.RiotAPIResponseError):
            await self.service._call(fn)
        self.assertEqual(fn.await_count, 1)

    async def test_last_match_picks_newest_and_caches_it(self):
        client = self.service.client
        client.GET_getMatchlist = AsyncMock(
            return_value=MatchlistDto(
                "p1",
                [MatchlistEntryDto("old", 1, "competitive"), MatchlistEntryDto("new", 5, "")],
            )
        )
        client.GET_getMatch = AsyncMock(return_value="match")

        self.assertEqual(await self.service.last_match("p1", "na"), "match")
        self.assertEqual(await self.service.last_match("p1", "na"), "match")
        client.GET_getMatch.assert_awaited_once_with("new", "na")

    async def test_last_match_with_no_history(self):
        self.service.client.GET_getMatchlist = AsyncMock(return_value=MatchlistDto("p1", []))
        with self.assertRaises(riot.UserFacingError):
            await self.service.last_match("p1", "na")


class DescribeErrorTests(unittest.TestCase):
    def test_maps_riot_status_codes(self):
        for code in (400, 401, 403, 404, 429, 503):
            error = valaw.Exceptions.RiotAPIResponseError(code, "x")
            self.assertIsNotNone(riot.describe_error(error), code)

    def test_unknown_errors_are_bugs(self):
        self.assertIsNone(riot.describe_error(RuntimeError("boom")))


class LinkStoreTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "links.json"

    def test_round_trip(self):
        store = rso.LinkStore(self.path)
        store.set(1, rso.LinkedAccount("p1", "Name", "TAG"))
        reloaded = rso.LinkStore(self.path)
        self.assertEqual(reloaded.get(1), rso.LinkedAccount("p1", "Name", "TAG"))
        self.assertTrue(reloaded.remove(1))
        self.assertFalse(reloaded.remove(1))
        self.assertIsNone(rso.LinkStore(self.path).get(1))

    def test_failed_save_leaves_memory_unchanged(self):
        store = rso.LinkStore(self.path)
        account = rso.LinkedAccount("p1", "Name", "TAG")
        store.set(1, account)
        with patch.object(Path, "write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                store.remove(1)
            with self.assertRaises(OSError):
                store.set(2, account)
        self.assertEqual(store.get(1), account)
        self.assertIsNone(store.get(2))


class RSOServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = riot.RiotService("RGAPI-test")
        self.addAsyncCleanup(self.service.close)
        self.service.client.GET_getByAccessToken = AsyncMock(
            return_value=AccountDto("p1", "Riot Name", "NA1")
        )
        self.links = rso.LinkStore(Path(tempfile.mkdtemp()) / "links.json")
        self.server = rso.RSOServer(
            self.service,
            self.links,
            client_id="client-id",
            client_secret="secret",
            redirect_uri=REDIRECT_URI,
        )
        self.server.exchange_code = AsyncMock(return_value="access-token")
        self.http = TestClient(TestServer(self.server.app()))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)

    def start_link(self, discord_id=1, name="alice") -> str:
        url = self.server.login_url(discord_id, name)
        return url.split("state=")[1]

    async def sign_in(self, state: str):
        return await self.http.get("/rso/callback", params={"state": state, "code": AUTH_CODE})

    async def confirm(self, html_text: str):
        token = html_text.split("name=token value='")[1].split("'")[0]
        return await self.http.post("/rso/callback/confirm", data={"token": token})

    async def test_full_link_flow_requires_confirmation(self):
        resp = await self.sign_in(self.start_link())
        text = await resp.text()
        self.assertEqual(resp.status, 200)
        self.assertIn("Riot Name#NA1", text)
        self.assertIn("@alice", text)
        self.assertIsNone(self.links.get(1), "nothing is saved before confirming")

        resp = await self.confirm(text)
        self.assertEqual(resp.status, 200)
        self.assertEqual(self.links.get(1), rso.LinkedAccount("p1", "Riot Name", "NA1"))
        self.server.exchange_code.assert_awaited_once_with(AUTH_CODE)
        self.service.client.GET_getByAccessToken.assert_awaited_once_with("Bearer access-token")

    async def test_confirmation_page_escapes_names(self):
        resp = await self.sign_in(self.start_link(name="<script>"))
        self.assertNotIn("<script>", await resp.text())

    async def test_unknown_and_reused_states_are_rejected(self):
        self.assertEqual((await self.sign_in("bogus")).status, 400)
        state = self.start_link()
        self.assertEqual((await self.sign_in(state)).status, 200)
        self.assertEqual((await self.sign_in(state)).status, 400)

    async def test_expired_state_is_rejected(self):
        state = self.start_link()
        with patch.object(rso.time, "monotonic", return_value=rso.time.monotonic() + 3600):
            self.assertEqual((await self.sign_in(state)).status, 400)

    async def test_confirm_token_works_once(self):
        text = await (await self.sign_in(self.start_link())).text()
        self.assertEqual((await self.confirm(text)).status, 200)
        self.links.remove(1)
        self.assertEqual((await self.confirm(text)).status, 400)
        self.assertIsNone(self.links.get(1))

    async def test_cancelled_sign_in(self):
        resp = await self.http.get("/rso/callback", params={"error": "access_denied"})
        self.assertIn("Sign-in cancelled", await resp.text())

    async def test_unlink_before_sign_in_revokes_url(self):
        state = self.start_link()
        self.server.revoke(1)
        self.assertEqual((await self.sign_in(state)).status, 400)

    async def test_unlink_during_callback_does_not_relink(self):
        async def unlink_midway(code):
            self.server.revoke(1)
            return "access-token"

        self.server.exchange_code = AsyncMock(side_effect=unlink_midway)
        resp = await self.sign_in(self.start_link())
        self.assertEqual(resp.status, 400)
        self.assertIsNone(self.links.get(1))

    async def test_unlink_on_confirmation_page_does_not_relink(self):
        text = await (await self.sign_in(self.start_link())).text()
        self.server.revoke(1)
        self.assertEqual((await self.confirm(text)).status, 400)
        self.assertIsNone(self.links.get(1))

    async def test_failed_sign_in_is_logged(self):
        self.server.exchange_code = AsyncMock(side_effect=RuntimeError("bad credentials"))
        with self.assertLogs("valorant-bot.rso", level="ERROR") as logs:
            resp = await self.sign_in(self.start_link())
        self.assertEqual(resp.status, 502)
        self.assertIn("bad credentials", "\n".join(logs.output))
        self.assertNotIn(AUTH_CODE, "\n".join(logs.output))


class TokenExchangeTests(unittest.IsolatedAsyncioTestCase):
    async def test_sends_basic_auth_and_form(self):
        seen = {}

        async def token_endpoint(request):
            seen["auth"] = request.headers.get("Authorization")
            seen["form"] = dict(await request.post())
            return web.json_response({"access_token": "AT"})

        app = web.Application()
        app.router.add_post("/token", token_endpoint)
        async with TestServer(app) as token_server:
            service = riot.RiotService("RGAPI-test")
            server = rso.RSOServer(
                service,
                rso.LinkStore(Path(tempfile.mkdtemp()) / "links.json"),
                client_id="cid",
                client_secret="sec",
                redirect_uri=REDIRECT_URI,
                port=0,
            )
            with patch.object(rso, "TOKEN_URL", str(token_server.make_url("/token"))):
                await server.start()
                try:
                    self.assertEqual(await server.exchange_code("CODE"), "AT")
                finally:
                    await server.close()
                    await service.close()

        self.assertEqual(seen["auth"], "Basic Y2lkOnNlYw==")  # base64("cid:sec")
        self.assertEqual(
            seen["form"],
            {"grant_type": "authorization_code", "code": "CODE", "redirect_uri": REDIRECT_URI},
        )


if __name__ == "__main__":
    unittest.main()
