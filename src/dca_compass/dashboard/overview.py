import streamlit as st

from dca_compass.dashboard import data

st.title("总览")
data.require_data()

m = data.metrics()
rules = data.settings().get("signals", {})

idx = m[m["kind"] == "index"]
cols = st.columns(max(len(idx), 1))
for c, (sym, r) in zip(cols, idx.iterrows()):
    c.metric(f"{sym} · {r['name']}", f"${r['price']:,.2f}", f"{r['ret_1d']:+.2%}",
             help=f"年涨跌 {r['ret_1y']:+.1%}；距52周高点 {r['dd_52w']:+.1%}；偏离 MA200（200日均线）{r['ma200_dev']:+.1%}")

flagged = m[m["consider_add"]].sort_values("dd_52w")
st.subheader(f"回撤提醒（{len(flagged)}）")
if flagged.empty:
    st.caption("当前没有标的触发阈值。")
else:
    st.dataframe(
        flagged[["kind_label", "sector", "price", "reasons"]],
        column_config={
            "_index": "代码", "kind_label": "类型", "sector": "行业",
            "price": st.column_config.NumberColumn("现价", format="dollar"),
            "reasons": "原因",
        },
        width="stretch",
    )
st.caption(f"阈值：距52周高点回撤 ≥ {rules.get('drawdown_from_high', 0):.0%}，"
           f"或 PE（市盈率）历史分位 ≤ {rules.get('valuation_percentile', 0):.0%}。在 config/settings.yaml 中设置。")
