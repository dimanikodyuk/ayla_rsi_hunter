import time,threading,concurrent.futures
from datetime import datetime,timezone
from . import archive
from .research import regime,make_candidate,observe
from .engine import STEP,HOUR,FOUR,STRATEGIES,new_indicators,signal,feed,step,evaluate_entry

class Scanner:
    def __init__(self,store,market,config,risk,archive_root,mode="live"):
        self.store=store;self.market=market;self.cfg=config;self.risk=risk;self.archive_root=archive_root;self.mode=mode
        self.cycle_lock=threading.Lock();self.chart_attempts={}
        self.lock=threading.RLock();self.stop_event=threading.Event();self.wake=threading.Event()
        self.paused=bool(store.meta("paused",False)) if mode=="live" else False
        self.thread=None;self.status="paused" if self.paused else ("offline" if mode=="offline" else "starting")
        self.symbol_state={s:{"status":"waiting"} for s in store.symbols};self.error_cache={};self.last_scan=None;self.last_duration=None;self.last_error=None
        self.server_time=None;self.target_end=None;self.scan_count=0;self.started=time.time();self.last_prune=0;self.heartbeat=time.monotonic()
    def start(self):
        if self.mode!="offline":
            self.thread=threading.Thread(target=self._loop if self.mode=="live" else self._demo,daemon=True,name="paper-scanner")
            self.thread.start()
    def close(self):
        self.stop_event.set();self.wake.set()
        if self.thread:self.thread.join(timeout=35)
    def control(self,action):
        if self.mode!="live":raise ValueError("Керування сканером доступне тільки в live paper")
        if action=="pause":
            self.store.set_meta("paused",True)
            with self.lock:self.paused=True
        elif action=="resume":
            self.store.set_meta("paused",False)
            with self.lock:self.paused=False
        elif action=="scan":
            if self.paused:raise ValueError("Спочатку відновіть сканування")
        else:raise ValueError("Невідома дія")
        self.wake.set()
    def reset_paper(self,capital):
        if self.mode=="demo":raise ValueError("Скидання доступне лише для основного paper-рахунку")
        if not self.cycle_lock.acquire(blocking=False):raise RuntimeError("Триває цикл сканування. Спробуйте ще раз за кілька секунд.")
        try:
            result=self.store.reset_paper(capital)
            with self.lock:
                self.symbol_state={s:{"status":"waiting"} for s in self.store.symbols}
                self.status="paused" if self.paused else ("offline" if self.mode=="offline" else "starting")
                self.last_error=None;self.chart_attempts.clear();self.error_cache.clear()
            self.wake.set()
            return result
        finally:self.cycle_lock.release()
    @staticmethod
    def chart_row(b,ind,reconstructed=False):
        return (b.t,b.o,b.h,b.l,b.c,ind["h1"]["rsi"],ind["h4"]["ema"],int(reconstructed))
    def _seed_chart(self,sym,row):
        # A one-time migration for old v1.0 DBs. Never modify trading state.
        if self.store.has_chart(sym):return
        now=time.monotonic()
        if now-self.chart_attempts.get(sym,-1e9)<300:return
        self.chart_attempts[sym]=now
        end=row["cursor"]+STEP;start=end//FOUR*FOUR-self.cfg["warmup_4h_bars"]*FOUR
        bars=self.market.bars(sym,start,end,warmup=True)
        ind=new_indicators();points=[]
        for b in bars:
            feed(ind,b)
            if b.t>=end-14*86400000:
                points.append(self.chart_row(b,row["indicator"] if b.t==row["cursor"] else ind,b.t!=row["cursor"]))
        self.store.seed_chart(sym,row["cursor"],points)
    def snapshot(self):
        with self.lock:
            return dict(mode=self.mode,status=self.status,paused=self.paused,scan_count=self.scan_count,
                        last_scan=self.last_scan,last_duration=self.last_duration,last_error=self.last_error,
                        server_time=self.server_time,target_end=self.target_end,
                        symbols={k:dict(v) for k,v in self.symbol_state.items()},uptime=int(time.time()-self.started),
                        endpoint=self.market.active,requests=self.market.requests,api_errors=self.market.errors,heartbeat_age=round(time.monotonic()-self.heartbeat,1))
    def mark(self,sym,status,**kw):
        with self.lock:self.symbol_state[sym]={"status":status,**kw};self.heartbeat=time.monotonic()
    def _process(self,symbol,row,accounts,bars,target,source_override=None):
        if not bars:return
        ind=row["indicator"];expected=row["cursor"];trades=[];signals=[];samples=[];candles=[];decisions={}
        price=row["price"];mark=row["mark"];cursor=expected
        pending={(x["strategy"],x["t"]):x for x in self.store.pending_research(symbol)}
        changed={};lab_start=self.store.meta("lab_started",0)
        for b in bars:
            if self.stop_event.is_set():break
            if b.t!=cursor+STEP:raise ValueError("Пропуск свічки: обробка зупинена")
            sig=signal(ind,b.t);market_regime=regime(ind)
            source=source_override or ("live" if b.t==target-STEP else "catchup")
            for s in STRATEGIES:
                a=accounts[s]
                if b.t<a.get("active_from",0):continue
                had_position=a["position"] is not None
                old_position_regime=(a["position"] or {}).get("regime","unknown")
                closed,opened=step(a,s,symbol,b,sig,self.risk,source)
                for x in closed:
                    x["regime"]=market_regime if x["entry_t"]==b.t else old_position_regime
                for x in opened:x["regime"]=market_regime
                if opened and a["position"] is not None:a["position"]["regime"]=market_regime
                trades.extend(closed);signals.extend(opened)
                if b.t%HOUR==0:
                    side,reason=evaluate_entry(s,sig)
                    if opened:reason="entered"
                    elif reason=="eligible":
                        reason="busy" if had_position else "no_balance" if a["balance"]<=0.0001 else "execution_block"
                    counts,_=decisions.get(s,({},None))
                    counts[reason]=counts.get(reason,0)+1
                    key="source_"+source;counts[key]=counts.get(key,0)+1
                    decisions[s]=(counts,dict(t=b.t,rsi=sig[0],prior_rsi=sig[1],trend=sig[2],side=side,reason=reason,source=source))
                    if side and b.t>=lab_start:
                        candidate=make_candidate(s,symbol,b,side,reason,source,market_regime)
                        pending[(s,b.t)]=candidate;changed[(s,b.t)]=candidate
            for key,c in list(pending.items()):
                if observe(c,b,source):changed[key]=c
                if c["r24"] is not None:pending.pop(key)
            if b.t%HOUR==0:self.heartbeat=time.monotonic()
            feed(ind,b);cursor=b.t;price=b.c;mark=b.mc
            candles.append(self.chart_row(b,ind))
            if (b.t+STEP)%HOUR==0:
                for s,a in accounts.items():
                    if b.t>=a.get("active_from",0):samples.append((s,symbol,b.t+STEP,a["equity"]))
        if cursor>expected:
            self.store.commit(symbol,expected,cursor,ind,price,mark,accounts,trades,signals,samples,candles,[(s,*v) for s,v in decisions.items()],changed.values())
        return cursor
    def _warmup(self,sym,target,accounts):
        self.mark(sym,"warming",detail="Завантаження історії RSI/EMA200")
        start=target//FOUR*FOUR-self.cfg["warmup_4h_bars"]*FOUR
        bars=self.market.bars(sym,start,target,warmup=True)
        if not bars or len(bars)!=(target-start)//STEP:raise ValueError("Неповний warm-up")
        ind=new_indicators();candles=[]
        for b in bars:
            feed(ind,b)
            if b.t>=target-14*86400000:candles.append(self.chart_row(b,ind))
        if ind["h4"]["ema"] is None:raise ValueError("Недостатньо 4H свічок EMA200")
        if not self.stop_event.is_set():
            last=bars[-1];self.store.commit(sym,None,last.t,ind,last.c,last.mc,accounts,[],[],[],candles)
            self.store.event("info",f"{sym}: warm-up {len(bars)} свічок. Paper стартує з наступної закритої свічки.")
        self.mark(sym,"ready",cursor=target-STEP,pending=0)
    def _symbol(self,sym,target):
        try:
            row,a=self.store.read_symbol(sym)
            if row is None:
                self._warmup(sym,target,a);return
            try:self._seed_chart(sym,row)
            except Exception as e:self.store.event("warn",f"{sym}: історія графіка: {str(e)[:250]}")
            start=row["cursor"]+STEP
            if start>=target:
                self.mark(sym,"ready",cursor=row["cursor"],pending=0);return
            end=min(target,start+1000*STEP)
            self.mark(sym,"syncing",cursor=row["cursor"],pending=(target-start)//STEP)
            bars=self.market.bars(sym,start,end)
            if len(bars)!=(end-start)//STEP:raise ValueError("Неповні нові свічки")
            cursor=self._process(sym,row,a,bars,target)
            pending=max(0,(target-(cursor+STEP))//STEP)
            self.mark(sym,"catchup" if pending else "ready",cursor=cursor,pending=pending)
        except Exception as e:
            msg=str(e)[:450]
            try:
                with self.lock:
                    prior=self.error_cache.get(sym)
                    emit=not prior or prior[0]!=msg or time.time()-prior[1]>300
                    if emit:self.error_cache[sym]=(msg,time.time())
                if emit:self.store.event("error",f"{sym}: {msg}")
            except Exception:pass
            self.mark(sym,"error",error=msg)
    def _loop(self):
        self.store.event("info","Live paper scanner запущений. Реальні ордери відсутні.")
        failures=0
        while not self.stop_event.is_set():
            if self.paused:
                with self.lock:self.status="paused"
                self.wake.wait(2);self.wake.clear();continue
            self.cycle_lock.acquire()
            t0=time.monotonic()
            with self.lock:self.status="scanning";self.last_error=None;self.heartbeat=time.monotonic()
            try:
                now=self.market.now();target=((now-10_000)//STEP)*STEP
                with self.lock:self.server_time=now;self.target_end=target
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                    list(ex.map(lambda sym:self._symbol(sym,target),self.store.symbols))
                with self.lock:
                    errors=sum(v["status"]=="error" for v in self.symbol_state.values())
                    pending=sum(v.get("pending",0) for v in self.symbol_state.values())
                    self.status="degraded" if errors else ("catchup" if pending else "ready")
                    if errors:self.last_error=f"Не вдалося оновити {errors} монет(и)"
                if time.time()-self.last_prune>86400:
                    self.store.prune(self.cfg["history_retention_days"]);self.last_prune=time.time()
            except Exception as e:
                msg=str(e)[:500]
                with self.lock:self.status="error";self.last_error=msg
                try:self.store.event("error",msg)
                except Exception:pass
            finally:
                with self.lock:self.last_scan=int(time.time()*1000);self.last_duration=round(time.monotonic()-t0,3);self.scan_count+=1;self.heartbeat=time.monotonic()
                self.cycle_lock.release()
            failures=failures+1 if self.status=="error" else 0
            delay=3 if self.status=="catchup" else max(self.cfg["scan_seconds"],min(300,15*2**min(failures,5))) if failures else self.cfg["scan_seconds"]
            self.wake.wait(delay);self.wake.clear()
        with self.lock:self.status="stopped"
    def _demo(self):
        # Replay archived data; never touches live DB or network.
        begin=int(datetime(2026,10,1,tzinfo=timezone.utc).timestamp()*1000)
        end=int(datetime(2026,12,25,tzinfo=timezone.utc).timestamp()*1000)
        with self.lock:self.status="demo_running";self.target_end=end
        try:
            for sym in self.store.symbols:
                if self.stop_event.is_set():return
                row,a=self.store.read_symbol(sym);ind=new_indicators() if row is None else None
                buf=[]
                self.mark(sym,"warming" if row is None else "syncing")
                for b in archive.bars(self.archive_root,sym):
                    if self.stop_event.is_set():return
                    if b.t>=end:break
                    if row is None and b.t<begin:
                        feed(ind,b);continue
                    if row is None:
                        # Archive data is contiguous; prior candle's close is the latest indicator close at this boundary.
                        cursor=b.t-STEP
                        price=ind["h1"]["close"]
                        self.store.commit(sym,None,cursor,ind,price,price,a,[],[],[])
                        row,a=self.store.read_symbol(sym)
                    if b.t<=row["cursor"]:continue
                    buf.append(b)
                    if len(buf)>=1000:
                        self._process(sym,row,a,buf,end,"demo");row,a=self.store.read_symbol(sym);buf=[]
                if buf:self._process(sym,row,a,buf,end,"demo")
                row,_=self.store.read_symbol(sym)
                self.mark(sym,"ready",cursor=row["cursor"],pending=0)
            with self.lock:self.status="demo_done";self.last_scan=int(time.time()*1000);self.scan_count+=1
            self.store.event("info","Демо: історичне відтворення Q4 2026 завершено, доступ до біржі не використовувався.")
        except Exception as e:
            with self.lock:self.status="error";self.last_error=str(e)
            self.store.event("error",str(e))
