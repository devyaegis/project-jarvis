#!/usr/bin/env python3
"""jarvis data - where Jarvis, Elmer and Gisa keep your data.

  jarvis data             list every file: what it is, size, last changed
  jarvis data open        open the main data folders in the file manager
  jarvis data open NAME   open one file in your editor (e.g. memory, elmer, planner, habits)

Everything is plain text or JSON. Nothing is in a database, and the model keeps nothing itself.
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def entries():
    """(key, what, path), grouped by section."""
    surplus = read_json(CONFIG / "jarvis" / "finance.json").get("dataFile") or str(HOME / "SurplusData" / "store.json")
    gisa = read_json(HOME / ".gisa.json")
    drafts = read_json(CONFIG / "assistant" / "files.json").get("drafts")
    library = read_json(CONFIG / "assistant" / "library.json")
    isip = (CONFIG / "adobo" / "isip-home")
    isip = Path(isip.read_text(encoding="utf-8").strip()) if isip.is_file() else HOME / "Isip"
    out = [("Memory (read into every chat)", [
        ("memory", "Jarvis' memory", DATA / "assistant" / "memory.md")]
        + [(p.parent.name, f"{p.parent.name.title()}'s memory", p)
           for p in sorted((DATA / "assistant" / "personas").glob("*/memory.md"))]
        + [(f"{p.parent.name}-rules", f"{p.parent.name.title()}'s rules", p.parent / "instructions.md")
           for p in sorted((CONFIG / "assistant" / "personas").glob("*/persona.json"))]
        + [("rules", "Jarvis' rules", CONFIG / "assistant" / "instructions.md"),
           ("config", "Model and settings", CONFIG / "assistant" / "config.json")]),
        ("Your data (the tools read and write it)", [
            ("planner", "Events, reminders, to-dos, projects", DATA / "jarvis" / "planner.json"),
            ("habits", "Habits and check-ins", DATA / "habit-tracker" / "habits.json"),
            ("money", "Surplus (finance)", Path(surplus))]),
        ("Research", [
            ("files", "Folders the AI may read", CONFIG / "assistant" / "files.json"),
            ("drafts", "Drafts the AI saved", Path(drafts) if drafts else None),
            ("library", "Your research library (add here)", Path(library["inbox"]) if library.get("inbox") else None),
            ("library-index", "Library search index", DATA / "assistant" / "library.db"),
            ("gisa", "Gisa settings", HOME / ".gisa.json"),
            ("notes", "Gisa's source notes", Path(gisa["notes"]) if gisa.get("notes") else None),
            ("gisa-jobs", "Gisa analyses log", DATA / "jarvis" / "gisa-jobs.log"),
            ("isip", "Isip learning hub", isip)])]
    return out


def size(p):
    if p.is_dir():
        n = sum(1 for f in p.rglob("*") if f.is_file())
        return f"{n} files"
    b = p.stat().st_size
    return f"{b} B" if b < 1024 else f"{b / 1024:.0f} KB" if b < 1024 ** 2 else f"{b / 1024 ** 2:.1f} MB"


def show():
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    bold = (lambda s: f"\033[1m{s}\033[0m") if color else (lambda s: s)
    dim = (lambda s: f"\033[2m{s}\033[0m") if color else (lambda s: s)
    for section, items in entries():
        print(bold(section))
        for key, what, path in items:
            if path is None:
                print(f"  {key:<12} {what:<36} {dim('not set')}")
                continue
            path = Path(path)
            shown = str(path).replace(str(HOME), "~", 1)
            if path.exists():
                when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                print(f"  {key:<12} {what:<36} {shown}  {dim(size(path) + ' · ' + when)}")
            else:
                print(f"  {key:<12} {what:<36} {shown}  {dim('(not created yet)')}")
        print()
    print(dim("Open one: jarvis data open <name>   ·   all folders: jarvis data open"))


def open_path(path, folder=False):
    if folder or path.is_dir():
        cmd = ["xdg-open", str(path)]
    else:
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
        if editor and sys.stdin.isatty():
            return subprocess.call([*editor.split(), str(path)])
        cmd = ["xdg-open", str(path)]
    if not shutil.which(cmd[0]):
        print(path)
        return 0
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return 0


def main():
    a = sys.argv[1:]
    if a and a[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if not a:
        show()
        return 0
    if a[0] != "open":
        print(__doc__.strip(), file=sys.stderr)
        return 1
    if len(a) == 1:
        for d in (DATA / "assistant", DATA / "jarvis", CONFIG / "assistant"):
            if d.is_dir():
                open_path(d, folder=True)
        return 0
    found = {key: path for _, items in entries() for key, _, path in items}
    path = found.get(a[1].lower())
    if path is None:
        print(f"No '{a[1]}'. Names: {', '.join(k for k, p in found.items() if p)}", file=sys.stderr)
        return 1
    if not Path(path).exists():
        print(f"{path} doesn't exist yet.", file=sys.stderr)
        return 1
    return open_path(Path(path))


if __name__ == "__main__":
    sys.exit(main())
