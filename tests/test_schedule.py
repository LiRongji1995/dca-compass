from datetime import date, datetime

import pytest

from dca_compass import schedule
from dca_compass.schedule import NY, target_session


def ny(*args) -> datetime:
    return datetime(*args, tzinfo=NY)


def test_target_session():
    assert target_session(ny(2024, 6, 12, 16, 59)) == date(2024, 6, 11)  # 周三收盘前 -> 周二
    assert target_session(ny(2024, 6, 12, 17, 0)) == date(2024, 6, 12)
    assert target_session(ny(2024, 6, 15, 12, 0)) == date(2024, 6, 14)   # 周六 -> 周五
    assert target_session(ny(2024, 6, 17, 9, 0)) == date(2024, 6, 14)    # 周一开盘前 -> 上周五


def test_target_session_any_local_timezone():
    from zoneinfo import ZoneInfo
    london = datetime(2024, 6, 12, 22, 30, tzinfo=ZoneInfo("Europe/London"))   # 纽约 17:30
    shanghai = datetime(2024, 6, 13, 5, 30, tzinfo=ZoneInfo("Asia/Shanghai"))  # 纽约 17:30
    assert target_session(london) == target_session(shanghai) == date(2024, 6, 12)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "root", lambda: tmp_path / "schedule")
    from dca_compass import cloudsync
    monkeypatch.setattr(cloudsync, "enabled", lambda path=None: False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return tmp_path


STEPS = [("更新行情", ["u"]), ("生成页面", ["p"])]


def test_run_success_then_skip_until_next_session(home):
    calls = []
    runner = lambda cmd, log, extra: calls.append((cmd, dict(extra))) or 0
    assert schedule.run_daily(ny(2024, 6, 12, 18, 0), runner=runner, step_list=STEPS) == 0
    assert [c for c, _ in calls] == [["u"], ["p"]]
    assert all(e == {"DCA_SCHEDULED": "1"} for _, e in calls)
    assert schedule.load_status()["last_success_session"] == "2024-06-12"

    calls.clear()
    assert schedule.run_daily(ny(2024, 6, 12, 19, 0), runner=runner, step_list=STEPS) == 0
    assert calls == []  # 同一交易日已成功，不再跑
    schedule.run_daily(ny(2024, 6, 13, 18, 0), runner=runner, step_list=STEPS)
    assert len(calls) == 2


def test_failure_keeps_going_retries_and_notifies_once(home):
    notes, calls = [], []

    def runner(cmd, log, extra):
        calls.append((cmd, dict(extra)))
        return 1 if cmd == ["u"] else 0

    notifier = lambda title, msg: notes.append(msg)
    assert schedule.run_daily(ny(2024, 6, 12, 18, 0), runner=runner, notifier=notifier, step_list=STEPS) == 1
    assert [c for c, _ in calls] == [["u"], ["p"]]                     # 更新失败也生成页面
    assert calls[1][1]["DCA_RUN_ERROR"].startswith("更新行情失败")     # 页面能知道这一次失败了
    assert len(notes) == 1
    assert schedule.run_daily(ny(2024, 6, 12, 19, 0), runner=runner, notifier=notifier, step_list=STEPS) == 1
    assert len(notes) == 1                                              # 同一交易日只通知一次
    ok = lambda cmd, log, extra: 0
    assert schedule.run_daily(ny(2024, 6, 12, 20, 0), runner=ok, notifier=notifier, step_list=STEPS) == 0
    assert schedule.load_status()["last_error"] is None


def test_problem_during_scheduled_run_uses_this_run(home, monkeypatch):
    monkeypatch.setenv("DCA_SCHEDULED", "1")
    monkeypatch.delenv("DCA_RUN_ERROR", raising=False)
    schedule.save_status({"last_error": "旧的失败"})
    assert schedule.problem() is None
    monkeypatch.setenv("DCA_RUN_ERROR", "更新行情失败（退出码 1）")
    assert "更新行情失败" in schedule.problem()


def test_plist_runs_module_hourly():
    p = schedule.plist()
    assert p["ProgramArguments"][1:] == ["-m", "dca_compass.schedule", "run"]
    assert p["StartInterval"] == 3600 and p["RunAtLoad"]


def test_rotation_runs_only_when_due_and_notifies_once_a_day(home):
    calls, notes = [], []
    runner = lambda cmd, log, extra: calls.append(cmd) or 1
    notifier = lambda title, msg: notes.append(msg)
    assert schedule.run_rotation(ny(2024, 6, 12, 10, 0), runner, notifier, due=lambda: False) == 0
    assert calls == []
    assert schedule.run_rotation(ny(2024, 6, 12, 10, 0), runner, notifier, due=lambda: True) == 1
    assert calls[0][-1] == "--rotate" and len(notes) == 1
    schedule.run_rotation(ny(2024, 6, 12, 11, 0), runner, notifier, due=lambda: True)
    assert len(notes) == 1
    ok = lambda cmd, log, extra: 0
    assert schedule.run_rotation(ny(2024, 6, 12, 12, 0), ok, notifier, due=lambda: True) == 0
    assert schedule.load_rotate_status()["rotate_error"] is None


def test_run_combines_daily_and_rotation(home):
    ok = lambda cmd, log, extra: 0
    assert schedule.run(ny(2024, 6, 12, 18, 0), runner=ok, step_list=STEPS, rotation_due=lambda: False) == 0


def test_mac_in_cloud_mode_only_pulls_and_rotates(home, monkeypatch):
    from dca_compass import cloudsync
    monkeypatch.setattr(cloudsync, "enabled", lambda path=None: True)
    pulls = []
    monkeypatch.setattr(cloudsync, "pull", lambda log=None: pulls.append(1) or 0)
    calls = []
    runner = lambda cmd, log, extra: calls.append(cmd) or 0
    assert schedule.run(ny(2024, 6, 12, 18, 0), runner=runner, notifier=lambda *a: None,
                        step_list=STEPS, rotation_due=lambda: True) == 0
    assert pulls == [1] and calls == [[__import__("sys").executable, "-m", "dca_compass.publish", "--rotate"]]
    assert not schedule.status_file().exists() and schedule.rotate_status_file().exists()


def test_runner_runs_daily_but_never_rotates(home, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    calls = []
    runner = lambda cmd, log, extra: calls.append(cmd) or 0
    assert schedule.run(ny(2024, 6, 12, 18, 0), runner=runner, notifier=lambda *a: None,
                        step_list=STEPS, rotation_due=lambda: True) == 0
    assert calls == [["u"], ["p"]]
