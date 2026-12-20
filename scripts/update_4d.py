import json
import os
import re
import urllib.request
from datetime import datetime, timezone, timedelta

URLS = [
    "https://www.singaporepools.com.sg/en/product/pages/4d_results.aspx",
    "https://www.singaporepools.com.sg/ch/product/Pages/4d_results.aspx",
    "https://www.singaporepools.com.sg/DataFileArchive/Lottery/Output/fourd_result_top_draws_en.html",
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
            "User-Agent": "Mozilla/5.0 (compatible; SG4DAutoUpdater/1.0)",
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

def parse_latest_draw(text):
    m_draw = re.search(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{4})[^#]{0,80}?Draw\s*No\.?\s*(\d{4})",
        text,
        flags=re.I,
    )
    m_1 = re.search(r"1st\s*Prize\s*(\d{4})", text, flags=re.I)
    m_2 = re.search(r"2nd\s*Prize\s*(\d{4})", text, flags=re.I)
    m_3 = re.search(r"3rd\s*Prize\s*(\d{4})", text, flags=re.I)

    if not (m_draw and m_1 and m_2 and m_3):
        return None

    day = m_draw.group(1).zfill(2)
    mon = MONTHS[m_draw.group(2).lower()]
    yr = m_draw.group(3)
    draw_no = int(m_draw.group(4))
    date_label = f"{yr}-{mon}-{day} (#{draw_no})"

    return draw_no, [
        {"code": m_1.group(1), "date": date_label, "tier": "1st"},
        {"code": m_2.group(1), "date": date_label, "tier": "2nd"},
        {"code": m_3.group(1), "date": date_label, "tier": "3rd"},
    ]

def main():
    best_draw_no = -1
    latest = None
    best_url = None

    for url in URLS:
        try:
            html = fetch_html(url)
            text = strip_tags(html)
            parsed = parse_latest_draw(text)
            if parsed:
                draw_no, rows = parsed
                print(f"Found #{draw_no} at {url}")
                if draw_no > best_draw_no:
                    best_draw_no = draw_no
                    latest = rows
                    best_url = url
        except Exception as exc:
            print(f"Failed {url}: {exc}")

    if not latest:
        print("Could not parse latest 4D draw; keeping existing results.json.")
        return

    print(f"Selected latest draw #{best_draw_no} from {best_url}: {latest[0]['date']}")

    path = "results.json"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    else:
        existing = []

    tag_str = f"#{best_draw_no}"
    if any(tag_str in str(r.get("date", "")) for r in existing):
        print(f"Draw {tag_str} already exists in results.json. Nothing to update.")
        return

    updated = latest + existing
    with open(path, "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)

    sgt = timezone(timedelta(hours=8))
    print(f"Added {tag_str} ({len(updated)} total records) at {datetime.now(sgt).isoformat()}")

if __name__ == "__main__":
    main()
