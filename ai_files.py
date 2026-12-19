#!/usr/bin/env python3
"""ai-files - lets Jarvis and Elmer read your notes and documents, through the bridge.

  ai-files search <words>          files whose name or text contains the words (newest first)
  ai-files list <folder>           what's in a folder
  ai-files read <path> [part]      a file's text, in parts of ~6000 characters
  ai-files save <title> <text>     save a draft (Markdown) in the drafts folder; never overwrites
  ai-files roots                   the folders the AI may read and change, and the drafts folder

Editing (only inside the "write" folders, e.g. your storage drive; every change is backed up first):
  ai-files write <path> <text> [new|overwrite|append]   new file (default), replace a file, or add to its end
  ai-files edit <path> <old> [new]                      replace one exact piece of text (no new = delete it)
  ai-files mkdir <path>                                 make a folder
  ai-files move <from> <to>                             move or rename; never replaces an existing file
  ai-files delete <path>                                move a file or folder to the backups (undo brings it back)
  ai-files undo                                         reverse the last change
  ai-files changes                                      the last changes

Only folders listed in ~/.config/assistant/files.json are readable ("read": [...]); "write": [...] are also
changeable; "drafts" is where drafts go. Hidden files and folders (.env, .ssh, .git …), anything that looks like a
secret, and Jarvis' own code, rules and settings ("protect": [...], plus ~/.config/assistant, ~/.config/jarvis,
~/.local/bin, ~/.config/systemd) are always refused.
"""
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "assistant" / "files.json"
TEXT_EXT = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".org", ".rst", ".html", ".htm", ".tex", ".bib",
            ".py", ".js", ".ts", ".sh", ".toml", ".ini", ".log", ".canvas"}
SECRET = re.compile(r"(secret|token|credential|password|passwd|private[_-]?key|api[_-]?key|\.pem$|\.key$|\.p12$|"
                    r"\.kdbx$|id_rsa|id_ed25519|\.env($|\.)|client_secret)", re.I)
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "site-packages"}
PART = 6000
EDIT_EXT = TEXT_EXT | {".conf", ".cfg", ".xml", ".css", ".scss", ".sql", ".service", ".timer", ".env.example",
                       ".jsx", ".tsx", ".vue", ".svelte", ".lua", ".rb", ".go", ".rs", ".java", ".kt", ".c", ".h",
                       ".cpp", ".php", ".properties", ".srt", ".tsv"}
EDIT_NAMES = {"Dockerfile", "Containerfile", "Makefile", "Caddyfile", "Procfile", "README", "LICENSE"}
MAX_EDIT = 2_000_000
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "assistant"
BACKUPS = DATA / "file-backups"
JOURNAL = BACKUPS / "changes.json"
ALWAYS_PROTECTED = [HOME / ".config" / "assistant", HOME / ".config" / "jarvis", HOME / ".local" / "bin",
                    HOME / ".config" / "systemd", DATA, HOME / ".local" / "share" / "jarvis"]


def config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    reads = [Path(os.path.expanduser(p)).resolve() for p in c.get("read", []) if p]
    writes = [w for w in write_roots(c) if w not in reads]
    drafts = Path(os.path.expanduser(c["drafts"])).resolve() if c.get("drafts") else None
    return [r for r in reads + writes if r.is_dir()], drafts


def write_roots(c=None):
    if c is None:
        try:
            with open(CONFIG, encoding="utf-8") as f:
                c = json.load(f)
        except (OSError, ValueError):
            c = {}
    return [w for w in (Path(os.path.expanduser(p)).resolve() for p in c.get("write", []) if p) if w.is_dir()]


def protected():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            extra = json.load(f).get("protect", [])
    except (OSError, ValueError):
        extra = []
    return [Path(os.path.expanduser(p)).resolve() for p in extra if p] + [p.resolve() for p in ALWAYS_PROTECTED]


def refuse(msg):
    print(msg)
    sys.exit(1)


def allowed(path: Path, roots) -> Path:
    """The real path, if it's inside a readable folder and not hidden or secret-looking."""
    p = Path(os.path.expanduser(str(path)))
    if not p.is_absolute():
        hits = [r / p for r in roots if (r / p).exists()]
        if not hits and len(p.parts) == 1:          # just a file name: find it
            norm = lambda s: re.sub(r"[\s_-]+", " ", s.lower()).strip()    # "bus_dispatching tool.md" works too
            hits = [f for r in roots for f in visible(r) if norm(f.name) == norm(p.name)][:1]
        if not hits:
            refuse(f"Not found in your folders: {path}. Use search first, or give the full path.")
        p = hits[0]
    p = p.resolve()
    root = next((r for r in roots if p == r or p.is_relative_to(r)), None)
    if root is None:
        refuse(f"Refused: {p} is outside the folders the AI may read ({', '.join(map(str, roots)) or 'none set'}).")
    rel = p.relative_to(root).parts
    if any(part.startswith(".") or part in SKIP_DIRS for part in rel) or SECRET.search(p.name):
        refuse(f"Refused: {p.name} is hidden or looks like a secret.")
    return p


def visible(root: Path, depth=8):
    """Files under root, skipping hidden and secret-looking ones."""
    base = len(root.parts)
    for d, dirs, files in os.walk(root, onerror=lambda e: None):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS]
        if len(Path(d).parts) - base >= depth:
            dirs[:] = []
        for f in files:
            if not f.startswith(".") and not SECRET.search(f):
                yield Path(d) / f


EXT_WORDS = {"md", "txt", "pdf", "docx", "doc", "csv", "json", "html", "file", "note", "notes"}


def search(words, roots):
    query = " ".join(words).strip().lower()
    stem_query = re.sub(r"\.(md|txt|pdf|docx?|csv|json|html?)$", "", query)
    terms = [w for w in re.findall(r"\w+", stem_query) if len(w) > 1 and w not in EXT_WORDS]
    if not terms:
        refuse("Give some words to search for.")
    hits, scanned, t0 = [], 0, time.time()
    for rank, root in enumerate(roots):
        for f in visible(root):
            scanned += 1
            if scanned > 60000 or time.time() - t0 > 25:
                break
            name = f.stem.lower()
            in_name = [t for t in terms if t in name]
            score = 40 if name == stem_query else 0          # the exact file asked for
            score += 10 * len(in_name)
            snippet, text_hits = "", []
            if f.suffix.lower() in TEXT_EXT and f.stat().st_size < 2_000_000:
                try:
                    low_text = f.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                low = low_text.lower()
                text_hits = [t for t in terms if t in low]
                score += sum(min(low.count(t), 5) for t in text_hits)
                if text_hits:
                    i = min(low.find(t) for t in text_hits)
                    snippet = " ".join(low_text[max(0, i - 60):i + 140].split())
            # every word must appear somewhere: in the name or the text
            if set(in_name) | set(text_hits) >= set(terms):
                hits.append((score, rank, f.stat().st_mtime, f, snippet))
    if not hits:
        print(f"No files match: {' '.join(terms)} (searched {', '.join(map(str, roots))})")
        return 1
    # best match first; on a tie, the folder listed first in files.json (your vaults), then the newest
    for score, _, mtime, f, snippet in sorted(hits, key=lambda h: (-h[0], h[1], -h[2]))[:10]:
        print(f"{f}  ({datetime.fromtimestamp(mtime):%Y-%m-%d})")
        if snippet:
            print(f"    …{snippet}…")
    return 0


def listing(path, roots):
    p = allowed(Path(path), roots)
    if not p.is_dir():
        refuse(f"Not a folder: {p}")
    items = sorted((x for x in p.iterdir() if not x.name.startswith(".") and not SECRET.search(x.name)),
                   key=lambda x: (not x.is_dir(), x.name.lower()))
    print(f"{p} ({len(items)} items)")
    for x in items[:80]:
        print(f"  {x.name}/" if x.is_dir() else f"  {x.name}  ({x.stat().st_size // 1024 + 1} KB)")
    if len(items) > 80:
        print(f"  … and {len(items) - 80} more")
    return 0


def read(path, part, roots):
    p = allowed(Path(path), roots)
    if p.is_dir():
        return listing(str(p), roots)
    if p.suffix.lower() == ".pdf":
        refuse(f"{p.name} is a PDF: use research_analyse to have Gisa read it, then research_ask.")
    if p.suffix.lower() not in TEXT_EXT:
        refuse(f"Can't read {p.suffix or 'this kind of'} files as text: {p.name}")
    text = p.read_text(encoding="utf-8", errors="replace")
    n = max(1, -(-len(text) // PART))
    part = min(max(1, part), n)
    print(f"{p}  (part {part} of {n})\n")
    print(text[(part - 1) * PART:part * PART])
    if part < n:
        print(f"\n[… more: read part {part + 1}]")
    return 0


def save(title, text, drafts):
    if drafts is None:
        refuse("No drafts folder set (\"drafts\" in ~/.config/assistant/files.json).")
    drafts.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[\\/:*?"<>|#^\[\]]', "", title).strip()[:80] or "Draft"
    path = drafts / f"{name}.md"
    i = 2
    while path.exists():                      # never overwrite: add a number
        path = drafts / f"{name} ({i}).md"
        i += 1
    path.write_text(f"# {name}\n\n*Draft by the AI, {datetime.now():%Y-%m-%d %H:%M}.*\n\n{text.strip()}\n",
                    encoding="utf-8")
    print(f"Saved: {path}")
    return 0


# ---------- editing ----------

def writable(path, must_exist=True):
    """The real path, if it may be changed: inside a "write" folder, not hidden, secret or protected."""
    roots = write_roots()
    if not roots:
        refuse(f"No folders may be changed yet. Add them to {CONFIG} under \"write\".")
    p = Path(os.path.expanduser(str(path)))
    if not p.is_absolute():
        refuse(f"Give the full path (from files_search or files_list), not {path}.")
    # resolve the folder (symlinks included) but keep the name, so a link itself can be moved or deleted
    p = p.parent.resolve() / p.name
    root = next((r for r in roots if p == r or p.is_relative_to(r)), None)
    if root is None:
        refuse(f"Refused: {p} is outside the folders you may change ({', '.join(map(str, roots))}).")
    if p == root:
        refuse("Refused: that's a whole top folder; change something inside it.")
    for guard in protected():
        if p == guard or p.is_relative_to(guard) or guard.is_relative_to(p):
            refuse(f"Refused: {p} holds Jarvis' own code, rules or settings. The user changes those themselves.")
    rel = p.relative_to(root).parts
    if any(part.startswith(".") for part in rel) or SECRET.search(p.name):
        refuse(f"Refused: {p.name} is hidden or looks like a secret.")
    if must_exist and not (p.exists() or p.is_symlink()):
        refuse(f"Not found: {p}")
    return p


def text_file(p):
    if p.exists() and p.is_dir():
        refuse(f"{p} is a folder.")
    if p.suffix.lower() not in EDIT_EXT and p.name not in EDIT_NAMES:
        refuse(f"Only text files can be written ({p.name}). Kinds allowed: {' '.join(sorted(EDIT_EXT))}")
    if p.exists() and p.stat().st_size > MAX_EDIT:
        refuse(f"{p.name} is over 2 MB; too big to edit this way.")


def journal():
    try:
        return json.loads(JOURNAL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def remember(op, path, backup=None, dest=None):
    log = (journal() + [{"op": op, "path": str(path), "backup": backup and str(backup), "dest": dest and str(dest),
                         "at": f"{datetime.now():%Y-%m-%d %H:%M:%S}"}])[-200:]
    BACKUPS.mkdir(parents=True, exist_ok=True)
    JOURNAL.write_text(json.dumps(log, indent=1), encoding="utf-8")


def backup(p, move=False):
    """Copy (or move) p into the backups folder; returns where it went."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    dest = BACKUPS / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{p.name}"
    if move:
        shutil.move(str(p), str(dest))
    elif p.is_dir():
        shutil.copytree(p, dest, symlinks=True)
    else:
        shutil.copy2(p, dest)
    return dest


def guarded(fn):
    """Turn permission problems (e.g. files a Docker container owns) into a plain answer."""
    def run(*a):
        try:
            return fn(*a)
        except PermissionError as e:
            refuse(f"No permission to change {e.filename or 'that file'}: it belongs to another user (often a "
                   f"Docker container or root). The user can fix it with: sudo chown -R $USER {e.filename or '<path>'}")
        except OSError as e:
            refuse(f"Couldn't do it: {e.strerror or e} ({e.filename or ''})")
    return run


@guarded
def write(path, text, mode="new"):
    if mode not in ("new", "overwrite", "append"):
        refuse("mode must be new, overwrite or append")
    p = writable(path, must_exist=mode != "new")
    text_file(p)
    if mode == "new":
        if p.exists():
            refuse(f"{p} already exists. Use mode overwrite (replace it) or append, or files_edit to change part of it.")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        remember("create", p)
        print(f"Created {p} ({len(text)} characters).")
        return 0
    old = p.read_text(encoding="utf-8", errors="replace")
    saved = backup(p)
    if mode == "append":
        sep = "" if not old or old.endswith("\n") else "\n"
        p.write_text(old + sep + text + ("" if text.endswith("\n") else "\n"), encoding="utf-8")
    else:
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    remember(mode, p, saved)
    print(f"{'Added to' if mode == 'append' else 'Replaced'} {p}. Backup: {saved} (files_undo reverses it).")
    return 0


@guarded
def edit(path, old, new=""):
    p = writable(path)
    text_file(p)
    text = p.read_text(encoding="utf-8", errors="replace")
    n = text.count(old)
    if n == 0:
        # small models often get whitespace or line endings slightly wrong: match ignoring them
        loose = re.escape(" ".join(old.split())).replace(r"\ ", r"\s+")
        hits = list(re.finditer(loose, text)) if old.strip() else []
        if len(hits) != 1:
            refuse(f"That text isn't in {p.name} exactly as given. Read the file again and copy the part to change.")
        start, end = hits[0].span()
    elif n > 1:
        refuse(f"That text appears {n} times in {p.name}. Include more of the surrounding lines so it's unique.")
    else:
        start = text.index(old)
        end = start + len(old)
    saved = backup(p)
    p.write_text(text[:start] + new + text[end:], encoding="utf-8")
    remember("edit", p, saved)
    line = text.count("\n", 0, start) + 1
    print(f"Changed {p} at line {line}. Backup: {saved} (files_undo reverses it).")
    return 0


@guarded
def mkdir(path):
    p = writable(path, must_exist=False)
    if p.exists():
        print(f"Already there: {p}")
        return 0
    p.mkdir(parents=True)
    remember("mkdir", p)
    print(f"Made the folder {p}")
    return 0


@guarded
def move(src, dst):
    a = writable(src)
    b = writable(dst, must_exist=False)
    if b.is_dir():
        b = b / a.name
        writable(str(b), must_exist=False)
    if b.exists():
        refuse(f"{b} already exists; nothing was moved. Delete it first or pick another name.")
    b.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(a), str(b))
    remember("move", a, dest=b)
    print(f"Moved {a} -> {b}")
    return 0


@guarded
def delete(path):
    p = writable(path)
    saved = backup(p, move=True)
    remember("delete", p, saved)
    print(f"Deleted {p} (kept in {saved}; files_undo brings it back).")
    return 0


@guarded
def undo():
    log = journal()
    if not log:
        print("Nothing to undo.")
        return 0
    last = log.pop()
    p, saved = Path(last["path"]), last.get("backup") and Path(last["backup"])
    op = last["op"]
    if op == "create":
        if p.exists():
            backup(p, move=True)
        msg = f"Removed {p}, which Jarvis created (a copy is in the backups)."
    elif op == "mkdir":
        if p.exists() and not any(p.iterdir()):
            p.rmdir()
        msg = f"Removed the folder {p}" if not p.exists() else f"Left {p}: it isn't empty any more."
    elif op == "move":
        d = Path(last["dest"])
        if p.exists():
            refuse(f"Can't move it back: {p} exists again.")
        shutil.move(str(d), str(p))
        msg = f"Moved {d} back to {p}"
    elif saved and saved.exists():
        if op == "delete":
            if p.exists():
                refuse(f"Can't restore: {p} exists again.")
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(saved), str(p))
        else:
            shutil.copy2(saved, p)
        msg = f"Restored {p} to how it was before the {op} at {last['at']}."
    else:
        refuse(f"The backup for that change is gone; can't undo the {op} of {p}.")
    JOURNAL.write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(msg)
    return 0


def changes():
    log = journal()[-15:]
    if not log:
        print("No changes yet.")
    for c in reversed(log):
        print(f"{c['at']}  {c['op']:9} {c['path']}" + (f" -> {c['dest']}" if c.get("dest") else ""))
    return 0


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    roots, drafts = config()
    cmd, rest = a[0], a[1:]
    if cmd == "roots":
        print("Can read:" + "".join(f"\n  {r}" for r in roots) if roots else "Can read: nothing yet (files.json)")
        w = write_roots()
        print("Can change:" + "".join(f"\n  {r}" for r in w) if w else "Can change: nothing (\"write\" in files.json)")
        print(f"Drafts go to: {drafts or 'not set'}")
        return 0
    edits = {"write": (write, 2, 3), "edit": (edit, 2, 3), "mkdir": (mkdir, 1, 1), "move": (move, 2, 2),
             "delete": (delete, 1, 1), "undo": (undo, 0, 0), "changes": (changes, 0, 0)}
    if cmd in edits:
        fn, lo, hi = edits[cmd]
        if not lo <= len(rest) <= hi:
            refuse(f"ai-files {cmd}: wrong number of arguments. See ai-files --help")
        return fn(*rest)
    if not roots and cmd != "save":
        refuse(f"No readable folders set. Add them to {CONFIG} under \"read\".")
    if cmd == "search" and rest:
        return search(rest, roots)
    if cmd == "list" and len(rest) == 1:
        return listing(rest[0], roots)
    if cmd == "read" and rest:
        part = int(rest[1]) if len(rest) > 1 and rest[1].isdigit() else 1
        return read(rest[0], part, roots)
    if cmd == "save" and len(rest) == 2:
        return save(rest[0], rest[1], drafts)
    refuse("ai-files: unknown or incomplete command. See ai-files --help")


if __name__ == "__main__":
    sys.exit(main())
