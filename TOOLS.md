# Jarvis tools and commands

## In chat (`ai`)

| Command | What it does |
|---|---|
| `/projection 6 months` | Money forecast table straight from Surplus (`/projection help` for options) |
| `/reset` | Start a fresh conversation |
| `/compact` | Condense the conversation so far |
| `/context` | How full the conversation is, and which tools are loaded |
| `/tools` | List the tools |
| `/memory` | What Jarvis remembers about you |
| `/exit` | Quit (or Ctrl+D) |

## Tools the AI can use

Some tools are **always** loaded; the rest load **on demand**, when your message mentions their topic. "Asks first" means it needs your confirmation: a y/N prompt in the terminal or a dialog on the desktop.

### Core (always)
| Tool | What it does |
|---|---|
| `remember` | Saves a lasting fact about you (goal, preference, person) |
| `calc` | Exact arithmetic; Jarvis never does maths in its head |

### Habits (always): `habit`
| Tool | What it does | Command |
|---|---|---|
| `habit_status` | Every habit: today's check-ins, streaks, history | `habit json --weeks N` |
| `habit_check_in` | Log a habit ("went to the gym") | `habit done <name> -n <count>` |
| `habit_undo` | Remove a mistaken check-in | `habit undo <name>` |
| `habit_create` | Start tracking a new habit | `habit add <name> --goal N` |
| `habit_delete` | Delete a habit and its history (asks first) | `habit rm <name>` |

### Planner (always): `planner`
| Tool | What it does | Command |
|---|---|---|
| `agenda` | Events, reminders, due and overdue to-dos | `planner agenda --days 7` |
| `event_add` | Add an event (repeats, reminders, notes) | `planner event add "Dentist" fri 14:00 --remind 30` |
| `event_edit` | Move, rename or change an event | `planner event edit 12 --time 15:00` |
| `calendar_sync` | Sync with Google Calendar now | `planner google sync` |
| `reminder_add` | One-off pop-up reminder | `planner remind "Call bank" --in 2h` |
| `todo_add` | Add a to-do (due date, project, priority) | `planner todo add "Fix bug" --due tomorrow` |
| `todo_list` | Open to-dos with #ids | `planner todo list` |
| `todo_done` | Tick off a to-do | `planner todo done 12` |
| `item_delete` | Delete anything by #id (asks first) | `planner rm 12` |

### Finance (on demand): `finance`, reading from Surplus
Their tables and image paths are printed straight to the terminal (`"show": true`); Jarvis only comments. Two groups: `finance` (this month, spending, goals, income, logging) and `money_plans` (forecasts, custom plans, breakdowns, changing pay), each loaded only when your message is about it.
| Tool | What it does | Command |
|---|---|---|
| `finance_summary` | This month: spent vs budget, left per day, goals | `finance` |
| `finance_spending` | Spending per item or type for a month | `finance spending --category food` |
| `finance_goals` | Savings goals: on track, needed per month | `finance goals` |
| `finance_recent` | Latest spending entries | `finance recent` |
| `finance_add_expense` | Log spending when you give an amount ("spent 250 on lunch") | `finance add 250 --item food --note lunch` |
| `finance_paid` | Log bills or items as paid at their **budgeted** amount (only what's still unpaid this month) | `finance paid utilities, rent` · `--preview` |
| `finance_undo` | Remove what Jarvis logged last (asks first) | `finance undo` |
| `finance_income` | Income, SSS/PhilHealth/Pag-IBIG, tax, take-home per person | `finance income` |
| `finance_tax` | Tax/take-home calculator for any pay (payslip, 13th month tax, year) | `finance tax --who Alex --salary 42000 --allowance 3000` |
| `finance_13th` | 13th month, prorated (start/end mid-year, raises, unpaid days) | `finance 13th --who Alex --year 2027 --raise "42000 from 2027-07"` |
| `finance_payslips` | **Actual** pay from uploaded payslips vs what Surplus expects: why they differ (overtime, absences, loans, tax), missing / unconfirmed payslips, tax withheld this year | `finance payslips` · `--month 2026-11 --who sam` |
| `finance_payslip_salary` | Set the salary in Surplus from the latest payslip (no amount: it comes from the payslip; asks first) | `finance payslip-salary sam` |
| `finance_statements` | Bank / e-wallet **statements**: latest balance per account, money in and out, spending not logged yet (waiting for review), transfers, pay. Read-only; never asks for passwords | `finance statements` · `--month 2026-11` |
| `finance_review` | Full review: balances from statements, net worth, 3 months of spending vs budget, health checks, goals, and what to do next in order | `finance review` |
| `finance_afford` | Can I afford it on the normal Surplus budget: yes/no for a month, or the earliest month, and why | `finance afford --amount 40000 --what ps5 [--month march] [--for sam]` |
| `finance_goal_add` / `_change` / `_remove` / `_save` | Add, change or delete Surplus savings goals (asks first), or record money put in/taken out | `finance goal add --name "PS5" --target 40000 --date june` · `finance goal save japan --amount 2000` |
| `finance_export` | Excel (or CSV) of spending, statements, payslips, accounts, budget, plans, A/B comparisons; full backup as JSON. Saved in ~/Documents/Jarvis Exports | `finance export all --year 2026` · `--format csv` · `--charts yes` · `finance export backup` |
| `finance_chart` | Chart images: spending vs budget, monthly trend, net worth, income | `finance chart trend` · `finance chart networth` |
| `finance_forecast` | Month-by-month forecast per household and earner, plus an image | `finance forecast --from 2027-01 --to 2027-12 --bonus both --people yes` · with planned one-off costs: `--planned "2027-03 15000 laptop for Sam; 2027-06 60000 Japan trip"` |
| `finance_plan_save` | Make or change a saved **custom plan**: a projection from scratch (Surplus take-home + only the listed monthly and one-off costs); Surplus isn't changed | `finance plan save "House plan" --items "monthly 25000 rent from 2027-02; 2027-03 40000 furniture"` · `--mode replace` |
| `finance_plan_add` | Add items to a saved plan or change one (same name and month replaces it) | `finance plan save house --items "monthly 6000 groceries" --mode add` |
| `finance_plan_breakdown` | Costs by month, one-offs per month, and a set-aside plan (how much to save each month for the one-offs), tightest month, emergency-fund target | `finance plan breakdown house` |
| `finance_plan_pay` | Pay used in one plan only (salary, allowance, 13th month, other bonuses and their timing, freelance, other); Surplus unchanged | `finance plan pay house --changes "Sam salary 30000; Sam 13th month 30000; Sam bonus 60000 a year, paid quarterly; Sam freelance 20000"` |
| `finance_plan_run` | Show a saved plan again (another period, without bonuses …) | `finance plan run house --bonus no` |
| `finance_plan_list` | The saved plans | `finance plan list` |
| `finance_plan_change` | Move plan items to another month and/or change their amount, in one step (finds the plan by itself) | `finance plan change --items ps5 --month december` · `--amount 40000` · `--plan "2027 Family Plan"` |
| `finance_plan_copy` / `finance_plan_rename` | Copy a plan for A/B testing, or rename it | `finance plan copy "Family Plan" --as "Family Plan B"` |
| `finance_plan_compare` | A vs B over the same months: facts, what's different, month by month, image | `finance plan compare "Family Plan" --with "Family Plan B"` |
| `finance_plan_afford` | Earliest month a purchase fits without anyone going short (up to 2 years past the plan) | `finance plan afford "Family Plan" --amount 40000 --what ps5 [--add yes]` |
| `finance_mp2` | Pag-IBIG MP2 growth (7.12%, 2025 dividend), optional into a plan | `finance mp2 --monthly 2000 --years 5` |
| `finance_loan` | SSS salary, Pag-IBIG MPL/housing, car or bank loan: payment, interest, share of pay, schedule | `finance loan sss --amount 40000` · `--plan "Family Plan"` |
| | `--preview yes` on change/add/remove/pay shows before vs after without saving; `plan pay --starting june` and "raise 5% every year" project pay growth | |
| `finance_plan_remove` | Take items out of a plan by name | `finance plan remove house --items "laptop"` |
| `finance_plan_goals` | Add Surplus savings goals missing from a plan (one-offs: still needed, goal month, owner) | `finance plan goals house` |
| `finance_plan_aside` | Set-aside per item, or level (free money kept even, bonuses into the pot first) | `finance plan aside house --how level` |
| `finance_plan_fit` | Move flexible one-offs later so everyone keeps a minimum free; preview, then `--apply yes` | `finance plan fit house --keep 5000` |
| `finance_plan_split` | Shared costs split equally or by take-home; breakdown shows each person's part | `finance plan split house --how equal` |
| `finance_plan_delete` | Delete a plan (asks first) | `finance plan delete house` |
| `finance_set_income` | Change one pay figure in Surplus (asks first); shows take-home before/after | `finance set-income sam salary 30000` |

### Projects (on demand)
| Tool | What it does | Command |
|---|---|---|
| `project_list` | Projects with open to-do counts | `planner project list` |
| `project_show` | One project: folder, git state, to-dos | `planner project show <name>` |
| `project_add` | Register a project | `planner project add <name> --path <dir>` |
| `project_set_status` | Mark active, paused or done | `planner project set <name> --status paused` |
| `projects_git_status` | Uncommitted, unpushed or new commits across all repos | `planner project status --fetch` |
| `project_update` | `git pull` + re-run install.sh (asks first) | `planner project update <name> --install` |

### System (on demand): `syscheck`
| Tool | What it does | Command |
|---|---|---|
| `system_report` | Full health: disk, memory, temps, services, containers, errors | `syscheck` |
| `system_updates` | Pending package updates | `syscheck updates` |
| `system_upgrade` | Full system update (asks first, opens a terminal) | `syscheck upgrade` |
| `services_status` | Watched services running or not | `syscheck services` |
| `service_info` | Status or logs of one service | `syscheck service logs <name>` |
| `service_control` | Start, stop or restart a service (asks first) | `syscheck service restart <name>` |
| `cleanup_report` | Space used by package cache, orphans, logs | `syscheck clean` |
| `cleanup_run` | Clean them (asks first, opens a terminal) | `syscheck clean --run` |

## Terminal commands on the PC

| Command | What it does |
|---|---|
| `ai` | Chat with Jarvis; `ai <question>` for one answer |
| `ai /projection 1 year` | Forecast table without opening the chat |
| `ai --check` | Check the model, tools and the bridge |
| `ai --tools` | List the tools |
| `ai off` / `on` / `toggle` / `status` | All AI: stops the model, Jarvis, Elmer and Gisa (frees the GPU), or brings them back |
| `jarvis off` / `on` / `status` | Jarvis' chat only; the rest keeps running |
| `elmer off` / `on` / `status` | Elmer only |
| `jarvis data` / `data open [name]` | Where your memories and data live (size, last change); open a file or the folders |
| `planner discord set <url>` / `test` / `off` | Reminders on your phone through Discord |
| `planner google setup <file>` / `login` / `sync` / `status` / `logout` | Google Calendar two-way sync |
| `planner project scan ~/Projects` | Register every git repo in a folder |

## Research (on demand): Gisa, through `gisa-job`
Loaded when you mention papers, PDFs, sources, studies or research. Also available to Elmer.
| Tool | What it does | Command |
|---|---|---|
| `research_brief` | Answer from the knowledge pool (claims from papers, web pages, your notes; agreements, contradictions, gaps), saved as a note | `gisa-job brief "who competes in bus dispatch?"` |
| `research_deep` | Re-read the best sources, grow the pool, then a saved brief (background) | `gisa-job deep "…"` |
| `research_web` | Save a web page into the pool (background) | `gisa-job web https://…` |
| `research_add` | Add your own fact or insight to the pool | `gisa-job add "Operators pay drivers per trip"` |
| `research_pool` | What's in the pool | `gisa-job pool` |
| `research_find` | Search your source notes; gives citekeys | `gisa-job find transit frequency` |
| `research_ask` | Answer from one source, with page numbers (up to a few minutes) | `gisa-job ask smith2020transit "what did they measure?"` |
| `research_analyse` | Read a PDF and write its source note, in the background | `gisa-job analyse ~/Downloads/paper.pdf` |
| `research_pdfs` | Newest PDFs in Downloads, Documents and ~/Gisa | `gisa-job pdfs` |
| `research_status` | The last analyses and how they ended | `gisa-job status` |

## Files (on demand): `ai-files`, read-only
Loaded when you mention files, notes, documents, a vault, drafts or a plan. The AI reads only the folders in `~/.config/assistant/files.json` (your Obsidian vaults, projects, Documents and Isip home, found by `install.sh`; edit with `jarvis data open files`). Hidden files (`.env`, `.git`, `.ssh`) and anything that looks like a secret are always refused.
| Tool | What it does | Command |
|---|---|---|
| `files_search` | Find files by name or content, newest first | `ai-files search bus dispatching` |
| `files_read` | Read a file's text in parts of ~6000 characters (a file name alone is found) | `ai-files read "Bus Dispatching Tool.md"` |
| `files_list` | What's in a folder | `ai-files list ~/Vaults` |
| `files_save_draft` | Save a draft as a new note in the drafts folder (never overwrites) | `ai-files save "Title" "text"` |
| `files_roots` | Which folders it may read and change, where drafts go | `ai-files roots` |

## Changing files (on demand, Jarvis only): `ai-files`
Loaded when you mention a file, folder, Docker, compose, YAML, config, edit, rename, delete or undo. Only inside the `"write"` folders in `~/.config/assistant/files.json` (`install.sh` adds your storage drive once). Never: hidden files (`.env`, `.git`), secret-looking files, Jarvis' own repo, rules and settings, the model folder (`"protect"`). Every change is backed up to `~/.local/share/assistant/file-backups` first. Files that Docker or root own can't be changed; Jarvis says so with the `chown` command.
| Tool | What it does | Command |
|---|---|---|
| `files_write` | New text file; `overwrite` or `append` an existing one | `ai-files write /mnt/storage/x.md "text" [new\|overwrite\|append]` |
| `files_edit` | Replace one exact piece of text (whitespace-tolerant) | `ai-files edit <file> "old" "new"` |
| `files_mkdir` | Make a folder | `ai-files mkdir <folder>` |
| `files_move` | Move or rename; never replaces (asks first) | `ai-files move <from> <to>` |
| `files_delete` | Delete into the backups (asks first) | `ai-files delete <path>` |
| `files_undo` | Reverse the last change; again to go further back | `ai-files undo` |
| `files_changes` | The last changes | `ai-files changes` |

## Library (on demand): `library`, your own search index
You gather the material; the library makes it searchable. It indexes your Library folder (`PARA Brain/Library`) and every vault's `Clippings/` folder (where the Obsidian Web Clipper saves): Markdown, text, HTML, Word, PowerPoint, Excel, CSV and PDF (scanned PDFs: `library ocr <id>` runs Pagbabasa's text recognition). Spreadsheet rows are indexed as `Column: value` records. A timer indexes new and changed files every 15 minutes; search works by words and by meaning (`nomic-embed-text`). Only `library add` and `add-site` go online, for the sites you name. Sites that block programs (LTFRB, for example) are reported, not worked around: clip those with the Web Clipper. Settings: `~/.config/assistant/library.json`.
| Tool | What it does | Command |
|---|---|---|
| `library_search` | Best passages from your library, grouped by document, with #ids | `library search dispatch vendor pricing` |
| `library_read` | A document's text by #id, in parts (PDFs too) | `library read 12` |
| `library_ocr` | Recognise the text of a scanned library PDF with Pagbabasa (background), so it becomes searchable | `library ocr 12` |
| `library_add` | Save a link: a page becomes a note in `Library/Web/`; a PDF/Word/Excel link is downloaded into `Library/`. From a terminal it also takes a file (copied, the original stays) | `library add https://…/report.pdf` · `library add ~/file.docx` |
| `library_add_download` | Copy the newest PDF/document in `~/Downloads` (or the one matching a name) into `Library/` | `library add-download` · `library add-download LTFRB` |
| `library_add_site` | Save up to N pages (and PDFs) of one site into `Library/Sites/<site>/`, in the background; follows robots.txt, ≥1 s between pages, stays on that site and below the address | `library add-site https://vendor.com/products/ --max 100` |
| `library_status` | Documents, folders, latest additions | `library status` |

When the library has nothing on a question, Elmer says so and tells you what to gather.

## Links (on demand): open a page you give
`web_read` reads one link's text (private addresses refused, marked untrusted). Elmer has this, but not web search.

## Web search (on demand, Jarvis only): `ai-web`
Loaded when you mention the web, markets, competitors, companies, prices or news. It runs on the PC; the containers stay offline. Addresses on the PC or your home network are refused, and pages are marked as untrusted. Search uses the **Brave Search API**: get a free key at brave.com/search/api and save it with `echo '{"brave_api_key": "KEY"}' > ~/.config/assistant/web.json`. Without a key it searches Wikipedia only.
| Tool | What it does | Command |
|---|---|---|
| `web_search` | Titles, links and snippets | `ai-web search bus dispatch software` |
| `web_read` | A page's readable text, in parts | `ai-web read https://…` |

## Personas
| Command | Who | Tools |
|---|---|---|
| `ai` | Jarvis: personal life, money, habits, the PC | all |
| `elmer` (= `ai @elmer`) | Elmer: chief of staff for your startup | planner, projects, research, files, your library, links you give (no web search) |

`ai --personas` lists them. Each has its own rules (`~/.config/assistant/personas/<name>/instructions.md`) and memory.

## Background jobs

| Timer | When | Does |
|---|---|---|
| `jarvis-reminders` | Every minute | Sends due reminders (desktop and Discord) |
| `jarvis-daily` | 08:30 | Morning agenda and PC health check |
| `jarvis-sync` | Every 10 minutes | Two-way Google Calendar sync |
| `jarvis-bridge` | Always on | Runs the fixed list of approved actions for the container |
