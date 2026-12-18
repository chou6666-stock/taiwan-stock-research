import json,urllib.request,statistics,datetime,os,time
os.chdir(os.path.dirname(os.path.abspath(__file__)))
chips=json.load(open('chips.json'));td=chips['trade_date']
# 量能大優先、跳過無量股：量>=2000張，取量前120檔
cand=sorted([r for r in chips['rows'] if r['volume_lots']>=2000],key=lambda r:-r['volume_lots'])[:200]
start=(datetime.date.fromisoformat(td)-datetime.timedelta(days=160)).isoformat()
def ma(a,n): return sum(a[-n:])/n
res={'s2':[],'s3':[],'s6':[],'kin':[],'gua':[]};hist_cache={}
for r in cand:
    url=f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPrice&data_id={r['code']}&start_date={start}"
    try: d=json.loads(urllib.request.urlopen(url,timeout=30).read())['data']
    except Exception: continue
    d=[x for x in d if x['date']<=td]
    if len(d)<65: continue
    c=[x['close'] for x in d];v=[x['Trading_Volume']/1000 for x in d];hist_cache[r['code']]=d
    if v[-1]<2000: continue
    ma20,ma20p,ma60=ma(c,20),sum(c[-25:-5])/20,ma(c,60)
    vavg20=ma(v,20);vr=v[-1]/vavg20 if vavg20 else 0
    base={'code':r['code'],'name':r['name'],'close':c[-1],'change_pct':r['change_pct'],'volume_lots':round(v[-1])}
    # 2 均線多頭突破
    hi20=max(c[-21:-1])
    if c[-1]>ma20 and ma20>ma20p and ma20>ma60 and c[-1]>=hi20*0.99 and vr>=1.3:
        res['s2'].append({**base,'score':round(vr*2+(c[-1]/hi20-1)*100,1),'note':f"突破20日高 量比{vr:.1f}"})
    # 3 量縮整理突破
    rng=c[-16:-1];tight=max(rng)/min(rng)-1
    v5=sum(v[-6:-1])/5
    if tight<0.15 and v5<vavg20*0.8 and c[-1]>max(rng) and v[-1]>v5*1.8:
        res['s3'].append({**base,'score':round(v[-1]/v5,1),'note':f"整理{round(tight*100)}% 出量{round(v[-1]/v5,1)}倍"})
    # 6 強勢股回檔
    ret60=(c[-1]/c[-61]-1)*100;dist=(c[-1]/ma20-1)*100
    if ret60>15 and -3<dist<5 and c[-1]>c[-2]:
        res['s6'].append({**base,'score':round(ret60-abs(dist)*3,1),'note':f"60日+{ret60:.0f}% 距20MA {dist:+.1f}%"})

    # Kin突破策略1.0：60日最大量日均價為關鍵價
    seg=d[-61:-1]
    if len(seg)>=40:
        big=max(seg,key=lambda x:x['Trading_Volume'])
        key=(big['Trading_money']/big['Trading_Volume']) if big.get('Trading_money') and big['Trading_Volume'] else (big['max']+big['min']+big['close'])/3
        lows=[x['min'] for x in d]
        sig=None
        if c[-1]>key and c[-2]<=key*1.01 and vr>=1.5: sig='出量突破關鍵價'
        elif c[-1]>key and lows[-1]>=key*0.99 and v[-1]<vavg20 and any(c[-i]>key and c[-i-1]<=key*1.01 for i in range(2,7)): sig='量縮回測守穩'
        if sig:
            stop=max(key,lows[-1]) if '突破' in sig else key
            res['kin'].append({**base,'score':round(vr*2+(c[-1]/key-1)*100,1),
              'note':f"{sig} 關鍵價{key:.2f} 停損{stop:.2f} 量比{vr:.1f}"})

        # 呱呱突破策略2.0：大量支撐跌破後，跌不下去或站回支撐進場
        sup=big['min']
        broke=any(c[-i]<sup for i in range(2,11))
        if broke and sup<=c[-1]<=sup*1.15 and c[-1]>c[-2]:
            res['gua'].append({**base,'score':round((c[-1]/sup-1)*100+vr,1),
              'note':f"站回大量支撐 支撐{sup:.2f} 停損{sup:.2f} 量比{vr:.1f}"})
        elif broke and lows[-1]>=sup*0.97 and c[-1]>=lows[-1]*1.01 and c[-1]>c[-2]:
            res['gua'].append({**base,'score':round(vr,1),
              'note':f"支撐區跌不下去 支撐{sup:.2f} 停損{sup*0.97:.2f} 量比{vr:.1f}"})
    time.sleep(0.25)
picks={}
try:
    st=json.load(open('strategy.json'));vol={r['code']:r['volume_lots'] for r in chips['rows']}
    s1=[{**x,'volume_lots':round(vol.get(x['code'],0)),'note':'連兩天爆量滾量下跌 評分'+str(x['score'])+'/11 BB'+str(x['bb_pos'])+'% 月乖離'+str(x['bias'])+'% 明日追蹤轉折'} for x in st['rows'] if x.get('burst2') and vol.get(x['code'],0)>=2000]
    picks['s1']=s1[:5]
except Exception: picks['s1']=[]
for k in res:
    res[k].sort(key=lambda x:(-x['score'],-x['volume_lots']))
    picks[k]=res[k][:5]
# 追蹤帳本：每日加入、更新現價與持有交易日，20日結案
try: track=json.load(open('ai_strategy_track.json'))
except Exception: track={'dates':[],'picks':[]}
if td not in track['dates']: track['dates'].append(td)
have={(p['date'],p['strategy'],p['code']) for p in track['picks']}
for k,rows in picks.items():
    for p in rows:
        if (td,k,p['code']) not in have:
            track['picks'].append({'date':td,'strategy':k,'code':p['code'],'name':p['name'],'entry':p['close']})
close_map={r['code']:r['close'] for r in chips['rows']}
dates=sorted(track['dates'])
def get_hist(code):
    if code in hist_cache: return hist_cache[code]
    try:
        d=json.loads(urllib.request.urlopen(f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPrice&data_id={code}&start_date={start}",timeout=30).read())['data']
        d=[x for x in d if x['date']<=td];hist_cache[code]=d;time.sleep(0.25);return d
    except Exception: return []
for p in track['picks']:
    if p.get('done') and p.get('final'): continue
    held=len([x for x in dates if p['date']<x<=td])
    # 月線(20MA)跌破出場：進場後第一個收盤<20MA之日結案
    exit_row=None
    if held>0:
        d=get_hist(p['code']);closes=[x['close'] for x in d]
        for i,x in enumerate(d):
            if x['date']<=p['date']: continue
            if p['strategy']=='s1': exit_row=x;break  # 搶地板：次日收盤出場
            if i>=19 and closes[i]<sum(closes[i-19:i+1])/20:
                exit_row=x;break
    if exit_row:
        p['done']=True;p['final']=exit_row['close'];p['cur']=exit_row['close']
        p['exit_date']=exit_row['date'];p['exit_reason']='次日收盤' if p['strategy']=='s1' else '月線跌破'
        p['days']=len([x for x in dates if p['date']<x<=exit_row['date']]) or held
        p['ret']=round((p['final']/p['entry']-1)*100,2);continue
    p['days']=min(held,20);p['done']=held>=20
    cur=close_map.get(p['code'])
    if cur and not p.get('final'):
        p['cur']=cur;p['ret']=round((cur/p['entry']-1)*100,2)
        if p['done']: p['final']=cur;p['exit_date']=td;p['exit_reason']='滿20日'
json.dump(track,open('ai_strategy_track.json','w'),ensure_ascii=False)
json.dump({'trade_date':td,'picks':picks,'track':track['picks'][-300:]},open('ai_strategy.json','w'),ensure_ascii=False)
print(td,{k:[p['code'] for p in v] for k,v in picks.items()},'track',len(track['picks']))
