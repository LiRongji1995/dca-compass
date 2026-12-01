"""更新本地行情和估值。用法：uv run dca-update [--symbols SPY QQQ] [--full]"""

import argparse
import sys
import time
from datetime import date, timedelta

from .config import db_path, load_settings, load_watchlist
from .providers import PriceProvider, get_provider
from .quality import DataQualityError, check_history, guard_replace, spikes
from .storage import Storage

# 增量更新时往回多取几天，覆盖上次可能未收盘的数据
OVERLAP_DAYS = 7


def with_retry(fn, retries: int, wait: float = 2.0, sleep=time.sleep):
    for attempt in range(1, retries + 1):
        try:
            return fn()
        except Exception:
            if attempt == retries:
                raise
            sleep(wait * attempt)


def _checked(df, symbol: str) -> str:
    """硬性错误抛 DataQualityError（不写入）；可疑跳变返回一段警告文字。"""
    problems = check_history(df)
    if problems:
        raise DataQualityError(f"{symbol} 数据有问题，未写入：{'；'.join(problems)}")
    warn = spikes(df)
    return f"（可疑跳变：{'，'.join(warn)}）" if warn else ""


def update_prices(store: Storage, provider: PriceProvider, symbol: str,
                  start_date: date, full: bool = False, force: bool = False) -> str:
    last = None if full else store.last_date(symbol)
    if last is not None:
        df = provider.get_history(symbol, last - timedelta(days=OVERLAP_DAYS))
        new = df[df.index > last]
        if not new["has_action"].any():
            if df.empty:
                return "新增 0 天"
            warn = _checked(df, symbol)
            store.upsert_prices(symbol, df)
            return f"新增 {len(new)} 天{warn}"
        # 有分红/拆股时复权价会整体变化，重新全量拉取

    df = provider.get_history(symbol, start_date)
    warn = _checked(df, symbol)
    # 全量替换前确认新数据不比现有的短，否则保留原数据（--force 可跳过）
    reasons = [] if force else guard_replace(store.price_span(symbol), df)
    if reasons:
        raise DataQualityError(f"{symbol} 新数据比现有历史短，已保留原数据：{'；'.join(reasons)}"
                               f"（确认无误可用 dca-update --symbols {symbol} --full --force）")
    n = store.upsert_prices(symbol, df, replace_all=True)
    return f"全量 {n} 天" + ("（检测到分红/拆股）" if last else "") + warn


def update_valuation(store: Storage, provider: PriceProvider, symbol: str) -> None:
    day = store.last_date(symbol)
    if day is None:
        return
    v = provider.get_valuation(symbol)
    if v["pe"] is not None or v["forward_pe"] is not None:
        store.save_valuation(symbol, day, v["pe"], v["forward_pe"])


def run(symbols: list[str], store: Storage, provider: PriceProvider,
        start_date: date, retries: int, full: bool = False, sleep=time.sleep, force: bool = False) -> list[str]:
    """逐个更新，返回失败的代码列表。"""
    failed = []
    for sym in symbols:
        try:
            # 数据被拒绝（多半是数据源偶发返回半截）也重试：下一次常常就正常了
            msg = with_retry(lambda: update_prices(store, provider, sym, start_date, full, force), retries, sleep=sleep)
        except Exception as e:
            print(f"✗ {sym:6} 失败: {e}")
            failed.append(sym)
            continue
        try:
            with_retry(lambda: update_valuation(store, provider, sym), retries, sleep=sleep)
        except Exception as e:
            msg += f"，估值获取失败: {e}"
        print(f"✓ {sym:6} {msg}")
    return failed


def all_symbols() -> list[str]:
    """观察列表里的代码（去重，保持顺序）。"""
    return list(dict.fromkeys(s.symbol for s in load_watchlist()))


def main() -> None:
    parser = argparse.ArgumentParser(description="更新行情和估值数据")
    parser.add_argument("--symbols", nargs="+", help="只更新这些代码（默认全部）")
    parser.add_argument("--full", action="store_true", help="忽略已有数据，全量重新拉取")
    parser.add_argument("--force", action="store_true",
                        help="全量替换时跳过“新数据不能比现有历史短”的保护（确认数据源确实变了才用）")
    args = parser.parse_args()

    settings = load_settings()["data"]
    symbols = args.symbols or all_symbols()
    failed = run(
        symbols,
        Storage(db_path()),
        get_provider(settings.get("provider", "yfinance")),
        date.fromisoformat(settings["start_date"]),
        settings.get("retries", 3),
        args.full,
        force=args.force,
    )
    print(f"\n完成 {len(symbols) - len(failed)}/{len(symbols)}" + (f"，失败: {' '.join(failed)}" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
