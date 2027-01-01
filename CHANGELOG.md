# Changelog

All notable changes to fogscout are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and version numbers
follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `fired-event-without-handler` warning for `[fire_event]` names that have no
  matching `[event]` handler and aren't built-in events (with suggestions and
  automatic skipping when variables/macros or Lua event registration are used).

### Added

- Read defaults for `--disable`, `--data-dir`, `--errors-only` and `--format`
  from `.fogscout.toml` or `pyproject.toml` on Python 3.11 and newer (#7).

### Fixed

- `--list-checks` works even when a settings file contains an unknown check
  name or invalid TOML.

## [0.1.0] - 2026-12-15

### Added

- A forgiving WML reader that keeps line and column numbers and understands
  macros, `#ifdef` blocks, raw strings and translatable strings.
- Ten checks: `wml-syntax`, `map-not-rectangular`, `bad-terrain-code`,
  `unknown-terrain`, `duplicate-start`, `keep-without-castle`,
  `missing-map-file`, `side-order`, `side-without-start` and
  `unknown-event`.
- Checks for inline `map_data=` as well as `.map` files.
- Terrain codes read from the player's own copy of the game, found through
  `--data-dir`, `WESNOTH_DATA_DIR` or the usual install places, plus the
  terrain types an add-on defines itself.
- `# fogscout: ignore` comments to turn off a finding on one line.
- Text, JSON and GitHub Actions output, `--errors-only`, `--disable` and
  `--exit-zero`.
- Tests, and GitHub Actions CI on Linux, macOS and Windows that also runs
  fogscout over mainline Wesnoth's data.

[Unreleased]: https://github.com/dariemjnr/fogscout/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/dariemjnr/fogscout/releases/tag/v0.1.0
