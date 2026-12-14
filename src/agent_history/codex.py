from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from agent_history.models import HomeSpec, MessageItem, SessionRecord

try:
    from compression import zstd as _zstd
except ImportError:  # pragma: no cover - Python 3.14 ships compression.zstd
    _zstd = None


_BOILERPLATE_PREFIXES = (
    "# AGENTS.md instructions",
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "<INSTRUCTIONS>",
)


def _clean_single_line(text: str, limit: int = 160) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) > limit:
        return collapsed[: limit - 1] + "…"
    return collapsed


def _is_boilerplate_user_text(text: str) -> bool:
    stripped = text.lstrip()
    return any(stripped.startswith(prefix) for prefix in _BOILERPLATE_PREFIXES)


def _open_jsonl_lines(path: Path) -> Iterator[str]:
    if path.suffix == ".zst" and _zstd is not None:
        with _zstd.open(path, mode="rt", encoding="utf-8", errors="replace") as handle:
            yield from handle
        return
    with path.open(encoding="utf-8", errors="replace") as handle:
        yield from handle


def _parse_iso_timestamp(raw: object) -> float:
    if not isinstance(raw, str) or not raw:
        return 0.0
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _extract_codex_content(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, str):
            text = item.strip()
            if text:
                parts.append(text)
        elif isinstance(item, dict):
            item_type = item.get("type")
            if item_type in ("input_text", "output_text", "text", None):
                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
    return "\n".join(parts).strip()


def _normalize_unix_timestamp(value: object) -> float:
    if not isinstance(value, (int, float)) or value <= 0:
        return 0.0
    # Guard against millisecond timestamps if present.
    if value > 10_000_000_000:
        return float(value) / 1000.0
    return float(value)


def list_codex_sessions(
    home: HomeSpec,
    *,
    include_archived: bool = False,
) -> tuple[list[SessionRecord], list[str]]:
    """List Codex sessions for a single home from state_5.sqlite (or sessions/*.jsonl)."""
    warnings: list[str] = []
    db_path = home.path / "state_5.sqlite"
    if db_path.is_file():
        return _list_codex_from_sqlite(home, db_path, include_archived=include_archived)
    sessions_dir = home.path / "sessions"
    if sessions_dir.is_dir():
        return _list_codex_from_rollouts(home, sessions_dir), warnings
    return [], warnings


def _list_codex_from_sqlite(
    home: HomeSpec,
    db_path: Path,
    *,
    include_archived: bool,
) -> tuple[list[SessionRecord], list[str]]:
    sessions: list[SessionRecord] = []
    warnings: list[str] = []
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        columns = {row[1] for row in conn.execute("PRAGMA table_info(threads)")}
        if not columns or "id" not in columns:
            return [], warnings

        wanted = [
            col
            for col in (
                "id",
                "rollout_path",
                "created_at",
                "updated_at",
                "cwd",
                "title",
                "archived",
                "git_branch",
                "first_user_message",
                "model",
                "preview",
                "name",
            )
            if col in columns
        ]
        where = "" if (include_archived or "archived" not in columns) else "WHERE archived = 0"
        order = "ORDER BY updated_at DESC" if "updated_at" in columns else ""
        query = f"SELECT {', '.join(wanted)} FROM threads {where} {order}"
        for row in conn.execute(query):
            row_dict = dict(row)
            session_id = str(row_dict.get("id") or "").strip()
            if not session_id:
                continue
            raw_rollout = row_dict.get("rollout_path")
            rollout_path = (
                Path(raw_rollout) if isinstance(raw_rollout, str) and raw_rollout else None
            )
            name_val = str(row_dict.get("name") or "").strip()
            title_val = str(row_dict.get("title") or "").strip()
            first_msg = str(row_dict.get("first_user_message") or "").strip()
            preview_val = str(row_dict.get("preview") or "").strip()
            chosen_title = _clean_single_line(
                name_val or title_val or first_msg or preview_val or session_id[:8]
            )
            preview = _clean_single_line(preview_val or first_msg or title_val, limit=240)
            sessions.append(
                SessionRecord(
                    agent="codex",
                    home_name=home.name,
                    home_path=home.path,
                    session_id=session_id,
                    title=chosen_title,
                    cwd=str(row_dict.get("cwd") or ""),
                    updated_at=_normalize_unix_timestamp(row_dict.get("updated_at")),
                    created_at=_normalize_unix_timestamp(row_dict.get("created_at")),
                    git_branch=str(row_dict.get("git_branch") or ""),
                    model=str(row_dict.get("model") or ""),
                    archived=bool(row_dict.get("archived")),
                    preview=preview,
                    source_path=rollout_path,
                    home_command=home.command,
                    home_env=home.env,
                )
            )
    except sqlite3.Error as exc:
        warnings.append(f"{home.tag}: failed to read {db_path.name}: {exc}")
    finally:
        if conn is not None:
            conn.close()
    return sessions, warnings


_UUID_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)


def _list_codex_from_rollouts(home: HomeSpec, sessions_dir: Path) -> list[SessionRecord]:
    records: list[SessionRecord] = []
    files = list(sessions_dir.rglob("*.jsonl")) + list(sessions_dir.rglob("*.jsonl.zst"))
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        session_id = ""
        cwd = ""
        branch = ""
        first_user = ""
        created_at = 0.0
        try:
            for idx, line in enumerate(_open_jsonl_lines(path)):
                if idx > 80 and session_id and first_user:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                obj_type = obj.get("type")
                payload = obj.get("payload")
                if obj_type == "session_meta" and isinstance(payload, dict):
                    if isinstance(payload.get("id"), str):
                        session_id = payload["id"]
                    if isinstance(payload.get("cwd"), str):
                        cwd = payload["cwd"]
                    if isinstance(payload.get("timestamp"), str):
                        created_at = _parse_iso_timestamp(payload["timestamp"])
                    git_info = payload.get("git")
                    if isinstance(git_info, dict) and isinstance(git_info.get("branch"), str):
                        branch = git_info["branch"]
                elif (
                    not first_user
                    and obj_type == "response_item"
                    and isinstance(payload, dict)
                    and payload.get("type") == "message"
                    and payload.get("role") == "user"
                ):
                    text = _extract_codex_content(payload.get("content"))
                    if text and not _is_boilerplate_user_text(text):
                        first_user = text
        except OSError:
            continue
        if not session_id:
            match = _UUID_RE.search(path.name)
            session_id = match.group(1) if match else path.stem
        records.append(
            SessionRecord(
                agent="codex",
                home_name=home.name,
                home_path=home.path,
                session_id=session_id,
                title=_clean_single_line(first_user or session_id[:8]),
                cwd=cwd,
                updated_at=stat.st_mtime,
                created_at=created_at or stat.st_mtime,
                git_branch=branch,
                preview=_clean_single_line(first_user, limit=240),
                source_path=path,
                home_command=home.command,
                home_env=home.env,
            )
        )
    records.sort(key=lambda item: item.updated_at, reverse=True)
    return records


def load_codex_messages(session: SessionRecord, *, max_messages: int = 200) -> list[MessageItem]:
    """Load user/assistant conversation messages from a Codex rollout file."""
    path = session.source_path
    if path is None or not path.is_file():
        return []
    messages: list[MessageItem] = []
    fallback_messages: list[MessageItem] = []
    try:
        for line in _open_jsonl_lines(path):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            obj_type = obj.get("type")
            payload = obj.get("payload")
            ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else ""
            if obj_type == "response_item" and isinstance(payload, dict):
                if payload.get("type") == "message" and payload.get("role") in (
                    "user",
                    "assistant",
                ):
                    role = payload["role"]
                    text = _extract_codex_content(payload.get("content"))
                    if not text:
                        continue
                    if role == "user" and _is_boilerplate_user_text(text):
                        continue
                    messages.append(MessageItem(role=role, text=text, timestamp=ts))
            elif obj_type == "event_msg" and isinstance(payload, dict):
                ev_type = payload.get("type")
                if ev_type == "user_message" and isinstance(payload.get("message"), str):
                    text = payload["message"].strip()
                    if text:
                        fallback_messages.append(MessageItem(role="user", text=text, timestamp=ts))
                elif ev_type == "agent_message" and isinstance(payload.get("message"), str):
                    text = payload["message"].strip()
                    if text:
                        fallback_messages.append(
                            MessageItem(role="assistant", text=text, timestamp=ts)
                        )
    except OSError:
        return []

    chosen = messages if messages else fallback_messages
    if len(chosen) > max_messages:
        return chosen[-max_messages:]
    return chosen


def _codex_env(session: SessionRecord) -> dict[str, str]:
    env = dict(os.environ)
    env.update(dict(session.home_env))
    env["CODEX_HOME"] = str(session.home_path)
    return env


def build_codex_resume_command(session: SessionRecord) -> tuple[list[str], dict[str, str]]:
    cmd = session.home_command or "codex"
    return [cmd, "resume", session.session_id], _codex_env(session)


def delete_codex_session(session: SessionRecord) -> tuple[bool, str]:
    """Delete a single Codex session using the home's native `codex delete --force`."""
    cmd = session.home_command or "codex"
    argv = [cmd, "delete", "--force", session.session_id]
    try:
        result = subprocess.run(
            argv,
            env=_codex_env(session),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except OSError as exc:
        return False, f"Failed to execute {cmd}: {exc}"
    except subprocess.TimeoutExpired:
        return False, f"{cmd} delete timed out"

    if result.returncode == 0:
        return True, f"Deleted {session.tag} session {session.short_id}"
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    reason = detail[0] if detail else f"exit status {result.returncode}"
    return False, f"{cmd} delete failed: {reason}"
