import json,urllib.request,datetime
def roc(s):
    s=str(s).strip()
    if len(s)==7 and s.isdigit(): return f"{int(s[:3])+1911}-{s[3:5]}-{s[5:]}"
    return s
try:
    req=urllib.request.Request("https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL",headers={"User-Agent":"Mozilla/5.0"})
    rows=json.loads(urllib.request.urlopen(req,timeout=60).read())
    today=datetime.date.today()
    out=[]
    for r in rows:
        d=roc(r.get("Date",""))
        try: dd=datetime.date.fromisoformat(d)
        except: continue
        if dd<today-datetime.timedelta(days=7) or dd>today+datetime.timedelta(days=90): continue
        out.append({"date":d,"code":r.get("Code"),"name":r.get("Name"),"type":r.get("Exdividend"),
          "cash":float(r["CashDividend"]) if r.get("CashDividend") else None,
          "stock_ratio":float(r["StockDividendRatio"]) if r.get("StockDividendRatio") else None})
    out.sort(key=lambda x:(x["date"],x["code"]))
    json.dump({"generated_at":datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
      "source":"臺灣證券交易所 OpenAPI 除權除息預告表 (TWT48U_ALL)","rows":out},
      open("dividend.json","w"),ensure_ascii=False)
    print("dividend",len(out))
except Exception as e:
    print("dividend failed, keep old:",e)
