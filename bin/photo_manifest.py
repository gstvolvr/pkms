"""Record which photo files each pensieve note referenced, before the broken
file:// grids are stripped, so the mapping can be reused for a future migration.

Emits two files at the repo root:
  photo_manifest.json  - structured: {note, date, count, photos:[{path, filename, dir, exists}]}
  photo_manifest.tsv   - one row per (note, date, photo path) for eyeballing/grep

Photos are captured exactly as referenced (absolute /Users/home/photos/... paths
that no longer exist); `exists` records whether each is currently on disk.
"""
import os
import re
import csv
import glob
import json
from urllib.parse import unquote, urlparse

VAULT = "/Users/home/src/gstvolvr/vida"
PENSIEVE = os.path.join(VAULT, "pensieve", "day")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Any file:// reference, whether inside an <img src="..."> or a ![](...) embed.
FILE_URL_RE = re.compile(r'file://[^\s"\')]+')


def date_from_path(md):
    """Notes live at pensieve/day/YYYY/MM/YYMMDD.md; use the folder's 4-digit
    year (the filename's 2-digit year is century-ambiguous for pre-2000 dates)."""
    parts = md.split(os.sep)
    stem = os.path.basename(md)[:-3]
    try:
        year = parts[-3]          # YYYY folder
        month = parts[-2]         # MM folder
        day = stem[4:6]           # DD from YYMMDD filename
        if len(year) == 4 and year.isdigit() and day.isdigit():
            return year + "-" + month + "-" + day
    except IndexError:
        pass
    return None


def photo_record(file_url):
    path = unquote(urlparse(file_url).path)
    return {
        "path": path,
        "filename": os.path.basename(path),
        "dir": os.path.dirname(path),
        "exists": os.path.exists(path),
    }


def main():
    entries = []
    for md in sorted(glob.glob(os.path.join(PENSIEVE, "**", "*.md"), recursive=True)):
        with open(md, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        urls = FILE_URL_RE.findall(text)
        if not urls:
            continue
        entries.append({
            "note": os.path.relpath(md, VAULT),
            "date": date_from_path(md),
            "count": len(urls),
            "photos": [photo_record(u) for u in urls],
        })

    json_path = os.path.join(REPO, "photo_manifest.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(entries, fh, indent=1, ensure_ascii=False)

    tsv_path = os.path.join(REPO, "photo_manifest.tsv")
    with open(tsv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(["note", "date", "photo_path", "filename", "exists"])
        for entry in entries:
            for photo in entry["photos"]:
                writer.writerow([entry["note"], entry["date"], photo["path"],
                                 photo["filename"], photo["exists"]])

    total = sum(e["count"] for e in entries)
    on_disk = sum(1 for e in entries for p in e["photos"] if p["exists"])
    print("Notes with photo refs:", len(entries))
    print("Total photo references:", total, " (on disk now:", str(on_disk) + ")")
    print("Wrote:")
    print(" ", json_path)
    print(" ", tsv_path)


if __name__ == "__main__":
    main()
