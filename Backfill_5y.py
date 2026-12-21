#!/usr/bin/env python3
"""
Zero-dependency 5-year Singapore Pools 4D backfill script for SG 4D & TOTO Hub.
Pulls real historical Top-3 4D prizes from public GitHub CSV archives, filters
the requested year window (default: 5 years, e.g. 2022-2026), converts to the
hub's flat {code, date, tier} schema (or grouped if existing results.json uses
grouped rows), safely merges & deduplicates with existing results.json, sorts
newest-first, and writes atomically.

Usage:
  python3 backfill_5y.py                  # backfill past 5 years into results.json
  python3 backfill_5y.py --years 5        # explicit year window
  python3 backfill_5y.py --dry-run        # preview counts without modifying file
  python3 backfill_5y.py --self-test      # verify CSV parsing & merge offline
"""

import argparse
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
    "https://raw.githubusercontent.com/playingmeow/SingaporePools/main/4d_prizes.csv",
    "https://raw.githubusercontent.com/foooooooooooooooooooooooooootw/Singapore-Pools-Dataset/main/4d_prizes.csv",
]

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def normalize_date(raw: str) -> Optional[str]:
    s = str(raw or "").strip()
    # YYYY-MM-DD or YYYY/MM/DD or YYYY.MM.DD
    m_iso = re.search(r"(20\d{2}|19\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m_iso:
        return f"{int(m_iso.group(1)):04d}-{int(m_iso.group(2)):02d}-{int(m_iso.group(3)):02d}"
    # Compact YYYYMMDD (e.g. 20261220)
    m_compact = re.search(r"\b(20\d{2}|19\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b", s)
    if m_compact:
        return f"{m_compact.group(1)}-{m_compact.group(2)}-{m_compact.group(3)}"
    # DD/MM/YYYY or DD-MM-YYYY
    m_dmy = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](20\d{2}|19\d{2})\b", s)
    if m_dmy:
        a, b, yr = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if a > 12:
            day, mon = a, b
        elif b > 12:
            day, mon = b, a
        else:
            day, mon = a, b
        return f"{yr:04d}-{mon:02d}-{day:02d}"
    # DD Mon YYYY
    m_txt = re.search(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*,?\s+(20\d{2}|19\d{2})",
        s,
        re.IGNORECASE,
    )
    if m_txt:
        return f"{int(m_txt.group(3)):04d}-{MONTHS[m_txt.group(2)[:3].lower()]:02d}-{int(m_txt.group(1)):02d}"
    # Mon DD, YYYY
    m_mdy = re.search(
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2}),?\s+(20\d{2}|19\d{2})",
        s,
        re.IGNORECASE,
    )
    if m_mdy:
        return f"{int(m_mdy.group(3)):04d}-{MONTHS[m_mdy.group(1)[:3].lower()]:02d}-{int(m_mdy.group(2)):02d}"
    return None


def parse_date_key(date_str: str) -> Tuple[int, int, int]:
    norm = normalize_date(date_str)
    if not norm:
        return (0, 0, 0)
    y, m, d = norm.split("-")
    return (int(y), int(m), int(d))


def pad4(val: Any) -> Optional[str]:
    s = re.sub(r"\D", "", str(val or ""))
    if not s or len(s) > 4:
        return None
    return s.zfill(4)


def download_csv(timeout: int = 30) -> Tuple[str, str]:
    last_err = None
    for url in CSV_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sg-4d-hub-backfill/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace"), url
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"[warn] Could not fetch {url}: {e}")
            last_err = e
    raise RuntimeError(f"All CSV sources failed: {last_err}")


def parse_4d_csv(csv_text: str, min_year: int) -> List[Dict[str, str]]:
    """Parse common 4d_prizes.csv layouts into [{date, iso, first, second, third}]."""
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        raise ValueError("CSV has no header row")
    headers = {h.strip().lower(): h for h in reader.fieldnames}

    def pick_col(candidates: List[str]) -> Optional[str]:
        for c in candidates:
            if c in headers:
                return headers[c]
        for low, orig in headers.items():
            if any(c in low for c in candidates):
                return orig
        return None

    col_date = pick_col(["date", "draw_date", "drawdate"])
    col_draw = pick_col(["draw", "draw_no", "drawno", "draw number"])
    col_1st = pick_col(["1st", "first", "prize1"])
    col_2nd = pick_col(["2nd", "second", "prize2"])
    col_3rd = pick_col(["3rd", "third", "prize3"])

    # Long-format fallback: columns like (date, prize/tier, number/code)
    col_tier = pick_col(["prize", "tier", "type"])
    col_num = pick_col(["number", "num", "code", "winning"])

    by_iso: Dict[str, Dict[str, str]] = {}

    if col_date and col_1st and col_2nd and col_3rd:
        for row in reader:
            iso = normalize_date(row.get(col_date, ""))
            if not iso or int(iso[:4]) < min_year:
                continue
            n1, n2, n3 = pad4(row.get(col_1st)), pad4(row.get(col_2nd)), pad4(row.get(col_3rd))
            if not (n1 and n2 and n3):
                continue
            draw_no = re.sub(r"\D", "", str(row.get(col_draw, ""))) if col_draw else ""
            label = f"{iso} (#{draw_no})" if draw_no else iso
            by_iso[iso] = {"date": label, "iso": iso, "first": n1, "second": n2, "third": n3}
    elif col_date and col_tier and col_num:
        for row in reader:
            iso = normalize_date(row.get(col_date, ""))
            if not iso or int(iso[:4]) < min_year:
                continue
            tier_raw = str(row.get(col_tier, "")).strip().lower()
            code = pad4(row.get(col_num))
            if not code:
                continue
            draw_no = re.sub(r"\D", "", str(row.get(col_draw, ""))) if col_draw else ""
            label = f"{iso} (#{draw_no})" if draw_no else iso
            rec = by_iso.setdefault(iso, {"date": label, "iso": iso, "first": "", "second": "", "third": ""})
            if "1st" in tier_raw or tier_raw == "1" or "first" in tier_raw:
                rec["first"] = code
            elif "2nd" in tier_raw or tier_raw == "2" or "second" in tier_raw:
                rec["second"] = code
            elif "3rd" in tier_raw or tier_raw == "3" or "third" in tier_raw:
                rec["third"] = code
        by_iso = {k: v for k, v in by_iso.items() if v["first"] and v["second"] and v["third"]}
    elif col_date and col_num:
        # Format: ['draw_number', 'number', 'date'] — rows grouped per draw, first 3 rows are 1st/2nd/3rd
        grouped: Dict[str, Dict[str, Any]] = {}
        for row in reader:
            iso = normalize_date(row.get(col_date, ""))
            if not iso or int(iso[:4]) < min_year:
                continue
            code = pad4(row.get(col_num))
            if not code:
                continue
            draw_no = re.sub(r"\D", "", str(row.get(col_draw, ""))) if col_draw else ""
            label = f"{iso} (#{draw_no})" if draw_no else iso
            g = grouped.setdefault(iso, {"date": label, "iso": iso, "nums": []})
            if len(g["nums"]) < 3:
                g["nums"].append(code)
        for iso, g in grouped.items():
            if len(g["nums"]) == 3:
                by_iso[iso] = {
                    "date": g["date"],
                    "iso": iso,
                    "first": g["nums"][0],
                    "second": g["nums"][1],
                    "third": g["nums"][2],
                }
    else:
        raise ValueError(f"Unrecognized CSV columns: {reader.fieldnames}")

    draws = list(by_iso.values())
    draws.sort(key=lambda r: r["iso"], reverse=True)
    return draws


def atomic_write_json(path: str, data: List[Dict[str, Any]]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def merge_draws_into_results(path: str, draws: List[Dict[str, str]], dry_run: bool) -> int:
    existing: List[Dict[str, Any]] = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    if not isinstance(existing, list):
        raise ValueError(f"{path} must be a JSON array")

    is_flat = bool(existing) and ("code" in existing[0] and "tier" in existing[0])
    seen_isos = {normalize_date(str(r.get("date", ""))) for r in existing}
    seen_isos.discard(None)

    added_draws = 0
    add_rows: List[Dict[str, Any]] = []
    for d in draws:
        if d["iso"] in seen_isos:
            continue
        seen_isos.add(d["iso"])
        added_draws += 1
        if is_flat or not existing:
            add_rows.extend([
                {"code": d["first"], "date": d["date"], "tier": "1st"},
                {"code": d["second"], "date": d["date"], "tier": "2nd"},
                {"code": d["third"], "date": d["date"], "tier": "3rd"},
            ])
        else:
            add_rows.append({
                "date": d["date"],
                "first": d["first"],
                "second": d["second"],
                "third": d["third"],
            })

    merged = existing + add_rows
    merged.sort(key=lambda r: parse_date_key(str(r.get("date", ""))), reverse=True)
    print(f"Found {len(draws)} draws in CSV window | New draws to add: {added_draws} | Total rows after merge: {len(merged)}")

    if not dry_run and added_draws > 0:
        atomic_write_json(path, merged)
        print(f"Wrote {path} ({len(merged)} rows).")
    return added_draws


def run_self_test() -> int:
    wide_csv = (
        "draw,date,first,second,third\n"
        "5577,2026-12-20,0707,9914,1013\n"
        "5000,2022-01-02,1234,0567,8901\n"
        "4000,2019-06-15,1111,2222,3333\n"
    )
    res_w = parse_4d_csv(wide_csv, 2022)
    assert len(res_w) == 2 and res_w[0]["first"] == "0707" and res_w[1]["second"] == "0567", f"wide fail: {res_w}"

    long_csv = (
        "date,prize,number\n"
        "2026-12-19,1st Prize,6324\n"
        "2026-12-19,2nd Prize,2825\n"
        "2026-12-19,3rd Prize,1999\n"
    )
    res_l = parse_4d_csv(long_csv, 2022)
    assert len(res_l) == 1 and res_l[0]["third"] == "1999", f"long fail: {res_l}"
    order_csv = (
        "draw_number,number,date\n"
        "5577,0707,2026-12-20\n"
        "5577,9914,2026-12-20\n"
        "5577,1013,2026-12-20\n"
        "5577,1648,2026-12-20\n"
    )
    assert normalize_date("20261220") == "2026-12-20"
    assert normalize_date("20-12-2026") == "2026-12-20"
    assert normalize_date("2026/12/20") == "2026-12-20"
    assert normalize_date("Sun, 20 Dec 2026") == "2026-12-20"
    assert normalize_date("Dec 20, 2026") == "2026-12-20"
    res_o = parse_4d_csv(order_csv, 2022)
    assert len(res_o) == 1 and res_o[0]["first"] == "0707" and res_o[0]["second"] == "9914" and res_o[0]["third"] == "1013", f"order fail: {res_o}"
    print("SELF-TEST OK:", res_w, "|", res_l, "|", res_o)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--file", default="results.json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()

    min_year = datetime.now(timezone.utc).year - max(1, args.years) + 1
    csv_text, src_url = download_csv()
    print(f"Downloaded CSV from: {src_url} ({len(csv_text):,} bytes) | min_year={min_year}")
    draws = parse_4d_csv(csv_text, min_year)
    if not draws:
        lines = [ln for ln in csv_text.splitlines()[:5]]
        print("[debug] 0 draws matched — first 5 CSV lines:")
        for ln in lines:
            print("  ", ln)
        print("[debug] last 3 CSV lines:")
        for ln in csv_text.splitlines()[-3:]:
            print("  ", ln)
    merge_draws_into_results(args.file, draws, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())