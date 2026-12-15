#!/usr/bin/env python3
"""可轉債：櫃買 ISSBD5 發行條款 + 櫃買每日收盤行情（CB 與上櫃標的）+ chips.json 上市標的。"""
import json, os, re, time, urllib.request
from datetime import datetime, timezone, timedelta
BASE=os.path.dirname(os.path.abspath(__file__)); TPE=timezone(timedelta(hours=8))
def get(url):
    for i in range(4):
        try:
            req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0"})
            with urllib.request.urlopen(req,timeout=120) as r: return json.loads(r.read().decode())
        except Exception as e:
            partial=getattr(e,"partial",None)
            if partial:
                try:
                    txt=partial.decode(errors="ignore"); txt=txt[:txt.rfind("}")+1]+"]"
                    data=json.loads(txt); print("salvaged",len(data),"rows from partial"); return data
                except Exception: pass
            print("retry",url,e); time.sleep(5*(i+1))
    return None
def f(x):
    try: return float(str(x).replace(",","").replace("+",""))
    except: return None
def d8(s): return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s)==8 else None
def main():
    today=datetime.now(TPE).date()
    terms=get("https://www.tpex.org.tw/openapi/v1/bond_ISSBD5_data")
    if not terms: print("ISSBD5 failed, keep old"); return
    quotes=get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes") or []
    # 公開資訊觀測站月表：最新（調整後）轉換價
    conv_adj={}
    for back in range(0,3):
        y=today.year; m=today.month-back
        while m<1: m+=12; y-=1
        try:
            req=urllib.request.Request(f"https://mopsov.twse.com.tw/nas/t120/CBTRN{y}{m:02d}.htm",headers={"User-Agent":"Mozilla/5.0"})
            try: raw=urllib.request.urlopen(req,timeout=30).read()
            except Exception as e: raw=getattr(e,"partial",b"") or b""
            txt=raw.decode("big5",errors="ignore")
            for row in re.findall(r"<tr>(.*?)</tr>",txt,re.S):
                cells=[re.sub(r"<[^>]+>","",c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",row,re.S)]
                if len(cells)>=5:
                    mm=re.match(r"(\d{5,6})",cells[1]); price=f(cells[4])
                    if mm and price: conv_adj[mm.group(1)]=price
            if conv_adj: print("MOPS conv",y,m,len(conv_adj)); break
        except Exception as e: print("MOPS fail",e)
    # CB 市價 best-effort：證交所 MIS（需 curl_cffi，Actions 有裝）
    mis={}
    try:
        from curl_cffi import requests as creq
        codes=[(r.get("BondCode") or "").strip() for r in terms if (r.get("BondCode") or "").strip()]
        sess=creq.Session(impersonate="chrome")
        sess.get("https://mis.twse.com.tw/stock/index.jsp",timeout=20)
        for i in range(0,len(codes),40):
            ex="|".join(f"otc_{c}.tw" for c in codes[i:i+40])
            r=sess.get("https://mis.twse.com.tw/stock/api/getStockInfo.jsp",params={"ex_ch":ex,"json":"1","delay":"0"},timeout=30)
            for it in r.json().get("msgArray",[]):
                if it.get("c"): mis[it["c"]]=it
            time.sleep(0.5)
        print("MIS CB quotes",len(mis))
    except Exception as e: print("MIS skip",e)
    q={r.get("SecuritiesCompanyCode"):r for r in quotes}
    listed={}; chips_trade=None
    try:
        chips=json.load(open(os.path.join(BASE,"chips.json")))
        listed={r["code"]:r for r in chips.get("rows",[])}
        chips_trade=chips.get("trade_date")
    except Exception: pass
    # 資料日：優先 CB 報價（MIS 的 d 欄，YYYYMMDD），其次櫃買行情日期（民國年），再退回籌碼資料日
    def roc_date(ds):
        ds=str(ds or "")
        return f"{int(ds[:3])+1911}-{ds[3:5]}-{ds[5:7]}" if len(ds)==7 and ds.isdigit() else None
    mis_dates=[d8(str(it.get("d") or "")) for it in mis.values()]
    mis_dates=[d for d in mis_dates if d and d<=today.isoformat()]
    quote_dates=[roc_date(r.get("Date")) for r in quotes]
    quote_dates=[d for d in quote_dates if d and d<=today.isoformat()]
    trade=(max(mis_dates) if mis_dates else None) or (max(quote_dates) if quote_dates else None) or chips_trade
    rows=[]
    for r in terms:
        code=(r.get("BondCode") or "").strip(); mat=r.get("MaturityDate") or ""
        if not code or not mat or mat<today.strftime("%Y%m%d"): continue
        if r.get("ListingStatus") not in ("2",""): continue
        issuer=(r.get("IssuerCode") or "").strip()
        cq=q.get(code); uq=q.get(issuer); lr=listed.get(issuer); mq=mis.get(code)
        cb_close=f(mq.get("z")) if mq and mq.get("z") not in (None,"-") else (f(mq.get("y")) if mq else None)
        cb_vol=f(mq.get("v")) if mq else None  # 張
        stock_close=f(uq.get("Close")) if uq else (lr.get("close") if lr else None)
        conv=conv_adj.get(code) or f(r.get("Conversion/ExchangePriceAtIssuance"))
        conv_value=round(stock_close/conv*100,2) if stock_close and conv else None
        premium=round((cb_close/conv_value-1)*100,2) if cb_close and conv_value else None
        issue=f(r.get("IssueAmount")); out=f(r.get("OutstandingAmount"))
        converted=round((1-out/issue)*100,2) if issue and out is not None else None
        put_date=d8(r.get("PutOptionDate") or ""); put_price=f(r.get("PutOptionPrice"))
        put_yield=None; put_days=None
        if put_date and put_price and cb_close:
            put_days=(datetime.strptime(put_date,"%Y-%m-%d").date()-today).days
            if put_days>0: put_yield=round(((put_price/cb_close)**(365/put_days)-1)*100,2)
        rows.append({"code":code,"name":r.get("ShortName"),"issuer":issuer,"issuer_name":r.get("IssuerName"),
          "cb_close":cb_close,"cb_volume":cb_vol,"stock_close":stock_close,"conv_price":conv,"conv_price_issue":f(r.get("Conversion/ExchangePriceAtIssuance")),
          "conv_value":conv_value,"premium_pct":premium,"issue_date":d8(r.get("IssueDate") or ""),
          "maturity":d8(mat),"put_date":put_date,"put_price":put_price,"put_yield_pct":put_yield,"put_days":put_days,
          "converted_pct":converted,"outstanding":out,"guaranteed":r.get("Guaranteed")=="1",
          "guarantee":r.get("GuaranteeDescription") or "","coupon":f(r.get("CouponRate"))})
    rows.sort(key=lambda x:(x["premium_pct"] is None,x["premium_pct"] or 0))
    out={"trade_date":trade,"generated_at":datetime.now(TPE).isoformat(timespec="seconds"),"count":len(rows),
         "source":"櫃買中心 OpenAPI：轉(交)換債發行資料（ISSBD5）＋上櫃每日收盤行情；上市標的股價來自本站籌碼資料",
         "note":"轉換價為公開資訊觀測站月表最新調整價（月更新），交易前請以最新公告為準。",
         "rows":rows}
    json.dump(out,open(os.path.join(BASE,"cb.json"),"w"),ensure_ascii=False)
    print("cb.json",len(rows),"trade",trade,"with price",sum(1 for r in rows if r["cb_close"]))
if __name__=="__main__": main()
