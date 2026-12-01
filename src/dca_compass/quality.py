"""行情数据质量检查：写入数据库之前把关。

- check_history：硬性错误（空数据、价格 <= 0、日期重复或乱序），有就拒绝写入
- spikes：单日涨跌超过 SPIKE 的日子，只警告（ETF 极少出现，多半是数据源出错，但也可能是真的）
- guard_replace：全量重拉会先删掉旧历史再写入；新数据比旧的短、起点更晚或终点更早时拒绝，避免数据源
  某次只返回半截历史时把几十年的数据静默截断
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

SPIKE = 0.40               # 单日涨跌超过 40% 视为可疑
MIN_KEEP = 0.98            # 新数据行数至少是旧数据的 98%
START_SLACK = timedelta(days=10)


class DataQualityError(RuntimeError):
    """数据有问题，已拒绝写入（原数据保持不变）。"""


def check_history(df: pd.DataFrame) -> list[str]:
    problems = []
    if df.empty:
        return ["数据源没有返回数据"]
    if not df.index.is_monotonic_increasing:
        problems.append("日期没有按顺序排列")
    if df.index.has_duplicates:
        problems.append(f"有 {int(df.index.duplicated().sum())} 个重复日期")
    for col in ("close", "adj_close"):
        s = df[col]
        if s.isna().all():
            problems.append(f"{col} 全部缺失")
        elif (s.dropna() <= 0).any():
            problems.append(f"{col} 有 {int((s.dropna() <= 0).sum())} 个小于等于 0 的价格")
    return problems


def spikes(df: pd.DataFrame, limit: float = SPIKE) -> list[str]:
    close = df["close"].dropna()
    chg = close.pct_change().abs()
    bad = chg[chg > limit]
    return [f"{pd.Timestamp(d):%Y-%m-%d} 单日变动 {close.pct_change()[d]:+.0%}" for d in bad.index[:5]]


def guard_replace(old: tuple[int, date | None, date | None], df: pd.DataFrame) -> list[str]:
    """old = (行数, 第一天, 最后一天)。返回拒绝理由，空列表表示可以替换。"""
    n_old, first_old, last_old = old
    if not n_old:
        return []
    first_new, last_new = pd.Timestamp(df.index[0]).date(), pd.Timestamp(df.index[-1]).date()
    reasons = []
    if first_new > first_old + START_SLACK:
        reasons.append(f"新数据从 {first_new} 开始，晚于现有的 {first_old}")
    if last_new < last_old:
        reasons.append(f"新数据只到 {last_new}，早于现有的 {last_old}")
    if len(df) < n_old * MIN_KEEP:
        reasons.append(f"新数据 {len(df)} 天，少于现有的 {n_old} 天")
    return reasons
