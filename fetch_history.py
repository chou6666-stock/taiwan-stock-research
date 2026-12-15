import json,urllib.request,datetime,os,time
os.chdir(os.path.dirname(os.path.abspath(__file__)))
codes=set(['TAIEX','0050','0056','00679B','00981A','2330','2317','2454','2308','2603','2881','1210','6213','2474'])
try:
    codes|= {r['code'] for r in json.load(open('strategy.json'))['rows']}
except Exception: pass
start=(datetime.date.today()-datetime.timedelta(days=3*365)).isoformat()
hist={}
for code in sorted(codes):
    url=f"https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockPrice&data_id={code}&start_date={start}"
    try:
        d=json.loads(urllib.request.urlopen(url,timeout=30).read())['data']
        hist[code]=[[x['date'],x['open'],x['max'],x['min'],x['close'],x['Trading_Volume']] for x in d]
    except Exception as e:
        print(code,'fail')
    time.sleep(0.3)
json.dump({'history':hist},open('history_tw.json','w'))
print(len(hist))
