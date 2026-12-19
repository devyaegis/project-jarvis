#!/usr/bin/env python3
"""ai - a local personal assistant running on Ollama, with plug-in tools.

  ai                      chat (type /help inside for commands)
  ai did I go to the gym this week?
  ai --check              check that Ollama, the model and every tool are working
  ai --tools              list the tools the assistant can use
  ai /projection 1 year   money forecast table from Surplus, no AI in between
  ai @elmer               talk to another persona (same model, its own rules, tools and memory)
  ai --personas           list the personas

Tools are JSON files in ~/.config/assistant/tools/. Each one maps a tool the model
can call onto a fixed command line, so the model can only run what you've allowed.
How Jarvis behaves is in ~/.config/assistant/instructions.md (edit it freely).
Personas live in ~/.config/assistant/personas/<name>/ (persona.json + instructions.md); each one
keeps its own memory in ~/.local/share/assistant/personas/<name>/memory.md.

Built to spend as few tokens as possible on a small local model:
  - tool output is compressed before the model reads it (colours, repeats, long middles cut)
  - only everyday tools are loaded; others load when the conversation needs them
  - "tool_select": "top" in config.json offers only the ~8 tools that fit each request (ranked with
    nomic-embed-text), and "rules_by_topic": true loads money/files/research rules only with those tools
  - the opening prompt stays identical between messages, so Ollama reuses its cache
  - when the conversation fills half the context, older messages are summarised (/compact)
"""
import ast
import json
import operator
import os
import re
import shutil
import subprocess
import threading
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    import readline  # noqa: F401  (arrow keys + history in the chat prompt)
except ImportError:
    pass

HOME = Path.home()
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "assistant"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "assistant"
CONFIG_FILE = CONFIG_DIR / "config.json"
TOOLS_DIR = CONFIG_DIR / "tools"
INSTRUCTIONS_FILE = CONFIG_DIR / "instructions.md"
MEMORY_FILE = DATA_DIR / "memory.md"
PERSONAS_DIR = CONFIG_DIR / "personas"

DEFAULTS = {
    "model": "qwen3.5:9b",
    "ollama_url": "http://127.0.0.1:11434",
    "think": False,          # True = slower but more careful reasoning
    "num_ctx": 12288,        # context window; 12k: qwen3.5:9b runs ~half on the GPU, half in RAM (ai-bench 2026-12-09)
    "keep_alive": "30m",     # how long the model stays loaded after you stop talking
    "max_tool_rounds": 6,
    "tool_timeout": 30,
    "max_tool_output": 3000, # characters of a tool's output the model gets to read (~850 tokens)
    "compact_at": 0.5,       # summarise older messages once the context is this full
    "keep_recent_turns": 2,  # how many recent exchanges stay word-for-word when summarising
    "name": "Jarvis",
    # Harness (compare with ai-bench before switching):
    "tool_select": "all",    # "all" = every tool of the loaded groups; "top" = only the tools that fit the request
    "tool_top_k": 8,         # with "top": tools added per message
    "embed_model": "nomic-embed-text",   # with "top": ranks tools by meaning (falls back to word matching)
    "rules_by_topic": False, # True = rules sections marked <!-- groups: … --> only load with those tools
    "reply_room": 2500,      # tokens kept free for the reply; with "all", tools beyond the rest are ranked and trimmed
}

# Used when ~/.config/assistant/instructions.md doesn't exist (install.sh puts a copy there).
DEFAULT_INSTRUCTIONS = """Answer in one to three short sentences. Lead with the answer. Never guess the user's data: use a tool."""

COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ
EMIT = None   # ai --jsonl (the desktop app): every event goes out as one JSON line instead of printed text


def emit(kind, **data):
    """Send one event to the app; True when the app is listening (then nothing is printed)."""
    if EMIT is None:
        return False
    EMIT(dict(t=kind, **data))
    return True


def note(text):
    """A grey status line in the terminal, or a note event in the app."""
    if not emit("note", text=text):
        print(dim(text))
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def dim(s):
    return f"\x1b[2m{s}\x1b[0m" if COLOR else s


def accent(s):
    return f"\x1b[1;32m{s}\x1b[0m" if COLOR else s


def prompt(s):
    """Colour for input() prompts, marked so readline doesn't count the codes as width
    (otherwise long lines wrap wrongly and overwrite what you typed)."""
    return f"\001\x1b[1;32m\002{s}\001\x1b[0m\002" if COLOR else s


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    if os.environ.get("JARVIS_OLLAMA_URL"):  # set by compose.yaml inside the container
        cfg["ollama_url"] = os.environ["JARVIS_OLLAMA_URL"]
    cfg.setdefault("role", "a personal assistant")
    cfg["instructions_file"] = str(INSTRUCTIONS_FILE)
    cfg["memory_file"] = str(MEMORY_FILE)
    cfg["groups"] = None          # None = every tool group
    return cfg


def personas():
    return sorted(p.parent.name for p in PERSONAS_DIR.glob("*/persona.json")) if PERSONAS_DIR.is_dir() else []


def use_persona(cfg, key):
    """Switch cfg to a persona: its name, role, rules, memory and tool groups. Same model, so no reload."""
    key = key.lower()
    path = PERSONAS_DIR / key / "persona.json"
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", key) or not path.exists():
        raise SystemExit(f"No persona '{key}'. Personas: {', '.join(personas()) or 'none'} (see {PERSONAS_DIR})")
    with open(path, encoding="utf-8") as f:
        p = json.load(f)
    if isinstance(p.get("max_tool_rounds"), int):    # a persona that researches needs more steps per reply
        cfg["max_tool_rounds"] = max(1, min(p["max_tool_rounds"], 20))
    cfg.update(name=p.get("name", key.title()), role=p.get("role", cfg["role"]), groups=p.get("groups"),
               instructions_file=str(path.parent / "instructions.md"),
               memory_file=str(DATA_DIR / "personas" / key / "memory.md"))
    return cfg


# ---------- tool output compression ----------

def compress(text, limit):
    """Make a tool's output cheap to read without losing what matters.

    Strips colour codes and trailing spaces, collapses blank runs and repeated lines,
    minifies JSON, and if it's still too long keeps the start and the end (where
    summaries and errors usually are) and cuts the middle.
    """
    text = ANSI.sub("", text).replace("\r", "").strip()
    if text[:1] in "[{":
        try:
            text = json.dumps(json.loads(text), separators=(",", ":"), ensure_ascii=False)
        except ValueError:
            pass
    out, prev, repeats = [], None, 0
    for line in text.splitlines():
        line = line.rstrip()
        if line == prev and line:
            repeats += 1
            continue
        if repeats:   # close a run of identical lines: "line  (x40)"
            out[-1] += f"  (x{repeats + 1})"
            repeats = 0
        prev = line
        if not line:
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line)
    if repeats:
        out[-1] += f"  (x{repeats + 1})"
    text = "\n".join(out).strip()
    if len(text) > limit:
        head, tail = text[:int(limit * 0.65)], text[-int(limit * 0.25):]
        cut = text[len(head):len(text) - len(tail)]
        text = f"{head.rstrip()}\n[... {cut.count(chr(10)) + 1} lines cut to save space ...]\n{tail.lstrip()}"
    return text


# ---------- tools ----------

def said_numbers(texts):
    """Every amount in what the user typed: 30000, 30,000, 30k, 1.5m."""
    out = set()
    for t in texts:
        for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*([km])?\b", t.lower()):
            try:
                v = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            out.add(v * {"k": 1e3, "m": 1e6}.get(m.group(2) or "", 1))
    return out


def unsaid_numbers(tool, args, texts):
    """Arguments of a tool marked "user_said" whose number the user never typed."""
    if not tool.user_said:
        return []
    have = said_numbers(texts)
    bad = []
    for k in tool.user_said:
        if k not in args:
            continue
        try:
            v = float(str(args[k]).replace(",", ""))
        except ValueError:
            continue
        if not any(abs(v - h) < 0.5 for h in have):
            bad.append(f"{k}={args[k]}")
    return bad


class CommandTool:
    """A tool defined in a JSON manifest: a fixed command with {placeholders}.

    Items in "command" are strings, or lists of strings that are dropped as a group
    when one of their placeholders has no value (for optional flags).
    """

    def __init__(self, spec, source, group):
        self.name = spec["name"]
        self.description = spec["description"]
        self.label = spec.get("label", "")     # what people read in the app (the model only sees name/description)
        self.help = spec.get("help", "")
        self.command = spec["command"]
        self.params = spec.get("parameters", {})
        self.required = spec.get("required", [])
        self.confirm = spec.get("confirm", False)
        self.timeout = spec.get("timeout")
        self.max_output = spec.get("max_output")
        self.max_per_reply = spec.get("max_per_reply")
        self.user_said = spec.get("user_said", [])   # arguments whose numbers the user must have typed
        self.show = bool(spec.get("show"))   # print the output to the user as is (tables), the model only comments
        self.last_full = ""
        self.source = source
        self.group = group

    def schema(self):
        props = {k: {kk: vv for kk, vv in v.items() if kk not in ("default", "label", "help")} for k, v in self.params.items()}
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": props, "required": self.required}}}

    def argv(self, args):
        vals = {k: v["default"] for k, v in self.params.items() if "default" in v}
        for k, v in args.items():
            if k in self.params and v not in (None, ""):
                vals[k] = v
        # an argument the tool doesn't take was silently dropped before (a plan name given to the
        # forecast gave the Surplus forecast instead): say so, so the model picks the right tool
        unknown = [k for k, v in args.items() if k not in self.params and v not in (None, "")]
        if unknown:
            raise ValueError(f"{self.name} has no argument {', '.join(unknown)} (it takes: {', '.join(self.params) or 'nothing'}). "
                             "Not run. If this is about a saved plan, use the finance_plan_* tools.")
        missing = [r for r in self.required if r not in vals]
        if missing:
            raise ValueError(f"missing argument(s): {', '.join(missing)}")
        # a value that is a whole argument on its own could be read as an option; "key={value}" can't be
        bare = {p[1:-1] for part in self.command for p in (part if isinstance(part, list) else [part])
                if p.startswith("{") and p.endswith("}")}
        for k, v in vals.items():
            spec = self.params.get(k, {})
            if str(v).startswith("-") and spec.get("type") == "string" and k in bare:
                raise ValueError(f"argument '{k}' can't start with '-'")
            if "enum" in spec and v not in spec["enum"]:
                raise ValueError(f"argument '{k}' must be one of: {', '.join(map(str, spec['enum']))}")
        out = []
        for part in self.command:
            group = part if isinstance(part, list) else [part]
            try:
                out += [s.format_map(vals) for s in group]
            except KeyError:
                if isinstance(part, list):
                    continue
                raise
        return out

    def run(self, args, cfg):
        try:
            argv = self.argv(args)
        except (ValueError, KeyError) as e:
            return f"error: {e}"
        exe = shutil.which(argv[0], path=os.environ.get("PATH", "") + os.pathsep + str(HOME / ".local" / "bin"))
        if not exe:
            return f"error: the command '{argv[0]}' isn't installed"
        if self.confirm:
            if not sys.stdin.isatty():
                return "error: this action needs the user's confirmation, which isn't possible here"
            ans = input(f"  {prompt('?')} Allow: {' '.join(argv)}  [y/N] ")
            if ans.strip().lower() not in ("y", "yes"):
                return "The user declined this action. Don't retry it."
        try:
            p = subprocess.run([exe] + argv[1:], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=self.timeout or cfg["tool_timeout"], env=dict(os.environ, NO_COLOR="1"))
        except subprocess.TimeoutExpired:
            return "error: the command timed out"
        self.last_full = "" if p.returncode else "\n".join(ANSI.sub("", p.stdout).splitlines()).strip()
        out = compress((p.stdout + p.stderr).strip(), self.max_output or cfg["max_tool_output"])
        if p.returncode:   # failures keep their message so the model can explain them
            out = f"failed (exit code {p.returncode}): {out}"
        return out or "done"


SHOWN_NOTE = ("\n[The user already sees this whole output (tables, lists and the image path) on screen. Don't repeat "
              "tables or lists. Reply in 1-3 short sentences: the numbers that answer their question, exactly as "
              "printed, and anything that needs their attention.]")


def show_output(text, name=""):
    """A tool's tables, printed for the user exactly as the tool made them."""
    # the note meant for the model ("Final figures: show these tables as they are …") isn't for the user
    lines = [l.split(" Final figures:")[0] for l in text.splitlines()]
    if emit("show", name=name, text="\n".join(lines)):
        return
    print()
    for l in lines:
        print(("  " + l) if l else "")
    print()


class RememberTool:
    name = "remember"
    description = ("Save a lasting fact about the user (a goal, preference or person) to long-term memory. "
                   "Not for tasks or events: those go in the planner.")
    confirm = False
    source = "built-in"
    group = "core"

    def schema(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "required": ["fact"], "properties": {
                "fact": {"type": "string", "description": "One short sentence"}}}}}

    def run(self, args, cfg):
        fact = str(args.get("fact", "")).strip().replace("\n", " ")
        if not fact:
            return "error: empty fact"
        path = Path(cfg["memory_file"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"- {fact} ({datetime.now():%Y-%m-%d})\n")
        return "Saved."


class CalcTool:
    """Exact arithmetic, so the model never adds up numbers in its head."""
    name = "calc"
    description = ("Calculate exactly. Use for ANY arithmetic on numbers (sums, differences, times, "
                   "per month, percentages); never do maths yourself. Several lines give several results.")
    confirm = False
    source = "built-in"
    group = "core"
    OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
           ast.USub: operator.neg, ast.UAdd: operator.pos}

    def schema(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "required": ["expression"], "properties": {
                "expression": {"type": "string",
                               "description": "e.g. '26543 + 29698 + 18400' or '(57841 - 21500) * 14'. "
                                              "Name = expression lines are allowed: 'income = 76641', 'income * 12'."}}}}}

    def _eval(self, node, names):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.Name) and node.id in names:
            return names[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in self.OPS:
            left, right = self._eval(node.left, names), self._eval(node.right, names)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too big")
            return self.OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in self.OPS:
            return self.OPS[type(node.op)](self._eval(node.operand, names))
        raise ValueError("only numbers, names you set, + - * / // % ** and brackets")

    def run(self, args, cfg):
        text = str(args.get("expression", ""))
        text = re.sub(r"(?<=\d),(?=\d{3})", "", text).replace("₱", "").replace("×", "*").replace("÷", "/")
        names, out = {}, []
        for line in [x.strip() for x in re.split(r"[;\n]", text) if x.strip()][:20]:
            m = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", line)
            expr = m.group(2) if m else line
            try:
                val = self._eval(ast.parse(expr, mode="eval").body, names)
            except (SyntaxError, ValueError, ZeroDivisionError, OverflowError) as e:
                out.append(f"{line} -> error: {e}")
                continue
            val = round(val, 2)
            val = int(val) if float(val).is_integer() else val
            if m:
                names[m.group(1)] = val
            out.append(f"{line} = {val:,}")
        return "\n".join(out) or "error: empty expression"


class Toolbox:
    """All tools, grouped. Everyday groups are always loaded; the rest load on demand."""

    def __init__(self, groups=None):
        """groups: the tool groups (file names without .json) a persona may use; None = all."""
        self.tools = {"remember": RememberTool(), "calc": CalcTool()}
        self.groups = {"core": {"always": True, "keywords": [], "about": "memory"}}
        if TOOLS_DIR.is_dir():
            for path in sorted(TOOLS_DIR.glob("*.json")):
                try:
                    with open(path, encoding="utf-8") as f:
                        manifest = json.load(f)
                    group = manifest.get("group") or path.stem
                    if groups is not None and group not in groups:
                        continue
                    self.groups[group] = {"always": bool(manifest.get("always")),
                                          "keywords": [k.lower() for k in manifest.get("keywords", [])],
                                          "about": manifest.get("about", group)}
                    for spec in manifest.get("tools", []):
                        self.tools[spec["name"]] = CommandTool(spec, path.name, group)
                except (OSError, ValueError, KeyError) as e:
                    print(dim(f"(skipping broken tool file {path.name}: {e})"), file=sys.stderr)
        self.optional = sorted(g for g, info in self.groups.items() if not info["always"])

    def wanted_by(self, text):
        """Optional groups whose keywords appear in the user's message."""
        text = text.lower()
        return {g for g in self.optional
                if any(re.search(r"(?<![a-z])" + re.escape(k), text) for k in self.groups[g]["keywords"])}

    def loaded(self, active):
        return {n: t for n, t in self.tools.items() if self.groups[t.group]["always"] or t.group in active}

    def more_tools_schema(self, active):
        rest = [g for g in self.optional if g not in active]
        if not rest:
            return None
        return {"type": "function", "function": {
            "name": "more_tools",
            "description": "Load extra tools when the user asks about something your current tools can't do. Areas: "
                           + "; ".join(f"{g} ({self.groups[g]['about']})" for g in rest),
            "parameters": {"type": "object", "required": ["area"], "properties": {
                "area": {"type": "string", "enum": rest}}}}}


# ---------- model ----------

TOPIC = re.compile(r"\s*<!--\s*groups:\s*([^>]*?)\s*-->")


def rule_sections(text):
    """[(groups or None, text)], split at '## ' headings. A heading may end with <!-- groups: finance, money_plans -->:
    that section is about those tools only."""
    out = []
    for line in text.splitlines():
        if line.startswith("## ") or not out:
            m = TOPIC.search(line) if line.startswith("## ") else None
            out.append([{g.strip() for g in m.group(1).split(",") if g.strip()} if m else None, []])
        out[-1][1].append(TOPIC.sub("", line))
    return [(g, "\n".join(lines).strip()) for g, lines in out]


def system_prompt(cfg, topics=None):
    """Kept identical for the whole day, so Ollama can reuse its cache between messages.
    topics: with rules_by_topic, the tool groups in use, in the order they came up; a topic's rules are
    added after the general ones in that order, so what the model already read stays the same."""
    rules, mem = Path(cfg["instructions_file"]), Path(cfg["memory_file"])
    text = rules.read_text(encoding="utf-8").strip() if rules.exists() else DEFAULT_INSTRUCTIONS
    secs = rule_sections(text)
    if topics is None or not cfg.get("rules_by_topic"):
        instructions = "\n\n".join(t for _, t in secs)
    else:
        parts = [t for g, t in secs if g is None]
        for topic in topics:
            parts += [t for g, t in secs if g and topic in g and t not in parts]
        instructions = "\n\n".join(parts)
    memory = mem.read_text(encoding="utf-8").strip() if mem.exists() else ""
    return (f"You are {cfg['name']}, {cfg['role']} running privately on the user's own PC.\n"
            f"Today is {datetime.now():%A, %B %d, %Y}. Each message from the user starts with the current time.\n\n"
            f"{instructions}\n\n"
            f"What you remember about the user:\n{memory or '(nothing yet)'}")


class OllamaError(Exception):
    pass


def chat(cfg, messages, tool_schemas, stream_out=True, _think=True):
    """One model reply. Returns (text, tool calls, tokens used by the prompt + reply)."""
    body = {
        "model": cfg["model"], "messages": messages, "stream": True, "tools": tool_schemas,
        "options": {"num_ctx": cfg["num_ctx"]}, "keep_alive": cfg["keep_alive"],
    }
    if _think and cfg.get("think") is not None:
        body["think"] = cfg["think"]
    req = urllib.request.Request(cfg["ollama_url"].rstrip("/") + "/api/chat",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    content, calls, used = "", [], 0
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            for line in r:
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise OllamaError(chunk["error"])
                msg = chunk.get("message", {})
                piece = msg.get("content") or ""
                if piece and stream_out and not emit("text", text=piece):
                    print(piece, end="", flush=True)
                content += piece
                calls += msg.get("tool_calls") or []
                if chunk.get("done"):
                    used = (chunk.get("prompt_eval_count") or 0) + (chunk.get("eval_count") or 0)
                    break
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        if "think" in detail and _think:  # model has no thinking switch: retry without it
            return chat(cfg, messages, tool_schemas, stream_out, _think=False)
        if e.code == 404:
            raise OllamaError(f"the model '{cfg['model']}' isn't downloaded. Run: ollama pull {cfg['model']}")
        raise OllamaError(detail or str(e))
    except urllib.error.URLError:
        raise OllamaError("can't reach the model. Is Jarvis running? (docker compose up -d)")
    return content, calls, used


WORD = re.compile(r"[a-z0-9]+")


def words(text):
    text = text.lower().replace("_", " ").replace("to-do", "todo").replace("to do list", "todo list")
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in WORD.findall(text) if len(w) > 2}


class Selector:
    """Ranks tools for a request: by meaning (an embedding model, cached per tool) plus matching words and
    the group's keywords. Without the embedding model it still works on words alone."""

    def __init__(self, cfg, box):
        self.cfg, self.box = cfg, box
        self.vecs, self.embed_ok = None, None

    @staticmethod
    def tool_text(t):
        f = t.schema()["function"]
        props = f.get("parameters", {}).get("properties", {})
        return f"{f['name'].replace('_', ' ')}: {f.get('description', '')} " + " ".join(
            f"{k} ({v.get('description', '')})" for k, v in props.items())[:600]

    def _embed(self, texts):
        body = json.dumps({"model": self.cfg["embed_model"], "input": texts}).encode()
        req = urllib.request.Request(self.cfg["ollama_url"].rstrip("/") + "/api/embed", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)["embeddings"]

    def _tool_vecs(self):
        if self.vecs is not None or self.embed_ok is False:
            return self.vecs
        import hashlib
        cache_file = DATA_DIR / "tool-vectors.json"
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        mine = cache.setdefault(self.cfg["embed_model"], {})
        keys = {n: hashlib.sha1(self.tool_text(t).encode()).hexdigest()[:16] for n, t in self.box.tools.items()}
        todo = [n for n, k in keys.items() if k not in mine]
        try:
            if todo:
                for n, v in zip(todo, self._embed([self.tool_text(self.box.tools[n]) for n in todo])):
                    mine[keys[n]] = v
                cache[self.cfg["embed_model"]] = {k: v for k, v in mine.items() if k in keys.values()}
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(cache), encoding="utf-8")
            self.vecs, self.embed_ok = {n: mine[k] for n, k in keys.items()}, True
        except (OSError, ValueError, KeyError):
            self.embed_ok = False   # no embedding model: words only
        return self.vecs

    def rank(self, text, names=None):
        names = list(names if names is not None else self.box.tools)
        q = words(text)
        low = text.lower()
        score = {}
        for n in names:
            t = self.box.tools[n]
            tw = words(self.tool_text(t))
            lex = len(q & tw) / (len(q) ** 0.5 * len(tw) ** 0.25 + 1e-9) if q else 0
            kw = any(re.search(r"(?<![a-z])" + re.escape(k), low) for k in self.box.groups[t.group]["keywords"])
            own = len(q & words(n)) * 0.15
            score[n] = 0.35 * lex + (0.12 if kw else 0) + own
        vecs = self._tool_vecs()
        if vecs:
            try:
                qv = self._embed([text])[0]
                qn = sum(x * x for x in qv) ** 0.5 or 1
                for n in names:
                    v = vecs.get(n)
                    if v:
                        score[n] += sum(a * b for a, b in zip(qv, v)) / (qn * (sum(x * x for x in v) ** 0.5 or 1))
            except (OSError, ValueError, KeyError):
                pass
        return sorted(names, key=lambda n: -score[n])


class Session:
    def __init__(self, cfg, box):
        self.cfg, self.box = cfg, box
        self.base = system_prompt(cfg)
        self.summary = ""
        self.messages = [{"role": "system", "content": self.base}]
        self.active = set()     # optional tool groups loaded in this conversation
        self.used = 0           # tokens in the context after the last reply
        self.top = cfg.get("tool_select") == "top"
        self.selector = Selector(cfg, box) if self.top else None
        self.selected = [n for n in ("remember", "calc") if n in box.tools] if self.top else []
        self.topics = []        # tool groups in use, in the order they came up (rules_by_topic)
        self.called = set()     # tools run in this conversation: kept when the tool list has to be trimmed
        self.tight = 1.0        # shrinks the tool budget after a "too long" error
        if cfg.get("rules_by_topic"):
            self._retopic()

    def reset(self):
        self.__init__(self.cfg, self.box)

    def available(self):
        if self.top:
            return {n: self.box.tools[n] for n in self.selected}
        return self.box.loaded(self.active)

    def schemas(self):
        tools = self.fit([t.schema() for t in self.available().values()])
        if self.top:
            areas = [g for g in self.box.groups if g != "core"]
            more = {"type": "function", "function": {
                "name": "more_tools",
                "description": "Load more tools when none of yours fits the request. Areas: "
                               + "; ".join(f"{g} ({self.box.groups[g]['about']})" for g in areas),
                "parameters": {"type": "object", "required": ["area"], "properties": {
                    "area": {"type": "string", "enum": areas}}}}}
        else:
            more = self.box.more_tools_schema(self.active)
        return tools + ([more] if more else [])

    @staticmethod
    def tokens(x):
        """Rough token count of messages or tool schemas (~3.5 characters a token, from Ollama's counts)."""
        return int(len(json.dumps(x, ensure_ascii=False)) / 3.5)

    def fit(self, tools):
        """With "all", a request that loads several big groups (money + plans) can be longer than the whole
        context before the model says a word. Then keep the always-loaded tools and the ones used in this
        conversation, and fill the rest of the room with the tools that best fit the request."""
        if self.top:
            return tools
        room = int((self.cfg["num_ctx"] - self.tokens(self.messages) - self.cfg.get("reply_room", 2500)) * self.tight)
        if self.tokens(tools) <= room:
            return tools
        by_name = {s["function"]["name"]: s for s in tools}
        keep = [n for n in by_name if self.box.groups[self.box.tools[n].group]["always"] or n in self.called]
        if self.selector is None:
            self.selector = Selector(self.cfg, self.box)
        ranked = self.selector.rank(" ".join(self.recent_user[-2:]), [n for n in by_name if n not in keep])
        out, used = [by_name[n] for n in keep], self.tokens([by_name[n] for n in keep])
        for n in ranked:
            size = self.tokens(by_name[n])
            if used + size > room:
                continue
            out.append(by_name[n])
            used += size
        return out

    def _retopic(self):
        groups = [self.box.tools[n].group for n in self.selected] if self.top else \
            [g for g, i in self.box.groups.items() if i["always"]] + sorted(self.active)
        for g in groups:
            if g not in self.topics:
                self.topics.append(g)
        base = system_prompt(self.cfg, self.topics)
        if base != self.base:
            self.base = base
            self.messages[0] = {"role": "system", "content": base + (
                f"\n\nEarlier in this conversation (summary):\n{self.summary}" if self.summary else "")}

    def _add(self, names):
        for n in names:
            if n not in self.selected:
                self.selected.append(n)
        cap = max(12, 3 * self.cfg["tool_top_k"])
        while len(self.selected) > cap:      # drop the oldest (never memory and calc)
            self.selected.pop(next(i for i, n in enumerate(self.selected) if n not in ("remember", "calc")))

    def load_area(self, area):
        """more_tools: returns the reply for the model."""
        if self.top:
            if area not in self.box.groups or area == "core":
                return f"error: no area '{area}'"
            names = [n for n, t in self.box.tools.items() if t.group == area]
            pick = self.selector.rank(" ".join(self.recent_user[-2:]), names)[:self.cfg["tool_top_k"]]
            self._add(pick)
        elif area in self.box.optional:
            self.active.add(area)
            pick = [n for n, t in self.box.tools.items() if t.group == area]
        else:
            return f"error: no area '{area}'. Areas: {', '.join(self.box.optional)}"
        if self.cfg.get("rules_by_topic"):
            self._retopic()
        return f"Loaded: {', '.join(pick)}. Use them now."

    def prepare(self, text):
        """Everything a turn does before asking the model: pick tools and rules, add the message."""
        self.recent_user = (getattr(self, "recent_user", []) + [text])[-3:]
        self.active |= self.box.wanted_by(text)
        if self.top:
            # a short follow-up ("yes, add it") is ranked together with the message before it
            query = " ".join(self.recent_user[-2:]) if len(text.split()) < 6 else text
            self._add(self.selector.rank(query)[:self.cfg["tool_top_k"]])
        if self.cfg.get("rules_by_topic"):
            self._retopic()
        self.messages.append({"role": "user", "content": f"[{datetime.now():%H:%M}] {text}"})

    # -- one exchange --
    def turn(self, text):
        self.prepare(text)
        seen = {}   # identical calls within this reply run once
        count = {}  # calls per tool in this reply (tools can set max_per_reply)
        nudged = False
        for _ in range(self.cfg["max_tool_rounds"]):
            if COLOR and EMIT is None:
                print(accent("● "), end="", flush=True)
            emit("thinking")
            self.shrink_old_tool_results()
            try:
                content, calls, self.used = chat(self.cfg, self.messages, self.schemas())
            except OllamaError as e:
                if "context length" not in str(e):
                    raise
                # too full: keep only the gist of every earlier tool result, summarise old turns, try once more
                note("(the conversation got too long; condensing and trying again)")
                self.shrink_old_tool_results(keep_latest=False)
                self.compact(auto=True)
                self.tight = 0.6        # and offer fewer tools
                try:
                    content, calls, self.used = chat(self.cfg, self.messages, self.schemas())
                finally:
                    self.tight = 1.0
            if not calls and not content.strip() and not nudged:
                # small models sometimes stop silently (after a tool result, or on a long message): ask once more
                nudged = True
                self.messages.append({"role": "user", "content":
                    "(You replied with nothing. Either call the tool that does what I asked, or answer me now in a "
                    "few sentences. If no tool can do it, say so.)"})
                content, calls, self.used = chat(self.cfg, self.messages, self.schemas())
                self.messages.pop()
                if not calls and not content.strip():
                    content = ("(No answer came back from the model. Try asking again in fewer words, "
                               "or type /reset to start a fresh conversation.)")
                    if not emit("text", text=content):
                        print(dim(content), end="")
            msg = {"role": "assistant", "content": content}
            if calls:
                msg["tool_calls"] = calls
            self.messages.append(msg)
            if not calls:
                if EMIT is None:
                    print()
                break
            if content and EMIT is None:
                print()
            for call in calls:
                fn = call.get("function", {})
                name, args = fn.get("name", "?"), fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                key = name + json.dumps(args, sort_keys=True)
                if not emit("call", name=name, args=args):
                    print(dim(f"  ↳ {name} {json.dumps(args, ensure_ascii=False)}"))
                if name == "more_tools":
                    result = self.load_area(args.get("area"))
                elif key in seen:
                    result = "You already ran this in this reply; use that result."
                else:
                    tool = self.available().get(name)
                    if tool is None and self.top and name in self.box.tools:
                        self._add([name])          # a real tool that wasn't offered this time: allow it
                        tool = self.box.tools[name]
                    cap = getattr(tool, "max_per_reply", None)
                    count[name] = count.get(name, 0) + 1
                    if tool and cap and count[name] > cap:
                        # small models re-run near-identical searches forever: stop them and make them answer
                        result = (f"Stop: {name} already ran {cap} times in this reply. Don't call it again now. "
                                  "Answer with what you found, say plainly what you couldn't find, and suggest the "
                                  "next step to the user.")
                    elif tool and (bad := unsaid_numbers(tool, args, self.recent_user)):
                        # small models invent figures; real data only changes with numbers the user gave
                        result = (f"Not run: the user never gave {', '.join(bad)}. Don't guess figures. "
                                  "Ask the user for the exact amount, or use the tool they asked for.")
                    else:
                        if tool:
                            self.called.add(name)
                        result = tool.run(args, self.cfg) if tool else (
                            f"error: no tool '{name}' loaded" + (" (try more_tools)" if self.box.optional else ""))
                        if tool is not None and getattr(tool, "show", False) and tool.last_full:
                            show_output(tool.last_full, name)
                            result += SHOWN_NOTE
                        else:
                            emit("result", name=name, text=result[:4000])
                    seen[key] = True
                self.messages.append({"role": "tool", "tool_name": name, "content": result})
        else:
            note("(stopped after too many tool calls in a row)")
        if self.used > self.cfg["compact_at"] * self.cfg["num_ctx"]:
            self.compact(auto=True)

    # -- keep the context small --
    def shrink_old_tool_results(self, keep_latest=True, head=600):
        """Big tool outputs (tables) the model already answered from are cut to their start, so a few
        forecasts in a row can't fill the context. The latest batch of results stays whole."""
        last_call = max((i for i, m in enumerate(self.messages) if m["role"] == "assistant" and m.get("tool_calls")),
                        default=-1)
        for i, m in enumerate(self.messages):
            if m["role"] != "tool" or (keep_latest and i > last_call) or len(m["content"]) <= head + 200:
                continue
            m["content"] = (m["content"][:head].rstrip() +
                            "\n[… shortened to save room; run the tool again if you need the rest]")

    def compact(self, auto=False):
        """Summarise everything except the last few exchanges into the system prompt."""
        users = [i for i, m in enumerate(self.messages) if m["role"] == "user"]
        keep = self.cfg["keep_recent_turns"]
        if len(users) <= keep:
            if not auto:
                note("Nothing to compact yet.")
            return
        cut = users[-keep]
        old = self.messages[1:cut]
        lines = []
        for m in old:
            if m["role"] == "tool":
                lines.append(f"tool {m.get('tool_name', '')}: {m['content'][:400]}")
            elif m.get("content"):
                lines.append(f"{m['role']}: {m['content']}")
            for c in m.get("tool_calls") or []:
                lines.append(f"assistant called {c.get('function', {}).get('name')}"
                             f" {json.dumps(c.get('function', {}).get('arguments'), ensure_ascii=False)}")
        prompt = [{"role": "system", "content":
                   "Summarise this conversation for the assistant's own memory in at most 120 words. "
                   "Keep facts, numbers, decisions, item #ids and anything still unfinished. No filler."},
                  {"role": "user", "content": (self.summary + "\n" if self.summary else "") + "\n".join(lines)}]
        try:
            summary, _, _ = chat(self.cfg, prompt, [], stream_out=False)
        except OllamaError:
            self.messages = self.messages[:1] + self.messages[cut:]   # fall back to just dropping them
            return
        self.summary = summary.strip()
        self.messages = [{"role": "system", "content":
                          f"{self.base}\n\nEarlier in this conversation (summary):\n{self.summary}"}] + self.messages[cut:]
        note(f"(condensed {len(old)} earlier messages to keep things fast)")


# ---------- commands ----------

def check(cfg, box):
    ok = True
    print(f"Config:  {CONFIG_FILE}{'' if CONFIG_FILE.exists() else ' (not created, using defaults)'}")
    rules = Path(cfg["instructions_file"])
    print(f"Rules:   {rules}{'' if rules.exists() else ' (missing, using a short default)'}")
    try:
        with urllib.request.urlopen(cfg["ollama_url"].rstrip("/") + "/api/tags", timeout=5) as r:
            models = [m["name"] for m in json.load(r).get("models", [])]
        print(f"Model:   reachable at {cfg['ollama_url']}")
        want = cfg["model"] if ":" in cfg["model"] else cfg["model"] + ":latest"
        if want in models:
            print(f"Model:   {cfg['model']} is downloaded")
        else:
            ok = False
            print(f"Model:   {cfg['model']} is NOT downloaded. Run: docker exec jarvis-ollama ollama pull {cfg['model']}")
    except OSError:
        ok = False
        print("Model:   NOT reachable. Start Jarvis: docker compose up -d")
    for t in box.tools.values():
        if isinstance(t, CommandTool):
            found = shutil.which(t.command[0], path=os.environ.get("PATH", "") + os.pathsep + str(HOME / ".local" / "bin"))
            ok &= bool(found)
            print(f"Tool:    {t.name:<20} {'ok' if found else 'MISSING command: ' + t.command[0]}")
    if any(isinstance(t, CommandTool) and t.command[0] == "bridge" for t in box.tools.values()):
        try:
            p = subprocess.run(["bridge", "ping"], capture_output=True, text=True, timeout=10)
            bridge_ok = p.returncode == 0
            print(f"Bridge:  {'connected to the PC' if bridge_ok else (p.stdout + p.stderr).strip()}")
        except (OSError, subprocess.TimeoutExpired):
            bridge_ok = False
            print("Bridge:  NOT reachable")
        ok &= bridge_ok
    always = [n for n, t in box.tools.items() if box.groups[t.group]["always"]]
    print(f"Loading: {len(always)} everyday tools always; on demand: {', '.join(box.optional) or 'none'}")
    if ok:
        print("Testing the model…")
        try:
            content, _, _ = chat(cfg, [{"role": "user", "content": "Reply with just: ready"}], [], stream_out=False)
            print(f"Model:   replied '{content.strip()[:40]}'")
        except OllamaError as e:
            ok = False
            print(f"Model:   error: {e}")
    print(accent("All good.") if ok else "Some things need fixing (see above).")
    return ok


# ---------- /projection: Surplus' forecast printed as is, no model in between ----------

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
PROJECTION_HELP = """/projection 6 months        this month plus the next 5 (also: 6m, 1 year, 1y, 18 months, 2 years)
/projection until dec 2027  up to a month (also: to 2027-06, june)
Add any of: no bonus · both (with and without bonuses) · per person · by year · by month"""


def parse_projection(text, today=None):
    """'1 year per person no bonus' -> args for finance_forecast, or raises ValueError."""
    today = today or datetime.now()
    t = " " + text.lower().replace(",", " ") + " "
    args = {}
    if re.search(r"\bboth\b(?! of us)|\bwith and without\b", t):
        args["bonus"] = "both"
    elif re.search(r"\b(no|without|w/o|excl\w*)[ -]bonus", t):
        args["bonus"] = "no"
    if re.search(r"\b(per person|each|people|everyone|both of us)\b", t):
        args["people"] = "yes"
    m = re.search(r"\b(?:by|per) (month|year)\b|\b(monthly|yearly|annual)\b", t)
    if m:
        args["by"] = "year" if (m.group(1) or m.group(2)).startswith(("year", "annual")) else "month"

    def month_index(y, mo):
        return y * 12 + mo - 1
    now = month_index(today.year, today.month)
    end = None
    if m := re.search(r"\b(\d{4})-(\d{1,2})\b", t):                       # 2027-06
        end = month_index(int(m.group(1)), int(m.group(2)))
    elif m := re.search(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?(?: (\d{4}|'?\d{2}))?\b", t):   # dec 2027, june
        mo, y = MONTHS[m.group(1)], m.group(2)
        if y:
            y = int(y.lstrip("'"))
            y += 2000 if y < 100 else 0
            end = month_index(y, mo)
        else:   # a bare month is the next one with that name (this month counts)
            end = month_index(today.year, mo)
            end += 12 if end < now else 0
    elif m := re.search(r"\b(\d+(?:\.\d+)?|a|an|one|two|three|half a)\s*(m|mo|mos|months?|y|yr|yrs|years?)\b", t):
        words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "half a": 0.5}
        n = float(words.get(m.group(1), m.group(1) if m.group(1)[0].isdigit() else 1))
        months = round(n * 12) if m.group(2).startswith("y") else round(n)
        if months < 1:
            raise ValueError("the period must be at least 1 month")
        end = now + months - 1   # "6 months" = this month and the next 5
    elif re.search(r"\b(end of (the )?year|this year|ytd)\b", t) or not t.strip():
        end = month_index(today.year, 12)
    else:
        raise ValueError("couldn't read the period")
    if end < now:
        raise ValueError("that month is in the past")
    if end - now >= 120:
        raise ValueError("projections go up to 10 years ahead")
    args["to"] = f"{end // 12}-{end % 12 + 1:02d}"
    return args


def projection(text, box, cfg, session=None):
    try:
        args = parse_projection(text)
    except ValueError as e:
        print(f"{e}.\n{PROJECTION_HELP}")
        return
    tool = box.tools.get("finance_forecast")
    if not tool:
        print("The finance tools aren't installed (finance-planner wasn't found when Jarvis was set up).")
        return
    print(dim("Calculating with Surplus…"))
    out = tool.run(args, dict(cfg, max_tool_output=10 ** 6))   # full output, nothing cut
    lines = out.splitlines()
    if lines and lines[0].startswith("Forecast "):   # drop the note meant for the model
        lines[0] = accent(lines[0].split(". Final figures")[0])
    print("\n".join(lines))
    if session:   # so follow-up questions ("why is March low?") can see the numbers
        session.messages.append({"role": "user", "content": f"/projection {text}"})
        session.messages.append({"role": "assistant", "content": compress(out, cfg["max_tool_output"])})


def list_tools(box):
    for g in sorted(box.groups, key=lambda g: (not box.groups[g]["always"], g)):
        names = [t for t in box.tools.values() if t.group == g]
        if not names:
            continue
        print(accent(g) + dim("  (always loaded)" if box.groups[g]["always"] else "  (loads when needed)"))
        for t in names:
            print(f"  {t.name}{'  (asks first)' if t.confirm else ''}\n    {dim(t.description)}")


HELP = """/reset     start a fresh conversation
/paste     paste long text (many lines); finish with /end
/compact   condense the conversation so far (also happens by itself at half full)
/context   how full the conversation is, and which tools are loaded
/tools     list tools
/memory    show what I remember about you
/projection 6 months   money forecast table from Surplus (/projection help for more)
/exit      quit (or Ctrl+D)"""


def pasted_rest():
    """Lines of a paste that are still waiting after the first one (the terminal sends them all at once)."""
    lines = []
    if os.name != "posix" or not sys.stdin.isatty():
        return lines
    import select
    while True:
        try:
            ready, _, _ = select.select([sys.stdin], [], [], 0.08)
        except (OSError, ValueError):
            break
        if not ready:
            break
        try:
            lines.append(input())
        except EOFError:
            break
    return lines


def paste_mode():
    """/paste: any number of lines, ended by a line with just /end (or Ctrl+D)."""
    print(dim("Paste or type; finish with a line that says /end (or Ctrl+D)."))
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == "/end":
            break
        lines.append(line)
    return "\n".join(lines).strip()


def repl(cfg, box):
    s = Session(cfg, box)
    print(dim(f"{cfg['name']} · {cfg['model']} · /help for commands"))
    while True:
        try:
            text = input(prompt("› ") if COLOR else "> ")
            text = "\n".join([text] + pasted_rest()).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if text == "/paste":
            try:
                text = paste_mode()
            except KeyboardInterrupt:
                print()
                continue
        if not text:
            continue
        n_lines = text.count("\n") + 1
        if n_lines > 1 or len(text) > 300:
            # long pastes can't be seen whole at the prompt: say what was received
            print(dim(f"(got {n_lines} line{'s' if n_lines > 1 else ''}, {len(text):,} characters; "
                      f"ends with: …{' '.join(text[-60:].split())})"))
        if text in ("/exit", "/quit"):
            return
        if text == "/help":
            print(HELP)
            continue
        if text == "/reset":
            s.reset()
            print(dim("Started a new conversation."))
            continue
        if text == "/compact":
            s.compact()
            continue
        if text == "/context":
            pct = 100 * s.used / cfg["num_ctx"]
            print(dim(f"{s.used:,} of {cfg['num_ctx']:,} tokens ({pct:.0f}%), condenses at {cfg['compact_at']:.0%}. "
                      f"Tools loaded: {len(box.loaded(s.active))} "
                      f"(extra areas: {', '.join(sorted(s.active)) or 'none'})"))
            continue
        if text == "/tools":
            list_tools(box)
            continue
        if text == "/projection" or text.startswith("/projection "):
            rest = text[len("/projection"):].strip()
            print(PROJECTION_HELP) if rest in ("help", "?") else projection(rest, box, cfg, s)
            continue
        if text == "/memory":
            mem = Path(cfg["memory_file"])
            print(mem.read_text(encoding="utf-8") if mem.exists() else "Nothing yet.")
            continue
        try:
            s.turn(text)
        except OllamaError as e:
            print(f"\nerror: {e}")
            while s.messages and s.messages[-1]["role"] != "user":
                s.messages.pop()
            if len(s.messages) > 1:
                s.messages.pop()   # drop the unanswered question
        except KeyboardInterrupt:
            print(dim("\n(interrupted)"))


def tools_json(box):
    """Every tool and group, for the desktop app's Tools page."""
    groups = {g: {"about": i["about"], "always": i["always"]} for g, i in box.groups.items()}
    tools = []
    for t in box.tools.values():
        f = t.schema()["function"]
        tools.append({"name": t.name, "group": t.group, "description": f.get("description", ""),
                      "label": getattr(t, "label", ""), "help": getattr(t, "help", ""),
                      "params": getattr(t, "params", None) or f.get("parameters", {}).get("properties", {}),
                      "required": f.get("parameters", {}).get("required", []), "show": bool(getattr(t, "show", False))})
    print(json.dumps({"groups": groups, "tools": tools}, ensure_ascii=False))


def run_one(box, cfg, name, args_json):
    """ai --run-tool NAME '{json}': one tool straight from the app's form, through the same checks as the model's
    calls (allowed commands, argument rules, the bridge and its confirmations). Prints the output."""
    tool = box.tools.get(name)
    if tool is None or not isinstance(tool, CommandTool):
        print(json.dumps({"ok": False, "output": f"no tool '{name}'"}))
        return
    try:
        args = json.loads(args_json or "{}")
    except ValueError:
        args = None
    if not isinstance(args, dict):
        print(json.dumps({"ok": False, "output": "arguments must be a JSON object"}))
        return
    out = tool.run({k: str(v) for k, v in args.items() if v not in (None, "")}, cfg)
    ok = not out.startswith(("error:", "failed ("))
    print(json.dumps({"ok": ok, "output": tool.last_full if ok and tool.last_full else out}, ensure_ascii=False))


def jsonl(cfg, box):
    """ai --jsonl: the desktop app's chat. Reads {"op": "say", "text": …} (or reset, compact, context, memory)
    one per line; writes events one per line: text, call, show, result, note, thinking, done, error."""
    global EMIT
    lock = threading.Lock()

    def out(ev):
        with lock:
            sys.stdout.write(json.dumps(ev, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    EMIT = out
    s = Session(cfg, box)
    out({"t": "ready", "name": cfg["name"], "model": cfg["model"], "ctx": cfg["num_ctx"]})
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        op = req.get("op")
        if op == "say" and str(req.get("text", "")).strip():
            try:
                s.turn(str(req["text"]).strip())
            except OllamaError as e:
                out({"t": "error", "text": str(e)})
                while s.messages and s.messages[-1]["role"] != "user":
                    s.messages.pop()
                if len(s.messages) > 1:
                    s.messages.pop()
            except Exception as e:   # noqa: BLE001  the app must always get "done"
                out({"t": "error", "text": f"{type(e).__name__}: {e}"})
        elif op == "reset":
            s.reset()
        elif op == "compact":
            s.compact()
        elif op == "memory":
            mem = Path(cfg["memory_file"])
            out({"t": "memory", "text": mem.read_text(encoding="utf-8") if mem.exists() else ""})
        out({"t": "done", "used": s.used, "ctx": cfg["num_ctx"], "op": op})


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return
    cfg = load_config()
    if args and args[0] == "--personas":
        print("\n".join(personas()) or f"No personas yet (see {PERSONAS_DIR}).")
        return
    if args and args[0].startswith("@") and len(args[0]) > 1:
        use_persona(cfg, args.pop(0)[1:])
    box = Toolbox(cfg["groups"])
    if args and args[0] == "--check":
        sys.exit(0 if check(cfg, box) else 1)
    if args and args[0] == "--tools":
        list_tools(box)
        return
    if args and args[0] in ("--tools-json", "--run-tool", "--jsonl"):   # the app reads UTF-8 JSON, whatever the locale
        for stream in (sys.stdin, sys.stdout):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
    if args and args[0] == "--tools-json":
        tools_json(box)
        return
    if args and args[0] == "--run-tool" and len(args) >= 2:
        run_one(box, cfg, args[1], args[2] if len(args) > 2 else "{}")
        return
    if args and args[0] == "--jsonl":
        jsonl(cfg, box)
        return
    if args and args[0] in ("/projection", "projection"):
        projection(" ".join(args[1:]), box, cfg)
        return
    if args:
        try:
            Session(cfg, box).turn(" ".join(args))
        except OllamaError as e:
            sys.exit(f"error: {e}")
        return
    repl(cfg, box)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
