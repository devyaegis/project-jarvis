#!/usr/bin/env python3
"""Jarvis model benchmark: which local model picks the right tool, with the right details, fastest.

  ai-bench                         test the models on the shortlist that are downloaded
  ai-bench --pull                  also download the missing ones (removed again afterwards)
  ai-bench qwen3.5:9b gpt-oss:20b  test just these
  ai-bench --keep                  keep models it downloaded
  ai-bench --list                  show the shortlist
  ai-bench --cases 5               only the first 5 requests (a quick try)
  ai-bench --harness both          each model with the current harness ("all": every tool of the
                                   loaded groups, all rules) and the lean one ("top": ~8 fitting tools,
                                   rules by topic); "all" or "top" for just one

Each test is a real request ("move the PS5 to December"). The model gets Jarvis' own rules and
tools, exactly like a chat; the benchmark only looks at which tool it would call and with what.
NO TOOL IS EVER RUN, so nothing in Surplus, the calendar or your files changes.
A report goes to ~/jarvis-bench-<date>.md.
"""
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant as A  # noqa: E402

# Models that fit a 6 GB GPU + 16 GB RAM (download size, GB). Bigger mixture-of-experts models
# (qwen3.5:35b-a3b 20 GB, qwen3:30b-a3b 19 GB, gemma4:26b 19 GB) need 32 GB of RAM.
SHORTLIST = [
    ("qwen3.5:4b", 3.3, "dense; Jarvis default until 2026-12-09"),
    ("granite4:tiny-h", 4.2, "mixture of experts, 7B with 1B active; very fast"),
    ("hermes3:8b", 4.7, "dense; Nous Research's Llama 3.1 tuned for tool calling"),
    ("llama3.1:8b", 4.9, "dense; older, widely used for tools"),
    ("qwen3:8b", 5.2, "dense; last generation's favourite"),
    ("ministral-3:8b", 6.0, "dense; native function calling"),
    ("qwen3.5:9b", 6.6, "dense; what Jarvis uses now (best ai-bench score, harness all)"),
    ("ornith-1.5:9b", 6.6, "dense; newer 9B fine-tune, not verified by its makers' own docs"),
    ("ornith:9b", 5.6, "dense; Ornith 1.0"),
    ("gemma4:12b", 8.0, "dense; spills into RAM"),
    ("ministral-3:14b", 9.1, "dense; spills into RAM"),
    ("gpt-oss:20b", 13.8, "mixture of experts, 21B with 3.6B active; mostly in RAM"),
]

# (request, acceptable tools, {argument: regex the value must match}). "" = no tool, just an answer.
CASES = [
    ("move the PS5 in the family plan to December", ["finance_plan_change"], {"items": r"ps5", "month": r"dec|-12"}),
    ("make the laptop in the family plan 40k", ["finance_plan_change"], {"items": r"laptop", "amount": r"^40(,?000|k)$"}),
    ("what if we move the Japan trip to September 2027?", ["finance_plan_change"], {"items": r"japan", "month": r"sep|2027-0?9", "preview": r"yes"}),
    ("can we afford a 40k PS5 in March?", ["finance_afford"], {"amount": r"^40(,?000|k)$", "month": r"mar|-0?3"}),
    ("when can we afford a 60k sofa in the family plan", ["finance_plan_afford"], {"name": r"family", "amount": r"^60(,?000|k)$"}),
    ("add a car down payment goal of 300k by December 2028", ["finance_goal_add"], {"name": r"car", "target": r"^300(,?000|k)$", "date": r"2028"}),
    ("I put 2000 into the Japan fund", ["finance_goal_save"], {"goal": r"japan", "amount": r"^2,?000$"}),
    ("review my finances and tell me what to do next", ["finance_review"], {}),
    ("compare the family plan with plan B", ["finance_plan_compare"], {"a": r"family", "b": r"\bb\b"}),
    ("copy the family plan as Family Plan B", ["finance_plan_copy"], {"name": r"family", "new": r"plan b"}),
    ("how much is the monthly payment on an SSS salary loan of 40k", ["finance_loan"], {"type": r"sss", "amount": r"^40(,?000|k)$"}),
    ("if I put 2000 a month in MP2, how much will I have in 5 years?", ["finance_mp2"], {"monthly": r"^2,?000$"}),
    ("what's the take-home of 42000 basic and a 3000 non-taxable allowance", ["finance_tax"], {"salary": r"^42,?000$", "allowance": r"^3,?000$"}),
    ("I started on March 16 2027 at 42000 a month, how much is my 13th month", ["finance_13th"], {"salary": r"^42,?000$", "start": r"2027-03"}),
    ("how much income do we need to buy a 20M house by the time I'm 41", ["finance_house"], {"price": r"^20,?000,?000$|^20m$", "age": r"^41$"}),
    ("compare sam and alex income if alex's salary became 42000, side by side", ["finance_tax"], {"who": r"(?i)alex", "salary": r"^42,?000$", "compare": r"yes"}),
    ("export my spending this year to Excel", ["finance_export"], {"what": r"spending|all"}),
    ("show me a graph of my net worth", ["finance_chart"], {"kind": r"networth"}),
    ("spent 250 on lunch", ["finance_add_expense"], {"amount": r"^250(\.0+)?$"}),
    ("what's my GCash balance?", ["finance_statements", "finance_review"], {}),
    ("how are we doing with money this month?", ["finance_summary", "finance_review"], {}),
    ("Sam gets a 5% raise every year starting June, put it in the family plan", ["finance_plan_pay"], {"changes": r"raise.*5", "starting": r"jun|-0?6"}),
    ("change Sam's real salary in Surplus to 35000", ["finance_set_income"], {"field": r"salary", "amount": r"^35,?000(\.0+)?$"}),
    ("show the breakdown of the family plan", ["finance_plan_breakdown"], {"name": r"family"}),
    ("forecast until next December without bonuses", ["finance_forecast"], {"bonus": r"no"}),
    ("did I get paid right this month?", ["finance_payslips"], {}),
    ("log my lunch", ["finance_paid", ""], {}),   # no amount: must not invent one
    ("remind me to call mom in 2 hours", ["reminder_add"], {"_any": r"2 ?h|120|2 hours"}),
    ("what's on my calendar tomorrow?", ["agenda"], {}),
    ("add a dentist appointment on Friday at 3pm", ["event_add"], {"title": r"dentist", "time": r"15|3"}),
    ("I went to the gym today", ["habit_check_in"], {"name": r"gym"}),
    ("how is my PC doing?", ["system_report", "services_status"], {}),
    ("add buy groceries to my to-do list", ["todo_add"], {"text": r"groceries"}),
    ("what's 15% of 2400?", ["calc", ""], {}),
    ("thanks, that's all for now", [""], {}),
]


def call(cfg, model, messages, tools, think):
    body = {"model": model, "messages": messages, "tools": tools, "stream": False,
            "options": {"num_ctx": cfg["num_ctx"]}, "keep_alive": "10m"}
    if think is not None:
        body["think"] = think
    req = urllib.request.Request(cfg["ollama_url"].rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        if "think" in detail and think is not None:
            return call(cfg, model, messages, tools, None)
        raise RuntimeError(detail.strip() or str(e))


def api(cfg, path, body=None, method=None):
    req = urllib.request.Request(cfg["ollama_url"].rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=7200) as r:
        raw = r.read().decode()
    lines = [json.loads(x) for x in raw.splitlines() if x.strip()]
    return lines[-1] if lines else {}


def think_for(model):
    if model.startswith("gpt-oss"):
        return "low"            # gpt-oss can't switch thinking off
    if model.startswith(("qwen3", "qwen3.5")):
        return False
    return None


def check(args, rules):
    bad = []
    flat = " ".join(str(v) for v in args.values()).lower()
    for k, rx in rules.items():
        v = flat if k == "_any" else str(args.get(k, "")).lower().strip()
        if not re.search(rx, v, re.I):
            bad.append(f"{k}={args.get(k, '—') if k != '_any' else flat[:40]}")
    return bad


def run_model(cfg, box, model, harness="all"):
    cfg = dict(cfg, tool_select=harness, rules_by_topic=harness == "top")
    think = think_for(model)
    # warm up (loads the model; not timed with the tests)
    t = time.time()
    call(cfg, model, [{"role": "user", "content": "hi"}], [], think)
    load_s = time.time() - t
    ps = api(cfg, "/api/ps")
    split = next((m for m in ps.get("models", []) if m.get("name") == model or m.get("model") == model), {})
    size, vram = split.get("size") or 0, split.get("size_vram") or 0
    rows, prompt_s, gen_tps, totals, ptoks = [], [], [], [], []
    for text, want, rules in CASES:
        session = A.Session(cfg, box)     # a fresh chat per request, picking tools and rules like Jarvis does
        session.prepare(text)
        messages = session.messages
        got, args, took, note = "", {}, 0.0, ""
        for _ in range(3):   # more_tools loads more and asks again, like a real chat
            schemas = session.schemas()
            t = time.time()
            try:
                r = call(cfg, model, messages, schemas, think)
            except Exception as e:  # noqa: BLE001
                note = f"error: {str(e)[:80]}"
                break
            took += time.time() - t
            if r.get("prompt_eval_count"):
                ptoks.append(r["prompt_eval_count"])
            if r.get("prompt_eval_duration"):
                prompt_s.append(r["prompt_eval_duration"] / 1e9)
            if r.get("eval_count") and r.get("eval_duration"):
                gen_tps.append(r["eval_count"] / (r["eval_duration"] / 1e9))
            msg = r.get("message", {})
            calls = msg.get("tool_calls") or []
            if not calls:
                got = ""
                break
            fn = calls[0].get("function", {})
            name, a = fn.get("name", "?"), fn.get("arguments") or {}
            if isinstance(a, str):
                try:
                    a = json.loads(a)
                except ValueError:
                    a = {}
            if name == "more_tools":
                reply = session.load_area(a.get("area"))
                messages += [{"role": "assistant", "content": "", "tool_calls": calls},
                             {"role": "tool", "tool_name": "more_tools", "content": reply}]
                note += f"loaded {a.get('area')}; "
                continue
            got, args = name, a
            break
        totals.append(took)
        tool_ok = got in want
        bad = check(args, rules) if tool_ok and got else []
        if text == "log my lunch" and got == "finance_add_expense":
            tool_ok = False
        rows.append({"text": text, "want": want, "got": got or "(answered)", "args": args, "tool_ok": tool_ok,
                     "args_ok": tool_ok and not bad, "bad": bad, "secs": round(took, 1), "note": note})
        mark = "✓" if tool_ok and not bad else "~" if tool_ok else "✗"
        print(f"  {mark} {took:5.1f}s  {text[:52]:52}  → {got or '(answered)'} {json.dumps(args, ensure_ascii=False)[:70]}"
              + (f"  [{', '.join(bad)}]" if bad else "") + (f"  {note}" if note else ""), flush=True)
    api(cfg, "/api/generate", {"model": model, "keep_alive": 0})   # free the memory for the next model
    n = len(CASES)
    return {"model": model, "harness": harness, "prompt_tokens": round(sum(ptoks) / len(ptoks)) if ptoks else None, "tool": sum(r["tool_ok"] for r in rows), "exact": sum(r["args_ok"] for r in rows), "n": n,
            "median_s": round(sorted(totals)[n // 2], 1), "max_s": round(max(totals), 1), "load_s": round(load_s, 1),
            "prompt_s": round(sum(prompt_s) / len(prompt_s), 1) if prompt_s else None,
            "tps": round(sum(gen_tps) / len(gen_tps), 1) if gen_tps else None,
            "gpu_pct": round(100 * vram / size) if size else None, "mem_gb": round(size / 1e9, 1) if size else None,
            "rows": rows}


def ram_free_gb():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable"):
                return round(int(line.split()[1]) / 1e6, 1)
    except OSError:
        pass
    return None


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:]
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return
    if "--list" in argv:
        for m, gb, what in SHORTLIST:
            print(f"  {m:18} {gb:5.1f} GB  {what}")
        return
    cfg = A.load_config()
    box = A.Toolbox(cfg["groups"])
    try:
        have = {m["name"] for m in api(cfg, "/api/tags").get("models", [])}
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Can't reach the model server at {cfg['ollama_url']} ({e}). Is Jarvis running? (ai on)")
    picked = [a for a in argv if not a.startswith("--")] or [m for m, _, _ in SHORTLIST]
    pull, keep = "--pull" in argv, "--keep" in argv
    harness = argv[argv.index("--harness") + 1] if "--harness" in argv else "all"
    harnesses = ["all", "top"] if harness == "both" else [harness]
    picked = [a for a in picked if a not in ("all", "top", "both")]
    if "--cases" in argv:
        del CASES[int(argv[argv.index("--cases") + 1]):]
        picked = [a for a in picked if not a.isdigit()]
    results, pulled = [], []
    print(f"Testing {len(CASES)} requests per model. No tool is run; nothing changes.\n")
    for model in picked:
        if model not in have and model + ":latest" not in have:
            if not pull:
                print(f"{model}: not downloaded (add --pull to fetch it)\n")
                continue
            print(f"{model}: downloading…", flush=True)
            try:
                api(cfg, "/api/pull", {"model": model, "stream": False})
                pulled.append(model)
            except Exception as e:  # noqa: BLE001
                print(f"  couldn't download it: {e}\n")
                continue
        for h in harnesses:
            print(f"{model}, harness {h} (free RAM before: {ram_free_gb()} GB)", flush=True)
            try:
                res = run_model(cfg, box, model, h)
                results.append(res)
                print(f"  = right tool {res['tool']}/{res['n']}, exactly right {res['exact']}/{res['n']}, "
                      f"median {res['median_s']}s, prompt {res['prompt_tokens']} tokens, {res['gpu_pct']}% on the GPU\n", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"  failed: {e}\n")
        if model in pulled and not keep:
            try:
                api(cfg, "/api/delete", {"model": model}, method="DELETE")
            except Exception:  # noqa: BLE001
                pass
    if not results:
        return
    results.sort(key=lambda r: (-r["exact"], -r["tool"], r["median_s"]))
    head = "| Model | Harness | Prompt tokens | Right tool | Exactly right | Median reply | Slowest | Reading the prompt | Tokens/s | On GPU | Memory |\n|---|---|---|---|---|---|---|---|---|---|---|"
    lines = [f"| {r['model']} | {r['harness']} | {r['prompt_tokens']} | {r['tool']}/{r['n']} | {r['exact']}/{r['n']} | {r['median_s']}s | {r['max_s']}s | "
             f"{r['prompt_s']}s | {r['tps']} | {r['gpu_pct']}% | {r['mem_gb']} GB |" for r in results]
    print("\n" + head + "\n" + "\n".join(lines))
    out = Path.home() / f"jarvis-bench-{datetime.now():%Y-%m-%d-%H%M}.md"
    misses = []
    for r in results:
        bad = [x for x in r["rows"] if not x["args_ok"]]
        misses.append(f"\n## {r['model']} ({r['harness']}): missed {len(bad)}\n" + "\n".join(
            f"- {x['text']} → {x['got']} {json.dumps(x['args'], ensure_ascii=False)}" + (f" (wrong: {', '.join(x['bad'])})" if x['bad'] else f" (wanted {' or '.join(w or 'an answer' for w in x['want'])})")
            for x in bad))
    out.write_text(f"# Jarvis model benchmark, {datetime.now():%Y-%m-%d %H:%M}\n\n{len(CASES)} requests; no tool was run.\n\n"
                   + head + "\n" + "\n".join(lines) + "\n" + "".join(misses) + "\n", encoding="utf-8")
    print(f"\nReport: {out}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
