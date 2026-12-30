"""Remove dead local photo links from pensieve notes.

Old notes embedded photos as absolute file:// paths (e.g. ~/photos/...) via
<p align="center"><img src="file://..."></p> grids. Those files aren't in the
vault and don't sync to phone, so this strips them out. What each note referenced
is preserved in photo_manifest.json (see photo_manifest.py) for any future re-link.

Only file:// references are removed; markdown embeds of in-vault photos
(![](content/...)) are left untouched. Dry-run by default.

Usage:
  python bin/strip_broken_photos.py            # dry-run preview
  python bin/strip_broken_photos.py --apply    # rewrite notes
"""
import os
import re
import sys
import glob

VAULT = "/Users/home/src/gstvolvr/vida"
PENSIEVE_GLOB = os.path.join(VAULT, "pensieve", "day", "**", "*.md")

P_ALIGN = re.compile(r"<p\s+align[^>]*>.*?</p>", re.S)   # photo-grid wrapper
IMG_FILE = re.compile(r"<img[^>]*file://[^>]*>\s*")      # stray file:// <img>
MD_FILE = re.compile(r"!\[[^\]]*\]\(file://[^)]*\)\s*")  # ![](file://...) embeds
COUNT_FILE = re.compile(r"file://")


def clean(text):
    removed = len(COUNT_FILE.findall(text))
    # Drop <p align> grids only if they contain a file:// link (leave other HTML alone).
    new = P_ALIGN.sub(lambda m: "" if "file://" in m.group(0) else m.group(0), text)
    new = IMG_FILE.sub("", new)
    new = MD_FILE.sub("", new)
    # Tidy the blank space left behind, keep a single trailing newline.
    new = re.sub(r"[ \t]+\n", "\n", new)
    new = re.sub(r"\n{3,}", "\n\n", new).rstrip() + "\n"
    return new, removed


def main():
    apply = "--apply" in sys.argv
    notes = total_refs = 0
    for f in sorted(glob.glob(PENSIEVE_GLOB, recursive=True)):
        text = open(f, encoding="utf-8").read()
        if "file://" not in text:
            continue
        new, removed = clean(text)
        if new != text:
            notes += 1
            total_refs += removed
            if apply:
                open(f, "w", encoding="utf-8").write(new)

    verb = "Stripped" if apply else "Would strip"
    print(f"{verb} {total_refs} file:// photo link(s) from {notes} note(s)"
          + ("" if apply else "  (dry run — pass --apply)"))


if __name__ == "__main__":
    main()
