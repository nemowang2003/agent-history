from __future__ import annotations

from collections.abc import Sequence

from agent_history.claude import (
    build_claude_resume_command,
    delete_claude_session,
    list_claude_sessions,
    load_claude_messages,
)
from agent_history.codex import (
    build_codex_resume_command,
    delete_codex_session,
    list_codex_sessions,
    load_codex_messages,
)
from agent_history.models import HomeSpec, LoadResult, MessageItem, SessionRecord


def load_all_sessions(
    homes: Sequence[HomeSpec],
    *,
    include_archived: bool = False,
) -> LoadResult:
    """Load sessions across all configured Codex and Claude homes sorted by recency."""
    result = LoadResult()
    for home in homes:
        if home.agent == "codex":
            sessions, warnings = list_codex_sessions(home, include_archived=include_archived)
        else:
            sessions, warnings = list_claude_sessions(home)
        result.sessions.extend(sessions)
        result.warnings.extend(warnings)
    result.sessions.sort(key=lambda item: item.updated_at, reverse=True)
    return result


def load_session_messages(session: SessionRecord, *, max_messages: int = 200) -> list[MessageItem]:
    if session.agent == "codex":
        return load_codex_messages(session, max_messages=max_messages)
    return load_claude_messages(session, max_messages=max_messages)


def delete_session(session: SessionRecord) -> tuple[bool, str]:
    if session.agent == "codex":
        return delete_codex_session(session)
    return delete_claude_session(session)


def build_resume_command(session: SessionRecord) -> tuple[list[str], dict[str, str]]:
    if session.agent == "codex":
        return build_codex_resume_command(session)
    return build_claude_resume_command(session)
