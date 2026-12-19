#!/usr/bin/env python3
"""Used by install.sh to find Gisa and your source notes, wherever they are.

  python3 find_research.py gisa  ROOT...    the Gisa folder (in the Adobo suite first, else a Gisa repo); "" if none
  python3 find_research.py notes ROOT...    the folder with the most source notes ("type: source"); "" if none
  python3 find_research.py vaults ROOT...   Obsidian vaults (folders with .obsidian/), most notes first, one per line

Hidden folders, virtualenvs and node_modules are skipped, and the search stops 6 levels below each root.
"""
import os
import sys

SKIP = {"node_modules", "__pycache__", "site-packages", "venv", "Trash", "lost+found", "Steam", "steamapps"}
DEPTH = 6
VAULTS = set()


def walk(roots):
    seen = set()
    for root in roots:
        root = os.path.realpath(os.path.expanduser(root))
        if not os.path.isdir(root) or root in seen:
            continue
        seen.add(root)
        base = root.rstrip(os.sep).count(os.sep)
        for d, dirs, files in os.walk(root, onerror=lambda e: None):
            if ".obsidian" in dirs:
                VAULTS.add(d)
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in SKIP
                       and os.path.realpath(os.path.join(d, x)) not in seen]
            if d.count(os.sep) - base >= DEPTH:
                dirs[:] = []
            yield d, files


def find_gisa(roots):
    hits = {os.path.realpath(d) for d, files in walk(roots) if "gisa.py" in files and "research_note.py" in files}
    # the suite's copy (an isip/ folder next to it) first, then the most recently updated
    rank = sorted(hits, key=lambda h: (not os.path.isdir(os.path.join(os.path.dirname(h), "isip")),
                                       -os.path.getmtime(os.path.join(h, "gisa.py"))))
    return rank[0] if rank else ""


def is_source_note(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            head = f.read(1500)
    except OSError:
        return False
    if not head.startswith("---"):
        return False
    end = head.find("\n---", 3)
    return any(line.replace('"', "").replace("'", "").strip() == "type: source"
               for line in head[3:end if end > 0 else None].splitlines())


def find_notes(roots):
    counts = {}
    for d, files in walk(roots):
        n = sum(1 for f in files if f.endswith(".md") and not f.endswith(".fulltext.md")
                and is_source_note(os.path.join(d, f)))
        if n:
            counts[d] = n
    if not counts:
        return ""
    # Isip keeps a notes/ folder per skill and Gisa already searches those, so a vault folder wins a tie;
    # a folder called Sources wins over others with as many notes
    def rank(d):
        parts = d.split(os.sep)
        return (-counts[d], "skills" in parts and parts[-1] == "notes", os.path.basename(d).lower() != "sources")
    return min(counts, key=rank)


def find_vaults(roots):
    for _ in walk(roots):
        pass
    for root in roots:          # a root inside a vault (e.g. the Isip home in a vault): that vault too
        d = os.path.realpath(os.path.expanduser(root))
        while d and d != os.path.dirname(d):
            if os.path.isdir(os.path.join(d, ".obsidian")):
                VAULTS.add(d)
                break
            d = os.path.dirname(d)
    vaults = sorted(VAULTS)
    count = {v: sum(1 for _, files in walk([v]) for f in files if f.endswith(".md")) for v in vaults}
    return "\n".join(sorted(vaults, key=lambda v: -count[v]))


def main():
    modes = {"gisa": find_gisa, "notes": find_notes, "vaults": find_vaults}
    if len(sys.argv) < 3 or sys.argv[1] not in modes:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    print(modes[sys.argv[1]](sys.argv[2:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
