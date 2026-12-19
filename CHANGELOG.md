# Changelog

Newest first. To update the PC: `cd ~/Projects/project-jarvis && git pull && ./install.sh`

## 2026-12-09

### Added: the Jarvis desktop app
- **`jarvis-app`** (app menu: **Jarvis**; the terminal one is now "Jarvis (terminal)"): chat with Jarvis or Elmer in a window, with tool tables shown as they are, chart images inline, the tools used shown as chips, a memory meter, New chat / Condense / Memory, power on/off and light/dark.
- **Tools view**: every tool as a form, grouped (Money, Plans & calculators, Calendar, Habits, PC…), with search. Runs straight away without the AI; changes still ask on the desktop.
- Same safety as the terminal: everything still runs inside the container (`ai --jsonl`, `ai --run-tool`, `ai --tools-json`), through the same allow-list, argument checks and bridge confirmations. The app listens on 127.0.0.1 only, on a random port, with a per-launch secret; images only from ~/Pictures/Jarvis.
- Own window when a Python with Qt WebEngine is found (system `pyside6` + `qt6-webengine`, or the Adobo suite's venv), else the browser.

### Fixed (later the same day)
- **"Prompt is longer than the context" on the first message**: a question that loads both the money and the plan tools (e.g. "compare … income … raise") came to ~14k tokens with the 12k context. Jarvis now keeps the tool list within the room left (always-on tools and the ones already used stay; the rest are the best fits for the question), and offers fewer tools when it has to retry. Setting: `reply_room` in config.json (default 2500 tokens).

### Added
- **House calculator** (`finance_house`, `finance house`): from a price and a year or age, the cash needed, the loan payment, the household income a bank needs and the income to live comfortably (Surplus budget grown with inflation, still saving 20%), the monthly saving for the cash, the gap from today's pay, and what a cheaper house, bigger down payment or longer loan changes.
- **Side-by-side pay** (`finance_tax compare=yes`): everyone's pay in Surplus next to the what-if (Alex now | Alex what-if | Sam): payslip lines, net pay, bonuses, freelance, take-home a year.
- **Tax calculator** (`finance_tax`, `finance tax`): any pay, saved in Surplus or not: the monthly payslip (SSS, PhilHealth, Pag-IBIG, withholding, net, semi-monthly), the 13th month and bonuses with the ₱90,000 tax-free ceiling and the tax on the rest, and the whole year. `who=` starts from someone's Surplus pay and changes only what you give.
- **13th month calculator** (`finance_13th`, `finance 13th`): basic earned in the year ÷ 12, prorated by workdays for a mid-year start or exit, salary changes (`--raise "42000 from 2027-07"`) and unpaid days; plus how much is tax-free.

### Fixed
- **Plan pay shows take-home per person**: `finance_plan_pay` (preview or saved) now lists each person's gross, SSS, PhilHealth, Pag-IBIG, income tax and regular payslip with the plan's pay, so "how much would Alex take home" has a real answer instead of a guess.
- **13th month follows a plan's salary**: changing someone's salary in a plan now moves their 13th month with it (it stayed at the old salary's amount).
- **A 13th month of ₱0 in a plan is flagged** so Jarvis asks instead of treating it as normal.
- Rules: what-if take-home comes from `finance_plan_pay preview=yes`, not `finance_income` (real pay only); changing one person's pay never touches the other's.

## 2026-12-08

### Added
- **Lean harness (off until you switch it on)**: `"tool_select": "top"` in `~/.config/assistant/config.json` offers each message only the ~8 tools that fit it (ranked by meaning with `nomic-embed-text`, falling back to word matching; "more tools" still loads others, and a real tool the model asks for is allowed), and `"rules_by_topic": true` loads the Money, Files and Research rules only when those tools are in use. A fresh finance request goes from ~8,900 to ~4,400 prompt tokens; the right tool was offered for all 31 benchmark requests. Compare with `ai-bench --harness both`.
- **Fix**: "move the PS5…" no longer loads the file-editing tools (their keywords are now file-specific).
- **`ai-bench`**: tests local models on 31 real Jarvis requests (finance, plans, goals, calendar, habits, PC) and reports which picks the right tool with the right details, and how fast, on this PC. Runs no tools, so nothing changes. `ai-bench --pull` fetches the shortlist (models that fit a 6 GB GPU + 16 GB RAM) and removes them afterwards; `--keep` keeps them.
- **Financial review** (`finance_review`): one rundown from Surplus' own figures: balances from the latest statements, net worth and its change, the last 3 months of spending vs budget and items that keep going over, statement spending not logged yet, health checks, goals, and what to do next in order with peso amounts.
- **Statements folder** (needs Surplus updated): files can go in your own subfolders (`Statements/GCash/`, `Statements/Maya/`…); a README.txt in the folder explains it.
- **Can I afford it** (`finance_afford`): a straight yes/no on the normal Surplus budget for a month you name, or the earliest month, after spending and goal saving, keeping the emergency fund; says why when not and what would make room, and offers to add it as a goal.
- **Goals from Jarvis**: `finance_goal_add`, `finance_goal_change`, `finance_goal_remove` (each asks first) and `finance_goal_save` (money put in or taken out). Changes show in Surplus straight away.
- **A/B testing of plans**: `finance_plan_copy`, `finance_plan_rename`, `finance_plan_compare` (both plans over the same months: take-home, costs, free to save, savings by the end, tightest month, each person's lowest month, months short, what's different, month by month, image).
- **Preview a change**: `preview=yes` on plan change/add/remove/pay shows before vs after and saves nothing.
- **When can we afford it** (`finance_plan_afford`): earliest month a purchase fits without anyone going below a minimum, up to 2 years past the plan; `add=yes` puts it in.
- **Pay growth in plans**: raises ("Sam raise 5%", "raise 3000", "every year") and extra side income ("freelance +8000") from a given month (`--starting`).
- **MP2 and loan calculators**: `finance_mp2` (7.12%, the 2025 dividend) and `finance_loan` (SSS salary loan 8%/24 months/1% fee, Pag-IBIG MPL 10.5%, Pag-IBIG housing promo 4.5%/5.75%, car or bank with add-on rates); either can go into a plan.
- **Exports and charts**: `finance_export` writes Excel (or CSV) of spending, statements, payslips, accounts and net worth, budget, plans and comparisons, plus a full Surplus backup, to ~/Documents/Jarvis Exports. `finance_chart` draws spending vs budget, monthly trend, net worth and income.
- **Change plan items in one step** (`finance_plan_change`, `finance plan change --items ps5 --month december [--amount 40000]`): moves items to another month and/or changes their amount. Finds items by words in their names and the plan by itself when the name is missing or wrong; refuses past or unclear months without changing anything. Replaces the remove-then-add steps the model often skipped, and Jarvis only says it's done when the tool confirms.

### Changed
- **Roadmap shows Jarvis' breakdown exactly**: each published plan now carries the same breakdown Jarvis gives when asked (pay used, every-month costs and total, one-offs by month and total, the set-aside table with its Total row, each person's part, and What this means), so Surplus' Roadmap page shows the identical figures and wording.

### Added (bank statements; needs Surplus updated too)
- **Statements**: Surplus reads bank and e-wallet statements (GCash, Maya, Maribank, GoTyme, any bank; PDF, CSV or screenshot; no AI) from Discord, `/statement` or `<SurplusData>/Statements`. It sets the linked account's balance, matches spending already logged, and asks before adding the rest. `finance_statements` reports each account's latest balance, unlogged spending waiting for review, transfers and pay. Statement passwords are saved on the PC only (`node passwords.js add <bank>` in finance-planner/bot), never in chat.

### Added (Roadmap; needs Surplus updated too)
- **Plans show in Surplus**: every custom plan is sent to Surplus' new Roadmap page (month-by-month set-aside, pot, free money, each person's part) after any plan change and every 10 minutes by jarvis-sync, so it follows pay changes. `finance plan publish` sends them now. Uses its own endpoint, so it never overwrites edits made on a phone.

### Added (payslips; needs Surplus updated too)
- **Payslips**: Surplus reads them (PDF text, or local OCR for photos and screenshots; no AI) from its Discord channel, `/payslip`, or the drop folder `<SurplusData>/Payslips` (a subfolder named after a person says whose it is). `finance_payslips` shows actual take-home per month vs what Surplus expects, with the reasons (overtime, absences, loans, contributions, tax) adding up to the difference, plus missing or unconfirmed payslips and tax withheld this year.
- `finance_payslip_salary`: when a payslip's basic pay differs from Surplus, Jarvis asks; on yes it sets the salary from the payslip (no amount from the model; desktop confirm).

### Fixed
- A tool given an argument it doesn't take now says so instead of quietly ignoring it (a plan name given to `finance_forecast` showed the Surplus forecast instead of the plan).
- Plan items separated by commas ("2027-01 1667 Bruno Mars, 2027-01 5861 PS5") are split into items; text that still holds several items is refused instead of saved as one.
- Jarvis changed real pay in Surplus with figures it made up (asked to split a plan equally). Tools can now require that their amounts were typed by the user (`"user_said"` in the tool JSON); `finance_set_income` does.
- Plan breakdowns said "Pay: as in Surplus" when only the 13th month / bonuses were changed.
- One-offs in a month already past are refused with a suggestion (Feb 2026 -> Feb 2027); `plan remove` takes "2026-02 valentine" for one month's item.
- **`finance set-income` didn't stick.** Surplus keeps the newer copy by `updatedAt`; Jarvis sent edits with the old stamp, so pay changes were ignored (expenses still synced because those lists are merged). Every save now carries a fresh stamp.
- Plan pay accepts the timing before the amount ("Sam bonus every quarter 20000").

### Added
- **Level set-aside** (`finance plan aside <plan> --how level`): instead of saving for each one-off in equal parts from the first month (front-loaded), each person's free money is kept as even as possible; bonuses go into the pot first and the pot never runs dry.
- **Fit a plan to each person's money** (`finance plan fit <plan> [--keep 5000] [--move "ps5; shark"] [--apply yes]`): moves flexible one-offs (goals, things for one person) to the earliest later month that keeps everyone above the minimum, least delay first; fixed-date items stay. When the year itself is too tight it says how much has to move past the plan's end.
- `finance plan goals <plan>`: Surplus' savings goals not yet in the plan become one-offs (what's still needed, in the goal's month, with its owner); goals due after the plan ends are listed, not added.
- `finance plan split <plan> --how equal|income`, and every couple breakdown now has an "Each person's part" table (costs, set-aside, free per month), also in the image.
- **13th month separate from other bonuses in plans.** `finance plan pay <plan> --changes "Sam 13th month 30000; Sam bonus 60000 a year, paid quarterly"`: the 13th month lands in December (one month's basic if not given), other bonuses on their own timing; Surplus taxes their sum. Plans saved with one bonus figure keep it as "other bonuses".
- **Custom financial plans, saved by name.** "Make a house plan: rent 25k a month from February, groceries 8k a month, furniture 40k in March" -> a projection from scratch: take-home from Surplus and only the costs you list (monthly and one-off); Surplus' budget and goals are left out, and Surplus is never changed. Add, change or remove items later, re-run for another period, list or delete plans (`finance plan save|run|list|remove|delete`). Shared costs split in proportion to take-home; "for <name>" for one person. Stored in `~/.local/share/jarvis/finance-plans.json`; images as `plan-<name>-latest.png`.
- **Set-aside and projected savings in the plan image.** Every plan image now ends with the set-aside table (set aside, one-offs paid, set-aside pot, free to save) and **Savings so far**, the running total of what's free to save; the breakdown table and image have the same column and a "Projected savings by …" line.
- **Plan breakdown and set-aside plan.** `finance_plan_breakdown` / `finance plan breakdown <name>`: every monthly cost, the one-offs in each month with totals, and how much to put aside each month so each one-off is paid from savings (pot by month, free to save, tightest month, emergency-fund target). The breakdown also shows the pay the plan uses and saves an image (`plan-<name>-breakdown-latest.png`) with the costs, the set-aside table and the advice. `finance_plan_add` adds to or changes an existing plan (Jarvis kept saying it couldn't).
- **Pay inside a plan.** `finance_plan_pay` / `finance plan pay <name> --changes "Alex salary 28000; Alex allowance 6000; Sam bonus 60000 every quarter; Sam freelance 20000"` changes the pay a plan uses, all at once, without touching Surplus; taxed by Surplus' rules. Bonuses can be paid quarterly, monthly, twice a year or in chosen months (the amount is per payout, or the year's total with "a year" / "in total"); otherwise the year's total in December. `<name> reset` goes back to Surplus' figures.
- **Custom projections with planned expenses.** Give Jarvis a list ("laptop 15k in March for Sam, Japan trip 60k in June") and the forecast gets a Planned column: `finance forecast --planned "2027-03 15000 laptop for Sam; 2027-06 60000 Japan trip"`. Shared items are split like other shared costs; "for <name>" puts one on that person. Month names ("March 2027") and "15k" work too. Items outside the period are listed as left out.
- **Change pay from Jarvis.** `finance_set_income` (`finance set-income <who> <field> <amount>`) changes salary, allowances, bonus, other income or freelance figures in Surplus, after you confirm on the desktop, and shows take-home before and after. The 13th month isn't changed with the salary; Jarvis says so.
- **Forecasts for a later period.** `finance forecast --from 2027-01 --to 2027-12`: rows start at `--from` and the running total starts at ₱0 there (before, the forecast always started this month, so a December bonus leaked into January's running total).

- **Jarvis can change your files** on the storage drive (Docker setups, projects, notes): `files_write`, `files_edit`, `files_mkdir`, `files_move`, `files_delete`, `files_undo`, `files_changes`. Only inside `"write"` in `~/.config/assistant/files.json` (`install.sh` adds the storage drive once). Everything is backed up first and can be undone; delete and move ask on the desktop. Hidden and secret files, Jarvis' own code and settings, and the model folder are refused. Elmer stays read-only.

### Fixed
- **Tables always shown in full.** Money tools (forecasts, plans, breakdowns, income, spending, goals) now print their tables and image path straight to the terminal, exactly as calculated; the model only adds a short comment. Before, the 4B model summarised the tables or left columns out. Tools opt in with `"show": true`.
- **Empty replies on plan questions.** The tool list alone had grown to ~23,000 characters (most of the 4B model's 12k context). Finance is now two groups, everyday money (`finance`) and plans and forecasts (`money_plans`), with shorter descriptions, and "plan" no longer loads the file tools: ~14,000 characters for a plan conversation. Any empty reply gets one retry, then a visible note instead of a blank line.
- **"The prompt is longer than the context length."** Big tool outputs (forecast and plan tables) the model already answered from are now cut to their first lines, and if the context still overflows Jarvis condenses the conversation and tries again instead of stopping with an error. With bonus=both, per-person tables go only into the image; plan and forecast text is capped at 6000 characters.
- **Pasting many lines** into Jarvis sends them as one message (before, each line became its own message, or the prompt only showed the last lines). Long pastes are confirmed with the line and character count and how they end. `/paste` takes any amount of text, ended by `/end`.
- Jarvis was changing Surplus pay (five desktop confirmations, wrong fields) when you adjusted a plan, then explaining the unchanged numbers. Plans now have their own pay; `finance_set_income` is only for your real Surplus pay; Jarvis reports tool errors instead of explaining them away, and only puts a cost on one person when you say so.
- Text that starts with `-` (Markdown lists, YAML) can be passed to tools as `key=value` arguments; only bare arguments are still checked.
- Jarvis no longer goes silent after a tool call: an empty reply gets one retry asking for an answer.
- The forecast says where the image file is instead of "opening it on the desktop", which Jarvis repeated as "saved to the desktop".

## 2026-11-29

### Added
- **Text recognition for scans (Pagbabasa).** `library ocr <id>` (Elmer: `library_ocr`) runs Pagbabasa's new OCR on a scanned library PDF in the background and re-indexes it. `install.sh` adds the `pagbabasa` command and Tesseract with English and Filipino.
- **"Add this to my library" for files.** `library add` downloads PDF, Word and Excel links into `Library/` (pages still become notes). Elmer's `library_add_download` copies the PDF you just downloaded (or one you name) from `~/Downloads`; Downloads only, and the original stays. From a terminal, `library add <file>` copies any document. Files with no readable text (scans) are flagged, with the command to recognise their text.
- **Library: whole sites, spreadsheets and slides.** `library add-site <url> [--max N]` saves a site's pages and PDFs into `Library/Sites/<site>/` (robots.txt, sitemap, ≥1 s per page, same site and folder only; Elmer runs it in the background with `library_add_site`). Excel (.xlsx), CSV/TSV and PowerPoint (.pptx) are indexed; spreadsheet rows become `Column: value` records.
- **Your research library: your own search index, instead of web search for Elmer.** You gather (Obsidian Web Clipper, PDFs and docs in `PARA Brain/Library`, `library add <url>`); the indexer (every 15 minutes) makes it searchable by words and meaning. Elmer uses `library_search` / `library_read`, saves links you give with `library_add`, and tells you what to gather when the library lacks something. Elmer no longer searches the web; it can still open a link you give (`web_read`). `jarvis data` shows the library and its index.
- **No more search loops.** Tools can cap their calls per reply (`max_per_reply`): web search 3, page reads 4, file searches 4. After the cap the model is told to answer with what it has. Without a web search key, results say so plainly, so the AI stops retrying.
- **Elmer tells decisions from requests**: "let's focus on dispatch" is saved as a decision and confirmed, not turned into a research run.
- **Gisa's knowledge pool, for Jarvis and Elmer.** Every source (PDF, web page, your own notes) becomes claims that are cross-referenced (supports / contradicts / related) and answered from: `research_brief`, `research_deep` (re-reads sources and grows the pool), `research_web` (save a page into the pool), `research_add` (your own knowledge), `research_pool`.
  - Elmer's market research: brief → web search on the gaps → save the best pages to the pool → deeper brief.
  - `install.sh` downloads `nomic-embed-text` (~270 MB) so Gisa finds claims by meaning.
- **Elmer (and Jarvis) can read your files and research online.**
  - Files: search, read, list, and save drafts in `AI Drafts/` in your main vault. Read-only everywhere else, limited to the folders in `~/.config/assistant/files.json` (vaults, projects, Documents, Isip; `install.sh` finds them). Secrets and hidden files are refused.
  - Web: search and read pages from the PC; private addresses are refused and pages are marked untrusted. Full web search needs a free Brave Search API key in `~/.config/assistant/web.json`; without it, Wikipedia only.
  - Elmer's rules: it reads files and researches itself instead of asking you to paste things.
  - `install.sh` now updates a rules file (Jarvis' or a persona's) when you haven't edited it, and keeps it when you have.
- **Three kinds of off switch.** `ai off` / `ai on` turn all the AI on or off: the model, Jarvis, Elmer, and Gisa analyses running in the background (this frees the GPU). `jarvis off` and `elmer off` switch one persona while the rest keeps running. `ai status` shows everything. The app menu entry is now **AI On/Off**.
  - `jarvis <question>` now asks Jarvis, like `ai`. Questions don't need quotes in zsh.
- **`jarvis data`**: lists every file Jarvis, Elmer and Gisa keep (memory, rules, planner, habits, Surplus, Gisa notes, Isip) with size and last change. `jarvis data open elmer` opens one in your editor; `jarvis data open` opens the folders.
- **Personas, starting with Elmer**, a chief of staff for your startup: `elmer` (or `ai @elmer …`).
  - Same model as Jarvis (no reload), but its own rules (`~/.config/assistant/personas/elmer/instructions.md`), its own memory, and only the planner, projects and research tools. Personal money, habits and the PC stay with Jarvis.
  - `ai --personas` lists them. A new persona is a folder in `personas/` with `persona.json` and `instructions.md`.
- **Gisa (research) tools** for Jarvis and Elmer, loaded when you mention papers, PDFs, sources or research:
  `research_find`, `research_ask` (answers from the paper with page numbers), `research_analyse` (background; a desktop message when the note is ready), `research_pdfs`, `research_status`. They run on the PC through the bridge (`gisa-job`).
  - `install.sh` searches your projects folder, home and storage drive for Gisa (the Adobo suite first, else the Gisa repo) and for the folder holding your source notes, installs the `gisa` command, and points Gisa at Jarvis' model and context size in `~/.gisa.json`, so the GPU holds one model.
  - A notes folder you already chose is kept. To pick another: `GISA_NOTES=/path ./install.sh`. Gisa also searches every Isip skill's notes folder.
- **The model is reachable on this PC at `127.0.0.1:11434`** (through the proxy container; the model container still has no internet), so Gisa, Isip and Sulat share it. A host Ollama on that port must stay off.

### Fixed
- Bridge argument rules now match the whole value (a trailing newline used to slip through).

- **`finance paid`**: logs bills and budget items as paid at their **budgeted** amount, for when you say "I paid all the utilities" without amounts.
  - It logs only what's still unpaid of each item's budget this month, so nothing is counted twice.
  - It accepts item names and groups: `utilities`, `subscriptions`, `housing`/`rent`, `insurance`, `bills` (all essentials), `all`.
  - `--preview` shows what it would log without saving.
- **`finance undo`**: removes what Jarvis logged last (one entry or one batch). It asks first.
- Jarvis no longer makes up an amount to log. With no amount, it uses `finance paid`.
- **`/projection`**: money forecast tables printed exactly as Surplus calculates them, with no AI rewriting the numbers.
  - In chat: `/projection 6 months`. In a terminal: `ai /projection 1 year`.
  - Periods: `6m`, `1 year`, `1.5 years`, `18 months`, `until dec 2027`, `to 2027-06`, `june`. "6 months" means this month plus the next 5.
  - Options: `no bonus`, `both` (with and without bonuses), `per person`, `by year`, `by month`.
  - The table stays in the chat, so you can ask follow-ups like "why is April low?".
- **`jarvis on/off`**: frees the GPU for games.
  - `jarvis off` stops the assistant and the model and frees about 5 GB of graphics memory. It stays off after a reboot until `jarvis on`.
  - `jarvis toggle` switches between on and off. `jarvis status` shows the state and GPU memory in use.
  - **Jarvis On/Off** in the app menu does the same with one click.
  - Reminders, Google sync and the desktop tiles keep working while Jarvis is off.

### Fixed
- **Stuck on qwen3:4b.** One failed download made the installer switch to qwen3:4b for good. Now:
  - Every update tries qwen3.5:4b again.
  - It keeps qwen3.5:4b if it's already downloaded and only the update check fails.
  - It deletes qwen3:4b once qwen3.5:4b works.
  - It updates the model server image, because new models need a newer Ollama.
  - It prints which model Jarvis uses.
- **Forecast image missing** ("Cannot find module '@resvg/resvg-js'"). Running `./install.sh` by hand used `~/Projects` instead of your storage drive, which linked Jarvis to an old finance-planner copy without its chart renderer. It now uses the folder the repo is in, the same as `setup.sh`.
- **Typing in the chat:** long lines wrapped wrongly and overwrote themselves, because readline counted the prompt's colour codes as characters.

### Changed
- When Jarvis is off, `ai` now says to run `jarvis on` instead of a Docker command.

## 2026-11-26

### Added
- **Calculator tool** (`calc`): Jarvis does all arithmetic exactly instead of in its head.
- **Forecast image**: a chart plus every table on one page, drawn with Surplus' own renderer. Saved to `~/Pictures/Jarvis` and opened.
- **Forecast per earner**: each person's take-home, share of spending, goal saving and what's left. Shared costs are split the way Surplus splits them.
- **With and without bonuses** side by side (`bonus=both`).

### Changed
- Forecasts go month by month with exact figures. Longer periods can be shown per year.

## 2026-11-25

### Added
- **Jarvis**, a local AI assistant (Ollama, qwen3.5:4b on the GPU) with plug-in tools.
- **Docker setup with allowlist-only internet.** Only the proxy can reach the internet, and only the sites in `docker/proxy/allowlist.txt`.
- **Bridge**: a fixed list of actions Jarvis can run on the PC. Risky ones ask first with a desktop dialog.
- **Planner**: events, reminders, to-dos and projects.
- **syscheck**: PC health, updates, services and cleanup.
- **Background timers**: reminders every minute, a morning agenda and health check at 08:30, and Google sync every 10 minutes.
- **Desktop tiles**: Jarvis Agenda and Jarvis PC Health.
- **Google Calendar** two-way sync and **Discord** reminders on your phone.
- **Finance link to Surplus**: summary, spending, goals, recent entries, logging spending, income and take-home after tax, and forecasts.
- **`setup.sh`**: one line installs the habit tracker, finance-planner and Jarvis.
- **`STORAGE` option**: the model, Docker images and code can go on another drive.

### Changed
- **Uses fewer tokens:** tool output is shortened before the model reads it, extra tools load only when needed, and long chats are summarised automatically.
- **Smarter installer:**
  - It reuses an existing finance-planner folder.
  - It finds Surplus' data file and links it in `finance.json`.
  - It adds `~/.local/bin` to PATH for zsh, bash and fish.

### Fixed
- Model download: the proxy no longer intercepts the model server's own connections to 0.0.0.0.
