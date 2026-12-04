"""每日定时任务（macOS launchd）：美股收盘后更新行情、生成页面、上传私有站点。

launchd 每小时叫醒一次 `dca-schedule run`（Mac 睡眠时错过的，醒来后补一次）。是否真的干活由程序自己判断：
最近一个应已收盘的美股交易日（纽约时间工作日 17:00 之后）还没有成功跑过，才运行
    dca-backup create → dca-update → dca-page →（已设密码时）dca-publish --deploy --no-render
所以和本机时区、夏令时无关，换时区不用重装；某一步失败，下个小时自动重试，同一个交易日只通知一次。
每次醒来还会检查站点密码：用满 3 天且邮件已设置，就运行 dca-publish --rotate（换密码、上传、发邮件）；
失败下个小时重试，同一天只通知一次。

日志在 data/schedule/logs/，最近一次状态在 data/schedule/status.json（换密码的状态在 rotate.json）；
失败时弹 macOS 通知，页面顶部也会列出来。

云端运行（2026-12-04 起，cloudsync.py）：data 目录是私有数据仓库的检出（有 data/cloud.json）时，每日任务由
GitHub 云端机器跑（.github/workflows/cloud-daily.yml），Mac 上这个每小时的任务只做两件事：拉取最新数据重建本机数据库
（给 Streamlit 看板用），和到期换站点密码（Gmail 应用专用密码只在 Mac 的钥匙串里）。
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import signal
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
READY = (17, 0)          # 纽约时间几点之后认为当天日线已可取（16:00 收盘）
LABEL = "com.dca-compass.daily"
INTERVAL = 3600          # 秒：launchd 叫醒间隔
STEP_TIMEOUT = 30 * 60   # 秒：单步超时
CAFFEINATE = "/usr/bin/caffeinate"
NODE_DIRS = ("/usr/local/bin", "/opt/homebrew/bin")


def root() -> Path:
    from .config import ROOT
    return ROOT / "data" / "schedule"


def status_file() -> Path:
    return root() / "status.json"


def rotate_status_file() -> Path:
    """换密码的状态单独放：只在 Mac 上写，不进数据仓库，免得和云端写的 status.json 冲突。"""
    return root() / "rotate.json"


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


# ---------- 什么时候该跑 ----------

def target_session(now: datetime) -> date:
    """最近一个应当已经有日线的美股交易日（只看周末，不处理节假日：节假日跑一次也只是没有新数据）。"""
    ny = now.astimezone(NY)
    d = ny.date()
    if (ny.hour, ny.minute) < READY:
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def load_status() -> dict:
    try:
        return json.loads(status_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_status(status: dict, path: Path | None = None) -> None:
    path = path or status_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_rotate_status() -> dict:
    try:
        return json.loads(rotate_status_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        old = load_status()  # 2026-12-04 之前记在 status.json 里
        return {k: old[k] for k in ("last_rotate", "rotate_error", "rotate_error_day") if k in old}


def is_due(status: dict, target: date) -> bool:
    return status.get("last_success_session") != target.isoformat()


# ---------- 运行 ----------

def steps() -> list[tuple[str, list[str]]]:
    from .publish import password_file
    py = [sys.executable, "-m"]
    out = [("备份数据", py + ["dca_compass.backup", "create"]),   # 先备份，更新出问题时可以恢复
           ("更新行情", py + ["dca_compass.update"]), ("生成页面", py + ["dca_compass.report"])]
    if password_file().exists() or cloud_deploy():
        out.append(("上传站点", py + ["dca_compass.publish", "--deploy", "--no-render"]))
    return out


def cloud_deploy() -> bool:
    """云端机器上没有密码文件，但站点密码早已设在 Cloudflare：有 API 令牌就上传。"""
    from .cloudsync import on_runner
    return on_runner() and bool(os.environ.get("CLOUDFLARE_API_TOKEN"))


def _env(extra: dict | None = None) -> dict:
    env = dict(os.environ, **(extra or {}))
    dirs = [d for d in NODE_DIRS if Path(d).exists()]
    env["PATH"] = os.pathsep.join(dirs + [env.get("PATH", "/usr/bin:/bin")])
    env["PYTHONUNBUFFERED"] = "1"
    return env


def run_step(cmd: list[str], log, extra: dict | None = None, timeout: float = STEP_TIMEOUT) -> int:
    """一步一个进程组；超时整组停掉。macOS 上用 caffeinate 防止运行中途睡眠。"""
    from .config import ROOT
    if Path(CAFFEINATE).exists():
        cmd = [CAFFEINATE, "-i", "-s", *cmd]
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT, env=_env(extra), start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        log.write(f"超时：超过 {timeout / 60:.0f} 分钟仍未结束，已停止\n")
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
        return 124


def notify(title: str, message: str) -> None:
    if sys.platform != "darwin":  # 云端机器上没有通知；结果写在运行记录里
        return
    text = message.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e", f'display notification "{text}" with title "{title}"'],
                   check=False, capture_output=True)


def run(now: datetime | None = None, force: bool = False, runner=run_step, notifier=notify,
        step_list=None, rotation_due=None) -> int:
    now = now or datetime.now(tz=NY)
    from . import cloudsync
    if cloudsync.enabled() and not cloudsync.on_runner():
        # 云端负责每日任务；Mac 只拉取数据、到期换密码
        code = cloudsync.pull(log=lambda m: None)
        return run_rotation(now, runner, notifier, rotation_due) or code
    code = run_daily(now, force, runner, notifier, step_list)
    if cloudsync.on_runner():
        return code
    return run_rotation(now, runner, notifier, rotation_due) or code


def _rotation_due() -> bool:
    from . import mail, publish
    return publish.rotation_due() and mail.address() is not None


def run_rotation(now: datetime, runner=run_step, notifier=notify, due=None) -> int:
    """站点密码到期就换（dca-publish --rotate 自己会再判断一次是否到期）。"""
    if not (due or _rotation_due)():
        return 0
    logs = root() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / f"mac-{now.astimezone(NY):%Y-%m-%d}.log"
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S}（本机时间）更换站点密码 =====\n")
        log.flush()
        code = runner([sys.executable, "-m", "dca_compass.publish", "--rotate"], log, {})
        log.write(f"--- 更换密码 退出码 {code}\n")
    status = load_rotate_status()
    today = datetime.now().date().isoformat()
    if code:
        first_today = status.get("rotate_error_day") != today
        status.update(rotate_error=f"更换站点密码失败（退出码 {code}）", rotate_error_day=today)
        save_status(status, rotate_status_file())
        if first_today:
            notifier("DCA Compass 定时任务", f"更换站点密码失败，旧密码仍有效，下个小时重试。日志：data/schedule/logs/{log_path.name}")
        return 1
    status.update(last_rotate=datetime.now().isoformat(timespec="seconds"), rotate_error=None, rotate_error_day=None)
    save_status(status, rotate_status_file())
    return 0


def run_daily(now: datetime, force: bool = False, runner=run_step, notifier=notify, step_list=None) -> int:
    target = target_session(now)
    status = load_status()
    if not force and not is_due(status, target):
        return 0

    logs = root() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / f"{now.astimezone(NY):%Y-%m-%d}.log"
    failed = None
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S}（本机时间）目标交易日 {target} =====\n")
        for name, cmd in (step_list if step_list is not None else steps()):
            log.write(f"--- {name}\n")
            log.flush()
            extra = {"DCA_SCHEDULED": "1", **({"DCA_RUN_ERROR": failed} if failed else {})}
            code = runner(cmd, log, extra)
            log.write(f"--- {name} 退出码 {code}\n")
            # 更新失败（部分标的拉不到）也照样生成、上传页面，页面会列出问题；但这次不算成功，下个小时重试
            if code and failed is None:
                failed = f"{name}失败（退出码 {code}）"

    status.update(last_run=datetime.now().isoformat(timespec="seconds"), last_session=target.isoformat(),
                  last_log=log_path.name)
    if failed:
        first_for_session = status.get("last_error_session") != target.isoformat()
        status.update(last_error=failed, last_error_session=target.isoformat())
        save_status(status)
        if first_for_session:
            notifier("DCA Compass 定时任务", f"{failed}，下个小时自动重试。日志：data/schedule/logs/{log_path.name}")
        return 1
    status.update(last_success=status["last_run"], last_success_session=target.isoformat(), last_error=None,
                  last_error_session=None)
    save_status(status)
    return 0


def problem() -> str | None:
    """给页面用：定时任务最近一次失败的说明，没有就是 None。
    定时任务运行中生成页面时，看的是这一次前面步骤的结果（环境变量），不是上一次的状态。"""
    if os.environ.get("DCA_SCHEDULED"):
        err = os.environ.get("DCA_RUN_ERROR")
        return f"定时任务：{err}（会自动重试）" if err else None
    status = load_status()
    if not status or not agent_path().exists():
        return None
    if status.get("last_error"):
        return f"定时任务：{status['last_error']}（{status.get('last_run', '')[:16].replace('T', ' ')}，会自动重试）"
    return None


# ---------- 安装 ----------

def plist() -> dict:
    from .config import ROOT
    logs = root() / "logs"
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "dca_compass.schedule", "run"],
        "StartInterval": INTERVAL,
        "RunAtLoad": True,
        "WorkingDirectory": str(ROOT),
        "StandardOutPath": str(logs / "launchd.log"),
        "StandardErrorPath": str(logs / "launchd.log"),
        "EnvironmentVariables": {"PATH": os.pathsep.join([*NODE_DIRS, "/usr/bin", "/bin", "/usr/sbin", "/sbin"])},
    }


def _launchctl(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], check=check, capture_output=True, text=True)


def install() -> None:
    path = agent_path()
    (root() / "logs").mkdir(parents=True, exist_ok=True)
    if path.exists():
        _launchctl("bootout", f"gui/{os.getuid()}", str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump(plist(), f)
    _launchctl("bootstrap", f"gui/{os.getuid()}", str(path), check=True)
    print(f"已安装：{path}\n每小时检查一次，美股收盘后（纽约时间 17:00 起）更新、生成页面并上传。")


def uninstall() -> None:
    path = agent_path()
    if path.exists():
        _launchctl("bootout", f"gui/{os.getuid()}", str(path))
        path.unlink()
        print(f"已卸载：{path}")
    else:
        print("没有安装定时任务")


def show_status(now: datetime | None = None) -> None:
    now = now or datetime.now(tz=NY)
    loaded = _launchctl("print", f"gui/{os.getuid()}/{LABEL}").returncode == 0
    print(f"定时任务：{'已安装并加载' if loaded else ('已安装但未加载' if agent_path().exists() else '未安装')}")
    s = load_status()
    r = load_rotate_status()
    from . import cloudsync
    if cloudsync.enabled():
        print("云端运行已启用：每日任务在 GitHub 云端跑，Mac 只拉取数据和换密码（dca-sync status 看同步情况）")
    target = target_session(now)
    print(f"当前目标交易日：{target}（{'已完成' if not is_due(s, target) else '待运行'}）")
    print(f"上次运行：{s.get('last_run', '—')}  上次成功：{s.get('last_success', '—')}")
    from . import mail, publish
    age = publish.password_age_days()
    if age is not None:
        print(f"站点密码已用 {age:.1f} 天（满 {publish.ROTATE_DAYS} 天自动更换"
              f"{'并发邮件' if mail.address() else '：未设置邮件，不会自动换'}）  上次自动更换：{r.get('last_rotate', '—')}")
    if r.get("rotate_error"):
        print(f"换密码失败：{r['rotate_error']}")
    if s.get("last_error"):
        print(f"上次失败：{s['last_error']}  日志：data/schedule/logs/{s.get('last_log', '')}")


def main() -> None:
    parser = argparse.ArgumentParser(description="每日定时任务（launchd）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install", help="安装并启动")
    sub.add_parser("uninstall", help="停止并删除")
    sub.add_parser("status", help="查看状态")
    r = sub.add_parser("run", help="到时间就运行一次（launchd 调用）")
    r.add_argument("--force", action="store_true", help="不管今天是否已成功，立即运行")
    args = parser.parse_args()
    if args.cmd == "install":
        install()
    elif args.cmd == "uninstall":
        uninstall()
    elif args.cmd == "status":
        show_status()
    else:
        sys.exit(run(force=args.force))


if __name__ == "__main__":
    main()
