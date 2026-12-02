"""Tests for the helpers valaw adds to Riot's objects (lookups, summaries, rank names)."""

import copy
import unittest

from dataclass_wizard import fromdict

from valaw import tier_name
from valaw.objects import ContentDto, LeaderboardDto, MatchDto


def kill(killer, victim, at_millis):
    return {
        "timeSinceGameStartMillis": at_millis,
        "timeSinceRoundStartMillis": at_millis,
        "killer": killer,
        "victim": victim,
        "victimLocation": {"x": 0, "y": 0},
        "assistants": [],
        "playerLocations": [],
        "finishingDamage": {
            "damageType": "Weapon",
            "damageItem": "vandal",
            "isSecondaryFireMode": False,
        },
    }


def hit(receiver, damage, head=0, body=0, legs=0):
    return {
        "receiver": receiver,
        "damage": damage,
        "headshots": head,
        "bodyshots": body,
        "legshots": legs,
    }


def round_stats(puuid, kills=(), damage=()):
    return {
        "puuid": puuid,
        "kills": list(kills),
        "damage": list(damage),
        "score": 0,
        "economy": {"loadoutValue": 0, "weapon": "", "armor": "", "remaining": 0, "spent": 0},
        "ability": {
            "grenadeEffects": "",
            "ability1Effects": "",
            "ability2Effects": "",
            "ultimateEffects": "",
        },
    }


def round_result(number, *player_stats):
    return {
        "roundNum": number,
        "roundResult": "Eliminated",
        "roundCeremony": "CeremonyDefault",
        "winningTeam": "Blue",
        "bombPlanter": None,
        "bombDefuser": None,
        "plantRoundTime": None,
        "plantPlayerLocations": None,
        "plantLocation": None,
        "plantSite": None,
        "defuseRoundTime": None,
        "defusePlayerLocations": None,
        "defuseLocation": None,
        "playerStats": list(player_stats),
        "roundResultCode": "Elimination",
    }


def player(puuid, team, kills, deaths, score, tier=12):
    return {
        "puuid": puuid,
        "gameName": puuid.title(),
        "tagLine": "NA1",
        "teamId": team,
        "partyId": "party",
        "characterId": "add6443a-41bd-e414-f6ad-e58d267f4e95",
        "stats": {
            "score": score,
            "roundsPlayed": 2,
            "kills": kills,
            "deaths": deaths,
            "assists": 1,
            "playtimeMillis": 0,
            "abilityCasts": None,
        },
        "competitiveTier": tier,
        "playerCard": "card",
        "playerTitle": "title",
    }


def team(team_id, won, rounds_won):
    return {
        "teamId": team_id,
        "won": won,
        "roundsPlayed": 2,
        "roundsWon": rounds_won,
        "numPoints": rounds_won,
    }


# "me" gets the first kill in round 1 and dies first in round 2.
MATCH = fromdict(
    MatchDto,
    {
        "matchInfo": {
            "matchId": "match-1",
            "mapId": "/Game/Maps/Ascent/Ascent",
            "gameLengthMillis": 0,
            "gameStartMillis": 0,
            "provisioningFlowId": "Matchmaking",
            "isCompleted": True,
            "customGameName": "",
            "queueId": "competitive",
            "gameMode": "",
            "isRanked": True,
            "seasonId": "act-1",
        },
        "players": [player("me", "Blue", 2, 1, 600, tier=24), player("enemy", "Red", 1, 2, 300)],
        "coaches": [],
        "teams": [team("Blue", True, 2), team("Red", False, 0)],
        "roundResults": [
            round_result(
                0,
                round_stats("me", [kill("me", "enemy", 5000)], [hit("enemy", 150, head=1, body=1)]),
                round_stats("enemy"),
            ),
            round_result(
                1,
                round_stats(
                    "me", [kill("me", "enemy", 20000)], [hit("enemy", 100, body=1, legs=1)]
                ),
                round_stats("enemy", [kill("enemy", "me", 3000)]),
            ),
        ],
    },
)


class MatchHelperTests(unittest.TestCase):
    def test_get_player_and_team(self):
        self.assertEqual(MATCH.get_player("me").gameName, "Me")
        self.assertIsNone(MATCH.get_player("someone-else"))
        self.assertTrue(MATCH.get_team("Blue").won)
        self.assertIsNone(MATCH.get_team("Green"))

    def test_player_summary(self):
        summary = MATCH.player_summary("me")

        self.assertTrue(summary.won)
        self.assertEqual((summary.rounds_won, summary.rounds_lost), (2, 0))
        self.assertEqual((summary.kills, summary.deaths, summary.assists), (2, 1, 1))
        self.assertEqual(summary.acs, 300)  # 600 score over 2 rounds
        self.assertEqual(summary.kd, 2.0)
        self.assertEqual(summary.adr, 125)  # 250 damage over 2 rounds
        self.assertEqual(summary.headshot_percentage, 25)  # 1 of 4 hits
        self.assertEqual((summary.first_kills, summary.first_deaths), (1, 1))

    def test_summary_for_missing_player(self):
        self.assertIsNone(MATCH.player_summary("someone-else"))

    def test_summary_without_stats_is_none_not_zeros(self):
        match = copy.deepcopy(MATCH)
        match.get_player("me").stats = None
        self.assertIsNone(match.player_summary("me"))

    def test_kd_with_no_deaths_is_kills(self):
        summary = MATCH.player_summary("me")
        summary.deaths = 0
        self.assertEqual(summary.kd, 2.0)


def content():
    agent = {"name": "Jett", "id": "ADD6443A-41BD-E414-F6AD-E58D267F4E95", "assetName": "Wushu"}
    ascent = {
        "name": "Ascent",
        "id": "7EAECC1B-4337-BBF6-6AB9-04B8F06B3319",
        "assetName": "Ascent",
        "assetPath": "/Game/Maps/Ascent/Ascent",
    }
    card = {"name": "Jett Card", "id": "CARD-1", "assetName": "Card"}
    acts = [
        {"name": "EPISODE 9", "id": "ep-9", "isActive": True, "type": "episode"},
        {"name": "ACT I", "id": "act-old", "isActive": False, "type": "act"},
        {"name": "ACT II", "id": "act-now", "isActive": True, "type": "act", "parentId": "ep-9"},
    ]
    empty = [
        "chromas", "skins", "skinLevels", "equips", "gameModes", "totems", "sprays",
        "sprayLevels", "charms", "charmLevels", "playerTitles", "ceremonies",
    ]  # fmt: skip
    return fromdict(
        ContentDto,
        {
            "version": "1",
            "characters": [agent],
            "maps": [ascent],
            "playerCards": [card],
            "acts": acts,
            **{name: [] for name in empty},
        },
    )


class ContentLookupTests(unittest.TestCase):
    def setUp(self):
        self.content = content()

    def test_agent_lookup_ignores_case(self):
        # Match data uses lower-case IDs; content uses upper case.
        agent = self.content.get_agent(MATCH.players[0].characterId)
        self.assertEqual(agent.name, "Jett")
        self.assertIsNone(self.content.get_agent("not-an-agent"))

    def test_map_lookup_by_match_map_id_or_content_id(self):
        self.assertEqual(self.content.get_map(MATCH.matchInfo.mapId).name, "Ascent")
        self.assertEqual(
            self.content.get_map("7eaecc1b-4337-bbf6-6ab9-04b8f06b3319").name, "Ascent"
        )

    def test_active_act_skips_episodes(self):
        self.assertEqual(self.content.active_act.id, "act-now")

    def test_no_active_act(self):
        for act in self.content.acts:
            act.isActive = False
        self.assertIsNone(self.content.active_act)

    def test_get_act_and_get_item(self):
        self.assertEqual(self.content.get_act("ACT-NOW").name, "ACT II")
        self.assertEqual(self.content.get_item("card-1").name, "Jett Card")
        self.assertEqual(self.content.get_item("act-old").name, "ACT I")
        self.assertIsNone(self.content.get_item("nothing"))


class TierNameTests(unittest.TestCase):
    def test_known_and_unknown_tiers(self):
        self.assertEqual(tier_name(0), "Unranked")
        self.assertEqual(tier_name(13), "Gold 2")
        self.assertEqual(tier_name(27), "Radiant")
        self.assertEqual(tier_name(1), "Unknown")
        self.assertEqual(tier_name(None), "Unknown")

    def test_player_properties(self):
        self.assertEqual(MATCH.get_player("me").tier_name, "Immortal 1")

        leaderboard = fromdict(
            LeaderboardDto,
            {
                "actId": "act-now",
                "players": [
                    {"leaderboardRank": 1, "rankedRating": 900, "numberOfWins": 80,
                     "competitiveTier": 27},
                ],
                "totalPlayers": 1,
                "shard": "na",
            },
        )  # fmt: skip
        self.assertEqual(leaderboard.players[0].tier_name, "Radiant")


if __name__ == "__main__":
    unittest.main()
