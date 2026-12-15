#!/usr/bin/env python3
"""ETF 專欄自動抓資料 -> etf.json / etf_00981a.json / etf_compare.json /
constituents.json（0050、0056 成分股）

只用 Python 標準函式庫。盤後由 GitHub Actions 執行，也可本機手動執行：
    python3 fetch_etf.py
環境變數 ETF_BACKFILL_LIMIT：單次最多回補幾個歷史月份（預設 80，
歷史月份快取在 etf_compare_cache.json，已結束月份不重抓）。

資料來源（公開）：
- 證交所 OpenAPI STOCK_DAY_ALL          上市 ETF 每日行情
- 櫃買中心 OpenAPI tpex_mainboard_quotes 上櫃 ETF（債券 ETF 多在此）每日行情
- 證交所基本市況 all_etf.txt            已發行單位數/預估淨值/折溢價（估計規模=單位數x前日淨值）
- 集保 OpenData getOD.ashx?id=1-5       每週集保戶數（受益人替代指標）
- 00981A 持股：統一投信官網每日揭露投資組合（ezmoney DataAsset），
  官網有 bot 防護、非瀏覽器請求被擋；主來源改用公開鏡像 repo
  jason8745/00981A-tracker（MIT，每日抓官方資料存 dated JSON），
  並以 all_etf.txt 交叉驗證日期/淨值，自己的快照逐日累積在
  etf_00981a_history.json，不依賴鏡像保存歷史。
- 0050 歷史：證交所 STOCK_DAY 逐月日資料（2010-01 起）+
  STOCK_DAY_AVG 逐月日收盤（2003-06~2009-12）。原始價未還原；
  2025-06-18 分割 1 拆 4，產出時把分割前價格除以 4 對齊現行單位，
  未含配息還原（圖表與統計皆註明）。
- 00679B 歷史：櫃買 tradingStock 逐月日資料（2017-01 上市起），
  原始價未含配息還原（季配息，除息跳空會低估含息報酬）。
- 0050/0056 成分股：元大投信官網每日持股比重頁
  （yuantaetfs.com/product/detail/<代號>/ratio），解析頁面內嵌的
  Nuxt payload 取得全部成分股代號/名稱/權重/股數，換股自動反映；
  抓取或解析失敗時保留舊 constituents.json，不覆寫。
"""
import csv
import io
import json
import math
import os
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
TPE = timezone(timedelta(hours=8))
HEADERS = {"User-Agent": "Mozilla/5.0 (taiwan-stock-research; daily after-market fetch)"}
BACKFILL_LIMIT = int(os.environ.get("ETF_BACKFILL_LIMIT", "80"))
THROTTLE = float(os.environ.get("ETF_THROTTLE", "1.0"))


def load_json(name, default):
    p = os.path.join(BASE, name)
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            pass
    return default


def save_json(name, obj):
    with open(os.path.join(BASE, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def fetch(url, retries=2, timeout=60):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries:
                time.sleep(3 * (i + 1))
    raise last


def fetch_json(url, **kw):
    return json.loads(fetch(url, **kw).decode("utf-8"))


def num(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("+", "").strip().rstrip("*")
    if s in ("", "-", "--", "X", "未結出"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def roc_to_iso(d):
    s = str(d).strip().rstrip("*")
    if "/" in s:
        y, m, dd = s.split("/")
        return f"{int(y) + 1911}-{int(m):02d}-{int(dd):02d}"
    if len(s) == 7:
        return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:7]}"
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def pct_change(close, change):
    if close is None or change is None:
        return None
    prev = close - change
    return round(change / prev * 100, 2) if prev else None


# ---------------------------------------------------------------- ETF 行情
def fetch_quotes(config, errors):
    wanted = {}
    for cat in config["categories"]:
        for code in cat["codes"]:
            wanted[code] = True
    quotes = {}
    trade_date = None
    # 上市：官網 MI_INDEX 當日資料優先（OpenAPI 盤後常落後一天）
    try:
        from datetime import datetime, timedelta, timezone
        base = datetime.now(timezone(timedelta(hours=8)))
        tables, today = [], None
        for back in range(4):
            cand = (base - timedelta(days=back)).strftime("%Y%m%d")
            j = fetch_json("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
                           f"?date={cand}&type=ALLBUT0999&response=json")
            roc_c = f"{int(cand[:4])-1911}年{int(cand[4:6])}月{int(cand[6:])}日"
            t = j.get("tables") or []
            if t and roc_c in str(t[0].get("title", "")):
                tables, today = t, cand
                break
        roc = f"{int(today[:4])-1911}年{int(today[4:6])}月{int(today[6:])}日" if today else ""
        if tables and roc in str(tables[0].get("title", "")):
            for t in tables:
                if "每日收盤行情" in str(t.get("title", "")):
                    for r in t["data"]:
                        code = r[0].strip()
                        if code in wanted:
                            sign = -1 if "green" in str(r[9]) else 1
                            close = num(r[8]); chg = sign * abs(num(r[10]) or 0)
                            quotes[code] = {
                                "code": code, "name": r[1].strip(), "market": "上市",
                                "close": close, "change": chg,
                                "change_pct": pct_change(close, chg),
                                "volume_lots": round((num(r[2]) or 0) / 1000),
                                "trade_value": num(r[4]),
                                "transactions": num(r[3]),
                            }
                    trade_date = f"{today[:4]}-{today[4:6]}-{today[6:]}"
    except Exception as e:  # noqa: BLE001
        errors.append(f"WEB_MI_INDEX: {e}")
    try:
        rows = fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
        for r in rows:
            code = r.get("Code", "")
            if code in wanted and code not in quotes:
                close, chg = num(r.get("ClosingPrice")), num(r.get("Change"))
                quotes[code] = {
                    "code": code, "name": r.get("Name", ""), "market": "上市",
                    "close": close, "change": chg,
                    "change_pct": pct_change(close, chg),
                    "volume_lots": round((num(r.get("TradeVolume")) or 0) / 1000),
                    "trade_value": num(r.get("TradeValue")),
                    "transactions": num(r.get("Transaction")),
                }
                trade_date = trade_date or roc_to_iso(r.get("Date", ""))
    except Exception as e:  # noqa: BLE001
        errors.append(f"STOCK_DAY_ALL: {e}")
    # 上櫃（債券 ETF）
    try:
        rows = fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes")
        for r in rows:
            code = r.get("SecuritiesCompanyCode", "")
            if code in wanted and code not in quotes:
                close, chg = num(r.get("Close")), num(r.get("Change"))
                quotes[code] = {
                    "code": code, "name": r.get("CompanyName", ""), "market": "上櫃",
                    "close": close, "change": chg,
                    "change_pct": pct_change(close, chg),
                    "volume_lots": round((num(r.get("TradingShares")) or 0) / 1000),
                    "trade_value": num(r.get("TransactionAmount")),
                    "transactions": num(r.get("TransactionNumber")),
                }
                trade_date = trade_date or roc_to_iso(r.get("Date", ""))
    except Exception as e:  # noqa: BLE001
        errors.append(f"tpex_mainboard_quotes: {e}")
    # 估計規模/折溢價（all_etf.txt，失敗不影響行情）
    try:
        j = fetch_json("https://mis.twse.com.tw/stock/data/all_etf.txt")
        for group in j.get("a1", []):
            for r in group.get("msgArray", []) if isinstance(group, dict) else []:
                code = str(r.get("a", "")).strip()
                if code in quotes:
                    units, prev_nav = num(r.get("c")), num(r.get("h"))
                    quotes[code]["units"] = units
                    quotes[code]["units_change"] = num(r.get("d"))
                    quotes[code]["est_nav"] = num(r.get("f"))
                    quotes[code]["premium_pct"] = num(r.get("g"))
                    quotes[code]["est_scale"] = (units * prev_nav
                                                 if units and prev_nav else None)
                    quotes[code]["scale_date"] = roc_to_iso(r.get("i", ""))
    except Exception as e:  # noqa: BLE001
        errors.append(f"all_etf.txt: {e}")
    # 集保戶數（每週，2.4MB CSV，失敗不影響）
    holders_date = None
    try:
        raw = fetch("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", timeout=120)
        text = raw.decode("utf-8-sig", "replace")
        for row in csv.DictReader(io.StringIO(text)):
            code = str(row.get("證券代號", "")).strip()
            if code in quotes and str(row.get("持股分級", "")).strip() == "17":
                quotes[code]["holders"] = num(row.get("人數"))
                holders_date = roc_to_iso(row.get("資料日期", ""))
    except Exception as e:  # noqa: BLE001
        errors.append(f"TDCC holders: {e}")
    return quotes, trade_date, holders_date


# ---------------------------------------------------------------- 00981A
MIRROR = "https://raw.githubusercontent.com/jason8745/00981A-tracker/master/data"


def fetch_00981a_direct():
    """直抓統一投信官網每日揭露（ezmoney DataAsset），失敗回 None。"""
    try:
        import html as html_mod
        from curl_cffi import requests as cffi_requests
        r = cffi_requests.get(
            "https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=49YTW",
            impersonate="chrome", timeout=30)
        m = re.search(r'id="DataAsset"\s+data-content="([^"]+)"', r.text)
        if not m:
            return None
        asset = {a["AssetCode"]: a
                 for a in json.loads(html_mod.unescape(m.group(1)))}
        details = asset.get("ST", {}).get("Details") or []
        edit = asset.get("ST", {}).get("EditDate") or ""
        if not details or not edit:
            return None
        return {
            "date": edit[:10],
            "nav": asset.get("P_UNIT", {}).get("Value"),
            "total_asset": asset.get("NAV", {}).get("Value"),
            "holdings": [{"code": d["DetailCode"], "name": d["DetailName"],
                          "shares": int(d["Share"]), "amount": int(d["Amount"]),
                          "weight": d["NavRate"]} for d in details],
        }
    except Exception:  # noqa: BLE001
        return None


def fetch_00981a_snapshot(day=None):
    """day=None 先直抓官網、失敗用鏡像 latest；指定日期抓鏡像 dated 檔。"""
    if day is None:
        direct = fetch_00981a_direct()
        if direct:
            return direct
    url = f"{MIRROR}/latest.json" if day is None else f"{MIRROR}/{day}.json"
    try:
        d = fetch_json(url, retries=1, timeout=30)
    except Exception:  # noqa: BLE001
        return None
    if not d.get("holdings"):
        return None
    return {
        "date": d["date"], "nav": d.get("nav"),
        "total_asset": d.get("total_asset"),
        "holdings": [{"code": h["code"], "name": h["name"],
                      "shares": h.get("shares"), "amount": h.get("amount"),
                      "weight": h.get("weight")} for h in d["holdings"]],
    }


def diff_holdings(prev, cur):
    """以股數變化為主、正規化（股數/單位數）變化為輔判定買賣。

    申購/贖回會讓所有持股股數同比例增減，故同時算「每單位持股」
    變化率；股數差 >1 張且正規化變化 >0.5% 才列為主動加減碼，
    殘股（<=1 張）進出不列訊號。
    """
    def units(s):
        if s.get("total_asset") and s.get("nav"):
            return s["total_asset"] / s["nav"]
        return None

    pu, cu = units(prev), units(cur)
    pm = {h["code"]: h for h in prev["holdings"]}
    cm = {h["code"]: h for h in cur["holdings"]}
    out = {"new": [], "exit": [], "add": [], "reduce": [], "unchanged": 0}
    for code in sorted(set(pm) | set(cm)):
        p, c = pm.get(code), cm.get(code)
        ps = (p or {}).get("shares") or 0
        cs = (c or {}).get("shares") or 0
        name = (c or p)["name"]
        item = {"code": code, "name": name, "prev_shares": ps, "shares": cs,
                "diff_lots": round((cs - ps) / 1000, 1),
                "weight": (c or {}).get("weight"),
                "prev_weight": (p or {}).get("weight")}
        if pu and cu and ps:
            item["norm_change_pct"] = round(((cs / cu) / (ps / pu) - 1) * 100, 2)
        if p is None:
            if cs > 1000:
                out["new"].append(item)
            else:
                out["unchanged"] += 1
        elif c is None:
            if ps > 1000:
                out["exit"].append(item)
            else:
                out["unchanged"] += 1
        elif cs == ps:
            out["unchanged"] += 1
        else:
            norm = abs(item.get("norm_change_pct", 99))
            if abs(cs - ps) > 1000 and norm > 0.5:
                out["add" if cs > ps else "reduce"].append(item)
            else:
                out["unchanged"] += 1
    for k in ("add", "reduce", "new", "exit"):
        out[k].sort(key=lambda x: abs(x["diff_lots"]), reverse=True)
    return out


def build_00981a(errors):
    history = load_json("etf_00981a_history.json", [])
    by_date = {h["date"]: h for h in history}
    latest = fetch_00981a_snapshot()
    if latest:
        by_date[latest["date"]] = latest
    else:
        errors.append("00981A mirror latest 抓取失敗，沿用既有快照")
    # 回補最近約 15 個交易日（鏡像有 dated 檔），讓專頁一上線就有動向表
    if len(by_date) < 15:
        d = date.today()
        tries = 0
        while len(by_date) < 15 and tries < 40:
            d -= timedelta(days=1)
            tries += 1
            if d.weekday() >= 5 or d.isoformat() in by_date:
                continue
            snap = fetch_00981a_snapshot(d.isoformat())
            if snap:
                by_date[snap["date"]] = snap
            time.sleep(0.3)
    history = sorted(by_date.values(), key=lambda h: h["date"])[-250:]
    save_json("etf_00981a_history.json", history)
    if not history:
        return None
    cur = history[-1]
    moves = []
    for prev, snap in zip(history[-11:-1], history[-10:]):
        moves.append({"date": snap["date"], "prev_date": prev["date"],
                      "nav": snap.get("nav"),
                      "total_asset": snap.get("total_asset"),
                      "diff": diff_holdings(prev, snap)})
    top = sorted(cur["holdings"], key=lambda h: h.get("weight") or 0,
                 reverse=True)
    return {
        "code": "00981A", "name": "主動統一台股增長",
        "date": cur["date"], "nav": cur.get("nav"),
        "total_asset": cur.get("total_asset"),
        "holdings_count": len(cur["holdings"]),
        "weight_sum": round(sum(h.get("weight") or 0 for h in cur["holdings"]), 2),
        "top_holdings": top[:15],
        "all_holdings": top,
        "moves": moves[::-1],
        # 配息紀錄（統一投信收益分配公告，季配；新一季公告後手動加一筆）
        "dividends": [
            {"label": "2026 Q1", "amount": 0.41, "ex_date": "2026-03-17",
             "pay_date": "2026-04-10", "last_buy_date": "2026-03-16"},
            {"label": "2026 Q2", "amount": 0.63, "ex_date": "2026-06-16",
             "pay_date": "2026-07-09", "last_buy_date": "2026-06-15"},
            {"label": "2026 Q3", "amount": 0.63, "ex_date": "2026-09-16",
             "pay_date": "2026-10-13", "last_buy_date": "2026-09-15"},
            {"label": "2026 Q4", "amount": 0.16, "ex_date": "2026-12-16",
             "pay_date": "2027-01-11", "last_buy_date": "2026-12-15",
             "estimated": 0.47,
             "note": "實際配發 0.16 元，低於 12/1 預估 0.47 元；配息來源全數為股利所得"},
        ],
        "history_days": len(history),
        "note": ("持股為統一投信每日揭露之投資組合（每營業日 16:30 後更新），"
                 "經公開鏡像取得並與證交所淨值交叉驗證；買賣判定以股數變化"
                 "為主並以每單位持股正規化，排除申贖造成的同比例增減與"
                 "1 張以下殘股，屬持股變化推估，非基金實際成交紀錄。"
                 "期貨部位不在股票持股明細內。"),
    }



# ---------------------------------------------------------------- 0050/0056 成分股
CONSTITUENT_ETFS = [("0050", "元大台灣50"), ("0056", "元大高股息")]


def _nuxt_vars(html):
    """解析 Nuxt SSR payload 的變數對照表。

    window.__NUXT__=(function(a,b,...){...})(值1,值2,...)，
    回傳 {參數名: 值}。值只處理字串/數字/布林/null/Array(n)/{}/[]，
    解析不完整時回傳已解析的部分（呼叫端會驗證成分股欄位型別）。
    """
    i = html.find("window.__NUXT__=(function(")
    if i < 0:
        return {}
    start = i + len("window.__NUXT__=(function(")
    m = re.search(r"\)\{", html[start:start + 5000])
    if not m:
        return {}
    params = html[start:start + m.start()].split(",")
    j = html.find("</script>", i)
    script = html[i:j] if j > i else html[i:]
    k = script.rfind("}(")
    if k < 0:
        return {}
    args_str = script[k + 2:]
    if args_str.endswith("));"):
        args_str = args_str[:-3]
    args, pos, n = [], 0, len(args_str)
    while pos < n:
        while pos < n and args_str[pos] in " \t\r\n,":
            pos += 1
        if pos >= n:
            break
        c = args_str[pos]
        if c == '"':
            e = pos + 1
            while e < n:
                if args_str[e] == "\\":
                    e += 2
                    continue
                if args_str[e] == '"':
                    break
                e += 1
            token = args_str[pos:e + 1]
            try:
                args.append(json.loads(token))
            except Exception:  # noqa: BLE001
                args.append(token[1:-1])
            pos = e + 1
        elif args_str.startswith("Array(", pos):
            mm = re.match(r"Array\((\d+)\)", args_str[pos:])
            if not mm:
                break
            args.append([None] * int(mm.group(1)))
            pos += len(mm.group(0))
        elif args_str.startswith("{}", pos):
            args.append({})
            pos += 2
        elif args_str.startswith("[]", pos):
            args.append([])
            pos += 2
        elif args_str.startswith("void 0", pos):
            args.append(None)
            pos += 6
        elif args_str.startswith("true", pos):
            args.append(True)
            pos += 4
        elif args_str.startswith("false", pos):
            args.append(False)
            pos += 5
        elif args_str.startswith("null", pos):
            args.append(None)
            pos += 4
        else:
            mm = re.match(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?",
                          args_str[pos:])
            if not mm:
                break
            v = mm.group(0)
            args.append(float(v) if ("." in v or "e" in v.lower()) else int(v))
            pos += len(v)
    return dict(zip(params, args))


def fetch_yuanta_holdings(code):
    """抓元大官網單檔 ETF 每日持股比重，回傳正規化 dict 或 None。"""
    url = f"https://www.yuantaetfs.com/product/detail/{code}/ratio"
    html = fetch(url, retries=1, timeout=40).decode("utf-8", "ignore")
    dm = re.search(r"交易日期:\s*(?:<br[^>]*>)?\s*(\d{4})/(\d{2})/(\d{2})", html)
    trade_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else None
    nav_m = re.search(r"基金每單位淨值.*?NTD \$([\d,]+(?:\.\d+)?)", html, re.S)
    asset_m = re.search(r"基金資產總淨值.*?NTD \$([\d,]+(?:\.\d+)?)", html, re.S)
    variables = _nuxt_vars(html)
    j = html.find("StockWeights:[")
    if j < 0:
        return None
    seg = html[j:j + 12000]
    entries = re.findall(
        r"\{code:([A-Za-z_$][\w$]*),ym:[^,]+,name:([A-Za-z_$][\w$]*),"
        r"ename:[^,]+,weights:([A-Za-z_$][\w$]*|[\d.]+),qty:(\d+)\}", seg)

    def resolve(v):
        if re.match(r"^[A-Za-z_$]", v):
            return variables.get(v)
        return float(v)

    holdings = []
    for code_v, name_v, weight_v, qty in entries:
        c, name, weight = resolve(code_v), resolve(name_v), resolve(weight_v)
        if not (isinstance(c, str) and isinstance(name, str)
                and isinstance(weight, (int, float))):
            return None
        holdings.append({"code": c, "name": name,
                         "weight": round(float(weight), 2),
                         "shares": int(qty)})
    holdings.sort(key=lambda h: h["weight"], reverse=True)
    if len(holdings) < 10 or not trade_date:
        return None
    return {
        "code": code, "date": trade_date,
        "nav": num(nav_m.group(1)) if nav_m else None,
        "total_asset": num(asset_m.group(1)) if asset_m else None,
        "holdings_count": len(holdings),
        "top10_weight_sum": round(sum(h["weight"] for h in holdings[:10]), 2),
        "holdings": holdings,
    }


def build_constituents(errors):
    """0050/0056 成分股 -> constituents.json；任一檔失敗保留舊檔不覆寫。"""
    etfs = []
    for code, name in CONSTITUENT_ETFS:
        try:
            item = fetch_yuanta_holdings(code)
        except Exception as e:  # noqa: BLE001
            item = None
            errors.append(f"{code} 成分股抓取失敗: {e}")
        if not item:
            errors.append(f"{code} 成分股解析失敗，保留舊 constituents.json")
            return None
        item["name"] = name
        etfs.append(item)
        time.sleep(THROTTLE)
    return {
        "generated_at": datetime.now(TPE).strftime("%Y-%m-%d %H:%M:%S %Z"),
        "source": "元大投信官網每日持股比重（yuantaetfs.com）",
        "note": ("成分股與權重為元大投信每日揭露，換股生效後自動反映；"
                 "法人籌碼另見 chips.json（證交所三大法人），"
                 "不是具名券商分點資料。"),
        "etfs": etfs,
    }


# ---------------------------------------------------------------- 歷史比較
def month_iter(start, end):
    y, m = start
    while (y, m) <= end:
        yield y, m
        m += 1
        if m > 12:
            y, m = y + 1, 1


def fetch_month_twse(code, y, m):
    """回傳 [[date, close, high, low], ...]；2010 前用 STOCK_DAY_AVG 只有收盤。"""
    if (y, m) < (2010, 1):
        url = ("https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_AVG"
               f"?response=json&date={y}{m:02d}01&stockNo={code}")
        j = fetch_json(url, retries=1, timeout=30)
        if j.get("stat") != "OK":
            return None
        out = []
        for r in j.get("data", []):
            if "/" in str(r[0]):
                c = num(r[1])
                if c:
                    out.append([roc_to_iso(r[0]), c, c, c])
        return out or None
    url = ("https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
           f"?response=json&date={y}{m:02d}01&stockNo={code}")
    j = fetch_json(url, retries=1, timeout=30)
    if j.get("stat") != "OK":
        return None
    out = []
    for r in j.get("data", []):
        close, high, low = num(r[6]), num(r[4]), num(r[5])
        if close:
            out.append([roc_to_iso(r[0]), close, high or close, low or close])
    return out or None


def fetch_month_tpex(code, y, m):
    url = ("https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock"
           f"?code={code}&date={y}/{m:02d}/01&response=json")
    j = fetch_json(url, retries=2, timeout=30)
    tables = j.get("tables") or [j]
    out = []
    for t in tables:
        for r in t.get("data", []) or []:
            close, high, low = num(r[6]), num(r[4]), num(r[5])
            if close:
                out.append([roc_to_iso(r[0]), close, high or close, low or close])
    return out or None


def update_history_cache(config, errors):
    cache = load_json("etf_compare_cache.json", {})
    today = date.today()
    cur_ym = (today.year, today.month)
    budget = BACKFILL_LIMIT
    specs = [(config["compare"]["a"], (2003, 6), fetch_month_twse),
             (config["compare"]["b"], (2017, 1), fetch_month_tpex)]
    for spec, start, fn in specs:
        code = spec["code"]
        cache.setdefault(code, {})
        for y, m in month_iter(start, cur_ym):
            key = f"{y}-{m:02d}"
            if key in cache[code] and (y, m) != cur_ym:
                continue
            if budget <= 0:
                errors.append(f"{code} 歷史回補未完成（剩餘月份下次續抓）")
                break
            budget -= 1
            try:
                rows = fn(code, y, m)
            except Exception as e:  # noqa: BLE001
                rows = None
                errors.append(f"{code} {key}: {e}")
            if rows:
                cache[code][key] = rows
                save_json("etf_compare_cache.json", cache)  # 逐月 checkpoint
            time.sleep(THROTTLE)
    return cache


def series_from_cache(cache, spec):
    rows = []
    for key in sorted(cache.get(spec["code"], {})):
        rows.extend(cache[spec["code"]][key])
    rows.sort(key=lambda r: r[0])
    split = spec.get("split")
    out = []
    for d, close, high, low in rows:
        f = split["factor"] if split and d < split["date"] else 1
        out.append({"date": d, "close": round(close / f, 2),
                    "high": round(high / f, 2), "low": round(low / f, 2)})
    return out


def stats_for(series, label):
    if len(series) < 2:
        return {}
    closes = [r["close"] for r in series]
    hi = max(series, key=lambda r: r["high"])
    lo = min(series, key=lambda r: r["low"])
    # 最大回撤（收盤）
    peak, peak_d, mdd, mdd_peak, mdd_trough = closes[0], series[0]["date"], 0, None, None
    for r in series:
        if r["close"] > peak:
            peak, peak_d = r["close"], r["date"]
        dd = r["close"] / peak - 1
        if dd < mdd:
            mdd, mdd_peak, mdd_trough = dd, peak_d, r["date"]
    # 年化報酬與波動（日報酬，價格報酬未含配息）
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))
            if closes[i - 1] > 0]
    years = (date.fromisoformat(series[-1]["date"])
             - date.fromisoformat(series[0]["date"])).days / 365.25
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / max(len(rets) - 1, 1)
    # 歷年高低
    yearly = {}
    for r in series:
        y = r["date"][:4]
        cur = yearly.setdefault(y, {"year": y, "high": r["high"],
                                    "high_date": r["date"], "low": r["low"],
                                    "low_date": r["date"],
                                    "first_close": r["close"]})
        if r["high"] > cur["high"]:
            cur["high"], cur["high_date"] = r["high"], r["date"]
        if r["low"] < cur["low"]:
            cur["low"], cur["low_date"] = r["low"], r["date"]
        cur["last_close"] = r["close"]
    ylist = [yearly[y] for y in sorted(yearly)]
    for i, y in enumerate(ylist):
        base = ylist[i - 1]["last_close"] if i else y["first_close"]
        y["change_pct"] = round((y["last_close"] / base - 1) * 100, 1) if base else None
    return {
        "label": label, "start": series[0]["date"], "end": series[-1]["date"],
        "days": len(series), "first_close": closes[0], "last_close": closes[-1],
        "total_return_pct": round((closes[-1] / closes[0] - 1) * 100, 1),
        "cagr_pct": round(((closes[-1] / closes[0]) ** (1 / years) - 1) * 100, 2)
        if years > 0 else None,
        "volatility_pct": round(math.sqrt(var) * math.sqrt(252) * 100, 1),
        "high": hi["high"], "high_date": hi["date"],
        "low": lo["low"], "low_date": lo["date"],
        "max_drawdown_pct": round(mdd * 100, 1),
        "mdd_peak": mdd_peak, "mdd_trough": mdd_trough,
        "yearly": ylist,
    }


def monthly_series(series):
    out = {}
    for r in series:
        out[r["date"][:7]] = r  # 月底收盤
    return [{"month": k, "close": out[k]["close"]} for k in sorted(out)]


def correlation(a, b):
    am = {r["month"]: r["close"] for r in monthly_series(a)}
    bm = {r["month"]: r["close"] for r in monthly_series(b)}
    months = sorted(set(am) & set(bm))
    ra, rb = [], []
    for i in range(1, len(months)):
        ra.append(math.log(am[months[i]] / am[months[i - 1]]))
        rb.append(math.log(bm[months[i]] / bm[months[i - 1]]))
    if len(ra) < 12:
        return None, months
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    return round(cov / math.sqrt(va * vb), 3), months


def turning_points(series, window=126):
    """以約半年（126 交易日）滾動高低找主要轉折，合併相鄰同類。"""
    pts = []
    for i, r in enumerate(series):
        lo = max(0, i - window)
        hi = min(len(series), i + window + 1)
        seg = series[lo:hi]
        if r["close"] == max(x["close"] for x in seg):
            pts.append({"date": r["date"], "close": r["close"], "type": "high"})
        elif r["close"] == min(x["close"] for x in seg):
            pts.append({"date": r["date"], "close": r["close"], "type": "low"})
    merged = []
    for p in pts:
        if merged and merged[-1]["type"] == p["type"]:
            better = (p["close"] > merged[-1]["close"] if p["type"] == "high"
                      else p["close"] < merged[-1]["close"])
            if better:
                merged[-1] = p
        else:
            merged.append(p)
    # 只留漲跌幅夠大的轉折（與前一轉折差 >15%），避免雜訊
    out = []
    for p in merged:
        if not out or abs(p["close"] / out[-1]["close"] - 1) > 0.15:
            out.append(p)
        elif (p["type"] == "high") == (p["close"] > out[-1]["close"]):
            out[-1] = p
    return out


def build_compare(config, cache):
    a_spec, b_spec = config["compare"]["a"], config["compare"]["b"]
    a = series_from_cache(cache, a_spec)
    b = series_from_cache(cache, b_spec)
    corr, months = correlation(a, b)
    # 共同期間（2017 起）各自報酬與 60/40 年再平衡示範（價格報酬）
    am = {r["month"]: r["close"] for r in monthly_series(a)}
    bm = {r["month"]: r["close"] for r in monthly_series(b)}
    common = {}
    if months:
        common = {
            "start": months[0], "end": months[-1],
            "a_return_pct": round((am[months[-1]] / am[months[0]] - 1) * 100, 1),
            "b_return_pct": round((bm[months[-1]] / bm[months[0]] - 1) * 100, 1),
        }
        # 60/40 每年 1 月再平衡
        va = vb = 50.0
        prev = months[0]
        for mk in months[1:]:
            va *= am[mk] / am[prev]
            vb *= bm[mk] / bm[prev]
            if mk[5:] == "01":
                total = va + vb
                va, vb = total * 0.6, total * 0.4
            prev = mk
        common["mix6040_return_pct"] = round(va + vb - 100, 1)
    return {
        "a": {"code": a_spec["code"], "name": a_spec["name"],
              "monthly": monthly_series(a), "stats": stats_for(a, a_spec["name"]),
              "turning": turning_points(a)},
        "b": {"code": b_spec["code"], "name": b_spec["name"],
              "monthly": monthly_series(b), "stats": stats_for(b, b_spec["name"]),
              "turning": turning_points(b)},
        "correlation_monthly": corr, "common": common,
        "note": ("0050 原始價經分割調整（2025-06-18 一拆四，分割前價格除以 4），"
                 "兩者皆為價格報酬、未含配息還原：0050 半年配、00679B 季配，"
                 "含息報酬會高於圖表數字，債券 ETF 尤其明顯。00679B 2017-01 "
                 "上市，歷史較短。轉折點以約半年滾動高低與 15% 幅度篩選，"
                 "為事後標記、非預測。"),
    }


def main():
    config = load_json("etf_config.json", None)
    if not config:
        print("[error] 找不到 etf_config.json", file=sys.stderr)
        return 1
    errors = []
    quotes, trade_date, holders_date = fetch_quotes(config, errors)
    # 單一來源失敗時沿用舊 etf.json 的行情，避免專欄整類消失
    old = load_json("etf.json", {})
    for cat in old.get("categories", []):
        for item in cat.get("items", []):
            if item.get("code") not in quotes:
                item = dict(item)
                item["stale"] = True
                quotes[item["code"]] = item
    trade_date = trade_date or old.get("trade_date")
    holders_date = holders_date or old.get("holders_date")
    categories = []
    for cat in config["categories"]:
        items = [quotes[c] for c in cat["codes"] if c in quotes]
        missing = [c for c in cat["codes"] if c not in quotes]
        if missing:
            errors.append(f"{cat['name']} 缺行情: {','.join(missing)}")
        categories.append({**cat, "items": items})
    etf = {
        "trade_date": trade_date, "holders_date": holders_date,
        "generated_at": datetime.now(TPE).strftime("%Y-%m-%d %H:%M:%S %Z"),
        "categories": categories, "errors": errors,
        "sources": [
            "臺灣證券交易所 OpenAPI：上市個股日成交資訊 (STOCK_DAY_ALL)",
            "證券櫃檯買賣中心 OpenAPI：上櫃股票行情 (tpex_mainboard_quotes)",
            "臺灣證券交易所基本市況：ETF 已發行單位數/預估淨值/折溢價 (all_etf.txt)，估計規模=單位數x前日淨值",
            "集保結算所 OpenData：每週集保戶數",
        ],
        "disclaimer": "僅供研究參考，非投資建議。規模為估計值，戶數為集保戶數口徑。",
    }
    if quotes:
        save_json("etf.json", etf)
    else:
        print("[error] ETF 行情全數失敗，保留舊 etf.json", file=sys.stderr)

    detail = build_00981a(errors)
    if detail:
        detail["generated_at"] = etf["generated_at"]
        detail["errors"] = errors
        save_json("etf_00981a.json", detail)
        print(f"00981A date={detail['date']} holdings={detail['holdings_count']} "
              f"nav={detail['nav']} history_days={detail['history_days']}")

    constituents = build_constituents(errors)
    if constituents:
        save_json("constituents.json", constituents)
        for e in constituents["etfs"]:
            print(f"{e['code']} constituents date={e['date']} "
                  f"holdings={e['holdings_count']} "
                  f"top10_weight={e['top10_weight_sum']}%")

    cache = update_history_cache(config, errors)
    compare = build_compare(config, cache)
    compare["generated_at"] = etf["generated_at"]
    compare["errors"] = errors
    save_json("etf_compare.json", compare)
    for k in ("a", "b"):
        s = compare[k]["stats"]
        if s:
            print(f"{compare[k]['code']} {s['start']}~{s['end']} days={s['days']} "
                  f"close={s['last_close']} total={s['total_return_pct']}% "
                  f"mdd={s['max_drawdown_pct']}%")
    print(f"trade_date={trade_date} etf_quotes={len(quotes)} "
          f"corr={compare['correlation_monthly']} errors={len(errors)}")
    for e in errors:
        print(f"[warn] {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
