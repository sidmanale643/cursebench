"""Shared records used by provider parsers and the benchmark."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

UNKNOWN_MODEL = "unknown"


@dataclass(frozen=True, slots=True)
class UserMessage:
    harness: str
    model: str
    session_id: str
    message_id: str
    text: str
    source_path: str
    occurred_at: float | None = None


@dataclass(slots=True)
class AdapterResult:
    harness: str
    roots: list[str] = field(default_factory=list)
    discovered_sessions: int = 0
    parsed_sessions: int = 0
    failed_sessions: int = 0
    messages: list[UserMessage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def warn(self, message: str) -> None:
        if len(self.warnings) < 20:
            self.warnings.append(message)


@dataclass(frozen=True, slots=True)
class TermMatch:
    term: str
    category: str
    start: int
    end: int
    directed: bool
    reason: str | None


@dataclass(frozen=True, slots=True)
class Finding:
    message: UserMessage
    matches: tuple[TermMatch, ...]
    excerpt: str

    @property
    def lexical_hits(self) -> int:
        return len(self.matches)

    @property
    def directed_hits(self) -> int:
        return sum(match.directed for match in self.matches)


def display_path(path: Path) -> str:
    try:
        resolved = str(path.expanduser().resolve())
        home = str(Path.home())
        return (
            "~" + resolved[len(home) :]
            if resolved == home or resolved.startswith(home + "/")
            else resolved
        )
    except OSError:
        return str(path)
