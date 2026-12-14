from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent_history.discovery import discover_auto_homes, load_config_homes, resolve_homes


class DiscoveryTests(unittest.TestCase):
    def test_auto_discovers_codex_and_claude_homes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".codex-openai").mkdir()
            (root / ".codex-openai" / "state_5.sqlite").write_bytes(b"")
            (root / ".codex-wcy").mkdir()
            (root / ".codex-wcy" / "sessions").mkdir()
            (root / ".codex-empty").mkdir()  # No marker files -> ignored.
            (root / ".claude-anthropic" / "projects").mkdir(parents=True)
            (root / ".claude-ccswitch").mkdir()
            (root / ".claude-ccswitch" / "settings.json").write_text("{}", encoding="utf-8")

            homes = discover_auto_homes(home_dir=root, env={})
            tags = [(h.agent, h.name, h.path) for h in homes]
            self.assertEqual(
                tags,
                [
                    ("codex", "openai", (root / ".codex-openai").resolve()),
                    ("codex", "wcy", (root / ".codex-wcy").resolve()),
                    ("claude", "anthropic", (root / ".claude-anthropic").resolve()),
                    ("claude", "ccswitch", (root / ".claude-ccswitch").resolve()),
                ],
            )

    def test_load_config_homes_and_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "config.toml"
            codex_dir = root / ".codex-custom"
            claude_dir = root / ".claude-custom"
            codex_dir.mkdir()
            claude_dir.mkdir()
            cfg.write_text(
                f"""
[[homes]]
agent = "codex"
name = "custom"
path = "{codex_dir}"
command = "codex-custom"

[[homes]]
agent = "claude"
name = "work"
path = "{claude_dir}"
command = "claude-work"

[homes.env]
CLAUDE_CODE_EFFORT_LEVEL = "auto"
""",
                encoding="utf-8",
            )

            loaded = load_config_homes(cfg)
            self.assertEqual(len(loaded), 2)
            self.assertEqual(loaded[0].command, "codex-custom")
            self.assertEqual(loaded[1].env, (("CLAUDE_CODE_EFFORT_LEVEL", "auto"),))

            # Explicit CLI args override config file unless --auto is also requested.
            cli_only = resolve_homes(
                config_path=cfg,
                codex_homes=[f"solo={codex_dir}"],
                home_dir=root,
                env={},
            )
            self.assertEqual([(h.agent, h.name) for h in cli_only], [("codex", "solo")])

            # --auto ignores config file and scans home_dir.
            (root / ".codex-wcy" / "sessions").mkdir(parents=True)
            auto_only = resolve_homes(auto=True, config_path=cfg, home_dir=root, env={})
            self.assertEqual([(h.agent, h.name) for h in auto_only], [("codex", "wcy")])


if __name__ == "__main__":
    unittest.main()
