from dataclasses import replace

from gauth.core import Adc, AuthState, diagnose, login_step, plan_fix, plan_switch_project

OK = AuthState(
    config="default",
    configs=("default",),
    account="a@x.com",
    accounts=("a@x.com",),
    user_health="ok",
    project="p1",
    cli_quota_project=None,
    adc=Adc("ok", "a@x.com", "p1"),
)


def argv_of(steps):
    return [s.argv for s in steps]


def test_healthy_state_needs_nothing():
    assert plan_fix(OK, "browser") == []
    assert diagnose(OK) == []


def test_expired_user_logs_in_once_with_adc():
    steps = plan_fix(replace(OK, user_health="reauth"), "browser")
    assert argv_of(steps) == [("gcloud", "auth", "login", "--update-adc", "--force", "a@x.com")]
    assert steps[0].interactive


def test_expired_adc_only_still_single_login():
    steps = plan_fix(replace(OK, adc=Adc("reauth", None, "p1")), "browser")
    assert argv_of(steps) == [("gcloud", "auth", "login", "--update-adc", "--force", "a@x.com")]


def test_login_wiped_quota_then_fix_restores_it():
    # gcloud auth login --update-adc drops quota_project_id (observed 2026-12-13)
    steps = plan_fix(replace(OK, adc=Adc("ok", "a@x.com", None)), "browser")
    assert argv_of(steps) == [("gcloud", "auth", "application-default", "set-quota-project", "p1")]


def test_adc_on_other_account_triggers_login():
    steps = plan_fix(replace(OK, adc=Adc("ok", "b@x.com", "p1")), "browser")
    assert steps[0].interactive


def test_no_account_logs_in_without_account_arg():
    steps = plan_fix(replace(OK, account=None, user_health="missing"), "browser")
    assert argv_of(steps) == [("gcloud", "auth", "login", "--update-adc", "--force")]


def test_switch_project_moves_adc_quota_too():
    steps = plan_switch_project(OK, "p2", with_adc_quota=True)
    assert argv_of(steps) == [
        ("gcloud", "config", "set", "project", "p2"),
        ("gcloud", "auth", "application-default", "set-quota-project", "p2"),
    ]


def test_switch_to_current_project_is_noop():
    assert plan_switch_project(OK, "p1", with_adc_quota=True) == []


def test_code_mode_login_pastes_a_code():
    steps = plan_fix(replace(OK, adc=Adc("reauth", None, "p1")), "code")
    assert argv_of(steps) == [("gcloud", "auth", "login", "--update-adc", "--force", "--no-launch-browser", "a@x.com")]


def test_new_account_login_respects_mode():
    assert "--no-launch-browser" in login_step(None, "code").argv
    assert "--no-launch-browser" not in login_step(None, "browser").argv
