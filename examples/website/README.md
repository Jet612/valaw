# VALORANT stats website (valaw + aiohttp)

A small, ready-to-clone VALORANT website in Python, built on Riot's **official** API with
[valaw](https://github.com/Jet612/valaw) and [aiohttp](https://docs.aiohttp.org/). It's one
Python file and one stylesheet, with no JavaScript, build step or database.

| Page | What it shows | Endpoints used |
| --- | --- | --- |
| `/` | Top 50 of the ranked leaderboard for the current act | `val-content-v1`, `val-ranked-v1` |
| `/status` | Server incidents and maintenance | `val-status-v1` |

Both pages take `?region=na|eu|ap|kr|br|latam` and have a region picker at the top.

What's included:

- **Caching** with a short expiry per endpoint, so a busy page costs one Riot request every
  few minutes instead of one per visitor
- **Rate-limit handling** for free: valaw waits to stay under your limits and retries `429`s
- **Friendly error pages** that turn Riot status codes into messages visitors can act on
- **Riot's legal notice** in the footer of every page
- **Light and dark themes** that follow the visitor's system setting

## Quick start

```bash
git clone https://github.com/Jet612/valaw.git
cd valaw/examples/website
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in RIOT_API_TOKEN
python app.py          # then open http://localhost:8080
```

To copy just this folder into your own repo:

```bash
npx degit Jet612/valaw/examples/website my-valorant-site
```

## API keys

- **Development key** (free, expires every 24 hours): enough to start the site and work on it.
  The leaderboard returns `403` until you have a production key, and the site shows a page
  explaining that.
- **Production key**: needed for the leaderboard. See
  [Getting a production key](https://valaw.madebyjet.dev/guides/production-key).

## Files

| File | Purpose |
| --- | --- |
| `app.py` | The web app: Riot API access with caching, the two pages, and error pages |
| `static/style.css` | The site's styles |
| `test_example.py` | Offline tests (`python -m unittest test_example`) |

## Adding a page

Each page is an aiohttp handler that fetches data through `RiotService` and passes HTML to
`render()`, which adds the header, region picker and legal footer:

```python
async def agents_page(request: web.Request) -> web.Response:
    region = region_of(request)
    content = await request.app[RIOT].client.GET_getContent(region, "en-US")
    names = "".join(f"<li>{html.escape(agent.name)}</li>" for agent in content.characters)
    return render("Agents", f"<h1>Agents</h1><ul>{names}</ul>", path="/agents", region=region)
```

Register it in `create_app()` with `app.router.add_get("/agents", agents_page)`, and add it to
`PAGES` to put it in the header. Escape anything that comes from Riot with `html.escape`.

## Showing player match history

Riot requires VALORANT products to get each player's opt-in through Riot Sign On (RSO) before
showing their match history, so a site where anyone can look up any Riot ID won't get a
production key. The [Discord bot example](../discord-bot) has a complete RSO sign-in flow
(`rso.py`) you can reuse for a website.

## Before you launch

- Rename `SITE_NAME` in `app.py` so Riot's legal notice uses your site's name.
- Run it behind HTTPS (for example a reverse proxy like Caddy or nginx) and set `HOST=0.0.0.0`
  if the proxy is on another machine.
- Read Riot's [VALORANT policies](https://developer.riotgames.com/docs/valorant). For example,
  no MMR estimates, and players who hid their name stay anonymous.

---

This example isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot
Games or anyone officially involved in producing or managing Riot Games properties. Riot Games,
and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
