import requests
import sys
import os
import re
import frontmatter
import util
import html
import localize_covers
from difflib import SequenceMatcher

OPEN_LIBRARY_URL = "https://openlibrary.org/search.json"
# The /search endpoint is broken server-side (SERVER_FAILURE_25); /justwatch works.
IMDB_OT_URL = "https://imdb.iamidiotareyoutoo.com/justwatch"
# Fail fast if an API is slow/unreachable instead of hanging on the OS TCP timeout.
REQUEST_TIMEOUT = 15

# OpenLibrary's top hit is often a wrong book for short/common titles, so only
# accept a result whose title actually resembles the query.
TITLE_MATCH_THRESHOLD = 0.6


# Companion books (summaries/guides) pollute results; never match these.
_COMPANION_RE = re.compile(
    r"\b(summary|summaries|study guide|sparknotes|analysis|workbook|conversation starters|quicklet)\b")


def _normalize_title(text):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", (text or "").lower())).strip()


def _title_score(query, title):
    q, t = _normalize_title(query), _normalize_title(title)
    if not q or not t:
        return 0.0
    if q == t:
        return 1.0
    ratio = SequenceMatcher(None, q, t).ratio()
    if q in t or t in q:  # one contains the other (e.g. "Speed and Scale")
        return max(ratio, 0.9)
    return ratio


def search_book(query):
    params = {"q": query, "limit": 5}
    response = requests.get(OPEN_LIBRARY_URL, params=params, timeout=REQUEST_TIMEOUT)
    if response.status_code == 200:
        data = response.json()
        docs = [d for d in data.get("docs", [])
                if not _COMPANION_RE.search(_normalize_title(d.get("title")))]
        if docs:
            # Pick the closest title match rather than blindly the first result.
            doc = max(docs, key=lambda d: _title_score(query, d.get("title")))
            if _title_score(query, doc.get("title")) < TITLE_MATCH_THRESHOLD:
                return None
            title = doc.get("title")
            author = ", ".join(doc.get("author_name", ["Unknown"]))
            year = doc.get("first_publish_year", "Unknown")
            isbn = doc.get("isbn", [""])[0]
            cover_id = doc.get("cover_i")
            cover_url = f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg" if cover_id else ""
            return {
                "title": title,
                "author": author,
                "year": year,
                "isbn": isbn,
                "cover": cover_url
            }
    return None

def _search_justwatch(query, want_type):
    """Look up a MOVIE or SHOW on the justwatch endpoint.

    Returns the first result of the requested type (so a movie query can't return a
    show, or vice versa). Note: results are ranked by relevance and ignore any year
    in the query, so remakes may need a manual override.
    """
    response = requests.get(IMDB_OT_URL, params={"q": query}, timeout=REQUEST_TIMEOUT)
    if response.status_code != 200:
        return None
    results = response.json().get("description") or []
    res = next((r for r in results if r.get("type") == want_type), None)
    if res is None:
        return None
    posters = res.get("photo_url") or []
    return {
        "title": res.get("title"),
        "year": res.get("year"),
        "imdb_id": res.get("imdbId"),
        "cover": posters[0] if posters else "",
        "director": "Unknown"  # This API doesn't provide director in search
    }

def search_movie(query):
    return _search_justwatch(query, "MOVIE")

def search_show(query):
    return _search_justwatch(query, "SHOW")

# Maps a media type to its search function (used by add_media and backfill.py).
SEARCHERS = {
    "book": search_book,
    "movie": search_movie,
    "show": search_show,
}

def note_path(media_type, title):
    """The note path a given (resolved) title would be written to."""
    safe_title = "".join([c for c in title if c.isalnum() or c in (" ", "-", "_")]).strip()
    return os.path.join(util.BASE_PATH, "media", f"{media_type}s", f"{safe_title}.md")

def create_media_file(media_type, metadata):
    """Create a note for the given metadata. Returns 'notfound', 'exists', or 'created'."""
    if not metadata:
        print(f"No metadata found for {media_type}")
        return "notfound"

    template_path = os.path.join(util.BASE_PATH, "templates", f"{media_type}.md")
    output_dir = os.path.join(util.BASE_PATH, "media", f"{media_type}s")
    os.makedirs(output_dir, exist_ok=True)

    file_path = note_path(media_type, metadata["title"])

    if os.path.exists(file_path):
        print(f"File already exists: {file_path}")
        return "exists"

    with open(template_path, "r") as f:
        content = f.read()

    # Simple template replacement. String fields are wrapped in double quotes in
    # the templates so values containing ":" (e.g. "Spider-Man: No Way Home") stay
    # valid YAML; escape any backslash/quote in the value so that holds.
    for key, value in metadata.items():
        safe = str(value).replace("\\", "\\\\").replace('"', '\\"')
        content = content.replace(f"{{{{{key}}}}}", safe)

    with open(file_path, "w") as f:
        f.write(content)

    # Download the cover into the vault and rewrite the note to embed it locally.
    localize_covers.localize_note(file_path)

    print(f"Created {media_type} note: {file_path}")
    return "created"

# Accept a few friendly aliases for the media type.
TYPE_ALIASES = {
    "book": "book", "books": "book",
    "movie": "movie", "movies": "movie", "film": "movie",
    "tv": "show", "show": "show", "shows": "show", "series": "show",
}

def main():
    if len(sys.argv) < 3:
        print("Usage: python add_media.py <book|movie|tv> <query>")
        sys.exit(1)

    media_type = TYPE_ALIASES.get(sys.argv[1].lower())
    query = html.unescape(" ".join(sys.argv[2:]))

    if media_type is None:
        print(f"Unknown media type: {sys.argv[1]}")
        return

    create_media_file(media_type, SEARCHERS[media_type](query))

if __name__ == "__main__":
    main()
