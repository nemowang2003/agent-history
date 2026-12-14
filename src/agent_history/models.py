from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

AgentKind = Literal["codex", "claude"]


@dataclass(frozen=True, slots=True)
class HomeSpec:
    """A single isolated Codex or Claude home directory."""

    agent: AgentKind
    name: str
    path: Path
    command: str | None = None
    env: tuple[tuple[str, str], ...] = ()

    @property
    def tag(self) -> str:
        return f"{self.agent}/{self.name}"


@dataclass(frozen=True, slots=True)
class MessageItem:
    """A single rendered message in a session preview."""

    role: Literal["user", "assistant"]
    text: str
    timestamp: str = ""


@dataclass(frozen=True, slots=True)
class SessionRecord:
    """Unified metadata for a Codex or Claude conversation session."""

    agent: AgentKind
    home_name: str
    home_path: Path
    session_id: str
    title: str
    cwd: str
    updated_at: float
    created_at: float = 0.0
    git_branch: str = ""
    model: str = ""
    archived: bool = False
    preview: str = ""
    source_path: Path | None = None
    home_command: str | None = None
    home_env: tuple[tuple[str, str], ...] = ()

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.agent, str(self.home_path), self.session_id)

    @property
    def tag(self) -> str:
        return f"{self.agent}/{self.home_name}"

    @property
    def short_id(self) -> str:
        return self.session_id[:8]

    @property
    def display_cwd(self) -> str:
        if not self.cwd:
            return ""
        home_str = str(Path.home())
        if self.cwd == home_str:
            return "~"
        if self.cwd.startswith(home_str + "/"):
            return "~" + self.cwd[len(home_str) :]
        return self.cwd

    def format_relative_time(self, now: float | None = None) -> str:
        if self.updated_at <= 0:
            return "unknown"
        current = now if now is not None else datetime.now().timestamp()
        delta = max(0.0, current - self.updated_at)
        if delta < 60:
            return "just now"
        if delta < 3600:
            return f"{int(delta // 60)}m ago"
        if delta < 86400:
            return f"{int(delta // 3600)}h ago"
        if delta < 86400 * 14:
            return f"{int(delta // 86400)}d ago"
        return datetime.fromtimestamp(self.updated_at).strftime("%Y-%m-%d")

    def format_timestamp(self) -> str:
        if self.updated_at <= 0:
            return "unknown"
        return datetime.fromtimestamp(self.updated_at).strftime("%Y-%m-%d %H:%M")


@dataclass(frozen=True, slots=True)
class ResumeAction:
    """Returned when the user exits the TUI to resume a session."""

    session: SessionRecord


@dataclass(slots=True)
class LoadResult:
    """Result of loading sessions across all configured homes."""

    sessions: list[SessionRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
