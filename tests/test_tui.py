from __future__ import annotations

import unittest
from pathlib import Path

from textual.widgets import Input, OptionList

from agent_history.app import AgentHistoryApp
from agent_history.models import HomeSpec, LoadResult, MessageItem, ResumeAction, SessionRecord


class TuiTests(unittest.IsolatedAsyncioTestCase):
    def _sample_data(self) -> tuple[list[HomeSpec], list[SessionRecord]]:
        homes = [
            HomeSpec(agent="codex", name="wcy", path=Path("/tmp/.codex-wcy"), command="codex-wcy"),
            HomeSpec(
                agent="claude",
                name="anthropic",
                path=Path("/tmp/.claude-anthropic"),
                command="claude",
            ),
        ]
        sessions = [
            SessionRecord(
                agent="claude",
                home_name="anthropic",
                home_path=Path("/tmp/.claude-anthropic"),
                session_id="claude-1111",
                title="Design TUI session browser",
                cwd="/tmp/agent-history",
                updated_at=2000.0,
                home_command="claude",
            ),
            SessionRecord(
                agent="codex",
                home_name="wcy",
                home_path=Path("/tmp/.codex-wcy"),
                session_id="codex-2222",
                title="Fix SQLite migration",
                cwd="/tmp/nix-config",
                updated_at=1000.0,
                home_command="codex-wcy",
            ),
        ]
        return homes, sessions

    async def test_search_filter_and_resume(self) -> None:
        homes, sessions = self._sample_data()
        app = AgentHistoryApp(
            homes,
            loader=lambda _homes, **_kw: LoadResult(sessions=list(sessions)),
            message_loader=lambda s: [MessageItem(role="user", text=f"Prompt for {s.session_id}")],
        )
        async with app.run_test() as pilot:
            await pilot.pause()
            option_list = app.query_one("#session-list", OptionList)
            self.assertEqual(option_list.option_count, 2)

            search = app.query_one("#search-input", Input)
            search.value = "sqlite"
            await pilot.pause()
            self.assertEqual(option_list.option_count, 1)

            await pilot.press("enter")
            await pilot.pause()

        self.assertIsInstance(app.return_value, ResumeAction)
        assert app.return_value is not None
        self.assertEqual(app.return_value.session.session_id, "codex-2222")

    async def test_delete_confirmation_cancel_and_confirm(self) -> None:
        homes, sessions = self._sample_data()
        deleted: list[str] = []

        def fake_delete(session: SessionRecord) -> tuple[bool, str]:
            deleted.append(session.session_id)
            return True, f"Deleted {session.session_id}"

        app = AgentHistoryApp(
            homes,
            loader=lambda _homes, **_kw: LoadResult(sessions=list(sessions)),
            message_loader=lambda _s: [],
            deleter=fake_delete,
        )
        async with app.run_test() as pilot:
            await pilot.pause()
            option_list = app.query_one("#session-list", OptionList)
            self.assertEqual(option_list.option_count, 2)

            # Cancel deletion with 'n'.
            await pilot.press("ctrl+x")
            await pilot.pause()
            await pilot.press("n")
            await pilot.pause()
            self.assertEqual(deleted, [])
            self.assertEqual(option_list.option_count, 2)

            # Confirm deletion with 'y'.
            await pilot.press("ctrl+x")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
            self.assertEqual(deleted, ["claude-1111"])
            self.assertEqual(option_list.option_count, 1)


if __name__ == "__main__":
    unittest.main()
