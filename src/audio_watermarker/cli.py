from __future__ import annotations

import argparse
import sys

from .config import WatermarkConfig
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
        help="Append the watermark once at the end (with BPM-aligned silence).",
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


def run_watermark_command(args: argparse.Namespace) -> int:
    if args.append_tag and args.repeat_every is not None:
        raise ValidationError("--append-tag cannot be used with --repeat-every.")
    if args.append_tag and args.bpm is None:
        raise ValidationError("--bpm is required when --append-tag is used.")
    if not args.append_tag and args.bpm is not None:
        raise ValidationError("--bpm can only be used with --append-tag.")
    if args.bpm is not None and args.bpm <= 0:
        raise ValidationError("--bpm must be greater than 0.")

    config = _build_config_from_args(args)
    result = watermark_file(
        input_path=args.input,
        output_path=args.output,
        config=config,
        output_format=args.output_format,
        overwrite=args.force,
        dry_run=args.dry_run,
        append_tag=args.append_tag,
        bpm=args.bpm,
    )

    action = "Previewed" if result.dry_run else "Wrote"
    print(
        f"{action} {len(result.placements_ms)} watermark placement(s) "
        f"for '{result.input_path}' -> '{result.output_path}' ({result.output_format})."
    )
    if result.dry_run and args.append_tag and result.append_silence_end_ms is not None:
        start_seconds = result.append_silence_end_ms / 1000.0
        print(
            "Append preview: silence gap ends at "
            f"{start_seconds:.3f}s; tag starts at {start_seconds:.3f}s."
        )
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command != "watermark":
        parser.error(f"Unknown command: {args.command}")

    try:
        return run_watermark_command(args)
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
