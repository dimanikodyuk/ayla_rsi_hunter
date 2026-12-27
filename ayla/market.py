"""Bybit public V5 read-only market API."""
import urllib.request, urllib.parse, json, time, threading
from .engine import Bar,STEP

class MarketError(RuntimeError):pass

class Bybit:
    def __init__(self,endpoints,timeout=12):
        self.endpoints=list(endpoints);self.timeout=timeout
        self.lock=threading.Lock();self.active=None;self.requests=0;self.errors=0
    def query(self,path,params=None):
        errors=[]
        with self.lock:
            endpoints=([self.active] if self.active else [])+[x for x in self.endpoints if x!=self.active]
        for host in endpoints:
            try:
                url=host+"/v5/market/"+path+"?"+urllib.parse.urlencode(params or {})
                req=urllib.request.Request(url,headers={"User-Agent":"Ayla-RSI-Hunter/1.0","Accept":"application/json"})
                with self.lock:self.requests+=1
                with urllib.request.urlopen(req,timeout=self.timeout) as r:
                    j=json.load(r)
                if j.get("retCode")!=0:raise MarketError(f"Bybit {j.get('retCode')}: {j.get('retMsg')}")
                with self.lock:self.active=host
                return j["result"]
            except (OSError,ValueError,KeyError,MarketError) as e:
                with self.lock:self.errors+=1
                errors.append(f"{host}: {type(e).__name__} {str(e)[:160]}")
        raise MarketError(" | ".join(errors))
    def now(self):
        result=self.query("time")
        return int(result["timeSecond"])*1000
    def candles(self,symbol,start,end,mark=False):
        if start%STEP or end%STEP or end<start:raise ValueError("Невірний діапазон")
        endpoint="mark-price-kline" if mark else "kline"
        out=[]
        for a in range(start,end,1000*STEP):
            z=min(a+1000*STEP,end)
            rows=self.query(endpoint,{"category":"linear","symbol":symbol,"interval":"15","start":a,"end":z-1,"limit":1000})["list"]
            rows=sorted((int(x[0]),*map(float,x[1:5])) for x in rows if a<=int(x[0])<z)
            expected=list(range(a,z,STEP))
            if [x[0] for x in rows]!=expected:
                raise MarketError(f"{symbol}: {endpoint} розрив даних ({len(rows)}/{len(expected)})")
            out.extend(rows)
        return out
    def funding(self,symbol,start,end):
        out={}
        cursor=end-1
        while cursor>=start:
            rows=self.query("funding/history",{"category":"linear","symbol":symbol,"endTime":cursor,"limit":200})["list"]
            if not rows:break
            ts=[]
            for x in rows:
                t=int(x["fundingRateTimestamp"]);ts.append(t)
                if start<=t<end:
                    slot=((t+STEP-1)//STEP)*STEP
                    if slot>=end:raise MarketError("Funding timestamp поза межами закритої свічки")
                    out[slot]=out.get(slot,0.)+float(x["fundingRate"])
            new=min(ts)-1
            if new>=cursor:raise MarketError("Funding пагінація не просувається")
            cursor=new
            if len(rows)<200:break
        return out
    def bars(self,symbol,start,end,warmup=False):
        a=self.candles(symbol,start,end)
        m=a if warmup else self.candles(symbol,start,end,True)
        f={} if warmup else self.funding(symbol,start,end)
        if len(a)!=len(m):raise MarketError("Mark price не відповідає kline")
        return [Bar(t,o,h,l,c,mo,mh,ml,mc,f.get(t,0.)).validate() for (t,o,h,l,c),(mt,mo,mh,ml,mc) in zip(a,m) if t==mt]
