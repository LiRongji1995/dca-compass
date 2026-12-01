import pandas as pd

from dca_compass import alerts
from dca_compass.providers.base import PRICE_COLUMNS
from dca_compass.storage import Storage


def _prices(values, start="2020-01-01"):
    idx = pd.bdate_range(start, periods=len(values))
    return pd.DataFrame({c: values for c in PRICE_COLUMNS}, index=idx)


def test_episode_with_buffer_does_not_flap():
    # 100 -> 84（-16%，开始）-> 86（-14%，仍在提醒）-> 84 -> 91（-9%，结束）
    p = _prices([100] * 5 + [84, 86, 84, 86, 91, 95])
    eps = alerts.episodes(p, threshold=0.15, release=0.10)
    assert len(eps) == 1
    assert eps[0]["start"] == p.index[5] and eps[0]["end"] == p.index[9]
    assert round(eps[0]["depth"], 2) == -0.16


def test_without_buffer_would_flap():
    p = _prices([100] * 5 + [84, 86, 84, 86, 91, 95])
    assert len(alerts.episodes(p, threshold=0.15, release=0.15)) == 2


def test_open_episode_and_forward_returns():
    p = _prices([100] * 5 + [80] + [88] * 30)
    eps = alerts.episodes(p, threshold=0.15, release=0.05)
    assert eps[-1]["end"] is None                       # 还在提醒中
    assert round(eps[-1]["fwd"]["1月"], 2) == 0.10       # 80 -> 88
    assert eps[-1]["fwd"]["1年"] is None                # 历史不够


def test_track_record_compares_with_any_day():
    p = _prices(list(range(100, 400)))
    tr = alerts.track_record(p, [])
    assert tr["count"] == 0 and tr["median"] is None and tr["base_win"] == 1.0


def test_apply_and_log(tmp_path):
    store = Storage(tmp_path / "t.db")
    p = _prices([100] * 5 + [80] * 5)
    p.index = pd.Index(p.index.date, name="date")
    store.upsert_prices("X", p)
    m = pd.DataFrame({"date": [pd.Timestamp(p.index[-1])], "dd_52w": [-0.2], "pe_pct": [float("nan")],
                      "ma200_dev": [float("nan")]}, index=pd.Index(["X"], name="symbol"))
    out, eps = alerts.apply(store, m, {"drawdown_from_high": 0.15, "drawdown_release": 0.10})
    assert bool(out.loc["X", "consider_add"]) and out.loc["X", "alert_since"] == pd.Timestamp(p.index[5])
    assert alerts.log(store, out, {}) == 1 and alerts.log(store, out, {}) == 0   # 同一天不重复记
    assert alerts.load_log(store)["drawdown_alert"].tolist() == [1]
