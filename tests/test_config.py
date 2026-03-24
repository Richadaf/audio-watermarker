from __future__ import annotations

import pytest

from audio_watermarker.config import WatermarkConfig, load_branding_config
from audio_watermarker.errors import ValidationError


def test_rejects_non_positive_repeat_interval() -> None:
    with pytest.raises(ValueError, match="repeat_every_seconds"):
        WatermarkConfig(repeat_every_seconds=0)


def test_rejects_negative_fade_values() -> None:
    with pytest.raises(ValueError, match="fade_in_ms"):
        WatermarkConfig(fade_in_ms=-1)


def test_rejects_positive_relative_db() -> None:
    with pytest.raises(ValueError, match="relative_db"):
        WatermarkConfig(relative_db=1.0)


def test_load_branding_config_uses_generic_defaults(tmp_path) -> None:
    branding = load_branding_config(env={}, cwd=tmp_path)

    assert branding.artist == "Preview Artist"
    assert branding.album == "Preview Release"
    assert branding.comment == "Watermarked Preview"
    assert branding.default_genre == "Instrumental"
    assert branding.relative_db == -16.0
    assert branding.cover_image_path is None


def test_load_branding_config_reads_local_override_file(tmp_path) -> None:
    config_file = tmp_path / "branding.local.json"
    config_file.write_text(
        """
        {
          "artist": "Private Artist",
          "album": "Private Release",
          "default_genre": "Trap",
          "cover_image_path": "/tmp/private-cover.jpg",
          "voice_tag_path": "/tmp/tag.wav",
          "repeat_every_seconds": 10000,
          "relative_db": -16,
          "fade_in_ms": 0,
          "fade_out_ms": 0,
          "pan_side": "none",
          "start_offset_ratio": 0.618
        }
        """,
        encoding="utf-8",
    )

    branding = load_branding_config(env={}, cwd=tmp_path)

    assert branding.artist == "Private Artist"
    assert branding.album == "Private Release"
    assert branding.default_genre == "Trap"
    assert branding.cover_image_path == "/tmp/private-cover.jpg"
    assert branding.voice_tag_path == "/tmp/tag.wav"
    assert branding.repeat_every_seconds == 10000.0
    assert branding.relative_db == -16.0
    assert branding.fade_in_ms == 0
    assert branding.fade_out_ms == 0
    assert branding.pan_side == "none"
    assert branding.start_offset_ratio == 0.618


def test_load_branding_config_env_overrides_file(tmp_path) -> None:
    config_file = tmp_path / "branding.local.json"
    config_file.write_text(
        '{"artist": "Private Artist", "cover_image_path": "/tmp/private-cover.jpg"}',
        encoding="utf-8",
    )

    branding = load_branding_config(
        env={
            "AUDIO_WATERMARKER_ARTIST": "Env Artist",
            "AUDIO_WATERMARKER_COVER_IMAGE": "/tmp/env-cover.jpg",
        },
        cwd=tmp_path,
    )

    assert branding.artist == "Env Artist"
    assert branding.cover_image_path == "/tmp/env-cover.jpg"


def test_load_branding_config_uses_explicit_env_path(tmp_path) -> None:
    config_file = tmp_path / "custom-branding.json"
    config_file.write_text('{"artist": "Configured Artist"}', encoding="utf-8")

    branding = load_branding_config(
        env={"AUDIO_WATERMARKER_BRANDING_CONFIG": str(config_file)},
        cwd=tmp_path,
    )

    assert branding.artist == "Configured Artist"


def test_load_branding_config_requires_object_json(tmp_path) -> None:
    config_file = tmp_path / "branding.local.json"
    config_file.write_text('["not","an","object"]', encoding="utf-8")

    with pytest.raises(ValidationError, match="must contain a JSON object"):
        load_branding_config(env={}, cwd=tmp_path)
