#!/usr/bin/env python3
import argparse, csv, io, json, os, re, sys, urllib.request
from datetime import datetime, timezone

CSV_URLS = [
    "https://raw.githubusercontent.com/playingmeow/SingaporePools/main/4d_prizes.csv",
    "https://raw.githubusercontent.com/foooooooooooooooooooooooooootw/Singapore-Pools-Dataset/main/4d_prizes.csv",
]
MONTHS = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}

def norm_date(raw):
    s = str(raw or "").strip()
    m = re.search(r"(20\d{2}|19\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m: return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"\b(20\d{2}|19\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b", s)
    if m: return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](20\d{2}|19\d{2})\b", s)
    if m:
        a, b, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d, mo = (a, b) if a > 12 else ((b, a) if b > 12 else (a, b))
        return f"{yr:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*,?\s+(20\d{2}|19\d{2})", s, re.I)
    if m: return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)[:3].lower()]:02d}-{int(m.group(1)):02d}"
    m = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2}),?\s+(20\d{2}|19\d{2})", s, re.I)
    if m: return f"{int(m.group(3)):04d}-{MONTHS[m.group(1)[:3].lower()]:02d}-{int(m.group(2)):02d}"
    return None

def pad4(v):
    s = re.sub(r"\D", "", str(v or ""))
    return s.zfill(4) if s and len(s) <= 4 else None

def download():
    for u in CSV_URLS:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "sg-4d-hub/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", errors="replace"), u
        except Exception as e:
            print("[warn]", u, e)
    raise SystemExit("All CSV URLs failed")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--file", default="results.json")
    args = ap.parse_args()
    min_year = datetime.now(timezone.utc).year - max(1, args.years) + 1
    txt, url = download()
    print(f"Downloaded {len(txt):,} bytes from {url} | min_year={min_year}")

    reader = csv.DictReader(io.StringIO(txt))
    cols = {c.strip().lower(): c for c in (reader.fieldnames or [])}
    c_date = next((cols[k] for k in cols if "date" in k), None)
    c_draw = next((cols[k] for k in cols if "draw" in k), None)
    c_num = next((cols[k] for k in cols if k in ("number","num","code")), None)

    grouped = {}
    for row in reader:
        iso = norm_date(row.get(c_date, ""))
        if not iso or int(iso[:4]) < min_year: continue
        code = pad4(row.get(c_num))
        if not code: continue
        dn = re.sub(r"\D", "", str(row.get(c_draw, ""))) if c_draw else ""
        lbl = f"{iso} (#{dn})" if dn else iso
        g = grouped.setdefault(iso, {"date": lbl, "iso": iso, "nums": []})
        if len(g["nums"]) < 3: g["nums"].append(code)

    draws = [v for v in grouped.values() if len(v["nums"]) == 3]
    draws.sort(key=lambda x: x["iso"], reverse=True)
    if not draws:
        print("[debug] 0 draws! First 4 lines:", txt.splitlines()[:4])
        print("[debug] Last 4 lines:", txt.splitlines()[-4:])

    existing = json.load(open(args.file, encoding="utf-8")) if os.path.exists(args.file) else []
    seen = {norm_date(r.get("date","")) for r in existing}
    added = 0
    for d in draws:
        if d["iso"] in seen: continue
        seen.add(d["iso"]); added += 1
        existing.extend([
            {"code": d["nums"][0], "date": d["date"], "tier": "1st"},
            {"code": d["nums"][1], "date": d["date"], "tier": "2nd"},
            {"code": d["nums"][2], "date": d["date"], "tier": "3rd"},
        ])
    existing.sort(key=lambda r: norm_date(r.get("date","")) or "", reverse=True)
    print(f"Found {len(draws)} draws | Added {added} | Total rows: {len(existing)}")
    if added > 0:
        tmp = args.file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2); f.write("\n")
        os.replace(tmp, args.file)

if __name__ == "__main__":
    main()
