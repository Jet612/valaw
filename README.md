![Valaw Banner](https://raw.githubusercontent.com/Jet612/valaw/main/assets/banner.png)

[![PyPI Version](https://img.shields.io/pypi/v/valaw?style=for-the-badge)](https://pypi.org/project/valaw/)
[![Tests](https://img.shields.io/github/actions/workflow/status/Jet612/valaw/test.yml?branch=main&label=tests&style=for-the-badge)](https://github.com/Jet612/valaw/actions/workflows/test.yml)
[![PyPI Downloads](https://img.shields.io/pypi/dm/valaw?style=for-the-badge)](https://pypi.org/project/valaw/)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/valaw?style=for-the-badge)](https://pypi.org/project/valaw/)
[![GitHub Issues](https://img.shields.io/github/issues/jet612/valaw?style=for-the-badge)](https://github.com/Jet612/valaw/issues)

# valaw: async Python wrapper for Riot's official VALORANT API

**valaw is an async, typed Python wrapper for Riot Games' official [VALORANT API](https://developer.riotgames.com/docs/valorant).** Use it to build VALORANT Discord bots, stats and leaderboard sites, and match-history tools in Python, with typed responses and every official endpoint.

## Features

- **Async-first**: built on `aiohttp`, so it fits naturally in `discord.py` bots, FastAPI, and other async apps
- **Rate limiting built in**: reads Riot's rate limit headers, waits before you go over, and retries `429`s using `Retry-After`
- **Typed responses**: typed dataclasses with IDE autocomplete instead of raw JSON (raw dicts are still available)
- **Helpers for the boring parts**: per-player match stats (K/D/A, ACS, ADR, headshot %, first kills), map and agent names from IDs, rank names, the current act, and leaderboard paging
- **Full official coverage**: account, match history, ranked leaderboards, content, platform status, console (PlayStation and Xbox), and Riot Sign On (RSO) helpers
- **Python 3.10 to 3.14**, tested in CI on every version

## Installation

```bash
pip install valaw
```

Or with [uv](https://github.com/astral-sh/uv):

```bash
uv add valaw
```

## Quick start

```python
import asyncio
import valaw

async def main():
    async with valaw.Client("YOUR_RIOT_API_KEY", "americas") as client:
        account = await client.GET_getByRiotId("PlayerName#NA1")
        print(f"{account.gameName}#{account.tagLine}: {account.puuid}")

        content = await client.GET_getContent("na", "en-US")
        print(f"{len(content.characters)} agents, {len(content.maps)} maps")

asyncio.run(main())
```

With a production key, valaw also works out per-player match stats for you:

```python
match = await client.GET_getMatch(match_id, "na")
stats = match.player_summary(account.puuid)
agent = content.get_agent(stats.agent_id).name

print(f"{agent}: {stats.kills}/{stats.deaths}/{stats.assists}, {stats.acs:.0f} ACS, {stats.headshot_percentage:.0f}% HS")
```

## Building a VALORANT Discord bot?

[`examples/discord-bot`](https://github.com/Jet612/valaw/tree/main/examples/discord-bot) is a complete bot you can clone. It has slash commands for match summaries, leaderboards, and server status, plus caching and RSO account linking so Riot can approve it. The step-by-step tutorial is at **[Build a VALORANT Discord bot](https://valaw.madebyjet.dev/examples/discord-bot)**.

## Official API or HenrikDev?

valaw wraps **Riot's official API**. Some VALORANT projects use the unofficial [HenrikDev API](https://github.com/Henrik-3/unofficial-valorant-api) instead. The short version:

| | Official API (valaw) | HenrikDev |
| --- | --- | --- |
| Run by | Riot Games | A community developer |
| Access | Riot production key | Free HenrikDev key |
| Current rank / MMR by Riot ID | No | Yes |
| Detailed match data (rounds, kills, economy) | Yes, with player opt-in through RSO | Yes |
| Best for | Public bots and sites built to last | Hobby projects and prototypes |

The full comparison, including how valaw stacks up against pulsefire, RiotWatcher, and raw `aiohttp`, is in **[Choosing a VALORANT API](https://valaw.madebyjet.dev/guides/choosing-an-api)**.

## Getting an API key

You'll need a Riot API key from the [Riot Developer Portal](https://developer.riotgames.com/). Development keys expire every 24 hours and return `403` for most VALORANT endpoints. Real projects need a production key. **[Getting a VALORANT production key](https://valaw.madebyjet.dev/guides/production-key)** covers what Riot asks for, the RSO opt-in requirement, and common reasons applications get rejected.

## Documentation

Full documentation, with every endpoint, guides, and examples, is at **[valaw.madebyjet.dev](https://valaw.madebyjet.dev/)**.

## Help & support

- Join the [Discord server](https://discord.gg/mVXpvunBbF) for help and support
- Open an [issue on GitHub](https://github.com/Jet612/valaw/issues) if you find a bug
- See the [changelog](https://github.com/Jet612/valaw/blob/main/CHANGELOG.md) for what's new

## Quick links

- [Documentation](https://valaw.madebyjet.dev/)
- [PyPI](https://pypi.org/project/valaw/)
- [GitHub](https://github.com/Jet612/valaw)
- [Discord](https://discord.gg/mVXpvunBbF)

---

Maintained by [Jet612](https://github.com/Jet612). Contributors can be found [here](https://github.com/Jet612/valaw/graphs/contributors).

valaw isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
