"""Convert Apple Journal HTML entries into pensieve day notes.

For each entry it uses the page-header date (the real journaled day; the filename
date is often the next-day creation date). Photos/videos are copied into the vault
(content/, HEIC converted to JPG) and embedded as a grid.

Policy (non-destructive):
  - missing day note  -> create from the pensieve template + journal content
  - existing STUB note (only a photo grid / no prose) -> replace body with journal content
  - existing note WITH prose -> keep the prose, just add the journal photos

Usage:
  python bin/journal_to_pensieve.py --dry-run   # preview, writes nothing
  python bin/journal_to_pensieve.py             # apply
"""
import os
import re
import sys
import html
import glob
import shutil
import datetime
import subprocess
from collections import defaultdict

import photo_grid

SOURCE = os.path.expanduser("~/Downloads/AppleJournalEntries")
ENTRIES = os.path.join(SOURCE, "Entries")
RESOURCES = os.path.join(SOURCE, "Resources")
VAULT = "/Users/home/src/gstvolvr/vida"
CONTENT = os.path.join(VAULT, "content")

IMG_EXTS = {".jpg", ".jpeg", ".heic", ".png", ".JPEG"}
VID_EXTS = {".mov", ".mp4"}
PROSE_THRESHOLD = 60  # chars of real prose above which we preserve the note's text
GRID_WIDTH = 800      # px to downscale copied photos to

DEFAULT_FRONTMATTER = (
    "---\n"
    "people:\n"
    '  - "[[people/family/Courtney Oliver|Courtney]]"\n'
    '  - "[[people/family/Luisa Marie Oliver|Luisa]]"\n'
    "locations:\n"
    '  - "[[locations/US/MA/Newton|Newton]]"\n'
    "date: {date}\n"
    "tags:\n"
    "---\n"
)


def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def parse_entry(path):
    text = open(path, encoding="utf-8", errors="replace").read()
    body_region = text.split("</style>", 1)[-1]
    mh = re.search(r'class="pageHeader">([^<]+)</div>', text)
    header = strip_tags(mh.group(1)) if mh else ""
    mt = re.search(r"class='title'>(.*?)<div class='bodyText'>", text, re.S)
    title = strip_tags(mt.group(1)) if mt else ""
    paras = re.findall(r'<p class="p2">(.*?)</p>', text, re.S)
    body = "\n\n".join(strip_tags(p) for p in paras if strip_tags(p))
    assets = re.findall(r'\.\./Resources/([^"\']+)', body_region)
    return {"header": header, "title": title, "body": body, "assets": assets}


def iso_from_header(header):
    try:
        return datetime.datetime.strptime(header, "%A, %B %d, %Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def note_path(iso):
    y, m, d = iso.split("-")
    return os.path.join(VAULT, "pensieve", "day", y, m, f"{y[2:]}{m}{d}.md")


def weekday_header(iso):
    return datetime.datetime.strptime(iso, "%Y-%m-%d").strftime("%A, %B %d")


def copy_asset(name, subdir, dry_run):
    """Copy one Resources asset into content/<subdir>/, return (rel_path, is_video).

    Images are always transcoded to real JPEG via sips -- Apple Journal sometimes
    exports HEIC data under a .jpeg/.JPEG extension, which Obsidian can't render,
    so we can't trust the extension and must re-encode by content.
    """
    src = os.path.join(RESOURCES, name)
    stem, ext = os.path.splitext(name)
    is_video = ext.lower() in VID_EXTS
    if not os.path.exists(src):
        return None
    # Keep the .jpeg/.JPEG reference name if it already ends in a jpeg extension;
    # otherwise (e.g. .heic) rewrite to .jpg. Content is real JPEG either way.
    out_name = name if is_video or ext.lower() in (".jpg", ".jpeg") else stem + ".jpg"
    dest_dir = os.path.join(CONTENT, subdir)
    dest = os.path.join(dest_dir, out_name)
    if not dry_run:
        os.makedirs(dest_dir, exist_ok=True)
        if is_video:
            shutil.copy2(src, dest)
        else:
            subprocess.run(["sips", "-s", "format", "jpeg", "--resampleWidth", str(GRID_WIDTH),
                            src, "--out", dest], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return (f"content/{subdir}/{out_name}", is_video)


def build_media(assets, subdir, dry_run):
    images, videos = [], []
    for name in assets:
        if os.path.splitext(name)[1] not in IMG_EXTS | VID_EXTS:
            continue
        res = copy_asset(name, subdir, dry_run)
        if not res:
            continue
        (videos if res[1] else images).append(res[0])
    md = []
    grid = photo_grid.grid_table(images)
    if grid:
        md.append(grid)
    md += [f"![[{os.path.basename(v)}]]" for v in videos]
    return "\n\n".join(md), images


def prose_len(body):
    t = re.sub(r"<p align.*?</p>", "", body, flags=re.S)
    t = re.sub(r"<img[^>]*>", "", t)
    t = re.sub(r"#[^\n]*", "", t)
    return len(re.sub(r"\s+", " ", t.replace("-", "")).strip())


def journal_block(entries, media_md):
    parts = []
    for e in entries:
        if e["title"]:
            parts.append(f"#### {e['title']}")
        if e["body"]:
            parts.append(e["body"])
    if media_md:
        parts.append(media_md)
    return "\n\n".join(parts)


def main():
    dry_run = "--dry-run" in sys.argv
    by_date = defaultdict(list)
    for path in sorted(glob.glob(f"{ENTRIES}/*.html")):
        e = parse_entry(path)
        iso = iso_from_header(e["header"])
        if iso:
            by_date[iso].append(e)

    print(f"{'DRY RUN — ' if dry_run else ''}{len(by_date)} dated groups\n")
    for iso in sorted(by_date):
        entries = by_date[iso]
        path = note_path(iso)
        exists = os.path.exists(path)
        assets = [a for e in entries for a in e["assets"]]
        yymmdd = iso[2:4] + iso[5:7] + iso[8:10]
        media_md, images = build_media(assets, yymmdd, dry_run)

        if not exists:
            action = "CREATE"
            body = f"# {weekday_header(iso)}\n---\n\n" + journal_block(entries, media_md)
            content = DEFAULT_FRONTMATTER.format(date=iso) + body + "\n"
        else:
            raw = open(path, encoding="utf-8").read()
            m = re.match(r"(---\n.*?\n---\n)(.*)", raw, re.S)
            fm, oldbody = (m.group(1), m.group(2)) if m else ("", raw)
            if prose_len(oldbody) >= PROSE_THRESHOLD:
                action = "MERGE-PHOTOS"
                if images and images[0] in oldbody:
                    action = "SKIP (photos already added)"
                    content = None
                else:
                    cleaned = re.sub(r"<p align.*?</p>\s*", "", oldbody, flags=re.S).rstrip()
                    content = fm + cleaned + "\n\n" + media_md + "\n"
            else:
                action = "REPLACE-STUB"
                body = f"# {weekday_header(iso)}\n---\n\n" + journal_block(entries, media_md)
                content = fm + body + "\n"

        titles = ", ".join(e["title"] or "(untitled)" for e in entries)
        print(f"[{iso}] {action:28} imgs={len(images)}  {os.path.relpath(path, VAULT)}  <- {titles}")
        if content is not None and not dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)


if __name__ == "__main__":
    main()
