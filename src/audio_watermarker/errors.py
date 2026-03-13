from __future__ import annotations


class AudioWatermarkerError(Exception):
    """Base exception for application-level failures."""


class ValidationError(AudioWatermarkerError):
    """Raised when user input or configuration is invalid."""


class DependencyError(AudioWatermarkerError):
    """Raised when required runtime dependencies are missing."""


class ProcessingError(AudioWatermarkerError):
    """Raised when audio processing fails."""


class OutputExistsError(AudioWatermarkerError):
    """Raised when an output file already exists and overwrite was not requested."""

