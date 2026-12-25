"""抓盤：加權、櫃買、個股日 K，加上含夜盤的台指期 60K／5K，算出均線、方向和最近關卡。
用法：python snapshot.py            → 加權、櫃買、台指期、漲跌家數
      python snapshot.py 2330 8069  → 另外加個股
      python snapshot.py --no-tx    → 不抓台指期（較快）
      python snapshot.py --night=夜盤.csv → 補上期交所還沒公布的夜盤 60 分 K（每行：開始時間,開,高,低,收）
只讀公開行情。方向與關卡的門檻是這支程式訂的，不是標準答案，也不是買賣建議。"""
import io,json,re,sys,zipfile,time,pathlib,datetime as T,urllib.request as R,urllib.parse as U
from concurrent.futures import ThreadPoolExecutor as X
TZ=T.timezone(T.timedelta(hours=8));NOW=T.datetime.now(TZ).replace(tzinfo=None)
CACHE=pathlib.Path(__file__).resolve().parent/"cache"
NIGHT=next((pathlib.Path(x[8:]) for x in sys.argv if x.startswith("--night=")),None)
def get(u,n=3):
    for i in range(n):
        try:return R.urlopen(R.Request(u,headers={"User-Agent":"Mozilla/5.0"}),timeout=20).read()
        except Exception as e:
            if i==n-1 or "404" in str(e):raise
            time.sleep(1.5)
F=lambda s:float(re.sub("<.*?>|,","",str(s)))
def yahoo(t):
    r=json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{U.quote(t,safe='')}?interval=1d&range=2y"))["chart"]["result"][0]
    q=r["indicators"]["quote"][0];o={}
    for i,s in enumerate(r["timestamp"]):
        v=[q[k][i] for k in("open","high","low","close")]
        if None not in v:o[T.datetime.fromtimestamp(s,TZ).date()]=v
    return [(d,*o[d]) for d in sorted(o)]
def stock(c):
    for s in(".TW",".TWO"):
        try:
            b=yahoo(c+s)
            if b:return b
        except Exception:pass
    raise ValueError("查不到這個代號")
def otc():
    y,m=NOW.year,NOW.month;L=[]
    for _ in range(14):L.append(f"{y}/{m:02d}/01");y,m=(y-1,12) if m==1 else (y,m-1)
    f=lambda d:json.loads(get(f"https://www.tpex.org.tw/www/zh-tw/indexInfo/inx?date={d}&response=json"))["tables"][0]["data"]
    with X(4) as x:rows=sum(x.map(f,L),[])      # 少一個月就會報錯，不會默默算出錯的均線
    o={}
    for r in rows:
        a=[int(v) for v in re.split("[/-]",r[0])];o[T.date(a[0]+(1911 if a[0]<1911 else 0),a[1],a[2])]=[F(v) for v in r[1:5]]
    return [(d,*o[d]) for d in sorted(o)]
def ct(t):
    d=T.date(t.year,t.month,1);d+=T.timedelta((2-d.weekday())%7+14);y,m=t.year,t.month
    if t>T.datetime.combine(d,T.time(13,30)):y,m=(y+1,1) if m==12 else (y,m+1)
    return f"{y}{m:02d}"
def txday(d):
    p=CACHE/f"tx5_{d}.json"
    if p.exists():return json.loads(p.read_text())
    try:z=zipfile.ZipFile(io.BytesIO(get(f"https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV/Daily_{d:%Y_%m_%d}.zip")))
    except (zipfile.BadZipFile,OSError):return {}
    o={}
    for l in z.read(z.namelist()[0]).decode("cp950","ignore").split("\n")[1:]:
        q=l.split(",")
        if len(q)<6 or q[1].strip()!="TX":continue
        t=T.datetime.strptime(q[0].strip()+q[3].strip().zfill(6),"%Y%m%d%H%M%S")
        if q[2].strip()!=ct(t):continue
        k=t.replace(minute=t.minute//5*5,second=0).isoformat();v=float(q[4]);b=o.setdefault(k,[v]*4);b[1]=max(b[1],v);b[2]=min(b[2],v);b[3]=v
    if o and (d<NOW.date() or NOW.hour>=16):CACHE.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(o))
    return o
def tx():
    A={};D=[NOW.date()-T.timedelta(i) for i in range(28)];D=[d for d in D if d.weekday()<5]
    with X(4) as x:
        for d,o in zip(D,x.map(txday,D)):
            for k,v in o.items():A[T.datetime.fromisoformat(k)]=v
    H={};M={}
    for k in sorted(A):
        if k.hour==13 and k.minute>=45:              # 13:45 收盤那一筆併入最後一根，不自成一根
            for Q in(H,M):
                if Q:b=Q[max(Q)];b[1]=max(b[1],A[k][1]);b[2]=min(b[2],A[k][2]);b[3]=A[k][3]
            continue
        M[k]=A[k][:];h=(k-T.timedelta(minutes=45)).replace(minute=45) if 8<=k.hour<14 else k.replace(minute=0)
        b=H.setdefault(h,A[k][:]);b[1]=max(b[1],A[k][1]);b[2]=min(b[2],A[k][2]);b[3]=A[k][3]
    for l in (NIGHT.read_text(encoding="utf-8").split() if NIGHT else []):
        q=l.split(",");k=T.datetime.fromisoformat(q[0])
        if k not in H:H[k]=[float(v) for v in q[1:5]]
    return [(k,*H[k]) for k in sorted(H)],[(k,*M[k]) for k in sorted(M)]
def breadth(d):
    t=json.loads(get(f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={d:%Y%m%d}&type=MS&response=json"))["tables"]
    q=next(x for x in t if x.get("title") and "漲跌" in x["title"])["data"];return q[0][2],q[1][2]
def direction(c,n,flat):
    a=lambda k:sum(c[len(c)-n-k:len(c)-k])/n
    s3=(a(0)/a(3)-1)*100;s1=(a(0)/a(1)-1)*100
    w="往上" if s3>flat else "往下" if s3<-flat else "走平"
    if w=="往上" and s1<-flat/3:w+="，但最近一根轉弱"
    if w=="往下" and s1>flat/3:w+="，但最近一根轉強"
    return a(0),w,s3
def show(name,b,pre,flat,body):
    c=[x[4] for x in b];l=b[-1];f=lambda v:f"{v:,.2f}" if v<1000 else f"{v:,.0f}"
    day=isinstance(l[0],T.datetime);ts=l[0].strftime("%m/%d %H:%M 開始的那根") if day else str(l[0])
    print(f"\n## {name}\n最後一根：{ts}　開 {f(l[1])}　高 {f(l[2])}　低 {f(l[3])}　收 {f(l[4])}　比前一根 {(l[4]/c[-2]-1)*100:+.2f}%")
    if not day and l[0]==NOW.date() and NOW.hour*60+NOW.minute<815:print("注意：今天還沒收盤，數字會變")
    m={}
    for n in(5,10,20,60,240):
        if len(c)<n+3:print(f"- {pre}/{n}：資料不夠");continue
        v,w,s=direction(c,n,flat);m[n]=v;print(f"- {pre}/{n}：{f(v)}　{w}（3 根變化 {s:+.2f}%）　價格在{'上' if l[4]>=v else '下'}面")
    if 20 in m:
        q=[m[n] for n in(5,10,20,60) if n in m]
        print("排列：","由上往下排好（多排）" if q==sorted(q,reverse=True) else "由下往上排好（空排）" if q==sorted(q) else "沒有排好")
    w=b[-20:];hi=max(w,key=lambda x:x[2]);lo=min(w,key=lambda x:x[3]);g=lambda d:d.strftime("%m/%d %H:%M" if day else "%m/%d")
    print(f"最近 20 根：最高 {f(hi[2])}（{g(hi[0])}）　最低 {f(lo[3])}（{g(lo[0])}）")
    for t,sg,i in(("長紅棒低點",1,3),("長黑棒高點",-1,2)):
        z=[x for x in w if (x[4]/x[1]-1)*100*sg>=body]
        if z:print(f"最近的{t}：{f(z[-1][i])}（{g(z[-1][0])}）")
    K=sorted([(v,f"{pre}/{n}") for n,v in m.items()]+[(hi[2],"20 根最高"),(lo[3],"20 根最低")]);p=l[4]
    up=[x for x in K if x[0]>p][:2];dn=[x for x in K if x[0]<p][::-1][:2];j=lambda L:"、".join(f"{f(v)}（{t}）" for v,t in L) or "無"
    print("上面最近的關卡：",j(up));print("下面最近的關卡：",j(dn))
def main():
    sys.stdout.reconfigure(encoding="utf-8");a=[x for x in sys.argv[1:] if not x.startswith("--")];notx="--no-tx" in sys.argv
    with X(4) as x:
        J=[("加權指數 日K",x.submit(yahoo,"^TWII")),("櫃買指數 日K",x.submit(otc))]+[(f"{s} 日K",x.submit(stock,s)) for s in a];ft=None if notx else x.submit(tx)
        print("抓取時間",NOW.strftime("%Y-%m-%d %H:%M"));last=None
        for n,q in J:
            try:
                b=q.result();last=last or b[-1][0];show(n,b,"日",.12,.8)
                if b[-1][0]!=last:print("注意：這份資料的日期和前面不同")
            except Exception as e:print(f"\n## {n}\n抓不到，不要猜：{e}")
        if last:
            try:u,d=breadth(last);print(f"\n## 上市漲跌家數（{last}）\n上漲 {u}　下跌 {d}（括號內是漲停、跌停）")
            except Exception as e:print("\n漲跌家數抓不到：",e)
        if ft:
            try:
                h,m=ft.result();show("台指期 60K（含夜盤）",h,"60",.05,.35);show("台指期 5K（含夜盤）",m,"5",.02,.15)
                print("\n台指期資料來自期交所每日檔，只到當天日盤收盤；之後的夜盤要下個交易日才有。"+("60K 已補上手動讀的夜盤，5K 沒有。" if NIGHT else ""))
            except Exception as e:print("\n## 台指期\n抓不到，不要用加權指數代替：",e)
if __name__=="__main__":main()
