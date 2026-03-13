from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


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

