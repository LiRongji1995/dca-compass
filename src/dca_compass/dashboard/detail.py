import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dca_compass.dashboard import data
from dca_compass.metrics import price_metrics, valuation_metrics

st.title("详情")
data.require_data()

info = data.symbol_info()
options = list(info.index)

# 选中的标的：URL ?symbol= 优先，其次是观察页点击，默认第一个
qp = st.query_params.get("symbol", "").upper()
if qp in options:
    st.session_state["detail_symbol"] = qp
elif st.session_state.get("detail_symbol") not in options:
    st.session_state["detail_symbol"] = options[0]


def sync_url():
    st.query_params["symbol"] = st.session_state["detail_symbol"]


def label(sym: str) -> str:
    r = info.loc[sym]
    extra = r["name"] if isinstance(r["name"], str) else r["sector"]
    return f"{sym} · {r['kind_label']} · {extra}"


c = st.columns([3, 3, 1])
sym = c[0].selectbox("标的", options, key="detail_symbol", format_func=label, on_change=sync_url)
st.query_params["symbol"] = sym
RANGES = {"1年": 1, "3年": 3, "5年": 5, "10年": 10, "全部": None}
rng = c[1].segmented_control("区间", list(RANGES), default="3年") or "3年"
log_y = c[2].toggle("对数坐标")

p = data.prices(sym)
if p.empty:
    st.warning(f"{sym} 没有行情数据，运行 `uv run dca-update --symbols {sym}`。")
    st.stop()

# 关键指标
settings = data.settings()
v = settings.get("valuation", {})
pm = price_metrics(p)
vm = valuation_metrics(data.valuations(sym), v.get("history_years", 5), v.get("min_samples", 20))
pct = lambda x: "—" if pd.isna(x) else f"{x:+.1%}"
k = st.columns(6)
k[0].metric("现价", f"${pm['price']:,.2f}", pct(pm["ret_1d"]), help=f"{pm['date']:%Y-%m-%d} 收盘")
k[1].metric("年涨跌", pct(pm["ret_1y"]))
k[2].metric("距52周高点", pct(pm["dd_52w"]), help=f"52 周高点 ${pm['high_52w']:,.2f}")
k[3].metric("偏离 MA200（200日均线）", pct(pm["ma200_dev"]))
k[4].metric("历史最大回撤", pct(pm["max_dd"]), help=f"谷底 {pm['max_dd_date']:%Y-%m-%d}")
k[5].metric(
    "PE（市盈率）/ 分位",
    "—" if pd.isna(vm["pe"]) else f"{vm['pe']:.1f}",
    None if pd.isna(vm["pe_pct"]) else f"分位 {vm['pe_pct']:.0%}",
    delta_color="off",
    help=f"估值快照 {vm['pe_samples']} 天" + ("" if pd.isna(vm["forward_pe"]) else f"；远期 PE（预期市盈率）{vm['forward_pe']:.1f}"),
)

m = data.metrics()
if sym in m.index and m.loc[sym, "reasons"]:
    tag = "回撤提醒" if m.loc[sym, "consider_add"] else "提示"
    st.info(f"**{tag}**：{m.loc[sym, 'reasons']}")

# 价格 + 200 日均线
ma200 = p["close"].rolling(200).mean()
years = RANGES[rng]
start = p.index[-1] - pd.DateOffset(years=years) if years else p.index[0]
view, ma_view = p.loc[start:], ma200.loc[start:]

fig = go.Figure()
fig.add_scatter(x=view.index, y=view["close"], name="收盘价", line=dict(color=data.BLUE, width=2),
                hovertemplate="$%{y:,.2f}")
fig.add_scatter(x=ma_view.index, y=ma_view, name="200日均线", line=dict(color=data.ORANGE, width=2),
                hovertemplate="$%{y:,.2f}")


fig.update_layout(
    height=480, margin=dict(l=0, r=0, t=10, b=0), hovermode="x unified",
    legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
    yaxis=dict(type="log" if log_y else "linear", tickprefix="$", gridcolor="rgba(128,128,128,0.15)"),
    xaxis=dict(showgrid=False),
)
st.plotly_chart(fig, width="stretch")


# 估值历史
vals = data.valuations(sym)
st.subheader("PE 历史")
if len(vals) >= 2:
    fv = go.Figure()
    fv.add_scatter(x=vals.index, y=vals["pe"], name="PE", line=dict(color=data.BLUE, width=2))
    if vals["forward_pe"].notna().any():
        fv.add_scatter(x=vals.index, y=vals["forward_pe"], name="远期 PE", line=dict(color=data.ORANGE, width=2))
    fv.update_layout(height=260, margin=dict(l=0, r=0, t=10, b=0), hovermode="x unified",
                     legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0))
    st.plotly_chart(fv, width="stretch")
else:
    st.caption(f"目前只有 {len(vals)} 天的估值快照。每天运行 `dca-update` 会积累一份，用于计算历史分位。")
