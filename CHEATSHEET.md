# Jarvis cheat sheet

Every command on the PC, in one place. Run them in zsh. Anything in `[brackets]` is optional.
For your own reference: Jarvis's model reads `instructions.md`, not this file.

**Update the PC after a push:** `cd ~/Projects/project-jarvis && git pull && ./install.sh`

---

## 1. Talking to the AI

| Command | What it does |
|---|---|
| `jarvis-app` (or **Jarvis** in the app menu) | **Desktop app**: chat with Jarvis or Elmer, tables shown neatly, and every tool as a form under Tools. `--browser` opens it in the browser |
| `ai` or `jarvis` | Chat with Jarvis (personal: money, habits, calendar, PC) |
| `ai <question>` / `jarvis <question>` | One question, one answer |
| `elmer` or `ai @elmer` | Chat with Elmer (startup chief of staff: planner, projects, research, library) |
| `ai --personas` | List the personas |
| `ai --check` | Check that Ollama, the model and every tool work |
| `ai --tools` | List the tools the AI can use |
| `ai /projection 1 year` | Money forecast table straight from Surplus, no AI involved |

**Inside a chat**

| Type | What it does |
|---|---|
| `/help` | These commands |
| `/reset` | Start a fresh conversation |
| `/paste` … `/end` | Paste many lines at once |
| `/compact` | Condense the conversation now (happens by itself at half full) |
| `/context` | How full the conversation is, and which tools are loaded |
| `/tools` | List tools |
| `/memory` | What Jarvis remembers about you |
| `/projection 6 months` | Forecast table. Also: `until dec 2027`, `no bonus`, `both`, `per person`, `by year` |
| `/exit` or Ctrl+D | Quit |

## 2. On / off

| Command | What it does |
|---|---|
| `ai on` / `ai off` / `ai toggle` / `ai status` | Everything: model, Jarvis, Elmer, Gisa. `off` frees the GPU for games |
| `jarvis on` / `off` / `status` | Jarvis's chat only (Elmer, Gisa, reminders keep running) |
| `elmer on` / `off` / `status` | Elmer only |
| add `--notify` | Desktop message too. Off stays off after a reboot |

## 3. Money (`finance`, talks to Surplus)

**Overview**

| Command | What it does |
|---|---|
| `finance` | This month at a glance: spending, budget, goals |
| `finance review` | Full rundown: balances, net worth, 3 months of spending, health checks, next steps |
| `finance spending [--month 2026-11] [--category food]` | Spending vs budget |
| `finance recent [--count 10]` | Latest logged spending |

**Logging spending**

| Command | What it does |
|---|---|
| `finance add 250 --item food --note "lunch" [--date 2026-11-24] [--by a\|b]` | Log one expense |
| `finance paid utilities, rent [--preview] [--date …]` | Log items at their budgeted amount |
| `finance undo` | Remove what Jarvis logged last |

**Pay, tax and 13th month**

| Command | What it does |
|---|---|
| `finance income` | Each person's real pay in Surplus: deductions, tax, take-home |
| `finance tax --who alex --salary 42000 --allowance 3000` | **Tax calculator**: payslip, 13th month tax, whole year. Nothing saved |
| `finance tax --salary 42000 [--allowance 3000] [--taxable-allowance …] [--thirteenth …] [--bonus 60000] [--freelance 20000] [--type employed\|self\|voluntary\|ofw\|kasambahay] [--minimum-wage yes]` | Same, for anyone (no `--who`) |
| `finance tax --who alex --salary 42000 --allowance 3000 --compare yes` | **Side by side**: Alex now, Alex what-if, Sam |
| `finance 13th --who alex --year 2027` | **13th month**: basic earned ÷ 12 |
| `finance 13th --salary 42000 --start 2027-03-16` | Prorated: started mid-year |
| `finance 13th --salary 30000 --end 2027-08-15` | Prorated: leaving mid-year |
| `finance 13th --who alex --raise "42000 from 2027-07"` | With a raise during the year (several: `"…; 45000 from 2027-11"`) |
| `… --unpaid 2 [--days 313]` | Unpaid days off at the daily rate (261 = 5-day week, 313 = 6-day) |
| `finance set-income sam salary 30000` | Change REAL pay in Surplus (salary/allowance/freelance per month; bonus/other per year) |
| `finance payslips [--month 2026-11] [--who sam]` | Actual pay from uploaded payslips vs expected |
| `finance payslip-salary sam` | Set Surplus's salary from the latest payslip |
| `finance statements [--month 2026-11]` | Bank/e-wallet statements: balances, spending not logged, waiting for review |

**Goals and affording things**

| Command | What it does |
|---|---|
| `finance goals` | List goals |
| `finance goal add\|change\|remove\|save` | Manage goals (`save` = money put in or taken out) |
| `finance afford --amount 40000 [--what ps5] [--month march]` | Yes/no on the normal budget |

**Forecast**

`finance forecast [--from 2027-01] [--to 2027-12] [--bonus yes|no|both] [--people yes] [--by month|year] [--no-image] [--planned "2027-03 15000 laptop for Sam; 2027-06 60000 Japan trip"]`

**Custom plans** (kept in Jarvis, shown on Surplus's Roadmap page)

| Command | What it does |
|---|---|
| `finance plan list` | All plans |
| `finance plan save <name> --items "monthly 20000 rent; 2027-03 15000 laptop"` | Make or replace a plan |
| `finance plan run <name>` / `finance plan breakdown <name>` | Show it / full month-by-month breakdown |
| `finance plan add <name> --items "…"` | Add items |
| `finance plan change <name> --items ps5 --month december [--amount 40000]` | Move or resize items (never remove + add) |
| `finance plan remove <name> --items "laptop; rent"` | Remove items |
| `finance plan delete <name>` | Delete the whole plan |
| `finance plan pay <name> --changes "Alex salary 42000; Alex allowance 3000"` | Pay used by the plan (Surplus unchanged) |
| `--changes "Sam 13th month 30000; Sam bonus 30000 in november"` | 13th month and other bonuses, kept separate |
| `--changes "Sam raise 5% every year" --starting june` | Raises from a month on |
| `--changes "Sam freelance +8000"` | Extra on top (`+`); a plain amount replaces |
| `--changes "Sam reset"` | Back to Surplus's figures for that person |
| `--preview yes` | On change/add/remove/pay: show before vs after, save nothing |
| `finance plan copy <name> --as <new>` / `rename <name> --as <new>` | Copy for A/B, or rename |
| `finance plan compare <A> --with <B>` | Side-by-side A/B |
| `finance plan afford <name> --amount 40000 [--what ps5] [--add yes]` | Earliest month it fits |
| `finance plan fit <name> [--keep …] [--apply yes]` | Move one-offs so no month runs short |
| `finance plan goals <name>` | Put unfinished Surplus goals into the plan |
| `finance plan aside <name> --how level\|per-item` | How the one-off set-aside is worked out |
| `finance plan split <name> --how equal\|income` | Split shared costs 50/50 or by take-home |
| `finance plan publish` | Send plans to Surplus now (also automatic) |

**Calculators, exports, charts**

| Command | What it does |
|---|---|
| `finance house --price 20000000 --age 41 [--who alex] [--down 20] [--rate 7] [--years 20] [--growth 4]` (or `--by 2037`) | **House**: cash, loan payment, income needed, monthly saving, gap from now |
| `finance mp2 --monthly 2000 [--lump 50000] [--years 5] [--rate 7.12] [--payout yearly] [--plan <name>]` | Pag-IBIG MP2 growth |
| `finance loan sss\|mpl\|housing\|car\|bank --amount 40000 [--months 24] [--rate …] [--plan <name>]` | Loan payments |
| `finance export spending\|statements\|payslips\|accounts\|budget\|all\|plan\|compare\|backup [--year 2026] [--format csv]` | Excel/CSV to ~/Documents/Jarvis Exports |
| `finance chart spending\|trend\|networth\|income [--month …] [--from … --to …]` | Charts as images |

**Surplus itself** (finance-planner, web on port 8787, Discord bot Fintra)

| Command | What it does |
|---|---|
| `systemctl --user status surplus` / `restart surplus` | The app and bot |
| `cd ~/Projects/finance-planner/bot && node passwords.js add <label>` | Save a bank statement PDF password (PC only, never in Discord) |
| Data: `~/SurplusData/store.json` (default) | Payslips/ and Statements/ drop folders sit next to it |

## 4. Calendar, reminders, to-dos (`planner`)

| Command | What it does |
|---|---|
| `planner` / `planner agenda --days 7` | Today / next 7 days |
| `planner event add "Dentist" fri 14:00 --remind 30` | Event with a reminder |
| `planner event add "Gym" mon 18:00 --repeat weekly` | Repeating (`weekly`, `yearly`…) |
| `planner event edit 12 --time 15:00` | Change an event |
| `planner remind "Call the bank" --in 2h` / `--at "dec 1 9am"` | Reminder |
| `planner todo add "Fix bug" --project habit-tracker --due tomorrow` | To-do |
| `planner todo list` / `todo done 12` / `todo rm 12` | Manage to-dos |
| `planner rm 12` | Delete anything by #id |
| `planner project add jarvis --path ~/Projects/project-jarvis` | Register a project |
| `planner project scan ~/Projects` | Register every git repo in a folder |
| `planner project status [--fetch]` | Git state of every project |
| `planner project update jarvis --install` | git pull + install.sh |
| `planner discord set <webhook-url>` / `discord test` / `discord off` | Reminders to Discord (your phone) |
| `planner google setup client_secret.json` / `google login\|sync\|status\|logout` | Google Calendar sync |

Dates: `2026-12-02`, `today`, `tomorrow`, `mon`…`sun`, `"next fri"`, `+3d`, `2w`, `"dec 2"`. Times: `14:00`, `9am`, `2:30pm`. Durations: `30m`, `2h`, `1h30m`, `3d`.

## 5. Habits (`habit`)

| Command | What it does |
|---|---|
| `habit` / `habit list` / `habit show gym` | Show habits |
| `habit add gym` / `habit add water --goal 8` | New habit (goal = check-ins for full green) |
| `habit done gym [-n 3] [--date 2026-11-20]` | Check in |
| `habit undo gym` / `habit rm gym` | Take one back / delete |

## 6. PC health (`syscheck`)

| Command | What it does |
|---|---|
| `syscheck` | Full health report |
| `syscheck updates` / `syscheck upgrade` | Pending updates / update (asks for password in a terminal) |
| `syscheck services` | Watched services |
| `syscheck service restart ollama` / `service logs ollama` | One service |
| `syscheck clean [--run]` | What can be cleaned / clean it |

Settings: `~/.config/jarvis/syscheck.json`

## 7. Library, files, web, research

| Command | What it does |
|---|---|
| `library search <words>` / `library read <id> [part]` | Search what you've gathered |
| `library add <url or file>` / `library add-download [name]` | Add a page, PDF or file |
| `library add-site <url> [--max 50] [--background]` | Save part of a site |
| `library ocr <id>` / `library index` / `library status` | Scanned PDFs / reindex now / what's indexed |
| `ai-files roots` | Folders the AI may read and change |
| `ai-files search\|list\|read …` | What the AI sees |
| `ai-files undo` / `ai-files changes` | Reverse / list the AI's file edits |
| `ai-web search <words>` / `ai-web read <url>` | Web, as the AI does it |
| `gisa-job find <words>` / `ask <citekey> <question>` | Search sources / ask one |
| `gisa-job analyse <file.pdf>` / `web <url>` | New source note (background) |
| `gisa-job brief <question>` / `deep <question>` | Answer from the knowledge pool |
| `gisa-job add <thought>` / `pool` / `pdfs` / `status` | Your note / pool / newest PDFs / jobs |

## 8. Data, models, setup

| Command | What it does |
|---|---|
| `jarvis data` | Every data file: what, size, last changed |
| `jarvis data open [memory\|elmer\|planner\|habits\|files]` | Open a folder or file |
| `ai-bench [--pull] [--cases 5] [--harness both] [model…]` | Test which model picks tools best (never runs tools) |
| `ai-bench --list` | Model shortlist |
| `./install.sh` (in the repo) | Reinstall everything after a pull |
| `STORAGE=/mnt/storage ./setup.sh` | First-time setup on a new PC |

**Where things are**

| What | Where |
|---|---|
| Jarvis's rules | `~/.config/assistant/instructions.md` |
| Model and harness settings | `~/.config/assistant/config.json` |
| Finance link settings | `~/.config/jarvis/finance.json` (set `dataFile` if Surplus keeps its data elsewhere) |
| Plans | `~/.local/share/jarvis/finance-plans.json` |
| Memory | `~/.local/share/assistant/` (Elmer: `…/personas/elmer/memory.md`) |
| Timers | `jarvis-reminders` (every minute), `jarvis-daily` (08:30), `jarvis-sync` (10 min), `jarvis-library` (15 min): `systemctl --user list-timers` |
| Containers | `docker ps` → jarvis-assistant, jarvis-ollama, jarvis-proxy |
| Bridge logs | `journalctl --user -u jarvis-bridge -n 50` |

## 9. Asking Jarvis well

- Name the plan: "in the 2027 Family Plan …".
- Say what's hypothetical: "what if Alex earned 42000 basic + 3000 allowance" → uses `finance_tax`, saves nothing.
- Say "preview" to see a plan change before keeping it.
- Name who: "Alex", "Sam". Changing one person never changes the other.
- If an answer looks wrong, ask it to "show the tool output" or run the command above yourself.
