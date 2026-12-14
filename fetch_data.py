#!/usr/bin/env python3
"""台股盤後自動抓資料：證交所 / 櫃買中心官方公開 API -> data.json

只用 Python 標準函式庫。盤後由 GitHub Actions 執行（見 .github/workflows/update-data.yml），
也可本機手動執行：python3 fetch_data.py

資料來源（官方公開）：
- 證交所 OpenAPI FMTQIK        集中市場每日成交資訊（指數、成交量值）
- 證交所 OpenAPI MI_INDEX      每日收盤行情-大盤/類股指數
- 證交所 OpenAPI STOCK_DAY_ALL 上市個股日成交資訊（漲跌家數、權值股）
- 證交所 OpenAPI MI_MARGN      集中市場融資融券餘額
- 證交所網站 JSON BFI82U       三大法人買賣金額統計表（上市）
- 證交所網站 JSON T86          三大法人買賣超日報（上市個股；法人籌碼排行、歷史回補）
- 證交所網站 JSON MI_INDEX     每日收盤行情（歷史成交量回補，供多日買超%）
- 櫃買中心 OpenAPI tpex_index            櫃買指數歷史資料
- 櫃買中心 OpenAPI tpex_3insti_summary   上櫃三大法人買賣金額彙總表
- 櫃買中心 OpenAPI tpex_mainboard_quotes 上櫃個股行情（漲跌家數）

分點籌碼：證交所買賣日報表查詢系統（bsr.twse.com.tw/bshtm）為逐檔查詢且有圖形
驗證碼，不適合也不應自動大量抓取（不繞過驗證碼）。替代方案：以三大法人個股
買賣超（T86）+ 融資融券變化作為自動籌碼訊號逐日累積；具名分點明細維持半自動
（人工/AI 定期查證後寫入靜態分析區）。
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "data.json")
HISTORY = os.path.join(BASE, "history.json")
CHIPS = os.path.join(BASE, "chips.json")
CHIPS_HISTORY = os.path.join(BASE, "chips_history.json")
TPE = timezone(timedelta(hours=8))
HEADERS = {"User-Agent": "Mozilla/5.0 (taiwan-stock-research; daily after-market fetch)",
           "Accept": "application/json"}

WEIGHT_CODES = ["2330", "2317", "2454", "2308", "2382", "2881", "2882",
                "2891", "2412", "2303", "3711", "3231"]


def fetch_json(url, retries=2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries:
                time.sleep(3 * (i + 1))
    raise last


def num(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("+", "").strip()
    if s in ("", "-", "--", "X"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def roc_to_iso(d):
    """1151211 -> 2026-12-11 ; 20261211 -> 2026-12-11"""
    s = str(d).strip()
    if len(s) == 7:
        return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:7]}"
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def main():
    errors = []
    data = {"sources": [], "errors": errors}

    def run(name, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
            print(f"[warn] {name} failed: {e}", file=sys.stderr)

    # --- 集中市場每日成交（基準日以此為準）---
    fmtqik = []

    def f_fmtqik():
        nonlocal fmtqik
        fmtqik = fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK")
        fmtqik.sort(key=lambda r: r["Date"])
        last = fmtqik[-1]
        data["trade_date"] = roc_to_iso(last["Date"])
        data["taiex"] = {
            "close": num(last["TAIEX"]),
            "change": num(last["Change"]),
            "trade_value": num(last["TradeValue"]),
            "trade_volume": num(last["TradeVolume"]),
            "transactions": num(last["Transaction"]),
        }
        prev_close = data["taiex"]["close"] - data["taiex"]["change"]
        data["taiex"]["change_pct"] = round(data["taiex"]["change"] / prev_close * 100, 2)
        data["taiex_history"] = [
            {"date": roc_to_iso(r["Date"]), "close": num(r["TAIEX"]),
             "change": num(r["Change"]), "trade_value": num(r["TradeValue"])}
            for r in fmtqik[-20:]
        ]
        data["sources"].append("臺灣證券交易所 OpenAPI：集中市場每日市場成交資訊 (FMTQIK)")
    run("FMTQIK", f_fmtqik)

    # OpenAPI 盤後常落後一天；官網 MI_INDEX 當日資料較快，較新時以官網為準
    web = {}

    def f_web_mi():
        from datetime import datetime, timedelta, timezone
        base = datetime.now(timezone(timedelta(hours=8)))
        tables, today = [], None
        for back in range(4):
            cand = (base - timedelta(days=back)).strftime("%Y%m%d")
            j = fetch_json("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
                           f"?date={cand}&type=ALLBUT0999&response=json")
            roc = f"{int(cand[:4])-1911}年{int(cand[4:6])}月{int(cand[6:])}日"
            t = j.get("tables") or []
            if t and roc in str(t[0].get("title", "")):
                tables, today = t, cand
                break
        if not today:
            return
        iso = f"{today[:4]}-{today[4:6]}-{today[6:]}"
        if iso <= data.get("trade_date", ""):
            return
        web["tables"] = tables
        data["trade_date"] = iso
        for r in tables[0]["data"]:
            if r[0] == "發行量加權股價指數":
                sign = -1 if "green" in str(r[2]) else 1
                close, change = num(r[1]), sign * abs(num(r[3]) or 0)
                total = {}
                for t in tables:
                    if "大盤統計資訊" in str(t.get("title", "")):
                        for row in t["data"]:
                            if "總計" in str(row[0]):
                                total = {"trade_value": num(row[1]),
                                         "trade_volume": num(row[2]),
                                         "transactions": num(row[3])}
                data["taiex"] = {"close": close, "change": change,
                                 "change_pct": sign * abs(num(r[4]) or 0), **total}
                hist = [h for h in data.get("taiex_history", []) if h["date"] != iso]
                hist.append({"date": iso, "close": close, "change": change,
                             "trade_value": total.get("trade_value")})
                data["taiex_history"] = hist[-20:]
        data["sources"].append("臺灣證券交易所官網：每日收盤行情 (MI_INDEX，當日資料)")
    run("WEB_MI_INDEX", f_web_mi)

    trade_yyyymmdd = data.get("trade_date", "").replace("-", "")
    stock_info = {}   # code -> {close, change_pct, volume_shares}
    margin_info = {}  # code -> {margin_change_lots, short_change_lots, margin_balance_lots}
    t86_rows = []     # 上市一般股票法人買賣超（股數）

    # --- 大盤/類股指數 ---
    def f_mi_index():
        if web.get("tables"):
            sectors = []
            for r in web["tables"][0]["data"]:
                if r[0].endswith("類指數") and "報酬" not in r[0]:
                    sign = -1 if "green" in str(r[2]) else 1
                    sectors.append({"name": r[0].replace("類指數", ""),
                                    "close": num(r[1]),
                                    "change_pct": sign * abs(num(r[4]) or 0)})
            sectors.sort(key=lambda x: x["change_pct"], reverse=True)
            data["sectors"] = sectors
            return
        rows = fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX")
        sectors = []
        for r in rows:
            name = r.get("指數", "")
            if name.endswith("類指數") and "報酬" not in name:
                pct = num(r.get("漲跌百分比"))
                if pct is not None:
                    sectors.append({"name": name.replace("類指數", ""),
                                    "close": num(r.get("收盤指數")), "change_pct": pct})
        sectors.sort(key=lambda x: x["change_pct"], reverse=True)
        data["sectors"] = sectors
        data["sources"].append("臺灣證券交易所 OpenAPI：每日收盤行情-大盤統計資訊 (MI_INDEX)")
    run("MI_INDEX", f_mi_index)

    # --- 上市個股：漲跌家數 + 權值股 ---
    def f_stock_day():
        if web.get("tables"):
            rows = []
            for t in web["tables"]:
                if "每日收盤行情" in str(t.get("title", "")):
                    for r in t["data"]:
                        sign = -1 if "green" in str(r[9]) else 1
                        rows.append({"Code": r[0].strip(), "Name": r[1].strip(),
                                     "TradeVolume": r[2], "TradeValue": r[4],
                                     "ClosingPrice": r[8],
                                     "Change": sign * abs(num(r[10]) or 0)})
            if not rows:
                raise RuntimeError("web MI_INDEX no stock rows")
        else:
            rows = fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
        up = down = flat = limit_up = limit_down = 0
        weights = {}
        for r in rows:
            chg, close = num(r.get("Change")), num(r.get("ClosingPrice"))
            if chg is None or close is None:
                continue
            code = r.get("Code", "")
            # 一般股票（4 碼數字）計入漲跌家數，ETF/權證不計
            if len(code) == 4 and code.isdigit():
                if chg > 0:
                    up += 1
                elif chg < 0:
                    down += 1
                else:
                    flat += 1
                prev = close - chg
                if prev > 0:
                    pct = chg / prev * 100
                    if pct >= 9.5:
                        limit_up += 1
                    elif pct <= -9.5:
                        limit_down += 1
            if len(code) == 4 and code.isdigit() and not code.startswith("00"):
                prev0 = close - chg
                stock_info[code] = {
                    "close": close,
                    "change_pct": round(chg / prev0 * 100, 2) if prev0 else None,
                    "volume_shares": num(r.get("TradeVolume")) or 0,
                }
            if code in WEIGHT_CODES:
                prev = close - chg
                weights[code] = {
                    "code": code, "name": r.get("Name", ""), "close": close,
                    "change": chg,
                    "change_pct": round(chg / prev * 100, 2) if prev else None,
                    "trade_value": num(r.get("TradeValue")),
                }
        data["breadth_twse"] = {"up": up, "down": down, "flat": flat,
                                "limit_up_approx": limit_up, "limit_down_approx": limit_down}
        data["weight_stocks"] = [weights[c] for c in WEIGHT_CODES if c in weights]
        data["sources"].append("臺灣證券交易所 OpenAPI：上市個股日成交資訊 (STOCK_DAY_ALL)")
    run("STOCK_DAY_ALL", f_stock_day)

    # --- 三大法人金額（上市）---
    def f_bfi82u():
        url = ("https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json"
               f"&dayDate={trade_yyyymmdd}&type=day")
        j = fetch_json(url)
        if j.get("stat") != "OK":
            raise RuntimeError(f"BFI82U stat={j.get('stat')}")
        data["institutions_twse"] = [
            {"name": r[0], "buy": num(r[1]), "sell": num(r[2]), "net": num(r[3])}
            for r in j.get("data", [])
        ]
        data["sources"].append("臺灣證券交易所：三大法人買賣金額統計表 (BFI82U)")
    if trade_yyyymmdd:
        run("BFI82U", f_bfi82u)

    # --- 三大法人個股買賣超（上市，籌碼訊號）---
    def f_t86():
        url = ("https://www.twse.com.tw/rwd/zh/fund/T86?response=json"
               f"&date={trade_yyyymmdd}&selectType=ALLBUT0999")
        j = fetch_json(url)
        if j.get("stat") != "OK":
            raise RuntimeError(f"T86 stat={j.get('stat')}")
        fields = j.get("fields", [])
        idx = {f: i for i, f in enumerate(fields)}

        def col(row, key):
            return num(row[idx[key]]) if key in idx else None

        rows = []
        for r in j.get("data", []):
            rows.append({
                "code": r[0].strip(), "name": r[1].strip(),
                "foreign_net_lots": (col(r, "外陸資買賣超股數(不含外資自營商)") or 0) / 1000,
                "trust_net_lots": (col(r, "投信買賣超股數") or 0) / 1000,
                "dealer_net_lots": (col(r, "自營商買賣超股數") or 0) / 1000,
                "total_net_lots": (col(r, "三大法人買賣超股數") or 0) / 1000,
            })
        t86_rows.extend(
            r for r in rows
            if len(r["code"]) == 4 and r["code"].isdigit()
            and not r["code"].startswith("00"))
        # 只看一般股票，避免 ETF 避險流量洗版
        stocks = [r for r in rows if len(r["code"]) == 4 and r["code"].isdigit()
                  and not r["code"].startswith("00")]  # 排除 00 開頭 ETF
        by_total = sorted(stocks, key=lambda x: x["total_net_lots"], reverse=True)
        data["institutional_top_buy"] = by_total[:10]
        data["institutional_top_sell"] = by_total[-10:][::-1]
        data["sources"].append("臺灣證券交易所：三大法人買賣超日報 (T86)")
    if trade_yyyymmdd:
        run("T86", f_t86)

    # --- 融資融券（上市彙總）---
    def f_margn():
        rows = fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/MI_MARGN")
        m_today = m_prev = s_today = s_prev = 0.0
        for r in rows:
            code = str(r.get("股票代號", "")).strip()
            if len(code) == 4 and code.isdigit() and not code.startswith("00"):
                margin_info[code] = {
                    "margin_balance_lots": num(r.get("融資今日餘額")),
                    "margin_change_lots": (num(r.get("融資今日餘額")) or 0)
                                          - (num(r.get("融資前日餘額")) or 0),
                    "short_change_lots": (num(r.get("融券今日餘額")) or 0)
                                         - (num(r.get("融券前日餘額")) or 0),
                }
            m_today += num(r.get("融資今日餘額")) or 0
            m_prev += num(r.get("融資前日餘額")) or 0
            s_today += num(r.get("融券今日餘額")) or 0
            s_prev += num(r.get("融券前日餘額")) or 0
        data["margin_twse"] = {
            "margin_balance_lots": m_today, "margin_change_lots": m_today - m_prev,
            "short_balance_lots": s_today, "short_change_lots": s_today - s_prev,
        }
        data["sources"].append("臺灣證券交易所 OpenAPI：集中市場融資融券餘額 (MI_MARGN)")
    run("MI_MARGN", f_margn)

    # --- 櫃買指數 + 上櫃法人 + 上櫃漲跌家數 ---
    def f_tpex_index():
        rows = fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_index")
        rows.sort(key=lambda r: r["Date"])
        last = rows[-1]
        close, chg = num(last["Close"]), num(last["Change"])
        data["tpex"] = {"date": roc_to_iso(last["Date"]), "close": close, "change": chg,
                        "change_pct": round(chg / (close - chg) * 100, 2) if close and chg is not None else None,
                        "open": num(last.get("Open")), "high": num(last.get("High")),
                        "low": num(last.get("Low"))}
        data["sources"].append("證券櫃檯買賣中心 OpenAPI：櫃買指數歷史資料 (tpex_index)")
    run("tpex_index", f_tpex_index)

    def f_tpex_inst():
        rows = fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_3insti_summary")
        data["institutions_tpex"] = [
            {"name": r.get("Investor", "").strip(), "buy": num(r.get("PurchaseAmount")),
             "sell": num(r.get("SaleAmount")), "net": num(r.get("Net"))}
            for r in rows
        ]
        data["sources"].append("證券櫃檯買賣中心 OpenAPI：上櫃股票三大法人買賣金額彙總表")
    run("tpex_3insti_summary", f_tpex_inst)

    def f_tpex_quotes():
        rows = fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes")
        up = down = flat = 0
        for r in rows:
            code = r.get("SecuritiesCompanyCode", "")
            chg = num(r.get("Change"))
            if chg is None or not (len(code) == 4 and code.isdigit()):
                continue
            if chg > 0:
                up += 1
            elif chg < 0:
                down += 1
            else:
                flat += 1
        data["breadth_tpex"] = {"up": up, "down": down, "flat": flat}
        data["sources"].append("證券櫃檯買賣中心 OpenAPI：上櫃股票行情")
    run("tpex_mainboard_quotes", f_tpex_quotes)


    # --- 法人籌碼排行（上市；買超% / 連買天數 / 多日累計）---
    def fetch_t86_day(yyyymmdd):
        """回傳 {code: [外資, 投信, 自營, 合計] 淨買超張數}，休市回 None。"""
        url = ("https://www.twse.com.tw/rwd/zh/fund/T86?response=json"
               f"&date={yyyymmdd}&selectType=ALLBUT0999")
        j = fetch_json(url)
        if j.get("stat") != "OK" or not j.get("data"):
            return None
        idx = {f: i for i, f in enumerate(j.get("fields", []))}

        def c(row, key):
            return (num(row[idx[key]]) or 0) / 1000 if key in idx else 0
        out = {}
        for r in j["data"]:
            code = r[0].strip()
            if len(code) == 4 and code.isdigit() and not code.startswith("00"):
                out[code] = [round(c(r, "外陸資買賣超股數(不含外資自營商)"), 3),
                             round(c(r, "投信買賣超股數"), 3),
                             round(c(r, "自營商買賣超股數"), 3),
                             round(c(r, "三大法人買賣超股數"), 3)]
        return out

    def fetch_volume_day(yyyymmdd):
        """MI_INDEX 每日收盤行情 -> {code: 成交量(張)}，休市回 None。"""
        url = ("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json"
               f"&date={yyyymmdd}&type=ALLBUT0999")
        j = fetch_json(url)
        if j.get("stat") != "OK":
            return None
        for t in j.get("tables", []):
            fields = t.get("fields") or []
            if "證券代號" in fields and "成交股數" in fields:
                ci, vi = fields.index("證券代號"), fields.index("成交股數")
                out = {}
                for r in t.get("data", []):
                    code = str(r[ci]).strip()
                    if len(code) == 4 and code.isdigit() and not code.startswith("00"):
                        out[code] = round((num(r[vi]) or 0) / 1000, 3)
                return out or None
        return None

    def f_chips():
        if not t86_rows or not stock_info:
            raise RuntimeError("T86 或個股行情缺失，略過法人籌碼排行")
        # 讀既有逐日快照（供連買天數/多日累計），同日覆寫
        snaps = []
        if os.path.exists(CHIPS_HISTORY):
            try:
                with open(CHIPS_HISTORY, encoding="utf-8") as f:
                    snaps = json.load(f)
            except Exception:  # noqa: BLE001
                snaps = []
        snaps = [x for x in snaps if x.get("date") != data["trade_date"]]
        # 歷史不足時回補近 20 個交易日（T86 + MI_INDEX，逐日、節流）
        if len(snaps) < 10:
            base = datetime.strptime(data["trade_date"], "%Y-%m-%d")
            have = {x["date"] for x in snaps}
            attempts = 0
            for back in range(1, 45):
                if len(snaps) >= 20 or attempts >= 30:
                    break
                day = base - timedelta(days=back)
                if day.weekday() >= 5:
                    continue
                iso = day.strftime("%Y-%m-%d")
                if iso in have:
                    continue
                attempts += 1
                ymd = day.strftime("%Y%m%d")
                try:
                    nets = fetch_t86_day(ymd)
                    time.sleep(1)
                    vols = fetch_volume_day(ymd) if nets else None
                    time.sleep(1)
                except Exception as e:  # noqa: BLE001
                    print(f"[warn] chips backfill {iso}: {e}", file=sys.stderr)
                    continue
                if nets:
                    snaps.append({"date": iso, "nets": nets, "vols": vols or {}})
            if snaps:
                data["sources"].append(
                    "臺灣證券交易所：三大法人買賣超日報 (T86) 與每日收盤行情 (MI_INDEX) 歷史回補")
        # 今日快照
        today_nets = {r["code"]: [round(r["foreign_net_lots"], 3),
                                  round(r["trust_net_lots"], 3),
                                  round(r["dealer_net_lots"], 3),
                                  round(r["total_net_lots"], 3)] for r in t86_rows}
        today_vols = {c: round(v["volume_shares"] / 1000, 3)
                      for c, v in stock_info.items()}
        snaps.append({"date": data["trade_date"], "nets": today_nets, "vols": today_vols})
        snaps.sort(key=lambda x: x["date"])
        snaps = snaps[-60:]
        with open(CHIPS_HISTORY, "w", encoding="utf-8") as f:
            json.dump(snaps, f, ensure_ascii=False, separators=(",", ":"))

        cats = ["foreign", "trust", "dealer", "total"]
        rev = list(reversed(snaps))  # 最新在前

        def streak(code, i):
            """連買天數（正）/連賣天數（負），自最新一日往回數同號天數。"""
            sign = 0
            n = 0
            for snap in rev:
                v = (snap["nets"].get(code) or [0, 0, 0, 0])[i]
                if v == 0:
                    break
                s = 1 if v > 0 else -1
                if sign == 0:
                    sign = s
                elif s != sign:
                    break
                n += 1
            return sign * n

        def period(code, i, days):
            use = rev[:days]
            if len(use) < days:
                return None, None
            net = sum((x["nets"].get(code) or [0, 0, 0, 0])[i] for x in use)
            vol = sum((x.get("vols") or {}).get(code, 0) for x in use)
            pct = round(net / vol * 100, 2) if vol > 0 else None
            return round(net, 1), pct

        rows = []
        for r in t86_rows:
            code = r["code"]
            info = stock_info.get(code)
            if not info or not info["volume_shares"]:
                continue
            vol_lots = info["volume_shares"] / 1000
            row = {
                "code": code, "name": r["name"],
                "close": info["close"], "change_pct": info["change_pct"],
                "volume_lots": round(vol_lots, 1),
                "margin_change_lots": (margin_info.get(code) or {}).get("margin_change_lots"),
                "short_change_lots": (margin_info.get(code) or {}).get("short_change_lots"),
                "net": {}, "pct": {}, "streak": {},
                "net5": {}, "pct5": {}, "net20": {}, "pct20": {},
            }
            for i, cat in enumerate(cats):
                net = today_nets[code][i]
                row["net"][cat] = round(net, 1)
                row["pct"][cat] = round(net / vol_lots * 100, 2)
                row["streak"][cat] = streak(code, i)
                row["net5"][cat], row["pct5"][cat] = period(code, i, 5)
                row["net20"][cat], row["pct20"][cat] = period(code, i, 20)
            rows.append(row)
        chips = {
            "trade_date": data["trade_date"],
            "generated_at": datetime.now(TPE).strftime("%Y-%m-%d %H:%M:%S %Z"),
            "history_days": len(snaps),
            "definition": ("買超% = 法人淨買超股數 / 成交股數 × 100；外資不含外資自營商；"
                           "連買天數為自基準日往回連續淨買超天數（負值為連賣）；"
                           "5日/20日為期間淨買超合計與占期間成交量比。"),
            "note": ("上市一般股票（不含 ETF 與上櫃）；這是三大法人籌碼排行，"
                     "不是具名券商分點資料。"),
            "source": "臺灣證券交易所 T86 三大法人買賣超日報、上市個股日成交資訊、融資融券餘額",
            "rows": rows,
        }
        with open(CHIPS, "w", encoding="utf-8") as f:
            json.dump(chips, f, ensure_ascii=False, separators=(",", ":"))
        print(f"chips rows={len(rows)} history_days={len(snaps)}")
    run("CHIPS_RANK", f_chips)

    data["branch_chips"] = {
        "status": "semi_auto",
        "note": ("證交所買賣日報表查詢系統 (bsr.twse.com.tw/bshtm) 為逐檔查詢且需圖形驗證碼，"
                 "不適合自動大量抓取。本站以三大法人個股買賣超與融資融券變化作為自動籌碼訊號"
                 "逐日累積；具名分點明細由人工/AI 定期查證後更新於靜態分析區。"),
    }
    data["generated_at"] = datetime.now(TPE).strftime("%Y-%m-%d %H:%M:%S %Z")
    data["disclaimer"] = "資料來源為證交所與櫃買中心官方公開資料，僅供研究參考，非投資建議。"

    if "trade_date" not in data:
        print("[error] 無法取得基準日，保留舊 data.json 不覆寫", file=sys.stderr)
        return 1

    # 逐日累積歷史（供連買天數/回測），同日覆寫
    history = []
    if os.path.exists(HISTORY):
        try:
            with open(HISTORY, encoding="utf-8") as f:
                history = json.load(f)
        except Exception:  # noqa: BLE001
            history = []
    snapshot = {k: data.get(k) for k in
                ("trade_date", "taiex", "tpex", "institutions_twse",
                 "institutional_top_buy", "institutional_top_sell", "margin_twse")}
    history = [h for h in history if h.get("trade_date") != data["trade_date"]]
    history.append(snapshot)
    history.sort(key=lambda h: h["trade_date"])
    with open(HISTORY, "w", encoding="utf-8") as f:
        json.dump(history[-250:], f, ensure_ascii=False, indent=1)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    t = data.get("taiex", {})
    print(f"trade_date={data['trade_date']} TAIEX={t.get('close')} "
          f"change={t.get('change')} ({t.get('change_pct')}%) "
          f"errors={len(errors)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
