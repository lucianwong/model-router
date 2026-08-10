# Changelog

All notable changes to this project will be documented in this file.

## [0.1.0] - 2026-08-10

### Added

- Independent Pi adapter and installer under `pi/`.
- Independent Claude Code adapter and installer under `claude-code/`.
- Required main/subagent model routing with optional frontend/backend specialists.
- Guaranteed Pi subagent fallback to the main model, plus Claude Code global best-effort `fallbackModel` configuration.
- Atomic configuration writes, timestamped backups, dry-run previews, and secret masking.
- English and Simplified Chinese documentation.
