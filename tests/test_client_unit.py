import json
import unittest
from unittest.mock import AsyncMock

from helpers import FakeClock, FakeResponse, FakeSession

from valaw.client import USER_AGENT, Client, Exceptions, verify_content
from valaw.objects import AccountDto

LOCALES = [
    "ar-AE", "de-DE", "en-GB", "en-US", "es-ES", "es-MX", "fr-FR", "id-ID", "it-IT", "ja-JP",
    "ko-KR", "pl-PL", "pt-BR", "ru-RU", "th-TH", "tr-TR", "vi-VN", "zh-CN", "zh-TW",
]  # fmt: skip


def localized(name):
    """A localizedNames object, as Riot sends it when no locale is requested."""
    return {locale: f"{name} ({locale})" for locale in LOCALES}


def content_payload(with_localized_names):
    agent = {"name": "Jett", "id": "agent-1", "assetName": "Wushu"}
    act = {"name": "ACT I", "id": "act-1", "isActive": True, "type": "act"}
    if with_localized_names:
        agent["localizedNames"] = localized("Jett")
        act["localizedNames"] = localized("ACT I")
    item_lists = [
        "maps", "chromas", "skins", "skinLevels", "equips", "gameModes", "totems", "sprays",
        "sprayLevels", "charms", "charmLevels", "playerCards", "playerTitles", "ceremonies",
    ]  # fmt: skip
    return {
        "version": "release-11.00",
        "characters": [agent],
        "acts": [act],
        **{name: [] for name in item_lists},
    }


def match_player(**extra):
    return {
        "puuid": "player-1",
        "gameName": "Player",
        "tagLine": "NA1",
        "teamId": "Blue",
        "partyId": "party-1",
        "characterId": "agent-1",
        "stats": None,
        "competitiveTier": 0,
        "playerCard": "card",
        "playerTitle": "title",
        **extra,
    }


def match_payload(player, **match_info_extra):
    return {
        "matchInfo": {
            "matchId": "match-1",
            "mapId": "/Game/Maps/Ascent/Ascent",
            "gameLengthMillis": 1_800_000,
            "gameStartMillis": 1_700_000_000_000,
            "provisioningFlowId": "Matchmaking",
            "isCompleted": True,
            "customGameName": "",
            "queueId": "competitive",
            "gameMode": "/Game/GameModes/Bomb/BombGameMode.BombGameMode_C",
            "isRanked": True,
            "seasonId": "act-1",
            **match_info_extra,
        },
        "players": [player],
        "coaches": [],
        "teams": [],
        "roundResults": [],
    }


class VerifyContentTests(unittest.IsolatedAsyncioTestCase):
    async def test_parses_json_content_type_with_charset(self):
        response = FakeResponse(
            content_type="Application/JSON; Charset=UTF-8",
            payload={"ok": True},
        )

        self.assertEqual(await verify_content(response), {"ok": True})

    async def test_parses_json_body_when_content_type_is_missing(self):
        response = FakeResponse(content_type=None, text='{"ok": true}')

        self.assertEqual(await verify_content(response), {"ok": True})

    async def test_wraps_json_decode_errors(self):
        decode_error = json.JSONDecodeError("invalid", "{", 1)
        response = FakeResponse(payload=decode_error)

        with self.assertRaises(Exceptions.FailedToParseJSON) as raised:
            await verify_content(response)

        self.assertIs(raised.exception.__cause__, decode_error)


class ClientRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_raises_api_error_from_json_payload(self):
        client = Client("token", "americas")
        client.session = FakeSession(
            FakeResponse(status=404, payload={"status": {"message": "Data not found"}})
        )

        with self.assertRaises(Exceptions.RiotAPIResponseError) as raised:
            await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertEqual(raised.exception.status_code, 404)
        self.assertEqual(raised.exception.status_message, "Data not found")

    async def test_uses_plain_text_for_non_json_api_error(self):
        client = Client("token", "americas")
        client.session = FakeSession(
            FakeResponse(
                status=502,
                content_type="text/plain",
                text="upstream unavailable",
            )
        )

        with self.assertRaises(Exceptions.RiotAPIResponseError) as raised:
            await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(raised.exception.status_message, "upstream unavailable")

    async def test_sends_api_key_and_identifies_valaw(self):
        client = Client("RGAPI-test", "americas")
        client.session = FakeSession(FakeResponse(payload={}))

        await client._request("test.method", "https://na.api.riotgames.com/test")

        _, headers = client.session.requests[0]
        self.assertEqual(headers, {"X-Riot-Token": "RGAPI-test", "User-Agent": USER_AGENT})

    async def test_decodes_typed_response_with_current_dataclass_wizard(self):
        client = Client("token", "americas")
        client._request = AsyncMock(
            return_value={"puuid": "player-id", "gameName": "Player", "tagLine": "NA1"}
        )

        account = await client.GET_getByRiotId("Player Name", "NA#1")

        self.assertEqual(
            account,
            AccountDto(puuid="player-id", gameName="Player", tagLine="NA1"),
        )
        method, request_url = client._request.await_args.args[:2]
        self.assertEqual(method, "account-v1.getByRiotId")
        self.assertTrue(request_url.endswith("/by-riot-id/Player%20Name/NA%231"))

    async def test_raw_data_returns_the_json_unchanged(self):
        client = Client("token", "americas", raw_data=True)
        payload = {"puuid": "player-id", "gameName": "Player", "tagLine": "NA1"}
        client._request = AsyncMock(return_value=payload)

        self.assertIs(await client.GET_getByPuuid("player-id"), payload)


class RateLimitRetryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = FakeClock().install(self)

    async def test_retries_429_after_retry_after(self):
        client = Client("token", "americas")
        client.session = FakeSession(
            FakeResponse(
                status=429,
                payload={"status": {"message": "Rate limit exceeded"}},
                headers={"Retry-After": "3", "X-Rate-Limit-Type": "method"},
            ),
            FakeResponse(payload={"ok": True}),
        )

        result = await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(client.session.requests), 2)
        self.assertAlmostEqual(sum(self.clock.sleeps), 3.0)

    async def test_backs_off_when_retry_after_is_missing(self):
        client = Client("token", "americas", max_retries=2)
        client.session = FakeSession(
            FakeResponse(status=429, payload={}),
            FakeResponse(status=429, payload={}),
            FakeResponse(status=429, payload={"status": {"message": "Rate limit exceeded"}}),
        )

        with self.assertRaises(Exceptions.RiotAPIResponseError) as raised:
            await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertEqual(raised.exception.status_code, 429)
        self.assertIsNone(raised.exception.retry_after)
        self.assertEqual(self.clock.sleeps, [1.0, 2.0])
        self.assertEqual(len(client.session.requests), 3)

    async def test_gives_up_after_max_retries_and_exposes_headers(self):
        client = Client("token", "americas", max_retries=1)
        limited = {"Retry-After": "5", "X-Rate-Limit-Type": "application"}
        client.session = FakeSession(
            FakeResponse(status=429, payload={}, headers=limited),
            FakeResponse(status=429, payload={}, headers=limited),
        )

        with self.assertRaises(Exceptions.RiotAPIResponseError) as raised:
            await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertEqual(raised.exception.retry_after, 5.0)
        self.assertEqual(raised.exception.headers["X-Rate-Limit-Type"], "application")

    async def test_final_429_still_pauses_requests_sharing_the_limit(self):
        client = Client("token", "americas", max_retries=0)
        client.session = FakeSession(
            FakeResponse(
                status=429,
                payload={},
                headers={"Retry-After": "4", "X-Rate-Limit-Type": "application"},
            ),
        )

        with self.assertRaises(Exceptions.RiotAPIResponseError):
            await client._request("test.method", "https://na.api.riotgames.com/test")

        # This request gave up, but the next one on the same key waits out Retry-After.
        await client.rate_limiter.acquire("na", "other.method")
        self.assertEqual(self.clock.sleeps, [4.0])

    async def test_429_raises_immediately_when_rate_limiting_is_off(self):
        client = Client("token", "americas", rate_limit=False)
        client.session = FakeSession(
            FakeResponse(status=429, payload={}, headers={"Retry-After": "1"}),
        )

        with self.assertRaises(Exceptions.RiotAPIResponseError):
            await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertIsNone(client.rate_limiter)
        self.assertEqual(self.clock.sleeps, [])

    async def test_learns_limits_from_response_headers(self):
        client = Client("token", "americas")
        headers = {"X-Method-Rate-Limit": "1:10", "X-Method-Rate-Limit-Count": "1:10"}
        client.session = FakeSession(
            FakeResponse(payload={}, headers=headers),
            FakeResponse(payload={}, headers=headers),
        )
        url = "https://na.api.riotgames.com/test"

        await client._request("test.method", url)
        await client._request("test.method", url)

        # The second request had to wait for the 10 second window to pass.
        self.assertEqual(len(self.clock.sleeps), 1)
        self.assertGreaterEqual(self.clock.sleeps[0], 10)

    async def test_logs_429_retries(self):
        client = Client("token", "americas")
        client.session = FakeSession(
            FakeResponse(status=429, payload={}, headers={"Retry-After": "1"}),
            FakeResponse(payload={}),
        )

        with self.assertLogs("valaw", level="INFO") as logs:
            await client._request("test.method", "https://na.api.riotgames.com/test")

        self.assertIn("429 from test.method on na", logs.output[0])

    def test_rejects_negative_max_retries(self):
        with self.assertRaises(ValueError):
            Client("token", "americas", max_retries=-1)


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = Client("token", "americas")
        self.client._request = AsyncMock()

    def requested_url(self):
        return self.client._request.await_args.args[1]

    async def test_content_without_locale_parses_localized_names(self):
        self.client._request.return_value = content_payload(with_localized_names=True)

        content = await self.client.GET_getContent("na")

        self.assertEqual(content.characters[0].localizedNames.en_US, "Jett (en-US)")
        self.assertEqual(content.acts[0].localizedNames.pt_BR, "ACT I (pt-BR)")
        self.assertTrue(self.requested_url().endswith("/val/content/v1/contents"))

    async def test_content_with_locale_sends_properly_cased_locale(self):
        self.client._request.return_value = content_payload(with_localized_names=False)

        content = await self.client.GET_getContent("na", "en-us")

        self.assertIsNone(content.characters[0].localizedNames)
        self.assertTrue(self.requested_url().endswith("/val/content/v1/contents?locale=en-US"))

    async def test_invalid_locale_is_rejected(self):
        with self.assertRaises(Exceptions.InvalidLocale):
            await self.client.GET_getContent("na", "xx-xx")

    async def test_newer_queues_are_accepted(self):
        self.client._request.return_value = {"currentTime": 0, "matchIds": []}

        await self.client.GET_getRecent("Swiftplay", "na")
        self.assertTrue(self.requested_url().endswith("/recent-matches/by-queue/swiftplay"))

        await self.client.GET_getConsoleRecent("console_skirmish2v2", "na")
        self.assertTrue(self.requested_url().endswith("/by-queue/console_skirmish2v2"))

    async def test_invalid_queue_is_rejected(self):
        with self.assertRaises(Exceptions.InvalidQueue):
            await self.client.GET_getRecent("console_unrated", "na")

    async def test_match_includes_newer_fields(self):
        self.client._request.return_value = match_payload(
            match_player(isObserver=False, accountLevel=120),
            gameVersion="release-11.00",
            region="na",
            premierMatchInfo={},
        )

        match = await self.client.GET_getMatch("match-1", "na")

        self.assertEqual(match.matchInfo.gameVersion, "release-11.00")
        self.assertEqual(match.matchInfo.region, "na")
        self.assertEqual(match.players[0].accountLevel, 120)

    async def test_console_match_without_pc_only_fields(self):
        self.client._request.return_value = match_payload(match_player())

        match = await self.client.GET_getConsoleMatch("match-1", "na")

        self.assertIsNone(match.players[0].isObserver)
        self.assertIsNone(match.matchInfo.gameVersion)

    async def test_console_leaderboard_without_pc_only_fields(self):
        self.client._request.return_value = {
            "actId": "act-1",
            "players": [{"leaderboardRank": 1, "rankedRating": 900, "numberOfWins": 80}],
            "totalPlayers": 1,
            "shard": "na",
            "tierDetails": [],
        }

        leaderboard = await self.client.GET_getConsoleLeaderboard("act-1", "na", "PlayStation")

        self.assertEqual(leaderboard.players[0].gameName, "Private")
        self.assertIsNone(leaderboard.players[0].competitiveTier)
        self.assertIn("platformType=playstation", self.requested_url())

    async def test_status_reads_archive_at_and_translations(self):
        self.client._request.return_value = {
            "id": "NA",
            "name": "North America",
            "locales": ["en_US"],
            "maintenances": [],
            "incidents": [
                {
                    # Like real incidents, this has no maintenance_status key at all.
                    "id": 1,
                    "incident_severity": "warning",
                    "titles": [{"locale": "en_US", "content": "Login issues"}],
                    "updates": [
                        {
                            "id": 2,
                            "author": "Riot",
                            "publish": True,
                            "publish_locations": ["riotclient"],
                            "translations": [{"locale": "en_US", "content": "Investigating"}],
                            "created_at": "2026-01-01T00:00:00Z",
                            "updated_at": "2026-01-01T00:00:00Z",
                        }
                    ],
                    "created_at": "2026-01-01T00:00:00Z",
                    "archive_at": "2026-01-02T00:00:00Z",
                    "updated_at": None,
                    "platforms": ["windows"],
                }
            ],
        }

        status = await self.client.GET_getPlatformData("na")

        incident = status.incidents[0]
        self.assertIsNone(incident.maintenance_status)
        self.assertIsNone(incident.updated_at)  # null stays None, not the string "None"
        self.assertEqual(incident.archive_at, "2026-01-02T00:00:00Z")
        self.assertEqual(incident.archived_at, incident.archive_at)  # deprecated alias
        self.assertEqual(incident.updates[0].translations[0].content, "Investigating")

    async def test_access_token_gets_bearer_prefix_once(self):
        self.client._request.return_value = {"puuid": "player-id"}

        for token in ("abc123", "Bearer abc123"):
            await self.client.GET_getByAccessToken(token)
            headers = self.client._request.await_args.args[2]
            self.assertEqual(headers["Authorization"], "Bearer abc123")

    async def test_riot_id_can_be_one_string(self):
        self.client._request.return_value = {"puuid": "player-id"}

        await self.client.GET_getByRiotId("Player Name#NA 1")

        self.assertTrue(self.requested_url().endswith("/by-riot-id/Player%20Name/NA%201"))

    async def test_riot_id_without_tag_is_rejected(self):
        with self.assertRaises(ValueError):
            await self.client.GET_getByRiotId("PlayerName")


def leaderboard_page(start, count, total):
    players = [
        {"leaderboardRank": rank, "rankedRating": 0, "numberOfWins": 0}
        for rank in range(start + 1, start + count + 1)
    ]
    return {"actId": "act-1", "players": players, "totalPlayers": total, "shard": "na"}


class IterLeaderboardTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self, client, **kwargs):
        return [player async for player in client.iter_leaderboard("act-1", "na", **kwargs)]

    async def test_fetches_every_page(self):
        client = Client("token", "americas")
        client._request = AsyncMock(
            side_effect=[leaderboard_page(0, 200, 450), leaderboard_page(200, 200, 450),
                         leaderboard_page(400, 50, 450)]
        )  # fmt: skip

        players = await self.collect(client)

        self.assertEqual([p.leaderboardRank for p in players], list(range(1, 451)))
        urls = [call.args[1] for call in client._request.await_args_list]
        self.assertIn("startIndex=200", urls[1])
        self.assertIn("startIndex=400", urls[2])

    async def test_limit_requests_only_what_it_needs(self):
        client = Client("token", "americas")
        client._request = AsyncMock(
            side_effect=[leaderboard_page(0, 200, 5000), leaderboard_page(200, 50, 5000)]
        )

        players = await self.collect(client, limit=250)

        self.assertEqual(len(players), 250)
        self.assertIn("size=50", client._request.await_args.args[1])

    async def test_console_leaderboard_and_raw_data(self):
        client = Client("token", "americas", raw_data=True)
        client._request = AsyncMock(return_value=leaderboard_page(0, 3, 3))

        players = await self.collect(client, platformType="xbox")

        self.assertEqual(players[0]["leaderboardRank"], 1)
        method, url = client._request.await_args.args[:2]
        self.assertEqual(method, "val-console-ranked-v1.getLeaderboard")
        self.assertIn("platformType=xbox", url)

    async def test_stops_on_an_empty_page(self):
        client = Client("token", "americas")
        client._request = AsyncMock(return_value=leaderboard_page(0, 0, 999))

        self.assertEqual(await self.collect(client), [])


if __name__ == "__main__":
    unittest.main()
