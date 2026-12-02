"""Offline tests for the website example.

Run from the repository root:
    python -m unittest discover -s examples/website -p "test_*.py"
"""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import app
from aiohttp.test_utils import TestClient, TestServer

import valaw
from valaw.objects.ranked import LeaderboardDto, PlayerDto
from valaw.objects.status import ContentDto, PlatformDataDto, StatusDto, UpdateDto

ACT = SimpleNamespace(id="act-1", name="ACT III")


def board(*players: PlayerDto) -> LeaderboardDto:
    return LeaderboardDto(actId="act-1", players=list(players), totalPlayers=12345, shard="na")


def platform(incidents=(), maintenances=()) -> PlatformDataDto:
    return PlatformDataDto("NA", "North America", ["en_US"], list(maintenances), list(incidents))


def update(created_at: str, message: str) -> UpdateDto:
    return UpdateDto(
        1, "Riot", True, ["riotclient"], created_at, translations=[ContentDto("en_US", message)]
    )


class WebsiteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.riot = app.RiotService("RGAPI-test")
        self.client = self.riot.client
        self.client.GET_getContent = AsyncMock(return_value=SimpleNamespace(active_act=ACT))
        self.client.GET_getLeaderboard = AsyncMock(
            return_value=board(
                PlayerDto(1, 1024, 120, 27, "p1", "Top Player", "NA1"),
                PlayerDto(2, 980, 101, 27),  # hid their name
            )
        )
        self.client.GET_getPlatformData = AsyncMock(return_value=platform())

        self.http = TestClient(TestServer(app.create_app(self.riot)))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)

    async def get(self, path: str, **params):
        resp = await self.http.get(path, params=params)
        return resp.status, await resp.text()

    # --- Leaderboard -----------------------------------------------------------

    async def test_leaderboard_lists_players(self):
        status, text = await self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("North America leaderboard", text)
        self.assertIn("Top Player#NA1", text)
        self.assertIn("1,024 RR", text)
        self.assertIn("Radiant", text)
        self.assertIn("12,345", text)
        self.assertIn("ACT III", text)
        self.assertIn("endorsed by Riot Games", text)
        self.client.GET_getLeaderboard.assert_awaited_once_with(
            "act-1", "na", size=app.LEADERBOARD_SIZE
        )

    async def test_hidden_names_stay_anonymous(self):
        _, text = await self.get("/")
        self.assertIn("Anonymous player", text)
        self.assertNotIn("Private#", text)

    async def test_region_comes_from_the_query(self):
        status, text = await self.get("/", region="EU")
        self.assertEqual(status, 200)
        self.assertIn("Europe leaderboard", text)
        self.client.GET_getContent.assert_awaited_once_with("eu", "en-US")

    async def test_unknown_region_is_not_found(self):
        status, text = await self.get("/", region="moon")
        self.assertEqual(status, 404)
        self.assertIn("Unknown region", text)
        self.client.GET_getContent.assert_not_awaited()

    async def test_names_are_escaped(self):
        self.client.GET_getLeaderboard.return_value = board(
            PlayerDto(1, 900, 50, 27, "p1", "<script>alert(1)</script>", "TAG")
        )
        _, text = await self.get("/")
        self.assertNotIn("<script>", text)
        self.assertIn("&lt;script&gt;", text)

    async def test_responses_are_cached(self):
        await self.get("/")
        await self.get("/")
        self.client.GET_getContent.assert_awaited_once()
        self.client.GET_getLeaderboard.assert_awaited_once()

    async def test_cache_expires(self):
        await self.get("/")
        # Swap the clock only inside app.py: patching time.monotonic itself would also move
        # asyncio's clock.
        later = app.time.monotonic() + 10 * 60
        with patch.object(app, "time", SimpleNamespace(monotonic=lambda: later)):
            await self.get("/")
        self.assertEqual(self.client.GET_getLeaderboard.await_count, 2)

    async def test_overlapping_requests_share_one_fetch(self):
        calls = 0

        async def fetch():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0)  # let the other requests arrive while this one loads
            return "value"

        results = await asyncio.gather(*(self.riot._cached(("k",), 60, fetch) for _ in range(5)))
        self.assertEqual(results, ["value"] * 5)
        self.assertEqual(calls, 1)

    async def test_failed_fetch_is_not_cached(self):
        fetch = AsyncMock(side_effect=[RuntimeError("boom"), "value"])
        with self.assertRaises(RuntimeError):
            await self.riot._cached(("k",), 60, fetch)
        self.assertEqual(await self.riot._cached(("k",), 60, fetch), "value")

    async def test_no_active_act(self):
        self.client.GET_getContent.return_value = SimpleNamespace(active_act=None)
        status, text = await self.get("/")
        self.assertEqual(status, 503)
        self.assertIn("active act", text)

    # --- Server status ---------------------------------------------------------

    async def test_status_all_clear(self):
        status, text = await self.get("/status", region="kr")
        self.assertEqual(status, 200)
        self.assertIn("Korea server status", text)
        self.assertIn("No incidents or maintenance reported", text)
        self.client.GET_getPlatformData.assert_awaited_once_with("kr")

    async def test_status_shows_english_title_and_latest_update(self):
        incident = StatusDto(
            id=1,
            titles=[ContentDto("fr_FR", "Problèmes de connexion"), ContentDto("en_US", "Login")],
            updates=[
                update("2026-11-30T10:00:00Z", "Investigating"),
                update("2026-11-30T12:00:00Z", "A fix is rolling out"),
            ],
            created_at="2026-11-30T09:55:00Z",
            platforms=["windows"],
            incident_severity="warning",
        )
        maintenance = StatusDto(
            id=2,
            titles=[ContentDto("en_US", "Patch 12.01")],
            updates=[],
            created_at="2026-12-02T08:00:00Z",
            platforms=["windows"],
            maintenance_status="scheduled",
        )
        self.client.GET_getPlatformData.return_value = platform([incident], [maintenance])

        _, text = await self.get("/status")
        self.assertIn("<h2>Login</h2>", text)
        self.assertIn("A fix is rolling out", text)
        self.assertNotIn("Investigating", text)
        self.assertIn("warning", text)
        self.assertIn("Patch 12.01", text)
        self.assertIn("scheduled", text)

    # --- Errors ----------------------------------------------------------------

    async def test_riot_errors_become_friendly_pages(self):
        self.client.GET_getLeaderboard.side_effect = valaw.Exceptions.RiotAPIResponseError(
            403, "Forbidden"
        )
        status, text = await self.get("/", region="ap")
        self.assertEqual(status, 502)
        self.assertIn("production key", text)
        self.assertIn('href="/?region=ap" aria-current="true"', text)

    async def test_unexpected_errors_are_logged(self):
        self.client.GET_getPlatformData.side_effect = RuntimeError("boom")
        with self.assertLogs("valorant-website", level="ERROR") as logs:
            status, text = await self.get("/status")
        self.assertEqual(status, 500)
        self.assertIn("Something went wrong", text)
        self.assertNotIn("boom", text)
        self.assertIn("boom", "\n".join(logs.output))

    async def test_unknown_page(self):
        status, text = await self.get("/nope")
        self.assertEqual(status, 404)
        self.assertIn("Page not found", text)

    async def test_stylesheet_is_served(self):
        resp = await self.http.get("/static/style.css")
        self.assertEqual(resp.status, 200)


class DescribeErrorTests(unittest.TestCase):
    def test_maps_riot_status_codes(self):
        for code in (400, 401, 403, 404, 429, 503):
            error = valaw.Exceptions.RiotAPIResponseError(code, "x")
            self.assertIsNotNone(app.describe_error(error), code)

    def test_unknown_errors_are_bugs(self):
        self.assertIsNone(app.describe_error(RuntimeError("boom")))


if __name__ == "__main__":
    unittest.main()
