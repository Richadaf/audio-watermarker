# audio-watermarker

`audio-watermarker` is a local-first command-line tool for embedding repeated spoken watermarks into audio files.

It supports either:
- a prerecorded voice tag (`--voice-tag`)
- generated speech fallback (`--tag-text` + optional TTS extras)

## Features

- Repeat spoken tags at configurable intervals
- Relative loudness targeting based on local RMS
- Configurable fade in/out for tag smoothing
- Optional stereo panning (`none`, `left`, `right`)
- Dry-run mode for placement preview (`--dry-run`)
- Auto analysis commands for BPM/key detection (`analyze bpm`, `analyze key`)
- Metadata auto-merge from input tags + configurable preview branding
- Optional MP3 cover-art embedding via `--cover-image`
- Explicit output format handling with overwrite protection
- Predictable CLI exit codes for automation

## Prerequisites

- Python 3.10+
- `ffmpeg` on `PATH` for non-WAV input/output formats
- Optional:
  - Offline TTS fallback: `pip install "audio-watermarker[tts]"`
  - Online TTS fallback via Google TTS: `pip install "audio-watermarker[tts-online]"`

## Installation

From source:

```bash
pip install .
```

With optional extras:

```bash
pip install ".[tts,test]"
```

## Usage

Show help:

```bash
audio-watermarker --help
audio-watermarker watermark --help
audio-watermarker analyze --help
```

Use a prerecorded voice tag:

```bash
audio-watermarker watermark input.mp3 \
  --voice-tag tag.wav \
  --output tagged.mp3
```

Use generated speech:

```bash
audio-watermarker watermark input.wav \
  --tag-text "Demo copy" \
  --repeat-every 12 \
  --relative-db -24 \
  --output tagged.wav
```

Preview placements only:

```bash
audio-watermarker watermark input.mp3 \
  --voice-tag tag.wav \
  --dry-run
```

Embed a specific cover image into MP3 metadata:

```bash
audio-watermarker watermark input.mp3 \
  --voice-tag tag.wav \
  --cover-image artwork.jpg \
  --output tagged.mp3
```

Use private local branding and runtime defaults without committing them:

1. Copy `branding.example.json` to `branding.local.json` in the project root
2. Fill in your own artist, album, and optional runtime defaults such as `voice_tag_path`, `relative_db`, `repeat_every_seconds`, and `start_offset_ratio`
3. The CLI prefers the project-root `branding.local.json`; if missing, it falls back to an input-directory `branding.local.json`
4. Optionally point to a different file with `AUDIO_WATERMARKER_BRANDING_CONFIG`
5. Use env vars like `AUDIO_WATERMARKER_COVER_IMAGE` to override asset paths per machine

Detect BPM and key:

```bash
audio-watermarker analyze bpm input.mp3
audio-watermarker analyze key input.mp3
```

## Exit Codes

- `0`: success
- `2`: validation or argument errors
- `3`: processing/export failures
- `4`: missing runtime dependency (for example `ffmpeg` or TTS engine)

## Development

Install dev dependencies:

```bash
pip install ".[test]"
```

Run tests:

```bash
pytest -q
```

## Limitations

- Final codec support depends on the local `ffmpeg` build.
- Cover image embedding currently supports MP3 output only.
- Generated speech quality depends on the selected engine and host setup.
- `gTTS` typically requires network connectivity.

## License

This project uses the MIT License (`LICENSE`) to keep adoption and contribution friction low in open-source and commercial environments.
