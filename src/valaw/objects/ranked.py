from dataclasses import dataclass

from ..ranks import tier_name as _tier_name


@dataclass
class PlayerDto:
    leaderboardRank: int
    rankedRating: int
    numberOfWins: int
    competitiveTier: int | None = None
    """Not included on console leaderboards."""
    # Riot leaves out the identity of players who've hidden their name.
    puuid: str = ""
    gameName: str = "Private"
    tagLine: str = ""
    prefix: str | None = None
    """Premier team tag shown before the player's name, if they have one."""
    premierRosterType: str | None = None

    @property
    def tier_name(self) -> str:
        """The player's rank as a name, such as ``"Radiant"``. See :func:`valaw.tier_name`."""
        return _tier_name(self.competitiveTier)


@dataclass
class LeaderboardDto:
    actId: str
    players: list[PlayerDto]
    totalPlayers: int
    shard: str
    # Console leaderboards don't include the fields below, so they're optional.
    immortalStartingPage: int | None = None
    immortalStartingIndex: int | None = None
    topTierRRThreshold: int | None = None
    tierDetails: dict | list | None = None
    """RR thresholds per tier. A dict keyed by tier number on PC, a list on console."""
    startIndex: int | None = None
    query: str | None = None
