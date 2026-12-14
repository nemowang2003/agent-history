from __future__ import annotations

import unittest
from pathlib import Path

from agent_history.models import SessionRecord
from agent_history.search import filter_and_rank_sessions


class SearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sessions = [
            SessionRecord(
                agent="codex",
                home_name="wcy",
                home_path=Path("/home/nemo/.codex-wcy"),
                session_id="aaaa1111",
                title="Refactor nix flake checks",
                cwd="/home/nemo/nix-config",
                updated_at=200.0,
                git_branch="dev",
            ),
            SessionRecord(
                agent="claude",
                home_name="ccswitch",
                home_path=Path("/home/nemo/.claude-ccswitch"),
                session_id="bbbb2222",
                title="Debug WeCom websocket",
                cwd="/home/nemo/nix-config",
                updated_at=300.0,
                git_branch="main",
            ),
        ]

    def test_fuzzy_query_and_filters(self) -> None:
        ranked = filter_and_rank_sessions(self.sessions, query="wcy flk")
        self.assertEqual([s.session_id for s in ranked], ["aaaa1111"])

        claude_only = filter_and_rank_sessions(self.sessions, agent_filter="claude")
        self.assertEqual([s.session_id for s in claude_only], ["bbbb2222"])

        home_only = filter_and_rank_sessions(self.sessions, home_filter="codex/wcy")
        self.assertEqual([s.session_id for s in home_only], ["aaaa1111"])


if __name__ == "__main__":
    unittest.main()
