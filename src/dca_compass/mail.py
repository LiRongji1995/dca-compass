"""从你自己的 Gmail 发信给自己，只用来送达私有站点更换后的密码（做法同龙脉）。

收件地址在 data/publish/mail.json（{"address": ..., "keychain_service": ...}，不进 Git），发件人 = 收件人。
Gmail 应用专用密码只在 macOS 钥匙串里（默认沿用龙脉的 longmai-gmail，账户 = 地址），不写进任何文件。
"""

from __future__ import annotations

import json
import smtplib
import subprocess
from email.message import EmailMessage
from pathlib import Path

DEFAULT_SERVICE = "longmai-gmail"
SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 465


def config_path() -> Path:
    from .publish import root
    return root() / "mail.json"


def _config() -> dict:
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def address() -> str | None:
    return _config().get("address") or None


def service() -> str:
    return _config().get("keychain_service") or DEFAULT_SERVICE


def app_password(addr: str, runner=subprocess.run) -> str | None:
    r = runner(["security", "find-generic-password", "-s", service(), "-a", addr, "-w"],
               capture_output=True, text=True)
    value = (r.stdout or "").strip().replace(" ", "")
    return value if r.returncode == 0 and value else None


def configured() -> bool:
    addr = address()
    return bool(addr) and app_password(addr) is not None


def _login_info() -> tuple[str, str]:
    addr = address()
    if not addr:
        raise RuntimeError(f"没有设置收件地址（{config_path()}）")
    secret = app_password(addr)
    if not secret:
        raise RuntimeError(f"钥匙串里没有 {service()} 的 Gmail 应用专用密码")
    return addr, secret


def check(smtp=smtplib.SMTP_SSL) -> None:
    """只登录不发信；连不上或被拒就抛异常。换密码前先确认，避免新密码发不出去把你锁在外面。"""
    addr, secret = _login_info()
    with smtp(SMTP_HOST, SMTP_PORT, timeout=30) as server:
        server.login(addr, secret)


def send(subject: str, body: str, smtp=smtplib.SMTP_SSL) -> None:
    addr, secret = _login_info()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = addr, addr, subject
    msg.set_content(body)
    with smtp(SMTP_HOST, SMTP_PORT, timeout=30) as server:
        server.login(addr, secret)
        server.send_message(msg)
