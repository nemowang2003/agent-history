from __future__ import annotations

from collections.abc import Callable, Sequence

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.rule import Rule
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, OptionList, Static
from textual.widgets.option_list import Option

from agent_history.backend import delete_session, load_all_sessions, load_session_messages
from agent_history.models import HomeSpec, LoadResult, MessageItem, ResumeAction, SessionRecord
from agent_history.search import filter_and_rank_sessions


class DeleteConfirmScreen(ModalScreen[bool]):
    """Confirmation dialog before permanently deleting a session."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("n", "cancel", "Cancel", show=False),
        Binding("y", "confirm", "Delete", show=False),
        Binding("enter", "confirm", "Delete", show=False),
    ]

    DEFAULT_CSS = """
    DeleteConfirmScreen {
        align: center middle;
        background: $background 65%;
    }
    #delete-dialog {
        width: 72;
        max-width: 92%;
        height: auto;
        border: thick $error;
        background: $surface;
        padding: 1 2;
    }
    #delete-title {
        text-style: bold;
        color: $error;
        margin-bottom: 1;
    }
    #delete-details {
        margin-bottom: 1;
    }
    #delete-buttons {
        height: auto;
        align: right middle;
        margin-top: 1;
    }
    #delete-buttons Button {
        margin-left: 1;
    }
    """

    def __init__(self, session: SessionRecord) -> None:
        super().__init__()
        self._session = session

    def compose(self) -> ComposeResult:
        s = self._session
        method = (
            f"{s.home_command or 'codex'} delete --force {s.session_id}"
            if s.agent == "codex"
            else f"remove {s.source_path.name if s.source_path else s.session_id} and artifacts"
        )
        details = Text()
        details.append("Home:    ", style="bold")
        details.append(f"{s.tag} ({s.home_path})\n")
        details.append("Title:   ", style="bold")
        details.append(f"{s.title}\n")
        details.append("Dir:     ", style="bold")
        details.append(f"{s.display_cwd or '(none)'}\n")
        details.append("Session: ", style="bold")
        details.append(f"{s.session_id}\n")
        details.append("Action:  ", style="bold")
        details.append(method, style="dim")

        with Vertical(id="delete-dialog"):
            yield Static("Delete session permanently?", id="delete-title")
            yield Static(details, id="delete-details")
            with Horizontal(id="delete-buttons"):
                yield Button("Cancel (Esc/n)", id="cancel", variant="default")
                yield Button("Delete (y/Enter)", id="confirm", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


def _render_option_prompt(session: SessionRecord) -> Text:
    badge_style = "bold cyan" if session.agent == "codex" else "bold yellow"
    text = Text()
    text.append(f"[{session.tag}] ", style=badge_style)
    text.append(session.title, style="bold")
    if session.archived:
        text.append(" (archived)", style="dim italic")
    text.append("\n")
    meta_parts = [session.format_relative_time()]
    if session.display_cwd:
        meta_parts.append(session.display_cwd)
    if session.git_branch:
        meta_parts.append(f"@{session.git_branch}")
    meta_parts.append(session.short_id)
    text.append("  " + " · ".join(meta_parts), style="dim")
    return text


def _render_preview(
    session: SessionRecord | None, messages: Sequence[MessageItem]
) -> RenderableType:
    if session is None:
        return Text("No session selected.", style="dim")

    meta = Text()
    badge_style = "bold cyan" if session.agent == "codex" else "bold yellow"
    meta.append(f"{session.tag}", style=badge_style)
    meta.append(f"  {session.session_id}\n", style="dim")
    meta.append("Title:   ", style="bold")
    meta.append(f"{session.title}\n")
    meta.append("Dir:     ", style="bold")
    meta.append(f"{session.display_cwd or '(unknown)'}")
    if session.git_branch:
        meta.append(f"  ({session.git_branch})", style="green")
    meta.append("\n")
    meta.append("Updated: ", style="bold")
    meta.append(session.format_timestamp())
    if session.model:
        meta.append(f"   Model: {session.model}", style="dim")
    meta.append("\n")
    meta.append("Home:    ", style="bold")
    meta.append(str(session.home_path), style="dim")

    parts: list[RenderableType] = [
        Panel(meta, border_style="cyan" if session.agent == "codex" else "yellow")
    ]

    if not messages:
        if session.preview:
            parts.append(Text("\n" + session.preview))
        else:
            parts.append(
                Text("\n(No conversation messages available in transcript.)", style="dim italic")
            )
        return Group(*parts)

    for idx, msg in enumerate(messages):
        if idx > 0:
            parts.append(Rule(style="dim"))
        header = Text()
        if msg.role == "user":
            header.append("USER", style="bold green")
        else:
            header.append("ASSISTANT", style="bold magenta")
        if msg.timestamp:
            header.append(f"  {msg.timestamp[:19].replace('T', ' ')}", style="dim")
        parts.append(header)
        body = msg.text if len(msg.text) <= 4000 else msg.text[:4000] + "\n… [truncated]"
        parts.append(Text(body))

    return Group(*parts)


class AgentHistoryApp(App[ResumeAction | None]):
    """Interactive multi-home Codex & Claude session browser and manager."""

    TITLE = "agent-history"

    CSS = """
    Screen {
        layout: vertical;
    }
    #top-bar {
        height: auto;
        padding: 0 1;
        background: $surface;
        border-bottom: solid $primary-background;
    }
    #search-input {
        margin: 1 0 0 0;
    }
    #status-bar {
        height: 1;
        color: $text-muted;
        padding: 0 1;
        margin-bottom: 1;
    }
    #main-split {
        height: 1fr;
    }
    #session-list {
        width: 46%;
        min-width: 34;
        height: 1fr;
        border-right: solid $primary-background;
    }
    #preview-scroll {
        width: 54%;
        height: 1fr;
        padding: 0 1;
    }
    """

    BINDINGS = [
        Binding("ctrl+x", "request_delete", "Delete", priority=True),
        Binding("ctrl+a", "cycle_agent", "Agent", priority=True),
        Binding("ctrl+h", "cycle_home", "Home", priority=True),
        Binding("ctrl+r", "reload_sessions", "Reload", priority=True),
        Binding("ctrl+n", "cursor_down", "Next", show=False, priority=True),
        Binding("ctrl+p", "cursor_up", "Prev", show=False, priority=True),
        Binding("ctrl+j", "preview_down", "Preview ↓", show=False, priority=True),
        Binding("ctrl+k", "preview_up", "Preview ↑", show=False, priority=True),
        Binding("pagedown", "preview_down", "PgDn", show=False, priority=True),
        Binding("pageup", "preview_up", "PgUp", show=False, priority=True),
        Binding("ctrl+q", "quit_app", "Quit", priority=True),
        Binding("escape", "handle_escape", "Clear/Quit", priority=True),
    ]

    def __init__(
        self,
        homes: Sequence[HomeSpec],
        *,
        initial_agent: str = "all",
        initial_home: str = "all",
        initial_query: str = "",
        include_archived: bool = False,
        loader: Callable[..., LoadResult] = load_all_sessions,
        message_loader: Callable[[SessionRecord], list[MessageItem]] = load_session_messages,
        deleter: Callable[[SessionRecord], tuple[bool, str]] = delete_session,
    ) -> None:
        super().__init__()
        self._homes = list(homes)
        self._agent_filter = initial_agent
        self._home_filter = initial_home
        self._initial_query = initial_query
        self._include_archived = include_archived
        self._loader = loader
        self._message_loader = message_loader
        self._deleter = deleter

        self._all_sessions: list[SessionRecord] = []
        self._filtered: list[SessionRecord] = []
        self._message_cache: dict[tuple[str, str, str], list[MessageItem]] = {}
        self._status_note: str = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="top-bar"):
            yield Input(
                value=self._initial_query,
                placeholder="Fuzzy search title, home, cwd, branch, or session id… (Enter: resume, Ctrl+X: delete)",
                id="search-input",
            )
            yield Static("", id="status-bar")
        with Horizontal(id="main-split"):
            yield OptionList(id="session-list")
            with VerticalScroll(id="preview-scroll"):
                yield Static("", id="preview-content")
        yield Footer()

    def on_mount(self) -> None:
        self._reload_from_disk()
        self.query_one("#search-input", Input).focus()

    def _reload_from_disk(self) -> None:
        self._message_cache.clear()
        loaded = self._loader(self._homes, include_archived=self._include_archived)
        self._all_sessions = loaded.sessions
        self._status_note = loaded.warnings[0] if loaded.warnings else ""
        self._apply_filters(preserve_key=None)

    def _selected_session(self) -> SessionRecord | None:
        option_list = self.query_one("#session-list", OptionList)
        idx = option_list.highlighted
        if idx is None or idx < 0 or idx >= len(self._filtered):
            return None
        return self._filtered[idx]

    def _apply_filters(self, *, preserve_key: tuple[str, str, str] | None) -> None:
        query = self.query_one("#search-input", Input).value
        self._filtered = filter_and_rank_sessions(
            self._all_sessions,
            query=query,
            agent_filter=self._agent_filter,
            home_filter=self._home_filter,
        )
        option_list = self.query_one("#session-list", OptionList)
        option_list.clear_options()
        for session in self._filtered:
            option_list.add_option(Option(_render_option_prompt(session)))

        target_idx = 0
        if preserve_key is not None:
            for idx, session in enumerate(self._filtered):
                if session.key == preserve_key:
                    target_idx = idx
                    break

        if self._filtered:
            option_list.highlighted = min(target_idx, len(self._filtered) - 1)
            self._update_preview(self._filtered[option_list.highlighted])
        else:
            self._update_preview(None)
        self._update_status_bar()

    def _update_status_bar(self) -> None:
        homes_count = len(self._homes)
        agent_label = self._agent_filter
        home_label = self._home_filter
        summary = (
            f"{len(self._filtered)} / {len(self._all_sessions)} sessions"
            f"  |  homes: {homes_count}"
            f"  |  agent: {agent_label}"
            f"  |  home: {home_label}"
        )
        if self._status_note:
            summary += f"  |  {self._status_note}"
        self.query_one("#status-bar", Static).update(summary)

    def _update_preview(self, session: SessionRecord | None) -> None:
        preview = self.query_one("#preview-content", Static)
        scroll = self.query_one("#preview-scroll", VerticalScroll)
        if session is None:
            preview.update(_render_preview(None, ()))
            scroll.scroll_home(animate=False)
            return
        messages = self._message_cache.get(session.key)
        if messages is None:
            messages = self._message_loader(session)
            self._message_cache[session.key] = messages
        preview.update(_render_preview(session, messages))
        scroll.scroll_home(animate=False)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search-input":
            current = self._selected_session()
            self._apply_filters(preserve_key=current.key if current else None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search-input":
            self._resume_selected()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "session-list":
            self._update_preview(self._selected_session())

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "session-list":
            self._resume_selected()

    def on_key(self, event: Key) -> None:
        # Let arrow keys navigate the session list seamlessly while typing in search.
        if self.focused is self.query_one("#search-input", Input):
            if event.key == "down":
                event.prevent_default()
                self.action_cursor_down()
            elif event.key == "up":
                event.prevent_default()
                self.action_cursor_up()

    def _resume_selected(self) -> None:
        session = self._selected_session()
        if session is not None:
            self.exit(ResumeAction(session=session))

    def action_cursor_down(self) -> None:
        option_list = self.query_one("#session-list", OptionList)
        if not self._filtered:
            return
        current = option_list.highlighted if option_list.highlighted is not None else -1
        option_list.highlighted = min(current + 1, len(self._filtered) - 1)
        self._update_preview(self._selected_session())

    def action_cursor_up(self) -> None:
        option_list = self.query_one("#session-list", OptionList)
        if not self._filtered:
            return
        current = option_list.highlighted if option_list.highlighted is not None else 0
        option_list.highlighted = max(current - 1, 0)
        self._update_preview(self._selected_session())

    def action_preview_down(self) -> None:
        self.query_one("#preview-scroll", VerticalScroll).scroll_page_down(animate=False)

    def action_preview_up(self) -> None:
        self.query_one("#preview-scroll", VerticalScroll).scroll_page_up(animate=False)

    def action_cycle_agent(self) -> None:
        order = ("all", "codex", "claude")
        idx = order.index(self._agent_filter) if self._agent_filter in order else 0
        self._agent_filter = order[(idx + 1) % len(order)]
        self._home_filter = "all"
        self._apply_filters(preserve_key=None)

    def action_cycle_home(self) -> None:
        tags = [
            home.tag
            for home in self._homes
            if self._agent_filter == "all" or home.agent == self._agent_filter
        ]
        choices = ["all", *tags]
        idx = choices.index(self._home_filter) if self._home_filter in choices else 0
        self._home_filter = choices[(idx + 1) % len(choices)]
        self._apply_filters(preserve_key=None)

    def action_reload_sessions(self) -> None:
        self._reload_from_disk()
        self.notify("Reloaded sessions", timeout=2)

    def action_request_delete(self) -> None:
        session = self._selected_session()
        if session is None:
            return

        def _after_confirm(confirmed: bool | None) -> None:
            if not confirmed:
                return
            ok, msg = self._deleter(session)
            if ok:
                option_list = self.query_one("#session-list", OptionList)
                prev_idx = option_list.highlighted or 0
                self._all_sessions = [s for s in self._all_sessions if s.key != session.key]
                self._message_cache.pop(session.key, None)
                self._status_note = msg
                self._apply_filters(preserve_key=None)
                if self._filtered:
                    new_idx = min(prev_idx, len(self._filtered) - 1)
                    option_list.highlighted = new_idx
                    self._update_preview(self._filtered[new_idx])
                self.notify(msg, timeout=3)
            else:
                self._status_note = msg
                self._update_status_bar()
                self.notify(msg, severity="error", timeout=5)

        self.push_screen(DeleteConfirmScreen(session), _after_confirm)

    def action_handle_escape(self) -> None:
        search = self.query_one("#search-input", Input)
        if search.value:
            search.value = ""
            search.focus()
            return
        self.exit(None)

    def action_quit_app(self) -> None:
        self.exit(None)
