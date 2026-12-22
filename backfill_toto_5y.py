#!/usr/bin/env python3
"""
Zero-dependency 5-year Singapore Pools TOTO backfill script for SG 4D & TOTO Hub.
Pulls real historical TOTO draws from public GitHub CSV archives, filters the
requested year window (default: 5 years), converts to {date, nums: [6 ints], add: int},
merges & deduplicates safely into toto_results.json, sorts newest-first, and writes atomically.
"""

import argparse
import ast
import csv
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

CSV_SOURCES = [
    "https://raw.githubusercontent.com/playingmeow/SingaporePools/main/toto_prizes.csv",
    "https://raw.githubusercontent.com/foooooooooooooooooooooooooootw/Singapore-Pools-Dataset/main/toto_prizes",
]

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def norm_date(raw: str) -> Optional[str]:
    s = str(raw or "").strip()
    m = re.search(r"(20\d{2}|19\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"\b(20\d{2}|19\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](20\d{2}|19\d{2})\b", s)
    if m:
        a, b, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d, mo = (a, b) if a > 12 else ((b, a) if b > 12 else (a, b))
        return f"{yr:04d}-{mo:02d}-{d:02d}"
    m = re.search(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*,?\s+(20\d{2}|19\d{2})",
        s, re.I,
    )
    if m:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)[:3].lower()]:02d}-{int(m.group(1)):02d}"
    return None


def download_csv(timeout: int = 30) -> Tuple[str, str]:
    last_err = None
    for url in CSV_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sg-4d-hub-toto-backfill/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace"), url
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"[warn] {url}: {e}")
            last_err = e
    raise RuntimeError(f"All TOTO CSV sources failed: {last_err}")


def extract_packed_nums(raw: Any) -> List[int]:
    s = str(raw or "").strip()
    if s.startswith("[") and s.endswith("]"):
        try:
            parsed = ast.literal_eval(s)
            if isinstance(parsed, (list, tuple)):
                return [int(re.sub(r"\D", "", str(x))) for x in parsed if re.sub(r"\D", "", str(x))]
        except (ValueError, SyntaxError):
            pass
    return [int(x) for x in re.findall(r"\d+", s)]


def parse_toto_csv(csv_text: str, min_year: int) -> List[Dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        raise ValueError("TOTO CSV has no header row")
    cols = {c.strip().lower(): c for c in reader.fieldnames}
    c_date = next((cols[k] for k in cols if "date" in k), None)
    c_draw = next((cols[k] for k in cols if "draw" in k), None)
    c_add = next((cols[k] for k in cols if "add" in k or "bonus" in k), None)
    num_cols = [cols[k] for k in cols if re.match(r"^(?:win(?:ning)?\s*)?(?:num(?:ber)?|n|ball)?\s*[1-6]$", k)]
    c_packed = next((cols[k] for k in cols if "draw" not in k and ("winning" in k or "number" in k or k in ("nums", "balls"))), None)

    by_iso: Dict[str, Dict[str, Any]] = {}
    for row in reader:
        iso = norm_date(row.get(c_date, "")) if c_date else None
        if not iso or int(iso[:4]) < min_year:
            continue
        nums: List[int] = []
        add_val: Optional[int] = None
        if len(num_cols) >= 6:
            for nc in num_cols[:6]:
                digits = re.sub(r"\D", "", str(row.get(nc, "")))
                if digits:
                    nums.append(int(digits))
        elif c_packed:
            packed = extract_packed_nums(row.get(c_packed, ""))
            nums = packed[:6]
            if len(packed) >= 7:
                add_val = packed[6]
        if c_add:
            ad = re.sub(r"\D", "", str(row.get(c_add, "")))
            if ad:
                add_val = int(ad)
        if len(nums) != 6 or len(set(nums)) != 6 or any(n < 1 or n > 49 for n in nums):
            continue
        if add_val is not None and (add_val < 1 or add_val > 49 or add_val in nums):
            continue
        dn = re.sub(r"\D", "", str(row.get(c_draw, ""))) if c_draw else ""
        label = f"{iso} (Draw {dn})" if dn else iso
        by_iso[iso] = {"date": label, "iso": iso, "nums": sorted(nums), "add": add_val}

    draws = list(by_iso.values())
    draws.sort(key=lambda x: x["iso"], reverse=True)
    return draws


def merge_toto(path: str, draws: List[Dict[str, Any]], dry_run: bool) -> int:
    existing: List[Dict[str, Any]] = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    seen = {norm_date(str(r.get("date", ""))) for r in existing}
    seen.discard(None)
    added = 0
    for d in draws:
        if d["iso"] in seen:
            continue
        seen.add(d["iso"])
        added += 1
        existing.append({"date": d["date"], "nums": d["nums"], "add": d["add"]})
    existing.sort(key=lambda r: norm_date(str(r.get("date", ""))) or "", reverse=True)
    print(f"Found {len(draws)} TOTO draws | Added {added} | Total rows: {len(existing)}")
    if not dry_run and added > 0:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    return added


def run_self_test() -> int:
    sample1 = (
        "draw,date,n1,n2,n3,n4,n5,n6,additional\n"
        "4244,2026-12-17,3,11,19,27,38,44,25\n"
        "3750,2022-01-03,1,8,15,22,30,49,7\n"
        "3200,2019-04-11,2,4,6,8,10,12,14\n"
    )
    out1 = parse_toto_csv(sample1, 2022)
    assert len(out1) == 2 and out1[0]["nums"] == [3, 11, 19, 27, 38, 44] and out1[0]["add"] == 25, out1

    sample2 = (
        'draw_number,number,date\n'
        '1001,"[\'01\', \'12\', \'27\', \'32\', \'35\', \'39\', \'19\']",0001/01/01\n'
        '4244,"[\'03\', \'11\', \'19\', \'27\', \'38\', \'44\', \'25\']",2026/12/17\n'
        '3750,"[\'01\', \'08\', \'15\', \'22\', \'30\', \'49\', \'07\']",2022/01/03\n'
    )
    out2 = parse_toto_csv(sample2, 2022)
    assert len(out2) == 2 and out2[0]["nums"] == [3, 11, 19, 27, 38, 44] and out2[0]["add"] == 25, out2
    assert out2[1]["nums"] == [1, 8, 15, 22, 30, 49] and out2[1]["add"] == 7, out2
    print("TOTO SELF-TEST OK:", out2)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--file", default="toto_results.json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()
    min_year = datetime.now(timezone.utc).year - max(1, args.years) + 1
    txt, url = download_csv()
    print(f"Downloaded {len(txt):,} bytes from {url} | min_year={min_year}")
    draws = parse_toto_csv(txt, min_year)
    if not draws:
        lines = txt.splitlines()
        print("[debug] 0 TOTO draws matched! First 3 lines:", lines[:3])
        print("[debug] Last 3 lines:", lines[-3:])
    merge_toto(args.file, draws, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())