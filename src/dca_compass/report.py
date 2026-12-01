"""静态页面：大盘、行业走势和回撤提醒；点开任一标的看全部历史（可缩放、拖动）。手机和电脑都能看，跟随浅色/深色。

只读本地数据（SQLite 行情、配置），不联网。dca-page 写到 data/pages/：index.html 加 h/<代码>.json（每个标的的
全部日线，点开时才加载）。dca-publish 把它们上传到私有站点。页面上的英文缩写后面都跟着中文，例如 PE（市盈率）。
"""

from __future__ import annotations

import argparse
import html
import json
import math
import shutil
import webbrowser
from datetime import date, datetime
from pathlib import Path

import pandas as pd

STALE_DAYS = 4          # 最新行情比今天早这么多天（自然日）以上，算数据过期
HISTORY_DIR = "h"       # 全部历史放在 data/pages/h/<代码>.json

SECTOR_CN = {
    "Technology": "科技", "Financials": "金融", "Health Care": "医疗保健", "Energy": "能源",
    "Consumer Discretionary": "可选消费", "Consumer Staples": "必需消费", "Industrials": "工业",
    "Communication Services": "通信服务", "Utilities": "公用事业", "Materials": "原材料", "Real Estate": "房地产",
}

# 线条图标（24×24，描边随文字颜色）
ICONS = {
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/>'
            '<rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    "bell": '<path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
    "up": '<path d="M12 19V5"/><path d="M6 11l6-6 6 6"/>',
    "down": '<path d="M12 5v14"/><path d="M6 13l6 6 6-6"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    "alert": '<path d="M12 3l10 18H2z"/><path d="M12 10v5"/><path d="M12 18h.01"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "peak": '<path d="M3 20l7-12 4 6 3-4 4 10z"/>',
    "wave": '<path d="M3 15c3-6 6-6 9 0s6 6 9 0"/><path d="M3 9h18" stroke-dasharray="2 3"/>',
    "gauge": '<path d="M4 18a8 8 0 1 1 16 0"/><path d="M12 18l4-6"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "expand": '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
    "rocket": '<path d="M5 19c0-3 2-5 4-6l2 2c-1 2-3 4-6 4z"/><path d="M9 13c2-6 6-9 11-9 0 5-3 9-9 11"/>'
              '<circle cx="15" cy="9" r="1.5"/>',
    "hourglass": '<path d="M6 3h12M6 21h12M7 3c0 5 10 7 10 9s-10 4-10 9M17 3c0 5-10 7-10 9s10 4 10 9"/>',
    "anchor": '<path d="M12 8v13M5 13a7 7 0 0 0 14 0M8 11h8"/><circle cx="12" cy="5" r="2.5"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    # 大盘
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c3 3 3 15 0 18c-3-3-3-15 0-18"/>',
    "chip": '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    "sprout": '<path d="M12 21v-9"/><path d="M12 12C12 7 8 5 4 5c0 5 3 7 8 7z"/><path d="M12 14c0-4 3-6 8-6 0 4-3 6-8 6z"/>',
    # 行业
    "Technology": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "Financials": '<path d="M3 9l9-5 9 5"/><path d="M5 10v8M10 10v8M14 10v8M19 10v8M3 20h18"/>',
    "Health Care": '<path d="M12 20s-8-5-8-11a4 4 0 0 1 8-1 4 4 0 0 1 8 1c0 6-8 11-8 11z"/>',
    "Energy": '<path d="M12 3c1 4 6 6 6 11a6 6 0 0 1-12 0c0-3 2-5 3-6 0 2 1 3 2 3 0-3 0-5 1-8z"/>',
    "Consumer Discretionary": '<path d="M5 8h14l-1 13H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "Consumer Staples": '<path d="M3 4h2l2 11h11l2-8H6"/><circle cx="9" cy="19" r="1.5"/><circle cx="17" cy="19" r="1.5"/>',
    "Industrials": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>',
    "Communication Services": '<path d="M12 20v-8"/><circle cx="12" cy="10" r="2"/><path d="M7 15a7 7 0 0 1 0-10M17 15a7 7 0 0 0 0-10"/>',
    "Utilities": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "Materials": '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M3 7l9 5 9-5M12 12v10"/>',
    "Real Estate": '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
}
INDEX_ICONS = {"VTI": "globe", "QQQ": "chip", "IWM": "sprout"}

# 事件分类的颜色（默认色板 8 个槽位，浅色/深色各一套）和形状（颜色之外的第二种区分，色弱也能分清）
EVENT_STYLE = {
    "fed": ("#2a78d6", "#3987e5", "circle"),
    "crisis": ("#eb6834", "#d95926", "diamond"),
    "tech": ("#1baf7a", "#199e70", "triangle"),
    "energy": ("#eda100", "#c98500", "square"),
    "health": ("#e87ba4", "#d55181", "cross"),
    "politics": ("#008300", "#0ca30c", "star"),
    "fiscal": ("#6250d6", "#9085e9", "invtri"),
    "war": ("#e34948", "#e66767", "ring"),
}


def icon(name: str, cls: str = "i") -> str:
    return (f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS.get(name, ICONS["trend"])}</svg>')


# ---------- 收集数据 ----------

def _spark_series(close: pd.Series, weekly: bool) -> list[tuple[str, float]]:
    close = close[close.index[-1] - pd.DateOffset(years=1):]
    if weekly:
        last = close.iloc[-1]
        close = close.resample("W-FRI").last().dropna()
        close.iloc[-1] = last  # 最后一点用最新收盘
    return [(d.strftime("%Y-%m-%d"), round(float(v), 2)) for d, v in close.items()]


def _rounded(s: pd.Series) -> list:
    return [None if pd.isna(v) else round(float(v), 3) for v in s]


def history(prices: pd.DataFrame) -> dict:
    """全部日线，给点开后的大图用。日期存为 1970-01-01 起的天数，省空间。
    c / m：收盘价及其 MA200（200日均线）；a / ma：复权价（含分红再投入）及其 MA200。"""
    prices = prices[prices["close"].notna()]
    close, adj = prices["close"], prices["adj_close"]
    days = ((prices.index - pd.Timestamp("1970-01-01")).days).tolist()
    return {"t": days, "c": _rounded(close), "m": _rounded(close.rolling(200).mean()),
            "a": _rounded(adj), "ma": _rounded(adj.rolling(200, min_periods=200).mean())}


def events_payload(raw: dict) -> dict:
    """页面里用的事件数据：分类（名称、颜色、形状）和事件（日期存为 1970-01-01 起的天数）。"""
    cats = [{"k": k, "n": n, "cl": EVENT_STYLE.get(k, ("#8a8984", "#8a8984", "circle"))[0],
             "cd": EVENT_STYLE.get(k, ("#8a8984", "#8a8984", "circle"))[1],
             "s": EVENT_STYLE.get(k, ("#8a8984", "#8a8984", "circle"))[2]} for k, n in raw["categories"].items()]
    known = set(raw["categories"])
    ev = []
    for e in raw["events"]:
        if e.get("cat") not in known or not e.get("date"):
            continue
        d = pd.Timestamp(e["date"])
        ev.append({"t": int((d - pd.Timestamp("1970-01-01")).days), "c": e["cat"], "ti": str(e.get("title", "")),
                   "de": str(e.get("detail", "")), "d": d.strftime("%Y-%m-%d")})
    return {"cats": cats, "ev": sorted(ev, key=lambda x: x["t"])}


def collect(store, watchlist, settings: dict, today: date, events: dict | None = None) -> dict:
    """把页面要用的东西算好，放进一个字典（build 只负责排版）。"""
    from . import alerts
    from .metrics import compute_all

    rules = settings.get("signals", {})
    metrics, eps = alerts.apply(store, compute_all(store, watchlist, settings), rules)
    sparks, histories = {}, {}
    for sym in metrics.index:
        prices = store.load_prices(sym)
        sparks[sym] = _spark_series(prices["close"].dropna(), weekly=metrics.loc[sym, "kind"] != "index")
        h = history(prices)
        epoch = pd.Timestamp("1970-01-01")
        # 回撤提醒期：[开始, 结束或 null, 最深回撤, 开始后 1 年涨跌（含分红）]
        h["al"] = [[(e["start"] - epoch).days, None if e["end"] is None else (e["end"] - epoch).days,
                    round(e["depth"], 4), None if e["fwd"]["1年"] is None else round(e["fwd"]["1年"], 4)]
                   for e in eps.get(sym, [])]
        h["tr"] = alerts.track_record(prices, eps.get(sym, []))
        h["rule"] = [rules.get("drawdown_from_high"), rules.get("drawdown_release", alerts.DEFAULT_RELEASE)]
        histories[sym] = h
    return {
        "today": today,
        "metrics": metrics,
        "issues": issues(watchlist, metrics, settings, today),
        "sparks": sparks,
        "histories": histories,
        "rules": settings.get("signals", {}),
        "events": events_payload(events or {"categories": {}, "events": []}),
    }


def issues(watchlist, metrics: pd.DataFrame, settings: dict, today: date) -> list[str]:
    """数据问题：缺行情、行情过期、PE 样本不足。缺了就写缺了，不当作 0。"""
    out = []
    no_data = [s.symbol for s in watchlist if s.symbol not in metrics.index]
    if no_data:
        out.append(f"没有行情：{'、'.join(no_data)}（运行 dca-update）")
    if not metrics.empty:
        latest = metrics["date"].max().date()
        if (today - latest).days > STALE_DAYS:
            out.append(f"行情停在 {latest}，已过期（运行 dca-update）")
        min_samples = settings.get("valuation", {}).get("min_samples", 20)
        has_pe = metrics["pe"].notna()
        short = metrics[has_pe & metrics["pe_pct"].isna()]
        if len(short):
            out.append(f"PE（市盈率）记录不足 {min_samples} 天，历史分位暂未计算：{len(short)} 个标的"
                       f"（数据源只给当天的 PE，每天更新慢慢积累）")
        if (~has_pe).any():
            out.append(f"没有 PE（市盈率）：{'、'.join(metrics.index[~has_pe])}（数据源不提供）")
    return out


# ---------- 格式化 ----------

def _nan(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def esc(v) -> str:
    return "" if _nan(v) else html.escape(str(v))


def pct(v, signed: bool = True, digits: int = 1) -> str:
    if _nan(v):
        return "—"
    s = f"{v:+.{digits}%}" if signed else f"{v:.{digits}%}"
    return s.replace("-", "−")


def tone(v) -> str:
    return "" if _nan(v) or v == 0 else ("up" if v > 0 else "down")


def pill(v, digits: int = 2) -> str:
    t = tone(v)
    arrow = icon("up" if t == "up" else "down", "i xs") if t else ""
    return f'<span class="pill {t}">{arrow}{pct(v, digits=digits)}</span>'


def sector_cn(sector) -> str:
    return SECTOR_CN.get(sector, esc(sector))


def display_name(r) -> str:
    return esc(r["name"]) if r["kind"] == "index" else sector_cn(r["sector"])


def spark(points: list[tuple[str, float]], w: int, h: int, uid: str, direction: str) -> str:
    """一年走势小图，线下有淡淡的渐变；悬停（手指按住）显示日期和价格。"""
    if len(points) < 2:
        return '<div class="nospark">—</div>'
    vals = [v for _, v in points]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    xs = [round(i * (w - 4) / (len(vals) - 1) + 2, 1) for i in range(len(vals))]
    ys = [round(h - 4 - (v - lo) / span * (h - 10), 1) for v in vals]
    line = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(zip(xs, ys)))
    area = f"{line} L{xs[-1]},{h} L{xs[0]},{h} Z"
    data = html.escape(json.dumps(points, separators=(",", ":")))
    return (f'<svg class="spark {direction}" viewBox="0 0 {w} {h}" data-points="{data}" role="img" '
            f'aria-label="近一年走势：{points[0][0]} ${vals[0]:,.2f} → {points[-1][0]} ${vals[-1]:,.2f}">'
            f'<defs><linearGradient id="g{uid}" x1="0" x2="0" y1="0" y2="1">'
            f'<stop offset="0" stop-color="currentColor" stop-opacity=".22"/>'
            f'<stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>'
            f'<path class="area" d="{area}" fill="url(#g{uid})"/><path class="line" d="{line}"/>'
            f'<line class="hair" x1="0" x2="0" y1="0" y2="{h}"/><circle class="dot" r="3.5"/>'
            f'<circle class="end" cx="{xs[-1]}" cy="{ys[-1]}" r="3"/></svg>')


def chip(name: str, label: str, value: str, cls: str = "") -> str:
    """上：图标 + 标签；下：数值。格子宽度随卡片变化，标签可以占满整格。"""
    return (f'<div class="chip {cls}"><div class="cl">{icon(name, "i xs")}<span>{label}</span></div>'
            f'<div class="cv">{value}</div></div>')


def flag_badge(r) -> str:
    if not r["consider_add"]:
        return ""
    return f'<span class="flag" title="{esc(r["reasons"])}">{icon("bell", "i xs")}回撤</span>'


def _open_attrs(sym: str, r) -> str:
    return (f'id="{esc(sym)}" data-sym="{esc(sym)}" data-name="{display_name(r)}" role="button" tabindex="0" '
            f'aria-label="{display_name(r)}（{esc(sym)}）：打开全部历史走势"')


# ---------- 排版 ----------

def build(ctx: dict, generated: datetime | None = None) -> str:
    generated = generated or datetime.now()
    m = ctx["metrics"]
    body = ['<main>', _header(ctx, generated)]
    if m.empty:
        body.append('<p class="empty">还没有行情数据</p>')
    else:
        body += [_alerts(ctx), _indexes(ctx), _sectors(ctx)]
    data = json.dumps(ctx.get("events", {"cats": [], "ev": []}), ensure_ascii=False, separators=(",", ":"))
    data = data.replace("</", "<\\/")  # 防止事件文字里的 </script> 提前结束脚本
    body += ['<footer>仅为走势提示，不构成投资建议</footer>', '</main>', _sheet(),
             f'<script id="events" type="application/json">{data}</script>']
    return "\n".join([_head(), *[b for b in body if b], _script(), "</body></html>"])


def _header(ctx: dict, generated: datetime) -> str:
    m = ctx["metrics"]
    as_of = m["date"].max() if not m.empty else None
    when = f"{as_of.month}月{as_of.day}日 收盘" if as_of is not None else "—"
    if ctx["issues"]:
        items = "".join(f"<li>{esc(i)}</li>" for i in ctx["issues"])
        status = (f'<details class="status warn"><summary>{icon("alert", "i sm")}{len(ctx["issues"])} 项数据提示</summary>'
                  f'<ul>{items}</ul></details>')
    else:
        status = f'<div class="status ok">{icon("check", "i sm")}数据齐全</div>'
    return (f'<header><div class="eyebrow">{icon("clock", "i xs")}{when} · 更新于 {generated:%H:%M}</div>'
            f'<h1>Compass<span>走势</span></h1>{status}</header>')


def _alerts(ctx: dict) -> str:
    m = ctx["metrics"]
    flagged = m[m["consider_add"]].sort_values("dd_52w")
    if flagged.empty:
        return ""
    rules = ctx["rules"]
    th = []
    if rules.get("drawdown_from_high") is not None:
        th.append(f"距52周高点回撤 ≥ {rules['drawdown_from_high']:.0%} 开始、"
                  f"收窄到 {rules.get('drawdown_release', 0.10):.0%} 以内结束")
    if rules.get("valuation_percentile") is not None:
        th.append(f"PE（市盈率）历史分位 ≤ {rules['valuation_percentile']:.0%}")
    pills = "".join(
        f'<a class="alert" href="#{esc(sym)}" data-sym="{esc(sym)}" data-name="{display_name(r)}" '
        f'title="{esc(r["reasons"])}">{icon("down", "i xs")}<b>{display_name(r)}</b>'
        f'<span>{pct(r["dd_52w"], digits=0)}</span>{_since(r, ctx["today"])}</a>'
        for sym, r in flagged.iterrows())
    return (f'<section><h2>{icon("bell")}回撤提醒<small>{" 或 ".join(th)}</small></h2>'
            f'<div class="alerts">{pills}</div></section>')


def _since(r, today) -> str:
    since = r.get("alert_since")
    if since is None or _nan(since) or pd.isna(since):
        return ""
    return f'<em>{(today - pd.Timestamp(since).date()).days} 天</em>'


def _indexes(ctx: dict) -> str:
    m = ctx["metrics"]
    part = m[m["kind"] == "index"]
    if part.empty:
        return ""
    cards = []
    for sym, r in part.iterrows():
        since = r["first_date"].year if not _nan(r["first_date"]) else "—"
        pe_val = "—" if _nan(r["pe"]) else f'{r["pe"]:.1f}'
        pe_lbl = "PE（市盈率）" + ("" if _nan(r["pe_pct"]) else f" · 分位 {r['pe_pct']:.0%}")
        mdd_year = "" if _nan(r["max_dd_date"]) else f"（{r['max_dd_date'].year}）"
        cards.append(
            f'<article class="card big" {_open_attrs(sym, r)}><div class="top">'
            f'<div class="badge">{icon(INDEX_ICONS.get(sym, "trend"))}</div>'
            f'<div class="title"><div class="name">{esc(r["name"])}</div><div class="sym">{esc(sym)} · {since} 年上市</div></div>'
            f'{flag_badge(r)}<span class="more">{icon("expand", "i sm")}</span></div>'
            f'<div class="price">${r["price"]:,.2f}</div>{pill(r["ret_1d"])}'
            f'{spark(ctx["sparks"].get(sym, []), 320, 96, sym, tone(r["ret_1y"]))}'
            f'<div class="chips">'
            f'{chip("calendar", "近1月", pct(r["ret_1m"]), tone(r["ret_1m"]))}'
            f'{chip("trend", "近1年", pct(r["ret_1y"]), tone(r["ret_1y"]))}'
            f'{chip("peak", "距52周高点", pct(r["dd_52w"]))}'
            f'{chip("rocket", "10年 · 年化", pct(r["cagr_10y"]), tone(r["cagr_10y"]))}'
            f'{chip("hourglass", "20年 · 年化", pct(r["cagr_20y"]), tone(r["cagr_20y"]))}'
            f'{chip("clock", f"{since}年至今 · 年化", pct(r["cagr_all"]), tone(r["cagr_all"]))}'
            f'{chip("anchor", f"历史最大回撤{mdd_year}", pct(r["max_dd"], digits=0))}'
            f'{chip("wave", "偏离 MA200（200日均线）", pct(r["ma200_dev"]), tone(r["ma200_dev"]))}'
            f'{chip("gauge", pe_lbl, pe_val)}'
            f'</div></article>')
    return (f'<section><h2>{icon("trend")}大盘<small>指数 ETF（交易所交易基金）· 涨跌和年化均含分红 · 点开看全部历史</small></h2>'
            f'<div class="bigs">{"".join(cards)}</div></section>')


def _sectors(ctx: dict) -> str:
    m = ctx["metrics"]
    part = m[m["kind"] == "sector"].sort_values("ret_1m", ascending=False, na_position="last")
    if part.empty:
        return ""

    def val(v):
        return "" if _nan(v) else f"{v:.6f}"

    tiles = []
    for sym, r in part.iterrows():
        pe = "—" if _nan(r["pe"]) else f'{r["pe"]:.0f}'
        tiles.append(
            f'<article class="card tile" {_open_attrs(sym, r)} data-d="{val(r["ret_1d"])}" data-m="{val(r["ret_1m"])}" '
            f'data-y="{val(r["ret_1y"])}" data-a="{val(r["cagr_10y"])}"><div class="top">'
            f'<div class="badge s">{icon(r["sector"])}</div>{flag_badge(r)}</div>'
            f'<div class="name">{sector_cn(r["sector"])}</div>'
            f'<div class="sym">{esc(sym)} · {esc(r["sector"])}（{sector_cn(r["sector"])}）</div>'
            f'<div class="row"><span class="price sm">${r["price"]:,.2f}</span><span class="chg">{pill(r["ret_1m"], 1)}</span></div>'
            f'{spark(ctx["sparks"].get(sym, []), 160, 44, sym, tone(r["ret_1y"]))}'
            f'<div class="mini"><span title="距52周高点">{icon("peak", "i xs")}{pct(r["dd_52w"], digits=0)}</span>'
            f'<span title="偏离 MA200（200日均线）">{icon("wave", "i xs")}{pct(r["ma200_dev"], digits=0)}</span>'
            f'<span title="PE（市盈率）">{icon("gauge", "i xs")}{pe}</span></div></article>')
    seg = ('<div class="seg" role="tablist" aria-label="排序和涨跌周期">'
           '<button data-k="d">日</button><button data-k="m" class="on">月</button><button data-k="y">年</button>'
           '<button data-k="a">10年年化</button></div>')
    legend = (f'<div class="legend">涨跌含分红 · {icon("peak", "i xs")}距52周高点 · {icon("wave", "i xs")}偏离 MA200（200日均线）'
              f' · {icon("gauge", "i xs")}PE（市盈率）· 点开看全部历史</div>')
    return (f'<section><h2>{icon("grid")}行业<small>行业 ETF（交易所交易基金）</small>{seg}</h2>'
            f'<div class="tiles">{"".join(tiles)}</div>{legend}</section>')


def _sheet() -> str:
    """点开后的全屏走势图（内容由脚本按需加载）。"""
    ranges = "".join(f'<button data-y="{y}">{t}</button>' for y, t in
                     [(1, "1年"), (5, "5年"), (10, "10年"), (20, "20年"), (0, "全部")])
    return (f'<div class="sheet" id="sheet" hidden role="dialog" aria-modal="true" aria-labelledby="sh-name">'
            f'<div class="panel"><div class="sh-top"><div><div class="name" id="sh-name"></div>'
            f'<div class="sym" id="sh-sub"></div></div>'
            f'<button class="x" id="sh-close" aria-label="关闭">{icon("close")}</button></div>'
            f'<div class="sh-stats" id="sh-stats"></div>'
            f'<div class="sh-bar"><div class="seg" id="sh-range">{ranges}</div>'
            f'<div class="seg" id="sh-basis" title="含分红：分红再投入后的总回报（复权价）；只看价格：不含分红">'
            f'<button data-b="tr" class="on">含分红</button><button data-b="px">只看价格</button></div>'
            f'<label class="tog"><input type="checkbox" id="sh-log">对数坐标</label>'
            f'<label class="tog"><input type="checkbox" id="sh-ma" checked><i class="sw ma"></i>MA200（200日均线）</label>'
            f'<label class="tog"><input type="checkbox" id="sh-al" checked><i class="sw al"></i>回撤提醒期</label></div>'
            f'<div class="sh-track" id="sh-track"></div>'
            f'<div class="evleg" id="sh-leg" aria-label="事件分类（点击显示或隐藏）"></div>'
            f'<div class="plot"><canvas id="sh-canvas"></canvas><div class="sh-msg" id="sh-msg"></div>'
            f'<div class="evcard" id="sh-ev" hidden></div></div>'
            f'<div class="hint">滚轮或双指缩放 · 拖动左右移动 · 双击回到全部 · 点顶部的事件标记看详情</div></div></div>')


def _head() -> str:
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="robots" content="noindex">
<meta name="color-scheme" content="light dark"><title>Compass · 走势</title><style>
:root{--bg:#f5f5f7;--card:#fff;--fill:#f2f2f7;--line:rgba(60,60,67,.12);--fg:#1d1d1f;--dim:#86868b;--accent:#0071e3;
--up:#1f8a3b;--up-bg:rgba(52,199,89,.14);--down:#d70015;--down-bg:rgba(255,59,48,.11);--warn:#b25000;--warn-bg:rgba(255,149,0,.14);
--ma:#eb6834;--shadow:0 1px 1px rgba(0,0,0,.02),0 8px 28px rgba(0,0,0,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--fill:#2c2c2e;--line:rgba(84,84,88,.5);--fg:#f5f5f7;
--dim:#98989d;--accent:#2997ff;--up:#30d158;--up-bg:rgba(48,209,88,.16);--down:#ff453a;--down-bg:rgba(255,69,58,.18);
--warn:#ffb340;--warn-bg:rgba(255,159,10,.18);--ma:#ff8a5c;--shadow:none}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);-webkit-font-smoothing:antialiased;
font:15px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Hiragino Sans GB",sans-serif}
body.lock{overflow:hidden}
main{max-width:1080px;margin:0 auto;padding:max(28px,env(safe-area-inset-top)) 20px 48px}
.i{width:20px;height:20px;flex:none}.i.sm{width:17px;height:17px}.i.xs{width:13px;height:13px}
header{margin:0 0 30px}.eyebrow{display:flex;align-items:center;gap:6px;color:var(--dim);font-size:13px;font-weight:500}
h1{font:700 40px/1.1 -apple-system,BlinkMacSystemFont,"SF Pro Display","PingFang SC",sans-serif;letter-spacing:-.02em;margin:6px 0 14px}
h1 span{color:var(--dim);font-weight:600;margin-left:10px;font-size:.6em;letter-spacing:0}
.status{display:inline-flex;flex-direction:column;font-size:13px;font-weight:500;border-radius:14px;padding:6px 12px}
.status.ok{flex-direction:row;align-items:center;gap:6px;color:var(--up);background:var(--up-bg)}
.status.warn{color:var(--warn);background:var(--warn-bg)}
.status summary{display:flex;align-items:center;gap:6px;cursor:pointer;list-style:none}.status summary::-webkit-details-marker{display:none}
.status ul{margin:8px 0 2px;padding-left:18px;color:var(--fg);font-weight:400;max-width:640px}
section{margin:0 0 36px}
h2{display:flex;align-items:center;flex-wrap:wrap;gap:8px;font-size:22px;font-weight:700;letter-spacing:-.01em;margin:0 0 14px}
h2 small{color:var(--dim);font-size:13px;font-weight:500;letter-spacing:0}
.card{background:var(--card);border-radius:22px;box-shadow:var(--shadow);scroll-margin-top:16px;cursor:pointer;
transition:transform .18s ease,box-shadow .18s ease;-webkit-tap-highlight-color:transparent}
.card:hover{transform:translateY(-2px)}.card:active{transform:scale(.985)}
.card:focus-visible,.alert:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.top{display:flex;align-items:center;gap:12px}
.badge{display:grid;place-items:center;width:40px;height:40px;border-radius:12px;color:var(--accent);background:rgba(0,113,227,.10)}
.badge.s{width:36px;height:36px;border-radius:11px}
.name{font-weight:600;font-size:17px}.sym{color:var(--dim);font-size:12px;font-weight:500;letter-spacing:.02em}
.more{margin-left:auto;color:var(--dim)}.flag+.more{margin-left:6px}
.flag{margin-left:auto;display:inline-flex;align-items:center;gap:3px;font-size:11px;font-weight:600;color:var(--warn);
background:var(--warn-bg);border-radius:999px;padding:3px 8px}
.price{font:600 34px/1.1 -apple-system,BlinkMacSystemFont,"SF Pro Display",sans-serif;letter-spacing:-.02em;
font-variant-numeric:tabular-nums;margin:18px 0 6px}.price.sm{font-size:19px;margin:0}
.pill{display:inline-flex;align-items:center;gap:2px;font-size:13px;font-weight:600;border-radius:999px;padding:2px 9px 2px 6px;
font-variant-numeric:tabular-nums;color:var(--dim);background:var(--fill)}
.pill.up{color:var(--up);background:var(--up-bg)}.pill.down{color:var(--down);background:var(--down-bg)}
.bigs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:16px}
@media (max-width:420px){main{padding-left:14px;padding-right:14px}.big{padding:18px 16px 14px}.price{font-size:30px}
.tiles{grid-template-columns:repeat(2,1fr);gap:10px}.tile{padding:12px 12px 10px}h1{font-size:34px}}
.big{padding:22px 22px 18px}
.spark{display:block;width:100%;height:auto;overflow:visible;color:var(--dim);margin:14px 0 4px;touch-action:pan-y}
.spark.up{color:var(--up)}.spark.down{color:var(--down)}
.spark .line{fill:none;stroke:currentColor;stroke-width:2;stroke-linejoin:round;stroke-linecap:round;vector-effect:non-scaling-stroke}
.spark .end{fill:currentColor}.spark .hair{stroke:var(--dim);stroke-width:1;opacity:0;vector-effect:non-scaling-stroke}
.spark .dot{fill:currentColor;stroke:var(--card);stroke-width:2;opacity:0}.spark.on .hair,.spark.on .dot{opacity:1}
.chips{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(118px,100%),1fr));gap:8px;margin-top:10px}
.chip{display:flex;flex-direction:column;justify-content:space-between;gap:4px;background:var(--fill);border-radius:14px;
padding:9px 11px;color:var(--dim);min-width:0}
.cv{font-weight:600;font-size:clamp(15px,1.6vw,17px);color:var(--fg);font-variant-numeric:tabular-nums;white-space:nowrap}
.cl{display:flex;align-items:flex-start;gap:4px;font-size:11px;line-height:1.35;overflow-wrap:anywhere}.cl .i{margin-top:1px}
.chip.up .cv{color:var(--up)}.chip.down .cv{color:var(--down)}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}
.tile{padding:14px 14px 12px}.tile .name{margin-top:10px;font-size:16px}
.tile .sym{line-height:1.35}
.row{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:4px 6px;margin-top:8px}
.tile .spark{margin:8px 0 6px}
.mini{display:flex;justify-content:space-between;color:var(--dim);font-size:12px;font-variant-numeric:tabular-nums}
.mini span{display:inline-flex;align-items:center;gap:3px}
.legend{display:flex;align-items:center;flex-wrap:wrap;gap:4px;color:var(--dim);font-size:12px;margin-top:12px}
.seg{margin-left:auto;display:inline-flex;background:var(--fill);border-radius:10px;padding:2px;flex-wrap:wrap}
.seg button{font:inherit;font-size:13px;font-weight:600;color:var(--fg);background:none;border:0;border-radius:8px;padding:4px 12px;cursor:pointer}
.seg button.on{background:var(--card);box-shadow:0 1px 3px rgba(0,0,0,.12)}
.alerts{display:flex;flex-wrap:wrap;gap:8px}
.alert{display:inline-flex;align-items:center;gap:6px;text-decoration:none;color:var(--fg);background:var(--card);
box-shadow:var(--shadow);border-radius:999px;padding:7px 14px 7px 10px;font-size:14px}
.alert .i{color:var(--down)}.alert span{color:var(--down);font-weight:600;font-variant-numeric:tabular-nums}
#tip{position:fixed;pointer-events:none;background:var(--fg);color:var(--bg);font-size:12px;font-weight:500;padding:5px 9px;
border-radius:8px;opacity:0;white-space:nowrap;z-index:30;font-variant-numeric:tabular-nums;transition:opacity .12s}
footer{color:var(--dim);font-size:12px;text-align:center;margin-top:12px}.empty{color:var(--dim)}
.sheet{position:fixed;inset:0;z-index:20;background:rgba(0,0,0,.35);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);
display:flex;align-items:flex-end;justify-content:center;animation:fade .2s ease}
.sheet[hidden]{display:none}
.panel{background:var(--card);width:min(1080px,100%);height:min(92vh,760px);border-radius:24px 24px 0 0;
padding:18px 18px max(14px,env(safe-area-inset-bottom));display:flex;flex-direction:column;gap:10px;animation:rise .28s cubic-bezier(.2,.8,.2,1)}
@media (min-width:760px){.sheet{align-items:center}.panel{border-radius:24px;height:min(86vh,720px)}}
@keyframes fade{from{opacity:0}}@keyframes rise{from{transform:translateY(40px);opacity:0}}
.sh-top{display:flex;align-items:flex-start;justify-content:space-between}.sh-top .name{font-size:22px;font-weight:700}
.x{border:0;background:var(--fill);color:var(--fg);width:34px;height:34px;border-radius:50%;display:grid;place-items:center;cursor:pointer}
.sh-stats{display:flex;flex-wrap:wrap;gap:8px}.sh-stats .chip{flex:1 1 130px}
.sh-bar{display:flex;align-items:center;flex-wrap:wrap;gap:10px}.sh-bar .seg{margin-left:0}
.tog{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:var(--dim);cursor:pointer}
.tog input{accent-color:var(--accent)}.sw{display:inline-block;width:14px;height:2px;border-radius:1px}.sw.ma{background:var(--ma)}
.plot{position:relative;flex:1;min-height:200px;touch-action:none}
.plot canvas{position:absolute;inset:0;width:100%;height:100%;cursor:grab}.plot canvas:active{cursor:grabbing}
.sh-msg{position:absolute;inset:0;display:grid;place-items:center;color:var(--dim);font-size:14px;pointer-events:none}
.hint{color:var(--dim);font-size:12px;text-align:center}
.evleg{display:flex;flex-wrap:wrap;gap:6px}
.sw.al{height:10px;width:12px;background:var(--warn-bg);border:1px solid var(--warn)}
.sh-track{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;font-size:12px;color:var(--dim)}
.sh-track b{color:var(--fg);font-variant-numeric:tabular-nums}.sh-track .up{color:var(--up)}.sh-track .down{color:var(--down)}
.sh-track .i{color:var(--warn)}
.alert em{font-style:normal;font-size:12px;color:var(--dim)}
.ec-imp i{display:block;font-style:normal;font-size:10px;color:var(--dim);margin-top:1px}
.evleg button{display:inline-flex;align-items:center;gap:6px;font:inherit;font-size:12px;font-weight:500;color:var(--fg);
background:var(--fill);border:0;border-radius:999px;padding:4px 10px 4px 8px;cursor:pointer}
.evleg button.off{opacity:.38}.evleg canvas{width:12px;height:12px}
.evcard{position:absolute;z-index:2;top:40px;touch-action:none;cursor:grab;user-select:none;-webkit-user-select:none;width:min(340px,calc(100% - 16px));background:var(--card);border-radius:16px;
box-shadow:0 10px 40px rgba(0,0,0,.22);padding:14px 14px 12px;font-size:13px;border:1px solid var(--line)}
.evcard.drag{cursor:grabbing;box-shadow:0 16px 50px rgba(0,0,0,.3)}
.evcard .grip{width:36px;height:5px;border-radius:3px;background:var(--line);margin:-6px auto 8px}
.evcard .ec-cat{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600}
.evcard h3{font-size:16px;margin:6px 0 2px}.evcard .ec-date{color:var(--dim);font-size:12px}
.evcard p{margin:8px 0 10px;line-height:1.5}
.evcard .ec-x{position:absolute;top:8px;right:8px;border:0;background:var(--fill);color:var(--fg);width:26px;height:26px;
border-radius:50%;cursor:pointer;font-size:16px;line-height:1}
.ec-imp{display:grid;grid-template-columns:repeat(5,1fr);gap:4px}.ec-imp div{background:var(--fill);border-radius:10px;padding:6px 4px;text-align:center}
.ec-imp b{display:block;font-size:13px;font-variant-numeric:tabular-nums}.ec-imp span{font-size:10px;color:var(--dim)}
.ec-imp .up b{color:var(--up)}.ec-imp .down b{color:var(--down)}
.ec-note{color:var(--dim);font-size:11px;margin-top:6px}
</style></head><body><div id="tip"></div>"""


def _script() -> str:
    return """<script>
(()=>{const tip=document.getElementById('tip'),$=id=>document.getElementById(id);
const showTip=(text,x,y)=>{tip.textContent=text;tip.style.opacity=1;
  tip.style.left=Math.min(innerWidth-tip.offsetWidth-8,Math.max(8,x-tip.offsetWidth/2))+'px';tip.style.top=Math.max(8,y-38)+'px';};
const hideTip=()=>{tip.style.opacity=0;};
const money=v=>'$'+v.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const sgn=v=>(v>0?'+':v<0?'−':'')+Math.abs(v*100).toFixed(1)+'%';

/* 一年小图：悬停显示日期和价格 */
document.querySelectorAll('svg.spark').forEach(svg=>{
  const pts=JSON.parse(svg.dataset.points),vb=svg.viewBox.baseVal,
    xy=svg.querySelector('.line').getAttribute('d').match(/[\\d.]+,[\\d.]+/g).map(s=>s.split(',').map(Number)),
    hair=svg.querySelector('.hair'),dot=svg.querySelector('.dot');
  const show=e=>{const r=svg.getBoundingClientRect(),cx=(e.touches?e.touches[0]:e).clientX,
      x=(cx-r.left)/r.width*vb.width,i=Math.max(0,Math.min(pts.length-1,Math.round((x-2)/(vb.width-4)*(pts.length-1)))),
      [px,py]=xy[i];
    hair.setAttribute('x1',px);hair.setAttribute('x2',px);dot.setAttribute('cx',px);dot.setAttribute('cy',py);svg.classList.add('on');
    showTip(pts[i][0]+'   '+money(pts[i][1]),r.left+px/vb.width*r.width,r.top+py/vb.height*r.height);};
  svg.addEventListener('mousemove',show);svg.addEventListener('mouseleave',()=>{svg.classList.remove('on');hideTip();});});

/* 行业排序：日 / 月 / 年 / 10年年化 */
const grid=document.querySelector('.tiles'),seg=document.querySelector('section .seg');
if(grid&&seg){const ar=d=>`<svg class="i xs" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`,
  up=ar('M12 19V5M6 11l6-6 6 6'),dn=ar('M12 5v14M6 13l6 6 6-6');
  seg.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const k=b.dataset.k;
    seg.querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b));
    const tiles=[...grid.children];tiles.sort((a,c)=>(parseFloat(c.dataset[k])||-9)-(parseFloat(a.dataset[k])||-9));
    tiles.forEach(t=>{grid.appendChild(t);const v=parseFloat(t.dataset[k]),p=t.querySelector('.chg');
      p.innerHTML=isNaN(v)?'<span class="pill">—</span>':`<span class="pill ${v>0?'up':v<0?'down':''}">${v>0?up:v<0?dn:''}${sgn(v)}</span>`;});});}

/* 全部历史大图：缩放、拖动 */
const sheet=$('sheet'),cv=$('sh-canvas'),ctx=cv.getContext('2d'),msg=$('sh-msg'),cache={};
let H=null,x0=0,x1=1,logY=false,showMA=true,hover=null,tr=true,showAl=true;
$('sh-al').onchange=e=>{showAl=e.target.checked;draw();};
const ser=()=>tr&&H.a?[H.a,H.ma]:[H.c,H.m],basis=()=>tr&&H.a?'含分红':'价格';
$('sh-basis').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;tr=b.dataset.b==='tr';
  $('sh-basis').querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b));draw();});
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const day=t=>new Date(t*864e5),fmtD=t=>day(t).toISOString().slice(0,10);
function open(sym,name){evSel=null;evPos=null;$('sh-ev').hidden=true;legend();sheet.hidden=false;document.body.classList.add('lock');$('sh-name').textContent=name;
  $('sh-sub').textContent=sym;$('sh-stats').innerHTML='';msg.textContent='载入中…';H=null;draw();
  history.pushState({sheet:sym},'');
  const got=cache[sym]?Promise.resolve(cache[sym]):fetch('h/'+encodeURIComponent(sym)+'.json').then(r=>{if(!r.ok)throw r.status;return r.json();});
  got.then(h=>{cache[sym]=h;H=h;msg.textContent='';$('sh-sub').textContent=sym+' · '+fmtD(h.t[0])+' 起，共 '+
      ((h.t[h.t.length-1]-h.t[0])/365.25).toFixed(1)+' 年';track();setRange(0);})
    .catch(()=>{msg.textContent=location.protocol==='file:'?'本机直接打开时读不到历史数据：请用 dca-page --open 打开':'历史数据载入失败';});}
function close(fromPop){if(sheet.hidden)return;sheet.hidden=true;document.body.classList.remove('lock');hideTip();
  if(!fromPop&&history.state&&history.state.sheet)history.back();}
document.querySelectorAll('[data-sym]').forEach(el=>{const go=e=>{e.preventDefault();open(el.dataset.sym,el.dataset.name);};
  el.addEventListener('click',go);el.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' ')go(e);});});
$('sh-close').onclick=()=>close();sheet.addEventListener('click',e=>{if(e.target===sheet)close();});
addEventListener('keydown',e=>{if(e.key==='Escape')close();});addEventListener('popstate',()=>close(true));
$('sh-log').onchange=e=>{logY=e.target.checked;draw();};$('sh-ma').onchange=e=>{showMA=e.target.checked;draw();};
$('sh-range').addEventListener('click',e=>{const b=e.target.closest('button');if(b)setRange(+b.dataset.y);});
function track(){const T=H.tr,R=H.rule,el=$('sh-track');if(!T||!R||R[0]==null){el.innerHTML='';return;}
  const p=v=>v==null?'—':`<b class="${v>=0?'up':'down'}">${sgn(v)}</b>`,w=v=>v==null?'—':`<b>${Math.round(v*100)}%</b>`;
  el.innerHTML=`<span>${bell}回撤提醒历史 <b>${T.count}</b> 次（回撤 ≥ ${Math.round(R[0]*100)}% 开始，收窄到 ${Math.round(R[1]*100)}% 以内结束）</span>`+
    (T.done?`<span>提醒开始后 1 年：中位 ${p(T.median)}，上涨占 ${w(T.win)}</span>`:'<span>还没有满 1 年的提醒</span>')+
    `<span>对比任意一天开始持有 1 年：中位 ${p(T.base_median)}，上涨占 ${w(T.base_win)}</span>`+
    (T.done&&T.done<10?'<span>（样本少，只作参考）</span>':'')+'<span>均含分红</span>';}
const bell='<svg class="i xs" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/></svg>';
function setRange(y){if(!H)return;const n=H.t.length,last=H.t[n-1];x1=n-1;
  x0=y?Math.max(0,H.t.findIndex(t=>t>=last-y*365.25)):0;
  document.querySelectorAll('#sh-range button').forEach(b=>b.classList.toggle('on',+b.dataset.y===y));
  if(y===0&&!$('sh-log').dataset.touched){logY=(last-H.t[0])/365.25>15;$('sh-log').checked=logY;}draw();}
$('sh-log').addEventListener('change',e=>{e.target.dataset.touched=1;});
const PAD={l:8,r:64,t:40,b:26};
const EVD=JSON.parse(document.getElementById('events').textContent),CAT={};EVD.cats.forEach(c=>CAT[c.k]=c);
const dark=matchMedia('(prefers-color-scheme: dark)');const ccol=k=>dark.matches?CAT[k].cd:CAT[k].cl;
let hiddenCats=new Set(JSON.parse(localStorage.getItem('evHidden')||'[]')),marks=[],evSel=null;
function shape(g,s,x,y,r,col){g.fillStyle=col;g.strokeStyle=col;g.lineWidth=2;g.beginPath();
  if(s==='circle')g.arc(x,y,r,0,7);
  else if(s==='ring'){g.arc(x,y,r-1,0,7);g.stroke();g.beginPath();g.arc(x,y,r*0.35,0,7);}
  else if(s==='square')g.rect(x-r*.85,y-r*.85,r*1.7,r*1.7);
  else if(s==='diamond'){g.moveTo(x,y-r*1.15);g.lineTo(x+r*1.15,y);g.lineTo(x,y+r*1.15);g.lineTo(x-r*1.15,y);}
  else if(s==='triangle'){g.moveTo(x,y-r*1.1);g.lineTo(x+r*1.1,y+r*.9);g.lineTo(x-r*1.1,y+r*.9);}
  else if(s==='invtri'){g.moveTo(x,y+r*1.1);g.lineTo(x+r*1.1,y-r*.9);g.lineTo(x-r*1.1,y-r*.9);}
  else if(s==='cross'){const a=r*.42;g.rect(x-a,y-r,a*2,r*2);g.rect(x-r,y-a,r*2,a*2);}
  else if(s==='star'){for(let k=0;k<10;k++){const rr=k%2?r*.48:r*1.15,an=-Math.PI/2+k*Math.PI/5;g.lineTo(x+rr*Math.cos(an),y+rr*Math.sin(an));}}
  g.closePath();g.fill();}
function legend(){const L=$('sh-leg');L.innerHTML='';EVD.cats.forEach(c=>{const b=document.createElement('button');
  b.className=hiddenCats.has(c.k)?'off':'';b.setAttribute('aria-pressed',!hiddenCats.has(c.k));
  const sw=document.createElement('canvas'),d=devicePixelRatio||1;sw.width=12*d;sw.height=12*d;const g=sw.getContext('2d');g.scale(d,d);
  shape(g,c.s,6,6,4.6,ccol(c.k));b.append(sw,c.n);b.onclick=()=>{hiddenCats.has(c.k)?hiddenCats.delete(c.k):hiddenCats.add(c.k);
    localStorage.setItem('evHidden',JSON.stringify([...hiddenCats]));legend();draw();};L.append(b);});}
dark.addEventListener('change',()=>{legend();if(!sheet.hidden)draw();});
const firstIdx=t=>{let lo=0,hi=H.t.length-1;if(t>H.t[hi])return -1;while(lo<hi){const m=(lo+hi)>>1;H.t[m]<t?lo=m+1:hi=m;}return lo;};
const ranks={};
function rank(c,k,v){const key=(c===H.a?'a':'c')+k+'|'+H.t[0]+'|'+c.length;let arr=ranks[key];
  if(!arr){arr=[];for(let j=1;j+k<c.length;j++){if(c[j-1]&&c[j+k])arr.push(c[j+k]/c[j-1]-1);}arr.sort((p,q)=>p-q);ranks[key]=arr;}
  if(arr.length<50)return null;let lo=0,hi=arr.length;while(lo<hi){const m=(lo+hi)>>1;arr[m]<v?lo=m+1:hi=m;}return lo/arr.length;}
function evCard(e,i,X){const C=$('sh-ev'),c=ser()[0],base=i>0?c[i-1]:c[i],n=c.length;
  const imp=[['当天',0],['1周',4],['1月',20],['3月',62],['1年',251]].map(([l,k])=>{const j=i+k;if(j>=n)return `<div><b>—</b><span>${l}</span></div>`;
    const v=c[j]/base-1,q=rank(c,k,v);return `<div class="${v>=0?'up':'down'}"><b>${sgn(v)}</b><span>${l}</span>`+
      (q==null?'':`<i title="同样长度的所有历史区间里，有 ${Math.round(q*100)}% 比这次差">分位 ${Math.round(q*100)}%</i>`)+`</div>`;}).join('');
  const sw=`<svg width="12" height="12"><circle cx="6" cy="6" r="5" fill="${ccol(e.c)}"/></svg>`;
  C.innerHTML=`<div class="grip" aria-hidden="true"></div><button class="ec-x" aria-label="关闭">×</button><div class="ec-cat" style="color:${ccol(e.c)}">${sw}${CAT[e.c].n}</div>`+
    `<h3></h3><div class="ec-date">${e.d}${H.t[i]!==e.t?' · 休市，按 '+fmtD(H.t[i])+' 计':''}</div><p></p>`+
    `<div class="ec-imp">${imp}</div><div class="ec-note">事后涨跌（${basis()}）：相对事件前一个交易日收盘，按交易日计（1月≈21天）。分位：这只标的所有同样长度的历史区间里，有百分之几比这次差；接近 0% 或 100% 才算异常，50% 左右就是平常的波动</div>`;
  C.querySelector('h3').textContent=e.ti;C.querySelector('p').textContent=e.de;
  C.querySelector('.ec-x').onclick=()=>{evSel=null;C.hidden=true;draw();};
  C.hidden=false;
  if(evPos)place(evPos[0],evPos[1]);
  else{const pw=cv.clientWidth,cw=C.offsetWidth;C.style.left=Math.max(8,Math.min(pw-cw-8,X-cw/2))+'px';C.style.top='40px';}}
/* 详情卡片可以拖动（鼠标或手指），拖到哪里停在哪里，之后点开的事件也出现在这个位置 */
let evPos=null;
function place(l,t){const C=$('sh-ev'),P=C.parentElement,mx=P.clientWidth-C.offsetWidth,my=P.clientHeight-C.offsetHeight;
  l=Math.max(0,Math.min(mx,l));t=Math.max(0,Math.min(Math.max(0,my),t));C.style.left=l+'px';C.style.top=t+'px';return [l,t];}
(()=>{const C=$('sh-ev');let st=null;
  C.addEventListener('pointerdown',e=>{if(e.target.closest('button'))return;e.stopPropagation();
    st={x:e.clientX,y:e.clientY,l:C.offsetLeft,t:C.offsetTop};C.setPointerCapture(e.pointerId);C.classList.add('drag');});
  C.addEventListener('pointermove',e=>{if(!st)return;evPos=place(st.l+e.clientX-st.x,st.t+e.clientY-st.y);});
  const end=()=>{st=null;C.classList.remove('drag');};C.addEventListener('pointerup',end);C.addEventListener('pointercancel',end);})();
function size(){const r=cv.getBoundingClientRect(),d=devicePixelRatio||1;cv.width=r.width*d;cv.height=r.height*d;
  ctx.setTransform(d,0,0,d,0,0);return r;}
function view(){const n=H.t.length;x0=Math.max(0,x0);x1=Math.min(n-1,x1);if(x1-x0<20){const c=(x0+x1)/2;x0=Math.max(0,c-10);x1=Math.min(n-1,x0+20);}}
function draw(){const r=size(),w=r.width,h=r.height;ctx.clearRect(0,0,w,h);if(!H)return;view();
  const a=Math.floor(x0),b=Math.ceil(x1),[c,m]=ser();let lo=Infinity,hi=-Infinity;
  for(let i=a;i<=b;i++){lo=Math.min(lo,c[i]);hi=Math.max(hi,c[i]);if(showMA&&m[i]!=null){lo=Math.min(lo,m[i]);hi=Math.max(hi,m[i]);}}
  const f=logY?Math.log:v=>v,F=logY?Math.exp:v=>v,fl=f(lo),fh=f(hi),pad=(fh-fl)*.06||1,y0=fl-pad,y1=fh+pad;
  const X=i=>PAD.l+(i-x0)/(x1-x0)*(w-PAD.l-PAD.r),Y=v=>PAD.t+(1-(f(v)-y0)/(y1-y0))*(h-PAD.t-PAD.b);
  // 网格和刻度
  ctx.font='11px -apple-system,BlinkMacSystemFont,sans-serif';ctx.fillStyle=css('--dim');ctx.strokeStyle=css('--line');ctx.lineWidth=1;
  for(let k=0;k<=4;k++){const fy=y0+(y1-y0)*k/4,yy=Y(F(fy));ctx.beginPath();ctx.moveTo(PAD.l,yy);ctx.lineTo(w-PAD.r,yy);ctx.stroke();
    const v=F(fy);ctx.fillText('$'+(v>=1000?v.toLocaleString('en-US',{maximumFractionDigits:0}):v.toFixed(v<10?2:1)),w-PAD.r+6,yy+4);}
  const yrs=(H.t[b]-H.t[a])/365.25,step=yrs>40?10:yrs>16?5:yrs>7?2:yrs>2.5?1:0;let lastX=-99;
  for(let i=a;i<=b;i++){const d=day(H.t[i]),prev=i>0?day(H.t[i-1]):null;let lab=null;
    if(step&&prev&&d.getUTCFullYear()!==prev.getUTCFullYear()&&d.getUTCFullYear()%step===0)lab=String(d.getUTCFullYear());
    if(!step&&prev&&d.getUTCMonth()!==prev.getUTCMonth()&&(yrs>1||d.getUTCMonth()%1===0))lab=(d.getUTCMonth()===0?d.getUTCFullYear()+'年':(d.getUTCMonth()+1)+'月');
    if(lab&&X(i)-lastX>44){lastX=X(i);ctx.fillText(lab,X(i)-12,h-8);ctx.beginPath();ctx.moveTo(X(i),PAD.t);ctx.lineTo(X(i),h-PAD.b);ctx.globalAlpha=.5;ctx.stroke();ctx.globalAlpha=1;}}
  // 线：点太多时按像素抽稀（保留每段最高和最低）
  const line=(arr,color,width,dash)=>{ctx.save();ctx.beginPath();ctx.rect(PAD.l,0,w-PAD.l-PAD.r,h);ctx.clip();
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.lineJoin='round';ctx.setLineDash(dash||[]);ctx.beginPath();
    const per=Math.max(1,Math.floor((b-a)/(w*1.5)));let started=false;
    for(let i=a;i<=b;i+=per){let mn=null,mx=null,imn=i,imx=i;for(let j=i;j<Math.min(b+1,i+per);j++){const v=arr[j];if(v==null)continue;
        if(mn===null||v<mn){mn=v;imn=j;}if(mx===null||v>mx){mx=v;imx=j;}}
      if(mn===null){started=false;continue;}const seq=imn<imx?[[imn,mn],[imx,mx]]:[[imx,mx],[imn,mn]];
      for(const[j,v]of seq){if(!started){ctx.moveTo(X(j),Y(v));started=true;}else ctx.lineTo(X(j),Y(v));}}
    ctx.stroke();ctx.restore();};
  // 回撤提醒期：淡橙色底
  if(showAl&&H.al){ctx.save();ctx.fillStyle=css('--warn-bg');ctx.beginPath();ctx.rect(PAD.l,0,w-PAD.l-PAD.r,h);ctx.clip();
    for(const[s0,e0]of H.al){const i0=firstIdx(s0),i1=e0==null?H.t.length-1:firstIdx(e0);if(i0<0||i1<a||i0>b)continue;
      ctx.fillRect(X(i0),PAD.t,Math.max(1,X(i1)-X(i0)),h-PAD.t-PAD.b);}ctx.restore();}
  const up=c[b]>=c[a],col=css(up?'--up':'--down');
  if(showMA)line(m,css('--ma'),1.5,[5,4]);line(c,col,2);
  // 区间统计
  const span=(H.t[b]-H.t[a])/365.25,chg=c[b]/c[a]-1,cg=span>0.5?Math.pow(c[b]/c[a],1/span)-1:null;
  let peak=c[a],mdd=0;for(let i=a;i<=b;i++){peak=Math.max(peak,c[i]);mdd=Math.min(mdd,c[i]/peak-1);}
  const chip=(l,v,t)=>`<div class="chip ${t||''}"><div class="cl"><span>${l}</span></div><div class="cv">${v}</div></div>`;
  $('sh-stats').innerHTML=chip(fmtD(H.t[a])+' → '+fmtD(H.t[b]),span.toFixed(1)+' 年')+chip('区间涨跌（'+basis()+'）',sgn(chg),chg>=0?'up':'down')+
    chip('区间年化（'+basis()+'）',cg==null?'—':sgn(cg),cg==null?'':cg>=0?'up':'down')+chip('区间最大回撤',sgn(mdd));
  // 事件：顶部标记带（挤在一起时分到第二、三行）+ 淡淡的竖线
  marks=[];const rowsX=[-99,-99,-99];
  for(const e of EVD.ev){if(hiddenCats.has(e.c))continue;const i=firstIdx(e.t);if(i<0||i<a||i>b||e.t<H.t[0])continue;
    const xx=X(i);let row=rowsX.findIndex(px=>xx-px>11);if(row<0)row=2;rowsX[row]=xx;const yy=10+row*11,col=ccol(e.c),sel=evSel&&evSel.e===e;
    ctx.save();ctx.globalAlpha=sel?.9:.22;ctx.strokeStyle=col;ctx.lineWidth=sel?1.5:1;ctx.setLineDash(sel?[]:[2,3]);
    ctx.beginPath();ctx.moveTo(xx,yy+5);ctx.lineTo(xx,h-PAD.b);ctx.stroke();ctx.restore();
    shape(ctx,CAT[e.c].s,xx,yy,sel?5.5:4.2,col);marks.push({e,i,x:xx,y:yy});}
  if(evSel){const key=evSel.e.t+'|'+evSel.e.ti+'|'+basis();
    if(evSel.key!==key){const i=firstIdx(evSel.e.t),mk=marks.find(m=>m.e===evSel.e);evSel.key=key;if(i>=0)evCard(evSel.e,i,mk?mk.x:cv.clientWidth/2);}}
  // 十字线
  if(hover!=null&&hover>=a&&hover<=b){const xx=X(hover),yy=Y(c[hover]);ctx.strokeStyle=css('--dim');ctx.setLineDash([]);
    ctx.beginPath();ctx.moveTo(xx,PAD.t);ctx.lineTo(xx,h-PAD.b);ctx.stroke();ctx.fillStyle=col;ctx.beginPath();ctx.arc(xx,yy,4,0,7);ctx.fill();
    const rr=cv.getBoundingClientRect();showTip(fmtD(H.t[hover])+'   收盘 '+money(H.c[hover])+(tr&&H.a?'   复权 '+money(c[hover]):'')+(showMA&&m[hover]!=null?'   MA200 '+money(m[hover]):''),rr.left+xx,rr.top+yy);}
}
// 交互：滚轮/触控板缩放，拖动平移，双指缩放，双击回到全部
const idxAt=px=>{const r=cv.getBoundingClientRect();return x0+(px-r.left-PAD.l)/(r.width-PAD.l-PAD.r)*(x1-x0);};
const zoom=(k,px)=>{const c=Math.max(x0,Math.min(x1,idxAt(px)));x0=c-(c-x0)*k;x1=c+(x1-c)*k;clearOn();draw();};
const clearOn=()=>document.querySelectorAll('#sh-range button').forEach(b=>b.classList.remove('on'));
cv.addEventListener('wheel',e=>{if(!H)return;e.preventDefault();
  if(Math.abs(e.deltaX)>Math.abs(e.deltaY)&&!e.ctrlKey){const d=e.deltaX/cv.clientWidth*(x1-x0);x0+=d;x1+=d;clearOn();draw();}
  else zoom(Math.exp(e.deltaY*(e.ctrlKey?.01:.0015)),e.clientX);},{passive:false});
const ptrs=new Map();let drag=null,pinch=null;
cv.addEventListener('pointerdown',e=>{if(!H)return;cv.setPointerCapture(e.pointerId);ptrs.set(e.pointerId,e.clientX);
  if(ptrs.size===1)drag={x:e.clientX,a:x0,b:x1};else{const xs=[...ptrs.values()];pinch={d:Math.abs(xs[0]-xs[1]),c:(xs[0]+xs[1])/2,a:x0,b:x1};drag=null;}});
cv.addEventListener('pointermove',e=>{if(!H)return;
  if(ptrs.has(e.pointerId))ptrs.set(e.pointerId,e.clientX);
  if(pinch&&ptrs.size===2){const xs=[...ptrs.values()],d=Math.abs(xs[0]-xs[1])||1,k=pinch.d/d;x0=pinch.a;x1=pinch.b;
    const c=Math.max(x0,Math.min(x1,idxAt(pinch.c)));x0=c-(c-pinch.a)*k;x1=c+(pinch.b-c)*k;hover=null;clearOn();draw();return;}
  if(drag&&ptrs.size===1){const r=cv.getBoundingClientRect(),d=(e.clientX-drag.x)/(r.width-PAD.l-PAD.r)*(drag.b-drag.a);
    if(Math.abs(e.clientX-drag.x)>3){x0=drag.a-d;x1=drag.b-d;hover=null;clearOn();hideTip();draw();return;}}
  const mk=e.pointerType==='mouse'?hitMark(e.clientX,e.clientY):null;cv.style.cursor=mk?'pointer':'';
  if(mk){hover=null;draw();const r=cv.getBoundingClientRect();showTip(mk.e.d+'  '+mk.e.ti,r.left+mk.x,r.top+mk.y+46);return;}
  hover=Math.round(idxAt(e.clientX));hover=Math.max(Math.floor(x0),Math.min(Math.ceil(x1),hover));draw();});
const hitMark=(cx,cy)=>{const r=cv.getBoundingClientRect(),x=cx-r.left,y=cy-r.top;let best=null,bd=1e9;
  for(const m of marks){const d=Math.hypot(m.x-x,(m.y-y)*0.6);if(d<bd){bd=d;best=m;}}return bd<(matchMedia('(pointer:coarse)').matches?16:9)?best:null;};
let downAt=null;cv.addEventListener('pointerdown',e=>{downAt=[e.clientX,e.clientY];});
cv.addEventListener('click',e=>{if(!H||!downAt||Math.hypot(e.clientX-downAt[0],e.clientY-downAt[1])>5)return;
  const m=hitMark(e.clientX,e.clientY);if(m){evSel={e:m.e};hover=null;hideTip();draw();}});
const up=e=>{ptrs.delete(e.pointerId);if(ptrs.size<2)pinch=null;if(!ptrs.size)drag=null;if(e.pointerType!=='mouse'){hover=null;hideTip();draw();}};
cv.addEventListener('pointerup',up);cv.addEventListener('pointercancel',up);
cv.addEventListener('pointerleave',e=>{if(e.pointerType==='mouse'){hover=null;hideTip();draw();}});
cv.addEventListener('dblclick',()=>setRange(0));addEventListener('resize',()=>{if(!sheet.hidden)draw();});
})();
</script>"""


# ---------- 命令 ----------

def pages_dir() -> Path:
    from .config import ROOT
    return ROOT / "data" / "pages"


def write(ctx: dict, out_dir: Path, generated: datetime | None = None) -> Path:
    """写 index.html 和 h/<代码>.json（历史目录每次重写，去掉已不在观察列表里的）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    hist = out_dir / HISTORY_DIR
    if hist.exists():
        shutil.rmtree(hist)
    hist.mkdir()
    for sym, h in ctx["histories"].items():
        (hist / f"{sym}.json").write_text(json.dumps(h, separators=(",", ":")), encoding="utf-8")
    out = out_dir / "index.html"
    out.write_text(build(ctx, generated), encoding="utf-8")
    return out


def render(today: date | None = None) -> Path:
    """读本地数据，写 data/pages/，返回 index.html 的路径。"""
    from .config import db_path, load_events, load_settings, load_watchlist
    from .schedule import problem
    from .storage import Storage

    from .alerts import log
    store, settings = Storage(db_path()), load_settings()
    ctx = collect(store, load_watchlist(), settings, today or date.today(), load_events())
    log(store, ctx["metrics"], settings.get("signals", {}))  # 每天记一笔提醒状态，以后可以回头检验
    if (p := problem()):
        ctx["issues"].insert(0, p)
    out = write(ctx, pages_dir())
    for line in ctx["issues"]:
        print(f"数据问题：{line}")
    return out


def serve(port: int = 8765) -> None:
    """本机预览：历史数据要通过 http 读取，直接双击打开 html 读不到。Ctrl+C 停止。"""
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(pages_dir()))
    handler.log_message = lambda *a: None
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        url = f"http://127.0.0.1:{port}/"
        print(f"本机预览：{url}（Ctrl+C 停止）")
        webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="生成静态页面 data/pages/index.html")
    parser.add_argument("--open", action="store_true", help="生成后在本机浏览器里打开（Ctrl+C 停止预览）")
    args = parser.parse_args()
    out = render()
    print(f"页面已生成：{out}")
    if args.open:
        serve()


if __name__ == "__main__":
    main()
