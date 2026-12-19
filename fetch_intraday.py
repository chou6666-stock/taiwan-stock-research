"""今日走勢：成交量前300檔，Yahoo 5分線，盤後抓取存 intraday.json。"""
import json, os, time, urllib.request, concurrent.futures

os.chdir(os.path.dirname(os.path.abspath(__file__)))


def one(code):
    for suffix in (".TW", ".TWO"):
        try:
            url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{code}{suffix}"
                   "?range=1d&interval=5m")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.load(r)
            res = d["chart"]["result"][0]
            ts = res["timestamp"]
            q=res["indicators"]["quote"][0]; closes=q["close"]; vols=q.get("volume") or [0]*len(closes)
            pts = [[t, round(c, 2), int(v or 0)] for t, c, v in zip(ts, closes, vols) if c]
            if len(pts) > 5:
                return code, {"prev": res["meta"].get("chartPreviousClose"), "pts": pts}
        except Exception:  # noqa: BLE001
            continue
    return code, None


def main():
    chips = json.load(open("chips.json"))
    rows = sorted(chips.get("rows", []), key=lambda r: -(r.get('volume_lots') or 0))[:500]
    codes = [r["code"] for r in rows]
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for code, v in ex.map(one, codes):
            if v:
                out[code] = v
    json.dump({"trade_date": chips.get("trade_date"), "data": out},
              open("intraday.json", "w"), ensure_ascii=False)
    print("intraday", len(out))


if __name__ == "__main__":
    main()
