from dataclasses import dataclass

from ..ranks import tier_name as _tier_name


@dataclass
class MatchlistEntryDto:
    matchId: str
    gameStartTimeMillis: int
    queueId: str


@dataclass
class MatchlistDto:
    puuid: str
    history: list[MatchlistEntryDto]


@dataclass
class RecentMatchesDto:
    currentTime: int
    matchIds: list[str]


@dataclass
class AbilityDto:
    grenadeEffects: str
    ability1Effects: str
    ability2Effects: str
    ultimateEffects: str


@dataclass
class EconomyDto:
    loadoutValue: int
    weapon: str
    armor: str
    remaining: int
    spent: int


@dataclass
class DamageDto:
    receiver: str
    damage: int
    legshots: int
    bodyshots: int
    headshots: int


@dataclass
class FinishingDamageDto:
    damageType: str
    damageItem: str
    isSecondaryFireMode: bool


@dataclass
class LocationDto:
    x: int
    y: int


@dataclass
class PlayerLocationsDto:
    puuid: str
    viewRadians: float
    location: LocationDto


@dataclass
class KillDto:
    timeSinceGameStartMillis: int
    timeSinceRoundStartMillis: int
    killer: str
    victim: str
    victimLocation: LocationDto
    assistants: list[str] | None
    playerLocations: list[PlayerLocationsDto]
    finishingDamage: FinishingDamageDto


@dataclass
class PlayerRoundStatsDto:
    puuid: str
    kills: list[KillDto]
    damage: list[DamageDto]
    score: int
    economy: EconomyDto
    ability: AbilityDto


@dataclass
class RoundResultDto:
    roundNum: int
    roundResult: str
    roundCeremony: str
    winningTeam: str
    bombPlanter: str | None
    bombDefuser: str | None
    plantRoundTime: int | None
    plantPlayerLocations: list[PlayerLocationsDto] | None
    plantLocation: LocationDto | None
    plantSite: str | None
    defuseRoundTime: int | None
    defusePlayerLocations: list[PlayerLocationsDto] | None
    defuseLocation: LocationDto | None
    playerStats: list[PlayerRoundStatsDto]
    roundResultCode: str
    winningTeamRole: str | None = None
    """``"Attacker"`` or ``"Defender"``. Missing from older matches."""


@dataclass
class TeamDto:
    teamId: str
    won: bool
    roundsPlayed: int
    roundsWon: int
    numPoints: int


@dataclass
class CoachDto:
    puuid: str
    teamId: str


@dataclass
class AbilityCastsDto:
    grenadeCasts: int
    ability1Casts: int
    ability2Casts: int
    ultimateCasts: int


@dataclass
class PlayerStatsDto:
    score: int
    roundsPlayed: int
    kills: int
    deaths: int
    assists: int
    playtimeMillis: int
    abilityCasts: AbilityCastsDto | None


@dataclass
class PlayerDto:
    puuid: str
    gameName: str
    tagLine: str
    teamId: str
    partyId: str
    characterId: str
    stats: PlayerStatsDto | None
    competitiveTier: int
    playerCard: str
    playerTitle: str
    # Console matches don't include these two, so they're optional.
    isObserver: bool | None = None
    accountLevel: int | None = None

    @property
    def tier_name(self) -> str:
        """The player's rank as a name, such as ``"Gold 2"``. See :func:`valaw.tier_name`."""
        return _tier_name(self.competitiveTier)


@dataclass
class MatchInfoDto:
    matchId: str
    mapId: str
    gameLengthMillis: int
    gameStartMillis: int
    provisioningFlowId: str
    isCompleted: bool
    customGameName: str
    queueId: str
    gameMode: str
    isRanked: bool
    seasonId: str
    # Newer fields. They default to None so older or console matches still parse.
    gameVersion: str | None = None
    region: str | None = None
    premierMatchInfo: dict | None = None


@dataclass
class PlayerMatchSummary:
    """One player's results in a match, computed by :meth:`MatchDto.player_summary`.

    valaw computes this rather than Riot sending it, so its fields use snake_case. The
    fields are raw totals, so you can add them up across matches; the averages (``acs``,
    ``kd``, ``adr`` and ``headshot_percentage``) are properties worked out from them.
    """

    puuid: str
    team_id: str
    agent_id: str
    """The agent's ID. Look up its name with ``ContentDto.get_agent``."""
    won: bool | None
    """Whether the player's team won, or None if the team isn't in the match data."""
    rounds_won: int
    rounds_lost: int
    rounds_played: int
    kills: int
    deaths: int
    assists: int
    score: int
    """Total combat score."""
    damage: int
    """Total damage dealt."""
    headshots: int
    shots_hit: int
    """Shots that dealt damage (headshots + bodyshots + legshots)."""
    first_kills: int
    """Rounds where this player got the first kill."""
    first_deaths: int
    """Rounds where this player died first."""

    @property
    def acs(self) -> float:
        """Average combat score per round."""
        return self.score / self.rounds_played if self.rounds_played else 0.0

    @property
    def kd(self) -> float:
        """Kills per death. With no deaths, this is the number of kills."""
        return self.kills / self.deaths if self.deaths else float(self.kills)

    @property
    def adr(self) -> float:
        """Average damage per round."""
        return self.damage / self.rounds_played if self.rounds_played else 0.0

    @property
    def headshot_percentage(self) -> float:
        """Percentage of shots that hit the head, from 0 to 100."""
        return 100 * self.headshots / self.shots_hit if self.shots_hit else 0.0


@dataclass
class MatchDto:
    matchInfo: MatchInfoDto
    players: list[PlayerDto]
    coaches: list[CoachDto]
    teams: list[TeamDto]
    roundResults: list[RoundResultDto]

    def get_player(self, puuid: str) -> PlayerDto | None:
        """Find a player in this match by PUUID, or None if they didn't play in it."""
        return next((player for player in self.players if player.puuid == puuid), None)

    def get_team(self, team_id: str) -> TeamDto | None:
        """Find a team by ID (``"Red"`` or ``"Blue"``), or None if it isn't in the match."""
        return next((team for team in self.teams if team.teamId == team_id), None)

    def player_summary(self, puuid: str) -> PlayerMatchSummary | None:
        """Work out a player's results: K/D/A, ACS, ADR, headshot %, first kills and more.

        :param puuid: The player's PUUID.
        :return: The summary, or None if the player didn't play in this match or Riot
            didn't include their stats. (Returning zeros instead would look like a real
            game and drag down totals added up across matches.)
        """
        player = self.get_player(puuid)
        if player is None or player.stats is None:
            return None

        team = self.get_team(player.teamId)
        opponent_scores = [t.roundsWon for t in self.teams if t.teamId != player.teamId]
        stats = player.stats

        # Damage, headshots and first kills only appear in the round-by-round data.
        damage = headshots = shots_hit = first_kills = first_deaths = 0
        for round_result in self.roundResults:
            round_kills: list[KillDto] = []
            for round_stats in round_result.playerStats:
                round_kills.extend(round_stats.kills)
                if round_stats.puuid != puuid:
                    continue
                for hit in round_stats.damage:
                    damage += hit.damage
                    headshots += hit.headshots
                    shots_hit += hit.headshots + hit.bodyshots + hit.legshots
            if round_kills:
                first_kill = min(round_kills, key=lambda kill: kill.timeSinceRoundStartMillis)
                first_kills += first_kill.killer == puuid
                first_deaths += first_kill.victim == puuid

        return PlayerMatchSummary(
            puuid=puuid,
            team_id=player.teamId,
            agent_id=player.characterId,
            won=team.won if team else None,
            rounds_won=team.roundsWon if team else 0,
            rounds_lost=max(opponent_scores, default=0),
            rounds_played=stats.roundsPlayed or len(self.roundResults),
            kills=stats.kills,
            deaths=stats.deaths,
            assists=stats.assists,
            score=stats.score,
            damage=damage,
            headshots=headshots,
            shots_hit=shots_hit,
            first_kills=first_kills,
            first_deaths=first_deaths,
        )
