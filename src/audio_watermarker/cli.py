from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .analyze import estimate_bpm, estimate_key
from .config import (
    DEFAULT_LOCAL_BRANDING_CONFIG,
    BrandingConfig,
    WatermarkConfig,
    load_branding_config,
)
from .engine import SUPPORTED_OUTPUT_FORMATS, watermark_file
from .errors import (
    AudioWatermarkerError,
    DependencyError,
    OutputExistsError,
    ProcessingError,
    ValidationError,
)


EXIT_OK = 0
EXIT_VALIDATION_ERROR = 2
EXIT_PROCESSING_ERROR = 3
EXIT_DEPENDENCY_ERROR = 4
REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_BRANDING_CONFIG = REPO_ROOT / DEFAULT_LOCAL_BRANDING_CONFIG
REPO_BRANDING_EXAMPLE = REPO_ROOT / "branding.example.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audio-watermarker",
        description="Embed repeated spoken watermarks into audio files.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    watermark_parser = subparsers.add_parser(
        "watermark",
        help="Apply spoken watermark tags to an input audio file.",
        description=(
            "Apply repeated spoken watermark tags to an input file. "
            "Provide --voice-tag to use a prerecorded clip, or omit it to "
            "generate speech from --tag-text."
        ),
    )
    watermark_parser.add_argument("input", help="Path to input audio file.")
    watermark_parser.add_argument(
        "-o",
        "--output",
        help="Path for output file. Default: <input_stem>_watermarked.<input_ext>",
    )
    watermark_parser.add_argument("--voice-tag", help="Path to prerecorded watermark speech clip.")
    watermark_parser.add_argument(
        "--tag-text",
        default=None,
        help="Text used when generating speech fallback.",
    )
    watermark_parser.add_argument(
        "--tts-engine",
        choices=["auto", "pyttsx3", "gtts"],
        default=None,
        help="Speech engine when --voice-tag is not provided.",
    )
    watermark_parser.add_argument(
        "--repeat-every",
        type=float,
        default=None,
        metavar="SECONDS",
        help="Repeat interval in seconds. Default: 10 (repeat mode only).",
    )
    watermark_parser.add_argument(
        "--append-tag",
        action="store_true",
        help="Place the watermark once near the end at a BPM-aligned bar start.",
    )
    watermark_parser.add_argument(
        "--bpm",
        type=int,
        metavar="BPM",
        help="Track BPM used for bar-aligned append placement (required with --append-tag).",
    )
    watermark_parser.add_argument(
        "--relative-db",
        type=float,
        default=None,
        metavar="DB",
        help="Watermark loudness relative to local audio loudness in dB.",
    )
    watermark_parser.add_argument(
        "--window-seconds",
        type=float,
        default=None,
        metavar="SECONDS",
        help="Window size used for local RMS loudness estimation.",
    )
    watermark_parser.add_argument("--fade-in-ms", type=int, default=None, metavar="MS")
    watermark_parser.add_argument("--fade-out-ms", type=int, default=None, metavar="MS")
    watermark_parser.add_argument(
        "--pan",
        choices=["none", "left", "right"],
        default=None,
        help="Stereo panning strategy for watermark tag.",
    )
    watermark_parser.add_argument(
        "--pan-attenuation-db",
        type=float,
        default=None,
        metavar="DB",
        help="Opposite-channel attenuation when panning left/right.",
    )
    watermark_parser.add_argument(
        "--start-offset",
        type=float,
        default=None,
        metavar="SECONDS",
        help="Delay before first watermark placement.",
    )
    watermark_parser.add_argument(
        "--end-padding",
        type=float,
        default=None,
        metavar="SECONDS",
        help="Keep this amount of silence at the end without watermark placement.",
    )
    watermark_parser.add_argument(
        "--bitrate",
        default=None,
        help="Output bitrate for MP3 exports.",
    )
    watermark_parser.add_argument(
        "--output-format",
        choices=sorted(SUPPORTED_OUTPUT_FORMATS),
        help="Explicit output format. If omitted, inferred from output file extension.",
    )
    watermark_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite output file if it already exists.",
    )
    watermark_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview placement plan without writing output audio.",
    )
    watermark_parser.add_argument(
        "--metadata-json",
        help="Path to a JSON object file of metadata tags to embed in output audio.",
    )
    watermark_parser.add_argument(
        "--genre",
        help="Override the output genre metadata tag.",
    )
    watermark_parser.add_argument(
        "--key",
        help="Override the output key metadata tag (e.g., 'C#m', 'Bb').",
    )
    watermark_parser.add_argument(
        "--cover-image",
        help="Path to a JPG/PNG cover image to embed in MP3 metadata.",
    )

    analyze_parser = subparsers.add_parser(
        "analyze",
        help="Analyze an audio file to estimate BPM or key.",
    )
    analyze_parser.add_argument("mode", choices=["bpm", "key"], help="Analysis mode.")
    analyze_parser.add_argument("input", help="Path to input audio file.")
    analyze_parser.add_argument(
        "--min-bpm",
        type=int,
        default=70,
        help="Minimum BPM considered in detection. Default: 70.",
    )
    analyze_parser.add_argument(
        "--max-bpm",
        type=int,
        default=200,
        help="Maximum BPM considered in detection. Default: 200.",
    )
    return parser


def _build_config_from_args(
    args: argparse.Namespace,
    branding: BrandingConfig,
    *,
    default_start_offset: float | None = None,
) -> WatermarkConfig:
    return WatermarkConfig(
        voice_tag_path=args.voice_tag or branding.voice_tag_path,
        tag_text=args.tag_text or "Audio watermark",
        tts_engine=args.tts_engine or "auto",
        repeat_every_seconds=branding.repeat_every_seconds if args.repeat_every is None else args.repeat_every,
        relative_db=branding.relative_db if args.relative_db is None else args.relative_db,
        window_for_rms_seconds=4.0 if args.window_seconds is None else args.window_seconds,
        fade_in_ms=branding.fade_in_ms if args.fade_in_ms is None else args.fade_in_ms,
        fade_out_ms=branding.fade_out_ms if args.fade_out_ms is None else args.fade_out_ms,
        pan_side=branding.pan_side if args.pan is None else args.pan,
        pan_attenuation_db=(
            branding.pan_attenuation_db if args.pan_attenuation_db is None else args.pan_attenuation_db
        ),
        start_offset_seconds=default_start_offset if args.start_offset is None and default_start_offset is not None else (
            3.0 if args.start_offset is None else args.start_offset
        ),
        end_padding_seconds=2.0 if args.end_padding is None else args.end_padding,
        bitrate="320k" if args.bitrate is None else args.bitrate,
    )


def _probe_duration_seconds(input_path: str) -> float | None:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        input_path,
    ]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    try:
        return float((result.stdout or "").strip())
    except ValueError:
        return None


def _compute_default_start_offset(
    input_path: str, branding: BrandingConfig, bpm: str | None
) -> float | None:
    """Compute start offset using the 61.8% (Golden Ratio) position."""
    # Use branding configuration ratio, default to Golden Ratio if missing
    ratio = branding.start_offset_ratio if branding.start_offset_ratio is not None else 0.618
    
    duration_seconds = _probe_duration_seconds(input_path)
    if duration_seconds is None or duration_seconds <= 0:
        return None
        
    target_seconds = duration_seconds * ratio
    
    # If BPM is available, align to the nearest bar start for a cleaner transition
    if bpm:
        try:
            bpm_float = float(bpm)
            if bpm_float > 0:
                bar_duration = 240.0 / bpm_float
                bars = round(target_seconds / bar_duration)
                return bars * bar_duration
        except (ValueError, ZeroDivisionError):
            pass
            
    return target_seconds


def _normalize_metadata_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (int, float, str)):
        return str(value)
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _load_metadata_tags(metadata_json_path: str | None) -> dict[str, str] | None:
    if not metadata_json_path:
        return None

    file_path = Path(metadata_json_path)
    if not file_path.exists() or not file_path.is_file():
        raise ValidationError(f"Metadata JSON file does not exist: {file_path}")

    try:
        parsed = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid metadata JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValidationError("Metadata JSON must contain a JSON object of key/value pairs.")

    normalized: dict[str, str] = {}
    for raw_key, raw_value in parsed.items():
        key = str(raw_key).strip()
        if not key:
            raise ValidationError("Metadata JSON contains an empty key.")
        normalized[key] = _normalize_metadata_value(raw_value)
    return normalized


def _extract_bpm_from_filename(input_path: str) -> str | None:
    stem = Path(input_path).stem
    bpm_hint = re.search(r"(?i)(?:^|[^0-9])([6-9]\d|1\d\d|2[0-2]\d)\s*bpm(?:[^0-9]|$)", stem)
    if bpm_hint:
        return bpm_hint.group(1)

    candidates = [int(value) for value in re.findall(r"\d{2,3}", stem)]
    for candidate in candidates:
        if 60 <= candidate <= 220:
            return str(candidate)
    return None


def _title_from_input_filename(input_path: str) -> str:
    stem = Path(input_path).stem
    cleaned = re.sub(r"[_\-]+", " ", stem)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "Untitled"


def _read_input_metadata_tags(input_path: str) -> dict[str, str]:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format_tags",
        "-of",
        "json",
        input_path,
    ]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError:
        return {}
    if result.returncode != 0:
        return {}
    try:
        parsed = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return {}

    tags = parsed.get("format", {}).get("tags", {})
    if not isinstance(tags, dict):
        return {}
    normalized: dict[str, str] = {}
    for raw_key, raw_value in tags.items():
        key = str(raw_key).strip()
        if not key:
            continue
        normalized[key] = _normalize_metadata_value(raw_value)
    return normalized


def _get_bpm(input_path: str, source_metadata: dict[str, str]) -> str:
    """Extract or estimate BPM from filename or audio content."""
    bpm = _extract_bpm_from_filename(input_path) or source_metadata.get("bpm", "").strip()
    if not bpm:
        try:
            bpm = f"{int(round(estimate_bpm(input_path)))}"
        except AudioWatermarkerError:
            bpm = ""
        except Exception:
            bpm = ""
    return bpm


def _build_sales_metadata(
    input_path: str,
    branding: BrandingConfig,
    source_metadata: dict[str, str],
    bpm: str | None,
    key_override: str | None,
) -> dict[str, str]:
    merged = dict(source_metadata)

    title = _title_from_input_filename(input_path)

    detected_key = (
        key_override
        or source_metadata.get("key", "").strip()
        or source_metadata.get("initial_key", "").strip()
    )
    if not detected_key:
        try:
            detected_key = estimate_key(input_path)
        except AudioWatermarkerError:
            detected_key = ""
        except Exception:
            detected_key = ""
    
    merged["title"] = title
    merged["artist"] = branding.artist
    merged["album_artist"] = branding.album_artist
    merged["album"] = branding.album
    merged["year"] = branding.year
    merged["date"] = branding.date
    merged["comment"] = branding.comment
    merged["publisher"] = branding.publisher
    if branding.website:
        merged["website"] = branding.website
    if branding.copyright:
        merged["copyright"] = branding.copyright
    merged["encoded_by"] = branding.encoded_by
    merged["grouping"] = branding.grouping
    merged["description"] = branding.description
    if bpm and bpm.strip():
        merged["bpm"] = bpm
    if detected_key and detected_key.strip():
        merged["key"] = detected_key
        merged["initial_key"] = detected_key
    return merged


def _build_final_metadata(
    input_path: str,
    metadata_json_path: str | None,
    branding: BrandingConfig,
    genre_override: str | None,
    key_override: str | None,
    bpm: str | None,
    source_metadata: dict[str, str],
) -> dict[str, str]:
    # 1. Start with metadata from the input file and branding defaults.
    merged = _build_sales_metadata(
        input_path, branding, source_metadata, bpm, key_override
    )
    
    # 2. Merge tags from the external JSON file.
    extra = _load_metadata_tags(metadata_json_path) or {}
    merged.update(extra)

    # 3. Re-apply branding fields that must remain consistent.
    merged["artist"] = branding.artist
    merged["album_artist"] = branding.album_artist
    merged["album"] = branding.album
    merged["year"] = branding.year
    merged["date"] = branding.date
    merged["comment"] = branding.comment

    # 4. Apply command-line overrides with highest priority.
    if bpm and bpm.strip():
        merged["bpm"] = bpm
    
    if key_override:
        merged["key"] = key_override
        merged["initial_key"] = key_override

    if not merged.get("title", "").strip():
        merged["title"] = _title_from_input_filename(input_path)

    genre_value = (genre_override or "").strip() or merged.get("genre", "").strip()
    merged["genre"] = genre_value or branding.default_genre
    
    # Internal metadata for file naming (not saved to tags)
    merged["_filename_prefix"] = branding.filename_prefix
    
    return merged


def _resolve_cover_image_path(cover_image_path: str | None, branding: BrandingConfig) -> str | None:
    if cover_image_path:
        return cover_image_path
    return branding.cover_image_path


def _validate_key(key: str) -> None:
    """Validate musical key format."""
    if not re.fullmatch(r"^[A-G]([#b])?m?$", key):
        raise ValidationError(
            f"Invalid key format: '{key}'. Use format like 'C#m', 'Bb', or 'A'."
        )


def _load_branding_for_input(input_path: str) -> BrandingConfig:
    configured_path = os.environ.get("AUDIO_WATERMARKER_BRANDING_CONFIG", "").strip()
    input_dir = Path(input_path).parent

    if configured_path:
        return load_branding_config(cwd=input_dir)

    if REPO_BRANDING_CONFIG.exists():
        return load_branding_config(config_path=REPO_BRANDING_CONFIG, cwd=input_dir)

    print(
        "Hint: Repo branding config not found at "
        f"'{REPO_BRANDING_CONFIG}'. Falling back to input-directory branding. "
        f"Copy '{REPO_BRANDING_EXAMPLE}' to '{REPO_BRANDING_CONFIG}' to set repo defaults.",
        file=sys.stderr,
    )
    return load_branding_config(cwd=input_dir)


def run_watermark_command(args: argparse.Namespace) -> int:
    if args.key:
        _validate_key(args.key)
    if args.append_tag and args.repeat_every is not None:
        raise ValidationError("--append-tag cannot be used with --repeat-every.")
    if args.append_tag and args.bpm is None:
        raise ValidationError("--bpm is required when --append-tag is used.")
    if not args.append_tag and args.bpm is not None:
        raise ValidationError("--bpm can only be used with --append-tag.")
    if args.bpm is not None and args.bpm <= 0:
        raise ValidationError("--bpm must be greater than 0.")

    branding = _load_branding_for_input(args.input)
    
    source_metadata = _read_input_metadata_tags(args.input)
    bpm = _get_bpm(args.input, source_metadata)

    default_start_offset = (
        None if args.append_tag else _compute_default_start_offset(args.input, branding, bpm)
    )
    config = _build_config_from_args(args, branding, default_start_offset=default_start_offset)
    
    metadata_tags = _build_final_metadata(
        args.input,
        args.metadata_json,
        branding,
        genre_override=args.genre,
        key_override=args.key,
        bpm=bpm,
        source_metadata=source_metadata,
    )
    result = watermark_file(
        input_path=args.input,
        output_path=args.output,
        config=config,
        output_format=args.output_format or branding.default_output_format,
        overwrite=args.force,
        dry_run=args.dry_run,
        append_tag=args.append_tag,
        bpm=args.bpm,
        metadata_tags=metadata_tags,
        cover_image_path=_resolve_cover_image_path(args.cover_image, branding),
    )

    action = "Previewed" if result.dry_run else "Wrote"
    print(
        f"{action} {len(result.placements_ms)} watermark placement(s) "
        f"for '{result.input_path}' -> '{result.output_path}' ({result.output_format})."
    )
    if result.dry_run and args.append_tag and result.append_tag_start_ms is not None:
        start_seconds = result.append_tag_start_ms / 1000.0
        print(f"Append preview: tag starts at {start_seconds:.3f}s.")
    return EXIT_OK


def run_analyze_command(args: argparse.Namespace) -> int:
    if args.mode == "bpm":
        bpm = estimate_bpm(args.input, min_bpm=args.min_bpm, max_bpm=args.max_bpm)
        print(f"Estimated BPM: {bpm:.2f}")
        return EXIT_OK
    if args.mode == "key":
        key = estimate_key(args.input)
        print(f"Estimated key: {key}")
        return EXIT_OK
    raise ValidationError(f"Unknown analysis mode: {args.mode}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command not in {"watermark", "analyze"}:
        parser.error(f"Unknown command: {args.command}")

    try:
        if args.command == "watermark":
            return run_watermark_command(args)
        return run_analyze_command(args)
    except ValidationError as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return EXIT_VALIDATION_ERROR
    except OutputExistsError as exc:
        print(f"Output error: {exc}", file=sys.stderr)
        return EXIT_VALIDATION_ERROR
    except DependencyError as exc:
        print(f"Dependency error: {exc}", file=sys.stderr)
        return EXIT_DEPENDENCY_ERROR
    except ProcessingError as exc:
        print(f"Processing error: {exc}", file=sys.stderr)
        return EXIT_PROCESSING_ERROR
    except AudioWatermarkerError as exc:
        print(f"Application error: {exc}", file=sys.stderr)
        return EXIT_PROCESSING_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
