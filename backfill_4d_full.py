#!/usr/bin/env python3
"""
backfill_4d_full.py — Backfill historical full 23-prize SG 4D draws into results_full.json.

Zero external dependencies (stdlib only).
Usage:
    python3 backfill_4d_full.py --self-test
    python3 backfill_4d_full.py --dry-run --input archive_draws.json --output results_full.json
    python3 backfill_4d_full.py --input archive_draws.json --output results_full.json
"""

import argparse
import json
import os
import re
import sys
import tempfile
from typing import Any, Dict, List, Optional


def norm4(val: Any) -> str:
    s = str(val if val is not None else "").strip()
    if re.fullmatch(r"\d{1,4}", s):
        return s.zfill(4)
    return ""


def extract_iso(date_str: str) -> str:
    s = str(date_str or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def normalize_draw(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None
    raw_date = str(row.get("date") or row.get("iso") or "").strip()
    iso = str(row.get("iso") or extract_iso(raw_date)).strip()
    if not iso:
        return None
    n1 = norm4(row.get("n1") or row.get("first") or row.get("1st"))
    n2 = norm4(row.get("n2") or row.get("second") or row.get("2nd"))
    n3 = norm4(row.get("n3") or row.get("third") or row.get("3rd"))
    if not (n1 and n2 and n3):
        return None
    st_raw = row.get("st") if isinstance(row.get("st"), list) else (row.get("starter") if isinstance(row.get("starter"), list) else [])
    con_raw = row.get("con") if isinstance(row.get("con"), list) else (row.get("consolation") if isinstance(row.get("consolation"), list) else [])
    st = [norm4(x) for x in st_raw if norm4(x)][:10]
    con = [norm4(x) for x in con_raw if norm4(x)][:10]
    draw_no = str(row.get("drawNo") or row.get("draw") or "").strip().lstrip("#")
    label = raw_date if raw_date else (f"{iso} (#{draw_no})" if draw_no else iso)
    return {
        "date": label,
        "iso": iso,
        "drawNo": draw_no,
        "n1": n1,
        "n2": n2,
        "n3": n3,
        "st": st,
        "con": con,
    }


def merge_draws(existing: List[Dict[str, Any]], incoming: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_iso: Dict[str, Dict[str, Any]] = {}
    for row in existing:
        norm = normalize_draw(row)
        if norm:
            by_iso[norm["iso"]] = norm

    added = 0
    upgraded = 0
    skipped = 0

    for row in incoming:
        norm = normalize_draw(row)
        if not norm:
            skipped += 1
            continue
        iso = norm["iso"]
        if iso not in by_iso:
            by_iso[iso] = norm
            added += 1
            continue
        cur = by_iso[iso]
        changed = False
        if len(cur.get("st") or []) < 10 and len(norm.get("st") or []) == 10:
            cur["st"] = norm["st"]
            changed = True
        if len(cur.get("con") or []) < 10 and len(norm.get("con") or []) == 10:
            cur["con"] = norm["con"]
            changed = True
        if not cur.get("drawNo") and norm.get("drawNo"):
            cur["drawNo"] = norm["drawNo"]
            changed = True
        if changed:
            upgraded += 1
        else:
            skipped += 1

    merged = sorted(by_iso.values(), key=lambda r: r.get("iso", ""), reverse=True)
    return {"merged": merged, "added": added, "upgraded": upgraded, "skipped": skipped}


def atomic_write_json(path: str, payload: Any) -> None:
    d = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_4d_", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def run_self_test() -> int:
    existing = [
        {
            "date": "2026-12-26 (#5579)",
            "iso": "2026-12-26",
            "n1": "2207",
            "n2": "2410",
            "n3": "2928",
            "st": [],
            "con": [],
        }
    ]
    incoming = [
        {
            "date": "2026-12-26 (#5579)",
            "iso": "2026-12-26",
            "first": "2207",
            "second": "2410",
            "third": "2928",
            "starter": ["0575","3002","3982","4261","5184","5405","7120","7811","8592","9834"],
            "consolation": ["0269","0698","1395","2451","2508","3404","4761","5489","5607","8301"],
        },
        {
            "date": "2026-12-23 (#5578)",
            "iso": "2026-12-23",
            "n1": "3385",
            "n2": "2632",
            "n3": "9365",
            "st": ["0907","1390","2050","2318","3039","6039","6290","7179","9348","9874"],
            "con": ["2354","4292","5316","5589","5996","6959","7466","8026","9004","9702"],
        },
    ]
    res = merge_draws(existing, incoming)
    assert len(res["merged"]) == 2, f"Expected 2 draws, got {len(res['merged'])}"
    assert res["added"] == 1 and res["upgraded"] == 1 and res["skipped"] == 0, res
    assert len(res["merged"][0]["st"]) == 10 and len(res["merged"][0]["con"]) == 10
    print(f"SELF-TEST OK | total={len(res['merged'])} added={res['added']} upgraded={res['upgraded']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Backfill full 23-prize SG 4D draws into results_full.json")
    ap.add_argument("--input", help="Path to source JSON array of historical draws")
    ap.add_argument("--output", default="results_full.json", help="Target results_full.json path")
    ap.add_argument("--dry-run", action="store_true", help="Report changes without writing output")
    ap.add_argument("--self-test", action="store_true", help="Run built-in verification test")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()

    if not args.input:
        ap.error("--input is required unless --self-test is used")

    with open(args.input, "r", encoding="utf-8") as f:
        incoming = json.load(f)
    if not isinstance(incoming, list):
        raise ValueError("Input JSON must be a list of draw objects")

    existing: List[Dict[str, Any]] = []
    if os.path.exists(args.output):
        with open(args.output, "r", encoding="utf-8") as f:
            existing = json.load(f)

    res = merge_draws(existing, incoming)
    print(
        f"Backfill summary | total={len(res['merged'])} "
        f"added={res['added']} upgraded={res['upgraded']} skipped={res['skipped']}"
    )
    if not args.dry_run:
        atomic_write_json(args.output, res["merged"])
        print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())