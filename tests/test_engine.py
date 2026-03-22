from __future__ import annotations

import pytest
from pydub import AudioSegment

from audio_watermarker.config import WatermarkConfig
from audio_watermarker.errors import ValidationError
from audio_watermarker.engine import (
    _prepare_tag,
    build_export_kwargs,
    build_append_tag_timing_ms,
    build_positions_ms,
    resolve_output_format,
)


def test_build_positions_respects_offsets_and_repeat() -> None:
    positions = build_positions_ms(
        track_duration_ms=30_000,
        tag_duration_ms=2_000,
        repeat_every_seconds=10,
        start_offset_seconds=3,
        end_padding_seconds=2,
    )
    assert positions == [3000, 13000, 23000]


def test_resolve_output_format_from_argument() -> None:
    assert resolve_output_format("out.wav", output_format="mp3") == "mp3"


def test_resolve_output_format_requires_extension_or_flag() -> None:
    with pytest.raises(ValidationError):
        resolve_output_format("out")


def test_build_append_tag_timing_places_on_last_bar_inside_track() -> None:
    gap_ms, tag_start_ms = build_append_tag_timing_ms(
        track_duration_ms=61_500,
        tag_duration_ms=1_000,
        bpm=120,
    )
    assert gap_ms == 0
    assert tag_start_ms == 60_000


def test_build_append_tag_timing_uses_previous_bar_if_tag_must_fit() -> None:
    gap_ms, tag_start_ms = build_append_tag_timing_ms(
        track_duration_ms=64_000,
        tag_duration_ms=500,
        bpm=120,
    )
    assert gap_ms == 0
    assert tag_start_ms == 62_000


def test_build_export_kwargs_includes_metadata_tags() -> None:
    kwargs = build_export_kwargs("mp3", "320k", {"title": "Song", "artist": "Me"})
    assert kwargs == {"format": "mp3", "bitrate": "320k", "tags": {"title": "Song", "artist": "Me"}}


def test_build_export_kwargs_includes_cover_for_mp3(tmp_path) -> None:
    cover_file = tmp_path / "cover.jpg"
    cover_file.write_bytes(b"jpg")

    kwargs = build_export_kwargs("mp3", "320k", {"title": "Song"}, str(cover_file))

    assert kwargs == {
        "format": "mp3",
        "bitrate": "320k",
        "tags": {"title": "Song"},
        "cover": str(cover_file),
    }


def test_build_export_kwargs_rejects_cover_for_non_mp3(tmp_path) -> None:
    cover_file = tmp_path / "cover.jpg"
    cover_file.write_bytes(b"jpg")

    with pytest.raises(ValidationError, match="only supported for MP3"):
        build_export_kwargs("wav", "320k", {"title": "Song"}, str(cover_file))


def test_prepare_tag_skips_zero_length_fades(tmp_path) -> None:
    voice_tag_path = tmp_path / "voice-tag.wav"
    AudioSegment.silent(duration=1000).export(voice_tag_path, format="wav")
    config = WatermarkConfig(
        voice_tag_path=str(voice_tag_path),
        tag_text="Audio watermark",
        tts_engine="auto",
        repeat_every_seconds=10.0,
        relative_db=-22.0,
        window_for_rms_seconds=4.0,
        fade_in_ms=0,
        fade_out_ms=0,
        pan_side="none",
        pan_attenuation_db=-12.0,
        start_offset_seconds=3.0,
        end_padding_seconds=2.0,
        bitrate="320k",
    )

    tag = _prepare_tag(config)
    assert len(tag) == 1000
