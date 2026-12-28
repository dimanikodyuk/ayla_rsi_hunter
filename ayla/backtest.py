from array import array
from datetime import date,datetime,timezone,timedelta
from pathlib import Path
import threading,time,traceback
from . import archive
from .engine import STEP,STRATEGIES,BASE_STRATEGIES,Risk,make_account,new_indicators,signal,feed,step,summarize,SYMBOLS

DAY=86400000
def ms(d):return int(datetime.combine(d,datetime.min.time(),tzinfo=timezone.utc).timestamp()*1000)
def validate(payload,root):
    if not isinstance(payload,dict):raise ValueError("Очікується JSON-об'єкт")
    m=archive.manifest(root)
    begin=date.fromisoformat(str(payload.get("start","2026-01-01")))
    end=date.fromisoformat(str(payload.get("end","2026-12-24")))
    if not(date.fromisoformat(m["test_start"])<=begin<=end<date.fromisoformat(m["end_exclusive"])):
        raise ValueError("Архів містить 2025-01-01 — 2026-12-24 включно")
    ids=payload.get("strategies",list(STRATEGIES))
    syms=payload.get("symbols",list(SYMBOLS))
    if not isinstance(ids,list) or not ids or len(set(ids))!=len(ids) or any(s not in STRATEGIES for s in ids):raise ValueError("Невірні стратегії")
    if not isinstance(syms,list) or not syms or len(set(syms))!=len(syms) or any(s not in m["symbols"] for s in syms):raise ValueError("Невірні монети")
    capital=float(payload.get("capital",100))
    if not 10<=capital<=1_000_000:raise ValueError("Капітал: 10–1 000 000 USDT")
    risk=Risk(float(payload.get("leverage",7)),float(payload.get("margin",.1)),float(payload.get("fee",.00055)),float(payload.get("slippage",.0002))).validate()
    return begin,end,ids,syms,capital,risk

def run(root,payload,progress=lambda x:None):
    begin,end,ids,syms,capital,risk=validate(payload,root)
    st=ms(begin);en=ms(end+timedelta(days=1));n=(en-st)//STEP
    curves={s:array("d",[0.])*n for s in ids}
    accounts={s:{} for s in ids}
    for si,sym in enumerate(syms):
        ind=new_indicators();a={s:make_account(capital/len(syms)) for s in ids};count=0
        for b in archive.bars(root,sym):
            if b.t>=en:break
            if b.t>=st:
                if b.t!=st+count*STEP:raise ValueError("Архів не покриває повний діапазон")
                sig=signal(ind,b.t);final=b.t+STEP==en
                for s in ids:
                    step(a[s],s,sym,b,sig,risk,"backtest",force_end=final)
                    curves[s][count]+=a[s]["equity"]
                count+=1
                if count%4096==0:progress({"percent":round(100*(si+count/n)/len(syms),1),"symbol":sym})
            feed(ind,b)
        if count!=n:raise ValueError("Неповний архів: "+sym)
        for s in ids:accounts[s][sym]=a[s]
        progress({"percent":round(100*(si+1)/len(syms),1),"symbol":sym})
    out=[]
    for s in ids:
        a=accounts[s];summary=summarize(a.values())
        peak=capital;dd=0.;daily=[];monthly=[];last_month=None;prev_month_equity=capital;last_value=capital
        for idx,eq in enumerate(curves[s]):
            peak=max(peak,eq);dd=max(dd,(peak-eq)/peak)
            t=st+idx*STEP
            if (t+STEP)%DAY==0 or idx==n-1:
                d=datetime.fromtimestamp(t/1000,timezone.utc).strftime("%Y-%m-%d")
                daily.append([d,round(eq,6)])
                mon=d[:7]
                if last_month and mon!=last_month:
                    monthly.append(dict(month=last_month,equity=round(last_value,6),return_pct=100*(last_value/prev_month_equity-1)))
                    prev_month_equity=last_value
                last_month=mon;last_value=eq
        if last_month:monthly.append(dict(month=last_month,equity=round(last_value,6),return_pct=100*(last_value/prev_month_equity-1)))
        out.append({"id":s,**STRATEGIES[s],**summary,"portfolio_dd":100*dd,"daily":daily,"monthly":monthly,
                    "per_coin":[{"symbol":sym,**summarize([ac])} for sym,ac in a.items()]})
    return dict(start=begin.isoformat(),end=end.isoformat(),capital=capital,leverage=risk.leverage,margin=risk.margin,
                fee=risk.fee,slippage=risk.slip,coins=syms,results=out,bar_minutes=15,forced_end=True)

class BacktestJob:
    def __init__(self,root,store=None):
        self.root=Path(root);self.lock=threading.Lock();self.store=store
        self.state={"status":"idle","percent":0.}
        if store:
            previous=store.meta("last_backtest")
            if previous:self.state=previous
    def snapshot(self):
        with self.lock:return dict(self.state)
    def start(self,payload):
        validate(payload,self.root)
        with self.lock:
            if self.state["status"]=="running":raise RuntimeError("Бектест уже виконується")
            self.state={"status":"running","percent":0.,"started":time.time()}
        threading.Thread(target=self._work,args=(payload,),daemon=True).start()
    def _progress(self,p):
        with self.lock:self.state.update(p)
    def _work(self,payload):
        try:
            result=run(self.root,payload,self._progress)
            with self.lock:
                self.state.update(status="done",percent=100.,result=result,finished=time.time())
                saved=dict(self.state)
            if self.store:self.store.set_meta("last_backtest",saved)
        except Exception as e:
            with self.lock:self.state.update(status="error",error=str(e),finished=time.time())
