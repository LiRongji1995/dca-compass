"""云端运行（2026-12-04 你的决定）：每日任务在 GitHub 云端机器上跑，Mac 关机也照常更新、上传页面。

data 目录是私有数据仓库（DATA_REPO）的检出。数据库本身不进仓库：每张表按主键排序导出成 CSV（tables/），
每天只多几行，git 记的差异很小，仓库历史就是备份。拉取后由 CSV 重建 data/dca.db。

    dca-sync init <remote>   Mac 上第一次：把现有数据导出、推到空的私有仓库，并写下 cloud.json（启用云端）
    dca-sync pull            拉取最新数据并重建数据库（云端每次运行前、Mac 每小时）
    dca-sync push            导出数据库并上传（云端每次运行后）
    dca-sync status          本机和仓库差多少

不上传的（IGNORED）：数据库文件本身、本机备份、站点密码和邮箱地址（publish/）、Mac 换密码的记录。
上传被拒且无法自动合并时停下报错，不强推、不覆盖。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

DATA_REPO = "LiRongji1995/dca-data"
MARKER = "cloud.json"
TABLES_DIR = "tables"
IMPORTED = ".imported"          # 记录上次重建数据库时的提交，没变就不重建
NULL = r"\N"
IGNORED = ("dca.db", "dca.db-*", "*.db.tmp", "backups/", "publish/", "schedule/rotate.json", "schedule/logs/launchd.log", "schedule/logs/mac-*",
           IMPORTED, ".DS_Store", "*.tmp", "__pycache__/")
PUSH_TRIES = 3


def home() -> Path:
    from .config import ROOT
    return ROOT / "data"


def db_file() -> Path:
    from .config import db_path
    return db_path()


def enabled(path: Path | None = None) -> bool:
    return ((path or home()) / MARKER).exists()


def on_runner() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


# ---------- 数据库 <-> CSV ----------

def _tables(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    return conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                        "ORDER BY name").fetchall()


def _key(conn: sqlite3.Connection, table: str) -> list[str]:
    info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    return pk or [r[1] for r in info]


def _cell(value) -> str:
    if value is None:
        return NULL
    if isinstance(value, float):
        return repr(value)
    return str(value)


def export(db: Path, out: Path) -> dict[str, int]:
    """每张表一个 CSV（按主键排序）+ schema.sql。返回每张表的行数。"""
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    conn = sqlite3.connect(db)
    try:
        tables = _tables(conn)
        (out / "schema.sql").write_text("".join(f"{sql};\n" for _, sql in tables), encoding="utf-8")
        for name, _ in tables:
            cur = conn.execute(f'SELECT * FROM "{name}" ORDER BY ' + ", ".join(f'"{k}"' for k in _key(conn, name)))
            tmp = out / f"{name}.csv.tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow([d[0] for d in cur.description])
                n = 0
                for row in cur:
                    w.writerow([_cell(v) for v in row])
                    n += 1
            tmp.replace(out / f"{name}.csv")
            counts[name] = n
    finally:
        conn.close()
    return counts


def _convert(decl: str):
    decl = (decl or "").upper()
    if "INT" in decl:
        return int
    if "REAL" in decl or "FLOA" in decl or "DOUB" in decl:
        return float
    return str


def rebuild(src: Path, db: Path) -> dict[str, int]:
    """由 CSV 重建数据库：先写临时文件，完整性检查和行数核对通过后才替换。"""
    tmp = db.with_name(db.name + ".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    counts = {}
    try:
        conn.executescript((src / "schema.sql").read_text(encoding="utf-8"))
        for name, _ in _tables(conn):
            path = src / f"{name}.csv"
            if not path.exists():
                raise FileNotFoundError(f"缺少 {path.name}")
            types = {r[1]: _convert(r[2]) for r in conn.execute(f'PRAGMA table_info("{name}")')}
            with open(path, encoding="utf-8", newline="") as f:
                r = csv.reader(f)
                cols = next(r)
                conv = [types[c] for c in cols]
                rows = [[None if v == NULL else t(v) for t, v in zip(conv, row)] for row in r]
            with conn:
                conn.executemany(f'INSERT INTO "{name}" ({", ".join(cols)}) VALUES ({", ".join("?" * len(cols))})', rows)
            got = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            if got != len(rows):
                raise RuntimeError(f"{name}：写入 {got} 行，CSV 有 {len(rows)} 行")
            counts[name] = got
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("完整性检查没通过")
    except BaseException:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    conn.close()
    tmp.replace(db)
    return counts


# ---------- git ----------

def _git(args: list[str], path: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=path or home(), capture_output=True, text=True)


def _tail(result: subprocess.CompletedProcess) -> str:
    return " ".join(((result.stderr or "") + " " + (result.stdout or "")).split())[-200:]


def is_checkout(path: Path | None = None) -> bool:
    path = path or home()
    return (path / ".git").exists() and _git(["rev-parse", "--is-inside-work-tree"], path).returncode == 0


def _head(path: Path) -> str:
    return _git(["rev-parse", "HEAD"], path).stdout.strip()


def gitignore_text() -> str:
    return "# 由 dca-sync 写入（cloudsync.IGNORED）：这些只留在本机\n" + "\n".join(IGNORED) + "\n"


def init(remote: str, path: Path | None = None, db: Path | None = None, log=print) -> int:
    """把 data 目录变成 remote（空仓库）的检出：导出数据库、写 cloud.json，推送一次。"""
    path, db = path or home(), db or db_file()
    if is_checkout(path):
        log(f"{path} 已经是 git 仓库，不重复初始化")
        return 1
    counts = export(db, path / TABLES_DIR)
    (path / ".gitignore").write_text(gitignore_text(), encoding="utf-8")
    (path / MARKER).write_text(json.dumps({"repo": DATA_REPO, "since": time.strftime("%Y-%m-%d")}) + "\n",
                               encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", remote], ["add", "-A"],
                 ["commit", "-q", "-m", "数据目录初始导入"], ["push", "-q", "-u", "origin", "main"]):
        result = _git(args, path)
        if result.returncode != 0:
            log(f"git {args[0]} 失败：{_tail(result)}")
            return 1
    (path / IMPORTED).write_text(_head(path), encoding="utf-8")
    log(f"已把数据推送到 {remote}（{', '.join(f'{k} {v} 行' for k, v in counts.items())}）")
    return 0


def pull(path: Path | None = None, db: Path | None = None, log=print) -> int:
    path, db = path or home(), db or db_file()
    if not is_checkout(path):
        log("data 目录不是 git 仓库（云端运行还没设置），不同步")
        return 1
    result = _git(["pull", "-q", "--rebase", "--autostash", "origin", "main"], path)
    if result.returncode != 0:
        _git(["rebase", "--abort"], path)
        log(f"拉取失败：{_tail(result)}")
        return 1
    head = _head(path)
    marker = path / IMPORTED
    if db.exists() and marker.exists() and marker.read_text().strip() == head:
        return 0
    try:
        counts = rebuild(path / TABLES_DIR, db)
    except Exception as error:
        log(f"重建数据库失败，原数据库没动：{type(error).__name__}: {error}")
        return 1
    marker.write_text(head, encoding="utf-8")
    log(f"已同步到最新数据（{head[:7]}；{', '.join(f'{k} {v} 行' for k, v in counts.items())}）")
    return 0


def push(message: str, path: Path | None = None, db: Path | None = None, log=print, pause=time.sleep) -> int:
    """导出数据库，提交这次运行写下的东西并上传；被拒时变基到远端再试。"""
    path, db = path or home(), db or db_file()
    if not is_checkout(path):
        log("data 目录不是 git 仓库（云端运行还没设置），不同步")
        return 1
    if db.exists():
        export(db, path / TABLES_DIR)
    _git(["add", "-A"], path)
    if _git(["diff", "--cached", "--quiet"], path).returncode == 0:
        log("没有新数据要上传")
        return 0
    result = _git(["commit", "-q", "-m", message], path)
    if result.returncode != 0:
        log(f"提交失败：{_tail(result)}")
        return 1
    for attempt in range(1, PUSH_TRIES + 1):
        result = _git(["push", "-q", "origin", "HEAD:main"], path)
        if result.returncode == 0:
            (path / IMPORTED).write_text(_head(path), encoding="utf-8")
            log("已上传到数据仓库")
            return 0
        rebase = _git(["pull", "-q", "--rebase", "origin", "main"], path)
        if rebase.returncode != 0:
            _git(["rebase", "--abort"], path)
            log(f"上传被拒且无法自动合并（同一文件两边都改了），已停止：{_tail(rebase)}")
            return 1
        if attempt < PUSH_TRIES:
            pause(5 * attempt)
    log(f"上传失败：{_tail(result)}")
    return 1


def status(path: Path | None = None) -> dict:
    path = path or home()
    if not is_checkout(path):
        return dict(checkout=False, enabled=enabled(path))
    _git(["fetch", "-q", "origin", "main"], path)
    counts = _git(["rev-list", "--left-right", "--count", "HEAD...origin/main"], path).stdout.split()
    dirty = [line for line in _git(["status", "--porcelain"], path).stdout.splitlines() if line]
    return dict(checkout=True, enabled=enabled(path), ahead=int(counts[0]) if counts else None,
                behind=int(counts[1]) if len(counts) > 1 else None, dirty=len(dirty),
                head=_git(["log", "-1", "--format=%h %cd", "--date=iso"], path).stdout.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="云端运行：和私有数据仓库同步")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pull", help="拉取最新数据并重建数据库")
    p = sub.add_parser("push", help="导出数据库并上传")
    p.add_argument("--message", default="本机数据")
    i = sub.add_parser("init", help="首次设置：推送现有数据到空的私有仓库")
    i.add_argument("remote", help=f"例如 git@github.com:{DATA_REPO}.git")
    sub.add_parser("status", help="本机和仓库差多少")
    args = parser.parse_args()
    if args.cmd == "pull":
        sys.exit(pull())
    if args.cmd == "push":
        sys.exit(push(args.message))
    if args.cmd == "init":
        sys.exit(init(args.remote))
    s = status()
    if not s["checkout"]:
        print("data 目录还不是 git 仓库：云端运行没有设置（dca-sync init）")
        return
    print(f"数据仓库：最新提交 {s['head']}；本机领先 {s['ahead']}、落后 {s['behind']} 个提交，未上传改动 {s['dirty']} 个文件")


if __name__ == "__main__":
    main()
