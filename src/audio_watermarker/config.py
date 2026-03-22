from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Mapping
from typing import Literal

from .errors import ValidationError


PanSide = Literal["none", "left", "right"]
TTSEngine = Literal["auto", "pyttsx3", "gtts"]


@dataclass(frozen=True)
class WatermarkConfig:
    """Runtime settings for watermark processing."""

    voice_tag_path: str | None = None
    tag_text: str = "Audio watermark"
    tts_engine: TTSEngine = "auto"
    repeat_every_seconds: float = 10.0
    relative_db: float = -22.0
    window_for_rms_seconds: float = 4.0
    fade_in_ms: int = 100
    fade_out_ms: int = 180
    pan_side: PanSide = "left"
    pan_attenuation_db: float = -12.0
    start_offset_seconds: float = 3.0
    end_padding_seconds: float = 2.0
    bitrate: str = "320k"

    def __post_init__(self) -> None:
        if self.repeat_every_seconds <= 0:
            raise ValueError("repeat_every_seconds must be greater than 0.")
        if self.window_for_rms_seconds <= 0:
            raise ValueError("window_for_rms_seconds must be greater than 0.")
        if self.fade_in_ms < 0:
            raise ValueError("fade_in_ms must be >= 0.")
        if self.fade_out_ms < 0:
            raise ValueError("fade_out_ms must be >= 0.")
        if self.relative_db > 0:
            raise ValueError("relative_db must be <= 0 to keep watermark below local program level.")
        if self.pan_side not in {"none", "left", "right"}:
            raise ValueError("pan_side must be one of: none, left, right.")
        if self.pan_attenuation_db > 0:
            raise ValueError("pan_attenuation_db must be <= 0.")
        if self.start_offset_seconds < 0:
            raise ValueError("start_offset_seconds must be >= 0.")
        if self.end_padding_seconds < 0:
            raise ValueError("end_padding_seconds must be >= 0.")


@dataclass(frozen=True)
class BrandingConfig:
    artist: str = "Preview Artist"
    album_artist: str = "Preview Artist"
    album: str = "Preview Release"
    year: str = str(date.today().year)
    date: str = str(date.today().year)
    comment: str = "Watermarked Preview"
    publisher: str = "audio-watermarker"
    website: str = ""
    copyright: str = ""
    encoded_by: str = "audio-watermarker"
    grouping: str = "Preview"
    description: str = "Watermarked preview build."
    default_genre: str = "Instrumental"
    cover_image_path: str | None = None


DEFAULT_LOCAL_BRANDING_CONFIG = "branding.local.json"

_BRANDING_ENV_MAP = {
    "AUDIO_WATERMARKER_ARTIST": "artist",
    "AUDIO_WATERMARKER_ALBUM_ARTIST": "album_artist",
    "AUDIO_WATERMARKER_ALBUM": "album",
    "AUDIO_WATERMARKER_YEAR": "year",
    "AUDIO_WATERMARKER_DATE": "date",
    "AUDIO_WATERMARKER_COMMENT": "comment",
    "AUDIO_WATERMARKER_PUBLISHER": "publisher",
    "AUDIO_WATERMARKER_WEBSITE": "website",
    "AUDIO_WATERMARKER_COPYRIGHT": "copyright",
    "AUDIO_WATERMARKER_ENCODED_BY": "encoded_by",
    "AUDIO_WATERMARKER_GROUPING": "grouping",
    "AUDIO_WATERMARKER_DESCRIPTION": "description",
    "AUDIO_WATERMARKER_DEFAULT_GENRE": "default_genre",
    "AUDIO_WATERMARKER_COVER_IMAGE": "cover_image_path",
}


def _load_branding_overrides(path: Path) -> dict[str, str]:
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid branding config JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValidationError("Branding config must contain a JSON object of key/value pairs.")

    allowed_keys = set(asdict(BrandingConfig()).keys())
    normalized: dict[str, str] = {}
    for raw_key, raw_value in parsed.items():
        key = str(raw_key).strip()
        if key not in allowed_keys:
            continue
        if raw_value is None:
            normalized[key] = ""
        else:
            normalized[key] = str(raw_value)
    return normalized


def load_branding_config(
    env: Mapping[str, str] | None = None,
    cwd: str | Path | None = None,
) -> BrandingConfig:
    effective_env = dict(os.environ if env is None else env)
    base = asdict(BrandingConfig())

    working_directory = Path.cwd() if cwd is None else Path(cwd)
    configured_path = effective_env.get("AUDIO_WATERMARKER_BRANDING_CONFIG", "").strip()

    config_path: Path | None = None
    if configured_path:
        config_path = Path(configured_path)
    else:
        default_path = working_directory / DEFAULT_LOCAL_BRANDING_CONFIG
        if default_path.exists():
            config_path = default_path

    if config_path:
        if not config_path.exists() or not config_path.is_file():
            raise ValidationError(f"Branding config file does not exist: {config_path}")
        base.update(_load_branding_overrides(config_path))

    for env_name, field_name in _BRANDING_ENV_MAP.items():
        value = effective_env.get(env_name)
        if value is not None:
            base[field_name] = value

    cover_image_path = base.get("cover_image_path")
    if isinstance(cover_image_path, str) and not cover_image_path.strip():
        base["cover_image_path"] = None

    return BrandingConfig(**base)
