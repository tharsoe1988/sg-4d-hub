#!/usr/bin/env python3
"""
Zero-dependency Singapore Pools 4D & TOTO auto-fetcher for SG 4D & TOTO Hub.
Safely merges newly published draws into results.json and toto_results.json
without overwriting or corrupting existing archives.

Compatible with validate_json_data.py schemas:
  - results.json:      flat {code, date, tier} OR grouped {date, first, second, third}
  - toto_results.json: {date, nums: [6 ints], add: int}

Usage:
  python3 fetch_sgpools.py                # fetch & merge into ./results.json, ./toto_results.json
  python3 fetch_sgpools.py --dry-run      # fetch & print what would be added
  python3 fetch_sgpools.py --self-test    # verify parser & merge logic offline
"""

import argparse
import html as html_lib
import json
import os
import re
import sys
import urllib.error
import time
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

SG_4D_URLS = [
    "https://www.singaporepools.com.sg/en/product/pages/4d_results.aspx",
    "https://www.singaporepools.com.sg/en/product/sr/Pages/4d_results.aspx",
    "https://www.singaporepools.com.sg/DataFileArchive/Lottery/Output/fourd_result_top_draws_en.html",
]
SG_TOTO_URLS = [
    "https://www.singaporepools.com.sg/en/product/pages/toto_results.aspx",
    "https://www.singaporepools.com.sg/en/product/sr/Pages/toto_results.aspx",
    "https://www.singaporepools.com.sg/DataFileArchive/Lottery/Output/toto_result_top_draws_en.html",
]

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-SG,en;q=0.9",
}


def fetch_html(url: str, timeout: int = 20, retries: int = 3) -> str:
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            if attempt == retries:
                raise
        time.sleep(2 ** (attempt - 1))
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def strip_tags(raw: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", " ", raw, flags=re.IGNORECASE)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_date(raw_date: str) -> Optional[str]:
    s = str(raw_date or "").strip()
    m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"
    m_txt = re.search(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{4})",
        s,
        re.IGNORECASE,
    )
    if m_txt:
        day = int(m_txt.group(1))
        mon = MONTHS[m_txt.group(2)[:3].lower()]
        yr = int(m_txt.group(3))
        return f"{yr:04d}-{mon:02d}-{day:02d}"
    return None


def parse_date_key(date_str: str) -> Tuple[int, int, int]:
    norm = normalize_date(date_str)
    if not norm:
        return (0, 0, 0)
    y, m, d = norm.split("-")
    return (int(y), int(m), int(d))


def parse_4d_top3(page_html: str) -> Optional[Dict[str, str]]:
    """Extract latest 4D Top-3 (date, draw_no, first, second, third) from SG Pools HTML."""
    # Prefer structured table cells if present
    text = strip_tags(page_html)
    m_date = re.search(
        r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        text,
    )
    m_draw = re.search(r"Draw\s*No\.?\s*(\d{4,5})", text, re.IGNORECASE)
    m_1st = re.search(r"1st\s*Prize\s*(\d{4})", text, re.IGNORECASE)
    m_2nd = re.search(r"2nd\s*Prize\s*(\d{4})", text, re.IGNORECASE)
    m_3rd = re.search(r"3rd\s*Prize\s*(\d{4})", text, re.IGNORECASE)

    if not (m_date and m_1st and m_2nd and m_3rd):
        return None

    iso = normalize_date(m_date.group(1))
    if not iso:
        return None

    # Extract Starter (10) and Consolation (10) numbers from the latest draw block
    start_pos = m_date.start()
    tail = text[start_pos:]
    st_nums: List[str] = []
    con_nums: List[str] = []

    m_st = re.search(
        r"Starter\s*Prizes?\s*((?:\d{4}\s*){1,10})",
        tail,
        re.IGNORECASE,
    )
    if m_st:
        st_nums = re.findall(r"\d{4}", m_st.group(1))[:10]

    m_con = re.search(
        r"Consolation\s*Prizes?\s*((?:\d{4}\s*){1,10})",
        tail,
        re.IGNORECASE,
    )
    if m_con:
        con_nums = re.findall(r"\d{4}", m_con.group(1))[:10]

    draw_label = f"{iso} (#{m_draw.group(1)})" if m_draw else iso
    return {
        "date": draw_label,
        "iso": iso,
        "first": m_1st.group(1),
        "second": m_2nd.group(1),
        "third": m_3rd.group(1),
        "st": st_nums,
        "con": con_nums,
    }


def parse_toto_latest(page_html: str) -> Optional[Dict[str, Any]]:
    """Extract latest TOTO draw (date, draw_no, 6 nums, add) from SG Pools HTML."""
    text = strip_tags(page_html)
    m_date = re.search(
        r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        text,
    )
    m_draw = re.search(r"Draw\s*No\.?\s*(\d{4,5})", text, re.IGNORECASE)
    m_win = re.search(
        r"Winning\s*Numbers\s*((?:\d{1,2}\s+){6})",
        text,
        re.IGNORECASE,
    )
    m_add = re.search(r"Additional\s*Number\s*(\d{1,2})", text, re.IGNORECASE)

    if not (m_date and m_win and m_add):
        return None

    iso = normalize_date(m_date.group(1))
    if not iso:
        return None

    nums = [int(x) for x in m_win.group(1).strip().split()]
    add_num = int(m_add.group(1))
    if len(nums) != 6 or len(set(nums)) != 6 or any(n < 1 or n > 49 for n in nums):
        return None
    if add_num < 1 or add_num > 49 or add_num in nums:
        return None

    draw_label = f"{iso} (Draw {m_draw.group(1)})" if m_draw else iso
    return {
        "date": draw_label,
        "iso": iso,
        "nums": sorted(nums),
        "add": add_num,
    }


def atomic_write_json(path: str, data: List[Dict[str, Any]]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def merge_4d_record(path: str, parsed: Dict[str, str], dry_run: bool) -> bool:
    existing: List[Dict[str, Any]] = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    if not isinstance(existing, list):
        raise ValueError(f"{path} is not a JSON array")

    # Detect whether existing file uses flat {code, date, tier} or grouped {date, first, second, third}
    is_flat = bool(existing) and ("code" in existing[0] and "tier" in existing[0])
    iso = parsed["iso"]

    already_exists = any(normalize_date(str(r.get("date", ""))) == iso for r in existing)
    if already_exists:
        print(f"[4D] {iso} already present in {path} — no change.")
        return False

    if is_flat or not existing:
        new_rows = [
            {"code": parsed["first"], "date": parsed["date"], "tier": "1st"},
            {"code": parsed["second"], "date": parsed["date"], "tier": "2nd"},
            {"code": parsed["third"], "date": parsed["date"], "tier": "3rd"},
        ]
    else:
        new_rows = [
            {
                "date": parsed["date"],
                "first": parsed["first"],
                "second": parsed["second"],
                "third": parsed["third"],
            }
        ]

    merged = new_rows + existing
    merged.sort(key=lambda r: parse_date_key(str(r.get("date", ""))), reverse=True)
    print(f"[4D] New draw {parsed['date']}: {parsed['first']} / {parsed['second']} / {parsed['third']}")
    if not dry_run:
        atomic_write_json(path, merged)
        print(f"[4D] Updated {path} ({len(merged)} rows).")
    return True


def merge_4d_full_record(path: str, parsed: Dict[str, Any], dry_run: bool) -> bool:
    """Merge full 23-prize 4D draw (Top-3 + 10 Starter + 10 Consolation) into results_full.json."""
    existing: List[Dict[str, Any]] = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    if not isinstance(existing, list):
        raise ValueError(f"{path} is not a JSON array")

    iso = parsed["iso"]
    st = list(parsed.get("st") or [])[:10]
    con = list(parsed.get("con") or [])[:10]

    for row in existing:
        if normalize_date(str(row.get("iso") or row.get("date", ""))) == iso:
            changed_existing = False
            if len(row.get("st") or []) < 10 and len(st) == 10:
                row["st"] = st
                changed_existing = True
            if len(row.get("con") or []) < 10 and len(con) == 10:
                row["con"] = con
                changed_existing = True
            if not changed_existing:
                print(f"[4D-FULL] {iso} already present in {path} — no change.")
                return False
            print(f"[4D-FULL] Backfilled st/con for {iso} in {path}.")
            if not dry_run:
                atomic_write_json(path, existing)
            return True

    new_row = {
        "date": parsed["date"],
        "iso": iso,
        "first": parsed["first"],
        "second": parsed["second"],
        "third": parsed["third"],
        "st": st,
        "con": con,
    }
    merged = [new_row] + existing
    merged.sort(key=lambda r: parse_date_key(str(r.get("iso") or r.get("date", ""))), reverse=True)
    # Keep last 200 full draws to stay ultra-lightweight for iPhone PWA
    merged = merged[:200]
    print(f"[4D-FULL] New draw {parsed['date']}: Top-3 + st={len(st)} con={len(con)}")
    if not dry_run:
        atomic_write_json(path, merged)
        print(f"[4D-FULL] Updated {path} ({len(merged)} draws).")
    return True


def merge_toto_record(path: str, parsed: Dict[str, Any], dry_run: bool) -> bool:
    existing: List[Dict[str, Any]] = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    if not isinstance(existing, list):
        raise ValueError(f"{path} is not a JSON array")

    iso = parsed["iso"]
    already_exists = any(normalize_date(str(r.get("date", ""))) == iso for r in existing)
    if already_exists:
        print(f"[TOTO] {iso} already present in {path} — no change.")
        return False

    new_row = {
        "date": parsed["date"],
        "nums": parsed["nums"],
        "add": parsed["add"],
    }
    merged = [new_row] + existing
    merged.sort(key=lambda r: parse_date_key(str(r.get("date", ""))), reverse=True)
    print(f"[TOTO] New draw {parsed['date']}: {parsed['nums']} + {parsed['add']}")
    if not dry_run:
        atomic_write_json(path, merged)
        print(f"[TOTO] Updated {path} ({len(merged)} rows).")
    return True


def run_self_test() -> int:
    sample_4d = """
    <html><body>
      <th>Wed, 23 Dec 2026</th><th>Draw No. 5578</th>
      <tr><td>1st Prize</td><td>4821</td></tr>
      <tr><td>2nd Prize</td><td>0934</td></tr>
      <tr><td>3rd Prize</td><td>7715</td></tr>
      <tr><th colspan="2">Starter Prizes</th></tr>
      <tr><td>1001</td><td>1002</td></tr><tr><td>1003</td><td>1004</td></tr>
      <tr><td>1005</td><td>1006</td></tr><tr><td>1007</td><td>1008</td></tr>
      <tr><td>1009</td><td>1010</td></tr>
      <tr><th colspan="2">Consolation Prizes</th></tr>
      <tr><td>2001</td><td>2002</td></tr><tr><td>2003</td><td>2004</td></tr>
      <tr><td>2005</td><td>2006</td></tr><tr><td>2007</td><td>2008</td></tr>
      <tr><td>2009</td><td>2010</td></tr>
    </body></html>
    """
    sample_toto = """
    <html><body>
      <div>Mon, 21 Dec 2026</div><div>Draw No. 4245</div>
      <div>Winning Numbers 03 11 19 27 38 44</div>
      <div>Additional Number 25</div>
    </body></html>
    """
    p4 = parse_4d_top3(sample_4d)
    pt = parse_toto_latest(sample_toto)
    assert p4 and p4["iso"] == "2026-12-23" and p4["first"] == "4821" and p4["second"] == "0934" and p4["third"] == "7715" and len(p4["st"]) == 10 and len(p4["con"]) == 10 and p4["st"][0] == "1001" and p4["con"][9] == "2010", f"4D parse fail: {p4}"
    assert pt and pt["iso"] == "2026-12-21" and pt["nums"] == [3, 11, 19, 27, 38, 44] and pt["add"] == 25, f"TOTO parse fail: {pt}"
    print("SELF-TEST OK:", p4, "|", pt)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--4d-file", dest="file_4d", default="results.json")
    ap.add_argument("--full-file", dest="file_full", default="results_full.json")
    ap.add_argument("--toto-file", dest="file_toto", default="toto_results.json")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()

    any_change = False
    parsed_4d = None
    last_4d_err = None
    best_score = ("", 0)
    best_url = ""
    for u4 in SG_4D_URLS:
        try:
            html_4d = fetch_html(u4)
            cand = parse_4d_top3(html_4d)
            if cand:
                full_bonus = (1 if cand.get("st") else 0) + (1 if cand.get("con") else 0)
                score = (str(cand.get("date", "")), full_bonus)
                print(f"[4D] Candidate from {u4}: date={cand.get('date')} full_bonus={full_bonus}")
                if score > best_score:
                    best_score = score
                    parsed_4d = cand
                    best_url = u4
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as e:
            last_4d_err = e
    if parsed_4d:
        print(f"[4D] Selected newest draw ({best_score[0]}) from: {best_url}")
    if parsed_4d:
        try:
            any_change |= merge_4d_record(args.file_4d, parsed_4d, args.dry_run)
            any_change |= merge_4d_full_record(args.file_full, parsed_4d, args.dry_run)
        except (ValueError, json.JSONDecodeError, OSError) as e:
            print(f"::warning::[4D] Merge skipped safely: {e}")
    elif last_4d_err:
        print(f"::warning::[4D] All 4D endpoints failed safely: {last_4d_err}")
    else:
        print("::warning::[4D] Could not parse latest 4D draw from any endpoint — parser check needed.")

    try:
        best_toto = None
        for toto_url in SG_TOTO_URLS:
            try:
                html_toto = fetch_html(toto_url)
                cand = parse_toto_latest(html_toto)
                if cand:
                    print(f"[TOTO] Candidate {cand['iso']} from {toto_url}")
                    if best_toto is None or cand["iso"] > best_toto["iso"]:
                        best_toto = cand
            except Exception as ue:
                print(f"[TOTO] URL skipped ({toto_url}): {ue}")
        if best_toto:
            any_change |= merge_toto_record(args.file_toto, best_toto, args.dry_run)
        else:
            print("::warning::[TOTO] Could not parse latest TOTO draw from any Singapore Pools URL — parser check needed.")
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as e:
        print(f"::warning::[TOTO] Fetch skipped safely: {e}")

    print(f"Done at {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')} | changed={any_change}")
    return 0


if __name__ == "__main__":
    sys.exit(main())