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
    relative_db: float = -16.0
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
    voice_tag_path: str | None = None
    repeat_every_seconds: float = 10.0
    relative_db: float = -16.0
    fade_in_ms: int = 100
    fade_out_ms: int = 180
    pan_side: PanSide = "left"
    pan_attenuation_db: float = -12.0
    start_offset_ratio: float | None = None
    cover_image_path: str | None = None
    default_output_format: str | None = None
    filename_prefix: str | None = None

    def __post_init__(self) -> None:
        if self.repeat_every_seconds <= 0:
            raise ValueError("repeat_every_seconds must be greater than 0.")
        if self.relative_db > 0:
            raise ValueError("relative_db must be <= 0.")
        if self.fade_in_ms < 0:
            raise ValueError("fade_in_ms must be >= 0.")
        if self.fade_out_ms < 0:
            raise ValueError("fade_out_ms must be >= 0.")
        if self.pan_side not in {"none", "left", "right"}:
            raise ValueError("pan_side must be one of: none, left, right.")
        if self.pan_attenuation_db > 0:
            raise ValueError("pan_attenuation_db must be <= 0.")
        if self.start_offset_ratio is not None and not 0 <= self.start_offset_ratio <= 1:
            raise ValueError("start_offset_ratio must be between 0 and 1.")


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
    "AUDIO_WATERMARKER_VOICE_TAG": "voice_tag_path",
    "AUDIO_WATERMARKER_REPEAT_EVERY": "repeat_every_seconds",
    "AUDIO_WATERMARKER_RELATIVE_DB": "relative_db",
    "AUDIO_WATERMARKER_FADE_IN_MS": "fade_in_ms",
    "AUDIO_WATERMARKER_FADE_OUT_MS": "fade_out_ms",
    "AUDIO_WATERMARKER_PAN": "pan_side",
    "AUDIO_WATERMARKER_PAN_ATTENUATION_DB": "pan_attenuation_db",
    "AUDIO_WATERMARKER_START_OFFSET_RATIO": "start_offset_ratio",
    "AUDIO_WATERMARKER_COVER_IMAGE": "cover_image_path",
}

_FLOAT_FIELDS = {"repeat_every_seconds", "relative_db", "pan_attenuation_db", "start_offset_ratio"}
_INT_FIELDS = {"fade_in_ms", "fade_out_ms"}
_OPTIONAL_PATH_FIELDS = {"voice_tag_path", "cover_image_path"}


def _normalize_branding_value(field_name: str, raw_value: object) -> object:
    if raw_value is None:
        return None if field_name in _OPTIONAL_PATH_FIELDS or field_name == "start_offset_ratio" else ""
    if field_name in _FLOAT_FIELDS:
        return float(raw_value)
    if field_name in _INT_FIELDS:
        return int(raw_value)
    return str(raw_value)


def _load_branding_overrides(path: Path) -> dict[str, object]:
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid branding config JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValidationError("Branding config must contain a JSON object of key/value pairs.")

    allowed_keys = set(asdict(BrandingConfig()).keys())
    normalized: dict[str, object] = {}
    for raw_key, raw_value in parsed.items():
        key = str(raw_key).strip()
        if key not in allowed_keys:
            continue
        normalized[key] = _normalize_branding_value(key, raw_value)
    return normalized


def load_branding_config(
    env: Mapping[str, str] | None = None,
    cwd: str | Path | None = None,
    config_path: str | Path | None = None,
) -> BrandingConfig:
    effective_env = dict(os.environ if env is None else env)
    base = asdict(BrandingConfig())

    working_directory = Path.cwd() if cwd is None else Path(cwd)
    
    if config_path:
        config_path = Path(config_path)
    else:
        configured_path = effective_env.get("AUDIO_WATERMARKER_BRANDING_CONFIG", "").strip()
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
            base[field_name] = _normalize_branding_value(field_name, value)

    for field_name in _OPTIONAL_PATH_FIELDS | {"start_offset_ratio"}:
        value = base.get(field_name)
        if isinstance(value, str) and not value.strip():
            base[field_name] = None

    try:
        return BrandingConfig(**base)
    except ValueError as exc:
        raise ValidationError(f"Invalid branding config value: {exc}") from exc
