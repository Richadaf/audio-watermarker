from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .analyze import estimate_bpm, estimate_key
from .config import BrandingConfig, WatermarkConfig, load_branding_config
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
        default="Audio watermark",
        help="Text used when generating speech fallback.",
    )
    watermark_parser.add_argument(
        "--tts-engine",
        choices=["auto", "pyttsx3", "gtts"],
        default="auto",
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
        default=-22.0,
        metavar="DB",
        help="Watermark loudness relative to local audio loudness in dB. Default: -22.",
    )
    watermark_parser.add_argument(
        "--window-seconds",
        type=float,
        default=4.0,
        metavar="SECONDS",
        help="Window size used for local RMS loudness estimation. Default: 4.",
    )
    watermark_parser.add_argument("--fade-in-ms", type=int, default=100, metavar="MS")
    watermark_parser.add_argument("--fade-out-ms", type=int, default=180, metavar="MS")
    watermark_parser.add_argument(
        "--pan",
        choices=["none", "left", "right"],
        default="left",
        help="Stereo panning strategy for watermark tag. Default: left.",
    )
    watermark_parser.add_argument(
        "--pan-attenuation-db",
        type=float,
        default=-12.0,
        metavar="DB",
        help="Opposite-channel attenuation when panning left/right. Default: -12.",
    )
    watermark_parser.add_argument(
        "--start-offset",
        type=float,
        default=3.0,
        metavar="SECONDS",
        help="Delay before first watermark placement. Default: 3.",
    )
    watermark_parser.add_argument(
        "--end-padding",
        type=float,
        default=2.0,
        metavar="SECONDS",
        help="Keep this amount of silence at the end without watermark placement. Default: 2.",
    )
    watermark_parser.add_argument(
        "--bitrate",
        default="320k",
        help="Output bitrate for MP3 exports. Default: 320k.",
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


def _build_config_from_args(args: argparse.Namespace) -> WatermarkConfig:
    return WatermarkConfig(
        voice_tag_path=args.voice_tag,
        tag_text=args.tag_text,
        tts_engine=args.tts_engine,
        repeat_every_seconds=10.0 if args.repeat_every is None else args.repeat_every,
        relative_db=args.relative_db,
        window_for_rms_seconds=args.window_seconds,
        fade_in_ms=args.fade_in_ms,
        fade_out_ms=args.fade_out_ms,
        pan_side=args.pan,
        pan_attenuation_db=args.pan_attenuation_db,
        start_offset_seconds=args.start_offset,
        end_padding_seconds=args.end_padding,
        bitrate=args.bitrate,
    )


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


def _build_sales_metadata(input_path: str, branding: BrandingConfig) -> dict[str, str]:
    source_metadata = _read_input_metadata_tags(input_path)
    merged = dict(source_metadata)

    title = _title_from_input_filename(input_path)
    bpm = _extract_bpm_from_filename(input_path) or source_metadata.get("bpm", "").strip()
    if not bpm:
        try:
            bpm = f"{int(round(estimate_bpm(input_path)))}"
        except AudioWatermarkerError:
            bpm = ""
        except Exception:
            bpm = ""

    detected_key = source_metadata.get("key", "").strip() or source_metadata.get("initial_key", "").strip()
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
    if bpm.strip():
        merged["bpm"] = bpm
    if detected_key.strip():
        merged["key"] = detected_key
        merged["initial_key"] = detected_key
    return merged


def _build_final_metadata(
    input_path: str,
    metadata_json_path: str | None,
    branding: BrandingConfig,
    genre_override: str | None = None,
) -> dict[str, str]:
    merged = _build_sales_metadata(input_path, branding)
    extra = _load_metadata_tags(metadata_json_path) or {}
    merged.update(extra)

    # Re-apply required branding fields after user metadata overrides.
    merged["artist"] = branding.artist
    merged["album_artist"] = branding.album_artist
    merged["album"] = branding.album
    merged["year"] = branding.year
    merged["date"] = branding.date
    merged["comment"] = branding.comment

    bpm = _extract_bpm_from_filename(input_path)
    if bpm:
        merged["bpm"] = bpm
    if not merged.get("title", "").strip():
        merged["title"] = _title_from_input_filename(input_path)

    genre_value = (genre_override or "").strip() or merged.get("genre", "").strip()
    merged["genre"] = genre_value or branding.default_genre
    return merged


def _resolve_cover_image_path(cover_image_path: str | None, branding: BrandingConfig) -> str | None:
    if cover_image_path:
        return cover_image_path
    return branding.cover_image_path


def run_watermark_command(args: argparse.Namespace) -> int:
    if args.append_tag and args.repeat_every is not None:
        raise ValidationError("--append-tag cannot be used with --repeat-every.")
    if args.append_tag and args.bpm is None:
        raise ValidationError("--bpm is required when --append-tag is used.")
    if not args.append_tag and args.bpm is not None:
        raise ValidationError("--bpm can only be used with --append-tag.")
    if args.bpm is not None and args.bpm <= 0:
        raise ValidationError("--bpm must be greater than 0.")

    branding = load_branding_config()
    config = _build_config_from_args(args)
    metadata_tags = _build_final_metadata(args.input, args.metadata_json, branding)
    result = watermark_file(
        input_path=args.input,
        output_path=args.output,
        config=config,
        output_format=args.output_format,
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
