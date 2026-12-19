#!/usr/bin/env python3
"""syscheck - system health and housekeeping for Arch / CachyOS (part of Jarvis).

  syscheck                      full health report
  syscheck report --notify      only notify if something needs attention (used by the daily timer)
  syscheck updates              list pending package updates
  syscheck upgrade              update the system (opens a terminal for your password)
  syscheck services             status of your watched services
  syscheck service restart ollama
  syscheck service logs ollama
  syscheck clean                show what can be cleaned;  --run to clean (opens a terminal)

Settings: ~/.config/jarvis/syscheck.json  (watched services, warning levels)
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CONFIG_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis" / "syscheck.json"
UPDATES_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "jarvis" / "updates.json"
DEFAULTS = {
    "services": ["docker", "NetworkManager", "sddm", "bluetooth", "user:jarvis-bridge.service",
                 "user:jarvis-reminders.timer", "user:jarvis-daily.timer"],
    "containers": ["jarvis-assistant", "jarvis-ollama", "jarvis-proxy"],
    "disk_warn_percent": 85,
    "memory_warn_percent": 90,
    "updates_warn_count": 50,
    "cpu_temp_warn": 85,
    "gpu_temp_warn": 85,
}
COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ
SERVICE_RE = re.compile(r"^(user:)?[A-Za-z0-9@._\-]+$")


def style(code, s):
    return f"\x1b[{code}m{s}\x1b[0m" if COLOR else s


OK, WARN, INFO = style("32", "✓"), style("33", "!"), style("2", "·")


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except ValueError:
            print(f"syscheck: ignoring broken {CONFIG_FILE}", file=sys.stderr)
    return cfg


def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


def notify(title, body, urgency="normal"):
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Jarvis", "-u", urgency, "-i", "computer", title, body], check=False)


def open_terminal(command):
    for term, flag in (("konsole", ["--hold", "-e"]), ("kitty", ["--hold"]), ("alacritty", ["--hold", "-e"]),
                       ("xterm", ["-hold", "-e"])):
        if shutil.which(term):
            subprocess.Popen([term] + flag + ["bash", "-c", command], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def run_privileged(command, what):
    """Commands that need sudo: run here if we're in a terminal, else open one."""
    if interactive():
        sys.exit(subprocess.run(["bash", "-c", command]).returncode)
    if open_terminal(f"{command}; echo; echo 'Finished. You can close this window.'"):
        print(f"Opened a terminal window to {what}. It will ask for your password.")
    else:
        sys.exit("syscheck: no terminal found; run this yourself in a terminal: " + command)


# ---------- checks ----------

def pending_updates():
    repo, aur = [], []
    if shutil.which("checkupdates"):
        code, out = run(["checkupdates"], timeout=90)
        if code == 0:
            repo = out.splitlines()
    helper = next((h for h in ("paru", "yay") if shutil.which(h)), None)
    if helper:
        code, out = run([helper, "-Qua"], timeout=90)
        if code == 0:
            aur = [l for l in out.splitlines() if l.strip()]
    try:  # remember the result so `syscheck stats` (the PC Health tile) doesn't have to wait for the network
        UPDATES_CACHE.parent.mkdir(parents=True, exist_ok=True)
        UPDATES_CACHE.write_text(json.dumps({"checked": datetime.now().isoformat(timespec="minutes"),
                                             "repo": len(repo), "aur": len(aur)}), encoding="utf-8")
    except OSError:
        pass
    return repo, aur


def service_state(name):
    user = name.startswith("user:")
    unit = name.removeprefix("user:")
    cmd = ["systemctl"] + (["--user"] if user else []) + ["is-active", unit]
    _, out = run(cmd, timeout=5)
    return out or "unknown"


def checks(cfg, with_updates=True):
    """Return a list of (status, area, message). status: ok / warn / info."""
    res = []

    # disks
    seen = set()
    for mount in ("/", str(Path.home())):
        try:
            st = os.statvfs(mount)
        except OSError:
            continue
        if st.f_fsid in seen:
            continue
        seen.add(st.f_fsid)
        total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        pct = 100 * (total - free) / total if total else 0
        res.append(("warn" if pct >= cfg["disk_warn_percent"] else "ok", "Disk",
                    f"{mount}: {pct:.0f}% used, {human(free)} free of {human(total)}"))

    # memory
    try:
        info = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())
        kb = lambda k: int(info[k].split()[0]) * 1024
        total, avail = kb("MemTotal"), kb("MemAvailable")
        pct = 100 * (total - avail) / total
        swap_used = kb("SwapTotal") - kb("SwapFree")
        res.append(("warn" if pct >= cfg["memory_warn_percent"] else "ok", "Memory",
                    f"{pct:.0f}% used ({human(total - avail)} of {human(total)})"
                    + (f", swap {human(swap_used)}" if swap_used > 0 else "")))
    except (OSError, KeyError, ValueError):
        pass

    # cpu load + uptime
    try:
        load1, _, load15 = os.getloadavg()
        cpus = os.cpu_count() or 1
        up = float(Path("/proc/uptime").read_text().split()[0])
        d, h = int(up // 86400), int(up % 86400 // 3600)
        res.append(("warn" if load15 > cpus else "ok", "CPU",
                    f"load {load1:.1f} (15 min avg {load15:.1f}) on {cpus} threads, up {d}d {h}h"))
    except OSError:
        pass

    # temperatures
    if shutil.which("sensors"):
        code, out = run(["sensors", "-j"], timeout=5)
        try:
            data = json.loads(out) if code == 0 else {}
            for chip, vals in data.items():
                if chip.startswith(("k10temp", "coretemp", "zenpower")):
                    for label in ("Tctl", "Tdie", "Package id 0"):
                        if label in vals:
                            t = next(v for k, v in vals[label].items() if k.endswith("_input"))
                            res.append(("warn" if t >= cfg["cpu_temp_warn"] else "ok", "CPU temp", f"{t:.0f}°C"))
                            break
                    break
        except (ValueError, StopIteration, AttributeError):
            pass

    # nvidia gpu
    if shutil.which("nvidia-smi"):
        code, out = run(["nvidia-smi", "--query-gpu=name,temperature.gpu,memory.used,memory.total,utilization.gpu",
                         "--format=csv,noheader,nounits"], timeout=10)
        if code == 0 and out:
            name, temp, used, total, util = [x.strip() for x in out.splitlines()[0].split(",")]
            res.append(("warn" if int(temp) >= cfg["gpu_temp_warn"] else "ok", "GPU",
                        f"{name}: {temp}°C, {util}% busy, VRAM {used}/{total} MB"))
        else:
            res.append(("warn", "GPU", "nvidia-smi failed; the NVIDIA driver may need a reboot after an update"))

    # failed units
    for scope, flag in (("system", []), ("user", ["--user"])):
        _, out = run(["systemctl", *flag, "--failed", "--no-legend", "--plain"], timeout=10)
        failed = [l.split()[0] for l in out.splitlines() if l.strip()]
        res.append(("warn" if failed else "ok", "Services",
                    f"{len(failed)} failed {scope} service(s)" + (": " + ", ".join(failed) if failed else "")))

    # watched services
    for svc in cfg["services"]:
        state = service_state(svc)
        if state == "active":
            res.append(("ok", "Service", f"{svc} is running"))
        elif state in ("inactive", "failed", "activating", "deactivating"):
            res.append(("warn", "Service", f"{svc} is {state}"))
        # 'unknown' / not installed: stay quiet

    # Jarvis' containers
    if cfg.get("containers") and shutil.which("docker"):
        code, out = run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}"], timeout=10)
        if code == 0:
            states = dict(l.split("\t", 1) for l in out.splitlines() if "\t" in l)
            down = [f"{c} ({states.get(c, 'missing')})" for c in cfg["containers"] if states.get(c) != "running"]
            res.append(("warn" if down else "ok", "Docker",
                        f"not running: {', '.join(down)}" if down else f"{len(cfg['containers'])} Jarvis containers running"))

    # journal errors this boot
    code, out = run(["journalctl", "-b", "-p", "3", "-q", "--no-pager", "-o", "cat"], timeout=15)
    if code == 0:
        n = len([l for l in out.splitlines() if l.strip()])
        res.append(("info" if n < 20 else "warn", "Logs", f"{n} error message(s) since boot (see: journalctl -b -p 3)"))

    # updates
    if with_updates:
        repo, aur = pending_updates()
        n = len(repo) + len(aur)
        last = last_upgrade()
        ago = f", last full update {last}" if last else ""
        res.append(("warn" if n >= cfg["updates_warn_count"] else "ok" if n == 0 else "info", "Updates",
                    f"{len(repo)} package update(s)" + (f" + {len(aur)} AUR" if aur else "") + ago))

    # housekeeping
    cache = pacman_cache_size()
    if cache:
        res.append(("info" if cache < 5 * 1024 ** 3 else "warn", "Cleanup",
                    f"package cache is {human(cache)} (syscheck clean)"))
    _, orphans = run(["pacman", "-Qdtq"], timeout=10)
    if orphans:
        res.append(("info", "Cleanup", f"{len(orphans.splitlines())} unused package(s) (syscheck clean)"))
    return res


def last_upgrade():
    log = Path("/var/log/pacman.log")
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            lines = [l for l in f if "starting full system upgrade" in l]
    except OSError:
        return None
    if not lines:
        return None
    m = re.match(r"\[(\d{4}-\d{2}-\d{2})", lines[-1])
    if not m:
        return None
    days = (datetime.now().date() - datetime.fromisoformat(m.group(1)).date()).days
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"


def pacman_cache_size():
    total = 0
    try:
        for e in os.scandir("/var/cache/pacman/pkg"):
            if e.is_file(follow_symlinks=False):
                total += e.stat().st_size
    except OSError:
        return 0
    return total


# ---------- commands ----------

def cmd_report(cfg, a):
    res = checks(cfg, with_updates=not a.quick)
    if a.json:
        print(json.dumps([{"status": s, "area": ar, "message": m} for s, ar, m in res], ensure_ascii=False))
        return
    warns = [r for r in res if r[0] == "warn"]
    if a.notify:
        if warns:
            body = "\n".join(f"{ar}: {m}" for _, ar, m in warns)
            notify("Your PC needs attention", body)
            planner = shutil.which("planner", path=f"{Path.home() / '.local' / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
            if planner:   # also to Discord, if that's set up
                run([planner, "push", "Your PC needs attention", body], timeout=30)
        return
    for s, ar, m in res:
        print(f" {dict(ok=OK, warn=WARN, info=INFO)[s]} {ar:<9} {m}")
    print()
    print(f" {len(warns)} thing(s) need attention." if warns else " Everything looks fine.")


def stats(cfg):
    """Quick numbers for the PC Health tile (no network)."""
    out = {"disk_pct": None, "disk_free": None, "mem_pct": None, "cpu_temp": None, "gpu_temp": None,
           "gpu_util": None, "vram_used": None, "vram_total": None, "uptime_h": None, "updates": None,
           "updates_checked": None}
    try:
        st = os.statvfs("/")
        total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        out["disk_pct"], out["disk_free"] = round(100 * (total - free) / total), human(free)
    except (OSError, ZeroDivisionError):
        pass
    try:
        info = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())
        total, avail = int(info["MemTotal"].split()[0]), int(info["MemAvailable"].split()[0])
        out["mem_pct"] = round(100 * (total - avail) / total)
        out["uptime_h"] = round(float(Path("/proc/uptime").read_text().split()[0]) / 3600, 1)
    except (OSError, KeyError, ValueError):
        pass
    if shutil.which("sensors"):
        code, raw = run(["sensors", "-j"], timeout=5)
        try:
            for chip, vals in (json.loads(raw) if code == 0 else {}).items():
                if chip.startswith(("k10temp", "coretemp", "zenpower")):
                    for label in ("Tctl", "Tdie", "Package id 0"):
                        if label in vals:
                            out["cpu_temp"] = round(next(v for k, v in vals[label].items() if k.endswith("_input")))
                            break
                    break
        except (ValueError, StopIteration, AttributeError):
            pass
    if shutil.which("nvidia-smi"):
        code, raw = run(["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
                         "--format=csv,noheader,nounits"], timeout=10)
        try:
            t, u, used, tot = [int(x.strip()) for x in raw.splitlines()[0].split(",")]
            out.update(gpu_temp=t, gpu_util=u, vram_used=used, vram_total=tot)
        except (ValueError, IndexError):
            pass
    try:
        cached = json.loads(UPDATES_CACHE.read_text(encoding="utf-8"))
        out["updates"], out["updates_checked"] = cached["repo"] + cached["aur"], cached["checked"]
    except (OSError, ValueError, KeyError):
        pass
    issues = [f"{ar}: {m}" for s, ar, m in checks(cfg, with_updates=False) if s == "warn"]
    out["issues"] = issues
    return out


def cmd_stats(cfg, a):
    print(json.dumps(stats(cfg), ensure_ascii=False))


def cmd_updates(cfg, a):
    repo, aur = pending_updates()
    if not repo and not aur:
        print("Everything is up to date." + ("" if shutil.which("checkupdates") else
                                             " (install pacman-contrib for update checks)"))
        return
    if repo:
        print(f"{len(repo)} package update(s):")
        for l in repo[:a.limit]:
            print("  " + l)
        if len(repo) > a.limit:
            print(f"  … and {len(repo) - a.limit} more")
    if aur:
        print(f"{len(aur)} AUR update(s):")
        for l in aur[:a.limit]:
            print("  " + l)
    last = last_upgrade()
    if last:
        print(f"Last full update: {last}.")


def cmd_upgrade(cfg, a):
    helper = next((h for h in ("paru", "yay") if shutil.which(h)), None)
    command = f"{helper} -Syu" if helper else "sudo pacman -Syu"
    run_privileged(command, "update the system")


def cmd_services(cfg, a):
    for svc in cfg["services"]:
        state = service_state(svc)
        mark = OK if state == "active" else INFO if state == "unknown" else WARN
        print(f" {mark} {svc:<32} {state}")
    print(style("2", f"\n Edit the list in {CONFIG_FILE}"))


def cmd_service(cfg, a):
    if not SERVICE_RE.match(a.name):
        sys.exit("syscheck: invalid service name")
    user = a.name.startswith("user:")
    unit = a.name.removeprefix("user:")
    if not user:  # a user unit with this name? prefer it
        code, _ = run(["systemctl", "--user", "cat", unit], timeout=5)
        user = code == 0
    flag = ["--user"] if user else []
    if a.action == "logs":
        _, out = run(["journalctl", *flag, "-u", unit, "-n", str(a.lines), "--no-pager", "-o", "short"], timeout=15)
        print(out or "No log lines (you may need to be in the 'wheel' or 'systemd-journal' group).")
        return
    if a.action == "status":
        _, out = run(["systemctl", *flag, "status", unit, "--no-pager", "-n", "5"], timeout=10)
        print(out or f"{unit}: not found")
        return
    # start / stop / restart / enable / disable. System units ask for your password in a KDE dialog (polkit).
    code, out = run(["systemctl", *flag, a.action, unit], timeout=120)
    if code == 0:
        print(f"{a.action}: {unit} → now {service_state(('user:' if user else '') + unit)}")
    else:
        sys.exit(f"syscheck: couldn't {a.action} {unit}. {out}")


def cmd_clean(cfg, a):
    cache = pacman_cache_size()
    _, orphans = run(["pacman", "-Qdtq"], timeout=10)
    orphans = orphans.split()
    _, journal = run(["journalctl", "--disk-usage"], timeout=10)
    _, du = run(["du", "-sb", str(Path.home() / ".cache")], timeout=30)
    home_cache = int(du.split()[0]) if du and du.split()[0].isdigit() else 0
    print(f" Package cache:    {human(cache)}  (keeps the 2 newest versions of each package)")
    print(f" Unused packages:  {len(orphans)}" + (f"  ({', '.join(orphans[:8])}{'…' if len(orphans) > 8 else ''})" if orphans else ""))
    print(f" System logs:      {journal.split('take up ')[-1].split(' in')[0] if journal else '?'}  (trimmed to 4 weeks)")
    print(f" Your ~/.cache:    {human(home_cache)}  (not touched; safe to clear by hand)")
    if not a.run:
        print("\n Run 'syscheck clean --run' to clean these (opens a terminal; pacman asks before removing packages).")
        return
    steps = []
    if shutil.which("paccache"):
        steps.append("sudo paccache -rk2 && sudo paccache -ruk0")
    if orphans:
        steps.append("sudo pacman -Rns $(pacman -Qdtq)")
    steps.append("sudo journalctl --vacuum-time=4weeks")
    run_privileged(" ; ".join(steps), "clean up")


def main():
    p = argparse.ArgumentParser(prog="syscheck", description="System health and housekeeping",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("report", help="health report (default)")
    s.add_argument("--notify", action="store_true", help="desktop notification only if something needs attention")
    s.add_argument("--quick", action="store_true", help="skip the (slow) update check")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_report)
    s = sub.add_parser("stats", help="quick numbers as JSON (used by the PC Health tile)")
    s.set_defaults(fn=cmd_stats)
    s = sub.add_parser("updates", help="list pending updates")
    s.add_argument("--limit", type=int, default=30)
    s.set_defaults(fn=cmd_updates)
    s = sub.add_parser("upgrade", help="update the system")
    s.set_defaults(fn=cmd_upgrade)
    s = sub.add_parser("services", help="status of watched services")
    s.set_defaults(fn=cmd_services)
    s = sub.add_parser("service", help="control or inspect one service")
    s.add_argument("action", choices=["status", "logs", "start", "stop", "restart", "enable", "disable"])
    s.add_argument("name", help="e.g. ollama, or user:jarvis-reminders.timer")
    s.add_argument("--lines", type=int, default=30)
    s.set_defaults(fn=cmd_service)
    s = sub.add_parser("clean", help="show / clean caches and unused packages")
    s.add_argument("--run", action="store_true")
    s.set_defaults(fn=cmd_clean)

    a = p.parse_args()
    if not hasattr(a, "fn"):
        a = p.parse_args(["report"])
    a.fn(load_config(), a)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
