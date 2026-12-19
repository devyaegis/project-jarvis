#!/usr/bin/env python3
"""planner - events, reminders, to-dos and projects (part of Jarvis).

  planner                                   today's agenda
  planner agenda --days 7                   the next 7 days
  planner event add "Dentist" fri 14:00 --remind 30
  planner event add "Gym" mon 18:00 --repeat weekly
  planner event add "Mom's birthday" 2027-03-14 --repeat yearly
  planner remind "Call the bank" --in 2h
  planner remind "Pay rent" --at "dec 1 9am"
  planner todo add "Fix widget bug" --project habit-tracker --due tomorrow
  planner todo list | todo done 12 | todo rm 12
  planner project add jarvis --path ~/Projects/project-jarvis
  planner project scan ~/Projects           register every git repo in a folder
  planner project status [--fetch]          git state of every project
  planner project update jarvis --install   git pull, then re-run install.sh
  planner rm 12                             delete anything by its #id
  planner event edit 12 --time 15:00        change an event

  planner discord set <webhook-url>         reminders also go to a Discord channel (your phone)
  planner discord test | off
  planner google setup client_secret.json   two-way Google Calendar sync (see README)
  planner google login | sync | status | logout

Dates: YYYY-MM-DD, today, tomorrow, mon..sun, "next fri", +3d, 2w, "dec 2".
Times: 14:00, 9am, 2:30pm.  Durations: 30m, 2h, 1h30m, 3d.
"""
import argparse
import base64
import contextlib
import hashlib
import http.server
import json
import time
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows (testing only)
    fcntl = None

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "jarvis"
DATA_FILE = DATA_DIR / "planner.json"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis"
DISCORD_FILE = CONFIG_DIR / "discord.json"
GOOGLE_CLIENT = CONFIG_DIR / "google_client.json"
GOOGLE_TOKEN = CONFIG_DIR / "google_token.json"
# All of Jarvis' internet traffic goes through its allowlist proxy (docker/proxy/allowlist.txt).
PROXY = os.environ.get("JARVIS_PROXY") or os.environ.get("HTTPS_PROXY") or "http://127.0.0.1:3128"
USER_AGENT = "Jarvis-personal-assistant/1.0"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
REPEATS = ["none", "daily", "weekdays", "weekly", "monthly", "yearly"]
PRIORITIES = {"high": 0, "normal": 1, "low": 2}
COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ


def die(msg):
    print(f"planner: {msg}", file=sys.stderr)
    sys.exit(1)


def style(code, s):
    return f"\x1b[{code}m{s}\x1b[0m" if COLOR else s


def dim(s): return style("2", s)
def bold(s): return style("1", s)
def red(s): return style("31", s)
def green(s): return style("32", s)


# ---------- storage ----------

def load():
    d = {}
    if DATA_FILE.exists():
        with open(DATA_FILE, encoding="utf-8") as f:
            d = json.load(f)
    for k in ("events", "reminders", "todos", "projects"):
        d.setdefault(k, [])
    d.setdefault("fired", {})
    d.setdefault("next_id", 1)
    d.setdefault("google", {"tombstones": [], "last_sync": None})
    return d


@contextlib.contextmanager
def locked():
    """One planner command at a time (the PC, the container and the timers share the file)."""
    if fcntl is None:
        yield
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(DATA_DIR / "planner.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def now_iso():
    # microseconds, so an edit made right after a sync still counts as newer than that sync
    return datetime.now().isoformat(timespec="microseconds")


def save(d):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DATA_FILE)


def new_id(d):
    i = d["next_id"]
    d["next_id"] += 1
    return i


# ---------- parsing ----------

def parse_day(s, today=None):
    today = today or date.today()
    s = s.strip().lower()
    if s in ("today", "tod"):
        return today
    if s in ("tomorrow", "tmr", "tom", "tmrw"):
        return today + timedelta(days=1)
    if s == "yesterday":
        return today - timedelta(days=1)
    m = re.fullmatch(r"\+?(\d+)\s*(d|w)", s)
    if m:
        n = int(m.group(1))
        return today + (timedelta(days=n) if m.group(2) == "d" else timedelta(weeks=n))
    word = s.removeprefix("next ").strip()
    if len(word) >= 3:
        for i, name in enumerate(WEEKDAYS):
            if name.startswith(word):
                return today + timedelta(days=((i - today.weekday()) % 7) or 7)
    try:
        return date.fromisoformat(s)
    except ValueError:
        pass
    for fmt in ("%b %d", "%d %b", "%B %d", "%d %B", "%m/%d"):
        try:
            p = datetime.strptime(s, fmt)
        except ValueError:
            continue
        d = date(today.year, p.month, p.day)
        return d if d >= today else date(today.year + 1, p.month, p.day)
    die(f"can't read the date '{s}' (try YYYY-MM-DD, tomorrow, fri, +3d)")


def parse_time(s):
    m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?", s.strip().lower())
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    return f"{h:02d}:{mi:02d}"


def parse_duration(s):
    parts = re.findall(r"(\d+)\s*(d|h|m)", s.strip().lower().replace("min", "m").replace("hr", "h"))
    if not parts:
        die(f"can't read the duration '{s}' (try 30m, 2h, 1h30m, 3d)")
    unit = {"d": 1440, "h": 60, "m": 1}
    return timedelta(minutes=sum(int(n) * unit[u] for n, u in parts))


def parse_when(s):
    """'dec 1 9am', 'tomorrow 14:00', '2026-12-01 09:00', 'fri' -> datetime."""
    words = s.strip().split()
    if words and parse_time(words[-1]) and len(words) > 1:
        t = parse_time(words[-1])
        d = parse_day(" ".join(words[:-1]))
    elif len(words) == 1 and parse_time(words[0]) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", words[0]):
        t, d = parse_time(words[0]), date.today()
        if datetime.combine(d, datetime.strptime(t, "%H:%M").time()) < datetime.now():
            d += timedelta(days=1)
    else:
        t, d = "09:00", parse_day(s)
    return datetime.combine(d, datetime.strptime(t, "%H:%M").time())


# ---------- queries ----------

def occurs_on(ev, day):
    start = date.fromisoformat(ev["date"])
    if day < start:
        return False
    if ev.get("until") and day > date.fromisoformat(ev["until"]):
        return False
    r = ev.get("repeat", "none")
    return {
        "none": day == start,
        "daily": True,
        "weekdays": day.weekday() < 5,
        "weekly": (day - start).days % 7 == 0,
        "monthly": day.day == start.day,
        "yearly": (day.month, day.day) == (start.month, start.day),
    }.get(r, False)


def open_todos(d, project=None):
    todos = [t for t in d["todos"] if not t.get("done")]
    if project:
        todos = [t for t in todos if (t.get("project") or "").lower() == project.lower()]
    return sorted(todos, key=lambda t: (t.get("due") or "9999", PRIORITIES.get(t.get("priority", "normal"), 1), t["id"]))


def agenda(d, start, days):
    today = date.today()
    out = []
    for i in range(days):
        day = start + timedelta(days=i)
        evs = [e for e in d["events"] if occurs_on(e, day)]
        evs.sort(key=lambda e: e.get("time") or "")
        rems = sorted((r for r in d["reminders"] if not r.get("done") and r["at"][:10] == day.isoformat()),
                      key=lambda r: r["at"])
        due = [t for t in open_todos(d) if t.get("due") == day.isoformat()]
        out.append({
            "date": day.isoformat(), "weekday": day.strftime("%A"),
            "events": [{k: e.get(k) for k in ("id", "title", "time", "end", "repeat", "notes")} for e in evs],
            "reminders": [{"id": r["id"], "text": r["text"], "time": r["at"][11:16]} for r in rems],
            "todos_due": [{k: t.get(k) for k in ("id", "text", "project", "priority")} for t in due],
        })
    overdue = [t for t in open_todos(d) if t.get("due") and t["due"] < today.isoformat()]
    return {
        "today": today.isoformat(), "now": datetime.now().strftime("%H:%M"),
        "days": out,
        "overdue_todos": [{k: t.get(k) for k in ("id", "text", "due", "project")} for t in overdue],
        "open_todos": len(open_todos(d)),
    }


# ---------- output helpers ----------

def day_label(iso):
    day = date.fromisoformat(iso)
    delta = (day - date.today()).days
    name = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(delta, day.strftime("%A"))
    return f"{name} · {day.strftime('%a %d %b')}"


def todo_line(t):
    pr = {"high": red("!"), "low": dim("↓")}.get(t.get("priority"), " ")
    extra = []
    if t.get("due"):
        late = t["due"] < date.today().isoformat()
        extra.append((red if late else dim)(f"due {t['due']}"))
    if t.get("project"):
        extra.append(dim(f"[{t['project']}]"))
    box = green("✓") if t.get("done") else "☐"
    return f"  {box}{pr}{t['text']}  {' '.join(extra)}  {dim('#' + str(t['id']))}".rstrip()


def notify(title, body="", urgency="normal", icon="appointment-soon", remote=True):
    """Desktop notification, plus Discord (your phone) when that's set up."""
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Jarvis", "-u", urgency, "-i", icon, title, body], check=False)
    else:
        print(f"[notify] {title}: {body}")
    if remote:
        push_remote(title, body)


# ---------- the internet (always through Jarvis' allowlist proxy) ----------

class WebError(Exception):
    def __init__(self, status, text):
        super().__init__(f"{status}: {text[:300]}")
        self.status = status


def web(method, url, data=None, headers=None, form=False, timeout=25):
    body = None
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": PROXY, "http": PROXY}))
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raise WebError(e.code, e.read().decode(errors="replace"))
    except urllib.error.URLError as e:
        raise WebError(0, f"can't reach the internet through Jarvis' proxy ({PROXY}): {e.reason}. "
                          "Is Jarvis running? (docker compose up -d)")


def read_secret(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_secret(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ---------- Discord (reminders on your phone) ----------

def push_remote(title, body=""):
    cfg = read_secret(DISCORD_FILE)
    if not cfg or not cfg.get("webhook"):
        return False
    content = f"**{title}**" + (f"\n{body}" if body else "")
    try:
        web("POST", cfg["webhook"], {"content": content[:1900], "username": cfg.get("name", "Jarvis"),
                                     "allowed_mentions": {"parse": []}})
        return True
    except WebError as e:
        print(f"planner: couldn't post to Discord ({e})", file=sys.stderr)
        return False


def cmd_discord(d, a):
    if a.action == "set":
        if not a.url or not re.match(r"^https://(discord|discordapp)\.com/api/webhooks/\d+/[\w-]+$", a.url):
            die("that doesn't look like a Discord webhook link (https://discord.com/api/webhooks/...)")
        write_secret(DISCORD_FILE, {"webhook": a.url, "name": "Jarvis"})
        print("Saved. Sending a test message…")
        a.action = "test"
    if a.action == "test":
        if not read_secret(DISCORD_FILE):
            die("no webhook set. Run: planner discord set <webhook-url>")
        if push_remote("Jarvis is connected", "Reminders and your morning agenda will show up here."):
            print("Sent. Check your Discord channel.")
        else:
            sys.exit(1)
    elif a.action == "off":
        DISCORD_FILE.unlink(missing_ok=True)
        print("Discord messages turned off.")


def cmd_push(d, a):
    if not push_remote(a.title, a.body or ""):
        sys.exit(1)


def open_terminal(command, cwd=None):
    """Run an interactive command (e.g. one needing sudo) in a new terminal window."""
    for term, flag in (("konsole", ["--hold", "-e"]), ("kitty", ["--hold"]), ("alacritty", ["--hold", "-e"]),
                       ("xterm", ["-hold", "-e"])):
        if shutil.which(term):
            subprocess.Popen([term] + flag + ["bash", "-c", command], cwd=cwd, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


# ---------- commands: agenda ----------

def cmd_agenda(d, a):
    start = parse_day(a.start) if a.start else date.today()
    ag = agenda(d, start, max(1, min(366, a.days)))
    if a.json:
        print(json.dumps(ag, ensure_ascii=False))
        return
    if a.notify:
        today = ag["days"][0]
        lines = [f"{e['time'] or 'all day'}  {e['title']}" for e in today["events"]]
        lines += [f"⏰ {r['time']}  {r['text']}" for r in today["reminders"]]
        lines += [f"☐ {t['text']}" for t in today["todos_due"]]
        if ag["overdue_todos"]:
            lines.append(f"{len(ag['overdue_todos'])} overdue to-do(s)")
        notify("Your day", "\n".join(lines) or "Nothing planned today.", icon="view-calendar-day")
        return
    for day in ag["days"]:
        items = day["events"] or day["reminders"] or day["todos_due"]
        if not items and a.days > 1:
            continue
        print(bold(day_label(day["date"])))
        for e in day["events"]:
            when = e["time"] + (f"–{e['end']}" if e.get("end") else "") if e["time"] else "all day"
            rep = dim(f" ↻ {e['repeat']}") if e.get("repeat", "none") != "none" else ""
            print(f"  {when:<12} {e['title']}{rep}  {dim('#' + str(e['id']))}")
        for r in day["reminders"]:
            print(f"  ⏰ {r['time']:<9} {r['text']}  {dim('#' + str(r['id']))}")
        for t in day["todos_due"]:
            print(todo_line(t))
        if not items:
            print(dim("  Nothing planned."))
        print()
    if ag["overdue_todos"]:
        print(red(bold("Overdue")))
        for t in ag["overdue_todos"]:
            print(todo_line(t))
        print()
    print(dim(f"{ag['open_todos']} open to-do(s) · planner todo list"))


# ---------- commands: events & reminders ----------

def cmd_event_add(d, a):
    day = parse_day(a.date)
    t = parse_time(a.time) if a.time else None
    if a.time and not t:
        die(f"can't read the time '{a.time}' (try 14:00 or 2pm)")
    end = parse_time(a.end) if a.end else None
    remind = None
    if a.remind is not None:
        remind = int(a.remind) if str(a.remind).isdigit() else int(parse_duration(a.remind).total_seconds() // 60)
    ev = {"id": new_id(d), "title": a.title, "date": day.isoformat(), "time": t, "end": end,
          "repeat": a.repeat, "remind": remind, "notes": a.notes,
          "until": parse_day(a.until).isoformat() if a.until else None, "modified": now_iso()}
    d["events"].append(ev)
    save(d)
    when = f"{day_label(ev['date'])}" + (f" at {t}" if t else " (all day)")
    rep = f", repeats {a.repeat}" if a.repeat != "none" else ""
    rem = f", reminder {remind} min before" if remind is not None and t else ""
    print(f"Added event #{ev['id']}: {a.title}, {when}{rep}{rem}")


def cmd_event_edit(d, a):
    _, ev = find_item(d, a.id, ("events",))
    if a.title:
        ev["title"] = a.title
    if a.date:
        ev["date"] = parse_day(a.date).isoformat()
    if a.time is not None:
        if a.time.lower() in ("none", "all-day", "allday", ""):
            ev["time"], ev["end"] = None, None
        else:
            ev["time"] = parse_time(a.time) or die(f"can't read the time '{a.time}'")
    if a.end is not None:
        ev["end"] = None if a.end.lower() in ("none", "") else (parse_time(a.end) or die(f"can't read the time '{a.end}'"))
    if a.repeat:
        ev["repeat"] = a.repeat
    if a.remind is not None:
        ev["remind"] = None if str(a.remind).lower() in ("none", "off") else (
            int(a.remind) if str(a.remind).isdigit() else int(parse_duration(a.remind).total_seconds() // 60))
    if a.notes is not None:
        ev["notes"] = a.notes or None
    ev["modified"] = now_iso()
    d["fired"] = {k: v for k, v in d["fired"].items() if not k.startswith(f"{ev['id']}@")}
    save(d)
    print(f"Updated event #{ev['id']}: {ev['title']}, {day_label(ev['date'])}"
          + (f" at {ev['time']}" if ev.get("time") else " (all day)"))


def cmd_event_list(d, a):
    if a.json:
        print(json.dumps(sorted(d["events"], key=lambda e: (e["date"], e.get("time") or "")), ensure_ascii=False))
        return
    if not d["events"]:
        print("No events yet.")
    for e in sorted(d["events"], key=lambda e: (e["date"], e.get("time") or "")):
        rep = f" ↻ {e['repeat']}" if e.get("repeat", "none") != "none" else ""
        print(f"  #{e['id']:<4} {e['date']} {e.get('time') or 'all day':<8} {e['title']}{dim(rep)}")


def cmd_remind(d, a):
    if bool(a.at) == bool(a.within):
        die("give exactly one of --at or --in")
    at = parse_when(a.at) if a.at else datetime.now() + parse_duration(a.within)
    r = {"id": new_id(d), "text": a.text, "at": at.strftime("%Y-%m-%dT%H:%M"), "done": False}
    d["reminders"].append(r)
    save(d)
    print(f"Reminder #{r['id']} set for {day_label(at.date().isoformat())} at {at:%H:%M}: {a.text}")


# ---------- commands: todos ----------

def cmd_todo_add(d, a):
    t = {"id": new_id(d), "text": a.text, "due": parse_day(a.due).isoformat() if a.due else None,
         "project": a.project, "priority": a.priority, "done": False,
         "created": date.today().isoformat(), "completed": None}
    if a.project and not find_project(d, a.project, required=False):
        print(dim(f"(note: '{a.project}' isn't a registered project yet; add it with: planner project add {a.project})"))
    d["todos"].append(t)
    save(d)
    print(f"Added to-do #{t['id']}: {a.text}" + (f" (due {t['due']})" if t["due"] else ""))


def cmd_todo_list(d, a):
    todos = d["todos"] if a.all else open_todos(d, a.project)
    if a.project and a.all:
        todos = [t for t in todos if (t.get("project") or "").lower() == a.project.lower()]
    if a.json:
        print(json.dumps(todos, ensure_ascii=False))
        return
    if not todos:
        print("No open to-dos." if not a.all else "No to-dos.")
    for t in todos:
        print(todo_line(t))


def find_item(d, item_id, kinds=("events", "reminders", "todos", "projects")):
    for k in kinds:
        for x in d[k]:
            if x["id"] == item_id:
                return k, x
    die(f"nothing with id #{item_id}")


def cmd_todo_done(d, a):
    for i in a.ids:
        _, t = find_item(d, i, ("todos",))
        t["done"], t["completed"] = True, date.today().isoformat()
        print(f"Done: {t['text']}")
    save(d)


def cmd_rm(d, a):
    for i in a.ids:
        kind, x = find_item(d, i)
        d[kind].remove(x)
        if kind == "events" and x.get("google_id"):   # delete it from Google Calendar on the next sync
            d["google"]["tombstones"].append(x["google_id"])
        print(f"Deleted {kind[:-1]} #{i}: {x.get('title') or x.get('text') or x.get('name')}")
    save(d)


# ---------- commands: projects ----------

def find_project(d, name, required=True):
    lower = name.lower()
    for p in d["projects"]:
        if p["name"].lower() == lower:
            return p
    hits = [p for p in d["projects"] if p["name"].lower().startswith(lower)]
    if len(hits) == 1:
        return hits[0]
    if required:
        die(f"no project called '{name}'" + (f" (did you mean: {', '.join(p['name'] for p in hits)})" if hits else ""))
    return None


def git(path, *args, timeout=20):
    try:
        p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def git_summary(path, fetch=False):
    if not path or not Path(path, ".git").exists():
        return None
    if fetch:
        git(path, "fetch", "--quiet", timeout=30)
    _, branch = git(path, "rev-parse", "--abbrev-ref", "HEAD")
    _, status = git(path, "status", "--porcelain")
    changed = len([l for l in status.splitlines() if l.strip()])
    code, counts = git(path, "rev-list", "--left-right", "--count", "@{upstream}...HEAD")
    behind, ahead = (map(int, counts.split()) if code == 0 and counts else (None, None))
    _, last = git(path, "log", "-1", "--format=%cr · %s")
    return {"branch": branch, "uncommitted_files": changed, "ahead": ahead, "behind": behind,
            "has_upstream": code == 0, "last_commit": last}


def git_text(g):
    if g is None:
        return dim("not a git repo")
    bits = [g["branch"]]
    bits.append(red(f"{g['uncommitted_files']} uncommitted") if g["uncommitted_files"] else green("clean"))
    if not g["has_upstream"]:
        bits.append(dim("no remote"))
    else:
        if g["ahead"]:
            bits.append(red(f"{g['ahead']} unpushed"))
        if g["behind"]:
            bits.append(red(f"{g['behind']} to pull"))
    return " · ".join(bits)


def cmd_project_add(d, a):
    if find_project(d, a.name, required=False) and find_project(d, a.name)["name"].lower() == a.name.lower():
        die(f"'{a.name}' already exists")
    path = str(Path(a.path).expanduser().resolve()) if a.path else None
    if path and not Path(path).is_dir():
        die(f"folder not found: {path}")
    p = {"id": new_id(d), "name": a.name, "path": path, "status": "active",
         "description": a.description, "created": date.today().isoformat()}
    d["projects"].append(p)
    save(d)
    print(f"Added project #{p['id']}: {a.name}" + (f" ({path})" if path else ""))


def cmd_project_scan(d, a):
    root = Path(a.folder).expanduser().resolve()
    if not root.is_dir():
        die(f"folder not found: {root}")
    known = {p.get("path") for p in d["projects"]}
    names = {p["name"].lower() for p in d["projects"]}
    added = 0
    for git_dir in sorted(list(root.glob("*/.git")) + list(root.glob("*/*/.git"))):
        repo = git_dir.parent
        if str(repo) in known:
            continue
        name = repo.name
        while name.lower() in names:
            name += "-2"
        d["projects"].append({"id": new_id(d), "name": name, "path": str(repo), "status": "active",
                              "description": None, "created": date.today().isoformat()})
        names.add(name.lower())
        added += 1
        print(f"  + {name}  {dim(str(repo))}")
    save(d)
    print(f"Added {added} project(s)." if added else "No new git repos found.")


def cmd_project_list(d, a):
    projects = sorted(d["projects"], key=lambda p: (p["status"] != "active", p["name"].lower()))
    if a.json:
        print(json.dumps([dict(p, open_todos=len(open_todos(d, p["name"]))) for p in projects], ensure_ascii=False))
        return
    if not projects:
        print("No projects yet. Add one: planner project add NAME --path DIR  (or: planner project scan ~/Projects)")
    for p in projects:
        n = len(open_todos(d, p["name"]))
        st = "" if p["status"] == "active" else dim(f" ({p['status']})")
        print(f"  {bold(p['name'])}{st}  {dim(f'{n} open to-do(s)')}  {dim('#' + str(p['id']))}")


def cmd_project_show(d, a):
    p = find_project(d, a.name)
    g = git_summary(p.get("path"))
    todos = open_todos(d, p["name"])
    if a.json:
        print(json.dumps({"project": p, "git": g, "open_todos": todos}, ensure_ascii=False))
        return
    print(bold(p["name"]) + dim(f"  ({p['status']})"))
    if p.get("description"):
        print(f"  {p['description']}")
    if p.get("path"):
        print(dim(f"  {p['path']}"))
        print(f"  git: {git_text(g)}")
        if g and g.get("last_commit"):
            print(dim(f"  last commit {g['last_commit']}"))
    print(f"\n  {len(todos)} open to-do(s)")
    for t in todos:
        print(todo_line(t))


def cmd_project_set(d, a):
    p = find_project(d, a.name)
    if a.status:
        p["status"] = a.status
    if a.description is not None:
        p["description"] = a.description
    if a.path:
        p["path"] = str(Path(a.path).expanduser().resolve())
    if a.rename:
        p["name"] = a.rename
    save(d)
    print(f"Updated {p['name']}.")


def cmd_project_status(d, a):
    projects = [find_project(d, a.name)] if a.name else [p for p in d["projects"] if p.get("path")]
    summaries = [git_summary(p.get("path"), a.fetch) for p in projects]
    if a.json:
        print(json.dumps([{"name": p["name"], "path": p.get("path"), "git": g}
                          for p, g in zip(projects, summaries)], ensure_ascii=False))
        return
    if not projects:
        print("No projects with a folder. Add some: planner project scan ~/Projects")
    width = max((len(p["name"]) for p in projects), default=0) + 2
    for p, g in zip(projects, summaries):
        print(f"  {bold(p['name'].ljust(width))} {git_text(g)}")
    if not a.fetch:
        print(dim("  (add --fetch to check GitHub for new commits)"))


def cmd_project_update(d, a):
    p = find_project(d, a.name)
    path = p.get("path")
    if not path or not Path(path, ".git").exists():
        die(f"{p['name']} has no git folder")
    g = git_summary(path)
    if g["uncommitted_files"]:
        die(f"{p['name']} has {g['uncommitted_files']} uncommitted change(s); commit or stash them first")
    code, out = git(path, "pull", "--ff-only", timeout=60)
    print(out or ("Pulled." if code == 0 else "git pull failed"))
    if code != 0:
        sys.exit(1)
    if a.install:
        script = Path(path, "install.sh")
        if not script.exists():
            print("No install.sh in this project; nothing to install.")
        elif sys.stdin.isatty() and sys.stdout.isatty():
            sys.exit(subprocess.run(["bash", str(script)], cwd=path).returncode)
        elif open_terminal(f"./install.sh; echo; echo 'Finished. You can close this window.'", cwd=path):
            print("Opened a terminal window to run install.sh (it may ask for your password).")
        else:
            die("couldn't find a terminal to run install.sh; run it yourself")


def cmd_project_rm(d, a):
    p = find_project(d, a.name)
    d["projects"].remove(p)
    save(d)
    print(f"Removed project {p['name']} (its folder and to-dos were not touched).")


# ---------- background: reminders ----------

def cmd_notify(d, a):
    """Run every minute by jarvis-reminders.timer."""
    now = datetime.now()
    changed = False
    for r in d["reminders"]:
        if r.get("done"):
            continue
        at = datetime.fromisoformat(r["at"])
        if at <= now:
            late = now - at
            if late < timedelta(days=1):
                note = f"(was due at {at:%H:%M})" if late > timedelta(minutes=5) else ""
                notify(f"⏰ {r['text']}", note, urgency="critical", icon="appointment-soon")
            r["done"] = True
            changed = True
    for day in (now.date(), now.date() + timedelta(days=1)):
        for e in d["events"]:
            if e.get("remind") is None or not e.get("time") or not occurs_on(e, day):
                continue
            start = datetime.combine(day, datetime.strptime(e["time"], "%H:%M").time())
            key = f"{e['id']}@{day.isoformat()}"
            if key in d["fired"] or not (start - timedelta(minutes=e["remind"]) <= now < start + timedelta(minutes=30)):
                continue
            mins = int((start - now).total_seconds() // 60)
            when = "now" if mins <= 0 else f"in {mins} min" if mins < 60 else f"at {e['time']}"
            notify(e["title"], f"Starts {when}" + (f"\n{e['notes']}" if e.get("notes") else ""))
            d["fired"][key] = now.date().isoformat()
            changed = True
    cutoff = (now.date() - timedelta(days=7)).isoformat()
    for k in [k for k, v in d["fired"].items() if v < cutoff]:
        del d["fired"][k]
        changed = True
    if changed:
        save(d)


# ---------- Google Calendar (two-way) ----------
#
# Events made in Jarvis are copied to your Google Calendar (tagged so they're recognised), and
# edits or deletions made on your phone come back. Google's own events are mirrored into Jarvis
# for yesterday through the next 120 days. Deleting either kind in Jarvis deletes it in Google.

G_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
G_TOKEN = "https://oauth2.googleapis.com/token"
G_REVOKE = "https://oauth2.googleapis.com/revoke"
G_API = "https://www.googleapis.com/calendar/v3"
G_SCOPE = "https://www.googleapis.com/auth/calendar.events"
G_CAL = "primary"
RRULES = {"daily": "FREQ=DAILY", "weekdays": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "weekly": "FREQ=WEEKLY",
          "monthly": "FREQ=MONTHLY", "yearly": "FREQ=YEARLY"}


def google_client():
    raw = read_secret(GOOGLE_CLIENT)
    c = raw and (raw.get("installed") or raw.get("web"))
    if not c or not c.get("client_id"):
        die("Google isn't set up yet. Follow 'Google Calendar' in the README, then: planner google setup client_secret.json")
    return c


def g_token():
    tok = read_secret(GOOGLE_TOKEN)
    if not tok or not tok.get("refresh_token"):
        die("not signed in to Google. Run: planner google login")
    if tok.get("access_token") and tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    c = google_client()
    try:
        new = web("POST", G_TOKEN, {"client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
                                    "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}, form=True)
    except WebError as e:
        if e.status in (400, 401):
            notify("Google Calendar sync stopped", "Sign in again: planner google login", remote=False)
            die("Google sign-in has expired. Run: planner google login")
        raise
    tok.update(access_token=new["access_token"], expires_at=time.time() + new.get("expires_in", 3600) - 60)
    write_secret(GOOGLE_TOKEN, tok)
    return tok["access_token"]


def g_api(method, path, data=None, params=None):
    url = G_API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    return web(method, url, data, headers={"Authorization": f"Bearer {g_token()}"})


def g_event_path(gid):
    return f"/calendars/{G_CAL}/events/{urllib.parse.quote(gid, safe='')}"


def local_tz():
    tz = os.environ.get("TZ", "")
    if "/" in tz:
        return tz.lstrip(":")
    try:
        real = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in real:
            return real.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return None


def to_google(ev, tz):
    body = {"summary": ev["title"], "description": ev.get("notes") or "",
            "extendedProperties": {"private": {"jarvisId": str(ev["id"])}}}
    day = date.fromisoformat(ev["date"])
    if ev.get("time"):
        st = datetime.combine(day, datetime.strptime(ev["time"], "%H:%M").time())
        en = datetime.combine(day, datetime.strptime(ev["end"], "%H:%M").time()) if ev.get("end") else None
        if not en or en <= st:
            en = st + timedelta(hours=1)
        stamp = (lambda x: {"dateTime": x.strftime("%Y-%m-%dT%H:%M:00"), "timeZone": tz}) if tz else \
                (lambda x: {"dateTime": x.astimezone().isoformat(timespec="seconds")})
        body["start"], body["end"] = stamp(st), stamp(en)
    else:
        body["start"], body["end"] = {"date": day.isoformat()}, {"date": (day + timedelta(days=1)).isoformat()}
    rule = RRULES.get(ev.get("repeat", "none"))
    if rule and ev.get("until"):
        u = date.fromisoformat(ev["until"])
        rule += ";UNTIL=" + (datetime(u.year, u.month, u.day, 23, 59, 59).astimezone().astimezone(timezone.utc)
                             .strftime("%Y%m%dT%H%M%SZ") if ev.get("time") else u.strftime("%Y%m%d"))
    body["recurrence"] = ["RRULE:" + rule] if rule else []
    body["reminders"] = ({"useDefault": False, "overrides": [{"method": "popup", "minutes": int(ev["remind"])}]}
                         if ev.get("remind") is not None and ev.get("time") else {"useDefault": True})
    return body


def from_google(g):
    s, e = g.get("start", {}), g.get("end", {})
    if "date" in s:
        day, t, end = s["date"], None, None
    else:
        st = datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")).astimezone()
        en = datetime.fromisoformat(e["dateTime"].replace("Z", "+00:00")).astimezone() if "dateTime" in e else None
        day, t = st.date().isoformat(), st.strftime("%H:%M")
        end = en.strftime("%H:%M") if en and en.date() == st.date() else None
    rem = None
    if t:
        r = g.get("reminders") or {}
        pops = [o["minutes"] for o in r.get("overrides", []) if o.get("method") == "popup"]
        rem = min(pops) if pops else (10 if r.get("useDefault", True) else None)
    repeat, until = "none", None
    for line in g.get("recurrence") or []:
        if line.startswith("RRULE:"):
            parts = dict(p.split("=", 1) for p in line[6:].split(";") if "=" in p)
            freq, byday = parts.get("FREQ"), parts.get("BYDAY")
            if "INTERVAL" in parts and parts["INTERVAL"] != "1":
                continue
            if freq == "WEEKLY" and byday == "MO,TU,WE,TH,FR":
                repeat = "weekdays"
            elif freq in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") and not byday:
                repeat = freq.lower()
            if parts.get("UNTIL"):
                u = parts["UNTIL"]
                until = f"{u[:4]}-{u[4:6]}-{u[6:8]}"
    return {"title": g.get("summary") or "(no title)", "date": day, "time": t, "end": end,
            "notes": g.get("description") or g.get("location") or None, "remind": rem,
            "repeat": repeat, "until": until}


def google_sync(d, quiet=False):
    tz = local_tz()
    gs = d["google"]
    n = {"sent": 0, "updated_here": 0, "removed_here": 0, "deleted_there": 0, "mirrored": 0}

    # 1. events deleted in Jarvis → delete in Google
    for gid in list(gs["tombstones"]):
        try:
            g_api("DELETE", g_event_path(gid))
        except WebError as e:
            if e.status not in (404, 410):
                raise
        gs["tombstones"].remove(gid)
        n["deleted_there"] += 1

    # 2. Jarvis' own events: send new/changed ones, pull edits made on the phone
    for ev in [e for e in d["events"] if e.get("source") != "google"]:
        gid = ev.get("google_id")
        try:
            if gid and ev.get("modified", "") > ev.get("synced", ""):
                r = g_api("PUT", g_event_path(gid), to_google(ev, tz))
            elif not gid:
                r = g_api("POST", f"/calendars/{G_CAL}/events", to_google(ev, tz))
            else:
                r = None
        except WebError as e:
            if e.status not in (404, 410):
                raise
            r = g_api("POST", f"/calendars/{G_CAL}/events", to_google(ev, tz))   # gone from Google: re-create
        if r is not None:
            stamp = now_iso()
            ev.update(google_id=r["id"], google_updated=r.get("updated"), synced=stamp, modified=stamp)
            n["sent"] += 1
            continue
        try:
            g = g_api("GET", g_event_path(gid))
        except WebError as e:
            if e.status not in (404, 410):
                raise
            g = {"status": "cancelled"}
        if g.get("status") == "cancelled":
            d["events"].remove(ev)
            n["removed_here"] += 1
        elif g.get("updated") != ev.get("google_updated"):
            ev.update(from_google(g))
            stamp = now_iso()
            ev.update(google_updated=g.get("updated"), synced=stamp, modified=stamp)
            n["updated_here"] += 1

    # 3. Google's own events, yesterday → +120 days, mirrored into Jarvis
    ours = {e["google_id"] for e in d["events"] if e.get("google_id") and e.get("source") != "google"}
    start = datetime.combine(date.today() - timedelta(days=1), datetime.min.time()).astimezone()
    items, page = [], None
    while True:
        params = {"singleEvents": "true", "orderBy": "startTime", "maxResults": 250,
                  "timeMin": start.isoformat(), "timeMax": (start + timedelta(days=121)).isoformat()}
        if page:
            params["pageToken"] = page
        r = g_api("GET", f"/calendars/{G_CAL}/events", params=params)
        items += r.get("items", [])
        page = r.get("nextPageToken")
        if not page:
            break
    mirror = {e["google_id"]: e for e in d["events"] if e.get("source") == "google"}
    seen = set()
    for g in items:
        private = (g.get("extendedProperties") or {}).get("private") or {}
        if g.get("status") == "cancelled" or private.get("jarvisId") or g.get("recurringEventId") in ours or g["id"] in ours:
            continue
        f = from_google(g)
        f.update(repeat="none", until=None)
        seen.add(g["id"])
        if g["id"] in mirror:
            mirror[g["id"]].update(f)
        else:
            d["events"].append({"id": new_id(d), **f, "source": "google", "google_id": g["id"]})
        n["mirrored"] += 1
    d["events"] = [e for e in d["events"] if e.get("source") != "google" or e["google_id"] in seen]
    gs["last_sync"] = now_iso()
    save(d)
    if not quiet:
        print(f"Synced with Google Calendar: {n['sent']} sent, {n['updated_here']} updated from Google, "
              f"{n['removed_here']} removed (deleted in Google), {n['deleted_there']} deleted in Google, "
              f"{n['mirrored']} Google events in Jarvis.")


def cmd_google(d, a):
    if a.action == "setup":
        if not a.file:
            die("give the client_secret JSON you downloaded: planner google setup ~/Downloads/client_secret_….json")
        try:
            raw = json.loads(Path(a.file).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            die(f"can't read {a.file}: {e}")
        if not (raw.get("installed") or {}).get("client_id"):
            die("that file isn't a 'Desktop app' OAuth client. In Google Cloud, create one of type Desktop app.")
        write_secret(GOOGLE_CLIENT, raw)
        print("Saved. Now sign in: planner google login")
    elif a.action == "login":
        google_login()
        google_sync(d)
    elif a.action == "sync":
        if a.quiet and not read_secret(GOOGLE_TOKEN):
            return   # not set up: the timer stays silent
        google_sync(d, quiet=a.quiet)
    elif a.action == "status":
        tok = read_secret(GOOGLE_TOKEN)
        if not read_secret(GOOGLE_CLIENT):
            print("Not set up. See 'Google Calendar' in the README.")
        elif not tok:
            print("Set up but not signed in. Run: planner google login")
        else:
            mirrored = sum(1 for e in d["events"] if e.get("source") == "google")
            sent = sum(1 for e in d["events"] if e.get("google_id") and e.get("source") != "google")
            print(f"Signed in. Last sync: {d['google'].get('last_sync') or 'never'}. "
                  f"{sent} Jarvis event(s) in Google, {mirrored} Google event(s) in Jarvis.")
    elif a.action == "logout":
        tok = read_secret(GOOGLE_TOKEN)
        if tok and tok.get("refresh_token"):
            try:
                web("POST", G_REVOKE, {"token": tok["refresh_token"]}, form=True)
            except WebError:
                pass
        GOOGLE_TOKEN.unlink(missing_ok=True)
        d["events"] = [e for e in d["events"] if e.get("source") != "google"]
        for e in d["events"]:
            for k in ("google_id", "google_updated", "synced"):
                e.pop(k, None)
        d["google"] = {"tombstones": [], "last_sync": None}
        save(d)
        print("Signed out of Google. Google's events were removed from Jarvis; your Jarvis events stay.")


def google_login():
    c = google_client()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [None])[0] == state:
                result.update({k: v[0] for k, v in q.items()})
            ok = "code" in result
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = ("Jarvis is connected to your Google Calendar. You can close this tab."
                   if ok else "Sign-in didn't finish. Go back to the terminal and try again.")
            self.wfile.write(f"<p style='font:16px sans-serif;margin:3em'>{msg}</p>".encode())

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 5
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = G_AUTH + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": G_SCOPE,
        "access_type": "offline", "prompt": "consent", "code_challenge": challenge,
        "code_challenge_method": "S256", "state": state})
    print("Opening your browser to sign in to Google. If it doesn't open, visit:\n\n" + url + "\n")
    if shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 300
    while "code" not in result and "error" not in result and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if "code" not in result:
        die(f"sign-in didn't finish ({result.get('error', 'timed out after 5 minutes')})")
    tok = web("POST", G_TOKEN, {"code": result["code"], "client_id": c["client_id"],
                                "client_secret": c.get("client_secret", ""), "redirect_uri": redirect,
                                "grant_type": "authorization_code", "code_verifier": verifier}, form=True)
    if not tok.get("refresh_token"):
        die("Google didn't hand over a long-term key. Run: planner google logout, then planner google login")
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    write_secret(GOOGLE_TOKEN, tok)
    print("Signed in to Google.")


# ---------- main ----------

def main():
    p = argparse.ArgumentParser(prog="planner", description="Events, reminders, to-dos and projects",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("agenda", aliases=["today"], help="show the agenda (default)")
    s.add_argument("--days", type=int, default=1)
    s.add_argument("--start", help="first day (default today)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--notify", action="store_true", help="send today's agenda as a desktop notification")
    s.set_defaults(fn=cmd_agenda)

    ev = sub.add_parser("event", help="calendar events").add_subparsers(dest="sub", required=True)
    s = ev.add_parser("add")
    s.add_argument("title")
    s.add_argument("date")
    s.add_argument("time", nargs="?")
    s.add_argument("--end")
    s.add_argument("--repeat", choices=REPEATS, default="none")
    s.add_argument("--until", help="last day a repeating event happens")
    s.add_argument("--remind", help="minutes (or 1h, 1d) before to notify")
    s.add_argument("--notes")
    s.set_defaults(fn=cmd_event_add)
    s = ev.add_parser("edit")
    s.add_argument("id", type=int)
    s.add_argument("--title")
    s.add_argument("--date")
    s.add_argument("--time", help="new start time, or 'none' for all day")
    s.add_argument("--end", help="new end time, or 'none'")
    s.add_argument("--repeat", choices=REPEATS)
    s.add_argument("--remind", help="minutes before (or 1h), or 'off'")
    s.add_argument("--notes")
    s.set_defaults(fn=cmd_event_edit)
    s = ev.add_parser("list")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_event_list)
    s = ev.add_parser("rm")
    s.add_argument("ids", type=int, nargs="+")
    s.set_defaults(fn=cmd_rm)

    s = sub.add_parser("remind", help="one-off reminder")
    s.add_argument("text")
    s.add_argument("--at", help="when, e.g. 'tomorrow 9am'")
    s.add_argument("--in", dest="within", help="how long from now, e.g. 2h")
    s.set_defaults(fn=cmd_remind)

    td = sub.add_parser("todo", help="to-dos").add_subparsers(dest="sub", required=True)
    s = td.add_parser("add")
    s.add_argument("text")
    s.add_argument("--due")
    s.add_argument("--project")
    s.add_argument("--priority", choices=list(PRIORITIES), default="normal")
    s.set_defaults(fn=cmd_todo_add)
    s = td.add_parser("list", aliases=["ls"])
    s.add_argument("--project")
    s.add_argument("--all", action="store_true", help="include finished ones")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_todo_list)
    s = td.add_parser("done")
    s.add_argument("ids", type=int, nargs="+")
    s.set_defaults(fn=cmd_todo_done)
    s = td.add_parser("rm")
    s.add_argument("ids", type=int, nargs="+")
    s.set_defaults(fn=cmd_rm)

    pj = sub.add_parser("project", help="projects").add_subparsers(dest="sub", required=True)
    s = pj.add_parser("add")
    s.add_argument("name")
    s.add_argument("--path")
    s.add_argument("--description")
    s.set_defaults(fn=cmd_project_add)
    s = pj.add_parser("scan")
    s.add_argument("folder")
    s.set_defaults(fn=cmd_project_scan)
    s = pj.add_parser("list", aliases=["ls"])
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_project_list)
    s = pj.add_parser("show")
    s.add_argument("name")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_project_show)
    s = pj.add_parser("set")
    s.add_argument("name")
    s.add_argument("--status", choices=["active", "paused", "done"])
    s.add_argument("--description")
    s.add_argument("--path")
    s.add_argument("--rename")
    s.set_defaults(fn=cmd_project_set)
    s = pj.add_parser("status")
    s.add_argument("name", nargs="?")
    s.add_argument("--fetch", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_project_status)
    s = pj.add_parser("update")
    s.add_argument("name")
    s.add_argument("--install", action="store_true", help="re-run install.sh after pulling")
    s.set_defaults(fn=cmd_project_update)
    s = pj.add_parser("rm")
    s.add_argument("name")
    s.set_defaults(fn=cmd_project_rm)

    s = sub.add_parser("rm", help="delete an event, reminder, to-do or project by #id")
    s.add_argument("ids", type=int, nargs="+")
    s.set_defaults(fn=cmd_rm)

    s = sub.add_parser("notify", help="send due reminders (run by a timer)")
    s.set_defaults(fn=cmd_notify)

    s = sub.add_parser("discord", help="also send reminders to a Discord channel")
    s.add_argument("action", choices=["set", "test", "off"])
    s.add_argument("url", nargs="?")
    s.set_defaults(fn=cmd_discord)

    s = sub.add_parser("push", help="send a message to Discord (used by syscheck)")
    s.add_argument("title")
    s.add_argument("body", nargs="?")
    s.set_defaults(fn=cmd_push)

    s = sub.add_parser("google", help="two-way Google Calendar sync")
    s.add_argument("action", choices=["setup", "login", "sync", "status", "logout"])
    s.add_argument("file", nargs="?", help="for setup: the client_secret JSON from Google Cloud")
    s.add_argument("--quiet", action="store_true")
    s.set_defaults(fn=cmd_google)

    a = p.parse_args()
    if not hasattr(a, "fn"):
        a = p.parse_args(["agenda"])
    try:
        with locked():
            a.fn(load(), a)
    except WebError as e:
        die(str(e))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
