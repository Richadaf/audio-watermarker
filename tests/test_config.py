from __future__ import annotations

import pytest

from audio_watermarker.config import WatermarkConfig


def test_rejects_non_positive_repeat_interval() -> None:
    with pytest.raises(ValueError, match="repeat_every_seconds"):
        WatermarkConfig(repeat_every_seconds=0)


def test_rejects_negative_fade_values() -> None:
    with pytest.raises(ValueError, match="fade_in_ms"):
        WatermarkConfig(fade_in_ms=-1)


def test_rejects_positive_relative_db() -> None:
    with pytest.raises(ValueError, match="relative_db"):
        WatermarkConfig(relative_db=1.0)

