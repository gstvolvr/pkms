"""Move pensieve photos from a flat content/ into per-day content/<yymmdd>/ folders.

For each pensieve day note (named YYMMDD.md) it finds Markdown image embeds that
point at a top-level file in content/ (e.g. ![](content/IMG.jpg)), moves the file
into content/<yymmdd>/, and rewrites the reference. Photos already in a subfolder
are left alone, so this is safe to re-run -- handy for tidying new drag-drops.

Usage:
  python bin/organize_photos.py            # dry-run preview (default)
  python bin/organize_photos.py --apply    # move files and rewrite refs
"""
import os
import re
import sys
import glob
import shutil
from collections import defaultdict

VAULT = "/Users/home/src/gstvolvr/vida"
CONTENT = os.path.join(VAULT, "content")
PENSIEVE_GLOB = os.path.join(VAULT, "pensieve", "day", "**", "*.md")

# Markdown image embed pointing at a *top-level* content file: content/FILE (no
# further slashes), so already-organized (content/<yymmdd>/x) refs are ignored.
TOPLEVEL_RE = re.compile(r'(!\[[^\]]*\]\(content/)([^)/]+)(\))')


def note_date(path):
    stem = os.path.basename(path)[:-3]
    return stem if len(stem) == 6 and stem.isdigit() else None


def build_ref_map():
    """content/FILE basename -> set of note dates that reference it (to catch shared files)."""
    refs = defaultdict(set)
    for f in glob.glob(PENSIEVE_GLOB, recursive=True):
        d = note_date(f)
        if not d:
            continue
        for _, fname, _ in TOPLEVEL_RE.findall(open(f, encoding="utf-8").read()):
            refs[fname].add(d)
    return refs


def main():
    apply = "--apply" in sys.argv
    shared = {f for f, dates in build_ref_map().items() if len(dates) > 1}

    moved = notes = skipped = 0
    for path in sorted(glob.glob(PENSIEVE_GLOB, recursive=True)):
        date = note_date(path)
        if not date:
            continue
        text = open(path, encoding="utf-8").read()
        note_changed = False

        def repl(m):
            nonlocal moved, skipped, note_changed
            fname = m.group(2)
            if fname in shared:
                skipped += 1
                return m.group(0)  # referenced by multiple days -> leave flat
            src = os.path.join(CONTENT, fname)
            dest_dir = os.path.join(CONTENT, date)
            dest = os.path.join(dest_dir, fname)
            # Move the file if it's still flat; if it's already moved, just fix the ref.
            if os.path.exists(src) or os.path.exists(dest):
                if apply and os.path.exists(src):
                    os.makedirs(dest_dir, exist_ok=True)
                    shutil.move(src, dest)
                moved += 1
                note_changed = True
                return f"{m.group(1)}{date}/{fname}{m.group(3)}"
            return m.group(0)  # file missing entirely -> leave ref untouched

        new = TOPLEVEL_RE.sub(repl, text)
        if note_changed:
            notes += 1
            if apply and new != text:
                open(path, "w", encoding="utf-8").write(new)

    verb = "Moved" if apply else "Would move"
    print(f"{verb} {moved} photo(s) across {notes} note(s) into content/<yymmdd>/"
          + (f"; {skipped} shared photo(s) left flat" if skipped else "")
          + ("" if apply else "  (dry run — pass --apply)"))


if __name__ == "__main__":
    main()
