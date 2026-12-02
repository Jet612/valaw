import asyncio
import os
import sys

from dotenv import load_dotenv

import valaw

load_dotenv()

RIOT_API_TOKEN = os.getenv("RIOT_API_TOKEN")
failures = []


def fail(msg):
    print(f"FAIL: {msg}")
    failures.append(msg)


async def main():
    if RIOT_API_TOKEN is None:
        raise ValueError("RIOT_API_TOKEN environment variable is not set.")
    client = valaw.Client(RIOT_API_TOKEN, "americas")

    try:
        # Get recent matches
        try:
            recent_matches = await client.GET_getRecent("competitive", "na")
        except Exception as e:
            fail(f"GET_getRecent: {e}")
            return

        match_ids = getattr(recent_matches, "matchIds", None)
        if not match_ids:
            fail("GET_getRecent: no match IDs returned")
            return

        # Get the first match
        try:
            match = await client.GET_getMatch(match_ids[0], "na")
        except Exception as e:
            fail(f"GET_getMatch: {e}")
            return

        players = getattr(match, "players", None)
        if not players:
            fail("GET_getMatch: no players in match")
            return
        player_puuid = getattr(players[0], "puuid", None)
        if not player_puuid:
            fail("GET_getMatch: player puuid not found")
            return

        # Run independent calls concurrently
        async def safe_get_by_puuid():
            try:
                return await client.GET_getByPuuid(player_puuid, "americas")
            except Exception as e:
                fail(f"GET_getByPuuid: {e}")
                return None

        async def safe_get_matchlist():
            try:
                await client.GET_getMatchlist(player_puuid, "na")
            except Exception as e:
                fail(f"GET_getMatchlist: {e}")

        async def safe_get_content():
            try:
                return await client.GET_getContent("na", "en-us")
            except Exception as e:
                fail(f"GET_getContent: {e}")
                return None

        async def safe_get_content_all_locales():
            # Without a locale, every item has names in every language (localizedNames).
            try:
                all_content = await client.GET_getContent("na")
                if not all_content.characters[0].localizedNames:
                    fail("GET_getContent (all locales): localizedNames missing")
            except Exception as e:
                fail(f"GET_getContent (all locales): {e}")

        async def safe_get_platform_data():
            try:
                await client.GET_getPlatformData("na")
            except Exception as e:
                fail(f"GET_getPlatformData: {e}")

        account_by_puuid, _, content, _, _ = await asyncio.gather(
            safe_get_by_puuid(),
            safe_get_matchlist(),
            safe_get_content(),
            safe_get_content_all_locales(),
            safe_get_platform_data(),
        )

        # Resolve active act from content (used by both PC and console leaderboards)
        active_act = None
        if content is not None:
            active_act = content.active_act
            if active_act is None:
                fail("ContentDto.active_act: no active act")

            # The match's map and agents should all be in the content.
            if content.get_map(match.matchInfo.mapId) is None:
                fail(f"ContentDto.get_map: {match.matchInfo.mapId} not found")
            for player in players:
                if content.get_agent(player.characterId) is None:
                    fail(f"ContentDto.get_agent: {player.characterId} not found")

        # player_summary is None for players whose stats Riot left out, so skip those.
        # Check the rest together: one player can legitimately do no damage (for example in
        # a match that ended early), but if there were kills, someone dealt damage.
        summaries = [s for p in players if (s := match.player_summary(p.puuid)) is not None]
        if not summaries:
            fail("MatchDto.player_summary: no player in the match had stats")
        elif any(s.rounds_played == 0 for s in summaries):
            fail(f"MatchDto.player_summary: summary with no rounds in {summaries}")
        elif sum(s.kills for s in summaries) and not sum(s.shots_hit for s in summaries):
            fail("MatchDto.player_summary: kills but no damage recorded")

        # Run calls that depend on phase 3 results concurrently
        followup_tasks = []

        if account_by_puuid is not None:

            async def safe_get_by_riot_id():
                try:
                    game_name = getattr(account_by_puuid, "gameName", None) or ""
                    tag_line = getattr(account_by_puuid, "tagLine", None) or ""
                    # One "Name#TAG" string, the way users type it.
                    await client.GET_getByRiotId(f"{game_name}#{tag_line}", cluster="americas")
                except Exception as e:
                    fail(f"GET_getByRiotId: {e}")

            async def safe_get_active_shard():
                try:
                    puuid = getattr(account_by_puuid, "puuid", None)
                    if puuid is None:
                        fail("GET_getActiveShard: account puuid not found")
                        return
                    await client.GET_getActiveShard(puuid, "americas")
                except Exception as e:
                    fail(f"GET_getActiveShard: {e}")

            followup_tasks.extend([safe_get_by_riot_id(), safe_get_active_shard()])

        if active_act and hasattr(active_act, "id"):
            act_id = active_act.id

            async def safe_get_leaderboard():
                try:
                    await client.GET_getLeaderboard(act_id, "na")
                except Exception as e:
                    fail(f"GET_getLeaderboard: {e}")

            async def safe_iter_leaderboard():
                # 250 players takes two pages, so this checks the paging.
                try:
                    ranks = [
                        p.leaderboardRank
                        async for p in client.iter_leaderboard(act_id, "na", limit=250)
                    ]
                    if ranks != list(range(1, 251)):
                        fail(f"iter_leaderboard: unexpected ranks {ranks[:3]}...{ranks[-3:]}")
                except Exception as e:
                    fail(f"iter_leaderboard: {e}")

            followup_tasks.extend([safe_get_leaderboard(), safe_iter_leaderboard()])
        else:
            fail("GET_getLeaderboard: no active act found")

        async def run_console_chain():
            try:
                console_recent = await client.GET_getConsoleRecent("console_competitive", "na")
            except Exception as e:
                fail(f"GET_getConsoleRecent: {e}")
                return

            console_match_ids = getattr(console_recent, "matchIds", None)
            if not console_match_ids:
                fail("GET_getConsoleRecent: no match IDs returned")
                return

            try:
                console_match = await client.GET_getConsoleMatch(console_match_ids[0], "na")
            except Exception as e:
                fail(f"GET_getConsoleMatch: {e}")
                return

            console_players = getattr(console_match, "players", None)
            if not console_players:
                fail("GET_getConsoleMatch: no players in match")
                return
            console_player_puuid = getattr(console_players[0], "puuid", None)
            if not console_player_puuid:
                fail("GET_getConsoleMatch: player puuid not found")
                return

            console_followup = []

            async def safe_get_console_matchlist():
                try:
                    await client.GET_getConsoleMatchlist(console_player_puuid, "na", "playstation")
                except Exception as e:
                    fail(f"GET_getConsoleMatchlist: {e}")

            console_followup.append(safe_get_console_matchlist())

            if active_act and hasattr(active_act, "id"):
                console_act_id = active_act.id

                async def safe_get_console_leaderboard():
                    try:
                        await client.GET_getConsoleLeaderboard(console_act_id, "na", "playstation")
                    except Exception as e:
                        fail(f"GET_getConsoleLeaderboard: {e}")

                console_followup.append(safe_get_console_leaderboard())

            await asyncio.gather(*console_followup)

        followup_tasks.append(run_console_chain())

        if followup_tasks:
            await asyncio.gather(*followup_tasks)

    finally:
        await client.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print(f"Fatal error: {e}")
        sys.exit(1)

    if failures:
        print(f"\n{len(failures)} test(s) failed:")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)

    print("All tests passed.")
