"""Errors that are safe to print. Messages must not contain secrets."""

from __future__ import annotations


class RadarError(Exception):
    """A failure the CLI can show to the operator."""


class ConfigError(RadarError):
    """The config file is missing or invalid."""


class SourceError(RadarError):
    """A post source failed."""


class ExtractorError(RadarError):
    """The extractor failed."""


class RetryableError(RadarError):
    """A transient failure. `retry_after` is seconds to wait, when known."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        feedback: str | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.feedback = feedback


def redact(text: str, secrets: list[str], *, limit: int = 180) -> str:
    """Drop secret values and clamp length so logs stay safe and short."""
    cleaned = " ".join(text.split())
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "***")
    if len(cleaned) > limit:
        return cleaned[:limit] + "..."
    return cleaned
