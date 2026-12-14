from __future__ import annotations

import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
from agent_history.models import HomeSpec


class BackendTests(unittest.TestCase):
    def test_codex_sqlite_messages_resume_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            codex_home = Path(tmp) / ".codex-wcy"
            codex_home.mkdir()
            rollout = codex_home / "rollout-1.jsonl"
            rollout.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "response_item",
                                "timestamp": "2026-12-14T10:00:00Z",
                                "payload": {
                                    "type": "message",
                                    "role": "user",
                                    "content": [
                                        {
                                            "type": "input_text",
                                            "text": "<environment_context>...</environment_context>",
                                        }
                                    ],
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "type": "response_item",
                                "timestamp": "2026-12-14T10:00:01Z",
                                "payload": {
                                    "type": "message",
                                    "role": "user",
                                    "content": [{"type": "input_text", "text": "Fix the bug"}],
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "type": "response_item",
                                "timestamp": "2026-12-14T10:00:05Z",
                                "payload": {
                                    "type": "message",
                                    "role": "assistant",
                                    "content": [{"type": "output_text", "text": "Done!"}],
                                },
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            db = codex_home / "state_5.sqlite"
            conn = sqlite3.connect(db)
            conn.execute(
                """
                CREATE TABLE threads (
                    id TEXT PRIMARY KEY,
                    rollout_path TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    cwd TEXT NOT NULL,
                    title TEXT NOT NULL,
                    archived INTEGER NOT NULL DEFAULT 0,
                    git_branch TEXT,
                    first_user_message TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "11111111-2222-3333-4444-555555555555",
                    str(rollout),
                    1700000000,
                    1700000100,
                    "/tmp/repo",
                    "Fix the bug",
                    0,
                    "dev",
                    "Fix the bug",
                ),
            )
            conn.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "",
                    1600000000,
                    1600000100,
                    "/tmp/old",
                    "Archived thread",
                    1,
                    "main",
                    "Archived",
                ),
            )
            conn.commit()
            conn.close()

            home = HomeSpec(agent="codex", name="wcy", path=codex_home, command="codex-wcy")
            sessions, warnings = list_codex_sessions(home)
            self.assertEqual(warnings, [])
            self.assertEqual(len(sessions), 1)
            session = sessions[0]
            self.assertEqual(session.tag, "codex/wcy")
            self.assertEqual(session.title, "Fix the bug")

            all_sessions, _ = list_codex_sessions(home, include_archived=True)
            self.assertEqual(len(all_sessions), 2)

            messages = load_codex_messages(session)
            self.assertEqual(
                [(m.role, m.text) for m in messages],
                [("user", "Fix the bug"), ("assistant", "Done!")],
            )

            argv, env = build_codex_resume_command(session)
            self.assertEqual(argv, ["codex-wcy", "resume", session.session_id])
            self.assertEqual(env["CODEX_HOME"], str(codex_home))

            with mock.patch("subprocess.run") as run_mock:
                run_mock.return_value = subprocess.CompletedProcess(argv, 0, "", "")
                ok, msg = delete_codex_session(session)
                self.assertTrue(ok)
                self.assertIn("codex/wcy", msg)
                called_args = run_mock.call_args.args[0]
                called_env = run_mock.call_args.kwargs["env"]
                self.assertEqual(
                    called_args, ["codex-wcy", "delete", "--force", session.session_id]
                )
                self.assertEqual(called_env["CODEX_HOME"], str(codex_home))

    def test_claude_list_messages_resume_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            claude_home = Path(tmp) / ".claude-ccswitch"
            project_dir = claude_home / "projects" / "-home-nemo-demo"
            project_dir.mkdir(parents=True)
            sid = "99999999-8888-7777-6666-555555555555"
            transcript = project_dir / f"{sid}.jsonl"
            transcript.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "user",
                                "isSidechain": False,
                                "sessionId": sid,
                                "cwd": "/home/nemo/demo",
                                "gitBranch": "feature",
                                "timestamp": "2026-12-14T11:00:00Z",
                                "message": {"role": "user", "content": "Explain nix flakes"},
                            }
                        ),
                        json.dumps(
                            {
                                "type": "assistant",
                                "isSidechain": False,
                                "sessionId": sid,
                                "timestamp": "2026-12-14T11:00:05Z",
                                "message": {
                                    "role": "assistant",
                                    "model": "claude-sonnet-4",
                                    "content": [{"type": "text", "text": "Flakes pin inputs."}],
                                },
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            # Sidecar artifacts that should be removed on delete.
            (project_dir / sid).mkdir()
            (project_dir / sid / "subagent.jsonl").write_text("{}", encoding="utf-8")
            (claude_home / "session-env" / sid).mkdir(parents=True)
            (claude_home / "sessions").mkdir(parents=True)
            (claude_home / "sessions" / f"{sid}.json").write_text("{}", encoding="utf-8")
            # Subagent transcript directly in project dir should be ignored.
            (project_dir / "agent-abc.jsonl").write_text("{}", encoding="utf-8")

            home = HomeSpec(
                agent="claude", name="ccswitch", path=claude_home, command="claude-ccswitch"
            )
            sessions, warnings = list_claude_sessions(home)
            self.assertEqual(warnings, [])
            self.assertEqual(len(sessions), 1)
            session = sessions[0]
            self.assertEqual(session.title, "Explain nix flakes")
            self.assertEqual(session.cwd, "/home/nemo/demo")
            self.assertEqual(session.git_branch, "feature")
            self.assertEqual(session.model, "claude-sonnet-4")

            messages = load_claude_messages(session)
            self.assertEqual(
                [(m.role, m.text) for m in messages],
                [("user", "Explain nix flakes"), ("assistant", "Flakes pin inputs.")],
            )

            argv, env = build_claude_resume_command(session)
            self.assertEqual(argv, ["claude-ccswitch", "--resume", sid])
            self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(claude_home))

            ok, _ = delete_claude_session(session)
            self.assertTrue(ok)
            self.assertFalse(transcript.exists())
            self.assertFalse((project_dir / sid).exists())
            self.assertFalse((claude_home / "session-env" / sid).exists())
            self.assertFalse((claude_home / "sessions" / f"{sid}.json").exists())


if __name__ == "__main__":
    unittest.main()
