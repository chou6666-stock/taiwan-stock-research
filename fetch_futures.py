import csv,io,json,os,urllib.request,datetime,time
os.chdir(os.path.dirname(os.path.abspath(__file__)))
H={'User-Agent':'Mozilla/5.0'}
def get(url):
    for n in range(4):
        try:
            req=urllib.request.Request(url,headers=H)
            return urllib.request.urlopen(req,timeout=60).read().decode('big5',errors='ignore')
        except Exception:
            time.sleep(5*(n+1))
    raise RuntimeError('taifex fetch failed')
today=datetime.date.today();start=today-datetime.timedelta(days=7)
fmt=lambda d:d.strftime('%Y/%m/%d')
out={'contracts':{}}
trade_date=None
for cid,name in [('TXF','大台'),('MXF','小台'),('TMF','微台')]:
    txt=get(f'https://www.taifex.com.tw/cht/3/futContractsDateDown?queryStartDate={fmt(start)}&queryEndDate={fmt(today)}&commodityId={cid}')
    rows=list(csv.DictReader(io.StringIO(txt)))
    if not [r for r in rows if r.get('日期')]:
        txt=get(f'https://www.taifex.com.tw/cht/3/futContractsDateDown?queryStartDate={fmt(start)}&queryEndDate={fmt(today-datetime.timedelta(days=1))}&commodityId={cid}')
        rows=list(csv.DictReader(io.StringIO(txt)))
    rows=[r for r in rows if r.get('日期')]
    dates=sorted({r['日期'] for r in rows})
    if not dates: continue
    last,prev=dates[-1],dates[-2] if len(dates)>1 else dates[-1]
    trade_date=last.replace('/','-')
    inst={}
    for who in ['自營商','投信','外資及陸資']:
        def net(d):
            m=[r for r in rows if r['日期']==d and r['身份別']==who]
            return int(m[0]['多空未平倉口數淨額']) if m else 0
        inst[who]={'net':net(last),'change':net(last)-net(prev)}
    retail=-sum(v['net'] for v in inst.values())
    retail_prev=-sum((lambda who: int([r for r in rows if r['日期']==prev and r['身份別']==who][0]['多空未平倉口數淨額']))(w) for w in inst)
    out['contracts'][cid]={'name':name,'inst':inst,'retail_net':retail,'retail_change':retail-retail_prev}
# options: weekly nearest + monthly, OI walls with day change
txt=get(f'https://www.taifex.com.tw/cht/3/optDataDown?down_type=1&commodity_id=TXO&queryStartDate={fmt(today-datetime.timedelta(days=7))}&queryEndDate={fmt(today)}')
allrows=list(csv.DictReader(io.StringIO(txt)))
dates=sorted({r['交易日期'] for r in allrows if r.get('交易時段')=='一般' and r.get('交易日期')})
last=dates[-1];prev=dates[-2] if len(dates)>1 else last
def is_monthly(e):
    e=e.strip()
    if len(e)!=8 or not e.isdigit(): return False
    d=datetime.date(int(e[:4]),int(e[4:6]),int(e[6:]))
    return d.weekday()==2 and 15<=d.day<=21
def build(exp):
    def strikes_on(day):
        st={}
        for r in allrows:
            if r['交易日期']!=day or r['交易時段']!='一般' or r['契約到期日'].strip()!=exp: continue
            try:k=float(r['履約價']);oi=int(r['未沖銷契約數'])
            except:continue
            st.setdefault(k,{'call':0,'put':0});st[k]['call' if r['買賣權']=='買權' else 'put']+=oi
        return st
    strikes=strikes_on(last);pstrikes=strikes_on(prev)
    call_total=sum(v['call'] for v in strikes.values());put_total=sum(v['put'] for v in strikes.values())
    def pain(s): return sum(max(0,s-k)*v['call']+max(0,k-s)*v['put'] for k,v in strikes.items())
    max_pain=min(strikes,key=pain) if strikes else None
    top_call=sorted(strikes.items(),key=lambda x:-x[1]['call'])[:3]
    top_put=sorted(strikes.items(),key=lambda x:-x[1]['put'])[:3]
    return {'expiry':exp,'call_oi':call_total,'put_oi':put_total,'pcr':round(put_total/call_total*100,1) if call_total else None,
     'max_pain':max_pain,'top_call':[[k,v['call']] for k,v in top_call],'top_put':[[k,v['put']] for k,v in top_put],
     'strikes':[[k,v['call'],v['put'],v['call']-pstrikes.get(k,{}).get('call',0),v['put']-pstrikes.get(k,{}).get('put',0)] for k,v in sorted(strikes.items()) if v['call']+v['put']>0]}
exps=sorted({r['契約到期日'].strip() for r in allrows if r['交易日期']==last and r['契約到期日'].strip()>=last.replace('/','')})
monthly=[e for e in exps if is_monthly(e)];weekly=[e for e in exps if not is_monthly(e)]
exp=monthly[0] if monthly else exps[-1]
out['trade_date']=trade_date
_td=datetime.date.fromisoformat(trade_date) if trade_date else today
out['is_settlement']=(_td.weekday()==2 and 15<=_td.day<=21)
out['near_month']=exp[:6] if exp else None
out['options']=build(exp)
out['options_weekly']=build(weekly[0]) if weekly else None
print('options monthly',exp,'weekly',weekly[0] if weekly else None)

# stock futures: OI/volume/price direction (per-stock institutional not published)
try:
    fut=None
    for n in range(4):
        try:
            req=urllib.request.Request('https://openapi.taifex.com.tw/v1/DailyMarketReportFut',headers=H)
            fut=json.loads(urllib.request.urlopen(req,timeout=60).read());break
        except Exception:
            time.sleep(8*(n+1))
    if fut is None: raise RuntimeError('openapi failed')
    sf_map=json.load(open('sf_map.json'))
    near={}
    for r in fut:
        if r.get('TradingSession')!='一般' or '/' in str(r['ContractMonth(Week)']): continue
        c=r['Contract'];m=str(r['ContractMonth(Week)'])
        if c not in near or m<near[c]: near[c]=m
    agg={}
    for r in fut:
        if str(r['ContractMonth(Week)'])!=near.get(r['Contract']): continue
        if r.get('TradingSession')!='一般': continue
        if '/' in str(r['ContractMonth(Week)']): continue
        code=r['Contract']
        if code not in sf_map: continue
        def num(x):
            try:return int(float(x))
            except:return 0
        vol=num(r['Volume']);oi=num(r['OpenInterest'])
        a=agg.setdefault(code,{'vol':0,'oi':0,'last':0,'chg':0,'best':-1})
        a['vol']+=vol;a['oi']+=oi
        if a['best']<0 or str(r['ContractMonth(Week)'])<a.get('month','999999'):
            a['best']=vol;a['month']=str(r['ContractMonth(Week)'])
            try:a['last']=float(r['Last'])
            except:a['last']=0
            try:a['chg']=float(str(r['%']).strip('%'))
            except:a['chg']=0
    rows=[]
    for code,a in agg.items():
        if a['vol']<100 and code not in ('VXF','VYF'): continue
        stock,name=(sf_map.get(code,['',code]))
        rows.append({'contract':code,'stock':stock,'name':('小型'+name if code=='QFF' else name),'close':a['last'],'change_pct':a['chg'],'volume':a['vol'],'oi':a['oi']})
    rows.sort(key=lambda x:-x['volume'])
    top=rows[:60];pin=[r for r in rows if r['contract'] in ('VXF','VYF') and r not in top];out['stock_futures']=pin+top
except Exception as e:
    out['stock_futures']=[];print('sf err',e)

json.dump(out,open('futures.json','w'),ensure_ascii=False)
print(trade_date,exp)
