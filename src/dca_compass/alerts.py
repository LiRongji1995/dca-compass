"""回撤提醒的历史：从价格历史算出每一段提醒期，评估提醒事后的表现，并每天记一笔日志。

规则（带缓冲，避免在阈值附近反复出现又消失）：
- 距 52 周高点回撤 >= drawdown_from_high（默认 15%）时开始提醒
- 回撤收窄到 drawdown_release（默认 10%）以内才结束
每一天只用当天及以前的数据（52 周高点是滚动的），没有“偷看未来”。

PE（市盈率）分位的提醒没有历史可算（数据源不给历史 PE），只从每日日志开始积累。
"""

from __future__ import annotations

import json
from datetime import date

import pandas as pd

HORIZONS = {"1月": 21, "3月": 63, "1年": 252}   # 交易日
DEFAULT_RELEASE = 0.10

LOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS alert_log (
    date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    drawdown_alert INTEGER,
    valuation_alert INTEGER,
    dd_52w REAL,
    pe_pct REAL,
    rules TEXT,
    PRIMARY KEY (date, symbol)
);
"""


def drawdown(close: pd.Series) -> pd.Series:
    """每天的距 52 周高点回撤（只看当天及之前 52 周）。"""
    return close / close.rolling("364D").max() - 1


def episodes(prices: pd.DataFrame, threshold: float, release: float = DEFAULT_RELEASE) -> list[dict]:
    """所有提醒期。每段：开始、结束（仍在提醒中为 None）、最深回撤，以及从开始那天起的事后涨跌（含分红）。"""
    prices = prices[prices["close"].notna()]
    if prices.empty:
        return []
    dd = drawdown(prices["close"])
    adj = prices["adj_close"].ffill()
    out, cur = [], None
    for i, (day, v) in enumerate(dd.items()):
        if cur is None and v <= -threshold:
            cur = {"start": day, "i": i, "depth": v}
        elif cur is not None:
            cur["depth"] = min(cur["depth"], v)
            if v > -release:
                cur["end"] = day
                out.append(cur)
                cur = None
    if cur is not None:
        cur["end"] = None
        out.append(cur)
    for e in out:
        i = e.pop("i")
        e["fwd"] = {k: (float(adj.iloc[i + n] / adj.iloc[i] - 1) if i + n < len(adj) else None)
                    for k, n in HORIZONS.items()}
        e["depth"] = float(e["depth"])
    return out


def track_record(prices: pd.DataFrame, eps: list[dict], horizon: str = "1年") -> dict:
    """提醒开始后 horizon 的涨跌（含分红），和“任意一天开始”的同长度涨跌对比。样本少时结论不可靠。"""
    adj = prices.loc[prices["close"].notna(), "adj_close"].ffill()
    n = HORIZONS[horizon]
    base = (adj.shift(-n) / adj - 1).dropna()
    got = [e["fwd"][horizon] for e in eps if e["fwd"][horizon] is not None]
    return {
        "count": len(eps),
        "done": len(got),
        "median": float(pd.Series(got).median()) if got else None,
        "win": float((pd.Series(got) > 0).mean()) if got else None,
        "base_median": float(base.median()) if len(base) else None,
        "base_win": float((base > 0).mean()) if len(base) else None,
    }


def apply(store, metrics: pd.DataFrame, rules: dict) -> tuple[pd.DataFrame, dict]:
    """在指标表上加提醒标记（回撤用带缓冲的规则），返回 (表, {代码: 提醒期列表})。"""
    from .signals import add_flags

    if metrics.empty:
        return metrics, {}
    th = rules.get("drawdown_from_high")
    release = rules.get("drawdown_release", DEFAULT_RELEASE)
    all_eps, active, since = {}, {}, {}
    for sym in metrics.index:
        eps = episodes(store.load_prices(sym), th, release) if th is not None else []
        all_eps[sym] = eps
        live = bool(eps) and eps[-1]["end"] is None
        active[sym] = live
        since[sym] = eps[-1]["start"] if live else None
    m = add_flags(metrics, rules, dd_active=pd.Series(active))
    m["alert_since"] = pd.Series(since)
    return m, all_eps


def log(store, metrics: pd.DataFrame, rules: dict) -> int:
    """每个标的按行情日期记一笔当天的提醒状态（同一天重复运行不重复记）。返回新记的条数。"""
    if metrics.empty:
        return 0
    store.conn.executescript(LOG_SCHEMA)
    r = json.dumps({k: rules.get(k) for k in ("drawdown_from_high", "drawdown_release", "valuation_percentile")})
    rows = [(pd.Timestamp(m["date"]).date().isoformat(), sym, int(bool(m["dd_flag"])), int(bool(m["val_flag"])),
             None if pd.isna(m["dd_52w"]) else float(m["dd_52w"]),
             None if pd.isna(m["pe_pct"]) else float(m["pe_pct"]), r)
            for sym, m in metrics.iterrows()]
    with store.conn:
        before = store.conn.total_changes
        store.conn.executemany("INSERT OR IGNORE INTO alert_log VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return store.conn.total_changes - before


def load_log(store) -> pd.DataFrame:
    store.conn.executescript(LOG_SCHEMA)
    return pd.read_sql("SELECT * FROM alert_log ORDER BY date, symbol", store.conn, parse_dates=["date"])


def since_text(since, today: date) -> str:
    if since is None or pd.isna(since):
        return ""
    return f"已持续 {(today - pd.Timestamp(since).date()).days} 天（自 {pd.Timestamp(since):%Y-%m-%d}）"
