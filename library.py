#!/usr/bin/env python3
"""library - your own search index over the material you gather. Jarvis and Elmer search it instead of the web.

  library search <words>        best passages, grouped by document (full text + meaning)
  library read <id> [part]      a document's text by its #id from search, in parts of ~6000 characters
  library add <url>             a web page -> a note in Library/Web/; a PDF/Word/Excel link -> downloaded into Library/
  library add <file>            copy a file into Library/ and index it (the original stays where it is)
  library add-download [name]   copy the newest PDF/document in ~/Downloads (or the one matching name) into Library/
  library add-site <url> [--max 50] [--background]
                                save up to N pages (and PDFs) of one site into Library/Sites/<site>/, then index
  library ocr <id>              recognise the text of a scanned library PDF (Pagbabasa, in the background)
  library index                 index new and changed files now (a timer does this every 15 minutes)
  library status                what's indexed, and where

What's indexed: your Library folder (PARA Brain/Library) and every "Clippings" folder in your vaults (where the
Obsidian Web Clipper saves), as listed in ~/.config/assistant/library.json. Markdown, text, HTML, Word (.docx),
PowerPoint (.pptx), Excel (.xlsx), CSV/TSV and PDF files (PDFs with real text; scanned ones need text recognition
first: library ocr <id>). Hidden files and anything that looks like a secret are skipped.

Only `library add` and `add-site` go online: public addresses only, an honest client name, and add-site follows
the site's robots.txt with at least a second between pages, staying on that site and below the address you gave.
Sites that block programs are reported, not worked around: save those from your browser (Obsidian Web Clipper).
"""
import array
import html
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "assistant" / "library.json"
FILES_CONF = CONFIG.parent / "files.json"
DB = Path(os.environ.get("LIBRARY_DB") or Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share")
          / "assistant" / "library.db")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
EXT = {".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".docx", ".pptx", ".csv", ".tsv", ".xlsx"}
SECRET = re.compile(r"(secret|token|credential|password|passwd|private[_-]?key|api[_-]?key|\.env($|\.)|"
                    r"client_secret|id_rsa|id_ed25519)", re.I)
PASSAGE_WORDS = 220
PART = 6000


# ------------------------------------------------------------------ config
def config():
    try:
        c = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    inbox = Path(os.path.expanduser(c["inbox"])) if c.get("inbox") else None
    folders = [Path(os.path.expanduser(f)) for f in c.get("folders", [])]
    if inbox:
        folders.insert(0, inbox)
    # every vault's Clippings folder (the Obsidian Web Clipper's default), found each run
    try:
        roots = json.loads(FILES_CONF.read_text(encoding="utf-8")).get("read", [])
    except (OSError, ValueError):
        roots = []
    for r in roots:
        clip = Path(r) / "Clippings"
        if clip.is_dir():
            folders.append(clip)
    seen, out = set(), []
    for f in folders:
        k = str(f.resolve()) if f.exists() else str(f)
        if k not in seen:
            seen.add(k)
            out.append(f)
    return inbox, out, c.get("embed_model") or "nomic-embed-text"


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, path TEXT UNIQUE, title TEXT, url TEXT,
                                        kind TEXT, mtime REAL, size INTEGER, words INTEGER, indexed TEXT);
        CREATE TABLE IF NOT EXISTS passages(id INTEGER PRIMARY KEY, doc INTEGER, n INTEGER, loc TEXT, text TEXT);
        CREATE INDEX IF NOT EXISTS passages_doc ON passages(doc);
        CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(pid UNINDEXED, text);
        CREATE TABLE IF NOT EXISTS vecs(pid INTEGER PRIMARY KEY, model TEXT, vec BLOB);
    """)
    return db


# ------------------------------------------------------------------ reading files
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "aside", "button", "iframe", "template"}
    BLOCK = {"p", "div", "br", "li", "tr", "section", "article", "td", "th", "blockquote", "pre", "h1", "h2", "h3",
             "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title, self.in_title, self.meta = [], 0, "", False, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("content"):
            k = (a.get("property") or a.get("name") or "").lower()
            if k:
                self.meta.setdefault(k, a["content"].strip())
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in self.BLOCK and not self.skip:
            self.out.append("\n" + ("## " if tag in ("h1", "h2", "h3") else ""))

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self.in_title = False

    def handle_data(self, d):
        if self.in_title:
            self.title += d
        elif not self.skip:
            self.out.append(d)

    def text(self):
        lines = [" ".join(l.split()) for l in "".join(self.out).split("\n")]
        return "\n".join(l for l in lines if l and l != "##")


def html_text(html):
    p = _Text()
    p.feed(html)
    return " ".join(p.title.split()), p.text(), p.meta


def frontmatter(text):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            fm[m.group(1).lower()] = m.group(2).strip().strip("'\"")
    return fm, text[end + 4:].lstrip("\n")


def extract(path: Path):
    """(title, url, [(locator, text)]) for a file; locators are pages for PDFs and headings elsewhere."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        import pymupdf  # Gisa's Python has it; without it PDFs are skipped
        with pymupdf.open(str(path)) as doc:
            title = (doc.metadata or {}).get("title") or path.stem
            return title, "", [(f"p. {i + 1}", page.get_text("text")) for i, page in enumerate(doc)]
    if ext == ".docx":
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        paras = [_xml_text(p) for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)]
        return path.stem, "", [("", "\n".join(p for p in paras if p.strip()))]
    if ext == ".pptx":
        return path.stem, "", _pptx(path)
    if ext in (".csv", ".tsv"):
        return path.stem, "", _table_sections("table", _csv_rows(path))
    if ext == ".xlsx":
        return path.stem, "", [s for name, rows in _xlsx(path) for s in _table_sections(name, rows)]
    raw = path.read_text(encoding="utf-8", errors="replace")
    if ext in (".html", ".htm"):
        title, text, meta = html_text(raw)
        return title or path.stem, meta.get("og:url", ""), [("", text)]
    fm, body = frontmatter(raw)
    title = fm.get("title") or next((l.lstrip("# ").strip() for l in body.splitlines() if l.startswith("# ")),
                                    path.stem)
    url = fm.get("source") or fm.get("url") or ""
    sections, head, buf = [], "", []
    for line in body.splitlines():
        if re.match(r"^#{1,3}\s", line):
            if buf:
                sections.append((head, "\n".join(buf)))
            head, buf = line.lstrip("# ").strip()[:60], []
        else:
            buf.append(line)
    if buf:
        sections.append((head, "\n".join(buf)))
    return title, url, sections


def _xml_text(xml):
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def _pptx(path):
    """One section per slide (with its notes), in slide order."""
    with zipfile.ZipFile(path) as z:
        names = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                       key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
        out = []
        for i, n in enumerate(names, 1):
            xml = z.read(n).decode("utf-8", "replace")
            text = [_xml_text(t) for t in re.findall(r"<a:t>(.*?)</a:t>", xml, re.S)]
            note = f"ppt/notesSlides/notesSlide{i}.xml"
            if note in z.namelist():
                text += [_xml_text(t) for t in re.findall(r"<a:t>(.*?)</a:t>",
                                                           z.read(note).decode("utf-8", "replace"), re.S)]
            out.append((f"slide {i}", "\n".join(t for t in text if t.strip())))
        return out


MAX_ROWS = 20000


def _csv_rows(path):
    import csv
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel_tab if path.suffix.lower() == ".tsv" else csv.excel
    return [r for _, r in zip(range(MAX_ROWS + 1), csv.reader(raw.splitlines(), dialect))]


def _xlsx(path):
    """[(sheet name, rows)] from an Excel file, using the cells' shown values (formulas' cached results)."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8", "replace"), re.S):
                shared.append("".join(_xml_text(t) for t in re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)))
        book = z.read("xl/workbook.xml").decode("utf-8", "replace")
        rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8", "replace")
        targets = dict(re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"', rels))
        targets.update({k: v for v, k in re.findall(r'Target="([^"]+)"[^>]*Id="([^"]+)"', rels)})
        sheets = []
        for name, rid in re.findall(r'<sheet[^>]*name="([^"]+)"[^>]*r:id="([^"]+)"', book):
            target = targets.get(rid, "")
            target = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if target not in names:
                continue
            xml = z.read(target).decode("utf-8", "replace")
            rows = []
            for row in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S)[:MAX_ROWS + 1]:
                cells = {}
                for ref, attrs, body in re.findall(r'<c r="([A-Z]+)\d+"([^>]*)>(.*?)</c>', row, re.S):
                    v = re.search(r"<v>(.*?)</v>", body, re.S)
                    t = re.search(r't="(\w+)"', attrs)
                    if t and t.group(1) == "s" and v:
                        val = shared[int(v.group(1))] if v.group(1).isdigit() and int(v.group(1)) < len(shared) else ""
                    elif t and t.group(1) == "inlineStr":
                        val = "".join(_xml_text(x) for x in re.findall(r"<t[^>]*>(.*?)</t>", body, re.S))
                    else:
                        val = _xml_text(v.group(1)) if v else ""
                    col = 0
                    for ch in ref:
                        col = col * 26 + ord(ch) - 64
                    cells[col - 1] = val
                if cells:
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            sheets.append((html.unescape(name), rows))
        return sheets


def _table_sections(name, rows, per=40):
    """Rows as 'Header: value; …' lines, 40 rows per section, so a passage reads like a record."""
    rows = [[c.strip() for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    head, body = rows[0], rows[1:]
    if not body or sum(1 for c in head if c and not re.fullmatch(r"[\d.,%-]+", c)) < max(1, len(head) // 2):
        head, body = [f"col{i + 1}" for i in range(max(len(r) for r in rows))], rows   # no header row
    out = []
    for i in range(0, len(body), per):
        lines = ["; ".join(f"{h or f'col{j + 1}'}: {v}" for j, (h, v) in
                           enumerate(zip(head + [""] * (len(r) - len(head)), r)) if v) for r in body[i:i + per]]
        out.append((f"{name} rows {i + 2}-{i + 1 + len(body[i:i + per])}", "\n".join(lines)))
    return out


def passages(sections):
    """~220-word passages, never across a page/heading boundary."""
    out = []
    for loc, text in sections:
        words = text.split()
        for i in range(0, len(words), PASSAGE_WORDS):
            chunk = " ".join(words[i:i + PASSAGE_WORDS])
            if len(chunk) >= 12:
                out.append((loc, chunk))
    return out


# ------------------------------------------------------------------ embeddings (optional)
def embed(texts, model):
    out = []
    try:
        for i in range(0, len(texts), 32):
            body = json.dumps({"model": model, "input": texts[i:i + 32]}).encode()
            req = urllib.request.Request(f"{OLLAMA}/api/embed", body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                out += json.load(r)["embeddings"]
    except Exception:  # noqa: BLE001 - model off or not installed: full-text search still works
        return None
    return out


def _pack(v):
    return array.array("f", v).tobytes()


def _unpack(b):
    a = array.array("f")
    a.frombytes(b)
    return a


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


# ------------------------------------------------------------------ indexing
def files(folders):
    for root in folders:
        if not root.is_dir():
            continue
        for d, dirs, names in os.walk(root, onerror=lambda e: None):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__")]
            for n in names:
                p = Path(d) / n
                if not n.startswith(".") and p.suffix.lower() in EXT and not SECRET.search(n) \
                        and not n.endswith(".fulltext.md"):
                    yield p


def index(db, quiet=False, embed_limit=3000):
    inbox, folders, model = config()
    seen, added, removed = set(), 0, 0
    for p in files(folders):
        key = str(p.resolve())
        seen.add(key)
        st = p.stat()
        row = db.execute("SELECT id, mtime, size FROM docs WHERE path=?", (key,)).fetchone()
        if row and row["mtime"] == st.st_mtime and row["size"] == st.st_size:
            continue
        try:
            title, url, sections = extract(p)
        except ImportError:
            continue                                   # a PDF without pymupdf
        except Exception as e:  # noqa: BLE001 - one bad file never stops the run
            if not quiet:
                print(f"  skipped {p.name}: {e}")
            continue
        ps = passages(sections)
        if row:
            _drop(db, row["id"])
        cur = db.execute("INSERT OR REPLACE INTO docs(path, title, url, kind, mtime, size, words, indexed) "
                         "VALUES(?,?,?,?,?,?,?,?)", (key, title.strip()[:200], url, p.suffix.lower().lstrip("."),
                                                     st.st_mtime, st.st_size, sum(len(t.split()) for _, t in ps),
                                                     date.today().isoformat()))
        doc = cur.lastrowid
        for n, (loc, text) in enumerate(ps):
            pid = db.execute("INSERT INTO passages(doc, n, loc, text) VALUES(?,?,?,?)", (doc, n, loc, text)).lastrowid
            db.execute("INSERT INTO passages_fts(pid, text) VALUES(?,?)", (pid, f"{title} {loc} {text}"))
        added += 1
    for row in db.execute("SELECT id, path FROM docs").fetchall():
        if row["path"] not in seen:
            _drop(db, row["id"])
            db.execute("DELETE FROM docs WHERE id=?", (row["id"],))
            removed += 1
    db.commit()
    # meaning search: vectors for passages that don't have one yet (catches up after the AI was off)
    todo = db.execute("SELECT p.id, p.text, d.title FROM passages p JOIN docs d ON d.id=p.doc "
                      "WHERE p.id NOT IN (SELECT pid FROM vecs WHERE model=?) LIMIT ?", (model, embed_limit)).fetchall()
    vecs = embed([f"{r['title']}: {r['text']}" for r in todo], model) if todo else []
    if vecs:
        db.executemany("INSERT OR REPLACE INTO vecs(pid, model, vec) VALUES(?,?,?)",
                       [(r["id"], model, _pack(_norm(v))) for r, v in zip(todo, vecs)])
        db.commit()
    if not quiet:
        print(f"Indexed {added} new or changed, removed {removed}; "
              f"{len(vecs or [])} passages got meaning vectors" + ("" if vecs is not None or not todo else
                                                                     " (embedding model not reachable: later)"))
    return added, removed


def _drop(db, doc):
    for (pid,) in db.execute("SELECT id FROM passages WHERE doc=?", (doc,)).fetchall():
        db.execute("DELETE FROM passages_fts WHERE pid=?", (pid,))
        db.execute("DELETE FROM vecs WHERE pid=?", (pid,))
    db.execute("DELETE FROM passages WHERE doc=?", (doc,))


# ------------------------------------------------------------------ searching
STOP = {"the", "a", "an", "of", "in", "on", "and", "or", "for", "to", "with", "is", "are", "what", "how", "who",
        "do", "does", "we", "our", "about", "from", "by", "at", "be", "it", "this", "that", "which", "have", "has"}


def search(db, query, k=8):
    _, _, model = config()
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1 and w not in STOP]
    scores = {}
    if words:
        fq = " OR ".join(f'"{w}"' for w in words[:16])
        for rank, r in enumerate(db.execute("SELECT pid FROM passages_fts WHERE passages_fts MATCH ? "
                                            "ORDER BY bm25(passages_fts) LIMIT 60", (fq,))):
            scores[r["pid"]] = 1.0 - rank / 80
    q = embed([query], model) if db.execute("SELECT 1 FROM vecs LIMIT 1").fetchone() else None
    if q:
        qv = _norm(q[0])
        sims = []
        for r in db.execute("SELECT pid, vec FROM vecs WHERE model=?", (model,)):
            v = _unpack(r["vec"])
            sims.append((sum(a * b for a, b in zip(qv, v)), r["pid"]))
        for s, pid in sorted(sims, reverse=True)[:60]:
            # with matching words a moderate similarity is enough; by meaning alone it must be close, or
            # every question would "find" something and the user would never hear what's missing
            if (pid in scores and s > 0.45) or s > 0.62:
                scores[pid] = scores.get(pid, 0) * 0.5 + s * 1.2   # meaning counts more; words still help
    best = sorted(scores.items(), key=lambda x: -x[1])
    by_doc = {}
    for pid, s in best:
        r = db.execute("SELECT p.*, d.title, d.url, d.path FROM passages p JOIN docs d ON d.id=p.doc WHERE p.id=?",
                       (pid,)).fetchone()
        if r and r["doc"] not in by_doc:
            by_doc[r["doc"]] = (s, r)
        if len(by_doc) == k:
            break
    return list(by_doc.values())


def show(db, query):
    hits = search(db, query)
    if not hits:
        n = db.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        print(f"Nothing in your library matches: {query} ({n} documents indexed).\n"
              "Tell the user what to gather for this (which kind of source, from where), so they can add it.")
        return 1
    print(f"Library results for: {query}  (read one with library_read and its #id)\n")
    for s, r in hits:
        where = r["url"] or r["path"]
        loc = f", {r['loc']}" if r["loc"] else ""
        snippet = r["text"][:320] + ("…" if len(r["text"]) > 320 else "")
        print(f"#{r['doc']} {r['title']}{loc}\n   {where}\n   {snippet}\n")
    return 0


def read(db, doc, part=1):
    r = db.execute("SELECT * FROM docs WHERE id=?", (doc,)).fetchone()
    if not r:
        print(f"No document #{doc}. Use library_search first.")
        return 1
    rows = db.execute("SELECT loc, text FROM passages WHERE doc=? ORDER BY n", (doc,)).fetchall()
    text, last = [], None
    for row in rows:
        if row["loc"] and row["loc"] != last:
            text.append(f"\n[{row['loc']}]")
            last = row["loc"]
        text.append(row["text"])
    text = "\n".join(text).strip()
    n = max(1, -(-len(text) // PART))
    part = min(max(1, part), n)
    print(f"#{doc} {r['title']}\n{r['url'] or r['path']}  (part {part} of {n})\n")
    print(text[(part - 1) * PART:part * PART])
    if part < n:
        print(f"\n[… more: read part {part + 1}]")
    return 0


# ------------------------------------------------------------------ saving a link
def _web():
    """ai-web (installed next to this file): the safe fetcher (public addresses only, honest client name)."""
    here = Path(__file__).resolve().parent
    web_py = next((p for p in (here / "ai_web.py", here / "ai-web") if p.exists()), None)
    if web_py is None:
        return None
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("ai_web", str(web_py))
    spec = importlib.util.spec_from_loader("ai_web", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def blocked_help(inbox):
    return ("This site blocks programs (it only answers real browsers). Save it from your browser instead: "
            "the Obsidian Web Clipper (it goes to Clippings/), or save/print pages into "
            f"{inbox}. The library indexes them within 15 minutes (or now: library index).")


def _unique(path: Path) -> Path:
    """Never overwrite: report.pdf -> report (2).pdf."""
    i, out = 2, path
    while out.exists():
        out = path.with_name(f"{path.stem} ({i}){path.suffix}")
        i += 1
    return out


def _done(db, path, verb="Saved and indexed"):
    index(db, quiet=True)
    doc = db.execute("SELECT id, words FROM docs WHERE path=?", (str(path.resolve()),)).fetchone()
    if doc and doc["words"]:
        print(f"{verb}: {path} (#{doc['id']})")
    else:
        how = (f"library ocr {doc['id']}  (Pagbabasa's text recognition, in the background)" if doc and _pagbabasa()
               else f"pagbabasa ocr \"{path}\"  (Pagbabasa: Document > Recognise Text)")
        print(f"{verb.split(' and ')[0]}: {path}, but it has no readable text, so search won't find it. If it's a "
              f"scan, recognise its text first: {how}. The library re-indexes it after that.")
    return 0


def _pagbabasa():
    return shutil.which("pagbabasa", path=f"{HOME / '.local' / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")


def ocr(db, doc, background=True):
    """Run Pagbabasa's text recognition on a library PDF (in place: it only adds an invisible text layer), then
    re-index it. In the background by default, with a desktop message when it's done."""
    r = db.execute("SELECT * FROM docs WHERE id=?", (doc,)).fetchone()
    if not r:
        print(f"No document #{doc}. Use library_search or library status first.")
        return 1
    if not r["path"].lower().endswith(".pdf"):
        print(f"#{doc} isn't a PDF: text recognition is for scanned PDFs.")
        return 1
    pag = _pagbabasa()
    if not pag:
        print("Pagbabasa isn't installed as a command on this PC (re-run Jarvis' install.sh with the Adobo suite "
              "next to it), so text recognition isn't available here.")
        return 1
    if background:
        me = [sys.executable, str(Path(__file__).resolve()), "ocr-run", str(doc)]
        if shutil.which("systemd-run"):
            p = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", f"--unit=library-ocr-{doc}", *me],
                               capture_output=True, text=True)
            if p.returncode:
                print(f"Couldn't start it: {p.stderr.strip()}")
                return 1
        else:
            subprocess.Popen(me, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        print(f"Recognising the text of “{r['title']}” in the background (2-5 seconds per page). A desktop message "
              "says when it's searchable.")
        return 0
    p = subprocess.run([pag, "ocr", r["path"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    out = (p.stdout + p.stderr).strip()
    index(db, quiet=True)
    words = db.execute("SELECT words FROM docs WHERE path=?", (r["path"],)).fetchone()
    ok = p.returncode == 0 and words and words[0]
    msg = (f"“{r['title']}” is searchable now ({words[0]} words)." if ok
           else f"Text recognition on “{r['title']}” didn't work: {out.splitlines()[-1] if out else 'unknown error'}")
    print(msg)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Library", "-i", "document-preview", "Text recognition", msg], check=False)
    return 0 if ok else 1


def add(db, url):
    """A link: a web page becomes a note in Library/Web/; a PDF (or Word, Excel …) file is downloaded into Library/."""
    inbox, _, _ = config()
    if not inbox:
        print("No Library folder set (\"inbox\" in ~/.config/assistant/library.json).")
        return 1
    if not re.match(r"^https?://", url):
        return add_file(db, Path(os.path.expanduser(url)))      # a file path typed in a terminal
    web = _web()
    if web is None:
        print("ai-web isn't installed next to library.")
        return 1
    try:
        body, ctype, final = _get(web, url)
    except Exception as e:  # noqa: BLE001
        print(f"Couldn't save {url}: {getattr(e, 'reason', e)}")
        if getattr(e, "code", None) in (401, 403, 429, 503):
            print(blocked_help(inbox))
        return 1
    ctype = ctype.lower()
    ext = Path(urllib.parse.urlparse(final).path).suffix.lower()
    kind = ".pdf" if "pdf" in ctype or body[:5] == b"%PDF-" else (ext if ext in EXT - {".md", ".html", ".htm"} else "")
    if kind:
        if len(body) > MAX_PDF:
            print(f"That file is over {MAX_PDF // 1_000_000} MB: download it yourself and use library add <file>.")
            return 1
        stem = re.sub(r'[\\/:*?"<>|#^\[\]]', "", urllib.parse.unquote(Path(urllib.parse.urlparse(final).path).stem))
        path = _unique(inbox / f"{stem.strip()[:80] or 'Document'}{kind}")
        inbox.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return _done(db, path, "Downloaded and indexed")
    charset = re.search(r"charset=([\w-]+)", ctype)
    page = body.decode(charset.group(1) if charset else "utf-8", errors="replace")
    title, text, meta = html_text(page) if ("html" in ctype or page.lstrip().startswith("<")) else (url, page, {})
    title = meta.get("og:title") or title or url
    site = meta.get("og:site_name") or re.sub(r"^www\.", "", urllib.parse.urlparse(final).hostname or "")
    folder = inbox / "Web"
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[\\/:*?"<>|#^\[\]]', "", title).strip()[:80] or "Page"
    path = folder / f"{name}.md"
    if path.exists() and url not in path.read_text(encoding="utf-8", errors="ignore"):
        path = folder / f"{name} ({hashlib.blake2b(url.encode(), digest_size=3).hexdigest()}).md"
    safe = lambda s: s.replace('"', "'")
    path.write_text(f'---\ntitle: "{safe(title)}"\nsource: "{url}"\nsite: "{safe(site)}"\n'
                    f"accessed: {date.today().isoformat()}\ntags: [library, web]\n---\n\n# {title}\n\n"
                    f"{text.replace(chr(10) + '## ', chr(10) + chr(10) + '## ')}\n", encoding="utf-8")
    return _done(db, path)


def add_file(db, src: Path):
    """Copy a file into Library/ (never moves or changes the original) and index it."""
    import shutil as _sh
    inbox, folders, _ = config()
    src = src.resolve()
    if not src.is_file():
        print(f"No such file: {src}")
        return 1
    if src.suffix.lower() not in EXT:
        print(f"The library can't read {src.suffix or 'this kind of'} files. It takes: {', '.join(sorted(EXT))}.")
        return 1
    if src.name.startswith(".") or SECRET.search(src.name):
        print(f"Refused: {src.name} is hidden or looks like a secret.")
        return 1
    if any(src == f.resolve() or src.is_relative_to(f.resolve()) for f in folders if f.exists()):
        print(f"Already in your library folders: {src}")
        return _done(db, src, "Indexed")
    inbox.mkdir(parents=True, exist_ok=True)
    dest = _unique(inbox / src.name)
    _sh.copy2(src, dest)
    return _done(db, dest, "Copied and indexed")


DOWNLOADS = HOME / "Downloads"


def downloads():
    """Files in ~/Downloads the library can read, newest first."""
    if not DOWNLOADS.is_dir():
        return []
    files_ = [p for p in DOWNLOADS.iterdir() if p.is_file() and p.suffix.lower() in EXT and not p.name.startswith(".")
              and not SECRET.search(p.name) and not p.name.endswith((".part", ".crdownload"))]
    return sorted(files_, key=lambda p: p.stat().st_mtime, reverse=True)


def add_download(db, name=None):
    """The file the user just downloaded (newest), or the one whose name matches: copied into the library.
    Only ~/Downloads, so the AI can't pull other files of yours into the library."""
    found = downloads()
    if not found:
        print(f"No PDFs or documents in {DOWNLOADS}.")
        return 1
    if name:
        norm = lambda s: re.sub(r"[\W_]+", " ", s.lower()).strip()
        want = norm(name)
        match = [p for p in found if want in norm(p.stem) or norm(p.stem) in want]
        if not match:
            print(f"Nothing in Downloads matches “{name}”. Newest there:"
                  + "".join(f"\n  {p.name}" for p in found[:10]))
            return 1
        found = match
    return add_file(db, found[0])


# ------------------------------------------------------------------ saving a whole site (politely)
SKIP_EXT = re.compile(r"\.(jpe?g|png|gif|webp|svg|ico|css|js|json|xml|zip|rar|7z|gz|mp[34]|mov|avi|woff2?|ttf|"
                      r"exe|dmg|apk|iso)$", re.I)
MAX_PDF = 25_000_000


def _get(web, url):
    """(bytes, content type, final url) through ai-web's opener: public addresses only, every redirect checked."""
    req = urllib.request.Request(web.check_url(url), headers={"User-Agent": web.UA, "Accept-Language": "en"})
    with web.OPENER.open(req, timeout=30) as r:
        return r.read(MAX_PDF + 1), r.headers.get("Content-Type", ""), r.geturl()


def _sitemap_urls(web, urls, limit=5000):
    """Page links from sitemaps (following sitemap indexes, a few levels deep)."""
    out, todo, seen = [], list(urls), set()
    while todo and len(seen) < 25 and len(out) < limit:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        try:
            body, _, _ = _get(web, sm)
        except Exception:  # noqa: BLE001 - no sitemap: links are followed instead
            continue
        if sm.endswith(".gz"):
            import gzip
            try:
                body = gzip.decompress(body)
            except OSError:
                continue
        locs = [html.unescape(x.strip()) for x in re.findall(r"<loc>\s*(.*?)\s*</loc>", body.decode("utf-8", "replace"))]
        if b"<sitemapindex" in body[:2000]:
            todo += locs
        else:
            out += locs
    return out[:limit]


def _links(page_html, base):
    for href in re.findall(r'href\s*=\s*["\']([^"\'#]+)', page_html, re.I):
        href = html.unescape(href.strip())
        if href.startswith(("mailto:", "javascript:", "tel:", "data:")):
            continue
        yield urllib.parse.urljoin(base, href).split("#")[0]


def _slug(url):
    u = urllib.parse.urlparse(url)
    path = re.sub(r"\.(html?|php|aspx?|pdf)$", "", u.path.strip("/"), flags=re.I)
    s = re.sub(r"[^\w\-]+", " ", path.replace("/", " - ")).strip()[:90] or "index"
    if u.query:
        s += " " + hashlib.blake2b(u.query.encode(), digest_size=3).hexdigest()
    return s


def add_site(db, start, max_pages=50, notify=False):
    """Save up to max_pages pages (and PDFs) of one site into Library/Sites/<host>/, then index them.
    Follows robots.txt (and its crawl delay, at least 1 second between requests), uses the site's sitemap when it
    has one, else follows links. Stays on the start address's host and below its folder."""
    import time
    import urllib.robotparser
    inbox, _, _ = config()
    web = _web()
    if not inbox or web is None:
        print("The library isn't set up (library.json inbox, or ai-web missing).")
        return 1
    try:
        start = web.check_url(start)
    except ValueError as e:
        print(f"error: {e}")
        return 1
    u = urllib.parse.urlparse(start)
    host, base = u.hostname, f"{u.scheme}://{u.netloc}"
    prefix = u.path if u.path.endswith("/") else (u.path.rsplit("/", 1)[0] + "/")
    in_scope = lambda x: (urllib.parse.urlparse(x).hostname == host
                          and urllib.parse.urlparse(x).path.startswith(prefix) and not SKIP_EXT.search(
                              urllib.parse.urlparse(x).path))
    # robots.txt: 4xx = no rules; a server error or timeout = don't crawl now
    rp = urllib.robotparser.RobotFileParser()
    try:
        body, _, _ = _get(web, base + "/robots.txt")
        rp.parse(body.decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            print(f"{host} isn't answering properly (robots.txt: {e.code}). Try later.")
            return 1
        rp.parse([])
    except Exception as e:  # noqa: BLE001
        print(f"Couldn't reach {host}: {getattr(e, 'reason', e)}")
        return 1
    delay = max(1.0, float(rp.crawl_delay(web.UA) or 0))
    sitemaps = rp.site_maps() or [base + "/sitemap.xml"]
    queue = [start] + [x for x in _sitemap_urls(web, sitemaps) if in_scope(x)]
    folder = inbox / "Sites" / host.removeprefix("www.")
    folder.mkdir(parents=True, exist_ok=True)
    seen, saved, pdfs, skipped = set(), 0, 0, 0
    print(f"Saving up to {max_pages} pages of {base}{prefix} (robots.txt respected, {delay:g}s between pages) …")
    while queue and saved < max_pages:
        url = queue.pop(0)
        if url in seen or not in_scope(url):
            continue
        seen.add(url)
        if not rp.can_fetch(web.UA, url):
            skipped += 1
            continue
        if len(seen) > 1:
            time.sleep(delay)
        try:
            body, ctype, final = _get(web, url)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and saved == 0:
                print(f"{host} refused ({e.code}). " + blocked_help(inbox))
                return 1
            if e.code == 429:
                print(f"{host} asked us to slow down (429): stopping here.")
                break
            continue
        except Exception:  # noqa: BLE001 - one bad page never stops the run
            continue
        ctype = ctype.lower()
        if "pdf" in ctype or url.lower().endswith(".pdf"):
            if len(body) <= MAX_PDF:
                (folder / (_slug(final)[:80] + ".pdf")).write_bytes(body)
                pdfs += 1
                saved += 1
            continue
        if "html" not in ctype:
            continue
        page = body.decode("utf-8", "replace")
        title, text, meta = html_text(page)
        title = meta.get("og:title") or title or final
        if len(text.split()) >= 30:
            safe = lambda x: x.replace('"', "'")
            (folder / f"{_slug(final)}.md").write_text(
                f'---\ntitle: "{safe(title)}"\nsource: "{final}"\nsite: "{host}"\n'
                f"accessed: {date.today().isoformat()}\ntags: [library, site]\n---\n\n# {title}\n\n"
                f"{text.replace(chr(10) + '## ', chr(10) + chr(10) + '## ')}\n", encoding="utf-8")
            saved += 1
        queue += [x for x in _links(page, final) if x not in seen and in_scope(x)]
    index(db, quiet=True)
    msg = (f"Saved {saved} pages from {host} ({pdfs} PDFs) into {folder}"
           + (f"; {skipped} pages skipped because robots.txt disallows them" if skipped else "") + ". Indexed.")
    print(msg)
    if notify and shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Library", "-i", "folder-documents", "Site saved", msg], check=False)
    return 0 if saved else 1


def add_site_background(start, max_pages):
    """Run add-site as its own background job (it takes about a second per page)."""
    me = [sys.executable, str(Path(__file__).resolve()), "add-site", start, "--max", str(max_pages), "--notify"]
    if shutil.which("systemd-run"):
        r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet",
                            f"--unit=library-site-{int(__import__('time').time())}", *me],
                           capture_output=True, text=True)
        if r.returncode:
            print(f"Couldn't start it: {r.stderr.strip()}")
            return 1
    else:
        subprocess.Popen(me, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    print(f"Saving up to {max_pages} pages of {start} in the background (about a second per page, following the "
          "site's robots.txt). A desktop message says when it's done; then it's searchable in the library.")
    return 0


def status(db):
    inbox, folders, model = config()
    one = lambda q: db.execute(q).fetchone()[0]
    print(f"Library: {one('SELECT COUNT(*) FROM docs')} documents, {one('SELECT COUNT(*) FROM passages')} passages, "
          f"{one('SELECT COUNT(*) FROM vecs')} with meaning vectors ({model})")
    print(f"New material goes to: {inbox or 'not set'}")
    print("Indexed folders:" + "".join(f"\n  {f}" + ("" if f.is_dir() else "  (doesn't exist yet)") for f in folders))
    last = db.execute("SELECT title, indexed FROM docs ORDER BY id DESC LIMIT 5").fetchall()
    if last:
        print("Latest:" + "".join(f"\n  {r['title']} ({r['indexed']})" for r in last))
    print(f"Index: {DB}")
    return 0


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    db = connect()
    cmd, rest = a[0], a[1:]
    if cmd == "search" and rest:
        return show(db, " ".join(rest))
    if cmd == "read" and rest:
        doc = rest[0].lstrip("#")
        if not doc.isdigit():
            print("Give the document's #id from library_search.")
            return 1
        return read(db, int(doc), int(rest[1]) if len(rest) > 1 and rest[1].isdigit() else 1)
    if cmd == "add-site" and rest:
        m = rest[rest.index("--max") + 1] if "--max" in rest and rest.index("--max") + 1 < len(rest) else "50"
        n = min(500, max(1, int(m))) if m.isdigit() else 50
        if "--background" in rest:
            return add_site_background(rest[0], n)
        return add_site(db, rest[0], n, notify="--notify" in rest)
    if cmd in ("ocr", "ocr-run") and rest and rest[0].lstrip("#").isdigit():
        return ocr(db, int(rest[0].lstrip("#")), background=cmd == "ocr")
    if cmd == "add-download":
        return add_download(db, " ".join(rest) or None)
    if cmd == "add" and len(rest) == 1:
        return add(db, rest[0])
    if cmd == "index":
        index(db, quiet="--quiet" in rest)
        return 0
    if cmd == "status":
        return status(db)
    print(__doc__.strip())
    return 1


if __name__ == "__main__":
    sys.exit(main())
