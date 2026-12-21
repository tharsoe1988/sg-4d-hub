#!/usr/bin/env python3
"""
Schema validator, deduplicator, and newest-first sorter for SG 4D & TOTO Hub JSON archives.
Supports:
  - results.json      (flat {code, date, tier} OR grouped {date, first, second, third})
  - toto_results.json ({date, nums: [6 ints], add: int})

Usage:
  python3 validate_json_data.py --check
  python3 validate_json_data.py --fix
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_date_key(date_str: str) -> Tuple[int, int, int]:
    s = str(date_str or "")
    m1 = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m1:
        return (int(m1.group(1)), int(m1.group(2)), int(m1.group(3)))
    m2 = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m2:
        return (int(m2.group(3)), int(m2.group(2)), int(m2.group(1)))
    m3 = re.search(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{4})",
        s,
        re.IGNORECASE,
    )
    if m3:
        mo = MONTHS.get(m3.group(2)[:3].lower(), 0)
        if mo:
            return (int(m3.group(3)), mo, int(m3.group(1)))
    return (0, 0, 0)


def load_json_array(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Missing file: {path}")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list) or len(data) == 0:
        raise ValueError(f"{path} must be a non-empty JSON array")
    return data


def atomic_write_json(path: str, data: List[Dict[str, Any]]) -> None:
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


def validate_4d(records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    errors: List[str] = []
    seen = set()
    cleaned: List[Dict[str, Any]] = []

    is_flat = any(isinstance(r, dict) and "code" in r and "tier" in r for r in records)

    for idx, r in enumerate(records):
        if not isinstance(r, dict):
            errors.append(f"results.json[{idx}]: not an object")
            continue
        date_str = str(r.get("date", "")).strip()
        if parse_date_key(date_str) == (0, 0, 0):
            errors.append(f"results.json[{idx}]: invalid/missing date {date_str!r}")
            continue

        if is_flat:
            code = str(r.get("code", "")).strip()
            tier = str(r.get("tier", "")).strip()
            if not re.fullmatch(r"\d{4}", code):
                errors.append(f"results.json[{idx}]: invalid 4D code {code!r}")
                continue
            if not tier:
                errors.append(f"results.json[{idx}]: missing tier")
                continue
            sig = (date_str, tier.lower(), code)
            if sig in seen:
                continue
            seen.add(sig)
            cleaned.append({"code": code, "date": date_str, "tier": tier})
        else:
            sig = (date_str,)
            if sig in seen:
                continue
            seen.add(sig)
            cleaned.append(r)

    tier_order = {"1st": 0, "first": 0, "2nd": 1, "second": 1, "3rd": 2, "third": 2, "special": 3, "starter": 3, "consolation": 4}
    if is_flat:
        cleaned.sort(
            key=lambda x: (
                -parse_date_key(x["date"])[0],
                -parse_date_key(x["date"])[1],
                -parse_date_key(x["date"])[2],
                tier_order.get(x["tier"].lower(), 9),
            )
        )
    else:
        cleaned.sort(key=lambda x: parse_date_key(x.get("date", "")), reverse=True)

    return cleaned, errors


def validate_toto(draws: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    errors: List[str] = []
    seen = set()
    cleaned: List[Dict[str, Any]] = []

    for idx, d in enumerate(draws):
        if not isinstance(d, dict):
            errors.append(f"toto_results.json[{idx}]: not an object")
            continue
        date_str = str(d.get("date", "")).strip()
        dk = parse_date_key(date_str)
        if dk == (0, 0, 0):
            errors.append(f"toto_results.json[{idx}]: invalid/missing date {date_str!r}")
            continue
        nums = d.get("nums")
        if not isinstance(nums, list) or len(nums) != 6:
            errors.append(f"toto_results.json[{idx}]: nums must contain exactly 6 integers")
            continue
        try:
            norm_nums = sorted(int(n) for n in nums)
            add_num = int(d["add"]) if d.get("add") is not None else None
        except (TypeError, ValueError):
            errors.append(f"toto_results.json[{idx}]: non-integer nums/add")
            continue
        if len(set(norm_nums)) != 6 or any(n < 1 or n > 49 for n in norm_nums):
            errors.append(f"toto_results.json[{idx}]: nums out of range 1..49 or duplicated")
            continue
        if add_num is not None and (add_num < 1 or add_num > 49 or add_num in norm_nums):
            errors.append(f"toto_results.json[{idx}]: invalid additional number {add_num}")
            continue
        if dk in seen:
            continue
        seen.add(dk)
        entry: Dict[str, Any] = {"date": date_str, "nums": norm_nums}
        if add_num is not None:
            entry["add"] = add_num
        cleaned.append(entry)

    cleaned.sort(key=lambda x: parse_date_key(x["date"]), reverse=True)
    return cleaned, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and sort SG 4D & TOTO JSON archives")
    parser.add_argument("--results", default="results.json", help="Path to results.json")
    parser.add_argument("--toto", default="toto_results.json", help="Path to toto_results.json")
    parser.add_argument("--fix", action="store_true", help="Deduplicate, sort newest-first, and write atomically")
    parser.add_argument("--check", action="store_true", help="Check only without modifying files")
    args = parser.parse_args()

    all_errors: List[str] = []

    for label, path, fn in [
        ("4D", args.results, validate_4d),
        ("TOTO", args.toto, validate_toto),
    ]:
        if not os.path.exists(path):
            print(f"[SKIP] {label}: {path} not found")
            continue
        try:
            raw = load_json_array(path)
        except Exception as exc:
            all_errors.append(f"{label} ({path}): {exc}")
            continue

        cleaned, errs = fn(raw)
        all_errors.extend(errs)
        newest = cleaned[0]["date"] if cleaned else "none"
        oldest = cleaned[-1]["date"] if cleaned else "none"
        print(
            f"[OK] {label} ({path}): {len(raw)} raw -> {len(cleaned)} unique | "
            f"range: {oldest} .. {newest} | errors: {len(errs)}"
        )

        if args.fix and len(cleaned) > 0 and len(errs) == 0:
            atomic_write_json(path, cleaned)
            print(f"  -> Wrote sorted & deduplicated {path}")

    if all_errors:
        print("\nValidation Errors:")
        for e in all_errors[:20]:
            print("  -", e)
        if len(all_errors) > 20:
            print(f"  ... and {len(all_errors) - 20} more")
        return 1

    print("\nAll JSON archive checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
