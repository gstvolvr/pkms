"""Create any missing media notes listed in a sectioned backfill file.

The file groups titles under '#' section headers by media type. Blank lines and
lines starting with '# ' that aren't a known section are ignored, so you can leave
comments. Add titles under the right heading and re-run; it's idempotent (notes
that already exist are skipped).

    # books
    Debt
    Cosmos

    # movies
    Spider-Man: No Way Home

    # tv
    The Bear

Usage: python bin/backfill.py [path]   (default: <repo>/backfill.txt)
"""
import html
import json
import os
import sys

import add_media

# Section header -> canonical media type.
SECTIONS = {
    "book": "book", "books": "book",
    "movie": "movie", "movies": "movie", "film": "movie", "films": "movie",
    "tv": "show", "shows": "show", "show": "show", "series": "show",
}

DEFAULT_FILE = os.path.join(os.path.dirname(__file__), os.pardir, "backfill.txt")
# Remembers which queries already produced a note, so re-runs skip the (slow,
# sequential, sometimes flaky) API lookup for titles we've already handled.
CACHE_FILE = os.path.join(os.path.dirname(__file__), os.pardir, ".backfill_cache.json")


def load_cache():
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(cache):
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=1, sort_keys=True)


def parse(path):
    """Yield (media_type, title) pairs from the sectioned file."""
    current = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                # A known section keyword switches sections; anything else is a comment.
                key = line.lstrip("#").strip().lower()
                if key in SECTIONS:
                    current = SECTIONS[key]
                continue
            if current is None:
                print(f"(ignoring line before any section: {line})")
                continue
            yield current, html.unescape(line)


def main():
    path = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_FILE)
    if not os.path.exists(path):
        print(f"Backfill file not found: {path}")
        sys.exit(1)

    # Give up on a media type after this many consecutive API failures (an outage),
    # rather than waiting on the timeout for every remaining title of that type.
    OUTAGE_LIMIT = 3

    cache = load_cache()
    tally = {"created": 0, "exists": 0, "notfound": 0, "error": 0, "cached": 0, "skipped": 0}
    consecutive_errors = {}  # media_type -> count; a success resets it
    dead_types = set()       # media types whose API looks down for this run
    for media_type, title in parse(path):
        key = f"{media_type}\t{title}"
        # Fast path: we've handled this query before and its note still exists,
        # so there's nothing to do -- skip the API call entirely.
        cached_note = cache.get(key)
        if cached_note and os.path.exists(cached_note):
            tally["cached"] += 1
            continue
        if media_type in dead_types:
            tally["skipped"] += 1
            continue
        try:
            metadata = add_media.SEARCHERS[media_type](title)
            status = add_media.create_media_file(media_type, metadata)
        except Exception as e:  # transient network/API errors shouldn't abort the batch
            print(f"  ERROR [{media_type}] {title}: {e}")
            tally["error"] += 1
            consecutive_errors[media_type] = consecutive_errors.get(media_type, 0) + 1
            if consecutive_errors[media_type] >= OUTAGE_LIMIT:
                dead_types.add(media_type)
                print(f"  ! {media_type} API looks down; skipping remaining {media_type} titles this run")
            continue
        consecutive_errors[media_type] = 0
        tally[status] += 1
        if status == "notfound":
            print(f"  ^ no {media_type} match for: {title}")
        else:  # created or exists -> remember the resolved note path
            cache[key] = add_media.note_path(media_type, metadata["title"])

    save_cache(cache)
    print(f"\nDone: {tally['created']} created, {tally['exists']} already existed, "
          f"{tally['cached']} cached, {tally['notfound']} not found, "
          f"{tally['error']} errored, {tally['skipped']} skipped")


if __name__ == "__main__":
    main()
