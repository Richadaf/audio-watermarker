from __future__ import annotations

from pathlib import Path

import pytest

from audio_watermarker.cli import (
    EXIT_VALIDATION_ERROR,
    build_parser,
    main,
    run_watermark_command,
)
from audio_watermarker.errors import ValidationError
from audio_watermarker.engine import WatermarkResult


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


def test_append_tag_requires_bpm(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--append-tag"])

    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValidationError, match="--bpm is required"):
        run_watermark_command(args)


def test_append_tag_rejects_repeat_every() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["watermark", "input.mp3", "--append-tag", "--bpm", "120", "--repeat-every", "8"]
    )

    with pytest.raises(ValidationError, match="cannot be used with --repeat-every"):
        run_watermark_command(args)


def test_bpm_rejected_without_append_tag() -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--bpm", "120"])

    with pytest.raises(ValidationError, match="can only be used with --append-tag"):
        run_watermark_command(args)


def test_append_tag_forwards_mode_and_bpm_and_prints_preview(monkeypatch, capsys) -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--append-tag", "--bpm", "120", "--dry-run"])

    captured: dict[str, object] = {}

    def _fake_watermark_file(*, append_tag, bpm, **kwargs):
        captured["append_tag"] = append_tag
        captured["bpm"] = bpm
        return WatermarkResult(
            input_path=Path(kwargs["input_path"]),
            output_path=Path("out.mp3"),
            output_format="mp3",
            placements_ms=[1000],
            dry_run=True,
            append_silence_end_ms=1000,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    run_watermark_command(args)
    output = capsys.readouterr().out

    assert captured["append_tag"] is True
    assert captured["bpm"] == 120
    assert "Append preview: silence gap ends at 1.000s; tag starts at 1.000s." in output
