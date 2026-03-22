from __future__ import annotations

from pathlib import Path

import pytest

from audio_watermarker.cli import (
    EXIT_VALIDATION_ERROR,
    _build_final_metadata,
    _extract_bpm_from_filename,
    build_parser,
    main,
    run_analyze_command,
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


def test_cli_has_analyze_subcommand() -> None:
    parser = build_parser()
    args = parser.parse_args(["analyze", "bpm", "input.mp3"])
    assert args.command == "analyze"
    assert args.mode == "bpm"
    assert args.input == "input.mp3"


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
            append_tag_start_ms=1000,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    run_watermark_command(args)
    output = capsys.readouterr().out

    assert captured["append_tag"] is True
    assert captured["bpm"] == 120
    assert "Append preview: tag starts at 1.000s." in output


def test_metadata_json_forwards_tags(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    metadata_file = tmp_path / "meta.json"
    metadata_file.write_text(
        '{"title":"Heartbeat","artist":"Richie","track":7,"genre":"Afrobeats"}',
        encoding="utf-8",
    )
    args = parser.parse_args(
        [
            "watermark",
            "input.mp3",
            "--voice-tag",
            "tag.wav",
            "--dry-run",
            "--metadata-json",
            str(metadata_file),
        ]
    )

    captured: dict[str, object] = {}

    def _fake_watermark_file(*, metadata_tags, **kwargs):
        captured["metadata_tags"] = metadata_tags
        return WatermarkResult(
            input_path=Path(kwargs["input_path"]),
            output_path=Path("out.mp3"),
            output_format="mp3",
            placements_ms=[],
            dry_run=True,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    run_watermark_command(args)
    tags = captured["metadata_tags"]
    assert tags["title"] == "Heartbeat"
    assert tags["track"] == "7"
    assert tags["genre"] == "Afrobeats"
    assert tags["artist"] == "RichieDaGenius"
    assert tags["album"] == "RichieDaGenius.com"
    assert tags["comment"] == "Watermarked Build"


def test_cover_image_forwards_path(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    cover_file = tmp_path / "cover.jpg"
    cover_file.write_bytes(b"jpg")
    args = parser.parse_args(
        [
            "watermark",
            "input.mp3",
            "--voice-tag",
            "tag.wav",
            "--dry-run",
            "--cover-image",
            str(cover_file),
        ]
    )

    captured: dict[str, object] = {}

    def _fake_watermark_file(*, cover_image_path, **kwargs):
        captured["cover_image_path"] = cover_image_path
        return WatermarkResult(
            input_path=Path(kwargs["input_path"]),
            output_path=Path("out.mp3"),
            output_format="mp3",
            placements_ms=[],
            dry_run=True,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    run_watermark_command(args)
    assert captured["cover_image_path"] == str(cover_file)


def test_cover_image_uses_default_path_when_not_provided(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--voice-tag", "tag.wav", "--dry-run"])
    default_cover = tmp_path / "default-cover.jpg"
    default_cover.write_bytes(b"jpg")

    captured: dict[str, object] = {}

    def _fake_watermark_file(*, cover_image_path, **kwargs):
        captured["cover_image_path"] = cover_image_path
        return WatermarkResult(
            input_path=Path(kwargs["input_path"]),
            output_path=Path("out.mp3"),
            output_format="mp3",
            placements_ms=[],
            dry_run=True,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    monkeypatch.setattr("audio_watermarker.cli._read_input_metadata_tags", lambda _path: {"genre": "Trap"})
    monkeypatch.setattr("audio_watermarker.cli.DEFAULT_COVER_IMAGE_PATH", default_cover)
    run_watermark_command(args)
    assert captured["cover_image_path"] == str(default_cover)


def test_metadata_json_must_be_json_object(tmp_path) -> None:
    parser = build_parser()
    metadata_file = tmp_path / "meta.json"
    metadata_file.write_text('["not","an","object"]', encoding="utf-8")
    args = parser.parse_args(["watermark", "input.mp3", "--metadata-json", str(metadata_file)])

    with pytest.raises(ValidationError, match="must contain a JSON object"):
        run_watermark_command(args)


def test_metadata_json_album_is_forced_to_brand_value(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    metadata_file = tmp_path / "meta.json"
    metadata_file.write_text(
        '{"album":"RichieDagenius.com","artist":"Someone","genre":"Afrobeats"}',
        encoding="utf-8",
    )
    args = parser.parse_args(
        ["watermark", "input.mp3", "--voice-tag", "tag.wav", "--dry-run", "--metadata-json", str(metadata_file)]
    )

    captured: dict[str, object] = {}

    def _fake_watermark_file(*, metadata_tags, **kwargs):
        captured["metadata_tags"] = metadata_tags
        return WatermarkResult(
            input_path=Path(kwargs["input_path"]),
            output_path=Path("out.mp3"),
            output_format="mp3",
            placements_ms=[],
            dry_run=True,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    run_watermark_command(args)
    assert captured["metadata_tags"]["album"] == "RichieDaGenius.com"


def test_metadata_without_json_still_sets_album_branding(monkeypatch) -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--voice-tag", "tag.wav", "--dry-run"])

    captured: dict[str, object] = {}

    def _fake_watermark_file(*, metadata_tags, **kwargs):
        captured["metadata_tags"] = metadata_tags
        return WatermarkResult(
            input_path=Path(kwargs["input_path"]),
            output_path=Path("out.mp3"),
            output_format="mp3",
            placements_ms=[],
            dry_run=True,
        )

    monkeypatch.setattr("audio_watermarker.cli.watermark_file", _fake_watermark_file)
    monkeypatch.setattr(
        "audio_watermarker.cli._read_input_metadata_tags",
        lambda _path: {"genre": "Afrobeats"},
    )
    run_watermark_command(args)
    assert captured["metadata_tags"]["album"] == "RichieDaGenius.com"


def test_extract_bpm_from_filename_prefers_bpm_token() -> None:
    bpm = _extract_bpm_from_filename("richie_heartbeat_136bpm_master.wav")
    assert bpm == "136"


def test_extract_bpm_from_filename_uses_numeric_fallback() -> None:
    bpm = _extract_bpm_from_filename("richie_heartbeat_136_master.wav")
    assert bpm == "136"


def test_build_final_metadata_applies_branding_and_filename_bpm(monkeypatch) -> None:
    monkeypatch.setattr(
        "audio_watermarker.cli._read_input_metadata_tags",
        lambda _path: {"title": "Original Title", "genre": "Afrobeats"},
    )
    metadata = _build_final_metadata("richie_heartbeat_136_Master Out.wav", None)
    assert metadata["title"] == "richie heartbeat 136 Master Out"
    assert metadata["artist"] == "RichieDaGenius"
    assert metadata["album"] == "RichieDaGenius.com"
    assert metadata["year"] == "2026"
    assert metadata["comment"] == "Watermarked Build"
    assert metadata["bpm"] == "136"
    assert metadata["genre"] == "Afrobeats"


def test_run_analyze_command_bpm(monkeypatch, capsys) -> None:
    parser = build_parser()
    args = parser.parse_args(["analyze", "bpm", "input.mp3"])
    monkeypatch.setattr("audio_watermarker.cli.estimate_bpm", lambda *_args, **_kwargs: 128.42)

    exit_code = run_analyze_command(args)
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "Estimated BPM: 128.42" in output


def test_run_analyze_command_key(monkeypatch, capsys) -> None:
    parser = build_parser()
    args = parser.parse_args(["analyze", "key", "input.mp3"])
    monkeypatch.setattr("audio_watermarker.cli.estimate_key", lambda *_args, **_kwargs: "F# minor")

    exit_code = run_analyze_command(args)
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "Estimated key: F# minor" in output


def test_build_final_metadata_prompts_for_genre_when_missing(monkeypatch) -> None:
    monkeypatch.setattr("audio_watermarker.cli._read_input_metadata_tags", lambda _path: {"title": "Song"})
    metadata = _build_final_metadata("richie_heartbeat_136_Master Out.wav", None)
    assert metadata["genre"] == "Instrumental"


def test_build_final_metadata_errors_without_genre_in_non_interactive(monkeypatch) -> None:
    monkeypatch.setattr("audio_watermarker.cli._read_input_metadata_tags", lambda _path: {"title": "Song"})
    metadata = _build_final_metadata("richie_heartbeat_136_Master Out.wav", None)
    assert metadata["genre"] == "Instrumental"


def test_build_final_metadata_uses_genre_override(monkeypatch) -> None:
    monkeypatch.setattr("audio_watermarker.cli._read_input_metadata_tags", lambda _path: {"title": "Song"})
    metadata = _build_final_metadata("richie_heartbeat_136_Master Out.wav", None, genre_override="Trap")
    assert metadata["genre"] == "Trap"
