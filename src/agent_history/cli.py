from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from agent_history import __version__
from agent_history.app import AgentHistoryApp
from agent_history.backend import build_resume_command
from agent_history.discovery import resolve_homes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-history",
        description="Multi-home TUI session history browser and manager for Codex and Claude Code.",
    )
    parser.add_argument(
        "agent_scope",
        nargs="?",
        choices=("all", "codex", "claude"),
        default=None,
        help="Optional initial agent filter shorthand (codex, claude, or all).",
    )
    parser.add_argument(
        "--agent",
        choices=("all", "codex", "claude"),
        default=None,
        help="Initial agent filter (default: all).",
    )
    parser.add_argument(
        "--home",
        default="all",
        help="Initial home filter (name such as 'wcy' or tag such as 'codex/wcy').",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Auto-discover homes from $CODEX_HOME, $CLAUDE_CONFIG_DIR, ~/.codex*, and ~/.claude*.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Explicit path to config.toml (default: $XDG_CONFIG_HOME/agent-history/config.toml).",
    )
    parser.add_argument(
        "--codex-home",
        action="append",
        default=[],
        metavar="[NAME=]PATH",
        help="Add a Codex home directory (repeatable).",
    )
    parser.add_argument(
        "--claude-home",
        action="append",
        default=[],
        metavar="[NAME=]PATH",
        help="Add a Claude Code config directory (repeatable).",
    )
    parser.add_argument(
        "--include-archived",
        action="store_true",
        help="Include archived Codex threads.",
    )
    parser.add_argument(
        "-q",
        "--query",
        default="",
        help="Initial fuzzy search query.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    initial_agent = args.agent or args.agent_scope or "all"
    homes = resolve_homes(
        auto=args.auto,
        config_path=args.config,
        codex_homes=args.codex_home,
        claude_homes=args.claude_home,
    )
    if not homes:
        print(
            "agent-history: no Codex or Claude homes found. "
            "Configure ~/.config/agent-history/config.toml or pass --auto / --codex-home / --claude-home.",
            file=sys.stderr,
        )
        return 1

    app = AgentHistoryApp(
        homes,
        initial_agent=initial_agent,
        initial_home=args.home,
        initial_query=args.query,
        include_archived=args.include_archived,
    )
    action = app.run()
    if action is None:
        return 0

    session = action.session
    cmd, env = build_resume_command(session)
    if session.cwd and Path(session.cwd).is_dir():
        os.chdir(session.cwd)
    print(f"Resuming [{session.tag}] {session.session_id} in {session.cwd or os.getcwd()}...")
    os.execvpe(cmd[0], cmd, env)
    return 0
