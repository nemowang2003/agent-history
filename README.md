# agent-history

Multi-home Textual TUI session history browser and manager for **Codex** (`CODEX_HOME`) and **Claude Code** (`CLAUDE_CONFIG_DIR`).

## Features

- **Unified multi-home view**: Browse sessions across multiple Codex homes (`~/.codex-*`) and Claude config dirs (`~/.claude-*`) in one terminal UI.
- **Flexible home discovery**:
  - Reads `~/.config/agent-history/config.toml` when present (ideal for declarative Home Manager generation).
  - Supports `--auto` (also the zero-config fallback) to scan `$CODEX_HOME`, `$CLAUDE_CONFIG_DIR`, `~/.codex*`, and `~/.claude*`.
  - Supports repeatable `--codex-home [NAME=]PATH` and `--claude-home [NAME=]PATH` flags.
- **Live fuzzy search & conversation preview**: Filter across title, home tag, directory, git branch, session ID, and preview text while inspecting the full user/assistant conversation.
- **Home-aware resume**: Pressing `Enter` exits the TUI, `chdir`s into the session's original working directory, and `exec`s the corresponding home launcher (`codex-wcy resume <id>`, `claude-ccswitch --resume <id>`, etc.).
- **Safe single-session deletion**: Pressing `Ctrl+X` opens a confirmation dialog; Codex sessions are deleted via the home's native `codex delete --force <id>`, and Claude sessions remove the `.jsonl` transcript along with associated sidecar directories (`<id>/`, `session-env/<id>/`, `sessions/<id>.json`).

## Usage

```sh
agent-history                       # All configured homes (falls back to --auto)
agent-history codex                 # Start filtered to Codex homes
agent-history claude                # Start filtered to Claude homes
agent-history --auto                # Auto-discover ~/.codex* and ~/.claude*
agent-history --home codex/wcy      # Start filtered to a specific home
```

### Keybindings

| Key | Action |
| --- | --- |
| Type | Live fuzzy search |
| `↑` / `↓` (`Ctrl+P` / `Ctrl+N`) | Move session selection |
| `Enter` | Resume selected session in its original home & directory |
| `Ctrl+X` | Delete selected session (with confirmation) |
| `Ctrl+A` | Cycle agent filter (`all` → `codex` → `claude`) |
| `Ctrl+H` | Cycle home filter |
| `PgUp` / `PgDn` (`Ctrl+K` / `Ctrl+J`) | Scroll conversation preview |
| `Ctrl+R` | Reload sessions from disk |
| `Esc` | Clear search query, or quit when empty |
| `Ctrl+Q` | Quit |

## Configuration (`~/.config/agent-history/config.toml`)

```toml
[[homes]]
agent = "codex"
name = "openai"
path = "/home/nemo/.codex-openai"
command = "codex"

[[homes]]
agent = "codex"
name = "wcy"
path = "/home/nemo/.codex-wcy"
command = "codex-wcy"

[[homes]]
agent = "claude"
name = "anthropic"
path = "/home/nemo/.claude-anthropic"
command = "claude"

[[homes]]
agent = "claude"
name = "ccswitch"
path = "/home/nemo/.claude-ccswitch"
command = "claude-ccswitch"
```

## Nix

```sh
nix build
nix run . -- --help
nix flake check
```
