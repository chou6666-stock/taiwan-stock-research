"""主動ETF每日持股追蹤：8檔台股型，官方揭露，盤後抓取。
輸出 active.json（最新持股+與前一日diff+共識加減碼）與 active_history.json（快照累積）。
"""
import json, os, re, time, urllib.request, datetime

os.chdir(os.path.dirname(os.path.abspath(__file__)))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
      "Content-Type": "application/json"}
NAMES = {"00981A": "主動統一台股增長", "00403A": "主動統一升級50", "00406A": "主動中信台灣收益",
         "00991A": "主動復華未來50", "00982A": "主動群益台灣強棒", "00992A": "主動群益科技創新",
         "00985A": "主動野村台灣50", "00980A": "主動野村臺灣優選"}


def post(url, body, headers=None, retries=3, timeout=45):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                         headers={**UA, **(headers or {})}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e; time.sleep(3 * (i + 1))
    raise last


def get(url, retries=3, timeout=45):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e; time.sleep(3 * (i + 1))
    raise last


def num(x):
    if x is None: return None
    return float(str(x).replace(",", "").replace("%", "").strip() or 0)


def snap(date, nav, total, units, holdings):
    holdings = [h for h in holdings if h["code"] and h["shares"]]
    holdings.sort(key=lambda h: -(h["weight"] or 0))
    return {"date": date, "nav": nav, "total_asset": total, "units": units, "holdings": holdings}


def fetch_ezmoney(fund_code):
    import html as html_mod
    from curl_cffi import requests as cffi
    r = cffi.get(f"https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode={fund_code}",
                 impersonate="chrome", timeout=30)
    m = re.search(r'id="DataAsset"\s+data-content="([^"]+)"', r.text)
    asset = {a["AssetCode"]: a for a in json.loads(html_mod.unescape(m.group(1)))}
    details = asset["ST"]["Details"]
    nav = asset.get("P_UNIT", {}).get("Value")
    total = asset.get("NAV", {}).get("Value")
    return snap(asset["ST"]["EditDate"][:10], nav, total,
                (total / nav if total and nav else None),
                [{"code": d["DetailCode"], "name": d["DetailName"], "shares": int(d["Share"]),
                  "weight": d["NavRate"]} for d in details])


def fetch_capital(fund_id):
    d = post("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback",
             {"fundId": fund_id, "date": None})["data"]
    p = d["pcf"]
    return snap(p["date2"], num(p.get("pUnit")), num(p.get("nav")), num(p.get("totUnit")),
                [{"code": s["stocNo"], "name": s["stocName"], "shares": int(s["share"]),
                  "weight": s["weight"]} for s in d["stocks"]])


def fetch_nomura(code):
    base = "https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/"
    latest = post(base + "GetFundTradeInfoDate", {"FundNo": code, "Type": 2})["Entries"]["LatestDate"]
    e = post(base + "GetFundTradeInfo", {"FundNo": code, "Type": 2, "Date": latest})["Entries"]
    return snap(e["CNavDtStr"].replace("/", "-"), num(e.get("CAnceNav")),
                num(e.get("CAnceTotalAv")), num(e.get("CAnceTotalIssues")),
                [{"code": s["CStockCode"], "name": s["CStockName"], "shares": int(s["CQuantity"]),
                  "weight": s["CWeightsPct"]} for s in e["Stocks"]])


def fetch_fuhwa():
    today = datetime.date.today()
    for back in range(0, 7):
        day = (today - datetime.timedelta(days=back)).strftime("%Y/%m/%d")
        d = get(f"https://www.fhtrust.com.tw/api/assets?fundID=ETF23&qDate={day}", retries=2)
        res = d.get("result") or []
        if res and res[0].get("detail"):
            r = res[0]
            return snap(r["dDate"].replace("/", "-"), num(r.get("pcf_Fundpnav")),
                        num(r.get("pcf_FundNav")), num(r.get("pcf_FundQissue")),
                        [{"code": x["stockid"], "name": x["stockname"],
                          "shares": int(num(x["qshare"])), "weight": num(x["prate_addaccint"])}
                         for x in r["detail"] if x.get("ftype") == "股票"])
    raise RuntimeError("fuhwa empty")


def fetch_ctbc_all(known_dates=()):
    """中信 00406A：逐日往回查 7 天，把每個不同淨值日期的快照都回傳。
    單日抓取失敗（例如 2026-12-18 回空值）時，下一次成功執行會順便
    把漏掉那天的持股補進 history，不會被最新一日蓋掉而永久缺一筆。
    若官網忽略 StartDate 只回最新一日，去重後與原本行為相同。"""
    base = "https://www.ctbcinvestments.com.tw/API/"
    hdr = {"Origin": "https://www.ctbcinvestments.com", "Referer": "https://www.ctbcinvestments.com/",
           "Accept": "application/json, text/plain, */*",
           "Accept-Language": "zh-TW,zh;q=0.9"}
    # 2026-12-23 修正 f-string 後仍連續回空（12/24 仍 7/8），而中信官網
    # 12/24 有公布 58 檔持股，屬抓取路線問題。改走與 ezmoney 相同的
    # curl_cffi Chrome 指紋（Actions 已 pip install curl-cffi），
    # 並把 HTTP 狀態與回應片段寫進錯誤訊息，不再只剩 "empty"。
    from curl_cffi import requests as cffi
    sess = cffi.Session(impersonate="chrome")

    def cpost(url, body, retries=3):
        last = None
        for i in range(retries):
            try:
                r = sess.post(url, json=body, headers=hdr, timeout=45)
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
                return r.json()
            except Exception as e:  # noqa: BLE001
                last = e; time.sleep(3 * (i + 1))
        raise last

    # 2026-12-28 第四版實跑：ETFCNOList rc=1「Token 無效或過期，請重新
    # 開啟網頁」——token 本身不被認可，疑與官網 session/cookie 綁定，
    # 或 API host 應為 .com（官網頁面在 www.ctbcinvestments.com）。
    # 第五版：先 GET 官網頁面建 session，再逐一試 host（.com/.com.tw）
    # 與 token 傳遞方式（body/query+body/header），以 ETFCNOList
    # ResultCode 判讀，採用第一個成功的組合；全部失敗則把每次
    # rc/msg 寫進錯誤訊息。
    for page in ("https://www.ctbcinvestments.com/",
                 "https://www.ctbcinvestments.com/Etf/List"):
        try:
            sess.get(page, headers=hdr, timeout=30)
        except Exception:  # noqa: BLE001 - 建 session 失敗不擋後續嘗試
            pass
    attempts = []

    def try_combo(host):
        b = f"https://www.ctbcinvestments.{host}/API/"
        r = cpost(b + "home/AuthToken?token=www.ctbcinvestments.com",
                  {"token": "www.ctbcinvestments.com"}, retries=2)
        t = (r.get("Data") or {}).get("token")
        attempts.append(f"{host} auth rc={r.get('ResultCode')} "
                        f"msg={r.get('ResultMsg')} tok={'y' if t else 'n'}")
        if not t:
            return None
        variants = [
            ("body", b + "etf/ETFCNOList", {"FID": "E0038", "token": t}, hdr),
            ("query+body", b + f"etf/ETFCNOList?token={t}",
             {"FID": "E0038", "token": t}, hdr),
            ("header", b + "etf/ETFCNOList", {"FID": "E0038"},
             {**hdr, "Authorization": f"Bearer {t}", "token": t}),
            ("empty-body", b + f"etf/ETFCNOList?token={t}", {"token": t}, hdr),
        ]
        for name, url, body, h in variants:
            try:
                resp = sess.post(url, json=body, headers=h, timeout=45)
                j = resp.json()
            except Exception as e:  # noqa: BLE001
                attempts.append(f"{host}/{name} {type(e).__name__}")
                continue
            attempts.append(f"{host}/{name} rc={j.get('ResultCode')} "
                            f"msg={j.get('ResultMsg')}")
            if j.get("Data"):
                return b, t, name, j
        return None

    combo = None
    for host in ("com", "com.tw"):
        try:
            combo = try_combo(host)
        except Exception as e:  # noqa: BLE001
            attempts.append(f"{host} {type(e).__name__} {str(e)[:60]}")
        if combo:
            break
    if not combo:
        raise RuntimeError("ctbc token fail: " + " | ".join(attempts))
    base, tok, tok_mode, cno_resp = combo
    # 2026-12-25 第二版（curl_cffi）實跑：API 有回應但 Detail 連續 7 天皆空，
    # 非封鎖。官網流程 AuthToken -> ETFCNOList -> Buyback，原程式跳過中間
    # 步驟；先打 ETFCNOList 建立查詢狀態（端點大小寫未定，逐一試、失敗不擋）。
    # 2026-12-25 第三版實跑：ETFCNOList 有回應，但 Buyback Data 為 None，
    # 疑寫死的 FID E0038 已變更。第四版改從 ETFCNOList 回傳清單找
    # 00406A 對應的基金代號欄位，找不到才退回 E0038；失敗時把
    # ResultCode/ResultMsg 與清單欄位名寫進錯誤訊息，下次不用猜。
    fid = "E0038"
    fid_candidates = [fid]
    match_row = {}
    rows = cno_resp.get("Data")
    if isinstance(rows, dict):
        rows = rows.get("Detail") or rows.get("List") or [rows]
    cno_note = (f"base={base} mode={tok_mode} "
                f"rows={len(rows) if isinstance(rows, list) else type(rows).__name__} "
                f"attempts={' | '.join(attempts)}")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            if any("00406A" in str(v) for v in row.values()):
                match_row = row
                fid_candidates = [str(v) for v in row.values() if v]
                for k, v in row.items():
                    if k.upper() in ("FID", "FUNDID", "FUND_ID", "CNO", "ETFNO") and v:
                        fid = str(v)
                cno_note += f" match00406A row={row}"
                break
        else:
            if rows and isinstance(rows[0], dict):
                cno_note += f" no00406A fields={list(rows[0].keys())}"

    def buyback(body):
        # 用 ETFCNOList 驗證成功的 token 傳遞方式打 Buyback
        if tok_mode == "header":
            r = sess.post(base + "etf/Buyback", json=body,
                          headers={**hdr, "Authorization": f"Bearer {tok}",
                                   "token": tok}, timeout=45)
        elif tok_mode == "body":
            r = sess.post(base + "etf/Buyback", json={**body, "token": tok},
                          headers=hdr, timeout=45)
        else:
            r = sess.post(base + f"etf/Buyback?token={tok}",
                          json={**body, "token": tok}, headers=hdr, timeout=45)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
        j = r.json()
        if not j.get("Data"):
            raise RuntimeError(f"Buyback rc={j.get('ResultCode')} "
                               f"msg={j.get('ResultMsg')}")
        return j["Data"]
    today = datetime.date.today()
    snaps, seen, last_err = [], set(), ""
    for back in range(0, 7):
        day = (today - datetime.timedelta(days=back)).isoformat()
        try:
            # 注意 f-string：2026-12-19 回補版漏了 f，token 變成字面 {tok}，
            # 中信端驗證不過、每天回空值，00406A 因此連續缺席。
            # 2026-12-28 第五版實跑：token 通了（.com/query+body、FID=00682450），
            # Buyback 回 SqlDateTime 溢位 -> StartDate 格式不對。逐一試日期格式。
            d, fmt_err = None, ""
            slash = day.replace("-", "/")
            nxt = (datetime.date.fromisoformat(day)
                   + datetime.timedelta(days=1)).isoformat().replace("-", "/")
            bodies = []
            # 2026-12-28 第九版實跑（23:00 排程後 active.json trade_date
            # 2026-12-28）仍 7/8：每個識別碼單獨放 FID 或 CNO 都回空
            # Detail。清單列同時給 FID=E0038、CNO=00682450、ETF_ID=
            # 00406A，第十版先試「FID+CNO 同時送」與 ETF_ID 欄位，
            # 再退回第九版的單一識別碼組合。
            row_fid = str(match_row.get("FID") or "E0038")
            row_cno = str(match_row.get("CNO") or "00682450")
            # 2026-12-29 官網實查：Buyback 頁日期欄顯示 MM/DD/YYYY，
            # 查詢日 12/29 對應淨值日 12/28。第十一版先試美式日期格式。
            us = datetime.date.fromisoformat(day).strftime("%m/%d/%Y")
            us_nxt = (datetime.date.fromisoformat(day)
                      + datetime.timedelta(days=1)).strftime("%m/%d/%Y")
            bodies += [
                ("FID+CNO US-date",
                 {"FID": row_fid, "CNO": row_cno,
                  "StartDate": us, "EndDate": us}),
                ("FID+CNO US-next",
                 {"FID": row_fid, "CNO": row_cno,
                  "StartDate": us_nxt, "EndDate": us_nxt}),
                ("FID US-date",
                 {"FID": row_fid, "StartDate": us, "EndDate": us}),
                ("CNO US-date",
                 {"CNO": row_cno, "StartDate": us, "EndDate": us}),
                ("FID+CNO Start+End",
                 {"FID": row_fid, "CNO": row_cno,
                  "StartDate": slash, "EndDate": slash}),
                ("FID+CNO next-day",
                 {"FID": row_fid, "CNO": row_cno,
                  "StartDate": nxt, "EndDate": nxt}),
                ("FID+CNO no-date", {"FID": row_fid, "CNO": row_cno}),
                ("ETF_ID Start+End",
                 {"ETF_ID": "00406A", "StartDate": slash, "EndDate": slash}),
                ("ETF_ID no-date", {"ETF_ID": "00406A"}),
                ("FID+ETF_ID Start+End",
                 {"FID": row_fid, "ETF_ID": "00406A",
                  "StartDate": slash, "EndDate": slash}),
            ]
            for cand_fid in fid_candidates:
                bodies += [
                    (f"{cand_fid} Start+End", {"FID": cand_fid, "StartDate": slash, "EndDate": slash}),
                    (f"{cand_fid} next-day", {"FID": cand_fid, "StartDate": nxt, "EndDate": nxt}),
                    (f"{cand_fid} CNO", {"CNO": cand_fid, "StartDate": slash, "EndDate": slash}),
                ]
            errs = []
            for label, body in bodies:
                sd = label
                try:
                    cand = buyback(body)
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{sd}: {e}")
                    continue
                if cand and cand.get("Detail"):
                    d = cand
                    break
                errs.append(f"{sd}: empty Detail")
            fmt_err = " | ".join(errs[:8])
            if d is None:
                raise RuntimeError(fmt_err)
        except Exception as e:  # noqa: BLE001 - 單日失敗不擋其他日期回補
            last_err = f"{day}: {type(e).__name__} {e} [{cno_note}]"
            continue
        if not d or not d.get("Detail"):
            keys = list(d.keys()) if isinstance(d, dict) else type(d).__name__
            last_err = f"{day}: empty Detail keys={keys} [{cno_note}]"
            continue
        meta = d["Data"][0]
        stocks = []
        for g in d["Detail"]:
            if g.get("Code") == "STOCK":
                stocks = [{"code": x["code_"], "name": x["name_"],
                           "shares": int(num(x["qty_"])), "weight": num(x["weights_"])}
                          for x in g.get("Detail", [])]
        date = str(meta.get("淨值日期", day))[:10]
        if stocks and date in known_dates and snaps:
            break  # 已碰到 history 裡有的日期，更早的不用再查，省時間
        if stocks and date not in seen:
            seen.add(date)
            snaps.append(snap(date,
                              num(meta.get("每受益權單位淨資產價值")),
                              num(meta.get("基金淨資產價值")),
                              num(meta.get("已發行受益權單位總數")), stocks))
    if not snaps:
        raise RuntimeError(f"ctbc empty ({last_err})" if last_err else "ctbc empty")
    snaps.sort(key=lambda x: x["date"])
    return snaps


def fetch_ctbc():
    return fetch_ctbc_all()[-1]


def fetch_00406a_popostock():
    """中信官方 API 未通期間的暫用來源：波波流 PoPoStock 公開頁
    （Chou 2026-12-29 同意，頁面標示來源、非中信官方）。"""
    req = urllib.request.Request(
        "https://popostock.cc/etf/00406A/",
        headers={"User-Agent": UA["User-Agent"]})
    html = urllib.request.urlopen(req, timeout=45).read().decode("utf-8", "ignore")
    text = re.sub(r"<[^>]+>", " ", html)
    m = re.search(r"完整持股（(\d{4})/(\d{2})/(\d{2})", text)
    if not m:
        m = re.search(r"官方最新持股（(\d{4})/(\d{2})/(\d{2})）", text)
    date = "-".join(m.groups()) if m else datetime.date.today().isoformat()
    rows = re.findall(
        r"\|\s*\d+\s*\|\s*([^|]+?)\s*\|\s*(\d{4,6}[A-Z]?)\s*\|\s*([\d.]+)%\s*\|\s*([\d,]+)\s*\|",
        text)
    if not rows:  # HTML 表格版
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", html, re.S)
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in cells]
        for i in range(len(cells) - 4):
            if re.fullmatch(r"\d+", cells[i]) and re.fullmatch(r"\d{4,6}[A-Z]?", cells[i + 2] or ""):
                w = cells[i + 3].replace("%", "")
                sh = cells[i + 4].replace(",", "")
                if w.replace(".", "").isdigit() and sh.isdigit():
                    rows.append((cells[i + 1], cells[i + 2], w, sh))
    stocks = [{"code": c, "name": n.strip(), "shares": int(sh.replace(",", "")),
               "weight": float(w)} for n, c, w, sh in rows]
    if len(stocks) < 20:
        raise RuntimeError(f"popostock parse only {len(stocks)} rows")
    scale = re.search(r"規模約\s*([\d,.]+)\s*億元", text)
    total = float(scale.group(1).replace(",", "")) * 1e8 if scale else None
    return [snap(date, None, total, None, stocks)]

FETCHERS = {
    "00981A": lambda: fetch_ezmoney("49YTW"),
    "00403A": lambda: fetch_ezmoney("63YTW"),
    "00406A": fetch_ctbc,
    "00991A": fetch_fuhwa,
    "00982A": lambda: fetch_capital("399"),
    "00992A": lambda: fetch_capital("500"),
    "00985A": lambda: fetch_nomura("00985A"),
    "00980A": lambda: fetch_nomura("00980A"),
}


def diff(prev, cur):
    pm = {h["code"]: h for h in prev["holdings"]}
    cm = {h["code"]: h for h in cur["holdings"]}
    pu, cu = prev.get("units"), cur.get("units")
    moves = []
    for code in sorted(set(pm) | set(cm)):
        p, c = pm.get(code), cm.get(code)
        ps, cs = (p or {}).get("shares") or 0, (c or {}).get("shares") or 0
        if cs == ps:
            continue
        norm = None
        if pu and cu and ps:
            norm = round(((cs / cu) / (ps / pu) - 1) * 100, 2)
        # 用受益權單位數校正：規模增減造成的股數變化不是經理人加減碼
        adj = cs - ps * (cu / pu) if (pu and cu and ps) else cs - ps
        if abs(adj) <= 1000:
            continue
        if norm is not None and abs(norm) <= 0.5 and p and c:
            continue
        moves.append({"code": code, "name": (c or p)["name"],
                      "diff_lots": round(adj / 1000, 1),
                      "raw_diff_lots": round((cs - ps) / 1000, 1),
                      "norm_pct": norm,
                      "weight": (c or {}).get("weight"),
                      "kind": "new" if p is None else "exit" if c is None
                              else "add" if adj > 0 else "reduce"})
    moves.sort(key=lambda x: -abs(x["diff_lots"]))
    return moves


def main():
    try:
        history = json.load(open("active_history.json"))
    except Exception:  # noqa: BLE001
        history = {}
    # 00981A 既有歷史併入
    if "00981A" not in history:
        try:
            history["00981A"] = json.load(open("etf_00981a_history.json"))
        except Exception:  # noqa: BLE001
            pass
    # 種子資料（active.json 已有但 history 還沒有的 ETF）先併入 history，
    # 否則今晚抓到新一日時沒有前一日可比，diff 會整批消失
    last_out = {}
    try:
        last_out = json.load(open("active.json")).get("etfs") or {}
    except Exception:  # noqa: BLE001
        last_out = {}
    for code, e in last_out.items():
        hist = history.setdefault(code, [])
        if e.get("date") and e.get("holdings") and not any(h["date"] == e["date"] for h in hist):
            units = (e["total_asset"] / e["nav"]) if e.get("total_asset") and e.get("nav") else None
            hist.append({"date": e["date"], "nav": e.get("nav"),
                         "total_asset": e.get("total_asset"), "units": units,
                         "holdings": e["holdings"]})
            hist.sort(key=lambda h: h["date"])
            history[code] = hist[-60:]
    out, errors = {}, []
    for code, fn in FETCHERS.items():
        try:
            hist = history.setdefault(code, [])
            if code == "00406A":
                try:
                    snaps = fetch_ctbc_all({h["date"] for h in hist})
                except Exception as ctbc_err:  # noqa: BLE001
                    snaps = fetch_00406a_popostock()
                    errors.append("00406A: 暫用波波流 PoPoStock 公開資料"
                                  "（非中信官方），中信官方抓取修復後換回"
                                  f"（ctbc: {ctbc_err}）")
            else:
                snaps = [fn()]
            for s in snaps:  # 含回補的漏日快照，逐筆併入 history
                if not any(h["date"] == s["date"] for h in hist):
                    hist.append(s)
                else:
                    hist = [s if h["date"] == s["date"] else h for h in hist]
            hist.sort(key=lambda h: h["date"])
            history[code] = hist[-60:]
            s = hist[-1]
            prev = hist[-2] if len(hist) > 1 else None
            out[code] = {"name": NAMES[code], "date": s["date"], "nav": s["nav"],
                         "total_asset": s["total_asset"], "holdings": s["holdings"],
                         "prev_date": prev["date"] if prev else None,
                         "moves": diff(prev, s) if prev else []}
            if code == "00406A" and any("PoPoStock" in e for e in errors):
                out[code]["source"] = "波波流 PoPoStock 公開資料（暫用，非中信官方）"
            print(code, s["date"], len(s["holdings"]), "moves", len(out[code]["moves"]))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{code}: {e}")
            hist = history.get(code) or []
            if hist:
                s = hist[-1]
                prev = hist[-2] if len(hist) > 1 else None
                out[code] = {"name": NAMES[code], "date": s["date"], "nav": s.get("nav"),
                             "total_asset": s.get("total_asset"), "holdings": s["holdings"],
                             "prev_date": prev["date"] if prev else None,
                             "moves": diff(prev, s) if prev else [], "stale": True}
            elif code in last_out:
                # 抓取失敗且無 history 時保留上一版，不要讓該檔從頁面消失
                out[code] = {**last_out[code], "stale": True}
            print(code, "ERR", e)
    # 共識加減碼：同方向檔數
    consensus = {}
    for code, e in out.items():
        for m in e["moves"]:
            r = consensus.setdefault(m["code"], {"code": m["code"], "name": m["name"],
                                                 "buy_etfs": [], "sell_etfs": [],
                                                 "buy_lots": 0, "sell_lots": 0})
            if m["diff_lots"] > 0:
                r["buy_etfs"].append(code); r["buy_lots"] += m["diff_lots"]
            else:
                r["sell_etfs"].append(code); r["sell_lots"] += m["diff_lots"]
    cons = sorted(consensus.values(),
                  key=lambda r: -max(len(r["buy_etfs"]), len(r["sell_etfs"])))
    dates = [e["date"] for e in out.values() if e.get("date")]
    json.dump(history, open("active_history.json", "w"), ensure_ascii=False)
    json.dump({"trade_date": max(dates) if dates else None, "etfs": out,
               "consensus": cons[:40], "errors": errors},
              open("active.json", "w"), ensure_ascii=False)
    print("done", errors)


if __name__ == "__main__":
    main()
