from __future__ import annotations

import pytest

from audio_watermarker.errors import ValidationError
from audio_watermarker.engine import build_positions_ms, resolve_output_format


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
