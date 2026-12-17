#!/usr/bin/env python3
"""美股晨間重點資料：Yahoo Finance chart API 抓主要指數/商品收盤。
analysis 欄位由每日早上整理的新聞分析寫入 us.json，本程式保留不覆寫。
"""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

SYMBOLS = [
    ("^DJI", "道瓊工業"),
    ("^GSPC", "標普500"),
    ("^IXIC", "那斯達克"),
    ("^SOX", "費城半導體"),
    ("TSM", "台積電ADR"),
    ("^VIX", "VIX恐慌指數"),
    ("CL=F", "西德州原油"),
    ("GC=F", "黃金"),
    ("TWD=X", "美元/台幣"),
    ("^TNX", "美債10年殖利率"),
]


def fetch_symbol(sym):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.request.quote(sym) + "?range=5y&interval=1d")
    try:
        from curl_cffi import requests as cffi_requests
        j = cffi_requests.get(url, impersonate="chrome", timeout=30).json()
    except ImportError:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            j = json.load(r)
    result = j["chart"]["result"][0]
    pairs = [(t, c) for t, c in zip(result["timestamp"],
             result["indicators"]["quote"][0]["close"]) if c]
    ts, close = pairs[-1]
    prev = pairs[-2][1] if len(pairs) > 1 else close
    from zoneinfo import ZoneInfo
    date = datetime.fromtimestamp(ts, ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    q = result["indicators"]["quote"][0]
    history = [[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"),
                round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v or 0)]
               for t, o, h, l, c, v in zip(result["timestamp"], q["open"], q["high"],
                                           q["low"], q["close"], q["volume"])
               if c and o and h and l]
    return {"symbol": sym, "date": date, "close": round(close, 2),
            "change": round(close - prev, 2),
            "change_pct": round((close - prev) / prev * 100, 2) if prev else None,
            "_history": history}


def main():
    tz = timezone(timedelta(hours=8))
    items, errors = [], []
    from concurrent.futures import ThreadPoolExecutor

    def one(pair):
        sym, name = pair
        item = fetch_symbol(sym)
        item["name"] = name
        return item

    with ThreadPoolExecutor(max_workers=5) as ex:
        for pair, fut in zip(SYMBOLS, [ex.submit(one, p) for p in SYMBOLS]):
            try:
                items.append(fut.result(timeout=60))
            except Exception as e:  # noqa: BLE001
                errors.append(f"{pair[0]}: {e}")
    order = {sym: i for i, (sym, _) in enumerate(SYMBOLS)}
    items.sort(key=lambda i: order[i["symbol"]])
    if not items:
        raise SystemExit("no US data fetched")
    old = {}
    if os.path.exists("us.json"):
        try:
            old = json.load(open("us.json", encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = {}
    data = {
        "trade_date": max(i["date"] for i in items),
        "generated_at": datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S UTC+08:00"),
        "items": items,
        "errors": errors,
        "analysis": old.get("analysis"),
        "source": "Yahoo Finance（指數/商品收盤）",
    }
    histories = {i["symbol"]: i.pop("_history", []) for i in items}
    with open("us_history.json", "w", encoding="utf-8") as f:
        json.dump({"generated_at": data["generated_at"], "history": histories}, f)
    with open("us.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"us trade_date={data['trade_date']} items={len(items)} errors={len(errors)}")


if __name__ == "__main__":
    main()
