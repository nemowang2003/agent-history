from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from agent_history.models import HomeSpec, MessageItem, SessionRecord

_XML_WRAPPER_RE = re.compile(r"<[^>]+>")


def _clean_single_line(text: str, limit: int = 160) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) > limit:
        return collapsed[: limit - 1] + "…"
    return collapsed


def _parse_iso_timestamp(raw: object) -> float:
    if not isinstance(raw, str) or not raw:
        return 0.0
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _extract_claude_text(content: object, *, include_tool_summary: bool = False) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    text_parts: list[str] = []
    tool_names: list[str] = []
    for block in content:
        if isinstance(block, str):
            stripped = block.strip()
            if stripped:
                text_parts.append(stripped)
        elif isinstance(block, dict):
            btype = block.get("type")
            if btype == "text":
                val = block.get("text")
                if isinstance(val, str) and val.strip():
                    text_parts.append(val.strip())
            elif btype == "tool_use" and include_tool_summary:
                name = block.get("name")
                if isinstance(name, str) and name:
                    tool_names.append(name)
    if text_parts:
        return "\n".join(text_parts).strip()
    if tool_names:
        return ", ".join(f"[tool: {name}]" for name in tool_names)
    return ""


def _is_command_noise(text: str) -> bool:
    stripped = text.lstrip()
    return (
        stripped.startswith("<local-command-")
        or stripped.startswith("<command-name>")
        or stripped.startswith("<command-message>")
    )


def _decode_project_dir_name(encoded: str) -> str:
    # Fallback only when no `cwd` field appears in the JSONL entries.
    if encoded.startswith("-"):
        return "/" + encoded[1:].replace("-", "/")
    return encoded


def _scan_claude_jsonl_metadata(home: HomeSpec, path: Path) -> SessionRecord | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    if stat.st_size == 0:
        return None

    session_id = path.stem
    cwd = ""
    git_branch = ""
    model = ""
    custom_title = ""
    first_user = ""
    fallback_user = ""
    created_at = 0.0
    updated_at = 0.0

    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue

                if isinstance(obj.get("sessionId"), str) and obj["sessionId"]:
                    session_id = obj["sessionId"]
                if not cwd and isinstance(obj.get("cwd"), str) and obj["cwd"]:
                    cwd = obj["cwd"]
                if not git_branch and isinstance(obj.get("gitBranch"), str) and obj["gitBranch"]:
                    git_branch = obj["gitBranch"]

                ts = _parse_iso_timestamp(obj.get("timestamp"))
                if ts > 0:
                    if created_at == 0.0 or ts < created_at:
                        created_at = ts
                    if ts > updated_at:
                        updated_at = ts

                entry_type = obj.get("type")
                if entry_type == "custom-title":
                    ct = obj.get("customTitle")
                    if isinstance(ct, str) and ct.strip():
                        custom_title = ct.strip()
                elif isinstance(obj.get("customTitle"), str) and obj["customTitle"].strip():
                    custom_title = obj["customTitle"].strip()

                if obj.get("isSidechain") or obj.get("isMeta"):
                    continue

                if entry_type == "user" and not first_user:
                    message = obj.get("message")
                    if isinstance(message, dict):
                        text = _extract_claude_text(message.get("content"))
                        if text:
                            if not _is_command_noise(text):
                                first_user = text
                            elif not fallback_user:
                                fallback_user = _XML_WRAPPER_RE.sub(" ", text).strip()
                elif entry_type == "assistant" and not model:
                    message = obj.get("message")
                    if isinstance(message, dict) and isinstance(message.get("model"), str):
                        model = message["model"]
    except OSError:
        return None

    chosen_title = _clean_single_line(custom_title or first_user or fallback_user or session_id[:8])
    return SessionRecord(
        agent="claude",
        home_name=home.name,
        home_path=home.path,
        session_id=session_id,
        title=chosen_title,
        cwd=cwd or _decode_project_dir_name(path.parent.name),
        updated_at=updated_at or stat.st_mtime,
        created_at=created_at or stat.st_mtime,
        git_branch=git_branch,
        model=model,
        preview=_clean_single_line(first_user or fallback_user or custom_title, limit=240),
        source_path=path,
        home_command=home.command,
        home_env=home.env,
    )


def list_claude_sessions(home: HomeSpec) -> tuple[list[SessionRecord], list[str]]:
    """List Claude Code sessions under `$CLAUDE_CONFIG_DIR/projects/*/*.jsonl`."""
    warnings: list[str] = []
    projects_dir = home.path / "projects"
    if not projects_dir.is_dir():
        return [], warnings

    sessions: list[SessionRecord] = []
    for project_dir in sorted(projects_dir.iterdir()):
        if not project_dir.is_dir():
            continue
        for jsonl_path in sorted(project_dir.glob("*.jsonl")):
            if jsonl_path.name.startswith("agent-"):
                continue
            record = _scan_claude_jsonl_metadata(home, jsonl_path)
            if record is not None:
                sessions.append(record)

    sessions.sort(key=lambda item: item.updated_at, reverse=True)
    return sessions, warnings


def load_claude_messages(session: SessionRecord, *, max_messages: int = 200) -> list[MessageItem]:
    """Load main-thread user and assistant messages from a Claude JSONL transcript."""
    path = session.source_path
    if path is None or not path.is_file():
        return []
    messages: list[MessageItem] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("isSidechain") or obj.get("isMeta"):
                    continue
                entry_type = obj.get("type")
                if entry_type not in ("user", "assistant"):
                    continue
                message = obj.get("message")
                if not isinstance(message, dict):
                    continue
                text = _extract_claude_text(
                    message.get("content"),
                    include_tool_summary=(entry_type == "assistant"),
                )
                if not text:
                    continue
                if entry_type == "user" and _is_command_noise(text):
                    continue
                ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else ""
                messages.append(MessageItem(role=entry_type, text=text, timestamp=ts))
    except OSError:
        return []

    if len(messages) > max_messages:
        return messages[-max_messages:]
    return messages


def _claude_env(session: SessionRecord) -> dict[str, str]:
    env = dict(os.environ)
    env.update(dict(session.home_env))
    env["CLAUDE_CONFIG_DIR"] = str(session.home_path)
    return env


def build_claude_resume_command(session: SessionRecord) -> tuple[list[str], dict[str, str]]:
    cmd = session.home_command or "claude"
    return [cmd, "--resume", session.session_id], _claude_env(session)


def delete_claude_session(session: SessionRecord) -> tuple[bool, str]:
    """Delete a Claude session transcript and its associated local artifact files."""
    path = session.source_path
    if path is None or not path.exists():
        return False, f"Transcript not found: {path}"

    removed: list[str] = []
    try:
        path.unlink()
        removed.append(path.name)

        sibling_dir = path.parent / path.stem
        if sibling_dir.is_dir():
            shutil.rmtree(sibling_dir)
            removed.append(f"{sibling_dir.name}/")

        session_env_dir = session.home_path / "session-env" / session.session_id
        if session_env_dir.is_dir():
            shutil.rmtree(session_env_dir)
            removed.append("session-env")

        session_meta = session.home_path / "sessions" / f"{session.session_id}.json"
        if session_meta.is_file():
            session_meta.unlink()
            removed.append("sessions/*.json")
    except OSError as exc:
        return False, f"Failed to delete Claude session: {exc}"

    return True, f"Deleted {session.tag} session {session.short_id} ({', '.join(removed)})"
