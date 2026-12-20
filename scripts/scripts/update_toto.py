import json
import os
import re
import urllib.request
from datetime import datetime, timezone, timedelta

URLS = [
    "https://www.singaporepools.com.sg/en/product/sr/Pages/toto_results.aspx",
    "https://www.singaporepools.com.sg/ch/product/sr/Pages/toto_results.aspx",
    "https://www.singaporepools.com.sg/DataFileArchive/Lottery/Output/toto_result_top_draws_en.html",
]

MONTHS = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04",
    "may": "05", "jun": "06", "jul": "07", "aug": "08",
    "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}

def fetch_html(url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; SGTOTOAutoUpdater/1.0)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="ignore")

def strip_tags(html):
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def parse_latest_toto(text):
    m_draw = re.search(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{4})[^#]{0,120}?Draw\s*No\.?\s*(\d{4})",
        text,
        flags=re.I,
    )
    if not m_draw:
        return None

    m_win = re.search(
        r"Winning\s*Numbers\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})",
        text,
        flags=re.I,
    )
    m_add = re.search(r"Additional\s*Number\s+(\d{1,2})", text, flags=re.I)

    if not (m_win and m_add):
        return None

    day = m_draw.group(1).zfill(2)
    mon = MONTHS[m_draw.group(2).lower()]
    yr = m_draw.group(3)
    draw_no = int(m_draw.group(4))
    nums = [int(m_win.group(i)) for i in range(1, 7)]
    add_num = int(m_add.group(1))

    if not (all(1 <= n <= 49 for n in nums) and 1 <= add_num <= 49):
        return None

    return draw_no, {
        "date": f"{yr}-{mon}-{day} (Draw {draw_no})",
        "nums": sorted(nums),
        "add": add_num,
    }

def main():
    best_draw_no = -1
    latest = None
    best_url = None

    for url in URLS:
        try:
            html = fetch_html(url)
            text = strip_tags(html)
            parsed = parse_latest_toto(text)
            if parsed:
                draw_no, entry = parsed
                print(f"Found Draw {draw_no} at {url}")
                if draw_no > best_draw_no:
                    best_draw_no = draw_no
                    latest = entry
                    best_url = url
        except Exception as exc:
            print(f"Failed {url}: {exc}")

    if not latest:
        print("Could not parse latest TOTO draw; keeping existing toto_results.json.")
        return

    print(f"Selected latest Draw {best_draw_no} from {best_url}: {latest['date']}")

    path = "toto_results.json"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    else:
        existing = []

    tag_str = f"Draw {best_draw_no}"
    if any(tag_str in str(r.get("date", "")) for r in existing):
        print(f"{tag_str} already exists in toto_results.json. Nothing to update.")
        return

    updated = [latest] + existing
    with open(path, "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)

    sgt = timezone(timedelta(hours=8))
    print(f"Added {tag_str} ({len(updated)} total draws) at {datetime.now(sgt).isoformat()}")

if __name__ == "__main__":
    main()
