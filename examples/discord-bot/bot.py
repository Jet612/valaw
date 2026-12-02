"""A VALORANT Discord bot built with valaw and discord.py.

Slash commands:
    /link                 Link your Riot account by signing in with Riot (RSO)
    /unlink               Unlink your Riot account and delete the stored link
    /lastmatch [member]   Summarize a linked player's most recent match
    /leaderboard region   Show the top of the ranked leaderboard for the current act
    /status region        Show VALORANT server incidents and maintenance
    /about                What the bot does, privacy, and Riot's legal notice

Run it:
    pip install -r requirements.txt
    cp .env.example .env   # then fill in your tokens
    python bot.py
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv
from riot import RiotService, UserFacingError, describe_error
from rso import LinkStore, RSOServer

log = logging.getLogger("valorant-bot")

BOT_NAME = "VALORANT Bot"
LEGAL_NOTICE = (
    f"{BOT_NAME} isn't endorsed by Riot Games and doesn't reflect the views or opinions of "
    "Riot Games or anyone officially involved in producing or managing Riot Games properties. "
    "Riot Games, and all associated properties are trademarks or registered trademarks of "
    "Riot Games, Inc."
)
RED = discord.Color.from_rgb(255, 70, 85)
REGIONS = [
    app_commands.Choice(name="North America", value="na"),
    app_commands.Choice(name="Europe", value="eu"),
    app_commands.Choice(name="Asia Pacific", value="ap"),
    app_commands.Choice(name="Korea", value="kr"),
    app_commands.Choice(name="Brazil", value="br"),
    app_commands.Choice(name="Latin America", value="latam"),
]


class ValorantBot(discord.Client):
    def __init__(
        self,
        riot: RiotService,
        links: LinkStore,
        rso: RSOServer | None = None,
        dev_guild_id: int | None = None,
    ):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
        self.tree.error(self.on_app_command_error)
        self.riot = riot
        self.links = links
        self.rso = rso
        self.dev_guild_id = dev_guild_id

    async def setup_hook(self) -> None:
        for command in (link, unlink, lastmatch, leaderboard, status, about):
            self.tree.add_command(command)

        if self.rso:
            await self.rso.start()
            log.info("RSO callback listening on %s:%s", self.rso.host, self.rso.port)
        else:
            log.warning("RSO_* settings missing: /link is disabled until Riot approves RSO.")

        if self.dev_guild_id:
            # Guild commands update instantly, which is handy while developing.
            guild = discord.Object(id=self.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            # Global commands can take a while to appear the first time.
            await self.tree.sync()

    async def close(self) -> None:
        if self.rso:
            await self.rso.close()
        await self.riot.close()
        await super().close()

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        message = describe_error(original)
        if message is None:
            log.exception("Unhandled error in /%s", interaction.command, exc_info=original)
            message = "Something went wrong running that command."

        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


def bot_of(interaction: discord.Interaction) -> ValorantBot:
    assert isinstance(interaction.client, ValorantBot)
    return interaction.client


@app_commands.command(description="Link your Riot account by signing in with Riot")
async def link(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
    if bot.rso is None:
        raise UserFacingError("Account linking isn't set up on this bot yet.")

    # The unique username (not the display name, which anyone can copy) is shown on the
    # confirmation page so whoever signs in can see which Discord account they're linking.
    url = bot.rso.login_url(interaction.user.id, interaction.user.name)
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Sign in with Riot", url=url))
    await interaction.response.send_message(
        "Sign in with your Riot account to let this bot show your match history. "
        "The link works once and expires in 10 minutes. Use /unlink to remove it any time.",
        view=view,
        ephemeral=True,
    )


@app_commands.command(description="Unlink your Riot account from this bot")
async def unlink(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
    if bot.rso:
        bot.rso.revoke(interaction.user.id)  # so an unfinished sign-in can't relink later
    removed = bot.links.remove(interaction.user.id)
    message = "Your Riot account is unlinked." if removed else "You don't have a linked account."
    await interaction.response.send_message(message, ephemeral=True)


@app_commands.command(description="Summarize a linked player's most recent match")
@app_commands.describe(member="Whose match to show (defaults to you)")
async def lastmatch(interaction: discord.Interaction, member: discord.User | None = None) -> None:
    bot = bot_of(interaction)
    target = member or interaction.user
    linked = bot.links.get(target.id)
    if linked is None:
        if target == interaction.user:
            raise UserFacingError("Link your Riot account first with /link.")
        raise UserFacingError(f"{target.display_name} hasn't linked a Riot account.")

    await interaction.response.defer()
    region = await bot.riot.region_for(linked.puuid)
    match = await bot.riot.last_match(linked.puuid, region)

    # valaw works out the stats (K/D/A, ACS, headshot %, ...) from the match data. It
    # returns None if Riot left the player's stats out of the match.
    summary = match.player_summary(linked.puuid)
    player = match.get_player(linked.puuid)
    if summary is None or player is None or summary.won is None:
        raise UserFacingError("Riot didn't include stats for that player's last match.")

    result = "Victory" if summary.won else "Defeat"
    score = f"{summary.rounds_won}-{summary.rounds_lost}"
    map_name = await bot.riot.map_name(match.matchInfo.mapId)
    agent = await bot.riot.agent_name(summary.agent_id)
    started = match.matchInfo.gameStartMillis // 1000

    embed = discord.Embed(
        title=f"{result} on {map_name} ({score})",
        description=f"{linked.riot_id} played {agent} <t:{started}:R>",
        color=discord.Color.green() if summary.won else RED,
    )
    embed.add_field(name="Mode", value=match.matchInfo.queueId or "custom")
    if match.matchInfo.isRanked:
        embed.add_field(name="Rank", value=player.tier_name)
    embed.add_field(
        name="K / D / A", value=f"{summary.kills} / {summary.deaths} / {summary.assists}"
    )
    embed.add_field(name="ACS", value=f"{summary.acs:.0f}")
    embed.add_field(name="Headshot %", value=f"{summary.headshot_percentage:.0f}%")
    await interaction.followup.send(embed=embed)


@app_commands.command(description="Show the top of the ranked leaderboard")
@app_commands.describe(region="Leaderboard region", count="How many players to show (1-25)")
@app_commands.choices(region=REGIONS)
async def leaderboard(
    interaction: discord.Interaction,
    region: app_commands.Choice[str],
    count: app_commands.Range[int, 1, 25] = 10,
) -> None:
    await interaction.response.defer()
    board = await bot_of(interaction).riot.leaderboard(region.value, size=count)

    lines = []
    for p in board.players[:count]:
        # Players who hid their name show up without one; keep them anonymous.
        name = f"{p.gameName}#{p.tagLine}" if p.tagLine else "Anonymous player"
        lines.append(
            f"**#{p.leaderboardRank}** {name} · {p.rankedRating} RR · {p.numberOfWins} wins"
        )

    embed = discord.Embed(
        title=f"{region.name} leaderboard",
        description="\n".join(lines) or "The leaderboard is empty.",
        color=RED,
    )
    embed.set_footer(text=f"{board.totalPlayers:,} ranked players")
    await interaction.followup.send(embed=embed)


@app_commands.command(description="Show VALORANT server incidents and maintenance")
@app_commands.describe(region="Server region")
@app_commands.choices(region=REGIONS)
async def status(interaction: discord.Interaction, region: app_commands.Choice[str]) -> None:
    await interaction.response.defer()
    data = await bot_of(interaction).riot.status(region.value)

    embed = discord.Embed(title=f"VALORANT status: {region.name}", color=RED)
    for label, entries in (("Incident", data.incidents), ("Maintenance", data.maintenances)):
        for entry in entries[:5]:
            title = next(
                (t.content for t in entry.titles if t.locale.lower().startswith("en")),
                entry.titles[0].content if entry.titles else "Untitled",
            )
            embed.add_field(name=label, value=title, inline=False)
    if not embed.fields:
        embed.description = "No incidents or maintenance reported."
        embed.color = discord.Color.green()
    await interaction.followup.send(embed=embed)


@app_commands.command(description="About this bot, privacy, and Riot's legal notice")
async def about(interaction: discord.Interaction) -> None:
    embed = discord.Embed(
        title=BOT_NAME,
        description=(
            "Match summaries, ranked leaderboards, and server status from Riot's official "
            "VALORANT API. Match history is only shown for players who linked their account "
            "with /link. /unlink deletes your link."
        ),
        color=RED,
    )
    embed.set_footer(text=LEGAL_NOTICE)
    await interaction.response.send_message(embed=embed, ephemeral=True)


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    riot = RiotService(
        token=os.environ["RIOT_API_TOKEN"],
        cluster=os.getenv("RIOT_CLUSTER", "americas"),
    )
    links = LinkStore(Path(os.getenv("LINKS_FILE", "links.json")))

    rso = None
    if os.getenv("RSO_CLIENT_ID") and os.getenv("RSO_CLIENT_SECRET"):
        rso = RSOServer(
            riot,
            links,
            client_id=os.environ["RSO_CLIENT_ID"],
            client_secret=os.environ["RSO_CLIENT_SECRET"],
            redirect_uri=os.environ["RSO_REDIRECT_URI"],
            host=os.getenv("WEB_HOST", "0.0.0.0"),
            port=int(os.getenv("WEB_PORT", "8080")),
        )

    dev_guild_id = os.getenv("DEV_GUILD_ID")
    bot = ValorantBot(
        riot, links, rso=rso, dev_guild_id=int(dev_guild_id) if dev_guild_id else None
    )
    bot.run(os.environ["DISCORD_TOKEN"], log_handler=None)


if __name__ == "__main__":
    main()
