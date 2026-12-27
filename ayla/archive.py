import csv,gzip,json
from pathlib import Path
from .engine import Bar,STEP

def manifest(root):
    return json.loads((Path(root)/"manifest.json").read_text(encoding="utf-8"))

def bars(root,symbol):
    with gzip.open(Path(root)/(symbol+".csv.gz"),"rt",encoding="ascii",newline="") as f:
        r=csv.reader(f)
        if next(r)!=["t","o","h","l","c","mo","mh","ml","mc","funding"]:raise ValueError("Невідома схема архіву")
        last=None
        for row in r:
            b=Bar(int(row[0]),*map(float,row[1:]))
            if last is not None and b.t!=last+STEP:raise ValueError("Розрив архіву "+symbol)
            last=b.t
            yield b
