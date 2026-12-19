import json,urllib.request,urllib.parse,datetime,time
SYMS={"TAIEX":("^TWII","加權指數"),"DJI":("^DJI","道瓊工業"),"IXIC":("^IXIC","那斯達克")}
out={}
for key,(sym,name) in SYMS.items():
 try:
  url="https://query1.finance.yahoo.com/v8/finance/chart/"+urllib.parse.quote(sym)+"?range=1y&interval=1d"
  req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0"})
  d=json.load(urllib.request.urlopen(req,timeout=30))["chart"]["result"][0]
  q=d["indicators"]["quote"][0];rows=[]
  for i,t in enumerate(d["timestamp"]):
   if q["close"][i] is None: continue
   rows.append([datetime.datetime.fromtimestamp(t,datetime.UTC).strftime("%Y-%m-%d"),round(q["open"][i],2),round(q["high"][i],2),round(q["low"][i],2),round(q["close"][i],2)])
  out[key]={"name":name,"rows":rows[-250:]};print(key,len(rows),rows[-1])
 except Exception as e: print(key,"ERR",e)
try:
 rows=[];today=datetime.date.today()
 for m in range(12):
  y=today.year-(today.month-1-m)//12;mo=(today.month-1-m)%12+1
  u=f"https://www.tpex.org.tw/www/zh-tw/indexInfo/inx?date={y}/{mo:02d}/01"
  d=None
  for _ in range(3):
   try:
    time.sleep(1)
    req=urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0"})
    d=json.load(urllib.request.urlopen(req,timeout=30));break
   except Exception: pass
  if not d: continue
  for r in d["tables"][0]["data"]:
   rows.append([r[0].replace("/","-"),float(r[1]),float(r[2]),float(r[3]),float(r[4])])
 rows=sorted({r[0]:r for r in rows}.values())
 if rows: out["OTC"]={"name":"櫃買指數","rows":rows[-250:]};print("OTC",len(rows),rows[-1])
except Exception as e: print("OTC ERR",e)

# TAIEX official TWSE OHLC merge (Yahoo lags a day)
try:
 rows={r[0]:r for r in out.get("TAIEX",{}).get("rows",[])};today=datetime.date.today()
 for m in range(3):
  y=today.year-(today.month-1-m)//12;mo=(today.month-1-m)%12+1
  u=f"https://www.twse.com.tw/indicesReport/MI_5MINS_HIST?response=json&date={y}{mo:02d}01"
  d={}
  for _ in range(3):
   try:
    time.sleep(2);req=urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0","Referer":"https://www.twse.com.tw/"})
    d=json.load(urllib.request.urlopen(req,timeout=30));break
   except Exception: pass
  for r in d.get("data",[]):
   yy,mm,dd=r[0].split("/");date=f"{int(yy)+1911}-{mm}-{dd}"
   rows[date]=[date]+[float(v.replace(",","")) for v in r[1:5]]
 out["TAIEX"]={"name":"加權指數","rows":[rows[k] for k in sorted(rows)][-250:]}
 print("TAIEX official",out["TAIEX"]["rows"][-1])
except Exception as e: print("TAIEX official ERR",e)
# keep old OTC if fetch failed
try:
 old=json.load(open("sr.json"))
 for k,v in old.get("indices",{}).items():
  if k not in out: out[k]=v
except Exception: pass
if out: json.dump({"generated_at":datetime.datetime.now().isoformat(),"indices":out},open("sr.json","w"),ensure_ascii=False)
