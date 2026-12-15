"""gauth: repair gcloud user + ADC auth on Linux and WSL, and switch project / quota project.

  gauth          TUI
  gauth status   print state and problems
  gauth fix      converge auth to a working state

  --no-launch-browser   log in by pasting a code (default inside SSH sessions)
  --launch-browser      log in through a browser even inside SSH sessions
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

# ---------------------------------------------------------------- model

Health = Literal["ok", "reauth", "missing"]
LoginMode = Literal["browser", "code"]


@dataclass(frozen=True)
class Adc:
    health: Health
    account: str | None
    quota_project: str | None


@dataclass(frozen=True)
class AuthState:
    config: str
    configs: tuple[str, ...]
    account: str | None
    accounts: tuple[str, ...]
    user_health: Health
    project: str | None
    cli_quota_project: str | None
    adc: Adc


@dataclass(frozen=True)
class Step:
    label: str
    argv: tuple[str, ...]
    interactive: bool = False


def adc_account_drift(s: AuthState) -> bool:
    return bool(s.adc.account and s.account and s.adc.account != s.account)


def diagnose(s: AuthState) -> list[str]:
    problems = []
    if s.account is None:
        problems.append("활성 계정이 없음")
    if s.user_health != "ok":
        problems.append(f"gcloud 사용자 인증: {s.user_health}")
    if s.adc.health != "ok":
        problems.append(f"ADC 인증: {s.adc.health}")
    if adc_account_drift(s):
        problems.append(f"ADC 계정({s.adc.account})이 gcloud 계정과 다름")
    if s.project is None:
        problems.append("활성 프로젝트가 없음")
    elif s.adc.health == "ok" and s.adc.quota_project != s.project:
        problems.append(f"ADC quota project({s.adc.quota_project or '없음'})가 프로젝트와 다름")
    return problems


def login_step(account: str | None, mode: LoginMode) -> Step:
    # Without --force, gcloud reuses the stored refresh token when it has a cached
    # access token, and copies that same reauth-blocked token into ADC.
    argv = ("gcloud", "auth", "login", "--update-adc", "--force")
    if mode == "code":
        argv += ("--no-launch-browser",)
    return Step("사용자 + ADC 로그인", argv + ((account,) if account else ()), interactive=True)


def plan_fix(s: AuthState, mode: LoginMode) -> list[Step]:
    if s.user_health != "ok" or s.adc.health != "ok" or adc_account_drift(s):
        return [login_step(s.account, mode)]
    if s.project and s.adc.quota_project != s.project:
        return [set_adc_quota(s.project)]
    return []


def set_project(project: str) -> Step:
    return Step(f"프로젝트 → {project}", ("gcloud", "config", "set", "project", project))


def set_adc_quota(project: str) -> Step:
    return Step(
        f"ADC quota → {project}",
        ("gcloud", "auth", "application-default", "set-quota-project", project),
    )


def set_cli_quota(project: str | None) -> Step:
    if project is None:
        return Step("CLI quota 해제", ("gcloud", "config", "unset", "billing/quota_project"))
    return Step(f"CLI quota → {project}", ("gcloud", "config", "set", "billing/quota_project", project))


def plan_switch_project(s: AuthState, project: str, with_adc_quota: bool) -> list[Step]:
    steps = [] if s.project == project else [set_project(project)]
    if with_adc_quota and s.adc.health == "ok" and s.adc.quota_project != project:
        steps.append(set_adc_quota(project))
    return steps


def set_account(account: str) -> Step:
    return Step(f"계정 → {account}", ("gcloud", "config", "set", "account", account))


def activate_config(name: str) -> Step:
    return Step(f"config → {name}", ("gcloud", "config", "configurations", "activate", name))


# ---------------------------------------------------------------- gcloud boundary

ADC_FILE = Path.home() / ".config/gcloud/application_default_credentials.json"
LAUNCHER = Path.home() / ".local/share/gauth/win-browser"
LAUNCHER_BODY = '#!/bin/sh\nexec powershell.exe -NoProfile -Command Start-Process "\\"$1\\""\n'


def _gcloud(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(("gcloud", *args, "--quiet"), capture_output=True, text=True)


def _gcloud_json(*args: str):
    p = _gcloud(*args, "--format=json")
    return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None


def _classify(p: subprocess.CompletedProcess[str]) -> Health:
    if p.returncode == 0:
        return "ok"
    err = p.stderr.lower()
    missing = ("do not currently have an active account", "could not automatically determine", "not found")
    return "missing" if any(m in err for m in missing) else "reauth"


def _token_email(token: str) -> str | None:
    data = urllib.parse.urlencode({"access_token": token}).encode()
    try:
        with urllib.request.urlopen("https://oauth2.googleapis.com/tokeninfo", data, timeout=5) as r:
            return json.load(r).get("email")
    except OSError:
        return None


def _read_adc() -> Adc:
    p = _gcloud("auth", "application-default", "print-access-token")
    health = _classify(p)
    quota = None
    if ADC_FILE.exists():
        quota = json.loads(ADC_FILE.read_text()).get("quota_project_id")
    account = _token_email(p.stdout.strip()) if health == "ok" else None
    return Adc(health, account, quota)


def read_state() -> AuthState:
    with ThreadPoolExecutor() as pool:
        conf = pool.submit(_gcloud_json, "config", "list")
        configs = pool.submit(_gcloud_json, "config", "configurations", "list")
        accounts = pool.submit(_gcloud_json, "auth", "list")
        user = pool.submit(_gcloud, "auth", "print-access-token")
        adc = pool.submit(_read_adc)
    conf_d = conf.result() or {}
    cfg_list = configs.result() or []
    return AuthState(
        config=next((c["name"] for c in cfg_list if c.get("is_active")), "default"),
        configs=tuple(c["name"] for c in cfg_list),
        account=conf_d.get("core", {}).get("account"),
        accounts=tuple(a["account"] for a in accounts.result() or []),
        user_health=_classify(user.result()),
        project=conf_d.get("core", {}).get("project"),
        cli_quota_project=conf_d.get("billing", {}).get("quota_project"),
        adc=adc.result(),
    )


def list_projects() -> list[tuple[str, str]]:
    rows = _gcloud_json("projects", "list", "--sort-by=projectId") or []
    return [(r["projectId"], r.get("name", "")) for r in rows]


def is_wsl() -> bool:
    return Path("/proc/sys/fs/binfmt_misc/WSLInterop").exists()


def _ensure_launcher() -> Path:
    if not LAUNCHER.exists() or LAUNCHER.read_text() != LAUNCHER_BODY:
        LAUNCHER.parent.mkdir(parents=True, exist_ok=True)
        tmp = LAUNCHER.with_suffix(".tmp")
        tmp.write_text(LAUNCHER_BODY)
        tmp.chmod(0o755)
        tmp.replace(LAUNCHER)
    return LAUNCHER


def default_login_mode() -> LoginMode:
    return "code" if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY") else "browser"


def step_env(step: Step) -> dict[str, str]:
    env = dict(os.environ)
    if step.interactive and "--no-launch-browser" not in step.argv and is_wsl() and env.get("DISPLAY"):
        env["BROWSER"] = str(_ensure_launcher())
    return env


def run_tty(step: Step) -> int:
    print(f"\n$ {' '.join(step.argv)}", flush=True)
    return subprocess.run(step.argv, env=step_env(step)).returncode


def run_captured(step: Step) -> tuple[int, str]:
    p = subprocess.run(step.argv, env=step_env(step), capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- CLI

MAX_ROUNDS = 4


def format_state(s: AuthState) -> str:
    dot = {"ok": "ok", "reauth": "재인증 필요", "missing": "없음"}
    return "\n".join(
        [
            f"config    {s.config}",
            f"account   {s.account or '-'}  ({dot[s.user_health]})",
            f"ADC       {s.adc.account or '-'}  ({dot[s.adc.health]})",
            f"project   {s.project or '-'}",
            f"quota     CLI: {s.cli_quota_project or '-'}   ADC: {s.adc.quota_project or '-'}",
        ]
    )


def cli_status() -> int:
    s = read_state()
    print(format_state(s))
    for p in diagnose(s):
        print(f"! {p}")
    return 1 if plan_fix(s, default_login_mode()) else 0


def cli_fix(mode: LoginMode) -> int:
    seen: set[Step] = set()
    for _ in range(MAX_ROUNDS):
        s = read_state()
        steps = plan_fix(s, mode)
        if not steps:
            print(format_state(s))
            print("정상")
            return 0
        for step in steps:
            if step in seen:
                print(f"진전 없음: {step.label}", file=sys.stderr)
                return 1
            seen.add(step)
            print(f"→ {step.label}")
            if run_tty(step) != 0:
                return 1
    return 1


MODE_FLAGS: dict[str, LoginMode] = {"--no-launch-browser": "code", "--launch-browser": "browser"}


def main() -> int:
    args = sys.argv[1:]
    mode = next((MODE_FLAGS[a] for a in args if a in MODE_FLAGS), default_login_mode())
    rest = [a for a in args if a not in MODE_FLAGS]
    cmd = rest[0] if rest else "tui"
    if cmd == "status":
        return cli_status()
    if cmd == "fix":
        return cli_fix(mode)
    if cmd == "tui":
        from gauth.tui import GauthApp

        GauthApp(mode).run()
        return 0
    print(__doc__)
    return 2
