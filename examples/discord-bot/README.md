# VALORANT Discord bot (valaw + discord.py)

A complete, ready-to-clone VALORANT Discord bot in Python, built on Riot's **official** API
with [valaw](https://github.com/Jet612/valaw) and [discord.py](https://github.com/Rapptz/discord.py).
It's designed so Riot can approve it for a production key.

| Command | What it does |
| --- | --- |
| `/link` | Link your Riot account by signing in with Riot (RSO) |
| `/unlink` | Remove your linked account |
| `/lastmatch [member]` | Summarize a linked player's most recent match: map, agent, score, K/D/A, ACS |
| `/leaderboard <region>` | Top of the ranked leaderboard for the current act |
| `/status <region>` | Server incidents and maintenance |
| `/about` | What the bot does, privacy, and Riot's legal notice |

What's included:

- **Slash commands** with discord.py's app commands
- **Caching** with per-endpoint TTLs, so the bot stays fast and under rate limits
- **Rate-limit handling**: a concurrency cap plus retries with backoff on `429`
- **RSO account linking**: Riot requires player opt-in before you show their match history.
  After signing in, the player confirms which Discord account to link, and `/unlink` also cancels
  unfinished sign-ins
- **One error handler** that turns Riot status codes into messages users can act on

The full walkthrough is at
**[valaw.madebyjet.dev/examples/discord-bot](https://valaw.madebyjet.dev/examples/discord-bot)**.

## Quick start

```bash
git clone https://github.com/Jet612/valaw.git
cd valaw/examples/discord-bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in DISCORD_TOKEN and RIOT_API_TOKEN
python bot.py
```

To copy just this folder into your own repo:

```bash
npx degit Jet612/valaw/examples/discord-bot my-valorant-bot
```

## API keys

- **Development key** (free, expires every 24 hours): enough to start the bot and develop
  against. Most VALORANT endpoints return `403` until you have a production key.
- **Production key**: needed for `/lastmatch` and `/leaderboard`. See
  [Getting a production key](https://valaw.madebyjet.dev/guides/production-key).
- **RSO client** (`RSO_CLIENT_ID`, `RSO_CLIENT_SECRET`, `RSO_REDIRECT_URI`): issued by Riot
  after your production key is approved. Until then, `/link` is disabled and everything else
  works.

The RSO callback is served by a small web server built into the bot (`WEB_PORT`, default
`8080`). Riot redirects players there after they sign in, so it has to be reachable over HTTPS
at the exact redirect URI you registered.

## Files

| File | Purpose |
| --- | --- |
| `bot.py` | Discord client, slash commands, error handler |
| `riot.py` | Riot API access through valaw: caching, concurrency limit, 429 retries |
| `rso.py` | "Sign in with Riot" flow and linked-account storage (`links.json`) |
| `test_example.py` | Offline tests for `riot.py` and `rso.py` (`python -m unittest test_example`) |

## Before you launch

- Rename `BOT_NAME` in `bot.py` so Riot's legal notice uses your bot's name.
- Put up a landing page with screenshots of each command and the legal notice.
- Read Riot's [VALORANT policies](https://developer.riotgames.com/docs/valorant). For example,
  no MMR estimates, and players who hid their name stay anonymous.

---

This example isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot
Games or anyone officially involved in producing or managing Riot Games properties. Riot Games,
and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
