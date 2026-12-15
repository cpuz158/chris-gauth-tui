from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from rich.markup import escape
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Header, Input, OptionList, RichLog, Static
from textual.widgets.option_list import Option

from gauth import core as g


CONFIG_FILE = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "gauth" / "config.json"


def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_config(config: dict) -> None:
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, indent=2) + "\n")
    tmp.replace(CONFIG_FILE)


class Picker(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "취소")]
    DEFAULT_CSS = """
    Picker { align: center middle; }
    Picker > Vertical { width: 80; height: 24; border: round $accent; background: $surface; }
    """

    def __init__(self, title: str, items: list[tuple[str, str]]) -> None:
        super().__init__()
        self.title_text = title
        self.items = items

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.title_text)
            yield Input(placeholder="검색")
            yield OptionList(*self._options(""))

    def _options(self, q: str) -> list[Option]:
        q = q.lower()
        return [Option(f"{escape(key)}  [dim]{escape(desc)}[/]", id=key) for key, desc in self.items if q in f"{key} {desc}".lower()]

    @on(Input.Changed)
    def _filter(self, e: Input.Changed) -> None:
        ol = self.query_one(OptionList)
        ol.clear_options()
        ol.add_options(self._options(e.value))
        ol.highlighted = 0 if ol.option_count else None

    @on(Input.Submitted)
    def _submit(self) -> None:
        ol = self.query_one(OptionList)
        if ol.highlighted is not None:
            self.dismiss(ol.get_option_at_index(ol.highlighted).id)

    @on(OptionList.OptionSelected)
    def _pick(self, e: OptionList.OptionSelected) -> None:
        self.dismiss(e.option.id)

    def on_key(self, e) -> None:
        if e.key in ("down", "up") and isinstance(self.focused, Input):
            ol = self.query_one(OptionList)
            ol.action_cursor_down() if e.key == "down" else ol.action_cursor_up()
            e.stop()


class Confirm(ModalScreen[bool]):
    BINDINGS = [Binding("enter,y", "dismiss(True)", "실행"), Binding("escape,n", "dismiss(False)", "취소")]
    DEFAULT_CSS = """
    Confirm { align: center middle; }
    Confirm > Static { width: 90; height: auto; border: round $warning; background: $surface; padding: 1 2; }
    """

    def __init__(self, steps: list[g.Step]) -> None:
        super().__init__()
        self.steps = steps

    def compose(self) -> ComposeResult:
        lines = [f"[b]{escape(s.label)}[/]\n  $ {escape(' '.join(s.argv))}" for s in self.steps]
        yield Static("\n".join(lines) + "\n\n[dim]Enter 실행 · Esc 취소[/]")


class GauthApp(App):
    TITLE = "gauth"
    BINDINGS = [
        Binding("f", "fix", "복구"),
        Binding("p", "project", "프로젝트"),
        Binding("b", "quota", "quota"),
        Binding("a", "account", "계정"),
        Binding("c", "config", "config"),
        Binding("l", "toggle_login", "로그인 방식"),
        Binding("r", "refresh", "새로고침"),
        Binding("q", "quit", "종료"),
    ]
    DEFAULT_CSS = """
    #state { border: round $accent; padding: 0 1; height: auto; }
    #problems { padding: 0 1; height: auto; color: $warning; }
    RichLog { border: round $panel; }
    """

    state: g.AuthState | None = None
    LOGIN_LABEL = {"browser": "브라우저", "code": "코드 붙여넣기"}

    def __init__(self, login_mode: g.LoginMode) -> None:
        super().__init__()
        self.login_mode = login_mode

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("상태 확인 중…", id="state")
        yield Static("", id="problems")
        yield RichLog(markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        theme = load_config().get("theme")
        if theme in self.available_themes:
            self.theme = theme
        self.theme_changed_signal.subscribe(self, lambda t: save_config({**load_config(), "theme": t.name}))
        self.action_refresh()

    def log_line(self, text: str) -> None:
        self.query_one(RichLog).write(text)

    @work(exclusive=True, group="refresh")
    async def action_refresh(self) -> None:
        self.query_one("#state", Static).update("상태 확인 중…")
        self.state = await asyncio.to_thread(g.read_state)
        self._render_state()
        problems = g.diagnose(self.state)
        self.query_one("#problems", Static).update("\n".join(escape(f"! {p}") for p in problems) or "[green]정상[/]")

    def _render_state(self) -> None:
        if self.state is not None:
            login = f"login     {self.LOGIN_LABEL[self.login_mode]}  (l로 전환)"
            self.query_one("#state", Static).update(escape(g.format_state(self.state) + "\n" + login))

    def action_toggle_login(self) -> None:
        self.login_mode = "code" if self.login_mode == "browser" else "browser"
        self._render_state()
        self.log_line(f"로그인 방식: {self.LOGIN_LABEL[self.login_mode]}")

    async def _run(self, steps: list[g.Step]) -> None:
        if not steps:
            self.log_line("[dim]바꿀 것 없음[/]")
            return
        if not await self.push_screen_wait(Confirm(steps)):
            return
        for step in steps:
            self.log_line(escape(f"$ {' '.join(step.argv)}"))
            rc, out = await asyncio.to_thread(g.run_captured, step)
            self.log_line(escape(out) if rc == 0 else f"[red]{escape(out)}[/]")
            if rc != 0:
                break
        self.action_refresh()

    @work(exclusive=True, group="action")
    async def action_fix(self) -> None:
        if self.state is None:
            return
        steps = g.plan_fix(self.state, self.login_mode)
        if not steps:
            self.log_line("[green]이미 정상[/]")
            return
        if not await self.push_screen_wait(Confirm(steps)):
            return
        with self.suspend():
            rc = g.cli_fix(self.login_mode)
            input("\nEnter로 돌아가기 ")
        self.log_line("복구 완료" if rc == 0 else "[red]복구 실패[/]")
        self.action_refresh()

    @work(exclusive=True, group="action")
    async def action_project(self) -> None:
        if self.state is None:
            return
        self.log_line("[dim]프로젝트 목록 불러오는 중…[/]")
        projects = await asyncio.to_thread(g.list_projects)
        project = await self.push_screen_wait(Picker("프로젝트 (ADC quota도 함께 바뀜)", projects))
        if project:
            await self._run(g.plan_switch_project(self.state, project, with_adc_quota=True))

    @work(exclusive=True, group="action")
    async def action_quota(self) -> None:
        if self.state is None:
            return
        projects = await asyncio.to_thread(g.list_projects)
        target = await self.push_screen_wait(
            Picker("어느 quota를 바꿀까요", [("adc", "ADC quota_project_id"), ("cli", "gcloud billing/quota_project"), ("both", "둘 다")])
        )
        if not target:
            return
        items = projects + ([("(해제)", "CLI quota 설정 제거")] if target == "cli" else [])
        project = await self.push_screen_wait(Picker(f"quota project ({target})", items))
        if not project:
            return
        steps = []
        if target in ("adc", "both"):
            steps.append(g.set_adc_quota(project))
        if target in ("cli", "both"):
            steps.append(g.set_cli_quota(None if project == "(해제)" else project))
        await self._run(steps)

    @work(exclusive=True, group="action")
    async def action_account(self) -> None:
        if self.state is None:
            return
        items = [(a, "활성" if a == self.state.account else "") for a in self.state.accounts]
        items.append(("(새 계정 로그인)", self.LOGIN_LABEL[self.login_mode]))
        account = await self.push_screen_wait(Picker("계정", items))
        if account == "(새 계정 로그인)":
            step = g.login_step(None, self.login_mode)
            if await self.push_screen_wait(Confirm([step])):
                with self.suspend():
                    g.run_tty(step)
                self.action_refresh()
        elif account and account != self.state.account:
            await self._run([g.set_account(account)])
            self.log_line("[dim]ADC는 계정을 따라가지 않음. 문제가 표시되면 f로 맞추세요.[/]")

    @work(exclusive=True, group="action")
    async def action_config(self) -> None:
        if self.state is None:
            return
        items = [(c, "활성" if c == self.state.config else "") for c in self.state.configs]
        name = await self.push_screen_wait(Picker("gcloud configuration", items))
        if name and name != self.state.config:
            await self._run([g.activate_config(name)])
