import json,urllib.request,statistics,datetime,os,time
os.chdir(os.path.dirname(os.path.abspath(__file__)))
chips=json.load(open('chips.json'))
cand=sorted([r for r in chips['rows'] if r['volume_lots']>=500 and r['change_pct']<0],key=lambda r:r['change_pct'])[:24]
start=(datetime.date.today()-datetime.timedelta(days=100)).isoformat()
out=[]
for r in cand:
    url=f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPrice&data_id={r['code']}&start_date={start}"
    try:
        d=json.loads(urllib.request.urlopen(url,timeout=30).read())['data']
    except Exception:
        continue
    if len(d)<25: continue
    closes=[x['close'] for x in d];vols=[x['Trading_Volume']/1000 for x in d]
    ma=sum(closes[-20:])/20;ma_prev=sum(closes[-25:-5])/20
    sd=statistics.pstdev(closes[-20:])
    bb=(closes[-1]-(ma-2*sd))/(4*sd)*100 if sd else 50
    bias=(closes[-1]/ma-1)*100
    v1=vols[-1]/vols[-2] if vols[-2] else 0;v2=vols[-2]/vols[-3] if vols[-3] else 0
    burst2=v2>=3 and vols[-1]>vols[-2] and closes[-1]<closes[-2]<closes[-3]
    burst1=v1>=3 and closes[-1]<closes[-2]
    score=(2 if closes[-1]<ma and ma<ma_prev else 0)+(3 if bb<=15 else 2 if bb<=30 else 1 if bb<=45 else 0)+(3 if bias<=-15 else 2 if bias<=-10 else 1 if bias<=-6 else 0)+(3 if burst2 else 2 if burst1 else 0)
    stage='⚠️ 爆量後滾量下跌，明日追蹤轉折' if burst2 else ('今日爆量3倍下跌，觀察明日滾量' if burst1 else '下跌中，未爆量')
    out.append({'code':r['code'],'name':r['name'],'close':r['close'],'change_pct':r['change_pct'],'score':score,'bb_pos':round(bb),'bias':round(bias,1),'v1':round(v1,1),'v2':round(v2,1),'stage':stage,'burst2':burst2})
    time.sleep(0.3)
out.sort(key=lambda x:-x['score'])
json.dump({'trade_date':chips['trade_date'],'rows':out},open('strategy.json','w'),ensure_ascii=False)
print(len(out))
