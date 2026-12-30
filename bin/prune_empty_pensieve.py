"""Delete empty pensieve day notes.

A day note is "empty" when it has no body content -- only frontmatter and the
`# Weekday` header. By default only notes whose frontmatter is ALSO empty
(people/locations/tags all null) are removed. Notes that have an empty body but
still record people/locations/tags are kept unless --include-metadata is passed.

Usage:
  python bin/prune_empty_pensieve.py                             # dry-run
  python bin/prune_empty_pensieve.py --apply                     # delete empty-frontmatter notes
  python bin/prune_empty_pensieve.py --include-metadata --apply  # also delete metadata-only notes
"""
import os
import re
import sys
import glob

import frontmatter

VAULT = "/Users/home/src/gstvolvr/vida"
PENSIEVE_GLOB = os.path.join(VAULT, "pensieve", "day", "**", "*.md")


def empty_val(v):
    if isinstance(v, list):
        return all(x is None or x == "" for x in v)
    return v is None or v == ""


def has_body(text):
    """True if the note has content beyond frontmatter, the `# Weekday` header and rules."""
    body = re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.S)
    body = re.sub(r"^#+ .*$", "", body, flags=re.M)
    body = re.sub(r"^-{3,}\s*$", "", body, flags=re.M)
    return body.strip() != ""


def empty_frontmatter(text):
    try:
        post = frontmatter.loads(text)
    except Exception:
        return False  # unparseable -> treat as having info, keep it
    return all(empty_val(post.get(k)) for k in ("people", "locations", "tags"))


def main():
    apply = "--apply" in sys.argv
    include_meta = "--include-metadata" in sys.argv

    empty_fm, meta_only = [], []
    for f in sorted(glob.glob(PENSIEVE_GLOB, recursive=True)):
        text = open(f, encoding="utf-8").read()
        if has_body(text):
            continue
        (empty_fm if empty_frontmatter(text) else meta_only).append(f)

    to_delete = empty_fm + (meta_only if include_meta else [])
    for f in to_delete:
        if apply:
            os.remove(f)

    verb = "Deleted" if apply else "Would delete"
    print(f"{verb} {len(to_delete)} empty note(s)")
    print(f"  empty body + empty frontmatter: {len(empty_fm)}")
    print(f"  empty body + has metadata:      {len(meta_only)} "
          + ("(INCLUDED)" if include_meta else "(kept — pass --include-metadata to delete)"))
    if not apply:
        print("  (dry run — pass --apply to delete)")


if __name__ == "__main__":
    main()
