from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import numpy as np
from pydub import AudioSegment
from pydub.utils import make_chunks, which
from mutagen.flac import FLAC, Picture

from .config import TTSEngine, WatermarkConfig
from .errors import DependencyError, OutputExistsError, ProcessingError, ValidationError

SUPPORTED_OUTPUT_FORMATS = {"mp3", "wav", "flac", "ogg", "m4a"}


@dataclass(frozen=True)
class WatermarkResult:
    input_path: Path
    output_path: Path
    output_format: str
    placements_ms: list[int]
    dry_run: bool
    append_tag_start_ms: int | None = None


def resolve_output_format(output_path: str | Path, output_format: str | None = None) -> str:
    if output_format:
        fmt = output_format.lower().lstrip(".")
    else:
        suffix = Path(output_path).suffix.lower().lstrip(".")
        if not suffix:
            raise ValidationError(
                "Output format is required when output path has no extension. "
                "Use --output-format."
            )
        fmt = suffix

    if fmt not in SUPPORTED_OUTPUT_FORMATS:
        supported = ", ".join(sorted(SUPPORTED_OUTPUT_FORMATS))
        raise ValidationError(f"Unsupported output format '{fmt}'. Supported formats: {supported}.")
    return fmt


def build_output_path(
    input_path: str | Path,
    output_path: str | None,
    output_format: str,
    filename_prefix: str | None = None,
) -> Path:
    input_file = Path(input_path)
    if output_path:
        return Path(output_path)

    prefix = filename_prefix or ""
    new_stem = f"{prefix}{input_file.stem}"
    return input_file.with_name(f"{new_stem}.{output_format}")


def build_positions_ms(
    track_duration_ms: int,
    tag_duration_ms: int,
    repeat_every_seconds: float,
    start_offset_seconds: float,
    end_padding_seconds: float,
) -> list[int]:
    interval_ms = int(repeat_every_seconds * 1000)
    if interval_ms <= 0:
        raise ValidationError("repeat_every_seconds must create a positive interval.")

    first_position = int(start_offset_seconds * 1000)
    last_start = track_duration_ms - tag_duration_ms - int(end_padding_seconds * 1000)
    if first_position > last_start:
        return []

    positions: list[int] = []
    current = first_position
    while current <= last_start:
        positions.append(current)
        current += interval_ms
    return positions


def build_append_tag_timing_ms(track_duration_ms: int, tag_duration_ms: int, bpm: int) -> tuple[int, int]:
    if bpm <= 0:
        raise ValidationError("bpm must be greater than 0.")

    bar_duration_ms = (60.0 / bpm) * 4.0 * 1000.0
    if bar_duration_ms <= 0:
        raise ValidationError("Unable to compute bar duration from bpm.")

    latest_allowed_start_ms = max(0, track_duration_ms - tag_duration_ms)
    bars_elapsed = math.floor(latest_allowed_start_ms / bar_duration_ms)
    tag_start_ms = int(math.floor(bars_elapsed * bar_duration_ms))
    silence_gap_ms = 0
    return silence_gap_ms, tag_start_ms


def local_rms_dbfs(segment: AudioSegment, window_seconds: float) -> float:
    window_ms = max(int(window_seconds * 1000), 100)
    rms_total = 0.0
    chunk_count = 0

    for chunk in make_chunks(segment, window_ms):
        if len(chunk) < 100:
            continue
        rms_total += chunk.rms
        chunk_count += 1

    if chunk_count == 0:
        return -60.0

    average_rms = rms_total / chunk_count
    if average_rms <= 0:
        return -90.0

    full_scale = 2 ** (8 * segment.sample_width - 1)
    return 20.0 * float(np.log10(average_rms / full_scale))


def apply_stereo_pan(tag: AudioSegment, pan_side: str, pan_attenuation_db: float) -> AudioSegment:
    if pan_side == "none":
        return tag

    if tag.channels == 1:
        tag = tag.set_channels(2)

    left, right = tag.split_to_mono()
    if pan_side == "left":
        right = right.apply_gain(pan_attenuation_db)
    elif pan_side == "right":
        left = left.apply_gain(pan_attenuation_db)
    else:
        raise ValidationError("pan_side must be one of: none, left, right.")

    return AudioSegment.from_mono_audiosegments(left, right)


def _generate_with_pyttsx3(text: str) -> AudioSegment:
    try:
        import pyttsx3
    except ImportError as exc:
        raise DependencyError("pyttsx3 is not installed.") from exc

    with tempfile.TemporaryDirectory() as temp_dir:
        output_path = Path(temp_dir) / f"tag-{uuid4().hex}.wav"
        engine = pyttsx3.init()
        engine.save_to_file(text, str(output_path))
        engine.runAndWait()
        return AudioSegment.from_file(output_path)


def _generate_with_gtts(text: str) -> AudioSegment:
    try:
        from gtts import gTTS
    except ImportError as exc:
        raise DependencyError("gTTS is not installed.") from exc

    with tempfile.TemporaryDirectory() as temp_dir:
        output_path = Path(temp_dir) / f"tag-{uuid4().hex}.mp3"
        gTTS(text=text, lang="en", slow=False).save(str(output_path))
        return AudioSegment.from_mp3(output_path)


def generate_tag_from_text(text: str, tts_engine: TTSEngine) -> AudioSegment:
    errors: list[str] = []

    if tts_engine in {"auto", "pyttsx3"}:
        try:
            return _generate_with_pyttsx3(text)
        except Exception as exc:  # pragma: no cover - depends on local speech stack
            errors.append(f"pyttsx3: {exc}")
            if tts_engine == "pyttsx3":
                raise DependencyError("Unable to generate tag with pyttsx3.") from exc

    if tts_engine in {"auto", "gtts"}:
        try:
            return _generate_with_gtts(text)
        except Exception as exc:  # pragma: no cover - may require network
            errors.append(f"gtts: {exc}")
            if tts_engine == "gtts":
                raise DependencyError("Unable to generate tag with gTTS.") from exc

    joined_errors = "; ".join(errors) if errors else "no engine attempted"
    raise DependencyError(
        "No text-to-speech engine available. Install optional dependency 'tts' (offline) "
        "or 'tts-online' (gTTS). Details: "
        f"{joined_errors}"
    )


def ensure_ffmpeg_available() -> None:
    if which("ffmpeg") or which("avconv"):
        return
    raise DependencyError(
        "ffmpeg was not found on PATH. Install ffmpeg to process non-WAV formats."
    )


def _requires_ffmpeg(format_name: str | None) -> bool:
    if not format_name:
        return True
    return format_name.lower() != "wav"


def _export_format_name(output_format: str) -> str:
    return "mp4" if output_format == "m4a" else output_format


def build_export_kwargs(
    output_format: str,
    bitrate: str,
    metadata_tags: dict[str, str] | None = None,
    cover_image_path: str | None = None,
) -> dict[str, str | dict[str, str]]:
    export_kwargs: dict[str, str | dict[str, str]] = {"format": _export_format_name(output_format)}
    if output_format == "mp3":
        export_kwargs["bitrate"] = bitrate
    if metadata_tags:
        export_kwargs["tags"] = {k: v for k, v in metadata_tags.items() if not k.startswith("_")}
    if cover_image_path:
        if output_format == "mp3":
            export_kwargs["cover"] = cover_image_path
    return export_kwargs


def _validate_cover_image_path(
    cover_image_path: str | None,
    output_format: str,
) -> str | None:
    if not cover_image_path:
        return None

    cover_path = Path(cover_image_path)
    if not cover_path.exists() or not cover_path.is_file():
        raise ValidationError(f"Cover image file does not exist: {cover_path}")

    if output_format not in {"mp3", "flac"}:
        raise ValidationError("Cover image embedding is only supported for MP3 and FLAC output.")

    if cover_path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}:
        raise ValidationError(
            "Unsupported cover image format. Use one of: .jpg, .jpeg, .png, .bmp, .tif, .tiff."
        )

    return str(cover_path)


def _prepare_tag(config: WatermarkConfig) -> AudioSegment:
    if config.voice_tag_path:
        voice_path = Path(config.voice_tag_path)
        if not voice_path.exists() or not voice_path.is_file():
            raise ValidationError(f"Voice tag file does not exist: {voice_path}")
        tag = AudioSegment.from_file(voice_path)
    else:
        if not config.tag_text.strip():
            raise ValidationError("tag_text cannot be empty when --voice-tag is not set.")
        tag = generate_tag_from_text(config.tag_text.strip(), config.tts_engine)

    tag = tag.normalize()
    total_fade_ms = max(0, config.fade_in_ms) + max(0, config.fade_out_ms)
    if total_fade_ms > 0 and len(tag) > total_fade_ms:
        if config.fade_in_ms > 0:
            tag = tag.fade_in(config.fade_in_ms)
        if config.fade_out_ms > 0:
            tag = tag.fade_out(config.fade_out_ms)
    return apply_stereo_pan(tag, config.pan_side, config.pan_attenuation_db)


def _apply_relative_loudness(tag: AudioSegment, local_segment: AudioSegment, config: WatermarkConfig) -> AudioSegment:
    local_db = local_rms_dbfs(local_segment, config.window_for_rms_seconds)
    target_tag_db = local_db + config.relative_db
    current_tag_db = tag.dBFS
    if math.isinf(current_tag_db):
        gain = 0.0
    else:
        gain = target_tag_db - current_tag_db
    return tag.apply_gain(gain)


def watermark_file(
    input_path: str,
    output_path: str | None,
    config: WatermarkConfig,
    output_format: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    append_tag: bool = False,
    bpm: int | None = None,
    metadata_tags: dict[str, str] | None = None,
    cover_image_path: str | None = None,
) -> WatermarkResult:
    input_file = Path(input_path)
    if not input_file.exists() or not input_file.is_file():
        raise ValidationError(f"Input file does not exist: {input_file}")

    resolved_output_format = resolve_output_format(
        input_file.with_suffix(f".{output_format}") if output_format else input_file,
        output_format=output_format
    )
    resolved_output_path = build_output_path(
        input_file,
        output_path,
        resolved_output_format,
        filename_prefix=metadata_tags.get("_filename_prefix"),
    )
    resolved_cover_image_path = _validate_cover_image_path(cover_image_path, resolved_output_format)
    input_format = input_file.suffix.lower().lstrip(".") or None

    if (_requires_ffmpeg(input_format) or _requires_ffmpeg(resolved_output_format)) and not dry_run:
        ensure_ffmpeg_available()

    if resolved_output_path.exists() and not overwrite and not dry_run:
        raise OutputExistsError(
            f"Output file already exists: {resolved_output_path}. Use --force to overwrite."
        )

    try:
        beat = AudioSegment.from_file(input_file)
        tag = _prepare_tag(config)
    except Exception as exc:
        raise ProcessingError(f"Unable to load input or tag audio: {exc}") from exc

    positions = build_positions_ms(
        track_duration_ms=len(beat),
        tag_duration_ms=len(tag),
        repeat_every_seconds=config.repeat_every_seconds,
        start_offset_seconds=config.start_offset_seconds,
        end_padding_seconds=config.end_padding_seconds,
    )
    append_tag_start_ms: int | None = None
    if append_tag:
        if bpm is None:
            raise ValidationError("bpm is required when append_tag mode is enabled.")
        _, append_tag_start_ms = build_append_tag_timing_ms(
            track_duration_ms=len(beat),
            tag_duration_ms=len(tag),
            bpm=bpm,
        )
        positions = [append_tag_start_ms]

    if dry_run:
        return WatermarkResult(
            input_path=input_file,
            output_path=resolved_output_path,
            output_format=resolved_output_format,
            placements_ms=positions,
            dry_run=True,
            append_tag_start_ms=append_tag_start_ms,
        )

    if append_tag:
        reference_start = max(0, len(beat) - int(config.window_for_rms_seconds * 1000))
        local_segment = beat[reference_start:len(beat)]
        tag_instance = _apply_relative_loudness(tag, local_segment, config)
        tag_instance = (
            tag_instance.set_frame_rate(beat.frame_rate)
            .set_channels(beat.channels)
            .set_sample_width(beat.sample_width)
        )
        watermarked = beat.overlay(tag_instance, position=positions[0])
    else:
        watermarked = beat
        for start_ms in positions:
            window_start = max(0, start_ms - 1500)
            window_end = min(len(beat), start_ms + len(tag) + 1500)
            local_segment = beat[window_start:window_end]
            tag_instance = _apply_relative_loudness(tag, local_segment, config)
            watermarked = watermarked.overlay(tag_instance, position=start_ms)

    export_kwargs = build_export_kwargs(
        output_format=resolved_output_format,
        bitrate=config.bitrate,
        metadata_tags=metadata_tags,
        cover_image_path=resolved_cover_image_path,
    )

    try:
        watermarked.export(resolved_output_path, **export_kwargs)
    except Exception as exc:
        raise ProcessingError(f"Failed to export output audio: {exc}") from exc

    if resolved_output_format == "flac" and resolved_cover_image_path:
        _embed_flac_cover_art(resolved_output_path, resolved_cover_image_path)

    return WatermarkResult(
        input_path=input_file,
        output_path=resolved_output_path,
        output_format=resolved_output_format,
        placements_ms=positions,
        dry_run=False,
        append_tag_start_ms=append_tag_start_ms,
    )

def _embed_flac_cover_art(audio_path: Path, cover_path: str) -> None:
    """Embed cover art into a FLAC file using mutagen."""
    try:
        audio = FLAC(audio_path)
        image = Picture()
        image.type = 3  # Front cover
        with open(cover_path, "rb") as f:
            image.data = f.read()
        image.mime = "image/jpeg"  # Correct MIME type
        audio.add_picture(image)
        audio.save()
    except Exception as exc:
        raise ProcessingError(f"Failed to embed FLAC cover art: {exc}") from exc
