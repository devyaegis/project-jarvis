# Jarvis

A private AI assistant that runs on your own Linux PC and works with your calendar, to-dos, habits, finances and the PC itself.

![The Jarvis desktop app: a chat where each answer shows the tool it used](docs/screenshots/chat.png)

## Goal

Cloud assistants need your calendar, your money and your habits on someone else's server, and they can act in ways you can't check. Jarvis keeps all of it on your PC. A small local model chats with you, but it can only act through a fixed list of tools that you can read, and every number in an answer comes from one of those tools, not from the model's guess. It's built for one person on one machine, with a 6 GB graphics card.

## Features

- **Planner.** Events, reminders, to-dos and projects, with dates in plain words ("fri 2pm", "+3d"). Two-way sync with Google Calendar.
- **Reminders on your phone.** Reminders, the morning agenda and PC warnings can go to a private Discord channel.
- **Habits.** Check-ins and streaks through the [habit tracker](https://github.com/devyaegis/habit-tracker).
- **Money.** Reads and logs spending in [Surplus](https://github.com/devyaegis/finance-planner) using Surplus' own engine, so every figure matches the app: budgets, goals, forecasts, saved what-if plans, and tax and take-home pay.
- **PC health.** Disk, memory, temperatures, failed services, pending updates and cleanup for Arch and CachyOS.
- **Projects.** Git status of all your repos, and one-step updates.
- **Library and research.** A local search index over notes, clipped web pages, PDFs and Office files. Optional link to Gisa, the research assistant in the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite).
- **Two personas on one model.** Jarvis for personal life, and Elmer, a chief of staff for a startup, each with its own rules, tools and memory.
- **Three ways in.** A desktop app, the `ai` chat in a terminal, and plain commands (`planner`, `syscheck`, `finance`) that work without the AI. Two KDE Plasma desktop widgets show the agenda and PC health.

| Desktop app: every tool as a form | Terminal: the same commands, no AI needed |
|---|---|
| ![The Tools view running the agenda tool](docs/screenshots/tools.png) | ![planner agenda and habit show in a terminal](docs/screenshots/terminal.png) |

## How it works

```
 ┌─────────────────────────── Docker ───────────────────────────┐
 │  internal network (no internet)                              │
 │                                                              │
 │   jarvis ──────────► ollama (the model, on your GPU)         │
 │     │                   │                                    │
 │     │                   └──► proxy ──► internet              │
 │     │                         (only sites in allowlist.txt)  │
 └─────┼────────────────────────────────────────────────────────┘
       │ bridge socket (approved actions only)
       ▼
  your PC: jarvis-bridge ──► syscheck, planner (git), finance, desktop dialogs
           timers ──► reminders, morning agenda, calendar sync, library index
```

| Part | Where | What it does |
|---|---|---|
| `jarvis-assistant` | container | The chat (`assistant.py`) and the planner and habit commands. Internal network only, read-only filesystem, all Linux capabilities dropped. |
| `jarvis-ollama` | container | Runs the model through [Ollama](https://ollama.com). Internal network only. Model downloads go through the proxy. |
| `jarvis-proxy` | container | The only container with internet. It allows HTTPS to the domains in `docker/proxy/allowlist.txt` and refuses everything else, including plain HTTP. |
| `jarvis-bridge` | your PC | A systemd user service. It accepts a fixed list of named actions from the container, checks every argument against strict patterns, and asks for confirmation in a desktop dialog before anything risky. |
| timers | your PC | systemd user timers: reminders every minute, agenda and health check each morning, calendar sync every 10 minutes, library index every 15 minutes. |

### Security model

- **Tools are an allowlist.** Each file in `tools/` maps a tool the model can call to a fixed command line. The model fills in the arguments; it can't run anything that isn't listed.
- **Confirmation for changes.** Deleting data asks in the terminal (`Allow: … [y/N]`). Actions on the PC, such as updates, service restarts, cleanup and project updates, ask in a desktop dialog.
- **Allowlist-only internet.** By default the containers can reach only the model registry, GitHub, Discord and Google's APIs. Edit `docker/proxy/allowlist.txt`; changes apply at once. `docker logs -f jarvis-proxy` shows what was allowed and what was blocked.
- **Small view of your PC.** The assistant container sees its own data folders, your projects folder (read-only) and the bridge socket. Nothing else.
- **Files and web.** The file tools only read the folders listed in `~/.config/assistant/files.json`, skip hidden and secret-looking files, and back up every change they make. Web search runs on the PC and refuses addresses on the PC or your home network.
- **Desktop app.** It listens on 127.0.0.1 only (port 8788, or a free one), and every request must carry a secret generated at launch.

### Small model, small context

Jarvis runs well on a 6 GB GPU because it keeps the prompt small. Tool output is compressed before the model reads it (colour codes removed, repeated lines collapsed, long middles cut). Only everyday tools are loaded; money, PC and project tools load when the conversation needs them. The opening prompt stays the same all day, so Ollama can reuse its cache. At half the context, older messages are summarised.

The default model is `qwen3.5:9b`, chosen with the bundled benchmark (`ai-bench`), which checks how often a model picks the right tool with the right arguments, without running any tool.

## Requirements

- Arch Linux or CachyOS. The installer uses `pacman` and systemd user services.
- The [habit tracker](https://github.com/devyaegis/habit-tracker), installed first (`setup.sh` does this for you).
- Disk space for the model (about 7 GB for the default) and the Docker images. An NVIDIA GPU with 6 GB or more is recommended; without one, Ollama runs the model on the CPU, which is much slower.
- Optional: KDE Plasma for the desktop widgets, [Surplus](https://github.com/devyaegis/finance-planner) for the money tools, and the [Adobo Suite](https://github.com/devyaegis/Adobo-Suite) for research.

## Install

One line sets up the habit tracker, Jarvis, the [personal greeter](https://github.com/devyaegis/personal-greeter) and the finance planner:

```sh
bash -c "$(curl -fsSL https://raw.githubusercontent.com/devyaegis/project-jarvis/main/setup.sh)"
```

All the repos are public, so no GitHub sign-in is needed. Skip parts with `SKIP_GREETER=1` or `SKIP_FINANCE=1`.

Or step by step:

```sh
git clone https://github.com/devyaegis/habit-tracker.git
git clone https://github.com/devyaegis/project-jarvis.git
cd habit-tracker && ./install.sh          # the habit tracker (needed first)
cd ../project-jarvis && ./install.sh      # Docker, containers, model, bridge, timers, app
planner project scan ~/Projects           # register your projects
```

After the first install, log out and back in once, because the installer adds you to the `docker` group. Then type `ai` in a terminal, or open **Jarvis** from the app menu.

Installer options:

| Variable | Effect |
|---|---|
| `STORAGE=/mnt/storage` | Put the model and Docker's images on another drive. Remembered for later runs. The drive must mount at boot; Docker's images need ext4, btrfs or xfs. |
| `PROJECTS_DIR=~/code` | Your projects folder (default: the folder this repo is in). Jarvis gets read-only access. |
| `MODEL=qwen3.5:4b` | A different model. Smaller is faster and less accurate. |
| `FINANCE_DIR=…`, `GISA_DIR=…`, `GISA_NOTES=…` | Where Surplus, Gisa and your source notes are, if they aren't found by themselves. |

Re-run `./install.sh` (or `setup.sh`) any time to update. It keeps your settings and data.

## Usage

```sh
ai                                              # chat (/help inside lists the chat commands)
ai dentist next friday at 2pm, remind me 30 min before
ai what's on this week?
ai I went to the gym
ai how much did I spend on food this month?
ai how's my PC doing?
ai /projection 1 year                           # Surplus' forecast table, printed as is, no AI
ai --check                                      # check the model, every tool and the bridge
elmer plan my week for the launch               # Elmer, the startup persona
jarvis-app                                      # the desktop app (--browser for a browser tab)
```

The commands underneath work on their own. Each has `--help`.

```sh
planner agenda --days 7
planner event add "Dentist" fri 14:00 --remind 30
planner remind "Pay rent" --at "dec 1 9am"
planner todo add "Fix widget bug" --project habit-tracker --due tomorrow --priority high
planner project status --fetch                  # uncommitted, unpushed or behind, for every project

syscheck                                        # disk, memory, temps, failed services, containers, updates
syscheck clean [--run]                          # package cache, unused packages, old logs

finance                                         # this month: spent vs budget, goals
finance forecast --to 2027-12 --bonus both
finance add 250 --item food --note lunch

library search <words>                          # your own search index
jarvis data                                     # where every data file lives
```

Turn the AI off to free the GPU, for example before a game. Reminders, calendar sync and the widgets keep working.

```sh
ai off            # model, Jarvis, Elmer and Gisa; stays off after a reboot
ai on
ai status
jarvis off        # one persona only (also: elmer off)
```

[CHEATSHEET.md](CHEATSHEET.md) lists every command. [TOOLS.md](TOOLS.md) lists every tool the AI can call.

## Run as an app

`./install.sh` puts **Jarvis** in the app menu (search for it, or pin it to the taskbar). It opens in its own window with its own icon, not a browser tab. To add or fix only the menu entries, run `./make-shortcuts.sh` (`--remove` takes them away).

- One at a time: opening Jarvis again brings the open window to the front.
- The window remembers its size, place, zoom and light or dark.
- Closing the window stops the app's small local server. The containers keep running; use the power button or `ai off` for those.
- `jarvis-app --serve` runs only the server. A window opened while it runs uses it and leaves it running.
- Without PySide6 and Qt WebEngine (`sudo pacman -S pyside6 qt6-webengine`) it opens in the browser.
- Keys: Ctrl+R reload, Alt+Left/Right back and forward, Ctrl+= / Ctrl+- / Ctrl+0 zoom.

On Windows, `make-shortcuts.ps1` adds a Start menu shortcut (it needs a Python with PySide6, and a way to reach Jarvis through `JARVIS_AI_CMD`).

## Configuration

No secrets live in the repo. The Discord webhook and the Google sign-in are saved in `~/.config/jarvis/`, readable only by you. Every setting below is a file in your home folder.

| What | Where |
|---|---|
| Model and harness (`model`, `think`, `num_ctx`, `keep_alive`, `compact_at`, …) | `~/.config/assistant/config.json`, then `docker compose restart jarvis` |
| Jarvis' rules | `~/.config/assistant/instructions.md` (copied from `instructions.md`) |
| Tools | `~/.config/assistant/tools/*.json` (copied from `tools/`) |
| Personas | `~/.config/assistant/personas/<name>/` |
| Memory | `~/.local/share/assistant/memory.md` |
| Planner data | `~/.local/share/jarvis/planner.json` |
| Folders the AI may read and change | `~/.config/assistant/files.json` |
| Web search key (optional, Brave Search) | `~/.config/assistant/web.json`: `{"brave_api_key": "…"}` |
| Surplus link | `~/.config/jarvis/finance.json`: `dir`, `url`, `dataFile`, `key` |
| Watched services | `~/.config/jarvis/syscheck.json` |
| Docker Compose variables | `.env`, written by `install.sh` and git-ignored. See [.env.example](.env.example). |

All data is plain JSON and Markdown, with no database, so it's easy to back up.

### Reminders on your phone (Discord)

1. In a Discord channel's settings, open **Integrations → Webhooks → New Webhook → Copy Webhook URL**.
2. Run `planner discord set <webhook-url>`. A test message is sent straight away.

`planner discord off` turns it off. Messages go out only while the PC is on.

### Google Calendar (two-way)

Google needs an OAuth client that belongs to you. It's free and takes about 10 minutes.

1. In [Google Cloud Console](https://console.cloud.google.com), create a project and enable the **Google Calendar API**.
2. Set up the OAuth consent screen with audience **External**, add your Google account as a test user, then **Publish app**. If you don't publish it, Google signs Jarvis out every 7 days.
3. Create an OAuth client of type **Desktop app** and download its JSON.
4. On the PC:
   ```sh
   planner google setup ~/Downloads/client_secret_*.json
   planner google login        # your browser opens; allow calendar access
   ```
   Google warns that the app isn't verified. That's expected for your own app: choose **Advanced → Go to Jarvis**.

Jarvis syncs your primary calendar every 10 minutes: Google's events from yesterday to 120 days ahead, and all of Jarvis' own events. `planner google status` shows the last sync; `planner google logout` disconnects.

### Adding a tool

A tool is a JSON entry that maps a name and parameters to a command:

```json
{
  "tools": [
    {
      "name": "reading_log",
      "description": "Record pages the user read.",
      "command": ["books", "log", "{pages}", "--book", "{book}", ["--note", "{note}"]],
      "parameters": {
        "pages": {"type": "integer", "description": "Pages read"},
        "book":  {"type": "string", "description": "Book title"},
        "note":  {"type": "string", "description": "Optional note"}
      },
      "required": ["pages", "book"]
    }
  ]
}
```

- `{name}` is filled from the model's arguments. A nested list such as `["--note", "{note}"]` is left out when that value isn't given.
- `"confirm": true` asks before running. `"timeout": 120` gives slow commands more time.
- A command that runs in the container must be added to `docker/jarvis.Dockerfile`. One that must act on the PC needs an entry in `ACTIONS` in `bridge.py`, called as `["bridge", "action_name", "key={value}"]`.
- A tool that needs a website needs its domain in `docker/proxy/allowlist.txt`.

Then run `./install.sh` again.

## Checks

There's no unit test suite yet. These checks run clean:

```sh
for f in *.py app/*.py docker/proxy/*.py; do python -m py_compile "$f"; done
for f in *.sh; do bash -n "$f"; done
node --check finance.js && node --check app/static/app.js
docker compose --env-file .env.example config -q
ai --check                    # on an installed system: model, every tool and the bridge
ai-bench --cases 5            # how well a model picks tools (never runs them)
```

## Project layout

```
assistant.py        the chat harness (ai): tools, context management, personas, JSON-lines mode for the app
planner.py          events, reminders, to-dos, projects, Discord, Google Calendar
syscheck.py         PC health and housekeeping
finance.js          the link to Surplus
bridge.py           the PC-side bridge and its ACTIONS allowlist
library.py          the local search index
ai_files.py         file access for the AI, limited to listed folders
ai_web.py           web search and page reading, on the PC
app/                the desktop app (Python server + static HTML/CSS/JS, Qt WebEngine window)
docker/             the assistant image and the allowlist proxy
tools/              the tool definitions the model may call
personas/           extra personas (Elmer)
systemd/            the bridge service and timers
widgets/            KDE Plasma widgets: Jarvis Agenda, Jarvis PC Health
make-shortcuts.sh   the app menu entries (make-shortcuts.ps1: the Windows Start menu)
```

## License

[MIT](LICENSE). The bundled Manrope font is under the [SIL Open Font License](app/static/fonts/OFL.txt).
