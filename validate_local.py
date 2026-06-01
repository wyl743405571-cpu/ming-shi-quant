#!/usr/bin/env python3
"""本地验证回测 - 策略B (F20 T5) 和 策略C (F10 T5)"""
import sys, os, time
sys.path.insert(0, 'C:/Users/74340/AppData/Local/Temp')
os.chdir('C:/Users/74340/AppData/Local/Temp')

# 复制 grid_search 的回测逻辑
import json, urllib.request, sqlite3, math

DB = 'C:/Users/74340/AppData/Local/Temp/quant_local.db'
IC = 150000; SL = 0.003; CM = 0.00025; ST = 0.001

def gk(code, bs, be):
    p = "sh" if code.startswith("6") else "sz"
    try:
        d = json.loads(urllib.request.urlopen(urllib.request.Request(
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={p}{code},day,,,500,qfq",
            headers={"User-Agent":"Mozilla/5.0"}), timeout=10).read())
        ds = d["data"][f"{p}{code}"]["qfqday"]
        return [{"date":x[0],"open":float(x[1]),"close":float(x[2]),"high":float(x[3]),"low":float(x[4]),"volume":float(x[5])} for x in ds if x[0]>=bs and x[0]<=be]
    except: return None

def gc(bs, be):
    try:
        d = json.loads(urllib.request.urlopen(urllib.request.Request(
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,500,qfq",
            headers={"User-Agent":"Mozilla/5.0"}),timeout=10).read())
        return [{"date":x[0],"close":float(x[2])} for x in d["data"]["sh000300"]["day"] if x[0]>=bs and x[0]<=be]
    except: return []

def cm(ds,n):
    return sum(d["close"] for d in ds[-n:])/n if len(ds)>=n else None

def run_backtest_local(stocks, bs, be, freq, top):
    print(f"  下载数据...", end=" ", flush=True)
    sd = {}
    for code,name in stocks:
        if code.startswith("3") or code.startswith("688"): continue
        kline = gk(code, bs, be)
        if kline and len(kline)>=70: sd[code]={"name":name,"kline":kline}
    
    ad = sorted(set(d["date"] for s in sd.values() for d in s["kline"]))
    print(f"共{len(ad)}个交易日, {len(sd)}只股票")
    
    csi = gc(bs, be); csc={}; csm={}
    for i in range(len(csi)):
        d=csi[i]["date"]; csc[d]=csi[i]["close"]
        if i>=59: csm[d]=sum(csi[j]["close"] for j in range(i-59,i+1))/60
    
    pf={}; tr=[]; ca=IC; nrd=0
    for di,td in enumerate(ad):
        mb = td in csm and td in csc and csc[td]<=csm[td]
        if di<nrd: continue
        nrd=di+freq
        
        cd=[]
        for code,s in sd.items():
            kl=s["kline"]; tk=next((j for j in range(len(kl)) if kl[j]["date"]==td),None)
            if tk is None or tk<70: continue
            lb=kl[:tk+1]
            if len(lb)<70: continue
            c=kl[tk]["close"]; a=cm(lb,5); b=cm(lb,10); d=cm(lb,20)
            if None in (a,b,d) or not(a>b>d): continue
            ma60=cm(lb,60)
            if ma60 is None or c<ma60: continue
            if tk<9: continue
            vg=sum(kl[tk-4:tk+1][j]["volume"] for j in range(5))/max(sum(kl[tk-9:tk-4][j]["volume"] for j in range(5)),0.001)
            if vg<1.07: continue
            r3=(c-lb[-4]["close"])/lb[-4]["close"]*100
            if r3<0 or r3>10: continue
            sc=(a-d)/d*100*0.4+(vg-1)*100*0.3+r3*0.3
            if sc>0: cd.append((sc,code,s["name"]))
        
        cd.sort(key=lambda x:-x[0]); ts=cd[:top]; tc={c[1] for c in ts}
        
        for code in list(pf.keys()):
            if code in tc: continue
            po=pf.pop(code); kl=sd[code]["kline"]
            ti=next((j for j in range(len(kl)) if kl[j]["date"]==td),None)
            if ti is None: continue
            nd2=kl[ti+1] if ti+1<len(kl) else kl[ti]
            sp,sd2=nd2["open"],nd2["date"]
            hd=ti+1-po["bi"] if ti+1<len(kl) else ti-po["bi"]
            cs=sp*po["sh"]*(CM+ST+SL); st2=sp*po["sh"]-cs
            bt2=po["bp"]*po["sh"]*(1+CM+SL); pa=st2-bt2; ca+=st2
            tr.append({"c":code,"n":po["name"],"bd":po["bd"],"bp":round(po["bp"],2),
                       "sd":sd2,"sp":round(sp,2),"q":po["sh"],"hd":max(1,hd+1),
                       "pp":round((st2/bt2-1)*100,2)})
        
        if mb: continue
        
        for sc,code,name in ts:
            if code in pf or ca<=0: continue
            kl=sd[code]["kline"]; tk=next((j for j in range(len(kl)) if kl[j]["date"]==td),None)
            if tk is None or tk+1>=len(kl): continue
            nd2=kl[tk+1]; bp,bd2=nd2["open"],nd2["date"]
            tv=ca/(top-len(pf)); sh=int(tv/bp/100)*100
            if sh<100: sh=100
            ct=bp*sh*(1+CM+SL)
            if ct>ca: sh=int(ca/(bp*(1+CM+SL))/100)*100
            if sh<100: continue
            ct=bp*sh*(1+CM+SL); ca-=ct
            pf[code]={"bd":bd2,"bp":bp,"sh":sh,"name":name,"bi":tk+1}
    
    for code,po in list(pf.items()):
        kl=sd[code]["kline"]; ld=kl[-1]; sp=ld["close"]
        hd=len(kl)-1-po["bi"]; hd=max(0,hd)
        cs=sp*po["sh"]*(CM+ST+SL); st2=sp*po["sh"]-cs
        bt2=po["bp"]*po["sh"]*(1+CM+SL); pa=st2-bt2; ca+=st2
        tr.append({"c":code,"n":po["name"],"bd":po["bd"],"bp":round(po["bp"],2),
                   "sd":ld["date"],"sp":round(sp,2),"q":po["sh"],"hd":max(1,hd+1),
                   "pp":round((st2/bt2-1)*100,2)})
    
    tpnl=sum(t["pp"]*t["q"]*t["bp"]/100 for t in tr)  # simplified
    w=len([t for t in tr if t["pp"]>0])
    wr=w/len(tr)*100 if tr else 0
    ret=(ca/IC-1)*100
    pk=IC; mdd=0; sm=IC
    for t in sorted(tr,key=lambda x:x["sd"]):
        pa_appx = t["pp"]/100 * t["q"] * t["bp"]
        sm+=pa_appx
        pk=max(pk,sm)
        mdd=max(mdd,(pk-sm)/pk*100)
    return {"trades":len(tr),"wr":round(wr,1),"ret":round(ret,1),"dd":round(mdd,2),"tr":tr}

if __name__=="__main__":
    conn = sqlite3.connect(DB)
    stocks = conn.execute("SELECT code,name FROM stock_list ORDER BY code").fetchall()
    conn.close()
    print(f"股票池: {len(stocks)}只")
    
    for label, freq, top in [("B(F20 T5)",20,5), ("C(F10 T5)",10,5), ("当前(F10 T3)",10,3)]:
        print(f"\n策略{label}...")
        t0=time.time()
        r=run_backtest_local(stocks,"2024-01-01","2026-05-29",freq,top)
        print(f"  结果: {r['trades']}笔 +{r['ret']}% DD{r['dd']}% 胜率{r['wr']}% ({time.time()-t0:.0f}s)")
    
    print(f"\n验证完毕!")
