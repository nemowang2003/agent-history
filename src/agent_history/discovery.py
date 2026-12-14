from __future__ import annotations

import os
import shutil
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

from agent_history.models import AgentKind, HomeSpec


def default_config_path(env: Mapping[str, str] | None = None) -> Path:
    mapping = env if env is not None else os.environ
    xdg = mapping.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "agent-history" / "config.toml"


def _infer_home_name(agent: AgentKind, path: Path) -> str:
    base = path.name
    prefix = f".{agent}-"
    if base == f".{agent}":
        return "default"
    if base.startswith(prefix) and len(base) > len(prefix):
        return base[len(prefix) :]
    stripped = base.lstrip(".")
    return stripped or "default"


def _infer_command(agent: AgentKind, name: str) -> str | None:
    if agent == "codex":
        if name in ("default", "openai"):
            return "codex"
        candidate = f"codex-{name}"
        return candidate if shutil.which(candidate) else None
    if name in ("default", "anthropic"):
        return "claude"
    candidate = f"claude-{name}"
    return candidate if shutil.which(candidate) else None


def _looks_like_codex_home(path: Path) -> bool:
    if not path.is_dir():
        return False
    return (
        (path / "state_5.sqlite").is_file()
        or (path / "sessions").is_dir()
        or (path / "config.toml").is_file()
    )


def _looks_like_claude_home(path: Path) -> bool:
    if not path.is_dir():
        return False
    return (path / "projects").is_dir() or (path / "settings.json").is_file()


def parse_home_arg(agent: AgentKind, raw: str) -> HomeSpec:
    """Parse `[NAME=]PATH` CLI argument into a HomeSpec."""
    if "=" in raw:
        name, path_str = raw.split("=", 1)
        name = name.strip()
        path = Path(path_str).expanduser().resolve()
        if not name:
            name = _infer_home_name(agent, path)
    else:
        path = Path(raw).expanduser().resolve()
        name = _infer_home_name(agent, path)
    return HomeSpec(
        agent=agent,
        name=name,
        path=path,
        command=_infer_command(agent, name),
    )


def load_config_homes(config_path: Path) -> list[HomeSpec]:
    """Load declared homes from a TOML configuration file."""
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    raw_homes = data.get("homes")
    if not isinstance(raw_homes, list):
        return []
    homes: list[HomeSpec] = []
    for entry in raw_homes:
        if not isinstance(entry, dict):
            continue
        agent = entry.get("agent")
        raw_path = entry.get("path")
        if (
            agent not in ("codex", "claude")
            or not isinstance(raw_path, str)
            or not raw_path.strip()
        ):
            continue
        path = Path(raw_path).expanduser().resolve()
        raw_name = entry.get("name")
        name = (
            raw_name.strip()
            if isinstance(raw_name, str) and raw_name.strip()
            else _infer_home_name(agent, path)
        )
        raw_cmd = entry.get("command")
        command = (
            raw_cmd.strip()
            if isinstance(raw_cmd, str) and raw_cmd.strip()
            else _infer_command(agent, name)
        )
        raw_env = entry.get("env")
        env_pairs: list[tuple[str, str]] = []
        if isinstance(raw_env, dict):
            for k, v in raw_env.items():
                if isinstance(k, str) and isinstance(v, str):
                    env_pairs.append((k, v))
        homes.append(
            HomeSpec(
                agent=agent,
                name=name,
                path=path,
                command=command,
                env=tuple(sorted(env_pairs)),
            )
        )
    return _dedupe_homes(homes)


def discover_auto_homes(
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[HomeSpec]:
    """Auto-discover Codex and Claude homes from standard env vars and ~/.codex* / ~/.claude*."""
    root = (home_dir if home_dir is not None else Path.home()).expanduser()
    mapping = env if env is not None else os.environ
    discovered: list[HomeSpec] = []

    codex_candidates: list[Path] = []
    if env_codex := mapping.get("CODEX_HOME"):
        codex_candidates.append(Path(env_codex).expanduser())
    if root.is_dir():
        codex_candidates.append(root / ".codex")
        codex_candidates.extend(sorted(root.glob(".codex-*")))
    for candidate in codex_candidates:
        if _looks_like_codex_home(candidate):
            resolved = candidate.resolve()
            name = _infer_home_name("codex", resolved)
            discovered.append(
                HomeSpec(
                    agent="codex",
                    name=name,
                    path=resolved,
                    command=_infer_command("codex", name),
                )
            )

    claude_candidates: list[Path] = []
    if env_claude := mapping.get("CLAUDE_CONFIG_DIR"):
        claude_candidates.append(Path(env_claude).expanduser())
    if root.is_dir():
        claude_candidates.append(root / ".claude")
        claude_candidates.extend(sorted(root.glob(".claude-*")))
    for candidate in claude_candidates:
        if _looks_like_claude_home(candidate):
            resolved = candidate.resolve()
            name = _infer_home_name("claude", resolved)
            discovered.append(
                HomeSpec(
                    agent="claude",
                    name=name,
                    path=resolved,
                    command=_infer_command("claude", name),
                )
            )

    return _dedupe_homes(discovered)


def _dedupe_homes(homes: Sequence[HomeSpec]) -> list[HomeSpec]:
    seen: set[tuple[str, Path]] = set()
    unique: list[HomeSpec] = []
    for home in homes:
        key = (home.agent, home.path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(home)
    return unique


def resolve_homes(
    *,
    auto: bool = False,
    config_path: Path | None = None,
    codex_homes: Sequence[str] = (),
    claude_homes: Sequence[str] = (),
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[HomeSpec]:
    """Resolve homes using CLI args > --auto > config file > fallback --auto."""
    explicit: list[HomeSpec] = [parse_home_arg("codex", raw) for raw in codex_homes]
    explicit.extend(parse_home_arg("claude", raw) for raw in claude_homes)

    if explicit:
        if auto:
            explicit.extend(discover_auto_homes(home_dir=home_dir, env=env))
        return _dedupe_homes(explicit)

    if auto:
        return discover_auto_homes(home_dir=home_dir, env=env)

    cfg = config_path if config_path is not None else default_config_path(env)
    if cfg.is_file():
        loaded = load_config_homes(cfg)
        if loaded:
            return loaded

    return discover_auto_homes(home_dir=home_dir, env=env)
