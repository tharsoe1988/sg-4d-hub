import json
import os
import re
import urllib.request
from datetime import datetime, timezone, timedelta

URLS = [
    "https://www.singaporepools.com.sg/DataFileArchive/Lottery/Output/fourd_result_top_draws_en.html",
    "https://www.singaporepools.com.sg/en/product/pages/4d_results.aspx",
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
    # Match: "Sat, 19 Dec 2026 ... Draw No. 5576 ... 1st Prize 6324 ... 2nd Prize 2825 ... 3rd Prize 1999"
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
    draw_no = m_draw.group(4)
    date_label = f"{yr}-{mon}-{day} (#{draw_no})"

    return [
        {"code": m_1.group(1), "date": date_label, "tier": "1st"},
        {"code": m_2.group(1), "date": date_label, "tier": "2nd"},
        {"code": m_3.group(1), "date": date_label, "tier": "3rd"},
    ]

def main():
    latest = None
    for url in URLS:
        try:
            html = fetch_html(url)
            text = strip_tags(html)
            latest = parse_latest_draw(text)
            if latest:
                print(f"Fetched latest draw from {url}: {latest[0]['date']}")
                break
        except Exception as exc:
            print(f"Failed {url}: {exc}")

    if not latest:
        print("Could not parse latest 4D draw; keeping existing results.json.")
        return

    path = "results.json"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    else:
        existing = []

    target_date = latest[0]["date"]
    draw_tag = re.search(r"#(\d+)", target_date)
    tag_str = f"#{draw_tag.group(1)}" if draw_tag else target_date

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
