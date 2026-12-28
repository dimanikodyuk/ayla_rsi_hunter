"""Low-overhead autonomous maintenance; no real trading or external dependencies."""
import json,os,re,shutil,sqlite3,threading,time,urllib.request
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path

MIB=1024*1024

def cpu_times():
    try:
        v=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(v),v[3]+v[4]
    except (OSError,ValueError,IndexError):return None

def resources(path):
    out={"ts":int(time.time()*1000),"cpu_count":os.cpu_count(),"load_1m":None,"cpu_busy_pct":None,"ram_total_mib":None,
         "ram_available_mib":None,"process_rss_mib":None,"temperature_c":None,
         "disk_free_gib":None,"disk_total_gib":None}
    try:out["load_1m"]=round(os.getloadavg()[0],2)
    except (AttributeError,OSError):pass
    try:
        values={k:float(v.strip().split()[0])/1024 for k,v in
                (line.split(":",1) for line in Path("/proc/meminfo").read_text().splitlines())}
        out.update(ram_total_mib=round(values["MemTotal"]),ram_available_mib=round(values["MemAvailable"]))
    except (OSError,ValueError,KeyError,IndexError):pass
    try:
        match=re.search(r"^VmRSS:\s+(\d+) kB",Path("/proc/self/status").read_text(),re.M)
        if match:out["process_rss_mib"]=round(int(match[1])/1024,1)
    except OSError:pass
    try:
        t=float(Path("/sys/class/thermal/thermal_zone0/temp").read_text())/1000
        if -20<t<150:out["temperature_c"]=round(t,1)
    except (OSError,ValueError):pass
    try:
        d=shutil.disk_usage(Path(path).parent)
        out.update(disk_free_gib=round(d.free/1024**3,2),disk_total_gib=round(d.total/1024**3,2))
    except OSError:pass
    return out

def utc_day():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")

def atomic_json(path,value):
    tmp=path.with_suffix(path.suffix+".tmp")
    try:
        with tmp.open("w",encoding="utf-8") as f:
            json.dump(value,f,ensure_ascii=False,allow_nan=False,indent=2)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

class Autonomous:
    def __init__(self,app):
        self.app=app;self.store=app.store;self.scanner=app.scanner;self.mode=app.mode
        self.folder=self.store.path.parent/"autonomous"/self.store.path.name
        self.backup_dir=self.folder/"backups";self.report_dir=self.folder/"reports"
        self.lock=threading.Lock();self.stop=threading.Event();self.thread=None;self.watch=None
        self.res=resources(self.store.path);self._cpu=cpu_times();self.error=None
        self.last_backup=next((p.name for p in sorted(self.backup_dir.glob("????-??-??.sqlite3"),reverse=True) if p.is_file() and not p.is_symlink()),None)
        self.last_report=next((p.name for p in sorted(self.report_dir.glob("????-??-??.json"),reverse=True) if p.is_file() and not p.is_symlink()),None)
        self.telegram_token=os.environ.get("AYLA_TELEGRAM_BOT_TOKEN","")
        self.telegram_chat=os.environ.get("AYLA_TELEGRAM_CHAT_ID","")
        self.telegram_enabled=bool(self.telegram_token and self.telegram_chat and self.mode=="live")
        self.telegram_status="configured" if self.telegram_enabled else "disabled"
        self._bad_since=None;self._alert_sent=False;self._last_notify_attempt=0.
        self._next_daily_retry=0.
        self.watchdog_timeout=max(900,2*int(app.config["scan_seconds"])+120)
    def snapshot(self):
        with self.lock:
            return {"enabled":self.mode=="live","resources":dict(self.res),"backup":self.last_backup,
                    "report":self.last_report,"maintenance_error":self.error,"backup_keep":7,"report_keep":14,
                    "watchdog_timeout_s":self.watchdog_timeout,"telegram":self.telegram_status}
    def start(self):
        if self.mode!="live":return
        self.thread=threading.Thread(target=self._loop,daemon=True,name="autonomous-maintenance");self.thread.start()
        self.watch=threading.Thread(target=self._watchdog,daemon=True,name="scanner-watchdog");self.watch.start()
    def close(self):
        self.stop.set()
        # No long blocking shutdown. Atomic temp files are not advertised as finished.
        for t in (self.thread,self.watch):
            if t:t.join(timeout=2)
    def watchdog_fault(self):
        if self.scanner.stop_event.is_set() or self.scanner.paused:return None
        t=self.scanner.thread
        if t is not None and not t.is_alive():return "Потік сканера завершився несподівано"
        if time.monotonic()-self.scanner.heartbeat>self.watchdog_timeout:return "Сканер не подає heartbeat"
        return None
    def _watchdog(self):
        while not self.stop.wait(10):
            fault=self.watchdog_fault()
            if fault and not self.stop.is_set():
                # SQLite transactions are atomic; service Restart=on-failure restarts process.
                # Never attempt another scanner while the original thread may still be running.
                print("AYLA WATCHDOG:",fault,flush=True)
                os._exit(75)
    @staticmethod
    def _rotate(folder,pattern,keep):
        files=sorted((p for p in folder.glob(pattern) if p.is_file() and not p.is_symlink()),reverse=True)
        for p in files[keep:]:p.unlink()
    def _backup(self,path):
        # Only writes to the dedicated auto-backup directory. Manual/migration backups untouched.
        free=shutil.disk_usage(path.parent).free
        size=sum(p.stat().st_size for p in (self.store.path,Path(str(self.store.path)+"-wal")) if p.exists())
        if free<max(64*MIB,2*size):raise RuntimeError("Замало вільного місця для резервної копії")
        tmp=path.with_suffix(".sqlite3.tmp")
        tmp.unlink(missing_ok=True)
        try:
            with closing(self.store.connect()) as src,closing(sqlite3.connect(tmp,timeout=20)) as dst:
                src.backup(dst,pages=128,sleep=.05)
                if dst.execute("PRAGMA quick_check(1)").fetchone()[0]!="ok":raise RuntimeError("Резервна копія не пройшла quick_check")
                dst.execute("PRAGMA journal_mode=DELETE");dst.commit()
            os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)
    def daily(self,day=None):
        day=day or utc_day()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day):raise ValueError("Невірна дата")
        self.backup_dir.mkdir(parents=True,exist_ok=True);self.report_dir.mkdir(parents=True,exist_ok=True)
        bp=self.backup_dir/(day+".sqlite3");rp=self.report_dir/(day+".json")
        if not bp.exists():self._backup(bp)
        with self.lock:self.last_backup=bp.name
        if not rp.exists():
            report=self.app.diagnostics()
            report["report_utc_day"]=day
            atomic_json(rp,report)
        with self.lock:self.last_report=rp.name;self.error=None
        self._rotate(self.backup_dir,"????-??-??.sqlite3",7);self._rotate(self.report_dir,"????-??-??.json",14)
        return bp,rp
    def report_file(self,day=None):
        # No arbitrary path, no database download. Most recent generated report.
        if not self.report_dir.is_dir():return None
        candidates=sorted(self.report_dir.glob("????-??-??.json"),reverse=True)
        return next((p for p in candidates if p.is_file() and not p.is_symlink()),None)
    def _send(self,text):
        if not self.telegram_enabled:return False
        try:
            req=urllib.request.Request("https://api.telegram.org/bot"+self.telegram_token+"/sendMessage",
                data=json.dumps({"chat_id":self.telegram_chat,"text":text[:3500]}).encode(),
                headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=8) as r:ok=bool(json.load(r).get("ok"))
            with self.lock:self.telegram_status="ok" if ok else "error"
            return ok
        except Exception:
            # Never print exception URLs, tokens or chat IDs.
            with self.lock:self.telegram_status="error"
            return False
    def _notifications(self,day):
        if not self.telegram_enabled:return
        now=time.monotonic();snap=self.scanner.snapshot()
        issues=[]
        if not snap["paused"] and (snap["status"] in ("error","degraded") or snap["heartbeat_age"]>self.watchdog_timeout/2):issues.append("сканер")
        r=self.res
        if r.get("disk_free_gib") is not None and r["disk_free_gib"]<.25:issues.append("мало місця на диску")
        if r.get("ram_available_mib") is not None and r["ram_available_mib"]<100:issues.append("мало доступної RAM")
        if r.get("temperature_c") is not None and r["temperature_c"]>=80:issues.append("висока температура")
        if self.error:issues.append("обслуговування БД")
        bad=bool(issues)
        if bad:
            if self._bad_since is None:self._bad_since=now
        else:self._bad_since=None
        if now-self._last_notify_attempt<300:return
        prior=self.store.meta("telegram_incident",False)
        if bad and self._bad_since is not None and now-self._bad_since>=300 and not prior:
            self._last_notify_attempt=now
            if self._send("Ayla RSI Hunter: тривала проблема — "+", ".join(issues)+". Перевірте діагностику RPi4."):
                self.store.set_meta("telegram_incident",True)
        elif not bad and prior and snap["status"] in ("ready","paused"):
            self._last_notify_attempt=now
            if self._send("Ayla RSI Hunter: критичний стан минув."):self.store.set_meta("telegram_incident",False)
        elif self.last_report==day+".json" and self.store.meta("telegram_report_day")!=day:
            self._last_notify_attempt=now
            st=self.store.state()
            msg="Ayla RSI Hunter • щоденний paper-звіт UTC "+day+"\n"+"\n".join(
                f"{x['name']}: PnL {x['pnl']:+.2f} USDT | угод {x['trades']}" for x in st["strategies"])
            if self._send(msg):self.store.set_meta("telegram_report_day",day)
    def _loop(self):
        while not self.stop.is_set():
            r=resources(self.store.path);current=cpu_times()
            if current and self._cpu:
                total=current[0]-self._cpu[0];idle=current[1]-self._cpu[1]
                if total>0 and 0<=idle<=total:r["cpu_busy_pct"]=round(100*(1-idle/total),1)
            self._cpu=current
            with self.lock:self.res=r
            day=utc_day()
            if (self.last_report!=day+".json" or self.last_backup!=day+".sqlite3" or not (self.report_dir/(day+".json")).is_file() or not (self.backup_dir/(day+".sqlite3")).is_file()) and time.monotonic()>=self._next_daily_retry:
                try:self.daily(day)
                except Exception as e:
                    with self.lock:self.error=str(e)[:240]
                    self._next_daily_retry=time.monotonic()+300
            try:self._notifications(day)
            except Exception:
                with self.lock:self.telegram_status="error" if self.telegram_enabled else "disabled"
            self.stop.wait(30)
