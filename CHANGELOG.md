# Changelog

All notable changes to valaw are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and valaw follows
[Semantic Versioning](https://semver.org/).

## [0.2.0] - 2026-12-01

### Added

- Built-in rate limiting, on by default. The client reads Riot's rate limit headers, waits
  before a request would go over the application or method limit, and retries `429`
  responses (using `Retry-After`) up to `max_retries` times. Configure it with
  `Client(..., rate_limit=True, max_retries=3)`; `rate_limit=False` restores the old behavior.
- `RiotAPIResponseError.headers` and `RiotAPIResponseError.retry_after`.
- Newer queues: `swiftplay`, `skirmish2v2`, `skirmishascension1v1`, `skirmishascension2v2`,
  `abilitydraftarena` and `test`, plus their console versions where they exist.
- New response fields: `MatchInfoDto.gameVersion`, `region` and `premierMatchInfo`;
  `RoundResultDto.winningTeamRole`; leaderboard `PlayerDto.prefix` and `premierRosterType`;
  `UpdateDto.translations`.
- `valaw.__version__`.
- Match helpers: `MatchDto.get_player`, `get_team`, and `player_summary`, which returns a
  `PlayerMatchSummary` with K/D/A, ACS, ADR, headshot percentage, first kills and deaths,
  and the result.
- Content lookups: `ContentDto.get_agent`, `get_map` (accepts a match's `mapId`), `get_act`,
  `get_item`, and the `active_act` property. IDs are matched case-insensitively.
- Rank names: `valaw.tier_name(tier)` and a `tier_name` property on match and leaderboard
  players.
- `Client.iter_leaderboard`, which goes through a leaderboard and fetches each page of 200
  as needed, with an optional `limit`.
- `GET_getByRiotId` accepts a whole Riot ID as one string: `GET_getByRiotId("Name#TAG")`.
- Logging on the `valaw` logger: rate limit waits at `DEBUG`, 429 retries at `INFO`.
- Complete Discord bot example in [`examples/discord-bot`](https://github.com/Jet612/valaw/tree/main/examples/discord-bot):
  slash commands, caching, rate-limit handling, and RSO account linking.
- Docs: "Choosing a VALORANT API" comparison, "Getting a VALORANT production key" guide, and a
  Discord bot tutorial.

### Changed

- Requests send a `valaw/<version>` User-Agent instead of imitating a web browser, and no
  longer send an `Origin` header.
- `GET_getByAccessToken` adds the `Bearer ` prefix if it's missing.
- Fields that console responses leave out are now optional, so console matches and
  leaderboards parse: `isObserver` and `accountLevel` on match players, `competitiveTier` on
  leaderboard players, and the Immortal and tier fields on `LeaderboardDto`.
  Optional fields have to come last in a dataclass, so a few fields moved: this only matters
  if you build these objects positionally.
- Renamed `StatusDto.archived_at` to `archive_at`, the name Riot uses. `archived_at` still
  works as a deprecated alias.
- The Discord bot example relies on valaw's rate limiting instead of its own retry loop.
- Expanded PyPI metadata: keywords, classifiers, and project links (changelog, Discord).
- README now explains what valaw is for and when to use it.

### Fixed

- `GET_getContent` without a locale raised `MissingFields`, because dataclass-wizard 1.0 no
  longer matched Riot's `en-US` keys to the `en_US` fields. (Broken since 0.1.12.)
- `StatusDto.archive_at` was always `None` because the field was misnamed.
- `GET_getPlatformData` raised `MissingFields` whenever there was an active incident, because
  Riot leaves `maintenance_status` out of incidents (and `incident_severity` out of
  maintenances). Both are now optional, so a few `StatusDto` fields moved.
- `StatusDto` and `UpdateDto` timestamps came back as the string `"None"` when Riot sent
  `null`. They're now `None`.

## [0.1.13] - 2026-12-01

### Changed

- Updated dependencies (`aiohttp>=3.14.5`).
- Fixed the PyPI publishing workflow and restricted manual publishing to published releases.

## [0.1.12] - 2026-09-22

### Added

- New documentation site at [valaw.madebyjet.dev](https://valaw.madebyjet.dev), including a
  glossary, guides, and examples.
- `Client` can be used as an async context manager (`async with valaw.Client(...)`).
- Unit tests for response parsing.

### Changed

- All path and query parameters are URL-encoded before requests are sent.
- Modernized type hints (`X | None` instead of `Optional[X]`).

### Fixed

- Responses with a missing or non-JSON `Content-Type`, or an invalid JSON body, now raise
  `FailedToParseJSON` instead of an unhandled error.

## [0.1.11] - 2026-03-03

### Added

- Test suite run in CI against Python 3.10 through 3.14.

### Changed

- Moved packaging from `setup.py` to `pyproject.toml`.
- Requests now time out after 30 seconds.
- Request headers are built once per client instead of on every call.

### Security

- `create_RSO_link` URL-encodes every user-supplied parameter, so values containing `&` or
  `=` can no longer inject extra query parameters into the OAuth URL.

### Fixed

- Corrected locale casing sent to the content endpoint.

## [0.1.10] - 2026-03-03

### Changed

- Dependency updates (`aiohttp` 3.13, `dataclass-wizard` 0.39).

## [0.1.06] - 2025-01-31

### Added

- Console endpoints (match, matchlist, recent matches, leaderboard).

Older releases are listed on [GitHub Releases](https://github.com/Jet612/valaw/releases).

[Unreleased]: https://github.com/Jet612/valaw/compare/0.1.13...HEAD
[0.1.13]: https://github.com/Jet612/valaw/compare/0.1.12...0.1.13
[0.1.12]: https://github.com/Jet612/valaw/compare/0.1.11...0.1.12
[0.1.11]: https://github.com/Jet612/valaw/compare/0.1.10...0.1.11
[0.1.10]: https://github.com/Jet612/valaw/compare/0.1.9...0.1.10
[0.1.06]: https://github.com/Jet612/valaw/releases/tag/0.1.06
