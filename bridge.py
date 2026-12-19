#!/usr/bin/env python3
"""jarvis-bridge - the only door from Jarvis' container to your PC.

Runs on your PC as a systemd user service and listens on a private socket
(~/.local/share/jarvis/bridge.sock) that only the Jarvis container can reach.
The container can ask for one of the named ACTIONS below and nothing else:
arguments are checked against strict rules, and actions marked "confirm"
pop up a desktop dialog that you must accept first.
"""
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SOCKET = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "jarvis" / "bridge.sock"
BIN = HOME / ".local" / "bin"

NAME = r"^[A-Za-z0-9@_.:+][A-Za-z0-9@_.:+\-]{0,63}$"   # service / project names; can't start with '-'
TEXT = r"^[^\-\x00-\x1f][^\x00-\x1f]{0,119}$"            # free text (notes, items): one line, no leading '-'
AMOUNT = r"^\d{1,7}(\.\d{1,2})?$"
AMOUNT_BIG = r"^\d{1,9}(\.\d{1,2})?$"   # a house or car price (up to 999,999,999)
DAY = r"^\d{4}-\d{2}-\d{2}$"
MONTH = r"^\d{4}-\d{2}$"
PLANNED = r"^[^\-\x00-\x1f][^\x00-\x1f]{0,1999}$"            # planned expenses: "2027-03 15000 laptop; …", one line
PLANNAME = r"^[A-Za-z0-9][A-Za-z0-9 _'.&-]{0,59}$"           # a custom plan's name, e.g. "House plan"
QUESTION = r"^[^\-\x00-\x1f][^\x00-\x1f]{0,399}$"          # a research question: one line, up to 400 characters
PDF = r"^[^\-\x00-\x1f][^\x00-\x1f]{0,399}\.[pP][dD][fF]$"  # a PDF path or file name (gisa-job checks where it is)
PATH = r"^[^\-\x00-\x1f][^\x00-\x1f]{0,399}$"              # a file or folder (ai-files checks it's in an allowed folder)
URL = r"^https?://[^\s\x00-\x1f]{1,600}$"                  # a web address (ai-web refuses private addresses)
MONTHWORD = r"^(\d{4}-\d{1,2}|[A-Za-z]{3,9}\.?( (of )?\d{4})?)$"   # 2027-12, December, Dec 2027
RATE = r"^\d{1,2}(\.\d{1,3})?$"                     # an interest or dividend rate, % a year
YEAR = r"^\d{4}$"
DATEWORD = r"^(\d{4}-\d{2}-\d{2}|\d{4}-\d{1,2}|[A-Za-z]{3,9}\.?( (of )?\d{4})?)$"   # 2027-03-16, 2027-03, March 2027
COUNT = r"^\d{1,3}$"
PARTNO = r"^\d{1,3}$"
CONTENT = r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]{1,100000}$"   # file text to write: many lines, may start with '-' (never parsed as an option)
DRAFT = r"^[^\-\x00-\x08\x0b\x0c\x0e-\x1f][^\x00-\x08\x0b\x0c\x0e-\x1f]{0,19999}$"   # a saved draft: many lines

# action: command template, parameter rules, timeout, and an optional confirmation question
ACTIONS = {
    "ping": {"argv": None},
    "system_report": {"argv": ["syscheck", "report"], "timeout": 150},
    "system_updates": {"argv": ["syscheck", "updates"], "timeout": 150},
    "system_upgrade": {"argv": ["syscheck", "upgrade"], "confirm": "Start a full system update?"},
    "services_status": {"argv": ["syscheck", "services"]},
    "service_info": {"argv": ["syscheck", "service", "{action}", "{name}"],
                     "params": {"action": ["status", "logs"], "name": NAME}},
    "service_control": {"argv": ["syscheck", "service", "{action}", "{name}"],
                        "params": {"action": ["start", "stop", "restart"], "name": NAME},
                        "confirm": "{action} the service '{name}'?", "timeout": 120},
    "cleanup_report": {"argv": ["syscheck", "clean"], "timeout": 60},
    "cleanup_run": {"argv": ["syscheck", "clean", "--run"],
                    "confirm": "Clean the package cache, remove unused packages and trim old logs?"},
    "projects_git_status": {"argv": ["planner", "project", "status", "--fetch"], "timeout": 120},
    "project_update": {"argv": ["planner", "project", "update", "{name}", "--install"],
                       "params": {"name": NAME}, "timeout": 120,
                       "confirm": "Pull the latest code for '{name}' from GitHub and re-run its installer?"},

    # Google Calendar (runs on the PC, where the Google sign-in lives)
    "calendar_sync": {"argv": ["planner", "google", "sync"], "timeout": 90},

    # Surplus, your finance app (through its own API on this PC)
    "finance_summary": {"argv": ["finance", "summary", ["--month", "{month}"]],
                        "params": {"month": MONTH}, "optional": ["month"]},
    "finance_spending": {"argv": ["finance", "spending", ["--month", "{month}"], ["--category", "{category}"]],
                         "params": {"month": MONTH, "category": TEXT}, "optional": ["month", "category"]},
    "finance_goals": {"argv": ["finance", "goals"]},
    "finance_recent": {"argv": ["finance", "recent"]},
    "finance_income": {"argv": ["finance", "income"]},
    # calculators by Surplus' PH rules; nothing is saved
    "finance_tax": {"argv": ["finance", "tax", ["--who", "{who}"], ["--salary", "{salary}"], ["--allowance", "{allowance}"],
                             ["--taxable-allowance", "{taxable_allowance}"], ["--thirteenth", "{thirteenth}"], ["--bonus", "{bonus}"],
                             ["--freelance", "{freelance}"], ["--type", "{type}"], ["--minimum-wage", "{minimum_wage}"], ["--compare", "{compare}"]],
                    "params": {"who": NAME, "salary": AMOUNT, "allowance": AMOUNT, "taxable_allowance": AMOUNT, "thirteenth": AMOUNT,
                               "bonus": AMOUNT, "freelance": AMOUNT, "type": ["employed", "self", "voluntary", "ofw", "kasambahay"],
                               "minimum_wage": ["yes", "no"], "compare": ["yes", "no"]},
                    "optional": ["who", "salary", "allowance", "taxable_allowance", "thirteenth", "bonus", "freelance", "type", "minimum_wage", "compare"]},
    "finance_house": {"argv": ["finance", "house", "--price", "{price}", ["--by", "{by}"], ["--age", "{age}"], ["--who", "{who}"],
                               ["--down", "{down}"], ["--rate", "{rate}"], ["--years", "{years}"], ["--growth", "{growth}"]],
                      "params": {"price": AMOUNT_BIG, "by": YEAR, "age": COUNT, "who": NAME, "down": RATE, "rate": RATE, "years": COUNT, "growth": RATE},
                      "optional": ["by", "age", "who", "down", "rate", "years", "growth"]},
    "finance_13th": {"argv": ["finance", "13th", ["--who", "{who}"], ["--salary", "{salary}"], ["--year", "{year}"], ["--start", "{start}"],
                              ["--end", "{end}"], ["--raise", "{raise}"], ["--unpaid", "{unpaid}"], ["--days", "{days}"], ["--bonus", "{bonus}"]],
                     "params": {"who": NAME, "salary": AMOUNT, "year": YEAR, "start": DATEWORD, "end": DATEWORD, "raise": TEXT,
                                "unpaid": COUNT, "days": ["261", "313"], "bonus": AMOUNT},
                     "optional": ["who", "salary", "year", "start", "end", "raise", "unpaid", "days", "bonus"]},
    "finance_payslips": {"argv": ["finance", "payslips", ["--month", "{month}"], ["--who", "{who}"]],
                         "params": {"month": MONTH, "who": NAME}, "optional": ["month", "who"]},
    "finance_statements": {"argv": ["finance", "statements", ["--month", "{month}"]],
                           "params": {"month": MONTH}, "optional": ["month"]},
    "finance_payslip_salary": {"argv": ["finance", "payslip-salary", "{who}"], "params": {"who": NAME},
                               "confirm": "Set {who}'s basic salary in Surplus to what their latest payslip shows?"},
    "finance_forecast": {"argv": ["finance", "forecast", ["--from", "{from}"], ["--to", "{to}"], ["--bonus", "{bonus}"],
                                  ["--people", "{people}"], ["--by", "{by}"], ["--planned", "{planned}"]],
                         "params": {"from": MONTH, "to": MONTH, "bonus": ["yes", "no", "both"], "people": ["yes", "no"],
                                    "by": ["month", "year"], "planned": PLANNED},
                         "optional": ["from", "to", "bonus", "people", "by", "planned"]},
    # custom plans: projections from scratch (Surplus take-home + listed costs), saved by name; Surplus isn't changed
    "finance_plan_list": {"argv": ["finance", "plan", "list"]},
    "finance_plan_save": {"argv": ["finance", "plan", "save", "{name}", "--items", "{items}", ["--mode", "{mode}"],
                                   ["--from", "{from}"], ["--to", "{to}"], ["--bonus", "{bonus}"], ["--people", "{people}"],
                                   ["--pay", "{pay}"]],
                          "params": {"name": PLANNAME, "items": PLANNED, "mode": ["add", "replace"], "from": MONTH,
                                     "to": MONTH, "bonus": ["yes", "no", "both"], "people": ["yes", "no"], "pay": PLANNED},
                          "optional": ["mode", "from", "to", "bonus", "people", "pay"]},
    "finance_plan_add": {"argv": ["finance", "plan", "save", "{name}", "--items", "{items}", "--mode", "add", "--must-exist", "yes",
                                  ["--preview", "{preview}"]],
                         "params": {"name": PLANNAME, "items": PLANNED, "preview": ["yes", "no"]}, "optional": ["preview"]},
    "finance_plan_breakdown": {"argv": ["finance", "plan", "breakdown", "{name}", ["--bonus", "{bonus}"]],
                               "params": {"name": PLANNAME, "bonus": ["yes", "no"]}, "optional": ["bonus"]},
    "finance_plan_pay": {"argv": ["finance", "plan", "pay", "{name}", "--changes", "{changes}", ["--people", "{people}"],
                                  ["--starting", "{starting}"], ["--preview", "{preview}"]],
                         "params": {"name": PLANNAME, "changes": PLANNED, "people": ["yes", "no"], "starting": MONTHWORD,
                                    "preview": ["yes", "no"]},
                         "optional": ["people", "starting", "preview"]},
    "finance_plan_run": {"argv": ["finance", "plan", "run", "{name}", ["--from", "{from}"], ["--to", "{to}"],
                                  ["--bonus", "{bonus}"], ["--people", "{people}"], ["--by", "{by}"]],
                         "params": {"name": PLANNAME, "from": MONTH, "to": MONTH, "bonus": ["yes", "no", "both"],
                                    "people": ["yes", "no"], "by": ["month", "year"]},
                         "optional": ["from", "to", "bonus", "people", "by"]},
    "finance_plan_remove": {"argv": ["finance", "plan", "remove", "{name}", "--items", "{items}", ["--preview", "{preview}"]],
                            "params": {"name": PLANNAME, "items": PLANNED, "preview": ["yes", "no"]}, "optional": ["preview"]},
    "finance_plan_change": {"argv": ["finance", "plan", "change", "--items", "{items}", ["--plan", "{name}"], ["--month", "{month}"], ["--amount", "{amount}"], ["--preview", "{preview}"]],
                            "params": {"name": PLANNAME, "items": PLANNED, "month": MONTHWORD, "amount": AMOUNT, "preview": ["yes", "no"]},
                            "optional": ["name", "month", "amount", "preview"]},
    # A/B testing: copy a plan, change the copy, compare them; when a new purchase fits
    "finance_plan_copy": {"argv": ["finance", "plan", "copy", "{name}", "--as", "{new}"], "params": {"name": PLANNAME, "new": PLANNAME}},
    "finance_plan_rename": {"argv": ["finance", "plan", "rename", "{name}", "--as", "{new}"], "params": {"name": PLANNAME, "new": PLANNAME}},
    "finance_plan_compare": {"argv": ["finance", "plan", "compare", "{a}", "--with", "{b}"], "params": {"a": PLANNAME, "b": PLANNAME}, "timeout": 90},
    "finance_plan_afford": {"argv": ["finance", "plan", "afford", "{name}", "--amount", "{amount}", ["--what", "{what}"], ["--for", "{for}"],
                                    ["--keep", "{keep}"], ["--after", "{after}"], ["--add", "{add}"]],
                            "params": {"name": PLANNAME, "amount": AMOUNT, "what": TEXT, "for": NAME, "keep": AMOUNT, "after": MONTHWORD,
                                       "add": ["yes", "no"]},
                            "optional": ["what", "for", "keep", "after", "add"], "timeout": 180},
    # calculators: MP2 savings and government / bank loans (optionally into a plan as a monthly cost)
    "finance_mp2": {"argv": ["finance", "mp2", ["--monthly", "{monthly}"], ["--lump", "{lump}"], ["--years", "{years}"], ["--rate", "{rate}"],
                             ["--payout", "{payout}"], ["--plan", "{plan}"], ["--starting", "{starting}"]],
                    "params": {"monthly": AMOUNT, "lump": AMOUNT, "years": COUNT, "rate": RATE, "payout": ["compounded", "yearly"],
                               "plan": PLANNAME, "starting": MONTHWORD},
                    "optional": ["monthly", "lump", "years", "rate", "payout", "plan", "starting"]},
    "finance_loan": {"argv": ["finance", "loan", "{type}", "--amount", "{amount}", ["--months", "{months}"], ["--rate", "{rate}"],
                              ["--addon", "{addon}"], ["--plan", "{plan}"], ["--starting", "{starting}"], ["--for", "{for}"], ["--what", "{what}"]],
                     "params": {"type": ["sss", "mpl", "housing", "car", "bank"], "amount": AMOUNT, "months": COUNT, "rate": RATE,
                                "addon": ["yes", "no"], "plan": PLANNAME, "starting": MONTHWORD, "for": NAME, "what": TEXT},
                     "optional": ["months", "rate", "addon", "plan", "starting", "for", "what"]},
    # exports (Excel / CSV / backup) and charts
    "finance_export": {"argv": ["finance", "export", "{what}", ["--month", "{month}"], ["--year", "{year}"], ["--from", "{from}"], ["--to", "{to}"],
                                ["--format", "{format}"], ["--plan", "{plan}"], ["--with", "{with}"], ["--charts", "{charts}"]],
                       "params": {"what": ["spending", "statements", "payslips", "accounts", "budget", "all", "plan", "compare", "backup"],
                                  "month": MONTH, "year": YEAR, "from": MONTH, "to": MONTH, "format": ["xlsx", "csv"], "plan": PLANNAME,
                                  "with": PLANNAME, "charts": ["yes", "no"]},
                       "optional": ["month", "year", "from", "to", "format", "plan", "with", "charts"], "timeout": 120},
    "finance_chart": {"argv": ["finance", "chart", "{kind}", ["--month", "{month}"], ["--year", "{year}"], ["--from", "{from}"], ["--to", "{to}"]],
                      "params": {"kind": ["spending", "trend", "networth", "income"], "month": MONTH, "year": YEAR, "from": MONTH, "to": MONTH},
                      "optional": ["month", "year", "from", "to"], "timeout": 60},
    "finance_plan_goals": {"argv": ["finance", "plan", "goals", "{name}"], "params": {"name": PLANNAME}},
    "finance_plan_split": {"argv": ["finance", "plan", "split", "{name}", "--how", "{how}"],
                           "params": {"name": PLANNAME, "how": ["equal", "income"]}},
    "finance_plan_aside": {"argv": ["finance", "plan", "aside", "{name}", "--how", "{how}"],
                           "params": {"name": PLANNAME, "how": ["level", "per-item"]}},
    "finance_plan_fit": {"argv": ["finance", "plan", "fit", "{name}", ["--keep", "{keep}"], ["--move", "{move}"],
                                 ["--apply", "{apply}"]],
                         "params": {"name": PLANNAME, "keep": AMOUNT, "move": PLANNED, "apply": ["yes", "no"]},
                         "optional": ["keep", "move", "apply"]},
    "finance_plan_delete": {"argv": ["finance", "plan", "delete", "{name}"], "params": {"name": PLANNAME},
                            "confirm": "Delete the custom plan '{name}'? (Surplus isn't affected.)"},
    "finance_set_income": {"argv": ["finance", "set-income", "{who}", "{field}", "{amount}"],
                           "params": {"who": NAME, "field": ["salary", "allowance", "bonus", "other", "freelance",
                                                             "freelance-expenses"], "amount": AMOUNT},
                           "confirm": "Change {who}'s {field} in Surplus to {amount}?"},
    "finance_review": {"argv": ["finance", "review"], "timeout": 60},
    "finance_afford": {"argv": ["finance", "afford", "--amount", "{amount}", ["--what", "{what}"], ["--month", "{month}"], ["--for", "{for}"],
                                ["--keep", "{keep}"]],
                       "params": {"amount": AMOUNT, "what": TEXT, "month": MONTHWORD, "for": NAME, "keep": AMOUNT},
                       "optional": ["what", "month", "for", "keep"], "timeout": 60},
    "finance_goal_add": {"argv": ["finance", "goal", "add", "--name", "{name}", "--target", "{target}", ["--date", "{date}"], ["--for", "{for}"],
                                  ["--saved", "{saved}"], ["--importance", "{importance}"]],
                         "params": {"name": TEXT, "target": AMOUNT, "date": MONTHWORD, "for": NAME, "saved": AMOUNT, "importance": ["need", "want", "nice"]},
                         "optional": ["date", "for", "saved", "importance"],
                         "confirm": "Add the goal '{name}' ({target}) to Surplus?"},
    "finance_goal_change": {"argv": ["finance", "goal", "change", "{goal}", ["--target", "{target}"], ["--date", "{date}"], ["--rename", "{rename}"],
                                     ["--for", "{for}"], ["--importance", "{importance}"]],
                            "params": {"goal": TEXT, "target": AMOUNT, "date": MONTHWORD, "rename": TEXT, "for": NAME, "importance": ["need", "want", "nice"]},
                            "optional": ["target", "date", "rename", "for", "importance"],
                            "confirm": "Change the goal '{goal}' in Surplus?"},
    "finance_goal_remove": {"argv": ["finance", "goal", "remove", "{goal}"], "params": {"goal": TEXT},
                            "confirm": "Delete the goal '{goal}' from Surplus?"},
    "finance_goal_save": {"argv": ["finance", "goal", "save", "{goal}", "--amount", "{amount}", ["--withdraw", "{withdraw}"], ["--by", "{by}"]],
                          "params": {"goal": TEXT, "amount": AMOUNT, "withdraw": ["yes", "no"], "by": NAME},
                          "optional": ["withdraw", "by"]},
    "finance_add_expense": {"argv": ["finance", "add", "{amount}", ["--item", "{item}"], ["--note", "{note}"],
                                     ["--date", "{date}"]],
                            "params": {"amount": AMOUNT, "item": TEXT, "note": TEXT, "date": DAY},
                            "optional": ["item", "note", "date"]},
    "finance_paid": {"argv": ["finance", "paid", "{what}", ["--date", "{date}"], ["--preview", "{preview}"]],
                     "params": {"what": TEXT, "date": DAY, "preview": ["yes", "no"]},
                     "optional": ["date", "preview"]},
    "finance_undo": {"argv": ["finance", "undo"],
                     "confirm": "Remove the spending Jarvis logged last?"},

    # Gisa, the research AI (shares the model; writes notes into your notes folder)
    "research_find": {"argv": ["gisa-job", "find", "{query}"], "params": {"query": TEXT}, "timeout": 70},
    "research_ask": {"argv": ["gisa-job", "ask", "{source}", "{question}"],
                     "params": {"source": NAME, "question": QUESTION}, "timeout": 300},
    "research_analyse": {"argv": ["gisa-job", "analyse", "{pdf}"], "params": {"pdf": PDF}, "timeout": 30},
    "research_pdfs": {"argv": ["gisa-job", "pdfs"], "timeout": 30},
    "research_status": {"argv": ["gisa-job", "status"]},
    "research_web": {"argv": ["gisa-job", "web", "{url}"], "params": {"url": URL}, "timeout": 30},
    "research_brief": {"argv": ["gisa-job", "brief", "{question}"], "params": {"question": QUESTION}, "timeout": 300},
    "research_deep": {"argv": ["gisa-job", "deep", "{question}"], "params": {"question": QUESTION}, "timeout": 30},
    "research_add": {"argv": ["gisa-job", "add", "{thought}"], "params": {"thought": QUESTION}, "timeout": 130},
    "research_pool": {"argv": ["gisa-job", "pool"], "timeout": 60},

    # Your files: read-only, inside the folders in ~/.config/assistant/files.json; drafts go to one folder
    "files_search": {"argv": ["ai-files", "search", "{query}"], "params": {"query": TEXT}, "timeout": 40},
    "files_list": {"argv": ["ai-files", "list", "{path}"], "params": {"path": PATH}},
    "files_read": {"argv": ["ai-files", "read", "{path}", ["{part}"]], "params": {"path": PATH, "part": PARTNO},
                   "optional": ["part"]},
    "files_save_draft": {"argv": ["ai-files", "save", "{title}", "{text}"], "params": {"title": TEXT, "text": DRAFT}},
    "files_roots": {"argv": ["ai-files", "roots"]},

    # Changing files: only inside the "write" folders in files.json (your storage drive). Every change is backed
    # up first and files_undo reverses it; delete and move ask on the desktop.
    "files_write": {"argv": ["ai-files", "write", "{path}", "{text}", ["{mode}"]],
                    "params": {"path": PATH, "text": CONTENT, "mode": ["new", "overwrite", "append"]},
                    "optional": ["mode"]},
    "files_edit": {"argv": ["ai-files", "edit", "{path}", "{old}", ["{new}"]],
                   "params": {"path": PATH, "old": CONTENT, "new": CONTENT}, "optional": ["new"]},
    "files_mkdir": {"argv": ["ai-files", "mkdir", "{path}"], "params": {"path": PATH}},
    "files_move": {"argv": ["ai-files", "move", "{source}", "{target}"], "params": {"source": PATH, "target": PATH},
                   "confirm": "Move or rename\n{source}\nto\n{target}?"},
    "files_delete": {"argv": ["ai-files", "delete", "{path}"], "params": {"path": PATH},
                     "confirm": "Delete {path}?\n(It's kept in the backups; 'undo' brings it back.)"},
    "files_undo": {"argv": ["ai-files", "undo"]},
    "files_changes": {"argv": ["ai-files", "changes"]},

    # Your research library: your own index over what you gathered (Library folder, clippings, PDFs, docs)
    "library_search": {"argv": ["library", "search", "{query}"], "params": {"query": QUESTION}, "timeout": 60},
    "library_read": {"argv": ["library", "read", "{doc}", ["{part}"]], "params": {"doc": PARTNO, "part": PARTNO},
                     "optional": ["part"]},
    "library_add": {"argv": ["library", "add", "{url}"], "params": {"url": URL}, "timeout": 60},
    "library_ocr": {"argv": ["library", "ocr", "{doc}"], "params": {"doc": PARTNO}, "timeout": 30},
    "library_add_download": {"argv": ["library", "add-download", ["{name}"]], "params": {"name": TEXT},
                             "optional": ["name"], "timeout": 60},
    "library_add_site": {"argv": ["library", "add-site", "{url}", ["--max", "{max}"], "--background"],
                         "params": {"url": URL, "max": PARTNO}, "optional": ["max"], "timeout": 30},
    "library_status": {"argv": ["library", "status"]},

    # The web (from the PC; the containers stay offline). Private and local addresses are refused.
    "web_search": {"argv": ["ai-web", "search", "{query}"], "params": {"query": QUESTION}, "timeout": 40},
    "web_read": {"argv": ["ai-web", "read", "{url}", ["{part}"]], "params": {"url": URL, "part": PARTNO},
                 "optional": ["part"], "timeout": 40},
}


def log(msg):
    print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)


def check_args(spec, args):
    rules = spec.get("params", {})
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    extra = set(args) - set(rules)
    if extra:
        raise ValueError(f"unexpected argument(s): {', '.join(sorted(extra))}")
    clean = {}
    for key, rule in rules.items():
        val = args.get(key)
        if (val is None or val == "") and key in spec.get("optional", []):
            continue
        if not isinstance(val, str) or not val:
            raise ValueError(f"missing argument: {key}")
        if rule is AMOUNT or rule is AMOUNT_BIG:   # "42,000", "₱42000", "42k" -> "42000"
            m = re.fullmatch(r"₱?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|m|million)?", val.strip(), re.I)
            if m:
                n = float(m.group(1).replace(",", "")) * {"k": 1e3, "m": 1e6, "million": 1e6}.get((m.group(2) or "").lower(), 1)
                val = str(int(n)) if n == int(n) else f"{n:.2f}"
        if isinstance(rule, list) and val not in rule:
            raise ValueError(f"{key} must be one of: {', '.join(rule)}")
        if isinstance(rule, str) and not re.fullmatch(rule, val):
            raise ValueError(f"invalid {key}: {val!r}")
        clean[key] = val
    return clean


def confirm(question):
    """Ask on the desktop. No answer, or no way to ask, means no."""
    for cmd in (["kdialog", "--title", "Jarvis", "--yesno", question],
                ["zenity", "--question", "--title=Jarvis", f"--text={question}"]):
        if shutil.which(cmd[0]):
            try:
                return subprocess.run(cmd, timeout=180).returncode == 0
            except subprocess.TimeoutExpired:
                return False
    return False


def handle_request(req):
    action = req.get("action") if isinstance(req, dict) else None
    spec = ACTIONS.get(action)
    if not spec:
        return {"ok": False, "output": f"unknown action: {action!r}"}
    if spec["argv"] is None:
        return {"ok": True, "output": "pong"}
    try:
        args = check_args(spec, req.get("args") or {})
    except ValueError as e:
        log(f"REFUSED {action}: {e}")
        return {"ok": False, "output": f"refused: {e}"}
    if spec.get("confirm"):
        question = spec["confirm"].format(**args)
        question = question[0].upper() + question[1:]
        if not confirm(f"Jarvis wants to:\n\n{question}"):
            log(f"DECLINED {action} {args}")
            return {"ok": False, "output": "The user declined this on their desktop. Don't retry it."}
    argv = []
    for part in spec["argv"]:   # a list is an optional group, left out when its value wasn't given
        group = part if isinstance(part, list) else [part]
        try:
            argv += [p.format(**args) for p in group]
        except KeyError:
            if not isinstance(part, list):
                raise
    exe = shutil.which(argv[0], path=f"{BIN}{os.pathsep}{os.environ.get('PATH', '')}")
    if not exe:
        return {"ok": False, "output": f"'{argv[0]}' isn't installed on the PC"}
    log(f"RUN {action} " + str({k: (v if len(v) <= 120 else v[:117] + "...") for k, v in args.items()}))
    try:
        p = subprocess.run([exe] + argv[1:], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=spec.get("timeout", 60), stdin=subprocess.DEVNULL,
                           env=dict(os.environ, NO_COLOR="1", PATH=f"{BIN}{os.pathsep}{os.environ.get('PATH', '')}"))
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "timed out"}
    out = (p.stdout + p.stderr).strip()[:12000]
    return {"ok": p.returncode == 0, "output": out or "(done, no output)"}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            line = self.rfile.readline(1_000_000)   # room for a whole file being written (files_write)
            req = json.loads(line)
        except ValueError:
            resp = {"ok": False, "output": "bad request"}
        else:
            resp = handle_request(req)
        self.wfile.write((json.dumps(resp) + "\n").encode())


def main():
    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    SOCKET.parent.mkdir(parents=True, exist_ok=True)
    try:
        SOCKET.unlink()
    except FileNotFoundError:
        pass
    old = os.umask(0o177)  # socket is rw for you only
    server = Server(str(SOCKET), Handler)
    os.umask(old)
    log(f"listening on {SOCKET} ({len(ACTIONS)} actions)")
    try:
        server.serve_forever()
    finally:
        SOCKET.unlink(missing_ok=True)


if __name__ == "__main__":
    if not hasattr(socket, "AF_UNIX"):
        sys.exit("jarvis-bridge needs Linux")
    main()
