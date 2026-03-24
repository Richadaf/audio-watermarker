from __future__ import annotations

from pathlib import Path

import pytest

from audio_watermarker.cli import (
    EXIT_VALIDATION_ERROR,
    _build_config_from_args,
    _build_final_metadata,
    _compute_default_start_offset,
    _load_branding_for_input,
    _resolve_cover_image_path,
    _extract_bpm_from_filename,
    build_parser,
    main,
    run_analyze_command,
    run_watermark_command,
)
from audio_watermarker.config import BrandingConfig
from audio_watermarker.errors import ValidationError
from audio_watermarker.engine import WatermarkResult


def test_cli_has_watermark_subcommand() -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--dry-run"])
    assert args.command == "watermark"
    assert args.input == "input.mp3"
    assert args.dry_run is True
    assert args.genre is None


def test_cli_parses_genre_override() -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--genre", "Hip Hop"])

    assert args.genre == "Hip Hop"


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
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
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
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
    run_watermark_command(args)
    tags = captured["metadata_tags"]
    assert tags["title"] == "Heartbeat"
    assert tags["track"] == "7"
    assert tags["genre"] == "Afrobeats"
    assert tags["artist"] == "Preview Artist"
    assert tags["album"] == "Preview Release"
    assert tags["comment"] == "Watermarked Preview"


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
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
    run_watermark_command(args)
    assert captured["cover_image_path"] == str(cover_file)


def test_build_config_from_args_uses_branding_runtime_defaults() -> None:
    parser = build_parser()
    args = parser.parse_args(["watermark", "input.mp3", "--dry-run"])
    branding = BrandingConfig(
        voice_tag_path="/tmp/tag.wav",
        repeat_every_seconds=10000.0,
        relative_db=-16.0,
        fade_in_ms=0,
        fade_out_ms=0,
        pan_side="none",
    )

    config = _build_config_from_args(args, branding, default_start_offset=72.156)

    assert config.voice_tag_path == "/tmp/tag.wav"
    assert config.repeat_every_seconds == 10000.0
    assert config.relative_db == -16.0
    assert config.fade_in_ms == 0
    assert config.fade_out_ms == 0
    assert config.pan_side == "none"
    assert config.start_offset_seconds == 72.156


def test_compute_default_start_offset_uses_exact_target_when_bar_alignment_drifts(monkeypatch) -> None:
    monkeypatch.setattr("audio_watermarker.cli._probe_duration_seconds", lambda _path: 116.756757)
    branding = BrandingConfig(start_offset_ratio=0.618)

    start_offset = _compute_default_start_offset(
        "richie_do-not-fold_148_Master Out.wav",
        branding,
        None,
    )

    assert start_offset == pytest.approx(116.756757 * 0.618, rel=0, abs=1e-9)


def test_resolve_cover_image_path_uses_branding_default_when_not_provided() -> None:
    branding = BrandingConfig(cover_image_path="/tmp/default-cover.jpg")

    assert _resolve_cover_image_path(None, branding) == "/tmp/default-cover.jpg"


def test_metadata_json_must_be_json_object(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    metadata_file = tmp_path / "meta.json"
    metadata_file.write_text('["not","an","object"]', encoding="utf-8")
    args = parser.parse_args(["watermark", "input.mp3", "--metadata-json", str(metadata_file)])

    with pytest.raises(ValidationError, match="must contain a JSON object"):
        monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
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
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
    run_watermark_command(args)
    assert captured["metadata_tags"]["album"] == "Preview Release"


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
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
    run_watermark_command(args)
    assert captured["metadata_tags"]["album"] == "Preview Release"


def test_extract_bpm_from_filename_prefers_bpm_token() -> None:
    bpm = _extract_bpm_from_filename("richie_heartbeat_136bpm_master.wav")
    assert bpm == "136"


def test_extract_bpm_from_filename_uses_numeric_fallback() -> None:
    bpm = _extract_bpm_from_filename("richie_heartbeat_136_master.wav")
    assert bpm == "136"


def test_build_final_metadata_applies_branding_and_filename_bpm(monkeypatch) -> None:
    branding = BrandingConfig()
    metadata = _build_final_metadata(
        "richie_heartbeat_136_Master Out.wav",
        None,
        branding,
        genre_override=None,
        key_override=None,
        bpm="136",
        source_metadata={"title": "Original Title", "genre": "Afrobeats"},
    )
    assert metadata["title"] == "richie heartbeat 136 Master Out"
    assert metadata["artist"] == "Preview Artist"
    assert metadata["album"] == "Preview Release"
    assert metadata["year"] == branding.year
    assert metadata["comment"] == "Watermarked Preview"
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
    metadata = _build_final_metadata(
        "richie_heartbeat_136_Master Out.wav",
        None,
        BrandingConfig(),
        genre_override=None,
        key_override=None,
        bpm=None,
        source_metadata={"title": "Song"},
    )
    assert metadata["genre"] == "Instrumental"


def test_build_final_metadata_errors_without_genre_in_non_interactive(monkeypatch) -> None:
    metadata = _build_final_metadata(
        "richie_heartbeat_136_Master Out.wav",
        None,
        BrandingConfig(),
        genre_override=None,
        key_override=None,
        bpm=None,
        source_metadata={"title": "Song"},
    )
    assert metadata["genre"] == "Instrumental"


def test_build_final_metadata_uses_genre_override(monkeypatch) -> None:
    metadata = _build_final_metadata(
        "richie_heartbeat_136_Master Out.wav",
        None,
        BrandingConfig(),
        genre_override="Trap",
        key_override=None,
        bpm=None,
        source_metadata={"title": "Song"},
    )
    assert metadata["genre"] == "Trap"


def test_genre_flag_overrides_metadata_json_genre(monkeypatch, tmp_path) -> None:
    parser = build_parser()
    metadata_file = tmp_path / "meta.json"
    metadata_file.write_text('{"genre":"Afrobeats"}', encoding="utf-8")
    args = parser.parse_args(
        [
            "watermark",
            "input.mp3",
            "--voice-tag",
            "tag.wav",
            "--dry-run",
            "--metadata-json",
            str(metadata_file),
            "--genre",
            "Hip Hop",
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
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", lambda *args, **kwargs: BrandingConfig())
    run_watermark_command(args)

    assert captured["metadata_tags"]["genre"] == "Hip Hop"


def test_load_branding_for_input_prefers_repo_config(monkeypatch, tmp_path) -> None:
    input_file = tmp_path / "song.wav"
    input_file.write_bytes(b"wav")
    repo_config = tmp_path / "branding.local.json"
    repo_config.write_text("{}", encoding="utf-8")

    captured: dict[str, object] = {}

    def _fake_load_branding_config(*args, **kwargs):
        captured["kwargs"] = kwargs
        return BrandingConfig()

    monkeypatch.setattr("audio_watermarker.cli.REPO_BRANDING_CONFIG", repo_config)
    monkeypatch.setattr(
        "audio_watermarker.cli.REPO_BRANDING_EXAMPLE",
        tmp_path / "branding.example.json",
    )
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", _fake_load_branding_config)
    monkeypatch.delenv("AUDIO_WATERMARKER_BRANDING_CONFIG", raising=False)

    _load_branding_for_input(str(input_file))

    assert captured["kwargs"]["config_path"] == repo_config
    assert captured["kwargs"]["cwd"] == input_file.parent


def test_load_branding_for_input_fallbacks_and_prints_hint(monkeypatch, tmp_path, capsys) -> None:
    input_file = tmp_path / "song.wav"
    input_file.write_bytes(b"wav")
    repo_config = tmp_path / "missing-branding.local.json"
    repo_example = tmp_path / "branding.example.json"

    captured: dict[str, object] = {}

    def _fake_load_branding_config(*args, **kwargs):
        captured["kwargs"] = kwargs
        return BrandingConfig()

    monkeypatch.setattr("audio_watermarker.cli.REPO_BRANDING_CONFIG", repo_config)
    monkeypatch.setattr("audio_watermarker.cli.REPO_BRANDING_EXAMPLE", repo_example)
    monkeypatch.setattr("audio_watermarker.cli.load_branding_config", _fake_load_branding_config)
    monkeypatch.delenv("AUDIO_WATERMARKER_BRANDING_CONFIG", raising=False)

    _load_branding_for_input(str(input_file))
    stderr = capsys.readouterr().err

    assert captured["kwargs"] == {"cwd": input_file.parent}
    assert str(repo_config) in stderr
    assert str(repo_example) in stderr
