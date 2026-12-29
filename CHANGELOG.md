# Changelog

All notable changes to **Hlib Community AutoIcon** are listed here, newest first.

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project follows [Semantic Versioning](https://semver.org/).

Each version's date is the date of its last commit.

## [Unreleased]

## [2.0.2] - 2026-12-29

### Security
- `/icon-override` and `/icon-refresh` cooldowns now start before the request and also apply after failed icon changes.
- `/icon-override` now checks the file signature and accepts only PNG, JPG, or WEBP.
- The bot no longer pings `@everyone`, roles, or users in its messages.
- User-provided event names are escaped in logs.
- Required `python-dotenv` 1.2.2 or newer (CVE-2026-28684).

### Fixed
- `NameError` when rejecting a command from another server.

## [2.0.1] - 2026-12-26

### Added
- `CHANGELOG.md`, `CONTRIBUTORS.md`, `CODE_OF_CONDUCT.md`, `.gitattributes`, `CONTRIBUTING.md`, `LICENSE.md`.
- `v` before version.

### Changed
- Now releases will be pushed as a tag, not GitHub release.
- Version from two numbers (`N.N`) to three numbers (`N.N.N`).
- `[]` names in `.md` files.

### Fixed
- Bugs.

## [2.0] - 2026-12-20

### Added
- Separate summer and winter icon schedules, stored in `state.json`, with `/season`, `/season-set`, `/schedule-summer`, and `/schedule-winter`.
- `/icon-test`, `/icon-preview`, `/icon-refresh`, and `/icon-override` (temporary event icon for 0.5 to 168 hours).
- Automatic holiday greetings posted once per day, configurable via `holidays.json`, `holiday_channel_id`, and `holiday_post_hour`.
- `{server}` placeholder in `holidays.json`, replaced by `server_name` from `config.json`.
- Creator birthday support (`user_birthday` in `config.json`).
- `config.json.example` and `.env.example`.
- Modular structure: `core/` (`config.py`, `state.py`, `icon_schedule.py`, `icon_manager.py`, `events.py`, `client.py`) and `cogs/` (`info.py`, `icons.py`, `schedule.py`).
- Startup progress logging and a rotating log file (`logs/bot.log`).
- Cooldowns and Manage Server permission checks on admin commands, plus a global command error handler.

### Changed
- Split `bot.py` into separate modules; `bot.py` is now only the entry point.
- Moved `guild_id`, `role_id`, and `timezone` to `config.json`.
- Anniversary and holiday check interval is now 900 seconds by default; icon check interval is 60 seconds.
- Anniversary message is now sent as a new message instead of editing the old one.
- On first launch in the middle of the year, the bot only records the server age and does not post an anniversary message.
- Holidays are now shown only in `/birthday` and channel greetings; they no longer affect the icon.
- Summer and winter are now detected from the configured timezone's DST instead of hardcoded UTC offsets.
- Renamed `README_UA.md` to `README.md` and rewrote it.
- Changed indentation in `state.json` and `config.json` to tabs.
- Updated `.gitignore`.

### Removed
- `Pillow` from `requirements.txt`.
- `state.json`, `config.json`, and `icons/` from version control.

### Fixed
- Corrupt `state.json` is now backed up to `state.corrupt` instead of crashing the bot.
- Failed icon changes are retried after 10 minutes instead of on every check.
- Time input validation now accepts only ASCII digits.
- Errors when leaving unauthorized servers no longer crash the bot.
- Expired temporary icon override now reverts to the scheduled icon.
- Bugs with timezone and summer/winter handling.

## [1.0] - 2026-11-29

### Added
- Initial release of the Discord bot that changes the server icon by month and time of day.
- `/status`, `/birthday`, `/anniversary`, and `/help` commands.
- Server anniversary message and holiday calendar (including Orthodox Easter).
- Role-based access restriction and single-server lock.
- `README_UA.md`, `config.json`, `requirements.txt`, and `.gitignore`.
