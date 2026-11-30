"""静态 HTML 页面：总览、持仓、加码提示、观察列表，一个自包含文件，手机和电脑都能看。

只读本地数据（SQLite 行情、买入记录、配置），不联网。页面跟随系统浅色/深色。
dca-page 写到 data/pages/index.html；dca-publish 把它上传到私有站点。
"""

from __future__ import annotations

import argparse
import html
import json
import math
import webbrowser
from datetime import date, datetime
from pathlib import Path

import pandas as pd

KIND_LABELS = {"index": "指数 ETF", "sector": "行业 ETF", "stock": "个股"}
STALE_DAYS = 4          # 最新行情比今天早这么多天（自然日）以上，算数据过期
SPARK_WEEKS = 52        # 走势小图的长度


# ---------- 收集数据 ----------

def collect(store, watchlist, settings: dict, tx: pd.DataFrame, is_example: bool, today: date) -> dict:
    """把页面要用的东西算好，放进一个字典（build 只负责排版）。"""
    from .metrics import compute_all
    from .portfolio import latest_prices, summarize
    from .signals import add_flags, dca_reminder

    metrics = compute_all(store, watchlist, settings)
    if not metrics.empty:
        metrics = add_flags(metrics, settings.get("signals", {}))
    prices, as_of = latest_prices(store, tx["symbol"].unique()) if not tx.empty else ({}, None)
    table, total = summarize(tx, prices, as_of or today) if not tx.empty else (pd.DataFrame(), {})

    sparks = {}
    for sym in metrics.index:
        close = store.load_prices(sym)["close"].dropna()
        close = close[close.index[-1] - pd.DateOffset(weeks=SPARK_WEEKS):]
        weekly = close.resample("W-FRI").last().dropna()  # 每周一点，页面小
        if len(weekly) and weekly.index[-1] != close.index[-1]:
            weekly.iloc[-1] = close.iloc[-1]
        sparks[sym] = [(d.strftime("%Y-%m-%d"), round(float(v), 2)) for d, v in weekly.items()]

    return {
        "today": today,
        "metrics": metrics,
        "table": table,
        "total": total,
        "as_of": as_of,
        "reminder": dca_reminder(today, settings.get("dca_plan", {}), tx),
        "is_example": is_example,
        "issues": issues(watchlist, metrics, total, settings, is_example, today),
        "sparks": sparks,
        "rules": settings.get("signals", {}),
    }


def issues(watchlist, metrics: pd.DataFrame, total: dict, settings: dict, is_example: bool, today: date) -> list[str]:
    """数据问题：缺行情、行情过期、PE 样本不足、用的是示例记录。缺了就写缺了，不当作 0。"""
    out = []
    no_data = [s.symbol for s in watchlist if s.symbol not in metrics.index]
    if no_data:
        out.append(f"没有行情：{'、'.join(no_data)}（运行 dca-update）")
    if total.get("missing_prices"):
        out.append(f"持仓缺少行情，未计入合计：{'、'.join(total['missing_prices'])}")
    if not metrics.empty:
        latest = metrics["date"].max().date()
        if (today - latest).days > STALE_DAYS:
            out.append(f"行情停在 {latest}，已过期（运行 dca-update）")
        min_samples = settings.get("valuation", {}).get("min_samples", 20)
        has_pe = metrics["pe"].notna()
        short = metrics[has_pe & metrics["pe_pct"].isna()]
        if len(short):
            out.append(f"PE 快照不足 {min_samples} 个，分位未计算：{len(short)} 个标的（每天运行 dca-update 会慢慢积累）")
        if (~has_pe).any():
            out.append(f"没有 PE：{'、'.join(metrics.index[~has_pe])}（多为 ETF，数据源不提供）")
    if is_example:
        out.append("用的是示例买入记录（config/transactions.example.csv）")
    return out


# ---------- 格式化 ----------

def _nan(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def pct(v, signed: bool = True, digits: int = 1) -> str:
    if _nan(v):
        return '<span class="na">—</span>'
    s = f"{v:+.{digits}%}" if signed else f"{v:.{digits}%}"
    cls = "" if not signed or v == 0 else (" up" if v > 0 else " down")
    return f'<span class="num{cls}">{s.replace("-", "−")}</span>'


def money(v, signed: bool = False, digits: int = 0) -> str:
    if _nan(v):
        return '<span class="na">—</span>'
    s = f"{v:+,.{digits}f}" if signed else f"{v:,.{digits}f}"
    s = s.replace("+", "+$").replace("-", "−$") if signed else f"${s}"
    return f'<span class="num">{s}</span>'


def num(v, digits: int = 1) -> str:
    return '<span class="na">—</span>' if _nan(v) else f'<span class="num">{v:,.{digits}f}</span>'


def esc(v) -> str:
    return "" if _nan(v) else html.escape(str(v))


def who(r) -> str:
    """名称（指数 ETF）或行业（行业 ETF、个股）。缺失的是 NaN，不能用 or。"""
    return next((v for v in (r.get("name"), r.get("sector")) if not _nan(v) and v), "")


def spark(points: list[tuple[str, float]], w: int = 120, h: int = 32) -> str:
    """一年走势小图（周收盘）。悬停显示日期和价格。"""
    if len(points) < 2:
        return '<span class="na">—</span>'
    vals = [v for _, v in points]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    xs = [round(i * (w - 4) / (len(vals) - 1) + 2, 1) for i in range(len(vals))]
    ys = [round(h - 3 - (v - lo) / span * (h - 6), 1) for v in vals]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(zip(xs, ys)))
    data = html.escape(json.dumps(points, separators=(",", ":")))
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" data-points="{data}" role="img" '
            f'aria-label="近一年走势，{points[0][0]} {vals[0]:,.2f} 到 {points[-1][0]} {vals[-1]:,.2f}">'
            f'<path d="{path}"/><circle class="end" cx="{xs[-1]}" cy="{ys[-1]}" r="2.5"/>'
            f'<line class="hair" x1="0" x2="0" y1="0" y2="{h}"/><circle class="dot" r="3"/></svg>')


# ---------- 排版 ----------

def build(ctx: dict, generated: datetime | None = None) -> str:
    generated = generated or datetime.now()
    parts = [_head(), '<main>', _header(ctx, generated), _issues(ctx), _reminder(ctx), _portfolio(ctx),
             _flagged(ctx), _watch(ctx), _footer(ctx), '</main>', _script(), '</body></html>']
    return "\n".join(p for p in parts if p)


def _header(ctx: dict, generated: datetime) -> str:
    as_of = ctx["as_of"] or (ctx["metrics"]["date"].max().date() if not ctx["metrics"].empty else None)
    return (f'<header><h1>DCA Compass</h1><p class="sub">行情截至 {esc(as_of) or "—"} · '
            f'页面生成于 {generated:%Y-%m-%d %H:%M}</p></header>')


def _issues(ctx: dict) -> str:
    if not ctx["issues"]:
        return '<p class="ok">✓ 数据齐全</p>'
    items = "".join(f"<li>{esc(i)}</li>" for i in ctx["issues"])
    return f'<section class="issues"><h2>⚠ 数据问题</h2><ul>{items}</ul></section>'


def _reminder(ctx: dict) -> str:
    r = ctx["reminder"]
    if not r["allocations"] and not r.get("next_date"):
        return ""
    overdue = [a["symbol"] for a in r["allocations"] if a["overdue"]]
    if overdue:
        cls, head = "warn", f"⚠ 本月定投逾期未买：{'、'.join(overdue)}"
    elif r["remind"] and any(not a["bought_this_month"] for a in r["allocations"]):
        cls, head = "soon", "⏰ 该准备定投了"
    else:
        cls, head = "", "🗓 定投计划"
    rows = "".join(
        f'<tr><td class="sym">{esc(a["symbol"])}</td><td>{money(a["amount"])}</td>'
        f'<td>{"✓ 本月已买" if a["bought_this_month"] else ("⚠ 逾期未买" if a["overdue"] else "待买")}</td></tr>'
        for a in r["allocations"])
    return (f'<section class="card {cls}"><h2>{head}</h2>'
            f'<p>下一个定投日 <b>{r["next_date"]:%Y-%m-%d}</b>（{r["days_until"]} 天后）</p>'
            f'<div class="scroll"><table><thead><tr><th>代码</th><th>每期</th><th>本月</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div></section>')


def _portfolio(ctx: dict) -> str:
    total, table = ctx["total"], ctx["table"]
    if not total:
        return '<section class="card"><h2>持仓</h2><p class="dim">还没有买入记录。</p></section>'
    tiles = [
        ("市值", money(total["market_value"])),
        ("累计投入", money(total["invested"])),
        ("收益", f'{money(total["pnl"], signed=True)} {pct(total["return"])}'),
        ("XIRR（年化）", pct(total["xirr"], signed=False)),
    ]
    tiles_html = "".join(f'<div class="tile"><div class="label">{k}</div><div class="value">{v}</div></div>'
                         for k, v in tiles)
    note = (f'<p class="dim">{total["n_buys"]} 笔买入，首笔 {total["first_buy"]:%Y-%m-%d}'
            f'{"（示例记录）" if ctx["is_example"] else ""}</p>')
    rows = "".join(
        f'<tr><td class="sym">{esc(sym)}</td><td>{pct(r["weight"], signed=False)}</td><td>{money(r["market_value"])}</td>'
        f'<td>{money(r["invested"])}</td><td>{money(r["pnl"], signed=True)}</td><td>{pct(r["return"])}</td>'
        f'<td>{pct(r["xirr"])}</td><td>{money(r["avg_cost"], digits=2)}</td><td>{money(r["price"], digits=2)}</td>'
        f'<td>{num(r["shares"], 4)}</td><td>{r["n_buys"]}</td></tr>'
        for sym, r in table.sort_values("market_value", ascending=False, na_position="last").iterrows())
    return (f'<section class="card"><h2>持仓</h2><div class="tiles">{tiles_html}</div>{note}'
            f'<div class="scroll"><table class="sticky"><thead><tr><th>代码</th><th>占比</th><th>市值</th><th>投入</th><th>收益</th>'
            f'<th>收益率</th><th>XIRR</th><th>平均成本</th><th>现价</th><th>份额</th><th>买入次数</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div></section>')


def _flagged(ctx: dict) -> str:
    m = ctx["metrics"]
    if m.empty:
        return ""
    flagged = m[m["consider_add"]].sort_values("dd_52w")
    rules = ctx["rules"]
    th = []
    if rules.get("drawdown_from_high") is not None:
        th.append(f"距 52 周高点回撤 ≥ {rules['drawdown_from_high']:.0%}")
    if rules.get("valuation_percentile") is not None:
        th.append(f"PE 分位 ≤ {rules['valuation_percentile']:.0%}")
    rule_note = f'<p class="dim">阈值：{" 或 ".join(th)}</p>' if th else ""
    if flagged.empty:
        return f'<section class="card"><h2>可考虑加码（0）</h2>{rule_note}<p class="dim">当前没有标的触发阈值。</p></section>'
    items = "".join(
        f'<li><span class="sym">{esc(sym)}</span> <span class="dim">{esc(who(r))}</span>'
        f'<span class="why">{esc(r["reasons"])}</span></li>'
        for sym, r in flagged.iterrows())
    return (f'<section class="card flag"><h2>可考虑加码（{len(flagged)}）</h2>{rule_note}'
            f'<ul class="flags">{items}</ul></section>')


def _watch(ctx: dict) -> str:
    m = ctx["metrics"]
    if m.empty:
        return ""
    blocks = []
    for kind, label in KIND_LABELS.items():
        part = m[m["kind"] == kind]
        if part.empty:
            continue
        part = part.sort_values(["sector", "dd_52w"] if kind == "stock" else "dd_52w", na_position="last")
        hl, badge = ' class="hl"', '<span class="badge">加码</span>'
        rows = "".join(
            f'<tr{hl if r["consider_add"] else ""}><td class="sym">{esc(sym)}'
            f'{badge if r["consider_add"] else ""}'
            f'<div class="dim small">{esc(who(r))}</div></td>'
            f'<td>{spark(ctx["sparks"].get(sym, []))}</td><td>{money(r["price"], digits=2)}</td>'
            f'<td>{pct(r["ret_1d"])}</td><td>{pct(r["ret_1m"])}</td><td>{pct(r["ret_1y"])}</td>'
            f'<td>{pct(r["dd_52w"])}</td><td>{pct(r["ma200_dev"])}</td><td>{pct(r["max_dd"])}</td>'
            f'<td>{num(r["pe"])}</td><td>{pct(r["pe_pct"], signed=False, digits=0)}</td></tr>'
            for sym, r in part.iterrows())
        blocks.append(
            f'<h3>{label}</h3><div class="scroll"><table class="watch sticky"><thead><tr><th>代码</th><th>近一年</th>'
            f'<th>现价</th><th>日</th><th>月</th><th>年</th><th>距52周高点</th><th>偏离200日线</th><th>最大回撤</th>'
            f'<th>PE</th><th>PE分位</th></tr></thead><tbody>{rows}</tbody></table></div>')
    return f'<section class="card"><h2>观察</h2>{"".join(blocks)}</section>'


def _footer(ctx: dict) -> str:
    return '<footer>仅为提示，不构成交易建议，也不自动交易。数据来自本机，按日更新。</footer>'


def _head() -> str:
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<meta name="color-scheme" content="light dark"><title>DCA Compass</title><style>
:root{--bg:#f5f5f7;--card:#fff;--line:rgba(0,0,0,.08);--fg:#1d1d1f;--dim:#6e6e73;--accent:#2a78d6;
--up:#0a7d32;--down:#c4302b;--warn-bg:rgba(250,178,25,.16);--bad-bg:rgba(208,59,59,.10);--hl:rgba(42,120,214,.07);
--shadow:0 1px 2px rgba(0,0,0,.04),0 6px 24px rgba(0,0,0,.05)}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--line:rgba(255,255,255,.12);--fg:#f5f5f7;
--dim:#98989d;--accent:#3987e5;--up:#30d158;--down:#ff6961;--warn-bg:rgba(250,178,25,.18);--bad-bg:rgba(255,69,58,.18);
--hl:rgba(57,135,229,.14);--shadow:none}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);-webkit-font-smoothing:antialiased;
font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 40px}
header h1{font-size:28px;margin:0;letter-spacing:.01em}.sub{color:var(--dim);margin:4px 0 16px;font-size:13px}
h2{font-size:18px;margin:0 0 10px}h3{font-size:15px;margin:18px 0 8px;color:var(--dim);font-weight:600}
.card{background:var(--card);border-radius:16px;padding:18px;margin:0 0 14px;box-shadow:var(--shadow)}
.card.warn{background:var(--bad-bg)}.card.soon{background:var(--warn-bg)}
.issues{background:var(--warn-bg);border-radius:16px;padding:14px 18px;margin:0 0 14px}
.issues ul{margin:0;padding-left:20px}.ok{color:var(--up);margin:0 0 14px;font-size:14px}
.dim{color:var(--dim)}.small{font-size:12px;font-weight:400}p{margin:6px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0 0 8px}
.tile{border:1px solid var(--line);border-radius:12px;padding:10px 12px}
.tile .label{color:var(--dim);font-size:12px}.tile .value{font-size:20px;font-weight:600}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;font-size:13px;white-space:nowrap}
th{color:var(--dim);font-weight:500;text-align:right;padding:6px 8px;border-bottom:1px solid var(--line)}
td{text-align:right;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:middle}
th:first-child,td:first-child{text-align:left}
.sticky th:first-child,.sticky td:first-child{position:sticky;left:0;background:var(--card)}
tr.hl td{background:var(--hl)}tr.hl td:first-child{background:linear-gradient(var(--hl),var(--hl)),var(--card)}
.sym{font-weight:600}.num{font-variant-numeric:tabular-nums}.up{color:var(--up)}.down{color:var(--down)}
.na{color:var(--dim)}
.badge{display:inline-block;margin-left:6px;font-size:11px;font-weight:600;color:var(--accent);
border:1px solid var(--accent);border-radius:6px;padding:0 4px}
.flags{list-style:none;margin:0;padding:0}.flags li{padding:8px 0;border-bottom:1px solid var(--line)}
.flags li:last-child{border:0}.flags .why{display:block;font-size:13px}
.spark{display:block;overflow:visible}.spark path{fill:none;stroke:var(--accent);stroke-width:1.5;
stroke-linejoin:round;stroke-linecap:round}.spark .end{fill:var(--accent)}
.spark .hair{stroke:var(--dim);stroke-width:1;opacity:0}.spark .dot{fill:var(--accent);stroke:var(--card);stroke-width:2;opacity:0}
.spark.on .hair,.spark.on .dot{opacity:1}
#tip{position:fixed;pointer-events:none;background:var(--fg);color:var(--bg);font-size:12px;padding:4px 8px;
border-radius:6px;opacity:0;white-space:nowrap;z-index:10}
footer{color:var(--dim);font-size:12px;text-align:center;margin-top:20px}
</style></head><body><div id="tip"></div>"""


def _script() -> str:
    return """<script>
(()=>{const tip=document.getElementById('tip');
document.querySelectorAll('svg.spark').forEach(svg=>{
  const pts=JSON.parse(svg.dataset.points),vb=svg.viewBox.baseVal,
        path=svg.querySelector('path').getAttribute('d').match(/[\\d.]+,[\\d.]+/g).map(s=>s.split(',').map(Number)),
        hair=svg.querySelector('.hair'),dot=svg.querySelector('.dot');
  const show=e=>{const r=svg.getBoundingClientRect(),cx=(e.touches?e.touches[0]:e).clientX,
      x=(cx-r.left)/r.width*vb.width,i=Math.max(0,Math.min(pts.length-1,Math.round((x-2)/(vb.width-4)*(pts.length-1))));
    const [px,py]=path[i];hair.setAttribute('x1',px);hair.setAttribute('x2',px);dot.setAttribute('cx',px);dot.setAttribute('cy',py);
    svg.classList.add('on');tip.textContent=pts[i][0]+'  $'+pts[i][1].toLocaleString('en-US',{minimumFractionDigits:2});
    tip.style.opacity=1;tip.style.left=(r.left+px/vb.width*r.width+8)+'px';tip.style.top=(r.top-28)+'px';};
  const hide=()=>{svg.classList.remove('on');tip.style.opacity=0;};
  svg.addEventListener('mousemove',show);svg.addEventListener('touchmove',show,{passive:true});
  svg.addEventListener('touchstart',show,{passive:true});svg.addEventListener('mouseleave',hide);
  svg.addEventListener('touchend',()=>setTimeout(hide,1200));});})();
</script>"""


# ---------- 命令 ----------

def pages_dir() -> Path:
    from .config import ROOT
    return ROOT / "data" / "pages"


def render(today: date | None = None) -> Path:
    """读本地数据，写 data/pages/index.html，返回路径。"""
    from .config import CONFIG_DIR, db_path, load_settings, load_watchlist, transactions_path
    from .portfolio import load_transactions
    from .storage import Storage

    path = transactions_path()
    ctx = collect(Storage(db_path()), load_watchlist(), load_settings(), load_transactions(path),
                  path.parent == CONFIG_DIR and path.name.endswith(".example.csv"), today or date.today())
    from .schedule import problem
    if (p := problem()):
        ctx["issues"].insert(0, p)
    out = pages_dir() / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(ctx), encoding="utf-8")
    for line in ctx["issues"]:
        print(f"数据问题：{line}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="生成静态页面 data/pages/index.html")
    parser.add_argument("--open", action="store_true", help="生成后用浏览器打开")
    args = parser.parse_args()
    out = render()
    print(f"页面已生成：{out}")
    if args.open:
        webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
