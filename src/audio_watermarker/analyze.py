from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from pydub import AudioSegment

from .errors import ProcessingError, ValidationError


_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_KRUMHANSL_MAJOR = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64
)
_KRUMHANSL_MINOR = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64
)


def _load_mono_samples(path: str | Path, target_sample_rate: int = 22050) -> tuple[np.ndarray, int]:
    input_path = Path(path)
    if not input_path.exists() or not input_path.is_file():
        raise ValidationError(f"Input file does not exist: {input_path}")

    try:
        segment = AudioSegment.from_file(input_path)
    except Exception as exc:  # pragma: no cover - backend decoding issue
        raise ProcessingError(f"Unable to read input audio for analysis: {exc}") from exc

    segment = segment.set_channels(1).set_frame_rate(target_sample_rate)
    raw = np.array(segment.get_array_of_samples(), dtype=np.float32)
    if raw.size == 0:
        raise ValidationError("Input audio is empty and cannot be analyzed.")

    scale = float(1 << (8 * segment.sample_width - 1))
    if scale <= 0:
        raise ProcessingError("Invalid sample width while loading audio.")
    samples = raw / scale
    return samples, segment.frame_rate


def estimate_bpm(path: str | Path, min_bpm: int = 70, max_bpm: int = 200) -> float:
    if min_bpm <= 0 or max_bpm <= 0:
        raise ValidationError("BPM range must be greater than 0.")
    if min_bpm >= max_bpm:
        raise ValidationError("min_bpm must be smaller than max_bpm.")

    samples, sample_rate = _load_mono_samples(path)
    if samples.size < sample_rate * 2:
        raise ValidationError("Audio is too short for reliable BPM detection.")

    frame_size = 1024
    hop_size = 512
    usable = (samples.size - frame_size) // hop_size
    if usable <= 10:
        raise ValidationError("Audio is too short for reliable BPM detection.")

    energies = np.empty(usable, dtype=np.float64)
    for idx in range(usable):
        start = idx * hop_size
        window = samples[start : start + frame_size]
        energies[idx] = float(np.sum(window * window))

    onset = np.maximum(0.0, np.diff(energies))
    onset = onset - np.mean(onset)
    if np.allclose(onset, 0.0):
        raise ValidationError("Could not detect rhythmic onsets for BPM estimation.")

    autocorr = np.correlate(onset, onset, mode="full")[onset.size - 1 :]
    frames_per_second = sample_rate / hop_size
    min_lag = max(1, int(frames_per_second * 60.0 / max_bpm))
    max_lag = max(min_lag + 1, int(frames_per_second * 60.0 / min_bpm))
    max_lag = min(max_lag, autocorr.size - 1)
    if min_lag >= max_lag:
        raise ValidationError("Audio length is insufficient for BPM range analysis.")

    local = autocorr[min_lag:max_lag]
    if local.size == 0:
        raise ValidationError("Unable to evaluate BPM candidates.")
    best_lag = min_lag + int(np.argmax(local))
    bpm = 60.0 * frames_per_second / best_lag
    return float(bpm)


def estimate_key(path: str | Path) -> str:
    samples, sample_rate = _load_mono_samples(path, target_sample_rate=44100)
    if samples.size < sample_rate:
        raise ValidationError("Audio is too short for reliable key detection.")

    frame_size = 4096
    hop_size = 2048
    if samples.size <= frame_size:
        raise ValidationError("Audio is too short for reliable key detection.")

    pitch_class_energy = np.zeros(12, dtype=np.float64)
    window = np.hanning(frame_size)
    freq_bins = np.fft.rfftfreq(frame_size, d=1.0 / sample_rate)

    for start in range(0, samples.size - frame_size, hop_size):
        frame = samples[start : start + frame_size] * window
        spectrum = np.abs(np.fft.rfft(frame))
        for idx, freq in enumerate(freq_bins):
            if freq < 27.5 or freq > 4200.0:
                continue
            midi = 69.0 + 12.0 * math.log2(freq / 440.0)
            pitch_class = int(round(midi)) % 12
            pitch_class_energy[pitch_class] += spectrum[idx]

    total = float(np.sum(pitch_class_energy))
    if total <= 0:
        raise ValidationError("Unable to detect tonal content for key estimation.")
    chroma = pitch_class_energy / total

    best_score = -1.0
    best_label = "Unknown"
    for root_idx in range(12):
        major_profile = np.roll(_KRUMHANSL_MAJOR, root_idx)
        minor_profile = np.roll(_KRUMHANSL_MINOR, root_idx)
        major_score = float(np.dot(chroma, major_profile))
        minor_score = float(np.dot(chroma, minor_profile))
        if major_score > best_score:
            best_score = major_score
            best_label = f"{_NOTE_NAMES[root_idx]} major"
        if minor_score > best_score:
            best_score = minor_score
            best_label = f"{_NOTE_NAMES[root_idx]} minor"
    return best_label
