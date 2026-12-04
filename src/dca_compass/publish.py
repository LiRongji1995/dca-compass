"""私有站点：把 data/pages/ 下生成好的页面上传到 Cloudflare Pages，前面有一道密码门。

做法照搬龙脉：计算全在本机，只上传渲染好的 HTML。密码在本机生成，存在 data/publish/password.txt（权限 600），
同时作为加密的 SITE_PASSWORD secret 存在 Cloudflare 上；没有这个 secret，密码门拒绝所有请求。
程序从不打印密码，除非你自己运行 dca-publish --show-password。
每 3 天自动换一次密码（dca-publish --rotate，由定时任务调用），新密码从你的 Gmail 发给你自己（见 mail.py）。
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_PROJECT = "dca-compass"
WRANGLER = ["npx", "--yes", "wrangler@3"]
NODE_DIRS = ("/usr/local/bin", "/opt/homebrew/bin")   # 定时任务启动时 PATH 很短
LOCAL = "（本机目录）"
HEADERS = "/*\n  X-Robots-Tag: noindex, nofollow, noarchive\n  Referrer-Policy: no-referrer\n"
ROBOTS = "User-agent: *\nDisallow: /\n"
GATE = Path(__file__).parent / "site" / "_middleware.js"
ROTATE_DAYS = 3        # 每 3 天换一次密码
ROTATE_SLACK = 0.05    # 天：早一点点也算到期
DEPLOY_TRIES = 2
RETRY_PAUSE = 30  # 秒


def root() -> Path:
    from .config import ROOT
    return ROOT / "data" / "publish"


def password_file() -> Path:
    return root() / "password.txt"


def project_name() -> str:
    from .config import load_settings
    return (load_settings().get("publish") or {}).get("project", DEFAULT_PROJECT)


def scrub(text: str, roots: list[str] | None = None) -> str:
    """把本机路径换成中性文字，避免用户名、目录结构上传出去。"""
    from .config import ROOT
    roots = roots or [str(ROOT.resolve()), str(ROOT), str(Path.home())]
    for r in sorted(set(roots), key=len, reverse=True):
        text = text.replace(r, LOCAL)
    return re.sub(r"file://\S*?(?=[\"'<\s])", LOCAL, text)


def export(src: Path, out: Path) -> dict:
    """src 里的 html → out/（站点）+ out/../functions/_middleware.js（密码门）。每次重写。"""
    if not (src / "index.html").exists():
        raise FileNotFoundError("还没有页面（先运行 dca-page）")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    files = list(src.glob("*.html"))
    for p in files:
        (out / p.name).write_text(scrub(p.read_text(encoding="utf-8")), encoding="utf-8")
    from .report import HISTORY_DIR
    if (src / HISTORY_DIR).is_dir():  # 每个标的的全部历史（点开大图时才加载）
        shutil.copytree(src / HISTORY_DIR, out / HISTORY_DIR)
        files += list((src / HISTORY_DIR).glob("*.json"))
    (out / "_headers").write_text(HEADERS)
    (out / "robots.txt").write_text(ROBOTS)
    functions = out.parent / "functions"
    functions.mkdir(exist_ok=True)
    shutil.copyfile(GATE, functions / "_middleware.js")
    leaks = [p.name for p in out.glob("*.html") if "/Users/" in p.read_text(encoding="utf-8")]
    return {"out": out, "files": len(files), "leaks": leaks}


def new_password(path: Path, value: str | None = None) -> Path:
    """写密码文件（权限 600）。从不打印。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write((value or secrets.token_urlsafe(18)) + "\n")
    os.chmod(path, 0o600)
    return path


def password_age_days(now: float | None = None) -> float | None:
    path = password_file()
    if not path.exists():
        return None
    return ((now or time.time()) - path.stat().st_mtime) / 86400


def rotation_due(now: float | None = None) -> bool:
    age = password_age_days(now)
    return age is not None and age >= ROTATE_DAYS - ROTATE_SLACK


def mail_body(value: str, project: str) -> str:
    return (f"DCA Compass 私有站点的密码已更换。\n\n网址：https://{project}.pages.dev\n新密码：{value}\n\n"
            f"旧密码和已登录的设备都已失效，打开网址输入新密码即可。\n"
            f"刚收到邮件时如果提示密码不对，等 1-2 分钟再试（Cloudflare 切换需要一点时间）。\n"
            f"下一次更换约在 {ROTATE_DAYS} 天后。这封邮件由你的 Mac 上的定时任务自动发送。\n")


def rotate(project: str, runner=subprocess.run, send=None, check=None, log=print, force: bool = False) -> int:
    """到期（或 force）时：先确认 Gmail 能登录 → 新密码设到 Cloudflare → 存本机文件 → 重新上传（secret 只对新部署生效）
    → 发邮件。Cloudflare 接受之前不动本机文件；Gmail 登录不上就不换，免得新密码送不到。"""
    from . import mail
    from .report import pages_dir
    send, check = send or mail.send, check or mail.check
    age = password_age_days()
    if age is None:
        log("还没有密码（先运行 dca-publish --new-password），不更换")
        return 1
    if not force and not rotation_due():
        log(f"密码已用 {age:.1f} 天，未到 {ROTATE_DAYS} 天，不更换")
        return 0
    try:
        check()
    except Exception as error:
        log(f"连不上 Gmail 或登录失败（{type(error).__name__}: {error}），本次不更换密码，旧密码仍有效")
        return 1
    value = secrets.token_urlsafe(18)
    root().mkdir(parents=True, exist_ok=True)
    code = push_password(project, value, runner)
    if code:
        log(f"新密码设置到 Cloudflare 失败（退出码 {code}），旧密码仍有效")
        return code
    new_password(password_file(), value)
    if (pages_dir() / "index.html").exists():
        export(pages_dir(), root() / "site")
        code = deploy(project, runner, log)
        if code:
            log(f"上传失败（退出码 {code}）：站点在下次上传后才用新密码")
    try:
        send("DCA Compass 站点新密码", mail_body(value, project))
        log("新密码已发到你的邮箱")
    except Exception as error:
        log(f"邮件发送失败（{type(error).__name__}）；新密码只在本机文件 {password_file()}")
        return 1
    return code


def _env() -> dict:
    env = dict(os.environ)
    found = shutil.which("npx")
    dirs = [str(Path(found).parent)] if found else [d for d in NODE_DIRS if (Path(d) / "npx").exists()]
    env["PATH"] = os.pathsep.join(dirs + [env.get("PATH", "/usr/bin:/bin")])
    return env


def _clean(line: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", line)


def ensure_project(project: str, runner=subprocess.run, log=print) -> int:
    """Cloudflare 上没有这个 Pages 项目就建一个（生产分支 main）。"""
    listed = runner([*WRANGLER, "pages", "project", "list"], text=True, capture_output=True, env=_env())
    if listed.returncode:
        log("查询 Pages 项目失败：" + _clean((listed.stderr or listed.stdout or "").strip()[-300:]))
        return listed.returncode
    if re.search(rf"(?<![\w-]){re.escape(project)}(?![\w-])", listed.stdout or ""):
        return 0
    log(f"新建 Cloudflare Pages 项目 {project}")
    made = runner([*WRANGLER, "pages", "project", "create", project, "--production-branch", "main"],
                  text=True, capture_output=True, env=_env())
    if made.returncode:
        log("新建失败：" + _clean((made.stderr or made.stdout or "").strip()[-300:]))
    return made.returncode


def push_password(project: str, value: str, runner=subprocess.run) -> int:
    result = runner([*WRANGLER, "pages", "secret", "put", "SITE_PASSWORD", "--project-name", project],
                    input=value, text=True, capture_output=True, cwd=root(), env=_env())
    return result.returncode


def deploy(project: str, runner=subprocess.run, log=print, pause=time.sleep) -> int:
    """上传 data/publish/site（密码门在 data/publish/functions）。失败重试一次。"""
    code = 1
    for attempt in range(1, DEPLOY_TRIES + 1):
        result = runner([*WRANGLER, "pages", "deploy", "site", "--project-name", project, "--branch", "main",
                         "--commit-dirty=true"], text=True, capture_output=True, cwd=root(), env=_env())
        tail = (result.stdout or "").strip().splitlines()[-2:] + (result.stderr or "").strip().splitlines()[-3:]
        for line in tail:
            log(_clean(line))
        code = result.returncode
        if code == 0 or attempt == DEPLOY_TRIES:
            break
        log(f"上传失败（退出码 {code}），{RETRY_PAUSE} 秒后重试一次")
        pause(RETRY_PAUSE)
    return code


def main() -> None:
    from .report import pages_dir, render

    parser = argparse.ArgumentParser(description="把页面上传到 Cloudflare Pages 私有站点（有密码门）")
    parser.add_argument("--deploy", action="store_true", help="生成页面并上传")
    parser.add_argument("--new-password", action="store_true",
                        help="生成新密码并设置到 Cloudflare（首次使用或想换密码时）；旧密码和已登录设备失效")
    parser.add_argument("--show-password", action="store_true", help="在终端显示当前密码（只给你自己看）")
    parser.add_argument("--no-render", action="store_true", help="不重新生成页面，直接上传已有的")
    parser.add_argument("--rotate", action="store_true",
                        help=f"密码用满 {ROTATE_DAYS} 天就换新的并发邮件（定时任务调用）；加 --force 立即换")
    parser.add_argument("--force", action="store_true", help="配合 --rotate：不管用了几天，立即换")
    args = parser.parse_args()
    project = project_name()

    if args.show_password:
        if not password_file().exists():
            sys.exit("还没有密码，先运行 dca-publish --new-password")
        print(password_file().read_text().strip())
        return
    if args.rotate:
        sys.exit(rotate(project, force=args.force))
    if not (args.deploy or args.new_password):
        parser.print_help()
        return

    from .schedule import cloud_deploy
    if args.new_password or not (password_file().exists() or cloud_deploy()):
        if not args.new_password:
            sys.exit("还没有密码：先运行 dca-publish --new-password（会顺带上传一次页面）")
        if ensure_project(project):
            sys.exit(1)
        value = secrets.token_urlsafe(18)
        root().mkdir(parents=True, exist_ok=True)
        if push_password(project, value):
            sys.exit("新密码设置到 Cloudflare 失败，旧密码（如有）仍有效")
        new_password(password_file(), value)
        print(f"新密码已设置并存到 {password_file()}（查看：dca-publish --show-password）")

    if not args.no_render:
        render()
    info = export(pages_dir(), root() / "site")
    if info["leaks"]:
        sys.exit(f"页面里还有本机路径，未上传：{info['leaks']}")
    if ensure_project(project):
        sys.exit(1)
    code = deploy(project)
    if code == 0:
        print(f"已上传：https://{project}.pages.dev")
    sys.exit(code)


if __name__ == "__main__":
    main()
