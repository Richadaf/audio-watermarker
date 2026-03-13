from __future__ import annotations

from audio_watermarker.cli import EXIT_VALIDATION_ERROR, build_parser, main
from audio_watermarker.errors import ValidationError


def test_cli_has_watermark_subcommand() -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--dry-run"])
    assert args.command == "watermark"
    assert args.input == "input.mp3"
    assert args.dry_run is True


def test_main_maps_validation_error_to_exit_code(monkeypatch) -> None:
    def _raise_validation(_args):
        raise ValidationError("bad")

    monkeypatch.setattr("audio_watermarker.cli.run_watermark_command", _raise_validation)
    exit_code = main(["watermark", "input.mp3"])
    assert exit_code == EXIT_VALIDATION_ERROR
