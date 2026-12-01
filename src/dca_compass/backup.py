"""行情数据库备份：dca-backup create / list / restore。

用 SQLite 自带的在线备份（不怕写到一半），备份后检查完整性并核对行数，通不过就删掉这份、报错。
保留最近 KEEP_RECENT 份，以及更早的每月第一份（最多 KEEP_MONTHS 个月）。
PE（市盈率）每日记录数据源补不回来，备份是唯一的保障。定时任务每次更新行情前先备份一次。
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

KEEP_RECENT = 14
KEEP_MONTHS = 12
PREFIX = "dca-"


def backup_dir() -> Path:
    from .config import ROOT, load_settings
    return ROOT / Path((load_settings().get("data") or {}).get("backup_dir", "data/backups")).expanduser()


def _counts(path: Path) -> dict[str, int]:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("prices", "valuations")}


def verify(path: Path) -> dict[str, int]:
    """完整性检查通过时返回各表行数，否则抛 RuntimeError。"""
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError(f"{path.name} 完整性检查未通过：{result}")
    return _counts(path)


def create(db: Path, dest: Path, now: datetime | None = None) -> Path:
    if not db.exists():
        raise FileNotFoundError(f"没有数据库：{db}")
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"{PREFIX}{(now or datetime.now()):%Y%m%d-%H%M%S}.db"
    if out.exists():
        raise FileExistsError(f"备份已存在：{out}")
    src = sqlite3.connect(db)
    dst = sqlite3.connect(out)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    try:
        got, want = verify(out), _counts(db)
        if got != want:
            raise RuntimeError(f"备份行数 {got} 与原库 {want} 不一致")
    except Exception:
        out.unlink(missing_ok=True)
        raise
    return out


def backups(dest: Path) -> list[Path]:
    return sorted(dest.glob(f"{PREFIX}*.db"))


def prune(dest: Path, keep_recent: int = KEEP_RECENT, keep_months: int = KEEP_MONTHS) -> list[Path]:
    """删掉多余的旧备份，返回删掉的文件。最近 keep_recent 份全留；更早的每月留最早一份。"""
    files = backups(dest)
    keep = set(files[-keep_recent:])
    months: dict[str, Path] = {}
    for f in files[:-keep_recent] if keep_recent else files:
        months.setdefault(f.name[len(PREFIX):len(PREFIX) + 6], f)  # yyyymm -> 当月最早一份
    keep |= set(sorted(months.values())[-keep_months:])
    removed = [f for f in files if f not in keep]
    for f in removed:
        f.unlink()
    return removed


def restore(src: Path, db: Path, dest: Path) -> Path:
    """先校验 src，再把当前数据库另存一份（pre-restore），然后用 src 替换。返回另存的路径。"""
    verify(src)
    saved = create(db, dest) if db.exists() else None
    if saved:
        saved = saved.rename(saved.with_name(saved.name.replace(PREFIX, "pre-restore-", 1)))
    tmp = db.with_suffix(".restoring")
    shutil.copyfile(src, tmp)
    tmp.replace(db)
    return saved


def main() -> None:
    from .config import db_path

    parser = argparse.ArgumentParser(description="备份 / 恢复行情数据库")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("create", help="备份一次并清理多余的旧备份")
    sub.add_parser("list", help="列出备份")
    r = sub.add_parser("restore", help="用某个备份替换当前数据库（当前的会先另存）")
    r.add_argument("file", type=Path)
    args = parser.parse_args()
    dest = backup_dir()

    if args.cmd == "create":
        out = create(db_path(), dest)
        c = _counts(out)
        removed = prune(dest)
        print(f"已备份：{out}（行情 {c['prices']} 行，PE 记录 {c['valuations']} 行，"
              f"{out.stat().st_size / 1e6:.1f} MB）" + (f"；清理旧备份 {len(removed)} 份" if removed else ""))
    elif args.cmd == "list":
        files = backups(dest)
        for f in files:
            print(f"{f.name}  {f.stat().st_size / 1e6:.1f} MB")
        print(f"共 {len(files)} 份，在 {dest}")
    else:
        try:
            saved = restore(args.file, db_path(), dest)
        except Exception as e:
            sys.exit(f"恢复失败，当前数据库未改动：{e}")
        print(f"已恢复为 {args.file.name}" + (f"；原数据库另存为 {saved}" if saved else ""))


if __name__ == "__main__":
    main()
