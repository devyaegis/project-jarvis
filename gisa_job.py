#!/usr/bin/env python3
"""gisa-job - Gisa (the research AI) for Jarvis and Elmer, run on the PC through the bridge.

  gisa-job find <words>                  search the source notes (instant, no AI)
  gisa-job ask <citekey> <question>      answer from one source, with page numbers
  gisa-job analyse <file.pdf>            make a source note in the background; a desktop message says when it's done
  gisa-job web <url>                     a web page -> source note, in the background; its claims join the pool
  gisa-job brief <question>              answer from the knowledge pool (claims from every source), saved as a note
  gisa-job deep <question>               re-read the best sources, grow the pool, then a saved brief (background)
  gisa-job add <thought>                 add the user's own thought to the pool (Knowledge/Inbox.md)
  gisa-job pool                          what's in the knowledge pool
  gisa-job pdfs                          the newest PDFs in Downloads, Documents and the Gisa inbox
  gisa-job status                        the last background jobs and how they ended

Gisa itself is the `gisa` command (installed by install.sh from the Adobo suite or the Gisa repo).
It uses Jarvis' model through 127.0.0.1:11434, so only one model sits on the GPU.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
BIN = HOME / ".local" / "bin"
LOG = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "jarvis" / "gisa-jobs.log"
INBOX = HOME / "Gisa"   # drop PDFs here to find them easily
SEARCH = [HOME / "Downloads", HOME / "Documents", INBOX]
ROOTS = [HOME, Path("/media"), Path("/mnt"), Path("/run/media")]   # PDFs must live under one of these


def gisa():
    exe = shutil.which("gisa", path=f"{BIN}{os.pathsep}{os.environ.get('PATH', '')}")
    if not exe:
        sys.exit("Gisa isn't installed on this PC. Clone the Adobo suite (or Gisa) next to Jarvis and re-run ./install.sh")
    return exe


def run_gisa(*args, timeout=None):
    p = subprocess.run([gisa(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, timeout=timeout)
    out = (p.stdout + p.stderr).strip()
    print(out or "(no output)")
    return p.returncode


def checked_pdf(arg):
    p = Path(arg).expanduser()
    if not p.is_absolute():
        hits = [d / arg for d in SEARCH if (d / arg).is_file()]
        if not hits:
            sys.exit(f"No PDF called '{arg}' in {', '.join(str(d) for d in SEARCH)}. Give the full path, or see: gisa-job pdfs")
        p = hits[0]
    p = p.resolve()
    if p.suffix.lower() != ".pdf" or not p.is_file():
        sys.exit(f"Not a PDF file: {p}")
    if not any(p.is_relative_to(r) for r in ROOTS):
        sys.exit(f"Refused: {p} is outside your home folder and drives")
    return p


def notify(title, body):
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Gisa", "-i", "document-preview", title, body], check=False)


def log(line):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} {line}\n")


def background(label, args, started):
    """Run `gisa-job <args>` as its own background job; a desktop message says when it's done."""
    unit = f"gisa-{int(time.time())}"
    cmd = [str(BIN / "gisa-job"), *args]
    if shutil.which("systemd-run"):
        r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}", *cmd],
                           capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"Couldn't start it: {r.stderr.strip()}")
    else:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    log(f"STARTED {label}")
    print(started + " A desktop message says when it's done; `gisa-job status` shows it too.")


def analyse(pdf):
    pdf = checked_pdf(pdf)
    background(pdf.name, ["run", str(pdf)], f"Gisa is analysing {pdf.name} in the background (a few minutes).")


def web(url):
    if not re.match(r"^https?://\S+$", url):
        sys.exit(f"Not a web address: {url}")
    background(url, ["run-web", url], f"Gisa is reading {url} in the background (1-3 minutes): its claims will join "
                                      f"the knowledge pool and be cross-referenced with your other sources.")


def deep(question):
    background(f"deep brief: {question}", ["run-deep", question],
               "Gisa is re-reading your best sources for this in the background (several minutes); the pool grows "
               "and the brief is saved as a note.")


def finish(label, p, ok_title, fail_title):
    out = (p.stdout + p.stderr).strip().splitlines()
    note = next((l.split("→", 1)[1].strip() for l in out if "→" in l and l.strip().endswith(".md")), "") or \
        next((l.split("Saved: ", 1)[1].strip() for l in out if l.startswith("Saved: ")), "")
    if p.returncode == 0 and note:
        log(f"DONE {label} -> {note}")
        notify(ok_title, f"{label}\n{note}")
    else:
        why = next((l.strip(" !") for l in reversed(out) if l.strip()), "unknown error")
        log(f"FAILED {label}: {why}")
        notify(fail_title, f"{label}: {why}")
    return p.returncode


def call(*args):
    return subprocess.run([gisa(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL)


def run(pdf):
    """The background part of analyse."""
    pdf = checked_pdf(pdf)
    return finish(pdf.name, call("note", str(pdf)), "Source note ready", "Gisa couldn't analyse a PDF")


def run_web(url):
    return finish(url, call("web", url), "Web source ready", "Gisa couldn't read a page")


def run_deep(question):
    return finish(f"deep brief: {question}", call("brief", question, "--deep", "--save"), "Deep brief ready",
                  "Gisa couldn't finish a deep brief")


def pdfs():
    found = []
    for d in SEARCH:
        if d.is_dir():
            for p in d.rglob("*.pdf"):
                if not any(part.startswith(".") for part in p.relative_to(d).parts):
                    found.append(p)
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    if not found:
        print(f"No PDFs in {', '.join(str(d) for d in SEARCH)}.")
    for p in found[:15]:
        print(f"{datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d}  {p}")


def status():
    lines = LOG.read_text(encoding="utf-8").splitlines()[-10:] if LOG.exists() else []
    print("\n".join(lines) or "No analyses yet.")


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = a[0], a[1:]
    if cmd == "find" and rest:
        return run_gisa("find", *rest, timeout=60)
    if cmd == "ask" and len(rest) == 2:
        return run_gisa("ask", *rest, timeout=290)
    if cmd in ("analyse", "analyze") and len(rest) == 1:
        return analyse(rest[0])
    if cmd == "web" and len(rest) == 1:
        return web(rest[0])
    if cmd == "brief" and len(rest) == 1:
        return run_gisa("brief", rest[0], "--save", timeout=290)
    if cmd == "deep" and len(rest) == 1:
        return deep(rest[0])
    if cmd == "add" and len(rest) == 1:
        return run_gisa("add", rest[0], timeout=120)
    if cmd == "pool":
        return run_gisa("kb", timeout=60)
    if cmd == "run" and len(rest) == 1:
        return run(rest[0])
    if cmd == "run-web" and len(rest) == 1:
        return run_web(rest[0])
    if cmd == "run-deep" and len(rest) == 1:
        return run_deep(rest[0])
    if cmd == "pdfs":
        return pdfs()
    if cmd == "status":
        return status()
    sys.exit("gisa-job: unknown or incomplete command. See gisa-job --help")


if __name__ == "__main__":
    sys.exit(main() or 0)
