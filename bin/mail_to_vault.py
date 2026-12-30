"""Import emails from an Apple Mail mailbox into the vault as Markdown notes.

Mail.app is queried with JavaScript for Automation (osascript) for each message's
raw source and the text Mail displays for it. The HTML body is cleaned (hidden
preview text dropped, layout tables flattened) and converted to Markdown; if the
plain-text part or Mail's own text has clearly more words, that is used instead.
Images are kept as Obsidian embeds: ones built into the email, and (by default)
remote ones downloaded into the vault, shrunk to 1000px wide; tracking pixels,
spacers and tiny icons are dropped. Images and real attachments go into
content/newsletters/<yymmdd>/.

Notes land in <vault>/media/highlights/newsletters/ as "<subject>.md", with the same frontmatter the
Obsidian Web Clipper uses for articles (title, source, author, published, created,
description, tags). `source` is a message:// link that opens the email in Mail; it
also identifies the email, so messages already imported are skipped and the script
is safe to re-run. Mail itself is never modified.

The first run asks macOS for permission to let your terminal control Mail
(System Settings > Privacy & Security > Automation).

Usage:
  venv/bin/python bin/mail_to_vault.py                      # dry run, iCloud mailbox "media"
  venv/bin/python bin/mail_to_vault.py --apply              # write notes
  venv/bin/python bin/mail_to_vault.py --account Gmail --mailbox Receipts --apply
  venv/bin/python bin/mail_to_vault.py --eml a.eml b.eml    # import exported .eml files instead
"""
import argparse
import datetime
import hashlib
import json
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import quote, urlparse

import frontmatter
import html2text
import requests
from bs4 import BeautifulSoup

from util import BASE_PATH

NEWSLETTER_DIR = os.path.join(BASE_PATH, "media", "highlights", "newsletters")
TAGS = ["newsletter"]
DESCRIPTION_CHARS = 300
CONTENT_DIR = os.path.join(BASE_PATH, "content", "newsletters")  # images + attachments, per day
MAX_IMAGE_WIDTH = 1000   # px; larger downloaded images are shrunk with sips
TINY_IMAGE = 64          # px; images shown this small (either side) are logos/avatars/icons/badges
MIN_IMAGE_BYTES = 200    # anything smaller is a tracking pixel
MIN_WORDS = 100          # default: skip emails with fewer prose words than this
PROSE_MIN_WORDS = 8      # a paragraph shorter than this is chrome ("Share", "Dec 18", an address line)
PROSE_MAX_LINKED = 0.5   # ...as is one where more than half the words are link text

# Collect the raw source of every message in the named mailbox of the named
# account. Both names are matched case-insensitively. On a miss, return the
# available account / mailbox names so the error can say what exists.
JXA = r"""
function run(argv) {
  const want = argv[0].toLowerCase(), acct = argv[1].toLowerCase();
  const Mail = Application('Mail');
  const accounts = Mail.accounts().filter(a => a.name().toLowerCase() === acct);
  if (!accounts.length)
    return JSON.stringify({error: 'account', names: Mail.accounts().map(a => a.name())});
  const all = [], boxes = [];
  accounts.forEach(a => a.mailboxes().forEach(b => {
    all.push(b.name());
    if (b.name().toLowerCase() === want) boxes.push(b);
  }));
  if (!boxes.length) return JSON.stringify({error: 'mailbox', names: all});
  const limit = parseInt(argv[2], 10) || 0;
  let msgs = [];
  boxes.forEach(b => { msgs = msgs.concat(b.messages()); });
  if (limit) msgs = msgs.slice(0, limit);
  console.log(`Found the mailbox: fetching ${msgs.length} message(s)...`);
  const messages = [];
  msgs.forEach((m, i) => {
    let text = null;
    try { text = m.content(); } catch (e) {}  // the text Mail itself displays
    messages.push({source: m.source(), text: text});
    if ((i + 1) % 10 === 0 || i + 1 === msgs.length) console.log(`  ${i + 1}/${msgs.length}`);
  });
  return JSON.stringify({messages: messages});
}
"""


def fetch_from_mail(mailbox, account, limit=0):
    """Return [{"source": raw str, "text": Mail's displayed text}] for `mailbox` of `account`.

    Progress lines from the script (console.log goes to stderr) are echoed live;
    stdout goes to a temp file so a large result can't block the pipe.
    """
    print(f'Asking Mail for the "{mailbox}" mailbox in "{account}"...')
    print("  (If nothing happens, look for a macOS dialog asking to let your terminal control Mail.)")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as out:
        proc = subprocess.Popen(
            ["osascript", "-l", "JavaScript", "-e", JXA, mailbox, account, str(limit)],
            stdout=out, stderr=subprocess.PIPE, text=True,
        )
        err_lines = []
        for line in proc.stderr:
            err_lines.append(line)
            print(line.rstrip(), flush=True)
        proc.wait()
        out.seek(0)
        stdout = out.read()
    if proc.returncode != 0:
        err = "".join(err_lines).strip()
        if "-1743" in err:
            sys.exit("macOS blocked access to Mail. Allow your terminal under System Settings > "
                     "Privacy & Security > Automation > Mail, then re-run.")
        sys.exit(f"osascript failed: {err}")
    data = json.loads(stdout)
    if data.get("error") == "account":
        sys.exit(f'No Mail account named "{account}". Accounts: {", ".join(data["names"])}. '
                 'Pass the right one with --account.')
    if data.get("error") == "mailbox":
        sys.exit(f'No mailbox named "{mailbox}" in the {account} account. '
                 f'Mailboxes: {", ".join(data["names"])}')
    return data["messages"]


def parse(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8", errors="surrogateescape")
    return BytesParser(policy=policy.default).parsebytes(raw)


# Zero-width / invisible characters newsletters pad their preview text with.
INVISIBLE = re.compile(r"[​-‏͏­⁠﻿]")
# Inline styles that hide an element (preview text, mobile-only duplicates).
HIDDEN_STYLE = re.compile(r"display:\s*none|mso-hide:\s*all|visibility:\s*hidden", re.I)


def _px(value):
    m = re.match(r"\s*(\d+)", value or "")
    return int(m.group(1)) if m else None


def is_junk_image(img):
    """Tracking pixels, spacers, logos, avatars, icons and button badges, judged by the
    width/height the email displays them at (either side small is enough)."""
    style = img.get("style", "")
    w = _px(img.get("width")) or _px((re.search(r"(?<![-\w])width:\s*(\d+)px", style) or [None, None])[1])
    h = _px(img.get("height")) or _px((re.search(r"(?<![-\w])height:\s*(\d+)px", style) or [None, None])[1])
    return (w is not None and w <= TINY_IMAGE) or (h is not None and h <= TINY_IMAGE)


def image_ext(content_type, url=""):
    ctype = (content_type or "").split(";")[0].strip().lower()
    ext = {"image/jpeg": ".jpg", "image/jpg": ".jpg"}.get(ctype) or mimetypes.guess_extension(ctype)
    if not ext:
        ext = os.path.splitext(urlparse(url).path)[1].lower()
    return ext if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".heic") else ".jpg"


class Images:
    """Turns <img> tags into Obsidian embeds.

    mode "download": remote images are fetched and stored in the vault (falling back to
    a remote link if the download fails); "link": remote images stay remote links;
    "none": images are dropped. Images embedded in the email itself (cid:) are always
    stored. Nothing is written until flush(), so a body that ends up unused leaves no
    stray files.
    """

    def __init__(self, msg, folder, mode="download"):
        self.folder, self.mode = folder, mode
        self.cids = {str(p["Content-ID"]).strip("<> "): p for p in msg.walk()
                     if p["Content-ID"] and p.get_content_maintype() == "image"}
        self.used_cids = set()
        self.pending = {}  # path -> bytes
        self.stats = {"kept": 0, "linked": 0, "junk": 0, "failed": 0}

    def embed(self, img):
        """Markdown for this <img>, or "" to drop it."""
        src = (img.get("src") or "").strip()
        if self.mode == "none" or not src:
            return ""
        if is_junk_image(img):
            self.stats["junk"] += 1
            return ""
        if src.lower().startswith("cid:"):
            cid = src[4:].strip("<> ")
            part = self.cids.get(cid)
            if part is None:
                self.stats["failed"] += 1
                return ""
            self.used_cids.add(cid)
            return self._store(part.get_payload(decode=True) or b"", image_ext(part.get_content_type()))
        if not src.lower().startswith(("http://", "https://")):
            return ""
        alt = re.sub(r"[\[\]\n]", " ", img.get("alt") or "").strip()
        remote = f"![{alt}]({src})"
        if self.mode == "link":
            self.stats["linked"] += 1
            return remote
        try:
            resp = requests.get(src, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
        except requests.RequestException:
            self.stats["failed"] += 1
            self.stats["linked"] += 1
            return remote
        if not resp.headers.get("content-type", "").startswith("image/") or len(resp.content) < MIN_IMAGE_BYTES:
            self.stats["junk"] += 1
            return ""
        return self._store(resp.content, image_ext(resp.headers.get("content-type"), src))

    def _store(self, data, ext):
        if len(data) < MIN_IMAGE_BYTES:
            self.stats["junk"] += 1
            return ""
        name = hashlib.sha1(data).hexdigest()[:12] + ext  # same image twice -> one file
        self.pending[os.path.join(self.folder, name)] = data
        self.stats["kept"] += 1
        return f"![[{name}]]"

    def flush(self):
        for path, data in self.pending.items():
            if os.path.exists(path):
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
            if path.endswith((".jpg", ".jpeg", ".png")):
                shrink(path)


def shrink(path):
    """Downscale to MAX_IMAGE_WIDTH with sips (macOS), never upscaling."""
    out = subprocess.run(["sips", "-g", "pixelWidth", path], capture_output=True, text=True).stdout
    m = re.search(r"pixelWidth:\s*(\d+)", out)
    if m and int(m.group(1)) > MAX_IMAGE_WIDTH:
        subprocess.run(["sips", "--resampleWidth", str(MAX_IMAGE_WIDTH), path], capture_output=True)


def clean_html(html, images=None):
    """Drop invisible content, swap images for placeholders and flatten layout tables so
    html2text sees plain blocks. Returns (html, {placeholder: markdown})."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["head", "style", "script", "noscript", "title", "meta"]):
        tag.decompose()
    for tag in soup.find_all(lambda t: t.has_attr("hidden") or HIDDEN_STYLE.search(t.get("style", ""))):
        if not tag.decomposed:
            tag.decompose()
    placeholders = {}
    for img in soup.find_all("img"):
        md = images.embed(img) if images else ""
        if not md:
            img.decompose()
            continue
        token = f"XIMG{len(placeholders)}X"
        placeholders[token] = md
        block = soup.new_tag("p")
        block.string = token
        # An embed can't sit inside a link in Obsidian, so put it after the link.
        link = img.find_parent("a")
        if link:
            link.insert_after(block)
            img.decompose()
        else:
            img.replace_with(block)
    # Newsletters use tables for layout, not data: turn every cell/row into a block.
    for tag in soup.find_all(["table", "thead", "tbody", "tfoot", "tr", "td", "th"]):
        tag.name = "div"
    return str(soup), placeholders


def tidy(text):
    text = INVISIBLE.sub("", text).replace(" ", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)                 # trailing spaces / html2text hard breaks
    text = re.sub(r"\[\s*\]\([^)]*\)", "", text)           # links left empty once their image moved out
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_markdown(html, images=None):
    conv = html2text.HTML2Text()
    conv.body_width = 0        # don't hard-wrap lines
    conv.ignore_images = True  # images were already swapped for placeholders
    conv.ignore_tables = True  # belt and braces: no | --- table syntax
    cleaned, placeholders = clean_html(html, images)
    md = conv.handle(cleaned)
    for token, embed in placeholders.items():
        md = md.replace(token, embed)
    return tidy(md)


def word_count(text):
    return len(re.sub(r"\]\([^)]*\)", "]", text or "").split())  # don't count link URLs


LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
EMBED = re.compile(r"!\[\[[^\]]*\]\]")


def prose_blocks(markdown):
    """Paragraphs that read as prose: not headings, at least PROSE_MIN_WORDS words, and not
    mostly link text. Yields each as plain text. Newsletter chrome (subscribe/share/like
    buttons, bylines, dates, footers) fails these tests."""
    for block in re.split(r"\n\s*\n", EMBED.sub("", markdown or "")):
        block = block.strip()
        if not block or block.startswith("#"):
            continue
        linked = sum(len(m.group(1).split()) for m in LINK.finditer(block))
        text = re.sub(r"\s+", " ", LINK.sub(r"\1", block)).strip(" *_>")
        words = len(text.split())
        if words >= PROSE_MIN_WORDS and linked <= words * PROSE_MAX_LINKED:
            yield text


def prose_words(markdown):
    return sum(len(b.split()) for b in prose_blocks(markdown))


def body_parts(msg, subtype):
    """All inline text/<subtype> parts, including ones in multipart/mixed or forwarded mail."""
    return [p for p in msg.walk()
            if p.get_content_type() == f"text/{subtype}" and p.get_content_disposition() != "attachment"]


def body_candidates(msg, mail_text=None, images=None):
    """{name: text} for each way of getting the body: HTML, plain-text part, Mail's own text."""
    cands = {}
    html = [p.get_content() for p in body_parts(msg, "html")]
    if html:
        cands["html"] = "\n\n".join(html_to_markdown(h, images) for h in html)
    plain = [p.get_content() for p in body_parts(msg, "plain")]
    if plain:
        cands["plain"] = tidy("\n\n".join(plain))
    if mail_text:
        cands["mail"] = tidy(mail_text)
    return cands


def pick_body(cands):
    """Prefer the HTML conversion (it keeps links and headings) unless another source has
    clearly more words, which means the HTML lost text."""
    if not cands:
        return None, ""
    best = max(cands, key=lambda k: word_count(cands[k]))
    if "html" in cands and word_count(cands["html"]) * 1.2 >= word_count(cands[best]):
        best = "html"
    return best, cands[best]


def debug_report(i, msg, cands, chosen, images):
    """Structure and sizes only, never any of the email's wording."""
    print(f"--- message {i}")
    for part in msg.walk():
        payload = part.get_payload(decode=True)
        size = f"{len(payload)} bytes" if payload is not None else "container"
        disp = part.get_content_disposition() or "-"
        print(f"    {part.get_content_type():28} {disp:10} {size}")
    counts = ", ".join(f"{k}={word_count(v)} words" for k, v in cands.items()) or "no body found"
    print(f"    candidates: {counts}; using: {chosen} ({prose_words(cands.get(chosen))} prose words)")
    print("    images: " + ", ".join(f"{k}={v}" for k, v in images.stats.items()))


def attachments(msg: EmailMessage, skip_cids=()):
    """Yield (filename, bytes) for real attachments (not inline images used in the body)."""
    for part in msg.iter_attachments():
        name = part.get_filename()
        if not name or part.get_content_disposition() == "inline":
            continue
        if part["Content-ID"] and str(part["Content-ID"]).strip("<> ") in skip_cids:
            continue
        yield name, part.get_payload(decode=True) or b""


def safe_filename(s, limit=80):
    s = re.sub(r'[\\/:*?"<>|#^\[\]]', "", s or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s[:limit].rstrip(" .") or "untitled"


def message_url(msg):
    """message:// link that opens this email in Apple Mail (None without a Message-ID)."""
    mid = str(msg.get("Message-ID", "")).strip()
    if not mid:
        return None
    if not mid.startswith("<"):
        mid = f"<{mid}>"
    return "message://" + quote(mid, safe="@")


def sender_name(msg):
    name, addr = parseaddr(str(msg.get("From", "")))
    return name.strip() or addr


def description(markdown):
    """First substantial prose paragraph (25+ words, so not a teaser line or epigraph),
    trimmed to DESCRIPTION_CHARS."""
    paras = list(prose_blocks(markdown))
    if not paras:
        return ""
    para = next((p for p in paras if len(p.split()) >= 25), paras[0])
    if len(para) > DESCRIPTION_CHARS:
        para = para[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + "…"
    return para


def existing_sources(folder):
    sources = set()
    if not os.path.isdir(folder):
        return sources
    for f in os.listdir(folder):
        if f.endswith(".md"):
            try:
                src = frontmatter.load(os.path.join(folder, f)).get("source")
            except Exception:
                continue
            if src:
                sources.add(str(src))
    return sources


def email_date(msg):
    try:
        return parsedate_to_datetime(str(msg["Date"]))
    except Exception:
        return None


def content_folder(dt):
    return os.path.join(CONTENT_DIR, (dt or datetime.datetime.now()).strftime("%y%m%d"))


def build_note(msg, body, out_dir, apply, skip_cids=()):
    """Return (note_path, note_text) and copy attachments when `apply`."""
    subject = str(msg.get("Subject", "")).strip() or "(no subject)"
    dt = email_date(msg)

    base = safe_filename(subject)
    path = os.path.join(out_dir, base + ".md")
    n = 2
    while os.path.exists(path):  # two emails, same day and subject
        path = os.path.join(out_dir, f"{base} ({n}).md")
        n += 1

    embeds = []
    for name, data in attachments(msg, skip_cids):
        name = safe_filename(name, limit=120)
        dest_dir = content_folder(dt)
        dest = os.path.join(dest_dir, name)
        if apply:
            os.makedirs(dest_dir, exist_ok=True)
            if not os.path.exists(dest):
                with open(dest, "wb") as fh:
                    fh.write(data)
        embeds.append(f"![[{name}]]")

    author = sender_name(msg)
    post = frontmatter.Post(
        body + "\n",
        title=subject,
        source=message_url(msg),
        author=[f"[[{author}]]"] if author else [],
        published=dt.date() if dt else None,
        created=datetime.date.today(),
        description=description(body),
        tags=TAGS,
    )
    if embeds:
        post.content += "\n## Attachments\n\n" + "\n".join(embeds) + "\n"
    return path, frontmatter.dumps(post, sort_keys=False) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mailbox", default="media", help='mailbox to import, any case (default: "media")')
    ap.add_argument("--account", default="iCloud", help='Mail account it is in, any case (default: "iCloud")')
    ap.add_argument("--eml", nargs="+", metavar="FILE", help="import these .eml files instead of asking Mail")
    ap.add_argument("--limit", type=int, default=0, help="only fetch the first N messages from Mail")
    ap.add_argument("--apply", action="store_true", help="write notes (default is a dry run)")
    ap.add_argument("--images", choices=["download", "link", "none"], default="download",
                    help="download images into the vault (default), link to them online, or drop them")
    ap.add_argument("--min-words", type=int, default=MIN_WORDS, metavar="N",
                    help=f"skip emails with fewer than N prose words, i.e. words in real paragraphs, "
                         f"not buttons, bylines or footers (default: {MIN_WORDS}; 0 keeps all)")
    ap.add_argument("--debug", action="store_true",
                    help="print each email's structure and word counts (no email text) to diagnose missing text")
    args = ap.parse_args()

    if args.eml:
        items = [{"source": open(p, "rb").read(), "text": None} for p in args.eml]
    else:
        items = fetch_from_mail(args.mailbox, args.account, args.limit)

    out_dir = NEWSLETTER_DIR
    seen = existing_sources(out_dir)
    if args.apply:
        os.makedirs(out_dir, exist_ok=True)

    written = skipped = short = 0
    for i, item in enumerate(items, 1):
        msg = parse(item["source"])
        src = message_url(msg)
        if src and src in seen:
            skipped += 1
            continue
        # A dry run never downloads: remote images are just counted as links.
        mode = "link" if (args.images == "download" and not args.apply) else args.images
        images = Images(msg, content_folder(email_date(msg)), mode)
        cands = body_candidates(msg, item.get("text"), images)
        chosen, body = pick_body(cands)
        if args.debug:
            debug_report(i, msg, cands, chosen, images)
        words = prose_words(body)
        if words < args.min_words:
            short += 1
            subject = str(msg.get("Subject", "")).strip() or "(no subject)"
            print(f"too short ({words} prose words), skipping: {subject}")
            continue
        used = images.used_cids if chosen == "html" else ()  # else keep them as attachments
        path, text = build_note(msg, body, out_dir, args.apply, used)
        if args.apply:
            if chosen == "html":  # other bodies don't reference the images
                images.flush()
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        if src:
            seen.add(src)
        written += 1
        print(("wrote " if args.apply else "would write ") + os.path.relpath(path, BASE_PATH))

    verb = "Wrote" if args.apply else "Would write"
    print(f"{verb} {written} note(s); skipped {skipped} already imported, "
          f"{short} under {args.min_words} prose words.")
    if not args.apply:
        print("(dry run — pass --apply to write)")


if __name__ == "__main__":
    main()
