# Personal Knowledge Management (PKMS)

Code I use to interact with my personal [obsidian](http://obsidian.md/) vault.

The scripts operate on the vault at `~/src/gstvolvr/vida` (set in `bin/util.py`).

## Setup

```sh
python3 -m venv venv
venv/bin/pip install -r requirements.txt
```

Run every script with the repo's venv from the repo root: `venv/bin/python bin/<script>.py`.
Cover downscaling uses `sips`, so the media scripts expect macOS.

## Capabilities

### Media tracking (books, movies, TV)

| Script | What it does |
|---|---|
| `bin/add_media.py` | Looks up one title and creates a note in `media/books/`, `media/movies/` or `media/shows/` from the matching vault template. Books come from OpenLibrary; movies and TV come from an unofficial IMDb/JustWatch API. |
| `bin/backfill.py` | Creates notes for every title listed in `backfill.txt`. Notes that already exist are skipped, so it is safe to re-run. One failed title does not stop the batch, and if an API fails 3 times in a row, the rest of that media type is skipped for the run. |
| `bin/localize_covers.py` | Downloads remote cover images into `content/covers/`, shrinks them to 400px wide and points the notes at the local copies. `add_media.py` already does this for new notes. Run this script to retry if a cover download failed (e.g. a 502 from OpenLibrary): `venv/bin/python bin/localize_covers.py book`. |

### Daily notes ("pensieve") and photos

| Script | What it does |
|---|---|
| `bin/journal_to_pensieve.py` | Imports an Apple Journal HTML export (`~/Downloads/AppleJournalEntries`) into day notes, copies photos into `content/<yymmdd>/` and converts HEIC to JPEG. It keeps any writing already in a note. Supports `--dry-run`. |
| `bin/organize_photos.py` | Moves photos dropped into the top level of `content/` into per-day `content/<yymmdd>/` folders and updates the links. Dry-run by default; `--apply` to write. |
| `bin/gridify_photos.py` | Turns runs of stacked image embeds into a Markdown table so Obsidian shows them as a grid. Dry-run by default; `--apply`, `--cols N`. |
| `bin/strip_broken_photos.py` | Removes dead `file://` photo links from old day notes. Dry-run by default; `--apply`. |
| `bin/prune_empty_pensieve.py` | Deletes day notes that are empty (no body and no people, locations or tags). Dry-run by default; `--apply`, `--include-metadata`. |
| `bin/photo_manifest.py` | Writes `photo_manifest.json` / `.tsv`, which record which photo files each day note referenced. Run it before stripping links so they can be re-linked later. |
| `bin/add_photos.py` | (Legacy) Appends photo grids from `~/photos/<year>/<month>/<day>` to day notes. |
| `bin/add_metadata.py` | (Legacy) Adds locations (from photo GPS via geopy/Nominatim) and people links to day-note frontmatter. |

### Email

| Script | What it does |
|---|---|
| `bin/mail_to_vault.py` | Turns every email in an Apple Mail mailbox (default: the `media` folder of the `iCloud` account; change with `--mailbox` / `--account`) into a note in `media/highlights/newsletters/`, with Web Clipper-style frontmatter (`title`, `source`, `author`, `published`, `created`, `description`, `tags`). Images are downloaded into the vault and shrunk to 1000px wide (tracking pixels, spacers and small icons are dropped), and they go with attachments into `content/newsletters/<yymmdd>/`. Use `--images link` to keep images online instead, or `--images none` to drop them. `source` is a `message://` link that opens the email in Mail. Emails already imported (matched by `source`) are skipped, and nothing in Mail is ever changed. Emails with fewer than 100 prose words are skipped (`--min-words N` to change, `0` to keep everything). Prose words are words in real paragraphs of 8 or more words that are mostly not links, so subscribe/share buttons, bylines and footers don't count. Dry-run by default; `--apply`, `--limit N`, `--eml FILE...`, `--debug` (prints each email's structure and word counts, but none of its text, to diagnose missing text). The first run asks macOS to let your terminal control Mail. |

### Linking

| Script | What it does |
|---|---|
| `bin/scan_for_wikipedia_urls.py` | Replaces `{{Token}}` placeholders in notes with links to the matching Wikipedia article. Work in progress. |

## Adding books, movies and TV

**Batch (recommended):** add titles to `backfill.txt` under the right section, then run:

```sh
venv/bin/python bin/backfill.py
```

```text
# books
Project Hail Mary

# movies
Spider-Man: No Way Home

# tv
The Bear
```

- Sections are `# books`, `# movies` and `# tv`. Any other `#` line is treated as a comment.
- Titles can contain colons. Use one title per line.
- The script prints a summary when it finishes: created, already existed, cached, not found, errored and skipped.
- If you pass a path, it reads that file instead of `backfill.txt`: `venv/bin/python bin/backfill.py other_list.txt`.

**Single title:**

```sh
venv/bin/python bin/add_media.py book  "Project Hail Mary"
venv/bin/python bin/add_media.py movie "Dune: Part Two"
venv/bin/python bin/add_media.py tv    "The Bear"
```

The type also accepts aliases: `books`, `movies`, `film`, `show`, `shows`, `series`.

### Known quirks

- **Books not found:** OpenLibrary returns poor top results for short or common titles, so weak matches are rejected and reported as "not found". Use the exact published title, including any subtitle. Don't add the author: the query is compared against the book's title only, so extra words lower the match. If a title still isn't found, create its note by hand.
- **Movies/TV:** the API ignores the year, so remakes can resolve to the wrong version, and the director is always "Unknown". Fix either one by hand in the note's frontmatter.
