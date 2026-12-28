"""Deterministic closed-candle simulation; no exchange order interface."""
from dataclasses import dataclass, asdict
from math import isfinite

STEP=900_000
HOUR=3_600_000
FOUR=14_400_000
SYMBOLS=("BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT","DOGEUSDT","BNBUSDT")
BASE_STRATEGIES={
    "rsi_short":{"name":"RSI Short","desc":"1H RSI перетинає 70 вниз; тільки Short.","filter":False,"both":False,"stop":.02,"target":.03},
    "trend_short":{"name":"RSI Trend Short","desc":"1H RSI перетинає 70 вниз, остання закрита 4H нижче EMA200.","filter":True,"both":False,"stop":.02,"target":.03},
    "adaptive":{"name":"RSI Adaptive","desc":"RSI 30/70 + напрямок EMA200 на 4H, Long і Short.","filter":True,"both":True,"stop":.03,"target":.045},
}
# Independent portfolios; changing only the RSI thresholds isolates entry strictness.
PROFILES={
    "soft":{"label":"М’які","short":60,"long":40},
    "medium":{"label":"Середні","short":65,"long":35},
    "strict":{"label":"Жорсткі","short":70,"long":30},
}
STRATEGIES={}
for family,base in BASE_STRATEGIES.items():
    for profile,policy in PROFILES.items():
        ident=family if profile=="strict" else family+"_"+profile
        thresholds=f'{policy["short"]} вниз' + (f' / {policy["long"]} вгору' if base["both"] else "")
        desc=f'RSI 1H: {thresholds}. '+("EMA200 4H за напрямком." if base["filter"] else "Без фільтра EMA200.")
        STRATEGIES[ident]={**base,"name":base["name"]+" · "+policy["label"],"desc":desc,
                           "family":family,"family_name":base["name"],"profile":profile,
                           "profile_label":policy["label"],"short_rsi":policy["short"],"long_rsi":policy["long"]}

@dataclass(slots=True)
class Bar:
    t:int
    o:float
    h:float
    l:float
    c:float
    mo:float
    mh:float
    ml:float
    mc:float
    funding:float=0.
    def validate(self):
        if self.t%STEP or not all(isfinite(v) and v>0 for v in (self.o,self.h,self.l,self.c,self.mo,self.mh,self.ml,self.mc)):
            raise ValueError("Некоректна свічка")
        if self.h<max(self.o,self.c) or self.l>min(self.o,self.c) or self.mh<max(self.mo,self.mc) or self.ml>min(self.mo,self.mc) or not isfinite(self.funding):
            raise ValueError("Некоректні OHLC / funding")
        return self

@dataclass(slots=True)
class Risk:
    leverage:float=7.
    margin:float=.10
    fee:float=.00055
    slip:float=.0002
    mmr:float=.005
    def validate(self):
        if not (1<=self.leverage<=7 and .01<=self.margin<=.95 and 0<=self.fee<=.01 and 0<=self.slip<=.01 and 0<=self.mmr<=.05):
            raise ValueError("Параметри ризику поза дозволеним діапазоном")
        return self

def indicator():
    return dict(n=0,close=None,gain=0.,loss=0.,rsi=None,prior_rsi=None,ema_sum=0.,ema=None)

def feed_close(d,close):
    n=d["n"]
    if n>0:
        delta=close-d["close"];g=max(delta,0.);l=max(-delta,0.)
        if n<=14:
            d["gain"]+=g;d["loss"]+=l
            if n==14:d["gain"]/=14;d["loss"]/=14
        else:
            d["gain"]=(13*d["gain"]+g)/14
            d["loss"]=(13*d["loss"]+l)/14
        if n>=14:
            d["prior_rsi"]=d["rsi"]
            ag,al=d["gain"],d["loss"]
            d["rsi"]=100-100/(1+ag/al) if al>0 else (100. if ag>0 else 50.)
    if n<200:
        d["ema_sum"]+=close
        if n==199:d["ema"]=d["ema_sum"]/200
    else:d["ema"]+=2/201*(close-d["ema"])
    d["close"]=close;d["n"]=n+1

def new_indicators():
    return {"h1":indicator(),"h4":indicator(),"last":None}

def feed(ind,b):
    if ind["last"] is not None and b.t!=ind["last"]+STEP:raise ValueError("Розрив послідовності свічок")
    if (b.t+STEP)%HOUR==0:feed_close(ind["h1"],b.c)
    if (b.t+STEP)%FOUR==0:feed_close(ind["h4"],b.c)
    ind["last"]=b.t

def signal(ind,t):
    h1,h4=ind["h1"],ind["h4"]
    trend=0
    if h4["ema"] is not None:trend=(h4["close"]>h4["ema"])-(h4["close"]<h4["ema"])
    if t%HOUR or ind["last"]!=t-STEP:return (None,None,trend)
    return h1["rsi"],h1["prior_rsi"],trend

def evaluate_entry(strategy,sig):
    """Authoritative reason/candidate for a single closed hourly decision."""
    r,prior,trend=sig;s=STRATEGIES[strategy]
    if r is None or prior is None:return 0,"not_ready"
    short=prior>=s["short_rsi"] and r<s["short_rsi"]
    long=s["both"] and prior<=s["long_rsi"] and r>s["long_rsi"]
    side=-1 if short else 1 if long else 0
    if not side:return 0,"no_cross"
    if s["filter"] and trend!=side:return side,"ema_block"
    return side,"eligible"

def entry_signal(strategy,sig):
    side,reason=evaluate_entry(strategy,sig)
    return side if reason=="eligible" else 0

def make_account(cash):
    return dict(initial=float(cash),balance=float(cash),equity=float(cash),peak=float(cash),dd=0.,position=None,
                trades=0,wins=0,gp=0.,gl=0.,fees=0.,funding=0.,liquidations=0,streak=0,max_streak=0)

def record(a,equity):
    a["equity"]=equity;a["peak"]=max(a["peak"],equity)
    if a["peak"]>0:a["dd"]=max(a["dd"],(a["peak"]-equity)/a["peak"])

def step(a,strategy,symbol,b,sig,risk,source="live",force_end=False):
    """All execution uses this bar OHLC, signal only prior closed bars."""
    closed=[]; events=[]
    def close(price,reason):
        p=a["position"];side=p["side"];qty=p["qty"]
        if reason=="liquidation":
            px=p["liq"];fee=0.;pnl=-p["margin"];a["liquidations"]+=1
        else:
            px=price*(1-side*risk.slip);fee=qty*px*risk.fee
            pnl=side*qty*(px-p["entry"])-fee;a["fees"]+=fee
        a["balance"]+=pnl
        net=a["balance"]-p["before"]
        a["trades"]+=1
        if net>0:a["wins"]+=1;a["gp"]+=net;a["streak"]=0
        else:
            a["gl"]-=net;a["streak"]+=1;a["max_streak"]=max(a["max_streak"],a["streak"])
        closed.append(dict(strategy=strategy,symbol=symbol,side=side,entry_t=p["t"],exit_t=b.t,entry=p["entry"],exit=px,
                           qty=qty,margin=p["margin"],notional=qty*p["entry"],pnl=net,fees=p["entry_fee"]+fee,
                           funding=p["funding"],reason=reason,entry_source=p["source"],exit_source=source,
                           balance=a["balance"]))
        a["position"]=None;record(a,a["balance"])
    p=a["position"];exited=False
    if p:
        side=p["side"]
        if b.funding:
            f=-side*p["qty"]*b.mo*b.funding
            p["funding"]+=f;a["funding"]+=f;a["balance"]+=f
        if (b.mo<=p["liq"] if side>0 else b.mo>=p["liq"]):close(b.o,"liquidation");exited=True
        elif (b.o<=p["sl"] if side>0 else b.o>=p["sl"]):close(b.o,"stop");exited=True
        elif (b.o>=p["tp"] if side>0 else b.o<=p["tp"]):close(p["tp"],"target");exited=True
    if a["position"] is None and not exited and a["balance"]>0.0001:
        side=entry_signal(strategy,sig)
        if side:
            spec=STRATEGIES[strategy];before=a["balance"];margin=before*risk.margin
            entry=b.o*(1+side*risk.slip);qty=margin*risk.leverage/entry
            fee=qty*entry*risk.fee
            maint=risk.mmr+risk.fee
            liq=entry*(1-1/risk.leverage)/(1-maint) if side>0 else entry*(1+1/risk.leverage)/(1+maint)
            a["balance"]-=fee;a["fees"]+=fee
            a["position"]=dict(t=b.t,side=side,entry=entry,qty=qty,margin=margin,before=before,
                               sl=entry*(1-side*spec["stop"]),tp=entry*(1+side*spec["target"]),liq=liq,
                               entry_fee=fee,funding=0.,source=source,rsi=sig[0])
            events.append(dict(strategy=strategy,symbol=symbol,t=b.t,side=side,rsi=sig[0],trend=sig[2],source=source))
    p=a["position"]
    if p:
        side=p["side"]
        liquid=(b.ml<=p["liq"] if side>0 else b.mh>=p["liq"])
        stop=(b.l<=p["sl"] if side>0 else b.h>=p["sl"])
        target=(b.h>=p["tp"] if side>0 else b.l<=p["tp"])
        if liquid:close(b.o,"liquidation")
        elif stop:close(p["sl"],"stop")
        elif target:close(p["tp"],"target")
    if force_end and a["position"]:close(b.c,"period_end")
    p=a["position"]
    if p:
        eq=a["balance"]+p["side"]*p["qty"]*(b.mc-p["entry"])-p["qty"]*b.mc*risk.fee
    else:eq=a["balance"]
    record(a,eq)
    return closed,events

def summarize(accounts):
    a=list(accounts)
    initial=sum(x["initial"] for x in a);equity=sum(x["equity"] for x in a)
    balance=sum(x["balance"] for x in a);trades=sum(x["trades"] for x in a);wins=sum(x["wins"] for x in a)
    gp=sum(x["gp"] for x in a);gl=sum(x["gl"] for x in a)
    return dict(initial=initial,equity=equity,balance=balance,pnl=equity-initial,
                return_pct=100*(equity/initial-1) if initial else 0.,
                realized=balance-initial,unrealized=equity-balance,trades=trades,wins=wins,
                winrate=100*wins/trades if trades else None,pf=gp/gl if gl else None,
                fees=sum(x["fees"] for x in a),funding=sum(x["funding"] for x in a),
                max_coin_dd=100*max((x["dd"] for x in a),default=0),
                liquidations=sum(x["liquidations"] for x in a),
                open_positions=sum(x["position"] is not None for x in a),
                profitable_coins=sum(x["equity"]>x["initial"] for x in a),
                coins=len(a))
