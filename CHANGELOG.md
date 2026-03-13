# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog and this project follows Semantic Versioning.

## [0.1.0] - 2026-03-13

### Added
- Refactored single-file script into installable package layout under `src/audio_watermarker`.
- Professional CLI with `watermark` subcommand and structured `--help`.
- Configurable watermark behavior via CLI flags and typed config object.
- Explicit output format resolution and overwrite protection (`--force`).
- Dry-run preview mode for placement planning.
- Optional generated speech fallback (offline `pyttsx3`, online `gTTS`).
- Unit tests for config, engine helpers, and CLI parser smoke behavior.
- Open-source project files: `pyproject.toml`, `README.md`, `CONTRIBUTING.md`, `LICENSE`.
