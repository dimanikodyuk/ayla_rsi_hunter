import sqlite3,json,time,uuid
from pathlib import Path
from .engine import STRATEGIES,BASE_STRATEGIES,make_account,summarize,STEP,HOUR,FOUR
from .research import regime

def dump(value):return json.dumps(value,separators=(",",":"),ensure_ascii=False,allow_nan=False)
def load(value):return json.loads(value)

REASONS=("not_ready","no_cross","ema_block","busy","no_balance","execution_block","entered")


class Store:
    def __init__(self,path,symbols,capital,risk_profile,keep_existing_capital=False,historical=False):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.symbols=list(symbols);self.capital=float(capital)
        cfg={"symbols":self.symbols,"capital":capital,"risk":risk_profile,"strategies":STRATEGIES}
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
              CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS market(symbol TEXT PRIMARY KEY,cursor INTEGER NOT NULL,indicator TEXT NOT NULL,price REAL NOT NULL,mark REAL NOT NULL,updated INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS accounts(strategy TEXT NOT NULL,symbol TEXT NOT NULL,state TEXT NOT NULL,PRIMARY KEY(strategy,symbol));
              CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, strategy TEXT NOT NULL,symbol TEXT NOT NULL,entry_t INTEGER NOT NULL,exit_t INTEGER NOT NULL,pnl REAL NOT NULL,data TEXT NOT NULL, UNIQUE(strategy,symbol,entry_t,exit_t));
              CREATE INDEX IF NOT EXISTS trades_time ON trades(exit_t DESC);
              CREATE INDEX IF NOT EXISTS trades_entry ON trades(entry_t);
              CREATE TABLE IF NOT EXISTS signals(id INTEGER PRIMARY KEY,strategy TEXT NOT NULL,symbol TEXT NOT NULL,t INTEGER NOT NULL,data TEXT NOT NULL,UNIQUE(strategy,symbol,t));
              CREATE INDEX IF NOT EXISTS signals_time ON signals(t DESC);
              CREATE TABLE IF NOT EXISTS samples(strategy TEXT NOT NULL,symbol TEXT NOT NULL,t INTEGER NOT NULL,equity REAL NOT NULL,PRIMARY KEY(strategy,symbol,t));
              CREATE INDEX IF NOT EXISTS sample_time ON samples(t);
              CREATE TABLE IF NOT EXISTS candles(symbol TEXT NOT NULL,t INTEGER NOT NULL,o REAL NOT NULL,h REAL NOT NULL,l REAL NOT NULL,c REAL NOT NULL,rsi REAL,ema REAL,reconstructed INTEGER NOT NULL,PRIMARY KEY(symbol,t));
              CREATE TABLE IF NOT EXISTS decisions(strategy TEXT NOT NULL,symbol TEXT NOT NULL,counters TEXT NOT NULL,last TEXT NOT NULL,
                  PRIMARY KEY(strategy,symbol));
              CREATE TABLE IF NOT EXISTS research(strategy TEXT NOT NULL,symbol TEXT NOT NULL,t INTEGER NOT NULL,done INTEGER NOT NULL,data TEXT NOT NULL,
                  PRIMARY KEY(strategy,symbol,t));
              CREATE INDEX IF NOT EXISTS research_time ON research(t);
              CREATE INDEX IF NOT EXISTS research_pending ON research(symbol,done,t);
              CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,t INTEGER NOT NULL,level TEXT NOT NULL,message TEXT NOT NULL);
            """)
            row=c.execute("SELECT v FROM meta WHERE k='config'").fetchone()
            old=load(row[0]) if row else None
            migration=False
            if old:
                # Only the EXACT v1.0/v1.1 strategy definitions are accepted for expansion.
                old_spec=old.get("strategies")
                if old_spec==BASE_STRATEGIES:
                    migration=True
                elif old_spec!=STRATEGIES:
                    raise RuntimeError("Невідома версія стратегій у БД; створіть резервну копію перед оновленням.")
                check={**old,"strategies":STRATEGIES}
                if keep_existing_capital:check["capital"]=capital
                if check!=cfg:
                    raise RuntimeError("Налаштування paper-рахунку змінились. Зупиніть програму і використайте нову БД. Старі результати не змішуються.")
                capital=float(old["capital"]);self.capital=capital;cfg["capital"]=capital
            backup=None
            if migration:
                # Backup includes any WAL data and keeps the original account/trade history.
                folder=self.path.parent/"paper_backups";folder.mkdir(exist_ok=True)
                backup=folder/(self.path.stem+"-pre-v12-"+str(int(time.time()*1000))+"-"+uuid.uuid4().hex[:8]+".sqlite3")
                try:
                    with sqlite3.connect(backup) as dst:c.backup(dst)
                except Exception:
                    backup.unlink(missing_ok=True);raise
            c.execute("BEGIN IMMEDIATE")
            now=int(time.time()*1000)
            if not row:
                c.execute("INSERT INTO meta VALUES('config',?)",(dump(cfg),))
                c.execute("INSERT INTO meta VALUES('paper_started',?)",(dump(now),))
            if migration:
                prev=c.execute("SELECT v FROM meta WHERE k='paper_started'").fetchone()
                cursor=c.execute("SELECT MAX(cursor) FROM market").fetchone()[0]
                # Never retroactively create entries before the upgrade in live mode.
                # Historical demo can continue from its own saved replay cursor.
                earliest=((now+STEP-1)//STEP)*STEP
                started=(cursor+STEP if cursor is not None else now) if historical else max(earliest,(cursor+STEP if cursor is not None else 0))
                profile_start={s:(load(prev[0]) if prev else None) if s in BASE_STRATEGIES else started for s in STRATEGIES}
                c.execute("UPDATE meta SET v=? WHERE k='config'",(dump(cfg),))
                for k,v in (("profile_started",profile_start),("comparison_started",started),("migration_backup",backup.name)):
                    c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",(k,dump(v)))
                c.execute("INSERT INTO events(t,level,message) VALUES(?,?,?)",(now,"info","v1.2: додано 6 незалежних профілів, старі рахунки збережено. Копія: "+backup.name))
            elif not row:
                for k,v in (("profile_started",{s:now for s in STRATEGIES}),("comparison_started",now)):
                    c.execute("INSERT INTO meta VALUES(?,?)",(k,dump(v)))
            if c.execute("SELECT 1 FROM meta WHERE k='lab_started'").fetchone() is None:
                cursor=c.execute("SELECT MAX(cursor) FROM market").fetchone()[0]
                activated=(cursor+STEP if cursor is not None else 0) if historical else max(((now+STEP-1)//STEP)*STEP,cursor+STEP if cursor is not None else 0)
                c.execute("INSERT INTO meta VALUES('lab_started',?)",(dump(activated),))
            for s in STRATEGIES:
                for p in self.symbols:
                    account=make_account(capital/len(self.symbols))
                    if migration and s not in BASE_STRATEGIES:account["active_from"]=started
                    c.execute("INSERT OR IGNORE INTO accounts VALUES(?,?,?)",(s,p,dump(account)))
    def connect(self):
        c=sqlite3.connect(self.path,timeout=20)
        c.row_factory=sqlite3.Row;c.execute("PRAGMA synchronous=FULL");c.execute("PRAGMA busy_timeout=20000")
        return c
    def meta(self,k,default=None):
        with self.connect() as c:
            x=c.execute("SELECT v FROM meta WHERE k=?",(k,)).fetchone()
        return load(x[0]) if x else default
    def set_meta(self,k,v):
        with self.connect() as c:c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",(k,dump(v)))
    def read_symbol(self,symbol):
        with self.connect() as c:
            row=c.execute("SELECT * FROM market WHERE symbol=?",(symbol,)).fetchone()
            a={r["strategy"]:load(r["state"]) for r in c.execute("SELECT strategy,state FROM accounts WHERE symbol=?",(symbol,))}
        return (None if row is None else {**dict(row),"indicator":load(row["indicator"])}),a
    def commit(self,symbol,expected,cursor,ind,price,mark,accounts,trades,signals,samples,candles=(),decisions=(),research=()):
        # Single transaction: persist cursor, accounts, trade journal, samples together.
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT cursor FROM market WHERE symbol=?",(symbol,)).fetchone()
            got=row[0] if row else None
            if got!=expected:raise RuntimeError("Курсор змінився; повторити читання перед обробкою.")
            if cursor is None or (expected is not None and cursor<=expected):raise ValueError("Курсор не просувається")
            c.execute("""INSERT INTO market VALUES(?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET
                cursor=excluded.cursor,indicator=excluded.indicator,price=excluded.price,mark=excluded.mark,updated=excluded.updated""",
                      (symbol,cursor,dump(ind),price,mark,int(time.time()*1000)))
            for s,a in accounts.items():
                c.execute("UPDATE accounts SET state=? WHERE strategy=? AND symbol=?",(dump(a),s,symbol))
            for x in trades:
                c.execute("INSERT INTO trades(strategy,symbol,entry_t,exit_t,pnl,data) VALUES(?,?,?,?,?,?)",
                          (x["strategy"],symbol,x["entry_t"],x["exit_t"],x["pnl"],dump(x)))
            for x in signals:
                c.execute("INSERT INTO signals(strategy,symbol,t,data) VALUES(?,?,?,?)",(x["strategy"],symbol,x["t"],dump(x)))
            if samples:c.executemany("INSERT INTO samples VALUES(?,?,?,?)",samples)
            for ident,delta,last in decisions:
                row=c.execute("SELECT counters FROM decisions WHERE strategy=? AND symbol=?",(ident,symbol)).fetchone()
                counters=load(row[0]) if row else {}
                for k,v in delta.items():counters[k]=counters.get(k,0)+v
                c.execute("""INSERT INTO decisions VALUES(?,?,?,?) ON CONFLICT(strategy,symbol) DO UPDATE SET
                      counters=excluded.counters,last=excluded.last""",(ident,symbol,dump(counters),dump(last)))
            for x in research:
                c.execute("""INSERT INTO research VALUES(?,?,?,?,?) ON CONFLICT(strategy,symbol,t) DO UPDATE SET
                    done=excluded.done,data=excluded.data""",(x["strategy"],symbol,x["t"],int(x["r24"] is not None),dump(x)))
            self._write_candles(c,symbol,cursor,candles)
    def pending_research(self,symbol):
        with self.connect() as c:return [load(r[0]) for r in c.execute("SELECT data FROM research WHERE symbol=? AND done=0 ORDER BY t",(symbol,))]
    def _write_candles(self,c,symbol,cursor,rows):
        if rows:
            c.executemany("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?,?)",((symbol,*r) for r in rows))
            c.execute("DELETE FROM candles WHERE symbol=? AND t<?",(symbol,cursor-14*86400000))
    def has_chart(self,symbol):
        with self.connect() as c:return c.execute("SELECT 1 FROM candles WHERE symbol=? LIMIT 1",(symbol,)).fetchone() is not None
    def seed_chart(self,symbol,cursor,rows):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            got=c.execute("SELECT cursor FROM market WHERE symbol=?",(symbol,)).fetchone()
            if got is None or got[0]!=cursor:raise RuntimeError("Курсор змінився")
            self._write_candles(c,symbol,cursor,rows)
    def chart(self,symbol,interval,limit):
        # All timestamps denote candle open; indicators belong to its close.
        step={"15m":STEP,"1h":HOUR,"4h":FOUR}[interval]
        n=step//STEP
        with self.connect() as c:
            rows=[dict(r) for r in c.execute("SELECT t,o,h,l,c,rsi,ema,reconstructed FROM candles WHERE symbol=? ORDER BY t DESC LIMIT ?",(symbol,(limit+2)*n,))]
        groups={}
        for r in reversed(rows):groups.setdefault(r["t"]//step*step,[]).append(r)
        result=[]
        for t,g in groups.items():
            if len(g)!=n or any(r["t"]!=t+i*STEP for i,r in enumerate(g)):continue
            result.append(dict(t=t,o=g[0]["o"],h=max(r["h"] for r in g),l=min(r["l"] for r in g),c=g[-1]["c"],
                               rsi=g[-1]["rsi"],ema=g[-1]["ema"],reconstructed=any(r["reconstructed"] for r in g)))
        return result[-limit:]
    def reset_paper(self,capital):
        # Called while the scanner cycle is excluded. Online SQLite backup includes WAL.
        now=int(time.time()*1000)
        folder=self.path.parent/"paper_backups";folder.mkdir(exist_ok=True)
        backup=folder/(self.path.stem+"-"+str(now)+"-"+uuid.uuid4().hex[:8]+".sqlite3")
        try:
            with self.connect() as src, sqlite3.connect(backup) as dst:src.backup(dst)
        except Exception:
            backup.unlink(missing_ok=True);raise
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            cfg=load(c.execute("SELECT v FROM meta WHERE k='config'").fetchone()[0])
            cfg["capital"]=capital
            for table in ("trades","signals","samples","market","accounts","decisions","research"):
                c.execute("DELETE FROM "+table)
            for st in STRATEGIES:
                for sym in self.symbols:c.execute("INSERT INTO accounts VALUES(?,?,?)",(st,sym,dump(make_account(capital/len(self.symbols)))))
            for k,v in (("config",cfg),("paper_started",now),("last_paper_backup",backup.name),("profile_started",{s:now for s in STRATEGIES}),("comparison_started",now),("migration_backup",None),("lab_started",((now+STEP-1)//STEP)*STEP)):
                c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",(k,dump(v)))
            c.execute("INSERT INTO events(t,level,message) VALUES(?,?,?)",(now,"info",f"Paper скинуто: {capital:g} USDT / стратегія. Копія: {backup.name}"))
        self.capital=float(capital)
        return {"capital":capital,"started":now,"backup":backup.name}
    def event(self,level,message):
        with self.connect() as c:
            c.execute("INSERT INTO events(t,level,message) VALUES(?,?,?)",(int(time.time()*1000),level,str(message)[:1200]))
            c.execute("DELETE FROM events WHERE id<(SELECT COALESCE(MAX(id),0)-2000 FROM events)")
    def prune(self,days):
        cutoff=int(time.time()*1000)-days*86400000
        with self.connect() as c:
            c.execute("DELETE FROM samples WHERE t<?",(cutoff,))
            c.execute("DELETE FROM signals WHERE t<?",(cutoff,))
            c.execute("DELETE FROM research WHERE done=1 AND t<?",(cutoff,))
    def state(self):
        with self.connect() as c:
            c.execute("BEGIN")
            meta={r["k"]:load(r["v"]) for r in c.execute("SELECT k,v FROM meta WHERE k IN ('paper_started','last_paper_backup','config','profile_started','comparison_started','migration_backup')")}
            ac=[{**load(r["state"]),"strategy":r["strategy"],"symbol":r["symbol"]} for r in c.execute("SELECT * FROM accounts ORDER BY strategy,symbol")]
            markets=[]
            for r in c.execute("SELECT * FROM market ORDER BY symbol"):
                i=load(r["indicator"]);h1=i["h1"];h4=i["h4"]
                trend=0 if h4["ema"] is None else (h4["close"]>h4["ema"])-(h4["close"]<h4["ema"])
                markets.append(dict(symbol=r["symbol"],cursor=r["cursor"],price=r["price"],mark=r["mark"],updated=r["updated"],
                                    rsi=h1["rsi"],prior_rsi=h1["prior_rsi"],regime=regime(i),ema4=h4["ema"],close4=h4["close"],trend=trend,ready=h4["ema"] is not None and h1["rsi"] is not None))
        grouped=[]
        for ident,spec in STRATEGIES.items():
            q=[a for a in ac if a["strategy"]==ident]
            summary=summarize(q);closed=sum(a["gp"]-a["gl"] for a in q)
            grouped.append({"id":ident,**spec,**summary,"started":meta.get("profile_started",{}).get(ident,meta.get("paper_started")),"closed_pnl":closed,"open_pnl":summary["pnl"]-closed,
                            "margin_used":sum(a["position"]["margin"] for a in q if a["position"])})
        positions=[]
        for a in ac:
            p=a["position"]
            if p:positions.append(dict(strategy=a["strategy"],symbol=a["symbol"],equity=a["equity"],balance=a["balance"],unrealized=a["equity"]-a["balance"],position=p))
        return {"strategies":grouped,"markets":markets,"positions":positions,"capital":float(meta["config"]["capital"]),"paper_started":meta.get("paper_started"),"paper_backup":meta.get("last_paper_backup"),"comparison_started":meta.get("comparison_started"),"migration_backup":meta.get("migration_backup"),"accounts":[dict(strategy=a["strategy"],symbol=a["symbol"],balance=a["balance"],equity=a["equity"],pnl=a["equity"]-a["initial"],trades=a["trades"],dd=100*a["dd"]) for a in ac]}
    def trades(self,strategy=None,symbol=None,limit=100,offset=0,family=None):
        where=[];args=[]
        if strategy:where.append("strategy=?");args.append(strategy)
        if family:
            ids=[s for s,p in STRATEGIES.items() if p["family"]==family]
            if not ids:raise ValueError("Невідома родина стратегій")
            where.append("strategy IN ("+",".join("?" for _ in ids)+")");args.extend(ids)
        if symbol:where.append("symbol=?");args.append(symbol)
        clause=(" WHERE "+" AND ".join(where)) if where else ""
        with self.connect() as c:
            count=c.execute("SELECT COUNT(*) FROM trades"+clause,args).fetchone()[0]
            rows=c.execute("SELECT data FROM trades"+clause+" ORDER BY exit_t DESC,id DESC LIMIT ? OFFSET ?",args+[limit,offset]).fetchall()
        return {"total":count,"rows":[load(x[0]) for x in rows]}
    def history(self,days=30):
        # Sum only timestamps where all independent subaccounts have samples.
        with self.connect() as c:
            latest=c.execute("SELECT MAX(t) FROM samples").fetchone()[0]
            if latest is None:return []
            cutoff=latest-days*86400000
            rows=c.execute("""SELECT strategy,t,SUM(equity) AS equity,COUNT(*) AS n FROM samples WHERE t>=?
                GROUP BY strategy,t HAVING COUNT(*)=? ORDER BY t,strategy""",(cutoff,len(self.symbols))).fetchall()
        return [dict(r) for r in rows]
    def entry_diagnostics(self):
        with self.connect() as c:
            rows={(r["strategy"],r["symbol"]):(load(r["counters"]),load(r["last"])) for r in c.execute("SELECT * FROM decisions")}
        profiles=[]
        for ident,spec in STRATEGIES.items():
            coins=[];totals={k:0 for k in REASONS};sources={}
            for sym in self.symbols:
                counters,last=rows.get((ident,sym),({},None))
                counts={k:counters.get(k,0) for k in REASONS}
                for k,v in counts.items():totals[k]+=v
                for k,v in counters.items():
                    if k.startswith("source_"):sources[k[7:]]=sources.get(k[7:],0)+v
                coins.append(dict(symbol=sym,counts=counts,checks=sum(counts.values()),last=last))
            profiles.append(dict(id=ident,**spec,counts=totals,checks=sum(totals.values()),sources=sources,coins=coins))
        return profiles
    def diagnostics(self):
        with self.connect() as c:
            events=[dict(r) for r in c.execute("SELECT t,level,message FROM events ORDER BY id DESC LIMIT 80")]
            counts={k:c.execute("SELECT COUNT(*) FROM "+k).fetchone()[0] for k in ("trades","signals","samples","market","accounts","research")}
            signals=[load(r[0]) for r in c.execute("SELECT data FROM signals ORDER BY t DESC,id DESC LIMIT 60")]
            check=c.execute("PRAGMA quick_check(1)").fetchone()[0]
        size=sum(p.stat().st_size for p in (self.path,Path(str(self.path)+"-wal"),Path(str(self.path)+"-shm")) if p.exists())
        state=self.state()
        return dict(events=events,counts=counts,signals=signals,db_bytes=size,integrity=check,
                    entry_diagnostics=self.entry_diagnostics(),strategies=state["strategies"],markets=state["markets"],
                    accounts=state["accounts"],positions=state["positions"],comparison_started=state["comparison_started"],
                    migration_backup=state["migration_backup"],paper_started=state["paper_started"])
