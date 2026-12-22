#!/usr/bin/env python3
"""財報/法說會行事曆：證交所+櫃買 OpenAPI 重大訊息(第12款法人說明會)每日累積。
官方 OpenAPI 只給最近一日公告，故合併既有 earnings.json 的未來場次，過期自動移除。
另加上市櫃財報申報截止日(年報3/31、Q1 5/15、Q2 8/14、Q3 11/14)。"""
import html, json, re, sys, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Taipei")
SOURCES = [
    ("上市", "https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "公司代號", "公司名稱"),
    ("上櫃", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "SecuritiesCompanyCode", "CompanyName"),
]

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
    import gzip
    raw = urllib.request.urlopen(req, timeout=60).read()
    try:
        raw = gzip.decompress(raw)
    except Exception:
        pass
    return json.loads(raw.decode("utf-8"))

def roc_to_iso(s):
    m = re.match(r"(\d{2,3})/(\d{1,2})/(\d{1,2})", s or "")
    if not m:
        return None
    return f"{int(m.group(1))+1911:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

def parse(rows, market, code_key, name_key):
    out = []
    for r in rows:
        subj = (r.get("主旨") or r.get("主旨 ") or "").strip()
        desc = r.get("說明") or ""
        if "法人說明會" not in subj and "召開法人說明會之日期" not in desc:
            continue
        dm = re.search(r"召開法人說明會之日期[：:]\s*([0-9/]+)", desc)
        date = roc_to_iso(dm.group(1)) if dm else None
        if not date:
            continue
        tm = re.search(r"召開法人說明會之時間[：:]\s*(\d{1,2})\s*時\s*(\d{1,2})?\s*分?", desc)
        time = f"{int(tm.group(1)):02d}:{int(tm.group(2) or 0):02d}" if tm else ""
        lm = re.search(r"召開法人說明會之地點[：:]\s*(.+)", desc)
        loc = html.unescape(lm.group(1).strip())[:60] if lm else ""
        om = re.search(r"法人說明會擇要訊息[：:]\s*(.+)", desc)
        topic = html.unescape(om.group(1).strip())[:80] if om else subj[:80]
        out.append({"date": date, "time": time, "code": str(r.get(code_key, "")).strip(),
                    "name": str(r.get(name_key, "")).strip(), "market": market,
                    "type": "法說會", "location": loc, "topic": topic})
    return out

def main():
    today = datetime.now(TZ).date()
    horizon = today + timedelta(days=90)
    events, errors = {}, []
    try:
        old = json.load(open("earnings.json", encoding="utf-8"))
        for e in old.get("events", []):
            if e.get("type") == "法說會":
                events[(e["code"], e["date"], e.get("time", ""))] = e
    except Exception:
        pass
    got = 0
    for market, url, ck, nk in SOURCES:
        try:
            rows = fetch(url)
            evs = parse(rows, market, ck, nk)
            got += len(evs)
            for e in evs:
                events[(e["code"], e["date"], e["time"])] = e
            print(market, "rows", len(rows), "法說會", len(evs))
        except Exception as e:
            errors.append(f"{market}: {e}")
            print("ERR", market, e, file=sys.stderr)
    if got == 0 and not events:
        print("no data, keep old file", file=sys.stderr)
        return 1
    # 財報申報截止(上市櫃)
    deadlines = [(3, 31, "年報申報截止"), (5, 15, "第1季財報申報截止"),
                 (8, 14, "第2季財報申報截止"), (11, 14, "第3季財報申報截止")]
    for y in (today.year, today.year + 1):
        for mo, d, label in deadlines:
            dt = datetime(y, mo, d).date()
            if today <= dt <= horizon:
                events[("", dt.isoformat(), label)] = {
                    "date": dt.isoformat(), "time": "", "code": "", "name": "全體上市櫃",
                    "market": "上市櫃", "type": "財報截止", "location": "", "topic": label + "（遇假日順延以公告為準）"}
    keep = [e for e in events.values()
            if today.isoformat() <= e["date"] <= horizon.isoformat()]
    keep.sort(key=lambda e: (e["date"], e.get("time") or "99", e["code"]))
    data = {"generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "trade_date": today.isoformat(),
            "source": "臺灣證券交易所／證券櫃檯買賣中心 OpenAPI 重大訊息（法人說明會）每日累積",
            "note": "法說會通常提前數日公告，行事曆每日盤後累積、越接近日期越完整；財報截止日遇假日順延以公告為準。",
            "errors": errors, "count": len(keep), "events": keep}
    json.dump(data, open("earnings.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("kept", len(keep), "errors", errors)
    return 0

if __name__ == "__main__":
    sys.exit(main())
