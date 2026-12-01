# Changelog

All notable changes to valaw are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and valaw follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Complete Discord bot example in [`examples/discord-bot`](https://github.com/Jet612/valaw/tree/main/examples/discord-bot):
  slash commands, caching, rate-limit handling, and RSO account linking.
- Docs: "Choosing a VALORANT API" comparison, "Getting a VALORANT production key" guide, and a
  Discord bot tutorial.

### Changed

- Expanded PyPI metadata: keywords, classifiers, and project links (changelog, Discord).
- README now explains what valaw is for and when to use it.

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
