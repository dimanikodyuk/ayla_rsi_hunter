"""Paper research only. No strategy decisions are altered by this module."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from .engine import STEP,HOUR,STRATEGIES

HORIZONS=(1,4,24)
REGIMES=("up","down","flat","unknown")

def regime(ind):
    """Closed 4H price vs EMA200, ±1% deadband; descriptive heuristic."""
    h=ind["h4"];ema=h.get("ema");close=h.get("close")
    if not ema or close is None:return "unknown"
    gap=close/ema-1
    return "up" if gap>.01 else "down" if gap<-.01 else "flat"

def make_candidate(strategy,symbol,b,side,reason,source,market_regime):
    return dict(strategy=strategy,symbol=symbol,t=b.t,side=side,reason=reason,source=source,
                regime=market_regime,price=b.o,r1=None,r4=None,r24=None,replayed=source=="catchup")

def observe(candidate,b,source):
    """Mark exact horizon closes, in raw directional price %, no costs/SL/TP."""
    c=candidate
    if b.t<c["t"] or c["r24"] is not None:return False
    changed=False
    if source=="catchup" and not c["replayed"]:
        c["replayed"]=True;changed=True
    for h in HORIZONS:
        key="r"+str(h)
        if c[key] is None and b.t+STEP==c["t"]+h*HOUR:
            c[key]=100*c["side"]*(b.c/c["price"]-1);changed=True
    return changed

def stats(rows):
    n=len(rows);values=[float(x["pnl"]) for x in rows]
    wins=sum(x>0 for x in values);loss=sum(-x for x in values if x<0);gp=sum(x for x in values if x>0)
    streak_win=streak_loss=max_win=max_loss=0
    for x in values:
        streak_win=streak_win+1 if x>0 else 0;streak_loss=streak_loss+1 if x<0 else 0
        max_win=max(max_win,streak_win);max_loss=max(max_loss,streak_loss)
    # Closed-PnL drawdown only, grouped by simultaneous exit times; not mark-to-market drawdown.
    buckets={}
    for row in rows:buckets[row["exit_t"]]=buckets.get(row["exit_t"],0)+row["pnl"]
    total=peak=dd=0.
    for t in sorted(buckets):
        total+=buckets[t];peak=max(peak,total);dd=max(dd,peak-total)
    return dict(n=n,pnl=sum(values),wins=wins,win_rate=100*wins/n if n else None,pf=gp/loss if loss else None,closed_dd_usdt=dd,
                avg=sum(values)/n if n else None,avg_win=gp/wins if wins else None,
                avg_loss=-loss/sum(x<0 for x in values) if loss else None,
                duration_h=sum(max(0,x["exit_t"]-x["entry_t"]+STEP)/HOUR for x in rows)/n if n else None,
                fees=sum(x.get("fees",0) for x in rows),funding=sum(x.get("funding",0) for x in rows),
                max_win_streak=max_win,max_loss_streak=max_loss,
                sample="none" if not n else "small" if n<30 else "preliminary" if n<100 else "accumulated" if n<300 else "extended")

def research_stats(rows):
    result={"candidates":len(rows),"entered":sum(x["reason"]=="entered" for x in rows),"replayed":sum(bool(x["replayed"]) for x in rows)}
    for h in HORIZONS:
        values=[x["r"+str(h)] for x in rows if x["r"+str(h)] is not None]
        result["h"+str(h)]={"n":len(values),"avg":sum(values)/len(values) if values else None,
                              "positive_rate":100*sum(x>0 for x in values)/len(values) if values else None}
    return result

def timezone_info():
    try:return ZoneInfo("Europe/Kyiv"),"Europe/Kyiv"
    except ZoneInfoNotFoundError:return timezone.utc,"UTC"

def analysis(store,days=30,strategy=None,symbol=None,scope="forward",source="all"):
    if not 1<=days<=365 or scope not in ("forward","all") or source not in ("all","live","catchup","demo"):
        raise ValueError("Невірний фільтр лабораторії")
    if strategy and strategy not in STRATEGIES:raise ValueError("Невірний профіль")
    if symbol and symbol not in store.symbols:raise ValueError("Невірна монета")
    # Window follows the latest processed market candle, including offline/demo.
    with store.connect() as c:
        c.execute("BEGIN")
        latest=c.execute("SELECT MAX(cursor) FROM market").fetchone()[0]
        anchor=latest+STEP if latest is not None else None
        lab=c.execute("SELECT v FROM meta WHERE k='lab_started'").fetchone()
        from .store import load
        started=load(lab[0]) if lab else 0
        cutoff=(anchor-days*86400000) if anchor is not None else 0
        if scope=="forward":cutoff=max(cutoff,started)
        clauses=["entry_t>=?"];args=[cutoff]
        if strategy:clauses.append("strategy=?");args.append(strategy)
        if symbol:clauses.append("symbol=?");args.append(symbol)
        trades=[load(r[0]) for r in c.execute("SELECT data FROM trades WHERE "+" AND ".join(clauses)+" ORDER BY exit_t,id",args)]
        clauses[0]="t>=?"
        candidates=[load(r[0]) for r in c.execute("SELECT data FROM research WHERE "+" AND ".join(clauses)+" ORDER BY t",args)]
    if source!="all":
        trades=[x for x in trades if x.get("entry_source")==source]
        candidates=[x for x in candidates if x["source"]==source]
    # Live filter is live entry only. Replay during research horizons is disclosed.
    keys=[strategy] if strategy else list(STRATEGIES)
    symbols=[symbol] if symbol else store.symbols
    st=[{"id":s,"name":STRATEGIES[s]["name"],**stats([x for x in trades if x["strategy"]==s])} for s in keys]
    coins=[{"symbol":s,**stats([x for x in trades if x["symbol"]==s])} for s in symbols]
    st.sort(key=lambda x:(x["n"]>0,x["pnl"]),reverse=True);coins.sort(key=lambda x:(x["n"]>0,x["pnl"]),reverse=True)
    regimes=[{"regime":r,**stats([x for x in trades if x.get("regime","unknown")==r])} for r in REGIMES]
    zone,tz=timezone_info()
    heat=[dict(day=d,hour=h,trades=0,pnl=0.,wins=0,candidates=0) for d in range(7) for h in range(24)]
    def cell(t):
        d=datetime.fromtimestamp(t/1000,zone)
        return heat[d.weekday()*24+d.hour]
    for x in trades:
        c=cell(x["entry_t"]);c["trades"]+=1;c["pnl"]+=x["pnl"];c["wins"]+=x["pnl"]>0
    for x in candidates:cell(x["t"])["candidates"]+=1
    research=[{"id":s,"name":STRATEGIES[s]["name"],**research_stats([x for x in candidates if x["strategy"]==s])} for s in keys]
    reasons=[{"reason":r,**research_stats([x for x in candidates if x["reason"]==r])} for r in ("entered","ema_block","busy","no_balance","execution_block")]
    return dict(days=days,scope=scope,source=source,started=started,cutoff=cutoff,anchor=anchor,timezone=tz,
                strategies=st,coins=coins,regimes=regimes,heatmap=heat,research=research,reasons=reasons,
                trades=len(trades),candidates=len(candidates),regime_definition="4H close / EMA200 ±1%",horizons=list(HORIZONS))
