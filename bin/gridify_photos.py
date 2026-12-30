"""Reformat stacked photos in pensieve notes into a grid.

Finds runs of 2+ consecutive Markdown image embeds (what dragging photos into
Obsidian produces, e.g. ![](content/a.jpg)![](content/b.jpg)) and rewrites each
run as a Markdown table so Obsidian lays them out in a grid instead of stacked.

Existing grid tables are left alone (their cells are separated by "|", so they
don't match a run), making this safe to re-run.

Usage:
  python bin/gridify_photos.py [paths...]           # dry-run preview (default)
  python bin/gridify_photos.py --apply [paths...]   # write changes
  python bin/gridify_photos.py --cols 4 --apply     # 4-column grid (default 3)
"""
import os
import re
import sys
import glob

import photo_grid

VAULT = "/Users/home/src/gstvolvr/vida"
PENSIEVE_GLOB = os.path.join(VAULT, "pensieve", "day", "**", "*.md")

# A run of 2+ image embeds separated only by whitespace (not by "|", so table rows are never matched).
RUN_RE = re.compile(r'(?:!\[[^\]]*\]\([^)]+\)\s*){2,}')
IMG_RE = re.compile(r'!\[[^\]]*\]\(([^)]+)\)')


def gridify_text(text, cols):
    changed = 0

    def repl(m):
        nonlocal changed
        paths = IMG_RE.findall(m.group(0))
        if len(paths) < 2:
            return m.group(0)
        changed += 1
        return photo_grid.grid_table(paths, cols) + "\n"

    return RUN_RE.sub(repl, text), changed


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    apply = "--apply" in sys.argv
    cols = 3
    if "--cols" in sys.argv:
        cols = int(sys.argv[sys.argv.index("--cols") + 1])

    files = []
    for a in args:
        files.extend(glob.glob(a))
    if not files:
        files = glob.glob(PENSIEVE_GLOB, recursive=True)

    total = 0
    for f in sorted(files):
        text = open(f, encoding="utf-8").read()
        new, changed = gridify_text(text, cols)
        if changed and new != text:
            total += 1
            print(f"{'WROTE' if apply else 'would grid'} {os.path.relpath(f, VAULT)}  ({changed} run[s])")
            if apply:
                open(f, "w", encoding="utf-8").write(new)

    verb = "Updated" if apply else "Would update"
    print(f"\n{verb} {total} note(s)" + ("" if apply else "  (dry run — pass --apply to write)"))


if __name__ == "__main__":
    main()
