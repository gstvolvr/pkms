"""Download remote media covers into the vault and rewrite notes to embed them locally.

Walks media/books and media/movies, and for any note whose `cover` frontmatter is a
remote URL, downloads the image into content/covers/<note>.jpg, downscales it, and
rewrites both the frontmatter `cover` and the body embed to a local wikilink.

Idempotent: notes whose cover is already a local [[wikilink]] are skipped.
Usage: python bin/localize_covers.py [book|movie]   (default: both)
"""
import os
import re
import sys
import subprocess
import mimetypes
import requests
import frontmatter
import util

COVERS_DIR = os.path.join(util.BASE_PATH, "content", "covers")
MAX_WIDTH = 400  # px; posters/covers display <=150px, so this is plenty
EMBED_RE = re.compile(r"!\[[^\]]*\]\((https?://[^)]+)\)")


def _ext_for(url, resp):
    for cand in (os.path.splitext(url.split("?")[0])[1], mimetypes.guess_extension(resp.headers.get("content-type", "").split(";")[0].strip() or "")):
        if cand and cand.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            return ".jpg" if cand.lower() == ".jpeg" else cand.lower()
    return ".jpg"


def download_cover(url, stem):
    os.makedirs(COVERS_DIR, exist_ok=True)
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    ext = _ext_for(url, resp)
    filename = f"{stem}{ext}"
    path = os.path.join(COVERS_DIR, filename)
    with open(path, "wb") as f:
        f.write(resp.content)
    # Downscale in place (no-op if already narrower). sips ships with macOS.
    subprocess.run(["sips", "--resampleWidth", str(MAX_WIDTH), path],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return filename


def localize_note(path):
    post = frontmatter.load(path)
    cover = post.get("cover")
    if not cover or not isinstance(cover, str) or not cover.startswith(("http://", "https://")):
        return "skip"  # missing, or already local
    stem = os.path.splitext(os.path.basename(path))[0]
    try:
        filename = download_cover(cover, stem)
    except Exception as e:
        print(f"  FAILED {stem}: {e}")
        return "fail"
    post["cover"] = f"[[{filename}]]"
    # Rewrite the body embed (keep any |150 sizing that follows in the template)
    post.content = EMBED_RE.sub(f"![[{filename}|150]]", post.content)
    with open(path, "wb") as f:
        frontmatter.dump(post, f)
    print(f"  localized {stem} -> {filename}")
    return "ok"


def main():
    kinds = [sys.argv[1] + "s"] if len(sys.argv) > 1 else ["books", "movies"]
    tally = {"ok": 0, "skip": 0, "fail": 0}
    for kind in kinds:
        folder = os.path.join(util.BASE_PATH, "media", kind)
        if not os.path.isdir(folder):
            continue
        print(f"== {kind} ==")
        for name in sorted(os.listdir(folder)):
            if name.endswith(".md"):
                tally[localize_note(os.path.join(folder, name))] += 1
    print(f"\nDone: {tally['ok']} localized, {tally['skip']} skipped, {tally['fail']} failed")


if __name__ == "__main__":
    main()
