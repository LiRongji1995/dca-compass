import stat
from datetime import date
from types import SimpleNamespace

import pandas as pd

from dca_compass import publish
from dca_compass.config import Symbol
from dca_compass.providers.base import PRICE_COLUMNS
from dca_compass.report import build, collect
from dca_compass.storage import Storage

SETTINGS = {
    "valuation": {"history_years": 5, "min_samples": 20},
    "signals": {"drawdown_from_high": 0.15, "valuation_percentile": 0.2, "below_ma200": True},
    "dca_plan": {"day_of_month": 15, "remind_days_before": 2, "allocations": {"VTI": 500}},
}
TODAY = date(2024, 12, 31)


def _store(tmp_path) -> Storage:
    store = Storage(tmp_path / "t.db")
    days = pd.bdate_range("2023-06-01", "2024-12-31")
    rising = pd.Series(range(len(days)), index=days, dtype=float) + 100
    falling = rising.max() + 100 - rising  # 一路下跌，触发回撤提示
    for sym, close in {"VTI": rising, "QQQ": falling}.items():
        df = pd.DataFrame({c: close.values for c in PRICE_COLUMNS}, index=pd.Index(list(days.date), dtype=object, name="date"))
        store.upsert_prices(sym, df)
    store.save_valuation("VTI", date(2024, 12, 31), 25.0, 22.0)
    return store


WATCH = [Symbol("VTI", "index", name="全市场"), Symbol("QQQ", "sector", sector="Technology"), Symbol("SPY", "index")]
EVENTS = {"categories": {"crisis": "金融危机与市场冲击", "fed": "美联储（货币政策）"},
          "events": [{"date": date(2024, 3, 1), "cat": "crisis", "title": "测试 </script> 事件", "detail": "说明"},
                     {"date": date(2024, 3, 2), "cat": "unknown", "title": "未知分类", "detail": "丢弃"}]}


def test_collect_reports_missing_data_explicitly(tmp_path):
    ctx = collect(_store(tmp_path), WATCH, SETTINGS, TODAY)
    joined = "\n".join(ctx["issues"])
    assert "没有行情：SPY" in joined
    assert "PE（市盈率）记录不足" in joined and "没有 PE（市盈率）：QQQ" in joined
    assert "过期" not in joined


def test_collect_flags_stale_prices(tmp_path):
    ctx = collect(_store(tmp_path), WATCH, SETTINGS, date(2025, 1, 10))
    assert any("已过期" in i for i in ctx["issues"])


def test_build_page_contents(tmp_path):
    ctx = collect(_store(tmp_path), WATCH, SETTINGS, TODAY, EVENTS)
    page = build(ctx)
    assert page.startswith("<!doctype html>") and page.rstrip().endswith("</html>")
    assert "回撤提醒" in page and "科技" in page          # 下跌的 QQQ 触发；行业名有中文
    assert "定投" not in page and "持仓" not in page        # 只追踪走势
    assert "PE（市盈率）" in page and "MA200（200日均线）" in page and "ETF（交易所交易基金）" in page
    assert page.count('<svg class="spark') == 2
    assert 'data-sym="VTI"' in page and 'id="sheet"' in page
    assert "/Users/" not in page
    assert "测试 <\\/script> 事件" in page and "未知分类" not in page


def test_write_history_files(tmp_path):
    import json
    from dca_compass.report import write
    ctx = collect(_store(tmp_path), WATCH, SETTINGS, TODAY)
    write(ctx, tmp_path / "pages")
    h = json.loads((tmp_path / "pages" / "h" / "VTI.json").read_text())
    assert len(h["t"]) == len(h["c"]) == len(h["m"]) == len(h["a"]) == len(h["ma"]) > 300
    assert h["m"][0] is None and h["m"][-1] is not None    # MA200 前 199 天没有值


def test_build_without_data(tmp_path):
    page = build(collect(Storage(tmp_path / "e.db"), WATCH, SETTINGS, TODAY))
    assert "还没有行情数据" in page


def test_export_scrubs_paths_and_adds_gate(tmp_path):
    src = tmp_path / "pages"
    src.mkdir()
    (src / "index.html").write_text('<a href="file:///Users/someone/x.html">x</a> /Users/someone/data')
    out = tmp_path / "publish" / "site"
    text = publish.scrub((src / "index.html").read_text(), roots=["/Users/someone"])
    assert "/Users/" not in text
    (src / "index.html").write_text(text)
    info = publish.export(src, out)
    assert info["files"] == 1 and not info["leaks"]
    assert (out / "_headers").exists() and (out / "robots.txt").exists()
    assert (tmp_path / "publish" / "functions" / "_middleware.js").read_text().count("SITE_PASSWORD") >= 1


def test_password_file_is_private(tmp_path):
    path = publish.new_password(tmp_path / "p" / "password.txt")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert len(path.read_text().strip()) >= 16


def test_deploy_retries_once():
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=1 if len(calls) == 1 else 0, stdout="", stderr="")

    assert publish.deploy("p", runner=runner, log=lambda _: None, pause=lambda _: None) == 0
    assert len(calls) == 2 and "deploy" in calls[0]


def test_ensure_project_creates_only_when_missing():
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="│ dca-compass-old │ x │" if "list" in cmd else "", stderr="")

    assert publish.ensure_project("dca-compass", runner=runner, log=lambda _: None) == 0
    assert any("create" in c for c in calls)  # dca-compass-old 不算同名
    calls.clear()

    def runner2(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="│ dca-compass │ dca-compass.pages.dev │", stderr="")

    assert publish.ensure_project("dca-compass", runner=runner2, log=lambda _: None) == 0
    assert not any("create" in c for c in calls)


def _rotate_env(tmp_path, monkeypatch, age_days):
    import os, time
    monkeypatch.setattr(publish, "root", lambda: tmp_path / "publish")
    monkeypatch.setattr("dca_compass.report.pages_dir", lambda: tmp_path / "pages")
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "index.html").write_text("<html></html>")
    path = publish.new_password(publish.password_file(), "old-password-123456")
    t = time.time() - age_days * 86400
    os.utime(path, (t, t))
    calls, sent = [], []
    runner = lambda cmd, **kw: calls.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr="")
    return calls, sent, runner


def test_rotate_waits_three_days(tmp_path, monkeypatch):
    calls, sent, runner = _rotate_env(tmp_path, monkeypatch, 1)
    assert publish.rotate("p", runner, send=lambda *a: sent.append(a), check=lambda: None, log=lambda _: None) == 0
    assert calls == [] and sent == []


def test_rotate_sets_deploys_and_mails(tmp_path, monkeypatch):
    calls, sent, runner = _rotate_env(tmp_path, monkeypatch, 3)
    assert publish.rotate("p", runner, send=lambda *a: sent.append(a), check=lambda: None, log=lambda _: None) == 0
    new = publish.password_file().read_text().strip()
    assert new != "old-password-123456"
    assert ["secret", "put"] == calls[0][4:6] and "deploy" in calls[1]
    assert len(sent) == 1 and new in sent[0][1]


def test_rotate_keeps_old_password_when_gmail_fails(tmp_path, monkeypatch):
    calls, sent, runner = _rotate_env(tmp_path, monkeypatch, 5)

    def check():
        raise OSError("blocked")

    assert publish.rotate("p", runner, send=lambda *a: sent.append(a), check=check, log=lambda _: None) == 1
    assert calls == [] and sent == []
    assert publish.password_file().read_text().strip() == "old-password-123456"
