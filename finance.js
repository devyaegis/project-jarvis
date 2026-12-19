#!/usr/bin/env node
// finance - Jarvis' link to Surplus (your finance-planner app).
//
//   finance                         this month at a glance (spending, budget, goals) · finance review   full review and what to do next
//   finance spending [--month 2026-11] [--category food]
//   finance goals · finance goal add|change|remove|save · finance afford --amount 40000 [--what ps5] [--month march]   (normal budget)
//   finance recent [--count 10]
//   finance income                  income, deductions and take-home per person
//   finance tax [--who alex] --salary 42000 [--allowance 3000] [--bonus 60000] [--compare yes]   tax/take-home calculator
//   finance 13th [--who alex] [--salary 42000] [--start 2027-03-16] [--end …] [--raise "45000 from 2027-09"] [--unpaid 2]
//   finance forecast [--from 2027-01] [--to 2027-12] [--bonus yes|no|both] [--people yes] [--by month|year] [--no-image]
//                    [--planned "2027-03 15000 laptop for Sam; 2027-06 60000 Japan trip"]   one-off costs you plan
//   finance payslips [--month 2026-11] [--who sam]   actual pay from uploaded payslips vs what Surplus expects
//   finance payslip-salary sam    set the salary in Surplus from the latest payslip
//   finance statements [--month 2026-11]   bank/e-wallet statements: balances, spending not logged, waiting for review
//   finance set-income sam salary 30000   change pay in Surplus (salary, allowance, freelance: per month; bonus, other: per year)
//   finance plan publish           send the plans to Surplus' Roadmap page (also done after every change)
//   finance plan list|save|run|remove|delete <name> [--items "monthly 20000 rent; 2027-03 15000 laptop"]   custom plans; plan change --items ps5 --month december [--amount 40000]
//   finance plan copy|rename <name> --as <new> · plan compare <A> --with <B> · plan afford <name> --amount 40000 [--what ps5] [--add yes]
//   finance plan pay <name> --changes "sam raise 5% every year" [--starting june] · --preview yes on change/add/remove/pay
//   finance house --price 20000000 --age 41 [--who alex] | --by 2037   income and cash a house needs
//   finance mp2 --monthly 2000 [--years 5] · finance loan sss|mpl|housing|car|bank --amount 40000 [--months 24] [--plan <name>]
//   finance export spending|statements|payslips|accounts|budget|all|plan|compare|backup [--year 2026] [--format csv] [--charts yes]
//   finance chart spending|trend|networth|income [--month 2026-11] [--from 2026-01 --to 2026-12]
//   finance add 250 --item food --note "lunch"   [--date 2026-11-24] [--by a|b]
//   finance paid utilities, rent [--preview] [--date 2026-11-24]   log items at their budgeted amount
//   finance undo                    remove what Jarvis logged last
//
// It loads Surplus' own engine (finance-planner/js) so every number matches the app,
// and talks to the running Surplus app on this PC through its private API (the same
// one the website uses). Reading still works when the app is off (straight from its
// data file); logging spending needs the app running, so nothing is ever overwritten.
//
// Settings (optional): ~/.config/jarvis/finance.json
//   { "dir": "~/Projects/finance-planner", "url": "http://127.0.0.1:8787",
//     "dataFile": "~/SurplusData/store.json", "key": "<only if not in the data file>" }
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const https = require('https');

const HOME = os.homedir();
const expand = p => (p && p.startsWith('~') ? path.join(HOME, p.slice(1)) : p);
const CONF_FILE = path.join(process.env.XDG_CONFIG_HOME || path.join(HOME, '.config'), 'jarvis', 'finance.json');

function die(msg) { if (die.throws) throw new Error(msg); console.error(`finance: ${msg}`); process.exit(1); }

let conf = {};
try { conf = JSON.parse(fs.readFileSync(CONF_FILE, 'utf8')); } catch (_) { /* defaults */ }
const DIR = expand(process.env.FINANCE_DIR || conf.dir || '~/Projects/finance-planner');
// Same order Surplus itself uses: an older install keeps its data inside bot/data/
const LEGACY = path.join(DIR, 'bot', 'data', 'store.json');
const DATA = expand(conf.dataFile || (fs.existsSync(LEGACY) ? LEGACY : '~/SurplusData/store.json'));
const BASE = (conf.url || 'http://127.0.0.1:8787').replace(/\/+$/, '');

let FP;
try { FP = require(path.join(DIR, 'bot', 'lib', 'engine.js')); }
catch (_) { die(`can't find the Surplus app at ${DIR}. Set "dir" in ${CONF_FILE}.`); }

// ---------- talking to Surplus ----------

function readDataFile() {
  try { return JSON.parse(fs.readFileSync(DATA, 'utf8')); }
  catch (_) { return null; }
}

function apiKey() {
  if (conf.key) return conf.key;
  const raw = readDataFile();
  return raw && raw.meta && raw.meta.appKey;
}

function request(method, p, body) {
  // Surplus keeps whichever copy is newer (updatedAt); an edit sent with the old stamp is ignored.
  if (method === 'PUT' && p === '/api/state' && body) body.updatedAt = new Date().toISOString();
  return new Promise((resolve, reject) => {
    const u = new URL(BASE + p);
    const lib = u.protocol === 'https:' ? https : http;
    const data = body ? Buffer.from(JSON.stringify(body)) : null;
    const req = lib.request(u, {
      method,
      timeout: 20000,
      headers: Object.assign({ Authorization: `Bearer ${apiKey() || ''}`, Accept: 'application/json' },
        data ? { 'Content-Type': 'application/json', 'Content-Length': data.length } : {})
    }, res => {
      let buf = '';
      res.on('data', c => (buf += c));
      res.on('end', () => {
        if (res.statusCode === 401) return reject(new Error('Surplus refused the key. Check "key" in ' + CONF_FILE));
        if (res.statusCode >= 400) return reject(new Error(`Surplus answered ${res.statusCode}: ${buf.slice(0, 200)}`));
        try { resolve(buf ? JSON.parse(buf) : {}); } catch (e) { reject(e); }
      });
    });
    req.on('timeout', () => req.destroy(new Error('Surplus took too long to answer')));
    req.on('error', reject);
    if (data) req.write(data);
    req.end();
  });
}

const offlineError = e => e && /ECONNREFUSED|ENOTFOUND|EHOSTUNREACH|ECONNRESET/.test(String(e.code || e.message));

// state, plus whether it came live from the app or from the data file
async function getState() {
  try {
    return { state: FP.normalize(await request('GET', '/api/state')), live: true };
  } catch (e) {
    if (!offlineError(e)) throw e;
    const raw = readDataFile();
    if (!raw || !raw.state) die(`Surplus isn't running and there's no data at ${DATA}. Set it up first (finance-planner/docs/LINUX.md).`);
    return { state: FP.normalize(raw.state), live: false };
  }
}

// ---------- helpers ----------

const today = () => FP.localParts(new Date()).date;
const money = (s, x) => FP.money(x, (s.profile && s.profile.jurisdiction) || 'PH', 0);
const pct = x => (isFinite(x) ? `${Math.round(x * 100)}%` : 'over');
const monthName = m => new Date(`${m}-15T12:00:00`).toLocaleDateString('en', { month: 'long', year: 'numeric' });

function args(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const v = argv[i + 1];
      if (v === undefined || v.startsWith('--')) out[a.slice(2)] = true; else { out[a.slice(2)] = v; i++; }
    } else out._.push(a);
  }
  return out;
}

function findItem(s, text) {
  if (!text || !text.trim()) return null;
  const q = text.trim().toLowerCase();
  const e = s.expenses.find(x => x.name.toLowerCase() === q) || s.expenses.find(x => x.name.toLowerCase().includes(q));
  return e ? e.id : ((FP.categorize(text, s.expenses) || {}).id || null);
}

// ---------- commands ----------

async function summary(a) {
  const { state: s, live } = await getState();
  const m = FP.monthSummary(s, a.month || today().slice(0, 7), today());
  const status = { good: 'on track', warning: 'spending faster than planned', critical: 'over budget' }[m.status];
  const lines = [`${monthName(m.month)}: spent ${money(s, m.spent)} of ${money(s, m.target)} (${pct(m.target ? m.spent / m.target : 0)}), ${status}.`];
  if (m.daysLeft) lines.push(`${money(s, Math.max(0, m.left))} left for ${m.daysLeft} day(s), about ${money(s, m.perDayLeft)} a day.`);
  const top = m.items.filter(x => x.spent > 0).sort((x, y) => y.spent - x.spent).slice(0, 5);
  if (top.length) lines.push('Biggest: ' + top.map(x => `${x.name} ${money(s, x.spent)}${x.target ? '/' + money(s, x.target) : ''}`).join(', ') + '.');
  const over = m.items.filter(x => x.target && x.spent > x.target);
  if (over.length) lines.push('Over budget: ' + over.map(x => `${x.name} (+${money(s, x.spent - x.target)})`).join(', ') + '.');
  const g = FP.goalsSummary(s, FP.buildPlan(s), today());
  if (g.goals.length) lines.push(`Goals: ${money(s, g.saved)} saved of ${money(s, g.target)}; ${g.goals.filter(x => !x.done && !x.onTrack).length} behind.`);
  if (!live) lines.push('(Surplus is not running, so this is from its last saved data.)');
  console.log(lines.join('\n'));
}

async function spending(a) {
  const { state: s } = await getState();
  const m = FP.monthSummary(s, a.month || today().slice(0, 7), today());
  let items = m.items;
  if (a.category) {
    const q = a.category.toLowerCase();
    items = items.filter(x => x.name.toLowerCase().includes(q) || String(x.type).toLowerCase() === q);
    if (!items.length) die(`no budget item matching "${a.category}". Items: ${m.items.map(x => x.name).join(', ')}`);
  }
  console.log(`${monthName(m.month)} spending by item:`);
  for (const x of items.sort((p, q) => q.spent - p.spent)) {
    console.log(`  ${x.name}: ${money(s, x.spent)}${x.target ? ` of ${money(s, x.target)} (${pct(x.pct)})` : ''}${x.count ? `, ${x.count} entr${x.count === 1 ? 'y' : 'ies'}` : ''}`);
  }
  console.log(`Total: ${money(s, m.spent)} of ${money(s, m.target)}.`);
}

async function goals() {
  const { state: s } = await getState();
  const g = FP.goalsSummary(s, FP.buildPlan(s), today());
  if (!g.goals.length) return console.log('No savings goals yet.');
  for (const x of g.goals) {
    const state = x.done ? 'done' : x.onTrack ? 'on track' : x.overdue ? 'past its date' : `short by ${money(s, x.shortBy)}/month`;
    const when = x.projectedMonth && !x.done ? `, reached around ${monthName(x.projectedMonth)}` : '';
    console.log(`  ${x.name}: ${money(s, x.saved)} of ${money(s, x.target)} (${pct(x.pct)}), ${state}${x.requiredMonthly ? `, needs ${money(s, x.requiredMonthly)}/month` : ''}${when}`);
  }
}

// Each month's money left per person on the normal Surplus budget, from this month on: take-home,
// minus their share of the budget, minus the saving each goal needs. Same rules as finance forecast.
function budgetMonths(s, n) {
  const now = today(), thisMonth = now.slice(0, 7);
  const plan = FP.buildPlan(s);
  const inc = incomeSplit(plan);
  const couple = inc.length > 1;
  const who = couple ? FP.whoPays(s, plan) : null;
  const ratio = who ? who.members.map(x => x.ratio) : [1];
  const share = owner => (!couple ? [1] : owner === 'a' ? [1, 0] : owner === 'b' ? [0, 1] : ratio);
  const items = FP.targets(s);
  const budget = items.reduce((x, i) => x + i.target, 0);
  const spendShare = inc.map((_, k) => (budget ? items.reduce((x, i) => x + i.target * share(i.owner)[k], 0) / budget : ratio[k]));
  const m = FP.monthSummary(s, thisMonth, now);
  const goals = FP.goalsSummary(s, plan, now).goals.filter(g => !g.done && g.requiredMonthly > 0)
    .map(g => Object.assign(g, { owner: ((s.goals || []).find(x => x.id === g.id) || {}).owner || 'joint' }));
  const rows = [];
  for (let i = 0; i < n; i++) {
    const month = FP.addMonths(now, i);
    const spendAll = i === 0 ? Math.max(m.target, m.spent) : budget;
    rows.push({ month, left: inc.map((e, k) => Math.round(e.regular + (month.endsWith('-12') ? e.bonus : 0)) - Math.round(spendAll * spendShare[k]) -
      Math.round(goals.reduce((x, g) => x + (i < g.monthsLeft ? g.requiredMonthly * share(g.owner)[k] : 0), 0))) });
  }
  return { plan, inc, couple, ratio, share, rows, goals, budget };
}

// "Can I afford it?" on the normal Surplus budget (not a saved plan): the earliest month the money
// left after spending and goal saving covers it, from monthly leftovers alone and also using savings
// beyond the emergency fund and goal money. Never touches Surplus.
async function afford(a) {
  const { state: s, live } = await getState();
  const amount = numArg(a.amount != null ? a.amount : a._[1], 'the amount');
  if (!(amount > 0)) die('usage: finance afford --amount 40000 [--what "PS5"] [--month march] [--for sam] [--keep 5000]');
  const what = a.what && a.what !== true ? String(a.what).slice(0, 80) : 'it';
  const keep = numArg(a.keep, '--keep') || 0;
  const N = 37, AHEAD = 12;   // buy within 3 years; check the 12 months after the purchase
  const B = budgetMonths(s, N + AHEAD);
  const names = B.inc.map(e => e.name);
  let owner = 'joint';
  if (a.for && a.for !== true && !/^(both|us|joint|shared)$/i.test(a.for)) {
    const i = whoIndex(s, a.for);
    if (i < 0) die(`no one called "${a.for}" (names in Surplus: ${names.join(', ')})`);
    if (B.couple) owner = i ? 'b' : 'a';
  }
  const sh = B.share(owner);
  const want = a.month && a.month !== true ? looseMonth(a.month) : null;
  if (a.month && a.month !== true && !want) die(`"${a.month}" isn't a month (try 2027-03 or March)`);
  const wantIdx = want ? B.rows.findIndex(r => r.month === want) : -1;
  if (want && wantIdx < 0) die(`${monthName(want)} is ${want < B.rows[0].month ? 'in the past' : 'more than 3 years away'}`);

  const goalSaved = (s.goals || []).reduce((x, g) => x + FP.savedFor(s, g), 0);
  const cash = Math.max(0, +B.plan.balances.cash || 0), ef = Math.max(0, +B.plan.efTarget || 0);
  const spare = Math.max(0, Math.round(cash - ef - goalSaved));
  // run[k][j]: person k's money left from this month through month j, plus their part of the spare savings.
  const runs = start => B.inc.map((_, k) => { let t = start * (B.couple ? B.ratio[k] : 1); return B.rows.map(r => (t += r.left[k])); });
  const fits = (idx, start) => { const run = runs(start); return B.inc.every((_, k) => !sh[k] || run[k].slice(idx, idx + AHEAD + 1).every(v => v - amount * sh[k] >= keep)); };
  const earliest = start => { for (let i = 0; i < N; i++) if (fits(i, start)) return i; return -1; };
  const e1 = earliest(0), e2 = spare > 0 ? earliest(spare) : e1;
  const at = i => monthName(B.rows[i].month);
  const m = x => money(s, x);
  const whose = owner === 'joint' ? (B.couple ? ' (shared: ' + names.map((n, k) => `${n} ${m(amount * sh[k])}`).join(', ') + ')' : '') : ` (${names[owner === 'b' ? 1 : 0]} alone)`;
  const leftNow = B.rows[Math.min(1, N - 1)].left.reduce((x, v) => x + v, 0);

  console.log(`Can you afford ${what} for ${m(amount)}${whose}? On your Surplus budget, after spending and the saving your goals need${keep ? `, keeping ${m(keep)} each` : ''}:`);
  if (want) {
    const ok1 = fits(wantIdx, 0), ok2 = fits(wantIdx, spare);
    console.log(ok1 ? `Yes, in ${monthName(want)}: what's left each month covers it by then.`
      : ok2 ? `Yes, in ${monthName(want)}, but only by using ${m(spare)} of savings beyond your emergency fund and goal money; from monthly leftovers alone the earliest is ${e1 >= 0 ? at(e1) : 'more than 3 years away'}.`
        : `Not in ${monthName(want)}. Earliest: ${e2 >= 0 ? at(e2) + (spare > 0 && e2 < e1 ? ' using spare savings' : '') : 'not within 3 years'}${e1 >= 0 && e1 !== e2 ? `; ${at(e1)} from monthly leftovers alone` : ''}.`);
  } else {
    console.log(e1 === 0 ? 'Yes, this month, from what\'s left this month.'
      : e2 === 0 && spare > 0 ? `Yes, now, by using savings beyond your emergency fund and goal money (${m(spare)} spare). From monthly leftovers alone: ${e1 >= 0 ? at(e1) : 'not within 3 years'}.`
        : e1 >= 0 ? `Earliest: ${at(e1)} from monthly leftovers${e2 >= 0 && e2 < e1 ? `; ${at(e2)} using spare savings (${m(spare)})` : ''}.`
          : e2 >= 0 ? `Earliest: ${at(e2)}, using spare savings (${m(spare)}); monthly leftovers alone don't get there within 3 years.` : 'Not within the next 3 years on the current budget.');
  }
  const idx = want && fits(wantIdx, 0) ? wantIdx : e1;
  // Does the budget run out even without the purchase?
  const base = runs(0), outs = B.inc.map((_, k) => base[k].findIndex(v => v < keep)).filter((x, k) => sh[k] && x >= 0);
  if (outs.length && idx !== (want ? wantIdx : 0)) {
    const first = Math.min(...outs);
    const who = B.couple ? ` for ${B.inc.map((e, k) => (sh[k] && base[k][first] < keep ? e.name : null)).filter(Boolean).join(' and ')}` : '';
    const short = B.rows[Math.min(1, N - 1)].left.reduce((x, v) => x + v, 0);
    console.log(`Why ${idx < 0 ? "not" : "it takes this long"}: even without it, the money left runs out${who} in ${at(first)}` + (short < 0 ? `; outside December, spending plus goal saving is ${m(-short)} a month more than take-home.` : '.') +
      ' To make room: push a goal\'s date later or lower its target, trim the budget, or raise income. Ask for a forecast to see it month by month.');
  }
  console.log('\nThe figures:');
  console.log(`  Left each month after spending and goal saving: about ${m(leftNow)}${B.couple ? ' (' + names.map((n, k) => `${n} ${m(B.rows[Math.min(1, N - 1)].left[k])}`).join(', ') + ')' : ''}; December adds the 13th month and bonuses.`);
  if (idx >= 0) {
    const tot = B.rows.slice(0, idx + 1).reduce((x, r) => x + r.left.reduce((y, v) => y + v, 0), 0);
    console.log(`  By ${at(idx)} that adds up to ${m(tot)}; after ${what} ${m(tot - amount)} is left.`);
  }
  console.log(`  Emergency fund: ${m(cash)} in cash accounts against a ${m(ef)} target${cash >= ef ? '' : ` (${m(ef - cash)} short)`}; money already in goals: ${m(goalSaved)}. Neither is used unless it says "spare savings".`);
  if (cash < ef && idx >= 0) console.log(`  The emergency fund is ${m(ef - cash)} short of its ${(s.settings && s.settings.emergencyMonths) || 6}-month target; Surplus' plan tops that up before extras, so it's safer to buy after it's full.`);
  if (B.goals.length) console.log(`  Your goals keep their monthly saving: ${B.goals.map(g => `${g.name} ${m(g.requiredMonthly)}`).join(', ')}.`);
  const target = idx > 0 ? B.rows[idx].month : null;   // affordable now: nothing to save up for
  if (target) {
    const months = Math.max(1, FP.monthsUntil(today(), target) + 1);
    console.log(`\nTo save for it, Jarvis can add it to Surplus as a goal: ${m(amount)} by ${monthName(target)}, about ${m(Math.ceil(amount / months / 10) * 10)} a month.`);
  }
  if (!live) console.log('Surplus is not running, so this is from its last saved data.');
}

// A full review with next steps, built only from Surplus' own figures: balances (from the latest
// statements), net worth, the last 3 months of spending vs budget, Surplus' health checks, goals,
// and its plan's priority steps. Changes nothing. Jarvis repeats it as given.
async function review(a) {
  const { state: s, live } = await getState();
  const now = today(), thisMonth = now.slice(0, 7);
  const m = x => money(s, x);
  const plan = FP.buildPlan(s);
  const cur = FP.currentPath(s);
  const B = budgetMonths(s, 13);
  const names = B.inc.map(e => e.name);
  const out = [], next = [];
  const say = t => out.push(t);
  const ago = (d, n) => FP.monthsUntil(`${String(d).slice(0, 7)}-01`, now) >= n;

  // 1. Where you stand
  const bal = FP.balances(s);
  const stmts = (s.statements || []).slice().sort((x, y) => String(x.periodEnd || '').localeCompare(String(y.periodEnd || '')));
  const lastSt = new Map();
  for (const st of stmts) if (st.accountId) lastSt.set(st.accountId, st);
  say(`Financial review, ${new Date(now + 'T12:00:00').toLocaleDateString('en', { day: 'numeric', month: 'long', year: 'numeric' })}. Final figures from Surplus: repeat them as given.`);
  say('\n1. Where you stand');
  const accts = (s.accounts || []).filter(x => +x.balance || lastSt.has(x.id));
  const stale = [];
  for (const x of accts) {
    const kind = (FP.ACCOUNT_KINDS[x.kind] || FP.ACCOUNT_KINDS.cash);
    const st = lastSt.get(x.id);
    const debt = kind.bucket === 'debt';
    say(`  ${x.name}: ${debt ? 'owe ' : ''}${m(+x.balance || 0)}${x.owner && x.owner !== 'joint' && B.couple ? ` (${names[x.owner === 'b' ? 1 : 0]})` : ''}` +
      (st ? `, from the statement to ${st.periodEnd}` : kind.bucket === 'cash' || debt ? ', typed in (no statement yet)' : ''));
    if ((kind.bucket === 'cash' || debt) && (!st || ago(st.periodEnd, 2))) stale.push(x.name);
  }
  const snaps = (s.snapshots || []).filter(x => x.date && isFinite(x.netWorth)).sort((x, y) => String(x.date).localeCompare(String(y.date)));
  const prev = snaps.filter(x => String(x.date).slice(0, 7) < thisMonth).pop();
  const yearAgo = snaps.filter(x => String(x.date).slice(0, 7) <= FP.addMonths(now, -12)).pop();
  say(`  Net worth: ${m(bal.netWorth)} (cash ${m(bal.cash)}, investments ${m(bal.taxable + bal.deferred + bal.taxFree + bal.cpf)}, other ${m(bal.other)}, debts ${m(bal.debt)})` +
    (prev ? `; ${bal.netWorth >= prev.netWorth ? 'up' : 'down'} ${m(Math.abs(bal.netWorth - prev.netWorth))} since ${monthName(String(prev.date).slice(0, 7))}` : '') +
    (yearAgo ? `, ${bal.netWorth >= yearAgo.netWorth ? 'up' : 'down'} ${m(Math.abs(bal.netWorth - yearAgo.netWorth))} in a year` : '') + '.');

  // 2. Spending: this month and the last 3 full months
  say('\n2. Spending vs budget');
  const months = [FP.addMonths(now, -3), FP.addMonths(now, -2), FP.addMonths(now, -1)];
  const sums = months.map(mo => FP.monthSummary(s, mo, now));
  const nowSum = FP.monthSummary(s, thisMonth, now);
  for (const x of sums) say(`  ${monthName(x.month)}: ${m(x.spent)} of ${m(x.target)}${x.spent > x.target ? ` (over by ${m(x.spent - x.target)})` : ''}.`);
  say(`  ${monthName(thisMonth)} so far: ${m(nowSum.spent)} of ${m(nowSum.target)}${nowSum.projected > nowSum.target ? `; at this pace about ${m(nowSum.projected)}` : ''}.`);
  const logged = sums.filter(x => x.spent > 0).length;
  if (logged < 3) say(`  Only ${logged} of the last 3 months ${logged === 1 ? "has" : "have"} spending logged, so the averages below are rough.`);
  const repeat = [];
  for (const it of nowSum.items.filter(x => x.target > 0)) {
    const over = sums.map(x => (x.items.find(y => y.id === it.id) || { spent: 0 }).spent - it.target).filter(d => d > 0);
    if (over.length >= 2) repeat.push({ name: it.name, target: it.target, times: over.length, avg: Math.round(over.reduce((p, q) => p + q, 0) / over.length / 10) * 10 });
  }
  if (repeat.length) say('  Over budget again and again: ' + repeat.map(r => `${r.name} (${r.times} of 3 months, by ${m(r.avg)} on average; budget ${m(r.target)})`).join(', ') + '.');
  let fresh = 0, freshN = 0, unlinked = 0;
  for (const st of stmts) {
    const sm = FP.summarizeStatement ? FP.summarizeStatement(st) : null;
    if (sm) { fresh += sm.totals.fresh; freshN += sm.fresh.length; }
    if (!st.accountId) unlinked++;
  }
  if (freshN) say(`  From your statements, ${freshN} payment${freshN === 1 ? "" : "s"} (${m(fresh)}) ${freshN === 1 ? "isn't" : "aren't"} in your spending yet, so real spending is higher than shown.`);

  // 3. Health checks (Surplus' own)
  say('\n3. Health checks');
  const word = { good: 'good', warning: 'needs work', critical: 'act on this', serious: 'needs work' };
  for (const c of FP.healthChecks(s, plan, cur)) say(`  ${c.label}: ${c.value}, ${word[c.status] || c.status} (${c.detail.toLowerCase()}).`);
  const left = B.rows[1].left.reduce((p, q) => p + q, 0);
  say(`  Each month after the budget and goal saving: ${left >= 0 ? `${m(left)} left` : `${m(-left)} short`}${B.couple ? ' (' + names.map((n, k) => `${n} ${B.rows[1].left[k] >= 0 ? m(B.rows[1].left[k]) + ' left' : m(-B.rows[1].left[k]) + ' short'}`).join(', ') + ')' : ''}; December adds the 13th month and bonuses.`);

  // 4. Goals
  const gs = FP.goalsSummary(s, plan, now).goals;
  if (gs.length) {
    say('\n4. Goals');
    for (const g of gs) say(`  ${g.name}: ${m(g.saved)} of ${m(g.target)} (${pct(g.pct)}), ` + (g.done ? 'done.' : g.overdue ? 'past its date.' : g.onTrack ? `on track (${m(g.requiredMonthly)} a month).` :
      `behind: needs ${m(g.requiredMonthly)} a month, the plan can give ${m(g.fundedMonthly)}${g.projectedMonth ? `; at that pace it's reached around ${monthName(g.projectedMonth)}` : ''}.`));
  }

  // 5. What to do next, in order
  if (freshN || unlinked) next.push(`Bring the records up to date: ${[freshN ? `review the ${freshN} statement payment${freshN === 1 ? "" : "s"} not logged yet (Discord card or Surplus > Accounts > Bank statements)` : '', unlinked ? `link ${unlinked} statement${unlinked > 1 ? 's' : ''} to an account` : ''].filter(Boolean).join(', and ')}.`);
  if (stale.length) next.push(`Send fresh statements for ${stale.join(', ')} (none in the last 2 months), so the balances are current.`);
  if (left < 0) {
    const behind = gs.filter(g => !g.done && !g.onTrack && g.requiredMonthly > 0).sort((x, y) => y.requiredMonthly - x.requiredMonthly);
    next.push(`Close the monthly gap of ${m(-left)} first: ${[repeat.length ? `rein in ${repeat.map(r => r.name).join(', ')}` : '', behind.length ? `push back or lower ${behind.slice(0, 2).map(g => `${g.name} (${m(g.requiredMonthly)} a month)`).join(' or ')}` : '', 'or trim the budget'].filter(Boolean).join(', ')}. Until then, December bonuses are covering the rest of the year.`);
  }
  for (const st of plan.steps.filter(x => !x.skipped && x.amount > 0).slice(0, 5)) {
    const per = st.perMonth != null ? st.perMonth : st.amount / 12;
    const rest = st.kind === 'cash' && st.target - st.amount >= 50 ? ` (${m(st.target - st.amount)} more after this year)` : '';
    next.push(`${st.title}: ${m(Math.round(per / 10) * 10)} a month${rest}. ${st.why || ''}`.trim());
  }
  for (const r of repeat) if (left >= 0) next.push(`${r.name} keeps going over by about ${m(r.avg)}: either set its budget to ${m(r.target + r.avg)} (Surplus > Budget) or cut back.`);
  if (!plan.steps.some(x => !x.skipped && x.amount > 0) && left >= 0) next.push('The basics are covered: put the extra into goals or investments (ask about MP2, or for an investment plan in Surplus).');
  say(`\n${gs.length ? 5 : 4}. What to do next, in order`);
  next.forEach((t, i) => say(`  ${i + 1}. ${t}`));
  if (!live) say('\n(Surplus is not running, so this is from its last saved data.)');
  console.log(out.join('\n'));
}

// Savings goals in Surplus: add, change, remove, or put money in. Writes to Surplus (the app updates).
const IMPORTANCES = ['need', 'want', 'nice'];
async function goal(a) {
  const sub = String(a._[1] || '').toLowerCase();
  const usage = 'usage: finance goal add --name "PS5" --target 40000 [--date 2027-06] [--for sam] [--saved 0] [--importance need|want|nice]\n' +
    '       finance goal change <goal> [--target] [--date] [--rename] [--for] [--importance] · finance goal remove <goal> · finance goal save <goal> --amount 2000 [--withdraw yes]';
  if (!['add', 'change', 'remove', 'save'].includes(sub)) die(usage);
  const { state: s, live } = await getState();
  if (!live) die('Surplus isn\'t running, so nothing was changed. Start it (systemctl --user start surplus) and try again.');
  const m = x => money(s, x);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const couple = !!(s.household && s.household.couple);
  const ownerOf = text => {
    if (!text || text === true || /^(both|us|joint|shared)$/i.test(text)) return 'joint';
    const i = whoIndex(s, text);
    if (i < 0) die(`no one called "${text}" (names in Surplus: ${couple ? names.join(', ') : names[0]})`);
    return couple ? (i ? 'b' : 'a') : 'joint';
  };
  const ownerName = o => (o === 'joint' ? (couple ? 'shared' : '') : names[o === 'b' ? 1 : 0]);
  const dateOf = v => {
    if (v == null || v === true || /^(none|no date)$/i.test(v)) return null;
    const d = looseMonth(v);
    if (!d) die(`"${v}" isn't a month (try 2027-06 or June)`);
    if (d < today().slice(0, 7)) die(`${monthName(d)} is in the past`);
    return d;
  };
  const impOf = v => { if (v == null || v === true) return undefined; const x = String(v).toLowerCase().replace(/^nice to have$/, 'nice'); if (!IMPORTANCES.includes(x)) die('--importance is need, want or nice'); return x; };
  const describe = st => {
    const plan = FP.buildPlan(st);
    return x => {
      const g = FP.goalsSummary(st, plan, today()).goals.find(y => y.id === x.id);
      if (!g) return '';
      return `${g.name}: ${m(g.saved)} of ${m(g.target)} (${pct(g.pct)})${x.date ? `, by ${monthName(x.date)}` : ''}${ownerName(x.owner || 'joint') ? `, ${ownerName(x.owner || 'joint')}` : ''}` +
        (g.done ? ', done' : g.requiredMonthly ? `; needs ${m(g.requiredMonthly)} a month, ${g.onTrack ? 'on track' : `the plan funds ${m(g.fundedMonthly)} (short ${m(g.shortBy)}/month)`}` : '');
    };
  };
  const find = text => {
    if (!text || text === true) die(usage);
    const g = FP.findGoal(s, text);
    if (!g) die(`no goal matching "${text}". Goals: ${(s.goals || []).map(x => x.name).join(', ') || 'none yet'}`);
    return g;
  };

  if (sub === 'add') {
    const name = String(a.name && a.name !== true ? a.name : a._.slice(2).join(' ')).trim().slice(0, 80);
    const target = numArg(a.target != null ? a.target : a.amount, '--target');
    if (!name || !(target > 0)) die(usage);
    if ((s.goals || []).some(g => g.name.toLowerCase() === name.toLowerCase())) die(`there's already a goal called "${name}": use finance goal change`);
    const fields = { name, target, date: dateOf(a.date || a.month), owner: ownerOf(a.for), startSaved: numArg(a.saved, '--saved') || 0 };
    const imp = impOf(a.importance); if (imp) fields.importance = imp;
    const g = FP.addGoal(s, fields);
    const saved = FP.normalize(await request('PUT', '/api/state', s));
    console.log(`Added the goal to Surplus. ${describe(saved)((saved.goals || []).find(x => x.id === g.id) || g)}.`);
    console.log('It shows on the Goals page; forecasts and the money left each month now include its saving.');
    return;
  }
  const g = find(a._.slice(2).join(' ') || a.name);
  if (sub === 'remove') {
    const was = describe(s)(g);
    FP.removeGoal(s, g.id);
    await request('PUT', '/api/state', s);
    console.log(`Removed the goal from Surplus: ${was}. Money added to it is no longer counted as goal money.`);
    return;
  }
  if (sub === 'save') {
    let amount = numArg(a.amount, '--amount');
    if (!(amount > 0)) die('give the amount: finance goal save <goal> --amount 2000');
    if (a.withdraw === 'yes' || a.withdraw === true) amount = -amount;
    const by = couple && a.by && a.by !== true ? (ownerOf(a.by) === 'b' ? 'b' : 'a') : 'a';
    const r = FP.addToGoal(s, g.id, amount, { by, source: 'jarvis' });
    const saved = FP.normalize(await request('PUT', '/api/state', s));
    console.log(`${amount > 0 ? 'Added' : 'Took out'} ${m(Math.abs(amount))} ${amount > 0 ? 'to' : 'from'} ${g.name}. ${describe(saved)(g)}.` +
      (r.milestones.length ? ` That's ${Math.round(r.milestones[0] * 100)}% of the target!` : ''));
    return;
  }
  // change
  const before = describe(s)(g);
  const changes = [];
  if (a.target != null && a.target !== true) { g.target = numArg(a.target, '--target'); changes.push('target'); }
  if (a.date != null || a.month != null) { g.date = dateOf(a.date != null ? a.date : a.month); changes.push('date'); }
  if (a.rename && a.rename !== true) { g.name = String(a.rename).trim().slice(0, 80); changes.push('name'); }
  if (a.for) { g.owner = ownerOf(a.for); changes.push('whose'); }
  const imp = impOf(a.importance); if (imp) { g.importance = imp; changes.push('importance'); }
  if (!changes.length) die('nothing to change: give --target, --date, --rename, --for or --importance');
  g.updatedAt = s.updatedAt = new Date().toISOString();
  const saved = FP.normalize(await request('PUT', '/api/state', s));
  console.log(`Changed the goal in Surplus.\n  Before: ${before}\n  Now:    ${describe(saved)((saved.goals || []).find(x => x.id === g.id))}`);
}

async function recent(a) {
  const { state: s } = await getState();
  const n = Math.max(1, Math.min(50, +a.count || 10));
  const byId = new Map(s.expenses.map(e => [e.id, e.name]));
  const tx = (s.transactions || []).slice().sort((x, y) => (y.date + y.createdAt).localeCompare(x.date + x.createdAt)).slice(0, n);
  if (!tx.length) return console.log('No spending logged yet.');
  for (const t of tx) console.log(`  ${t.date}  ${money(s, t.amount)}  ${byId.get(t.expenseId) || 'Uncategorised'}${t.note ? ` · ${t.note}` : ''}`);
}

async function add(a) {
  const amount = Math.round(parseFloat(a._[1]) * 100) / 100;
  if (!(amount > 0) || amount > 10000000) die('give an amount above zero, like: finance add 250 --item food');
  const date = a.date || today();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date > today()) die('the date must look like 2026-11-24 and not be in the future');
  let s;
  try { s = FP.normalize(await request('GET', '/api/state')); }
  catch (e) {
    if (offlineError(e)) die('Surplus needs to be running to log spending (start it, then try again).');
    throw e;
  }
  const expenseId = findItem(s, a.item) || findItem(s, a.note);
  const tx = FP.addTransaction(s, { amount, date, expenseId, note: (a.note || '').slice(0, 200), by: a.by === 'b' ? 'b' : 'a', source: 'jarvis' });
  const saved = FP.normalize(await request('PUT', '/api/state', s));
  rememberBatch([tx.id], date);
  const m = FP.monthSummary(saved, date.slice(0, 7), today());
  const item = m.items.find(x => x.id === tx.expenseId);
  const name = item ? item.name : 'Uncategorised';
  console.log(`Logged ${money(saved, amount)} for ${name} on ${date}.` +
    (item && item.target ? ` ${name} this month: ${money(saved, item.spent)} of ${money(saved, item.target)} (${pct(item.pct)}).` : ''));
}

// ---------- paid as budgeted ----------

// Words that stand for several budget items. Types come from Surplus (essential, lifestyle, flexible).
const GROUPS = {
  utilities: { re: /utilit|electric|meralco|veco|water|maynilad|internet|wi-?fi|fib(er|re)|broadband|pldt|converge|globe|smart|phone|mobile|postpaid|load|cable|\bgas\b|lpg/i },
  subscriptions: { re: /subscri|stream|netflix|spotify|youtube|disney|icloud|google one|hbo|prime video|chatgpt|claude|viu/i },
  housing: { re: /rent|mortgage|condo|dues|hdb|housing|amorti[sz]ation|association/i },
  insurance: { re: /insur|premium|hmo|life plan|maxicare|philcare|intellicare/i },
  bills: { type: 'essential' }, essential: { type: 'essential' }, essentials: { type: 'essential' },
  lifestyle: { type: 'lifestyle' }, flexible: { type: 'flexible' }, all: { all: true }, everything: { all: true }
};
const GROUP_ALIASES = { utility: 'utilities', subscription: 'subscriptions', subs: 'subscriptions', rent: 'housing', bill: 'bills' };
const LAST_FILE = path.join(process.env.XDG_DATA_HOME || path.join(HOME, '.local', 'share'), 'jarvis', 'finance-last.json');

// What Jarvis logged last, so `finance undo` can take it back.
function rememberBatch(ids, date) {
  try { fs.mkdirSync(path.dirname(LAST_FILE), { recursive: true }); fs.writeFileSync(LAST_FILE, JSON.stringify({ ids, date, at: new Date().toISOString() })); }
  catch (_) { /* undo just won't know about this one */ }
}

// "utilities, rent and Netflix" -> budget items (each once), plus the words that matched nothing.
function matchItems(s, what) {
  const found = new Map(), unmatched = [];
  const tokens = String(what || '').toLowerCase().split(/\s*(?:,|;|\+|&|\band\b)\s*/)
    .map(t => t.replace(/^((all|the|my|our|of|for)\s+)+/, '').replace(/\s+(bills?|items?)$/, '').trim())
    .filter(Boolean);
  for (const tok of tokens) {
    const g = GROUPS[tok] || GROUPS[GROUP_ALIASES[tok]];
    let hits;
    if (g) hits = s.expenses.filter(e => g.all || (g.type ? e.type === g.type : g.re.test(e.name)));
    else {
      const exact = s.expenses.filter(e => e.name.toLowerCase() === tok);
      hits = exact.length ? exact : s.expenses.filter(e => e.name.toLowerCase().includes(tok) || (tok.length >= 4 && tok.includes(e.name.toLowerCase())));
    }
    if (hits.length) hits.forEach(e => found.set(e.id, e)); else unmatched.push(tok);
  }
  return { items: [...found.values()], unmatched };
}

// Log each item at its budgeted amount for the month, minus what's already logged against it,
// so nothing is counted twice. --preview shows what it would log without saving.
async function paid(a) {
  const what = a._.slice(1).join(' ');
  if (!what.trim()) die('say what was paid, like: finance paid utilities  (or: rent, Netflix · subscriptions · bills · all)');
  const date = a.date || today();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date > today()) die('the date must look like 2026-11-24 and not be in the future');
  const preview = a.preview === 'yes' || a.preview === true;
  let s, live = true;
  try { s = FP.normalize(await request('GET', '/api/state')); }
  catch (e) {
    if (!offlineError(e)) throw e;
    if (!preview) die('Surplus needs to be running to log spending (start it, then try again).');
    s = (await getState()).state; live = false;
  }
  const { items, unmatched } = matchItems(s, what);
  const names = s.expenses.map(e => e.name).join(', ');
  if (!items.length) die(`no budget item matches "${what}". Your items: ${names}`);

  const m = FP.monthSummary(s, date.slice(0, 7), today());
  const byId = new Map(m.items.map(x => [x.id, x]));
  const plan = [], skipped = [];
  for (const e of items) {
    const x = byId.get(e.id);
    if (!x || !(x.target > 0)) { skipped.push(`${e.name} (no budget set)`); continue; }
    const due = Math.round((x.target - x.spent) * 100) / 100;
    if (due < 0.5) { skipped.push(`${e.name} (already logged: ${money(s, x.spent)} of ${money(s, x.target)})`); continue; }
    plan.push({ e, x, due, partly: x.spent > 0 });
  }

  const head = preview ? `Would log for ${monthName(date.slice(0, 7))}:` : `Logged for ${monthName(date.slice(0, 7))} (dated ${date}):`;
  const lines = plan.map(p => `  ${p.e.name}: ${money(s, p.due)}` + (p.partly ? ` (budget ${money(s, p.x.target)}, ${money(s, p.x.spent)} was already logged)` : ''));
  if (plan.length && !preview) {
    const ids = plan.map(p => FP.addTransaction(s, {
      amount: p.due, date, expenseId: p.e.id, note: 'Paid as budgeted', source: 'jarvis',
      by: a.by === 'b' || (a.by !== 'a' && p.e.owner === 'b') ? 'b' : 'a'
    }).id);
    await request('PUT', '/api/state', s);
    rememberBatch(ids, date);
  }
  const total = plan.reduce((x, p) => x + p.due, 0);
  if (plan.length) console.log([head, ...lines, `  Total: ${money(s, total)}`].join('\n'));
  else console.log(`Nothing to log for ${monthName(date.slice(0, 7))}.`);
  if (skipped.length) console.log('Skipped: ' + skipped.join('; ') + '.');
  if (unmatched.length) console.log(`Not found: ${unmatched.join(', ')}. Your items: ${names}`);
  if (plan.length && !preview) console.log('To take this back: finance undo');
  if (!live) console.log('(Surplus is not running, so this preview is from its last saved data.)');
}

// Remove what Jarvis logged last (one `finance add` or one `finance paid`).
async function undo() {
  let last;
  try { last = JSON.parse(fs.readFileSync(LAST_FILE, 'utf8')); } catch (_) { return console.log('Nothing to undo.'); }
  let s;
  try { s = FP.normalize(await request('GET', '/api/state')); }
  catch (e) {
    if (offlineError(e)) die('Surplus needs to be running to undo (start it, then try again).');
    throw e;
  }
  const byId = new Map(s.expenses.map(e => [e.id, e.name]));
  const gone = (s.transactions || []).filter(t => last.ids.includes(t.id));
  if (!gone.length) { fs.rmSync(LAST_FILE, { force: true }); return console.log('Nothing to undo (those entries were already removed).'); }
  for (const t of gone) FP.removeTransaction(s, t.id);
  await request('PUT', '/api/state', s);
  fs.rmSync(LAST_FILE, { force: true });
  console.log('Removed: ' + gone.map(t => `${byId.get(t.expenseId) || 'Uncategorised'} ${money(s, t.amount)} (${t.date})`).join(', ') + '.');
}

// Income, deductions and take-home per person, worked out by Surplus' own tax rules
// (the same numbers as its Taxes page). Monthly figures are the year divided by 12,
// so bonuses like the 13th month are spread across the year.
async function income() {
  const { state: s, live } = await getState();
  const lines = payLines(s);
  if (!lines) return console.log('No income set in Surplus yet (add it on its Income page).');
  console.log('Per month (yearly totals ÷ 12, by Surplus\' tax rules):');
  for (const l of lines.people) console.log(l);
  console.log(lines.tail);
  if (!live) console.log('(Surplus is not running, so this is from its last saved data.)');
}

// Each person's gross, deductions and take-home for a state (Surplus' own, or one with a
// plan's pay applied), as printable lines; null when there's no income.
function payLines(s) {
  const plan = FP.buildPlan(s);
  const p = plan.person;
  const t = plan.taxBase;
  const per = x => money(s, (+x || 0) / 12);
  const people = t.members ? t.members.map((m, i) => ({ name: p.names[i], t: m, person: i ? FP.partnerPerson(p) : p }))
    : [{ name: p.names ? p.names[0] : 'You', t, person: p }];
  if (!people.some(x => x.t.gross > 0)) return null;
  const out = [];
  for (const { name, t: m, person } of people) {
    const parts = [];
    const add = (label, v) => { if (v > 0) parts.push(`${label} ${per(v)}`); };
    if (m.jurisdiction === 'PH') {
      add('SSS', m.sssEmployee); add('PhilHealth', m.philhealth); add('Pag-IBIG', m.pagibigEmployee);
      add('income tax', m.incomeTax); add('percentage tax', m.percentageTax);
    } else {
      add('CPF', m.cpfEmployee); add('payroll tax', m.fica); add('income tax', m.incomeTax);
    }
    // what the gross is made of, so "gross" is never a mystery number
    const made = [];
    const pieceM = (label, monthly) => { if (monthly > 0) made.push(`${label} ${money(s, monthly)}`); };
    if (m.jurisdiction === 'PH') {
      pieceM('basic', (+person.salary || 0) / 12);
      pieceM('allowances', +person.nonTaxableMonthly || 0);
      if (+person.bonus > 0) made.push(`13th month and bonuses ${per(person.bonus)} (${money(s, +person.bonus)} a year ÷ 12)`);
      if (+person.otherIncome > 0) made.push(`other income ${per(person.otherIncome)} (${money(s, +person.otherIncome)} a year ÷ 12)`);
      pieceM('freelance', (+person.freelanceGross || 0) / 12);
    }
    out.push(`  ${name}: ${made.length > 1 ? made.join(' + ') + ' = ' : ''}gross ${per(m.gross)} a month` +
      `${parts.length ? '; less ' + parts.join(', ') : ''}; take-home ${per(m.takeHome)} (tax ${pct(m.gross ? m.totalTax / m.gross : 0)} of gross).`);
    if (m.jurisdiction === 'PH' && FP.phPayslip && +person.salary > 0) {
      const slip = FP.phPayslip(person);
      out.push(`    Regular payslip: ${money(s, slip.net)} a month after deductions (basic ${money(s, slip.basic)}` +
        `${slip.allowances ? ` + allowances ${money(s, slip.allowances)} = ${money(s, slip.basic + slip.allowances)}` : ''}; 13th month and bonuses come on top).` +
        (slip.freelance ? ` Freelance: set aside ${money(s, slip.freelance.setAsideMonthly)} a month for its tax (${slip.freelance.method === 'eight' ? '8% option' : 'graduated'}).` : ''));
    }
  }
  if (people.length > 1) out.push(`  Together: gross ${per(t.gross)}; take-home ${per(t.takeHome)}.`);
  return { people: out, tail: `Budgeted spending ${per(plan.spend.kept)}; left after spending ${per(plan.surplus)}.` };
}

// Change one pay figure in Surplus (the same fields as its Income page), then show take-home
// before and after. Surplus keeps every field per year; per-month fields are given per month.
//   finance set-income <who> <field> <amount>     who: a name, or me / partner
const INCOME_FIELDS = {
  salary: { key: 'salary', monthly: true, label: 'monthly basic salary' },
  allowance: { key: 'nonTaxableMonthly', monthly: false, label: 'non-taxable allowances per month' },
  bonus: { key: 'bonus', monthly: false, label: '13th month pay and bonuses per year' },
  other: { key: 'otherIncome', monthly: false, label: 'other taxable income per year' },
  freelance: { key: 'freelanceGross', monthly: true, label: 'freelance income per month' },
  'freelance-expenses': { key: 'freelanceExpenses', monthly: true, label: 'freelance expenses per month' }
};
async function setIncome(a) {
  const [, whoText, fieldText, amountText] = a._;
  const field = INCOME_FIELDS[String(fieldText || '').toLowerCase()];
  if (!whoText || !field || amountText === undefined) die(`usage: finance set-income <who> <${Object.keys(INCOME_FIELDS).join('|')}> <amount>`);
  const amount = +String(amountText).replace(/[,₱\s]/g, '');
  if (!isFinite(amount) || amount < 0) die(`"${amountText}" isn't an amount`);

  const { state: s, live } = await getState();
  if (!live) die('Surplus isn\'t running, so nothing was changed. Start it (systemctl --user start surplus) and try again.');
  const couple = !!(s.household && s.household.couple);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const w = whoText.trim().toLowerCase().replace(/['’]s$/, '');
  let i = names.findIndex(n => n.toLowerCase() === w);
  if (i < 0 && /^(me|my|i|a|you)$/.test(w)) i = 0;
  if (i < 0 && /^(partner|b)$/.test(w)) i = 1;
  if (i < 0) die(`no one called "${whoText}" (names in Surplus: ${couple ? names.join(', ') : names[0]})`);
  if (i === 1 && !couple) die('Surplus is set up for one person, so there is no partner to change.');

  const target = i ? s.partner : s.income;
  const yearly = field.monthly ? amount * 12 : amount;
  const old = +target[field.key] || 0;
  const shown = x => money(s, field.monthly ? x / 12 : x);
  const takeHome = st => { const sp = incomeSplit(FP.buildPlan(st))[i]; return sp ? { regular: sp.regular, bonus: sp.bonus } : null; };
  const before = takeHome(s);
  target[field.key] = yearly;
  const saved = FP.normalize(await request('PUT', '/api/state', s));
  const after = takeHome(saved);

  const who = couple ? names[i] : 'Your';
  console.log(`Changed ${couple ? who + "'s" : 'your'} ${field.label} in Surplus: ${shown(old)} → ${shown(yearly)}.`);
  if (before && after) {
    console.log(`Take-home every month: ${money(s, before.regular)} → ${money(s, after.regular)}.` +
      ` 13th month and bonuses after tax (December): ${money(s, before.bonus)} → ${money(s, after.bonus)}.`);
  }
  if (field.key === 'salary') {
    const bonus = +target.bonus || 0;
    console.log(`The 13th month isn't changed automatically: ${couple ? who + "'s" : 'your'} 13th month and bonuses are still ${money(s, bonus)} a year` +
      (bonus && Math.abs(bonus - yearly / 12) > 1 ? ` (a 13th month equal to the new basic pay would be ${money(s, yearly / 12)}; change it with field "bonus" if needed).` : '.'));
  }
  console.log('Forecasts use the new figure from now on. To undo, set it back to the old amount.');
}

// Actual pay, from the payslips read by Surplus (posted in Discord or dropped in its
// Payslips folder), against what Surplus expects from the salary on its Income page.
async function payslips(a) {
  const { state: s, live } = await getState();
  if (!FP.payslipMonth) die('this Surplus is too old to read payslips: update it (git pull in finance-planner, then restart surplus).');
  const all = s.payslips || [];
  const folder = path.join(path.dirname(DATA), 'Payslips');
  if (!all.length) return console.log(`No payslips yet. Post one (PDF or photo) in Surplus' Discord channel or with /payslip, or drop it into ${folder}` +
    ` (a subfolder named after a person, e.g. ${path.join(folder, 'Sam')}, says whose it is).`);
  const couple = !!(s.household && s.household.couple);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  let whos = couple ? ['a', 'b'] : ['a'];
  if (a.who && a.who !== true) {
    const w = String(a.who).toLowerCase();
    const i = names.findIndex(n => n.toLowerCase() === w);
    whos = [i === 1 || /^(partner|b)$/.test(w) ? 'b' : 'a'];
  }
  if (a.month && a.month !== true && !/^\d{4}-\d{2}$/.test(a.month)) die('--month should look like 2026-11');
  const now = today();
  const m = x => money(s, x);
  const signed = x => `${x > 0 ? '+' : x < 0 ? '−' : ''}${m(Math.abs(x))}`;
  console.log('Actual pay from your payslips, against what Surplus expects from the salary on its Income page:');
  for (const who of whos) {
    const name = names[who === 'b' ? 1 : 0];
    const mine = all.filter(p => p.who === who);
    if (!mine.length) { console.log(`\n${name}: no payslips yet.`); continue; }
    const cycle = FP.payCycle(s, who);
    console.log(`\n${name} (paid ${cycle === 'semi' ? 'twice a month' : 'monthly'}, ${mine.length} payslip${mine.length === 1 ? '' : 's'} on file):`);
    const months = a.month && a.month !== true ? [a.month]
      : [...new Set(mine.map(p => (p.payDate || '').slice(0, 7)).filter(Boolean))].sort().slice(-3).reverse();
    for (const mo of months) {
      const r = FP.payslipMonth(s, who, mo, { fmt: m });
      if (!r.count) { console.log(`  ${monthName(mo)}: no payslips.`); continue; }
      const slips = r.slips.map(p => `${p.payDate} net ${money(s, p.net)}${p.confirmed ? '' : ' (not confirmed)'}`).join('; ');
      let line = `  ${monthName(mo)}: take-home ${m(r.actual.net)} from ${r.count} of ${r.want} payslip${r.want === 1 ? '' : 's'} [${slips}]`;
      if (!r.expected) line += '. No salary set in Surplus to compare with.';
      else if (!r.complete) line += `. Not compared yet: waiting for the rest of the month (Surplus expects ${m(r.expected.net)} a month).`;
      else line += Math.abs(r.diff) < 1 ? `, as expected (${m(r.expected.net)}).`
        : `, ${signed(r.diff)} vs the ${m(r.expected.net)} expected.${r.reasons.length ? ' Why: ' + r.reasons.join('; ') + '.' : ''}`;
      console.log(line);
      const a2 = r.actual;
      console.log(`    gross ${m(a2.gross)}; SSS ${m(a2.sss)}, PhilHealth ${m(a2.philhealth)}, Pag-IBIG ${m(a2.pagibig)}, tax withheld ${m(a2.tax)}` +
        `${a2.loans ? `, loans ${m(a2.loans)}` : ''}${a2.other ? `, other deductions ${m(a2.other)}` : ''}.`);
    }
    const c = FP.salaryCheck(s, who);
    if (c && c.off) console.log(`  ⚠️ The latest payslip (${c.payDate}) shows basic pay of ${m(c.fromSlip)} a month, but Surplus has ${m(c.inSurplus)}. ` +
      `Ask the user whether to update Surplus to match; if yes: finance_payslip_salary who=${name}.`);
    const gaps = FP.missingPayslips(s, who, now);
    if (gaps.length) console.log(`  Missing: ${gaps.map(g => `${monthName(g.month)} (${g.have} of ${g.want})`).join(', ')}.`);
    const open = mine.filter(p => !p.confirmed).length;
    if (open) console.log(`  ${open} payslip${open === 1 ? ' is' : 's are'} not confirmed yet (confirm or fix in Discord).`);
    const y = FP.payslipYear(s, who, now.slice(0, 4));
    if (y.count) console.log(`  ${now.slice(0, 4)} so far: ${y.count} payslip${y.count === 1 ? '' : 's'}, gross ${m(y.gross)}, tax withheld ${m(y.tax)}, SSS/PhilHealth/Pag-IBIG ${m(y.contributions)}, take-home ${m(y.net)}.`);
  }
  if (!live) console.log('\n(Surplus is not running, so this is from its last saved data.)');
}

// Bank and e-wallet statements read by Surplus (Discord, /statement, or its Statements
// folder): each account's latest balance, spending found on statements that wasn't logged,
// and what is still waiting for review. Read-only: reviewing happens in Discord or the app.
async function statements(a) {
  const { state: s, live } = await getState();
  if (!FP.summarizeStatement) die('this Surplus is too old to read statements: update it (git pull in finance-planner, then restart surplus).');
  const all = (s.statements || []).slice().sort((x, y) => String(x.periodEnd || '').localeCompare(String(y.periodEnd || '')));
  const folder = path.join(path.dirname(DATA), 'Statements');
  if (!all.length) return console.log(`No bank statements yet. Post one (PDF or CSV from the bank or app, or a screenshot) in Surplus' Discord channel or with /statement, or drop it into ${folder}. ` +
    'Password-protected PDFs open with passwords saved on the PC: in the finance-planner/bot folder run "node passwords.js add <bank>" (never send passwords in chat).');
  if (a.month && a.month !== true && !/^\d{4}-\d{2}$/.test(a.month)) die('--month should look like 2026-11');
  const m = x => money(s, x);
  const m2 = x => FP.money(x, (s.profile && s.profile.jurisdiction) || 'PH', 2);
  const nameOf = st => `${st.bank || 'Bank'}${st.card ? ' card' : ''}${st.last4 ? ' ••' + st.last4 : ''}`;
  const acctOf = st => (s.accounts || []).find(x => x.id === st.accountId);
  // the latest statement per account (or per bank and last 4 digits when not linked yet)
  const latest = new Map();
  for (const st of all) latest.set(st.accountId || `${st.bank}|${st.last4}`, st);
  console.log('Balances from the latest statements:');
  for (const st of latest.values()) {
    const acct = acctOf(st);
    console.log(`  ${acct ? acct.name : nameOf(st) + ' (not linked to a Surplus account yet)'}: ${st.closing != null ? m2(st.closing) : 'closing balance not found'} on ${st.periodEnd || '?'}` +
      `${st.card ? ' (owed on the card)' : ''}${st.confidence === 'low' ? '. ⚠️ The statement\'s numbers did not add up, so check it' : ''}.`);
  }
  const month = a.month && a.month !== true ? a.month : null;
  const pick = month ? all.filter(st => [st.periodStart, st.periodEnd].some(d => String(d || '').slice(0, 7) === month)) : [...latest.values()];
  if (!pick.length) return console.log(`\nNo statement covers ${monthName(month)}.`);
  for (const st of pick) {
    const sum = FP.summarizeStatement(st);
    const t = sum.totals;
    console.log(`\n${nameOf(st)}, ${st.periodStart || '?'} to ${st.periodEnd || '?'}: ${st.card ? `spent ${m(st.moneyOut)}, paid ${m(st.moneyIn)}` : `money in ${m(st.moneyIn)}, money out ${m(st.moneyOut)}`} (${st.txns.length} transactions).`);
    const bits = [];
    if (sum.logged.length) bits.push(`${sum.logged.length} already logged (${m(t.logged)})`);
    if (sum.added.length) bits.push(`${sum.added.length} added to spending from the statement (${m(t.added)})`);
    if (sum.transfer.length) bits.push(`${sum.transfer.length} transfers between own accounts, not spending (${m(t.transfer)})`);
    if (sum.salary.length) bits.push(`pay received ${m(t.salary)}`);
    if (sum.income.length) bits.push(`other money in ${m(t.income)}`);
    if (sum.skipped.length) bits.push(`${sum.skipped.length} marked not spending`);
    if (bits.length) console.log('  ' + bits.join('; ') + '.');
    if (sum.fresh.length) {
      const byItem = new Map();
      for (const x of sum.fresh) {
        const n = ((s.expenses || []).find(e => e.id === x.expenseId) || {}).name || 'no budget item';
        byItem.set(n, (byItem.get(n) || 0) + Math.abs(x.amount));
      }
      console.log(`  ⚠️ ${sum.fresh.length} not logged yet, ${m(t.fresh)}, waiting for review: ${[...byItem.entries()].sort((x, y) => y[1] - x[1]).map(([n, v]) => `${n} ${m(v)}`).join(', ')}.`);
      console.log('     Biggest: ' + sum.fresh.slice().sort((x, y) => Math.abs(y.amount) - Math.abs(x.amount)).slice(0, 5).map(x => `${x.date} ${x.desc.slice(0, 40)} ${m2(Math.abs(x.amount))}`).join('; ') + '.');
      console.log('     They are added from the statement card in Discord ("Add to spending") or in Surplus > Accounts > Bank statements.');
    }
    if (!acctOf(st)) console.log('  Not linked to a Surplus account yet: pick the account on the statement card in Discord or in Surplus > Accounts, and its balance is set from the statement.');
  }
  if (!live) console.log('\n(Surplus is not running, so this is from its last saved data.)');
}

// Set the salary in Surplus from the latest payslip (the amount comes from the payslip,
// never from the caller), after finance payslips flagged a difference.
async function payslipSalary(a) {
  const whoText = a._[1];
  if (!whoText) die('usage: finance payslip-salary <who>');
  const { state: s } = await getState();
  if (!FP.salaryCheck) die('this Surplus is too old to read payslips: update it first.');
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const w = whoText.trim().toLowerCase();
  let i = names.findIndex(n => n.toLowerCase() === w);
  if (i < 0) i = /^(partner|b)$/.test(w) ? 1 : /^(me|my|i|a|you)$/.test(w) ? 0 : -1;
  if (i < 0) die(`no one called "${whoText}" (names in Surplus: ${names.join(', ')})`);
  const c = FP.salaryCheck(s, i ? 'b' : 'a');
  if (!c) return console.log(`No payslips with basic pay for ${names[i]} yet, so nothing was changed.`);
  if (!c.off) return console.log(`Nothing to change: the salary in Surplus (${money(s, c.inSurplus)} a month) already matches the latest payslip.`);
  console.log(`Latest payslip (${c.payDate}): basic pay ${money(s, c.fromSlip)} a month${c.cycle === 'semi' ? ' (two payslips a month)' : ''}.`);
  await setIncome({ _: ['set-income', names[i], 'salary', String(c.fromSlip)] });
}

// ---------- forecast image ----------
// Drawn with Surplus' own chart renderer (SVG -> PNG with resvg, its fonts and dark card
// style), saved under ~/Pictures/Jarvis and opened on the desktop.

const IMG = {
  card: '#2b2d31', ink: '#f0efec', ink2: '#c3c2b7', muted: '#949ba4', grid: '#3a3c42', stripe: '#313338',
  good: '#22a559', critical: '#e5484d', blue: '#3987e5'
};
const IMG_W = 960, IMG_PAD = 32;
const xmlEsc = t => String(t == null ? '' : t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const svgText = (x, y, t, { size = 14, fill = IMG.ink, weight = 400, anchor = 'start', family = 'Montserrat' } = {}) =>
  `<text x="${x}" y="${y}" font-size="${size}" font-weight="${weight}" fill="${fill}" text-anchor="${anchor}" font-family="${family}">${xmlEsc(t)}</text>`;
const svgRect = (x, y, w, h, fill, r = 3) => `<rect x="${x}" y="${y}" width="${Math.max(0, w)}" height="${Math.max(0, h)}" rx="${r}" fill="${fill}"/>`;

function wrap(t, n) {
  const out = [];
  let line = '';
  for (const word of String(t).split(' ')) {
    if ((line + ' ' + word).trim().length > n) { out.push(line); line = word; } else line = (line + ' ' + word).trim();
  }
  if (line) out.push(line);
  return out;
}

// Columns: what's left each month (green, or red when short) and the running total as a line.
function forecastChart(rows, peso) {
  const top = 40, h = 220, left = IMG_PAD + 56, right = IMG_W - IMG_PAD, n = rows.length;
  const vals = rows.flatMap(r => [r.left, r.running]).concat(0);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) hi = lo + 1;
  const pad = (hi - lo) * 0.08;
  if (lo < 0) lo -= pad;
  hi += pad;
  const y = v => top + h - ((v - lo) / (hi - lo)) * h;
  const colW = (right - left) / n;
  const cx = i => (left + i * colW + colW / 2).toFixed(1);
  let svg = svgText(IMG_PAD, 22, 'Left each month and running total', { size: 18, weight: 600, family: 'Fraunces' });
  for (let i = 0; i <= 4; i++) {
    const v = lo + (hi - lo) * i / 4;
    svg += `<line x1="${left}" x2="${right}" y1="${y(v)}" y2="${y(v)}" stroke="${IMG.grid}" stroke-width="1"/>` +
      svgText(left - 8, y(v) + 4, peso(v), { size: 11, fill: IMG.muted, anchor: 'end' });
  }
  svg += `<line x1="${left}" x2="${right}" y1="${y(0)}" y2="${y(0)}" stroke="${IMG.ink2}" stroke-width="1.2"/>`;
  const every = Math.ceil(n / 14);
  rows.forEach((r, i) => {
    const bw = colW * 0.64, x = left + i * colW + colW * 0.18;
    const y0 = y(0), y1 = y(r.left);
    svg += svgRect(x, Math.min(y0, y1), bw, Math.abs(y1 - y0), r.left < 0 ? IMG.critical : IMG.good, 2);
    if (i % every === 0) svg += svgText(x + bw / 2, top + h + 18, r.short, { size: 11, fill: IMG.muted, anchor: 'middle' });
  });
  svg += `<polyline points="${rows.map((r, i) => `${cx(i)},${y(r.running).toFixed(1)}`).join(' ')}" fill="none" stroke="${IMG.blue}" stroke-width="2.5" stroke-linejoin="round"/>`;
  rows.forEach((r, i) => { svg += `<circle cx="${cx(i)}" cy="${y(r.running).toFixed(1)}" r="3" fill="${IMG.blue}"/>`; });
  const ly = top + h + 44;
  svg += svgRect(IMG_PAD, ly - 10, 12, 12, IMG.good) + svgText(IMG_PAD + 18, ly, 'Left that month', { size: 12, fill: IMG.ink2 }) +
    svgRect(IMG_PAD + 150, ly - 10, 12, 12, IMG.critical) + svgText(IMG_PAD + 168, ly, 'Short that month', { size: 12, fill: IMG.ink2 }) +
    `<line x1="${IMG_PAD + 310}" x2="${IMG_PAD + 332}" y1="${ly - 4}" y2="${ly - 4}" stroke="${IMG.blue}" stroke-width="2.5"/>` +
    svgText(IMG_PAD + 340, ly, 'Running total', { size: 12, fill: IMG.ink2 });
  return { svg, height: ly + 12 };
}

// The same table Jarvis prints, with shortfalls in red and the total row in bold.
function forecastTable(table, cols, fmt) {
  const rowH = 28, top = 8;
  const first = cols.length > 6 ? 258 : 330, step = (IMG_W - IMG_PAD - first) / (cols.length - 2);
  const rights = cols.map((_, i) => (i ? Math.round(first + (i - 1) * step) : 0));
  let svg = '';
  cols.forEach(([, h], i) => {
    svg += svgText(i ? rights[i] - 8 : IMG_PAD + 8, top + 16, h, { size: 12, fill: IMG.muted, weight: 600, anchor: i ? 'end' : 'start' });
  });
  table.forEach((r, j) => {
    const y = top + 26 + j * rowH;
    const total = j === table.length - 1;
    if (total) svg += `<line x1="${IMG_PAD}" x2="${IMG_W - IMG_PAD}" y1="${y}" y2="${y}" stroke="${IMG.ink2}" stroke-width="1"/>`;
    else if (j % 2 === 0) svg += svgRect(IMG_PAD, y, IMG_W - IMG_PAD * 2, rowH, IMG.stripe, 4);
    cols.forEach(([k], i) => {
      const neg = (k === 'left' || k === 'running') && r[k] < 0;   // planned costs show as plain amounts
      svg += svgText(i ? rights[i] - 8 : IMG_PAD + 8, y + 19, k === 'label' ? r.label : fmt(r[k]),
        { size: 13, weight: total ? 600 : 400, fill: neg ? IMG.critical : IMG.ink, anchor: i ? 'end' : 'start' });
    });
  });
  return { svg, height: top + 26 + table.length * rowH + 4 };
}

// Running totals of several forecasts as lines (used to compare with and without bonuses).
function compareChart(series, peso, title = 'Running total') {
  const top = 40, h = 220, left = IMG_PAD + 56, right = IMG_W - IMG_PAD, n = series[0].rows.length;
  const vals = series.flatMap(x => x.rows.map(r => r.running)).concat(0);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) hi = lo + 1;
  const pad = (hi - lo) * 0.08;
  if (lo < 0) lo -= pad;
  hi += pad;
  const y = v => top + h - ((v - lo) / (hi - lo)) * h;
  const colW = (right - left) / n;
  const cx = i => (left + i * colW + colW / 2).toFixed(1);
  let svg = svgText(IMG_PAD, 22, title, { size: 18, weight: 600, family: 'Fraunces' });
  for (let i = 0; i <= 4; i++) {
    const v = lo + (hi - lo) * i / 4;
    svg += `<line x1="${left}" x2="${right}" y1="${y(v)}" y2="${y(v)}" stroke="${IMG.grid}" stroke-width="1"/>` +
      svgText(left - 8, y(v) + 4, peso(v), { size: 11, fill: IMG.muted, anchor: 'end' });
  }
  svg += `<line x1="${left}" x2="${right}" y1="${y(0)}" y2="${y(0)}" stroke="${IMG.ink2}" stroke-width="1.2"/>`;
  const every = Math.ceil(n / 14);
  series[0].rows.forEach((r, i) => { if (i % every === 0) svg += svgText(+cx(i), top + h + 18, r.short, { size: 11, fill: IMG.muted, anchor: 'middle' }); });
  let lx = IMG_PAD;
  for (const sr of series) {
    svg += `<polyline points="${sr.rows.map((r, i) => `${cx(i)},${y(r.running).toFixed(1)}`).join(' ')}" fill="none" stroke="${sr.color}" stroke-width="2.5" stroke-linejoin="round"${sr.dash ? ' stroke-dasharray="7 5"' : ''}/>`;
    svg += `<line x1="${lx}" x2="${lx + 22}" y1="${top + h + 40}" y2="${top + h + 40}" stroke="${sr.color}" stroke-width="2.5"${sr.dash ? ' stroke-dasharray="7 5"' : ''}/>` +
      svgText(lx + 30, top + h + 44, sr.label, { size: 12, fill: IMG.ink2 });
    lx += 40 + sr.label.length * 7.5;
  }
  return { svg, height: top + h + 56 };
}

// A section with a small heading above it.
const headed = (heading, sec) => ({
  svg: svgText(IMG_PAD, 20, heading, { size: 17, weight: 600, family: 'Fraunces' }) + `<g transform="translate(0 30)">${sec.svg}</g>`,
  height: sec.height + 30
});

function saveImage(sections, title, prefix = 'forecast') {
  let charts;
  try { charts = require(path.join(DIR, 'bot', 'lib', 'charts.js')); }
  catch (e) { return `(No image: Surplus' chart renderer isn't installed in ${DIR}/bot. Run its installer.)`; }
  const peso = v => (v < 0 ? '−' + charts.peso(-v) : charts.peso(v));
  let png;
  try { png = charts.render(charts.svg.compose(sections.map(f => (typeof f === 'function' ? f(peso) : f)), title)); }
  catch (e) { return `(No image: ${e.message})`; }
  const pics = path.join(HOME, 'Pictures');
  const dir = path.join(fs.existsSync(pics) ? pics : path.join(HOME, '.local', 'share', 'jarvis'), 'Jarvis');
  fs.mkdirSync(dir, { recursive: true });
  const d = new Date(), two = x => String(x).padStart(2, '0');
  const stamp = `${d.getFullYear()}${two(d.getMonth() + 1)}${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}`;
  const file = path.join(dir, `${prefix}-${stamp}.png`);
  fs.writeFileSync(file, png);
  fs.copyFileSync(file, path.join(dir, `${prefix}-latest.png`));
  if (conf.openImages !== false && process.platform === 'linux') {
    try { require('child_process').spawn('xdg-open', [file], { detached: true, stdio: 'ignore' }).on('error', () => {}).unref(); } catch (_) { /* no desktop */ }
  }
  return `Image: ${file} (also ${prefix}-latest.png in the same folder; opened in the image viewer).`;
}

// Take-home per earner, split into what lands every month (payslips, freelance after its
// tax, other income) and the rest of the year's take-home (13th month and other bonuses),
// which is counted in December. Outside the Philippines it's the yearly take-home / 12.
function incomeSplit(plan) {
  const p = plan.person, t = plan.taxBase;
  const people = t.members ? t.members.map((m, i) => ({ t: m, person: i ? FP.partnerPerson(p) : p, name: p.names[i] }))
    : [{ t, person: p, name: p.names ? p.names[0] : 'You' }];
  return people.map(({ t: m, person, name }) => {
    let regular = m.takeHome / 12;
    if (m.jurisdiction === 'PH' && FP.phPayslip && +person.salary > 0) {
      const slip = FP.phPayslip(person);
      const fl = slip.freelance ? slip.freelance.monthly - slip.freelance.setAsideMonthly : 0;
      regular = slip.net + fl + Math.max(0, +person.otherIncome || 0) / 12;
    }
    return { name, regular, bonus: Math.max(0, m.takeHome - 12 * regular) };
  });
}

// "2027-03 15000 laptop for Sam; 2027-06 ₱60,000 Japan trip" -> [{ month, amount, what, owner }]
// Items are split on ';' or new lines, and on commas that start a new item
// ("2027-01 1667 Bruno Mars, 2027-01 5861 PS5" is two items; "Shark FlexStyle, Full Package" is one).
const splitItems = text => String(text || '')
  .split(/[;\n]+|,\s*(?=\d{4}-\d{1,2}\b|monthly\b|every\s+month\b|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{4}\b)/i)
  .map(x => x.trim()).filter(Boolean);

function parsePlanned(text, s, couple) {
  if (!text || text === true) return [];
  const names = ((s.household && s.household.names) || []).map(x => x.toLowerCase());
  const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
  return splitItems(text).map(item => {
    // "March 2027 …" / "Mar 2027 …" -> "2027-03 …"
    item = item.replace(/^([a-z]{3})[a-z]*\.?\s+(\d{4})\b/i, (all, mo, y) => {
      const k = MONTHS.indexOf(mo.toLowerCase());
      return k < 0 ? all : `${y}-${String(k + 1).padStart(2, '0')}`;
    });
    const m = item.match(/^(\d{4})-(\d{1,2})\s*[:,]?\s*(?:₱|php|p)?\s*([\d,]+(?:\.\d+)?)\s*(?:k\b)?\s*[:,-]?\s*(.*)$/i);
    if (!m || +m[2] < 1 || +m[2] > 12) die(`planned expense "${item}" should look like "2027-03 15000 laptop" (month, amount, what)`);
    let amount = +m[3].replace(/,/g, '');
    if (/^\s*k\b/i.test(item.slice(item.indexOf(m[3]) + m[3].length))) amount *= 1000;
    let what = m[4].trim() || 'planned expense', owner = 'joint';
    if (/\b\d{4}-\d{1,2}\s+(?:₱|php)?\s*\d/i.test(what)) die(`"${item}" looks like several items: put ';' between them`);
    const o = what.match(/^(.*?)\s*(?:\((?:for\s+)?([^)]+)\)|\bfor\s+(\S+))\s*$/i);
    if (o && couple) {
      const nm = (o[2] || o[3]).replace(/['’]s$/i, '').toLowerCase();
      const k = names.indexOf(nm);
      if (k >= 0) { owner = k ? 'b' : 'a'; what = o[1].trim() || what; }
      else if (/^(both|us|joint|shared)$/.test(nm)) what = o[1].trim() || what;
    }
    return { month: `${m[1]}-${String(+m[2]).padStart(2, '0')}`, amount, what, owner };
  }).sort((x, y) => (x.month < y.month ? -1 : x.month > y.month ? 1 : 0));
}

// Forecast from this month to --to (default: December this year), for the household and
// each earner: take-home, budgeted spending (this month: what's spent plus what's left of
// the budget, or more if already over), the saving each goal needs to make its date, what's
// left and a running total. Shared costs are split the way Surplus splits them (its
// household setting); items and goals owned by one person are theirs alone.
//   --bonus yes|no|both   with the 13th month and bonuses (in December), without, or both
//   --people yes          also print each earner's full table (the image always has them)
//   --by month|year       rows per month (default up to 24 months) or per year
//   --planned "…"         one-off expenses you plan: "YYYY-MM amount what [for name]", separated by ;
//                         (shared ones split like other shared costs; "for Sam" puts it on Sam alone)
//   --no-image            skip the image
async function forecast(a) {
  const { state: s, live } = await getState();
  const now = today();
  const thisMonth = now.slice(0, 7);
  const to = a.to || `${now.slice(0, 4)}-12`;
  if (!/^\d{4}-\d{2}$/.test(to)) die('--to must look like 2027-12');
  const n = FP.monthsUntil(now, to) + 1;
  if (n < 1) die(`${to} is in the past`);
  if (n > 120) die('forecasts go up to 10 years ahead');
  // --from: the first month shown. Earlier months are still worked out (goal timing) but not
  // shown, and the running total starts at zero in the first shown month.
  const from = a.from && a.from !== true ? a.from : thisMonth;
  if (!/^\d{4}-\d{2}$/.test(from)) die('--from must look like 2027-01');
  if (from > to) die(`--from ${from} is after --to ${to}`);
  const start = from < thisMonth ? thisMonth : from;
  const shownN = FP.monthsUntil(`${start}-01`, to) + 1;
  const mode = a['no-bonus'] !== undefined ? 'no' : ['yes', 'no', 'both'].includes(a.bonus) ? a.bonus : 'yes';
  const byYear = a.by ? a.by === 'year' : shownN > 24;
  const peopleText = a.people === 'yes' || a.people === true;

  const plan = FP.buildPlan(s);
  const inc = incomeSplit(plan);
  const couple = inc.length > 1;
  const who = couple ? FP.whoPays(s, plan) : null;
  const ratio = who ? who.members.map(x => x.ratio) : [1];
  const share = owner => (owner === 'a' ? [1, 0] : owner === 'b' ? [0, 1] : ratio);   // who pays an item or goal

  const items = FP.targets(s);
  const budget = items.reduce((x, i) => x + i.target, 0);
  const spendShare = inc.map((_, k) => (budget ? items.reduce((x, i) => x + i.target * share(i.owner)[k], 0) / budget : ratio[k]));
  const m = FP.monthSummary(s, thisMonth, now);
  const planned = parsePlanned(a.planned, s, couple);
  const plannedIn = planned.filter(x => x.month >= start && x.month <= to);
  const plannedOut = planned.filter(x => !plannedIn.includes(x));
  const goals = FP.goalsSummary(s, plan, now).goals.filter(g => !g.done && g.requiredMonthly > 0)
    .map(g => Object.assign(g, { owner: ((s.goals || []).find(x => x.id === g.id) || {}).owner || 'joint' }));

  // One forecast: household rows plus rows per earner, all in whole pesos.
  function run(noBonus) {
    const mk = () => ({ rows: [], running: 0 });
    const hh = mk(), per = inc.map(mk);
    for (let i = 0; i < n; i++) {
      const month = FP.addMonths(now, i);
      if (month < start) continue;
      const label = monthName(month);
      const short = new Date(`${month}-15T12:00:00`).toLocaleDateString('en', { month: 'short' }) +
        (month === start || month.endsWith('-01') ? ` '${month.slice(2, 4)}` : '');
      const spendAll = i === 0 ? Math.max(m.target, m.spent) : budget;
      const parts = inc.map((e, k) => {
        const pay = Math.round(e.regular + (!noBonus && month.endsWith('-12') ? e.bonus : 0));
        const spend = Math.round(spendAll * spendShare[k]);
        const save = Math.round(goals.reduce((x, g) => x + (i < g.monthsLeft ? g.requiredMonthly * share(g.owner)[k] : 0), 0));
        const extra = Math.round(plannedIn.reduce((x, e) => x + (e.month === month ? e.amount * share(e.owner)[k] : 0), 0));
        return { pay, spend, plan: extra, save, left: pay - spend - extra - save };
      });
      const sum = k => parts.reduce((x, p) => x + p[k], 0);
      const add = (t, v) => { t.running += v.left; t.rows.push({ label, short, year: month.slice(0, 4), ...v, running: t.running }); };
      add(hh, { pay: sum('pay'), spend: sum('spend'), plan: sum('plan'), save: sum('save'), left: sum('left') });
      parts.forEach((v, k) => add(per[k], v));
    }
    return { hh: hh.rows, per: per.map((t, k) => ({ name: inc[k].name, rows: t.rows })) };
  }

  const SUMS = ['pay', 'spend', 'plan', 'save', 'left'];
  // Rows as shown: per month, or per year, plus a total row.
  function shown(rows) {
    let out = rows;
    if (byYear) {
      const ys = new Map();
      for (const r of rows) {
        const y = ys.get(r.year) || { label: r.year, pay: 0, spend: 0, plan: 0, save: 0, left: 0, months: 0 };
        for (const k of SUMS) y[k] += r[k];
        y.months++; y.running = r.running;
        ys.set(r.year, y);
      }
      out = [...ys.values()].map(y => Object.assign(y, { label: `${y.label} (${y.months} mo)` }));
    }
    const tot = { label: 'Total', pay: 0, spend: 0, plan: 0, save: 0, left: 0, running: rows.length ? rows[rows.length - 1].running : 0 };
    for (const r of rows) for (const k of SUMS) tot[k] += r[k];
    return out.concat([tot]);
  }
  const colsFor = whose => [['label', byYear ? 'Year' : 'Month'], ['pay', 'Take-home'], ['spend', whose ? 'Spending share' : 'Spending']]
    .concat(plannedIn.length ? [['plan', 'Planned']] : [])
    .concat([['save', 'Goal saving'], ['left', 'Left'], ['running', 'Running total']]);
  function printTable(heading, rows, cols) {
    const cell = (r, k) => (k === 'label' ? r.label : money(s, r[k]));
    const w = cols.map(([k, h]) => Math.max(h.length, ...rows.map(r => cell(r, k).length)));
    console.log(`\n${heading}`);
    console.log(cols.map(([, h], i) => (i ? h.padStart(w[i]) : h.padEnd(w[i]))).join('  '));
    for (const r of rows) console.log(cols.map(([k], i) => (i ? cell(r, k).padStart(w[i]) : cell(r, k).padEnd(w[i]))).join('  '));
  }

  const variants = (mode === 'both' ? [false, true] : [mode === 'no']).map(noBonus => ({ noBonus, label: noBonus ? 'without bonuses' : 'with bonuses', ...run(noBonus) }));
  const period = `${monthName(start)} to ${monthName(to)}`;
  const title = `Forecast ${period}, ${mode === 'both' ? 'with and without bonuses' : variants[0].label}` +
    (plannedIn.length ? `, with ${plannedIn.length} planned expense${plannedIn.length > 1 ? 's' : ''}` : '');

  const notes = [];
  const bonusTotal = inc.reduce((x, e) => x + e.bonus, 0);
  notes.push('Take-home every month (payslips, freelance after tax): ' + inc.map(e => `${couple ? e.name + ' ' : ''}${money(s, e.regular)}`).join(', ') + '.' +
    (bonusTotal > 0 ? ` 13th month and bonuses after tax, counted in December: ` + inc.map(e => `${couple ? e.name + ' ' : ''}${money(s, e.bonus)}`).join(', ') +
      (mode === 'no' ? ' (left out here).' : '.') : ''));
  notes.push(`Spending: ${money(s, budget)} monthly budget` + (start === thisMonth ? `; this month counts ${money(s, Math.max(m.target, m.spent))} (${money(s, m.spent)} spent so far).` +
    (m.projected > m.target ? ` At the current pace this month would reach ${money(s, m.projected)}.` : '') : '.'));
  if (plannedIn.length) {
    const whose = e => (couple && e.owner !== 'joint' ? ` (${inc[e.owner === 'b' ? 1 : 0].name}'s)` : '');
    notes.push('Planned: ' + plannedIn.map(e => `${monthName(e.month)} ${e.what} ${money(s, e.amount)}${whose(e)}`).join(', ') +
      `; ${money(s, plannedIn.reduce((x, e) => x + e.amount, 0))} in all.` + (couple ? ' Shared ones are split like other shared costs.' : ''));
  }
  if (plannedOut.length) notes.push('Not in this period, so left out: ' + plannedOut.map(e => `${monthName(e.month)} ${e.what}`).join(', ') + '.');
  if (goals.length) notes.push('Goal saving: ' + goals.map(g => `${g.name} ${money(s, g.requiredMonthly)}/mo until ${monthName(FP.addMonths(now, g.monthsLeft - 1))}` +
    (couple && g.owner !== 'joint' ? ` (${inc[g.owner === 'b' ? 1 : 0].name}'s)` : '')).join(', ') + '.');
  if (couple) {
    const how = { leftover: 'so each of you keeps the same share of take-home', income: 'in proportion to take-home', equal: 'equally' }[who.split] || '';
    notes.push(`Shared costs are split the way Surplus splits them (${how}): ` + inc.map((e, k) => `${e.name} ${Math.round(ratio[k] * 100)}%`).join(', ') +
      '. Items and goals that belong to one person are theirs alone.');
  }
  notes.push(`Running total: what's left from ${monthName(start)} on, starting at ${money(s, 0)} (money already saved isn't included).` +
    (from < thisMonth ? ` ${monthName(from)} is in the past, so this starts this month.` : ''));
  if (!live) notes.push('Surplus is not running, so this is from its last saved data.');

  // Text for Jarvis: household table(s) in full; each earner in full with --people, else their totals.
  console.log(`${title}. Final figures: show these tables as they are, don't recalculate.`);
  for (const v of variants) {
    printTable(`Household, ${v.label}:`, shown(v.hh), colsFor(false));
    if (couple && peopleText && mode !== 'both') for (const p of v.per) printTable(`${p.name}, ${v.label}:`, shown(p.rows), colsFor(true));
    else if (couple) {
      console.log(`Per person, ${v.label} (totals for the period; full tables are in the image):`);
      for (const p of v.per) { const t = shown(p.rows).pop(); console.log(`  ${p.name}: take-home ${money(s, t.pay)}, spending share ${money(s, t.spend)}${plannedIn.length ? `, planned ${money(s, t.plan)}` : ''}, goal saving ${money(s, t.save)}, left ${money(s, t.left)}`); }
    }
  }
  console.log('');
  for (const t of notes) console.log(t);

  if (a.image === 'no' || a['no-image'] !== undefined) return;
  const fmt = x => money(s, x);
  const sections = [];
  if (mode === 'both') sections.push(peso => compareChart(variants.map((v, i) => ({ rows: v.hh, label: `Household ${v.label}`, color: i ? IMG.blue : IMG.good, dash: false }))
    .concat(couple ? variants.flatMap(v => v.per.map((p, k) => ({ rows: p.rows, label: `${p.name} ${v.noBonus ? 'no bonus' : ''}`.trim(), color: k ? '#9085e9' : '#e8a70b', dash: v.noBonus }))) : []), peso));
  else sections.push(peso => forecastChart(variants[0].hh, peso));
  for (const v of variants) {
    sections.push(headed(`Household, ${v.label}`, forecastTable(shown(v.hh), colsFor(false), fmt)));
    if (couple) for (const p of v.per) sections.push(headed(`${p.name}, ${v.label}`, forecastTable(shown(p.rows), colsFor(true), fmt)));
  }
  const lines = notes.flatMap(t => wrap(t, 125));
  sections.push({ svg: lines.map((t, i) => svgText(IMG_PAD, 14 + i * 20, t, { size: 12, fill: IMG.ink2 })).join(''), height: lines.length * 20 });
  console.log(saveImage(sections, title));
}

// ---------- pay inside a custom plan ----------
// "Alex salary 28000; Alex allowance 6000; Sam bonus 60000 every quarter; Sam freelance 20000"
// Stored with the plan (Surplus' own figures are untouched) and taxed by Surplus' rules.
const PAY_FIELDS = [
  [/^(?:monthly\s+)?(?:basic|base)?\s*(?:pay|salary)$|^(?:basic|base)$/i, 'salary'],
  [/^(?:non[- ]?taxable\s+)?allowances?$/i, 'allowance'],
  [/^13th[- ]month(?:\s+pay)?$|^13th$/i, 'thirteenth'],
  [/^(?:bonus(?:es)?|other bonus(?:es)?|extra bonus(?:es)?)$/i, 'bonus'],
  [/^freelanc(?:e|ing)(?:\s+income)?$/i, 'freelance'],
  [/^freelanc(?:e|ing)\s+expenses?$/i, 'freelance-expenses'],
  [/^other(?:\s+(?:taxable\s+)?income)?$/i, 'other']
];
const MONTH_NAMES = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];

function whoIndex(s, text) {
  const names = ((s.household && s.household.names) || ['You', 'Partner']).map(x => x.toLowerCase());
  const w = String(text).trim().toLowerCase().replace(/['’]s$/, '');
  let i = names.indexOf(w);
  if (i < 0 && /^(me|my|i|a|you)$/.test(w)) i = 0;
  if (i < 0 && /^(partner|b)$/.test(w)) i = 1;
  if (i === 1 && !(s.household && s.household.couple)) i = -1;
  return i;
}

// when a bonus is paid: "every quarter", "monthly", "twice a year", "in march and september", "in 3, 9"
function payoutMonths(text) {
  const t = String(text || '').toLowerCase();
  if (!t.trim()) return null;
  if (/quarter/.test(t)) return [3, 6, 9, 12];
  if (/every\s+month|monthly|each\s+month|a\s+month/.test(t)) return [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];
  if (/half|twice|semi|6\s*months/.test(t)) return [6, 12];
  if (/december/.test(t) && !/\band\b/.test(t)) return [12];
  if (/\b(?:a|per|every|each)\s+year\b|yearly|annual/.test(t) && !/\bin\s+[a-z0-9]|\band\b/.test(t)) return [12];
  const ms = [];
  for (const m of t.matchAll(/\b([a-z]{3})[a-z]*\b|\b(\d{1,2})\b/g)) {
    const k = m[1] ? MONTH_NAMES.indexOf(m[1]) + 1 : +m[2];
    if (k >= 1 && k <= 12 && !ms.includes(k)) ms.push(k);
  }
  return ms.length ? ms.sort((x, y) => x - y) : null;
}

function parsePay(text, s) {
  const out = [];
  for (const raw of String(text || '').split(/[;\n]+/).map(x => x.trim()).filter(Boolean)) {
    // "Sam raise 5%" / "Sam raise 3000" (a month, on the basic salary)
    const rz = raw.match(/^(\S+?)(?:['’]s)?\s+(?:salary\s+)?(?:raise|increase|increment)\s+(?:of\s+|by\s+)?(?:₱|php)?\s*([\d,]+(?:\.\d+)?)\s*(%|percent|k\b)?/i);
    if (rz) {
      const i = whoIndex(s, rz[1]);
      if (i < 0) die(`no one called "${rz[1]}"`);
      const v = +rz[2].replace(/,/g, '');
      out.push(/%|percent/i.test(rz[3] || '') ? { i, field: 'raise', pct: v } : { i, field: 'raise', amount: /k/i.test(rz[3] || '') ? v * 1000 : v });
      continue;
    }
    const r = raw.match(/^(\S+?)(?:['’]s)?\s+reset$/i);
    if (r) {
      const i = whoIndex(s, r[1]);
      if (i < 0) die(`no one called "${r[1]}"`);
      out.push({ i, reset: true });
      continue;
    }
    const m = raw.replace(/\+\s*(?=(?:₱|php)?\s*\d)/i, '').replace(/\s+(?:extra|more|additional|on top)\b/i, '').match(/^(\S+?)(?:['’]s)?\s+(.+?)\s*(?:of|is|=|:|to)?\s*(?:₱|php|p)?\s*(?<![\w,.])([\d,]+(?:\.\d+)?)(?![\d,.]|(?:st|nd|rd|th)\b)\s*(k\b)?\s*(.*)$/i);
    if (!m) die(`pay change "${raw}" should look like "Sam salary 30000" or "Sam bonus 60000 every quarter"`);
    const i = whoIndex(s, m[1]);
    if (i < 0) die(`no one called "${m[1]}" (names in Surplus: ${((s.household && s.household.names) || []).join(', ')})`);
    const fieldText = m[2].replace(/\s+(?:pay|income)$/i, x => (/^(basic|base)/i.test(m[2]) ? x : '')).trim();
    let hit = PAY_FIELDS.find(([re]) => re.test(fieldText)) || PAY_FIELDS.find(([re]) => re.test(m[2].trim()));
    if (!hit) {   // timing before the amount: "Sam bonus every quarter 20000"
      const words = m[2].trim().split(/\s+/);
      for (let n = words.length - 1; n > 0 && !hit; n--) {
        const f = PAY_FIELDS.find(([re]) => re.test(words.slice(0, n).join(' ')));
        if (f && payoutMonths(words.slice(n).join(' '))) { hit = f; m[5] = `${words.slice(n).join(' ')} ${m[5]}`; }
      }
    }
    if (!hit) die(`"${m[2]}" isn't a pay field. Use: salary, allowance, 13th month, bonus, freelance, freelance expenses, other`);
    let amount = +m[3].replace(/,/g, '');
    if (m[4]) amount *= 1000;
    const months = hit[1] === 'bonus' ? payoutMonths(m[5]) : null;
    // "60000 a year, paid quarterly" / "60000 in total every quarter": the amount is the year's total
    const total = /\b(?:in\s+)?total\b|\b(?:a|per)\s+year\b|\byearly\b|\bannual(?:ly)?\b|\bfor\s+the\s+year\b/i.test(m[5]);
    out.push({ i, field: hit[1], amount, months, total, rest: m[5].trim(), add: /(?:^|\s)\+\s*(?:₱|php)?\s*\d/i.test(raw) || /\b(?:extra|more|additional|on top)\b/i.test(raw) });
  }
  return out;
}

// Apply a plan's pay to a copy of Surplus' state: what the tax rules are run on. When a plan
// splits a person's bonuses (bonusParts), Surplus' one "13th month and bonuses" figure becomes
// their sum; a 13th month not given is one month's basic pay (the legal minimum).
const thirteenthOf = (parts, target) => (parts.thirteenth != null ? parts.thirteenth : Math.round((+target.salary || 0) / 12));
function withPlanPay(s, p) {
  if (!p.pay && !p.bonusParts) return s;
  const c = JSON.parse(JSON.stringify(s));
  for (const [who, fields] of Object.entries(p.pay || {})) {
    const target = who === 'b' ? c.partner : c.income;
    if (!target) continue;
    // Surplus' one "13th month and bonuses" figure holds a 13th month of one month's basic: when
    // the plan changes the salary (and doesn't set bonuses), the 13th month moves with it.
    const oldSalary = +target.salary || 0, oldBonus = +target.bonus || 0;
    Object.assign(target, fields);
    if ('salary' in fields && !('bonus' in fields) && !(p.bonusParts || {})[who] && oldSalary > 0 && oldBonus >= oldSalary / 12 - 1)
      target.bonus = Math.max(0, Math.round(oldBonus + (+fields.salary - oldSalary) / 12));
  }
  for (const [who, parts] of Object.entries(p.bonusParts || {})) {
    const target = who === 'b' ? c.partner : c.income;
    if (target) target.bonus = thirteenthOf(parts, target) + (parts.bonus || 0);
  }
  return c;
}

// When each person's bonuses are paid, before tax: month number -> amount.
function bonusSchedule(p, planState, who) {
  const target = (who === 'b' ? planState.partner : planState.income) || {};
  const out = new Map();
  const add = (m, v) => { if (v > 0) out.set(m, (out.get(m) || 0) + v); };
  const parts = (p.bonusParts || {})[who];
  if (parts) {
    add(12, thirteenthOf(parts, target));
    const ms = parts.months && parts.months.length ? parts.months : [12];
    for (const m of ms) add(m, (parts.bonus || 0) / ms.length);
  } else {
    const ms = (p.bonusMonths || {})[who] || [12];
    for (const m of ms) add(m, (+target.bonus || 0) / ms.length);
  }
  return out;
}
const monthShort = m => MONTH_NAMES[m - 1][0].toUpperCase() + MONTH_NAMES[m - 1].slice(1);

// Take-home per person with a plan's pay (pay changes later in the plan not included).
function planPayLines(p, s) {
  const lines = payLines(withPlanPay(s, p));
  if (!lines) return;
  console.log('Take-home with this plan\'s pay (per month; yearly totals ÷ 12, by Surplus\' tax rules; "Regular payslip" is the usual monthly net pay):');
  for (const l of lines.people) console.log(l);
  console.log('');
}

function describePay(p, s) {
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const out = [];
  for (const [who, fields] of Object.entries(p.pay || {})) {
    const i = who === 'b' ? 1 : 0;
    const parts = [];
    if (!Object.keys(fields).some(k => k !== 'bonus' || !(p.bonusParts || {})[who])) continue;
    for (const [field, f] of Object.entries(INCOME_FIELDS)) {
      if (!(f.key in fields) || (field === 'bonus' && (p.bonusParts || {})[who])) continue;
      const v = fields[f.key];
      if (field === 'bonus') {
        const ms = (p.bonusMonths || {})[who] || [12];
        parts.push(ms.length > 1 ? `bonus ${money(s, v / ms.length)} in ${ms.map(k => MONTH_NAMES[k - 1][0].toUpperCase() + MONTH_NAMES[k - 1].slice(1)).join(', ')} (${money(s, v)} a year)`
          : `bonus ${money(s, v)} in ${MONTH_NAMES[ms[0] - 1][0].toUpperCase() + MONTH_NAMES[ms[0] - 1].slice(1)}`);
      } else parts.push(`${f.label.replace(/^monthly /, '').replace(/ per (month|year)$/, '')} ${money(s, f.monthly ? v / 12 : v)}${f.monthly || field === 'allowance' ? ' a month' : ' a year'}`);
    }
    if (parts.length) out.push(`${names[i]}: ${parts.join(', ')}`);
  }
  for (const [who, b] of Object.entries(p.bonusParts || {})) {
    const i = who === 'b' ? 1 : 0;
    const ms = b.months && b.months.length ? b.months : [12];
    const bits = [b.thirteenth === 0 ? '13th month ₱0 (NONE: the legal minimum is one month\'s basic; ask the user if this is right)'
      : b.thirteenth != null ? `13th month ${money(s, b.thirteenth)} in Dec` : '13th month = one month\'s basic, in Dec'];
    if (b.bonus) bits.push(ms.length > 1 ? `other bonuses ${money(s, b.bonus / ms.length)} in ${ms.map(monthShort).join(', ')} (${money(s, b.bonus)} a year)`
      : `other bonuses ${money(s, b.bonus)} in ${monthShort(ms[0])}`);
    const k = out.findIndex(x => x.startsWith(`${names[i]}: `));
    if (k >= 0) out[k] += `, ${bits.join(', ')}`; else out.push(`${names[i]}: ${bits.join(', ')}`);
  }
  for (const c of p.payChanges || []) {
    const y = String(c.text).match(/ \(yearly, #(\d+)\)$/);
    if (y && y[1] !== '1') continue;
    out.push(`from ${monthName(c.from)}: ${y ? c.text.replace(y[0], ' every year') : c.text}`);
  }
  return out.join('; ');
}

// ---------- custom plans ----------
// A custom plan is a projection from scratch: take-home pay from Surplus, and only the costs
// you list (monthly ones and one-offs). Surplus' budget and goals are left out and Surplus
// itself is never changed. Plans are saved by name, so they can be changed and re-run.
//   finance plan list
//   finance plan save <name> --items "monthly 20000 rent; 2027-03 15000 laptop for Sam" [--mode add|replace] [--pay "…"]
//                            [--from 2027-01] [--to 2027-12] [--bonus yes|no|both]
//   finance plan run <name> [--from …] [--to …] [--bonus …] [--people yes] [--no-image]
//   finance plan remove <name> --items "laptop; rent"      take items out (by what they're called; "2026-02 valentine" = that month only)
//   finance plan goals <name>                 add Surplus' savings goals that aren't in the plan yet (one-offs in the goal's month)
//   finance plan aside <name> --how level|per-item   level: free money kept even, bonuses into the pot first
//   finance plan fit <name> [--keep 5000] [--move "ps5; shark"] [--apply yes]   move flexible one-offs later so no one runs short
//   finance plan split <name> --how equal|income   shared costs split equally or in proportion to take-home
//   finance plan pay <name> --changes "Alex salary 28000; Sam bonus 60000 every quarter; Sam reset"
//                            pay used in this plan only (salary, allowance, freelance: per month; other: per year;
//                            bonus: other bonuses, per payout when a timing is given, else per year;
//                            13th month: per year, paid in December, default one month's basic)
//   finance plan delete <name>
// Items: "YYYY-MM amount what" (once) or "monthly amount what [from YYYY-MM] [until YYYY-MM]"
// (every month), each with an optional "for <name>" when one person pays it alone.

const PLANS_FILE = path.join(process.env.XDG_DATA_HOME || path.join(HOME, '.local', 'share'), 'jarvis', 'finance-plans.json');
const MONTH_RE = /^\d{4}-\d{2}$/;

function loadPlans() {
  try { return JSON.parse(fs.readFileSync(PLANS_FILE, 'utf8')); } catch (_) { return {}; }
}
function savePlans(plans) {
  fs.mkdirSync(path.dirname(PLANS_FILE), { recursive: true });
  const tmp = PLANS_FILE + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(plans, null, 2));
  fs.renameSync(tmp, PLANS_FILE);
  savePlans.changed = true;   // published to Surplus when the command ends
}

// Send every plan, worked out, to Surplus for its Roadmap page. Uses its own endpoint, so
// it never overwrites anything else (a phone's edits, payslips). Quiet: used after every
// plan change and by the jarvis-sync timer, so plans follow pay changes within minutes.
async function publishPlans(quiet) {
  let s;
  try { s = FP.normalize(await request('GET', '/api/state')); }
  catch (e) {
    if (offlineError(e)) { if (!quiet) console.log("Surplus isn't running; the plans are sent the next time it is."); return; }
    throw e;
  }
  const all = loadPlans();
  const out = [];
  die.throws = true;
  const log = console.log;
  console.log = () => {};
  try {
    for (const p of Object.values(all)) {
      try { out.push(await runPlan(p, { publish: true }, s)); }
      catch (e) { out.push({ name: p.name, error: e.message }); }
    }
  } finally { die.throws = false; console.log = log; }
  try { await request('PUT', '/api/jarvis-plans', { plans: out }); }
  catch (e) {
    if (/ 404/.test(e.message)) { if (!quiet) console.log('This Surplus is too old to show plans: update it (git pull in finance-planner, then ./bot/install-linux.sh).'); return; }
    throw e;
  }
  if (!quiet) console.log(`Sent ${out.length} plan${out.length === 1 ? '' : 's'} to Surplus: open its Roadmap page (Plans from Jarvis).`);
}
const planKey = name => String(name || '').trim().toLowerCase().replace(/\s+/g, ' ').replace(/\s*plan$/, '') || '';
function findPlan(plans, name) {
  const k = planKey(name);
  if (plans[k]) return k;
  const hits = Object.keys(plans).filter(x => x.includes(k) || k.includes(x));
  return hits.length === 1 ? hits[0] : null;
}
const noPlan = (plans, name) => die(`no plan called "${name}". Saved plans: ${Object.keys(plans).map(k => plans[k].name).join(', ') || 'none yet'}`);

// "monthly 20000 rent from 2027-02 until 2027-08 for Sam" or a one-off ("2027-03 15000 laptop")
function parseItems(text, s, couple) {
  const out = [];
  for (const raw of splitItems(text)) {
    const rec = raw.match(/^(?:monthly|every\s+month|each\s+month|per\s+month|a\s+month)\s*[:,]?\s*(.*)$/i);
    if (!rec) { out.push(...parsePlanned(raw, s, couple)); continue; }
    let rest = rec[1], fromM = null, untilM = null;
    const grab = re => { const m = rest.match(re); if (m) rest = rest.replace(m[0], ' ').replace(/\s+/g, ' ').trim(); return m && m[1]; };
    fromM = grab(/\b(?:from|starting|start)\s+(\d{4}-\d{1,2})\b/i);
    untilM = grab(/\b(?:until|till|to|through|ending)\s+(\d{4}-\d{1,2})\b/i);
    // reuse the one-off parser for amount, what and who, with a stand-in month
    const [p] = parsePlanned(`2000-01 ${rest}`, s, couple);
    const norm = m => (m ? m.replace(/-(\d)$/, '-0$1') : null);
    out.push({ every: 'month', amount: p.amount, what: p.what, owner: p.owner, from: norm(fromM), until: norm(untilM) });
  }
  return out;
}

const itemText = (e, names, couple) => {
  const who = couple && e.owner !== 'joint' ? ` for ${names[e.owner === 'b' ? 1 : 0]}` : '';
  return e.every === 'month'
    ? `monthly ${e.amount} ${e.what}${e.from ? ` from ${e.from}` : ''}${e.until ? ` until ${e.until}` : ''}${who}`
    : `${e.month} ${e.amount} ${e.what}${who}`;
};

function applyPay(p, changes, s) {
  p.pay = p.pay || {};
  p.bonusMonths = p.bonusMonths || {};
  for (const c of changes) {
    const who = c.i ? 'b' : 'a';
    if (c.field === 'raise') {   // on top of the salary in the plan so far (or Surplus')
      const cur = (p.pay[who] || {}).salary != null ? +p.pay[who].salary : +(((who === 'b' ? (s || {}).partner : (s || {}).income) || {}).salary || 0);
      p.pay[who] = Object.assign(p.pay[who] || {}, { salary: Math.round(c.pct != null ? cur * (1 + c.pct / 100) : cur + c.amount * 12) });
      continue;
    }
    if (c.reset) { delete p.pay[who]; delete p.bonusMonths[who]; if (p.bonusParts) delete p.bonusParts[who]; continue; }
    if (c.field === 'thirteenth' || c.field === 'bonus') {
      // 13th month and other bonuses are kept apart (13th in December, others on their own timing)
      p.bonusParts = p.bonusParts || {};
      if (!p.bonusParts[who]) {   // an older plan: its one bonus figure becomes "other bonuses"
        const old = (p.pay[who] || {}).bonus;
        p.bonusParts[who] = old != null ? { bonus: old, months: p.bonusMonths[who] || [12] } : {};
      }
      if (p.pay[who]) delete p.pay[who].bonus;
      delete p.bonusMonths[who];
      const b = p.bonusParts[who];
      if (c.field === 'thirteenth') b.thirteenth = c.amount;
      else {
        if (c.months) b.months = c.months;
        b.bonus = c.months && !c.total ? c.amount * c.months.length : c.amount;   // per payout, unless a total
        if (!b.months) b.months = [12];
      }
      continue;
    }
    const f = INCOME_FIELDS[c.field];
    let yearly = f.monthly ? c.amount * 12 : c.amount;
    if (c.add) yearly += +((p.pay[who] || {})[f.key] != null ? p.pay[who][f.key] : (((who === 'b' ? (s || {}).partner : (s || {}).income) || {})[f.key] || 0));   // "+8000": on top of what's there
    if (c.field === 'bonus') {
      if (c.months) { p.bonusMonths[who] = c.months; if (!c.total) yearly = c.amount * c.months.length; }   // per payout, unless a total
    }
    p.pay[who] = Object.assign(p.pay[who] || {}, { [f.key]: yearly });
  }
}

// "december", "Dec 2027", "2027-12" or "2027-9" -> "2027-12". Without a year: that month in the
// item's own year (ref), or the next one if that is already past.
function looseMonth(text, ref) {
  const t = String(text || '').trim().toLowerCase();
  let m = t.match(/^(\d{4})-(\d{1,2})$/);
  if (m && +m[2] >= 1 && +m[2] <= 12) return `${m[1]}-${m[2].padStart(2, '0')}`;
  m = t.match(/^([a-z]{3,})\.?(?:\s+(?:of\s+)?(\d{4}))?$/);
  const i = m ? MONTH_NAMES.indexOf(m[1].slice(0, 3)) : -1;
  if (i < 0) return null;
  const now = today().slice(0, 7);
  let year = m[2] ? +m[2] : +(ref || now).slice(0, 4);
  let out = `${year}-${String(i + 1).padStart(2, '0')}`;
  if (!m[2] && out < now) out = `${year + 1}-${out.slice(5)}`;
  return out;
}

// Change items in a saved plan in one step: move them to another month and/or change the
// amount. Items are found by words in their names ("ps5" finds both PS5 items); the plan is
// found by name, or by whichever plan has those items when the name is missing or wrong.
async function changeItems(all, planName, a) {
  if (!a.items || a.items === true) die('say which items: --items "ps5" (several: "ps5; laptop")');
  const toText = a.month && a.month !== true ? String(a.month) : (a.to && a.to !== true ? String(a.to) : null);
  const amount = a.amount && a.amount !== true ? +String(a.amount).replace(/[,₱\s]/g, '') : null;
  if (!toText && amount == null) die('say what to change: --month 2027-12 (or "december") and/or --amount 40000');
  if (amount != null && !(amount > 0)) die('--amount must be a number above 0');
  const STOP = new Set(['the', 'a', 'an', 'my', 'our', 'his', 'her', 'plan', 'to', 'buy', 'buying', 'for', 'in', 'of', 'item', 'items']);
  const norm = x => String(x).toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const queries = String(a.items).split(/[;\n]+/).map(w => {
    const mm = w.trim().match(/^(\d{4}-\d{2})\s+(.+)$/);   // "2027-07 ps5": only that month's
    return { month: mm ? mm[1] : null, words: norm(mm ? mm[2] : w).split(' ').filter(x => x && !STOP.has(x)) };
  }).filter(q => q.words.length);
  if (!queries.length) die('say which items by name: --items "ps5"');
  const matches = i => queries.some(q => (!q.month || i.month === q.month) && q.words.every(w => norm(i.what).split(' ').some(t => t.includes(w))));
  let k = planName ? findPlan(all, planName) : null;
  if (!k || !all[k].items.some(matches)) {
    const withIt = Object.keys(all).filter(x => all[x].items.some(matches));
    if (!withIt.length) die(`no plan has an item matching "${a.items}". ${Object.keys(all).map(x => `${all[x].name}: ${all[x].items.map(i => i.what).join(', ')}`).join(' | ') || 'No plans saved.'} Nothing was changed.`);
    if (withIt.length > 1) die(`"${a.items}" is in more than one plan (${withIt.map(x => all[x].name).join(', ')}): say which plan. Nothing was changed.`);
    k = withIt[0];
  }
  const p = all[k];
  const before = JSON.parse(JSON.stringify(p));
  const { state: s } = await getState();
  const couple = !!(s.household && s.household.couple);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const who = i => (couple && i.owner && i.owner !== 'joint' ? ` (${names[i.owner === 'b' ? 1 : 0]}'s)` : '');
  const hits = p.items.filter(matches);
  const now = today().slice(0, 7);
  const lines = [];
  for (const i of hits) {
    const was = [];
    if (toText) {
      const to = looseMonth(toText, i.every === 'month' ? i.from : i.month);
      if (!to) die(`"${toText}" isn't a month: use 2027-12 or a month name like December. Nothing was changed.`);
      if (to < now) die(`${monthName(to)} is already past. Nothing was changed.`);
      if (i.every === 'month') { was.push(`starts ${i.from ? monthName(i.from) : 'from the plan\'s start'} -> ${monthName(to)}`); i.from = to; if (i.until && i.until < to) delete i.until; }
      else { was.push(`${monthName(i.month)} -> ${monthName(to)}`); i.month = to; }
    }
    if (amount != null) { was.push(`${money(s, i.amount)} -> ${money(s, amount)}${i.every === 'month' ? ' a month' : ''}`); i.amount = amount; }
    lines.push(`  - ${i.what}${who(i)}: ${was.join(', ')}`);
  }
  if (a.preview === 'yes' || a.preview === true) {
    console.log(`Preview only, NOTHING saved. In "${p.name}" this would change:\n${lines.join('\n')}\n`);
    await comparePlans(before, p, 'Now', 'With the change', s, { image: false, title: 'Now (A) and with the change (B)' });
    return console.log('\nTo keep it, run the same change again without preview.');
  }
  p.updated = today();
  savePlans(all);
  console.log(`Changed in the plan "${p.name}" (saved; Surplus' Roadmap updates too):\n${lines.join('\n')}\n`);
  return runPlan(p, a['no-image'] !== undefined ? { 'no-image': true } : {});
}

// ---------- charts and exports ----------
// Bars across: one per budget item, with its budget as a tick.
function hbarChart(title, items, peso) {
  const rowH = 30, top = 44, left = IMG_PAD + 190, right = IMG_W - IMG_PAD - 90;
  const hi = Math.max(1, ...items.map(x => Math.max(x.value, x.target || 0)));
  const xw = v => (v / hi) * (right - left);
  let svg = svgText(IMG_PAD, 22, title, { size: 18, weight: 600, family: 'Fraunces' });
  items.forEach((x, i) => {
    const y = top + i * rowH;
    const over = x.target && x.value > x.target;
    svg += svgText(left - 10, y + 15, x.label.length > 26 ? x.label.slice(0, 25) + '…' : x.label, { size: 12, fill: IMG.ink2, anchor: 'end' }) +
      svgRect(left, y + 4, xw(x.value), 16, over ? IMG.critical : IMG.blue, 3) +
      svgText(left + xw(x.value) + 8, y + 16, peso(x.value), { size: 11, fill: IMG.muted });
    if (x.target) svg += `<line x1="${left + xw(x.target)}" x2="${left + xw(x.target)}" y1="${y + 1}" y2="${y + 23}" stroke="${IMG.ink}" stroke-width="2"/>`;
  });
  const ly = top + items.length * rowH + 18;
  svg += svgRect(IMG_PAD, ly - 10, 12, 12, IMG.blue) + svgText(IMG_PAD + 18, ly, 'Spent', { size: 12, fill: IMG.ink2 }) +
    svgRect(IMG_PAD + 80, ly - 10, 12, 12, IMG.critical) + svgText(IMG_PAD + 98, ly, 'Over budget', { size: 12, fill: IMG.ink2 }) +
    `<line x1="${IMG_PAD + 200}" x2="${IMG_PAD + 200}" y1="${ly - 12}" y2="${ly + 2}" stroke="${IMG.ink}" stroke-width="2"/>` + svgText(IMG_PAD + 208, ly, 'Budget', { size: 12, fill: IMG.ink2 });
  return { svg, height: ly + 12 };
}

// Columns up: one per month, with an optional line (e.g. the budget).
function vbarChart(title, rows, peso, lineLabel) {
  const top = 40, h = 220, left = IMG_PAD + 56, right = IMG_W - IMG_PAD, n = Math.max(1, rows.length);
  const hi = Math.max(1, ...rows.map(r => Math.max(r.value, r.line || 0))) * 1.08;
  const y = v => top + h - (v / hi) * h, colW = (right - left) / n;
  let svg = svgText(IMG_PAD, 22, title, { size: 18, weight: 600, family: 'Fraunces' });
  for (let i = 0; i <= 4; i++) { const v = hi * i / 4; svg += `<line x1="${left}" x2="${right}" y1="${y(v)}" y2="${y(v)}" stroke="${IMG.grid}"/>` + svgText(left - 8, y(v) + 4, peso(v), { size: 11, fill: IMG.muted, anchor: 'end' }); }
  rows.forEach((r, i) => {
    const bw = colW * 0.62, x = left + i * colW + colW * 0.19;
    svg += svgRect(x, y(r.value), bw, top + h - y(r.value), r.line && r.value > r.line ? IMG.critical : IMG.blue, 2) +
      svgText(x + bw / 2, top + h + 18, r.short, { size: 11, fill: IMG.muted, anchor: 'middle' });
  });
  if (lineLabel && rows.some(r => r.line)) {
    svg += `<polyline points="${rows.map((r, i) => `${(left + i * colW + colW / 2).toFixed(1)},${y(r.line || 0).toFixed(1)}`).join(' ')}" fill="none" stroke="${IMG.good}" stroke-width="2.5"/>`;
    svg += `<line x1="${IMG_PAD}" x2="${IMG_PAD + 22}" y1="${top + h + 40}" y2="${top + h + 40}" stroke="${IMG.good}" stroke-width="2.5"/>` + svgText(IMG_PAD + 30, top + h + 44, lineLabel, { size: 12, fill: IMG.ink2 });
  }
  return { svg, height: top + h + 56 };
}

// --month 2026-11 | --year 2026 | --from 2026-01 --to 2026-06; default: this year so far.
function periodOf(a) {
  const now = today();
  if (a.month && a.month !== true) { if (!MONTH_RE.test(a.month)) die('--month should look like 2026-11'); return { from: a.month, to: a.month, label: monthName(a.month) }; }
  if (a.year && a.year !== true) { if (!/^\d{4}$/.test(a.year)) die('--year should look like 2026'); return { from: `${a.year}-01`, to: `${a.year}-12`, label: String(a.year) }; }
  const from = a.from && a.from !== true ? a.from : `${now.slice(0, 4)}-01`, to = a.to && a.to !== true ? a.to : now.slice(0, 7);
  if (!MONTH_RE.test(from) || !MONTH_RE.test(to)) die('--from and --to should look like 2026-01');
  return { from, to, label: from === to ? monthName(from) : `${monthName(from)} to ${monthName(to)}` };
}
const inPeriod = (d, per) => String(d || '').slice(0, 7) >= per.from && String(d || '').slice(0, 7) <= per.to;
const monthsOf = per => { const out = []; for (let m = per.from; m <= per.to; m = FP.addMonths(`${m}-01`, 1)) out.push(m); return out; };
const shortMonth = mo => new Date(`${mo}-15T12:00:00`).toLocaleDateString('en', { month: 'short' }) + ` '${mo.slice(2, 4)}`;

// The data sheets Surplus holds, for a period.
function dataSheets(s, per, which) {
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const who = w => (w === 'b' ? names[1] : w === 'a' ? names[0] : 'Shared');
  const item = id => (s.expenses || []).find(e => e.id === id);
  const out = [];
  if (which.has('spending')) {
    const tx = (s.transactions || []).filter(t => inPeriod(t.date, per)).sort((x, y) => String(x.date).localeCompare(String(y.date)));
    const rows = [['Date', 'Budget item', 'Type', 'Amount', 'Paid by', 'Note', 'Source']].concat(tx.map(t => {
      const e = item(t.expenseId) || {};
      return [t.date, e.name || 'Uncategorised', e.type || '', +t.amount || 0, who(t.by), t.note || '', t.source || ''];
    }));
    rows.push(['Total', '', '', tx.reduce((x, t) => x + (+t.amount || 0), 0)]);
    out.push({ name: 'Spending', rows, money: ['Amount'] });
    const months = monthsOf(per);
    const by = (s.expenses || []).map(e => [e.name, e.type, +e.monthly || 0].concat(months.map(mo => tx.filter(t => t.expenseId === e.id && t.date.startsWith(mo)).reduce((x, t) => x + (+t.amount || 0), 0))));
    const un = months.map(mo => tx.filter(t => !item(t.expenseId) && t.date.startsWith(mo)).reduce((x, t) => x + (+t.amount || 0), 0));
    if (un.some(v => v)) by.push(['Uncategorised', '', 0].concat(un));
    const head = ['Budget item', 'Type', 'Budget a month'].concat(months.map(monthName));
    out.push({ name: 'By item and month', rows: [head].concat(by, [['Total', '', by.reduce((x, r) => x + r[2], 0)].concat(months.map((_, i) => by.reduce((x, r) => x + r[3 + i], 0)))]), money: head.slice(2) });
  }
  if (which.has('statements')) {
    const rows = [['Statement', 'Account', 'Date', 'Description', 'Amount', 'Status', 'Budget item']];
    for (const st of s.statements || []) for (const t of st.txns || []) {
      if (!inPeriod(t.date, per)) continue;
      const acct = (s.accounts || []).find(x => x.id === st.accountId);
      rows.push([`${st.bank || 'Bank'}${st.last4 ? ' ••' + st.last4 : ''} ${st.periodStart || ''} to ${st.periodEnd || ''}`, acct ? acct.name : '', t.date, t.desc, +t.amount || 0,
        { logged: 'Already logged', transfer: 'Transfer', salary: 'Pay', income: 'Money in', new: 'Not logged yet', added: 'Added', skipped: 'Not spending' }[t.status] || t.status, (item(t.expenseId) || {}).name || '']);
    }
    out.push({ name: 'Statements', rows, money: ['Amount'] });
  }
  if (which.has('payslips')) {
    const ps = (s.payslips || []).filter(p => inPeriod(p.payDate, per)).sort((x, y) => String(x.payDate).localeCompare(String(y.payDate)));
    const rows = [['Pay date', 'Person', 'Employer', 'Period', 'Basic', 'Gross', 'SSS', 'PhilHealth', 'Pag-IBIG', 'Tax', 'Net', 'Confirmed']].concat(ps.map(p =>
      [p.payDate, who(p.who), p.employer || '', `${p.periodStart || ''} to ${p.periodEnd || ''}`, +p.basic || 0, +p.gross || 0, +p.sss || 0, +p.philhealth || 0, +p.pagibig || 0, +p.tax || 0, +p.net || 0, p.confirmed ? 'yes' : 'no']));
    rows.push(['Total', '', '', ''].concat([4, 5, 6, 7, 8, 9, 10].map(c => ps.length ? rows.slice(1).reduce((x, r) => x + r[c], 0) : 0)));
    out.push({ name: 'Payslips', rows, money: ['Basic', 'Gross', 'SSS', 'PhilHealth', 'Pag-IBIG', 'Tax', 'Net'] });
  }
  if (which.has('accounts')) {
    const kinds = FP.ACCOUNT_KINDS || {};
    const rows = [['Account', 'Type', 'Whose', 'Balance', 'Rate']].concat((s.accounts || []).map(x => [x.name, (kinds[x.kind] || {}).label || x.kind, who(x.owner), ((kinds[x.kind] || {}).bucket === 'debt' ? -1 : 1) * (+x.balance || 0), x.rate ? `${+(x.rate * 100).toFixed(2)}%` : '']));
    out.push({ name: 'Accounts', rows, money: ['Balance'] });
    const snaps = (s.snapshots || []).filter(x => x.date >= per.from.slice(0, 4) - 10 + '');
    out.push({ name: 'Net worth', rows: [['Month', 'Net worth', 'Assets', 'Debts']].concat(snaps.map(x => [x.date, +x.netWorth || 0, +x.assets || 0, +x.liabilities || 0])), money: ['Net worth', 'Assets', 'Debts'] });
  }
  if (which.has('budget')) {
    const rows = [['Budget item', 'Type', 'Whose', 'Budget a month']].concat((s.expenses || []).map(e => [e.name, e.type, who(e.owner === 'joint' ? 'joint' : e.owner), +e.monthly || 0]));
    rows.push(['Total', '', '', rows.slice(1).reduce((x, r) => x + r[3], 0)]);
    out.push({ name: 'Budget', rows, money: ['Budget a month'] });
  }
  return out;
}

// A saved plan's breakdown as sheets: the same lines and tables Jarvis shows.
async function planSheets(p, s) {
  const d = await planNumbers(p, s);
  const b = d.breakdown;
  const table = t => [t.cols.map(c => c[1])].concat(t.rows.map(r => t.cols.map(([k]) => (k === 'label' ? r.label : r[k]))));
  const out = [{ name: `${p.name}`.slice(0, 31), rows: [[`${p.name}: ${b.title}`]].concat(b.lines.map(l => [l.replace(/:$/, '').trim()]), [[''], ['What this means']], b.means.map(l => [l.replace(/^\s*-\s*/, '')])) }];
  out.push({ name: 'Set-aside plan', rows: table(b.table), money: b.table.cols.slice(1).map(c => c[1]) });
  if (b.people) out.push({ name: "Each person's part", rows: table(b.people), money: b.people.cols.slice(1).map(c => c[1]) });
  return out;
}

const EXPORT_DIR = () => expand(conf.exportDir || (fs.existsSync(path.join(HOME, 'Documents')) ? '~/Documents/Jarvis Exports' : '~/.local/share/jarvis/exports'));
const stampNow = () => { const d = new Date(), two = x => String(x).padStart(2, '0'); return `${d.getFullYear()}${two(d.getMonth() + 1)}${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}`; };
const fileSafe = t => String(t).replace(/[^\w.\- ]+/g, '').replace(/\s+/g, '-').toLowerCase().slice(0, 60);

// finance export spending|statements|payslips|accounts|budget|all|plan|compare|backup
//   [--month 2026-11 | --year 2026 | --from 2026-01 --to 2026-06] [--format xlsx|csv] [--plan "A"] [--with "B"] [--charts yes]
async function exportData(a) {
  const what = String(a._[1] || 'all').toLowerCase();
  const { state: s } = await getState();
  const dir = EXPORT_DIR();
  fs.mkdirSync(dir, { recursive: true });
  const stamp = stampNow();
  if (what === 'backup') {
    const file = path.join(dir, `surplus-backup-${stamp}.json`);
    fs.writeFileSync(file, JSON.stringify(s, null, 1));
    return console.log(`Saved a full Surplus backup (everything in the app, without its access key): ${file}\nTo merge it back: Surplus > Spend page > "Merge a file from the bot".`);
  }
  let x;
  try { x = require(path.join(DIR, 'bot', 'lib', 'xlsx.js')); } catch (_) { die('this Surplus is too old to export: update it (git pull in finance-planner).'); }
  const format = /csv/i.test(a.format || '') ? 'csv' : 'xlsx';
  let sheets, base, about;
  const DATA = { spending: ['spending'], statements: ['statements'], payslips: ['payslips'], accounts: ['accounts'], 'net-worth': ['accounts'], networth: ['accounts'], budget: ['budget'], all: ['spending', 'statements', 'payslips', 'accounts', 'budget'] };
  if (DATA[what]) {
    const per = periodOf(a);
    sheets = dataSheets(s, per, new Set(DATA[what]));
    base = `surplus-${what}-${fileSafe(per.label)}`;
    about = `${what === 'all' ? 'Spending, statements, payslips, accounts and budget' : what[0].toUpperCase() + what.slice(1)} for ${per.label}`;
  } else if (what === 'plan' || what === 'plans') {
    const all = loadPlans();
    const keys = a.plan && a.plan !== true ? [findPlan(all, String(a.plan))] : Object.keys(all);
    if (!keys.length || !keys[0]) a.plan ? noPlan(all, String(a.plan)) : die('no plans saved yet');
    sheets = [];
    for (const k of keys) sheets.push(...await planSheets(all[k], s));
    base = `plan-${fileSafe(keys.length === 1 ? all[keys[0]].name : 'all-plans')}`;
    about = keys.length === 1 ? `The plan "${all[keys[0]].name}"` : `All ${keys.length} plans`;
  } else if (what === 'compare') {
    const all = loadPlans();
    const k1 = findPlan(all, String(a.plan || '')), k2 = findPlan(all, String(a.with || ''));
    if (!k1 || !k2) die('name both plans: finance export compare --plan "Plan A" --with "Plan B"');
    const r = await comparePlans(all[k1], all[k2], all[k1].name, all[k2].name, s, { quiet: true });
    sheets = [
      { name: 'A vs B', rows: [['', `A: ${r.la}`, `B: ${r.lb}`, 'B − A']].concat(r.facts, [[''], ["What's different"]], r.diff.map(d => [d])) },
      { name: 'Month by month', rows: [r.cols.map(c => c[1])].concat(r.rows.map(q => r.cols.map(([k]) => (k === 'label' ? q.label : q[k])))), money: r.cols.slice(1).map(c => c[1]) }
    ];
    base = `compare-${fileSafe(`${r.la}-vs-${r.lb}`)}`;
    about = `"${r.la}" compared with "${r.lb}"`;
  } else die('export what: spending, statements, payslips, accounts, budget, all, plan, compare or backup');
  let saved;
  if (format === 'xlsx') {
    saved = path.join(dir, `${base}-${stamp}.xlsx`);
    fs.writeFileSync(saved, x.build(sheets));
  } else {
    saved = path.join(dir, `${base}-${stamp}`);
    fs.mkdirSync(saved, { recursive: true });
    for (const sh of sheets) fs.writeFileSync(path.join(saved, `${fileSafe(sh.name) || 'sheet'}.csv`), x.csv(sh.rows));
  }
  console.log(`${about}: saved as ${format === 'xlsx' ? 'an Excel file' : 'CSV files (one per sheet)'} with ${sheets.length} sheet${sheets.length === 1 ? '' : 's'} (${sheets.map(sh => `${sh.name}, ${Math.max(0, sh.rows.length - 1)} rows`).join('; ')}).\n${format === 'xlsx' ? 'File' : 'Folder'}: ${saved}`);
  if (a.charts === 'yes' || a.charts === true) {
    const kinds = what === 'payslips' ? ['income'] : what === 'accounts' || what === 'networth' || what === 'net-worth' ? ['networth'] : DATA[what] ? ['spending', 'trend', 'networth'] : [];
    for (const k of kinds) await chart(Object.assign({}, a, { _: ['chart', k] }));
    if (what === 'plan' || what === 'compare') console.log('(Plan charts: finance_plan_breakdown or finance_plan_compare make the image.)');
  }
}

// finance chart spending|trend|networth|income [--month|--year|--from --to]
async function chart(a) {
  const kind = String(a._[1] || '').toLowerCase();
  const { state: s } = await getState();
  const now = today();
  const m = v => money(s, v);
  if (kind === 'spending') {
    const mo = a.month && a.month !== true ? a.month : now.slice(0, 7);
    const sm = FP.monthSummary(s, mo, now);
    const items = sm.items.filter(x => x.spent > 0 || x.target > 0).sort((x, y) => y.spent - x.spent).slice(0, 18).map(x => ({ label: x.name, value: x.spent, target: x.target }));
    if (!items.length) return console.log(`Nothing spent or budgeted in ${monthName(mo)}.`);
    console.log(`Spending by budget item, ${monthName(mo)}: ${m(sm.spent)} of ${m(sm.target)} budgeted.`);
    return console.log(saveImage([peso => hbarChart(`Spending by item, ${monthName(mo)}`, items, peso)], `Spending, ${monthName(mo)}`, 'chart-spending'));
  }
  if (kind === 'trend') {
    const per = a.month || a.year || a.from ? periodOf(a) : { from: FP.addMonths(`${now.slice(0, 7)}-01`, -11), to: now.slice(0, 7) };
    const rows = monthsOf(per).map(mo => { const sm = FP.monthSummary(s, mo, now); return { short: shortMonth(mo), value: sm.spent, line: sm.target, month: mo }; });
    console.log(`Spending each month, ${monthName(per.from)} to ${monthName(per.to)}: ${rows.map(r => `${r.short} ${m(r.value)}`).join(', ')}.`);
    return console.log(saveImage([peso => vbarChart('Spending each month', rows, peso, 'Budget')], 'Spending trend', 'chart-trend'));
  }
  if (kind === 'networth' || kind === 'net-worth') {
    const snaps = (s.snapshots || []).filter(x => x.date && isFinite(x.netWorth)).sort((x, y) => x.date.localeCompare(y.date));
    if (snaps.length < 2) return console.log('Net worth needs at least two monthly check-ins (Surplus > Monitor, or a bank statement linked to an account adds one).');
    const rows = snaps.map(x => ({ short: shortMonth(x.date), running: x.netWorth }));
    console.log(`Net worth: ${m(snaps[0].netWorth)} in ${monthName(snaps[0].date)} to ${m(snaps[snaps.length - 1].netWorth)} in ${monthName(snaps[snaps.length - 1].date)}.`);
    return console.log(saveImage([peso => compareChart([{ rows, label: 'Net worth', color: IMG.good }], peso, 'Net worth over time')], 'Net worth', 'chart-networth'));
  }
  if (kind === 'income') {
    const ps = s.payslips || [];
    if (!ps.length) return console.log('No payslips yet.');
    const months = [...new Set(ps.map(p => String(p.payDate).slice(0, 7)))].sort().slice(-12);
    const names = (s.household && s.household.names) || ['You', 'Partner'];
    const series = ['a', 'b'].filter(w => ps.some(p => p.who === w)).map((w, i) => ({ label: `${names[w === 'b' ? 1 : 0]}: take-home`, color: i ? IMG.blue : IMG.good,
      rows: months.map(mo => ({ short: shortMonth(mo), running: ps.filter(p => p.who === w && String(p.payDate).startsWith(mo)).reduce((t, p) => t + (+p.net || 0), 0) })) }));
    console.log(`Take-home from payslips, ${monthName(months[0])} to ${monthName(months[months.length - 1])}.`);
    return console.log(saveImage([peso => compareChart(series, peso, 'Take-home from payslips')], 'Income', 'chart-income'));
  }
  die('which chart: spending (by item, one month), trend (spending each month), networth, income (payslips)');
}

// ---------- MP2 and government loans ----------
// Rates checked December 2026; each can be overridden (--rate). They change, so say so.
const RATES = {
  mp2: { rate: 7.12, note: 'MP2 dividend for 2025 (declared Feb 2026; 2024 was 7.10%). Not guaranteed: declared each year after it ends.' },
  sss: { rate: 8, months: 24, fee: 1, label: 'SSS salary loan', note: '8% a year on the diminishing balance, 1% service fee taken from the proceeds, 24 monthly payments (SSS cut it from 10% in 2025; renewals after a penalty condonation are 10%).' },
  mpl: { rate: 10.5, months: 24, fee: 0, label: 'Pag-IBIG multi-purpose loan', note: '10.5% a year, 12, 24 or 36 months, up to 80-90% of your total Pag-IBIG savings (check Virtual Pag-IBIG for your exact limit).' },
  housing: { months: 360, fee: 0, label: 'Pag-IBIG housing loan', note: 'Promo rates for applications until Dec 31, 2026: 4.5% up to ₱2.5M, 5.75% above (to ₱10M), fixed 3 years, then repriced; socialized housing 3% (use --rate 3). Payments are usually capped around 35% of gross pay.' }
};
const amort = (P, ratePct, n) => { const r = ratePct / 100 / 12; return r ? P * r / (1 - Math.pow(1 + r, -n)) : P / n; };
const numArg = (v, what) => { const x = +String(v == null ? '' : v).replace(/[,₱\s]/g, '').replace(/k$/i, '000'); if (v != null && v !== true && !(x >= 0)) die(`${what} should be a number`); return v == null || v === true ? null : x; };

// MP2: contributions at the start of each month, dividends on the average balance of the year,
// added to the savings (compounded) or paid out every year (--payout yearly). Matures in 5 years.
async function mp2(a) {
  const { state: s } = await getState();
  const m = x => money(s, x);
  const monthly = numArg(a.monthly, '--monthly') || 0, lump = numArg(a.lump, '--lump') || 0;
  if (!monthly && !lump) die('say how much: --monthly 1000 and/or --lump 50000');
  if (monthly && monthly < 500) die('MP2 needs at least ₱500 a month');
  const years = Math.max(1, Math.min(20, numArg(a.years, '--years') || 5));
  const rate = numArg(a.rate, '--rate') ?? RATES.mp2.rate;
  const payout = /^(year|yearly|annual|payout)/i.test(String(a.payout || '')) ? 'yearly' : 'compounded';
  let bal = lump, put = lump, paid = 0;
  const rows = [];
  for (let y = 1; y <= years; y++) {
    let sumBal = 0, putY = y === 1 ? lump : 0;
    for (let i = 0; i < 12; i++) { bal += monthly; putY += monthly; sumBal += bal; }
    put += 12 * monthly;
    const div = Math.round(rate / 100 * sumBal / 12 * 100) / 100;
    if (payout === 'compounded') bal += div; else paid += div;
    rows.push({ y, putY, div, bal });
  }
  const earned = rows.reduce((t, r) => t + r.div, 0);
  console.log(`MP2: ${monthly ? `${m(monthly)} a month` : ''}${monthly && lump ? ' plus ' : ''}${lump ? `${m(lump)} at the start` : ''} for ${years} years at ${rate}% a year, dividends ${payout === 'compounded' ? 'added to the savings (compounded)' : 'paid out every year'}. Final figures: repeat them exactly.\n`);
  console.log('  Year   Put in this year   Dividend   Balance');
  for (const r of rows) console.log(`  ${String(r.y).padEnd(5)}  ${m(r.putY).padStart(16)}  ${m(r.div).padStart(9)}  ${m(r.bal).padStart(9)}`);
  console.log(`\n  You put in ${m(put)}; dividends ${m(earned)}${payout === 'yearly' ? ' (paid out to you over the years)' : ''}. At maturity you get ${m(payout === 'compounded' ? bal : bal)}${payout === 'yearly' ? ` back, plus the ${m(paid)} already paid out` : ''}.`);
  console.log(`  MP2 dividends are tax-free. Money is locked for ${years === 5 ? 'the 5 years' : `${years} years (MP2 matures after 5; this assumes you roll it over)`} except for specific reasons.`);
  console.log(`  Rate: ${RATES.mp2.note}`);
  if (a.plan && a.plan !== true && monthly) await addLoanToPlan(a, s, `MP2 savings`, monthly, years * 12);
}

// A loan's payment and cost: SSS salary loan, Pag-IBIG multi-purpose or housing loan, or any bank/car loan.
async function loan(a) {
  const { state: s } = await getState();
  const m = x => money(s, x);
  const type = String(a._[1] || '').toLowerCase().replace(/[^a-z]/g, '');
  const kind = /^sss|salary/.test(type) ? 'sss' : /mpl|multi|pagibigloan|cash/.test(type) ? 'mpl' : /hous|home|pagibighouse|pagibighome/.test(type) ? 'housing' : /car|auto|bank|personal|other/.test(type) ? 'bank' : null;
  if (!kind) die('which loan: finance loan sss|mpl|housing|car|bank --amount 40000 [--months 24] [--rate 8]');
  const P = numArg(a.amount, '--amount');
  if (!(P > 0)) die('say the loan amount: --amount 40000');
  const d = RATES[kind] || { months: 60, fee: 0, label: type === 'car' ? 'Car loan' : 'Bank loan' };
  let months = numArg(a.months, '--months') || (numArg(a.years, '--years') ? numArg(a.years, '--years') * 12 : d.months);
  let rate = numArg(a.rate, '--rate');
  if (rate == null) rate = kind === 'housing' ? (P <= 2500000 ? 4.5 : 5.75) : d.rate;
  if (rate == null) die('give the bank\'s rate: --rate 9 (a year); add --addon yes if it is an add-on rate (common for car loans)');
  if (kind === 'mpl' && ![12, 24, 36].includes(months)) die('Pag-IBIG multi-purpose loans are 12, 24 or 36 months');
  if (kind === 'housing' && months > 360) die('Pag-IBIG housing loans go up to 30 years');
  const addon = a.addon === 'yes' || a.addon === true;
  const pay = addon ? (P + P * rate / 100 * months / 12) / months : amort(P, rate, months);
  const fee = P * (d.fee || 0) / 100;
  const total = pay * months;
  // yearly schedule
  let bal = P;
  const years = [];
  for (let i = 0; i < months; i++) {
    const int = addon ? P * rate / 100 / 12 : bal * rate / 100 / 12;
    const prin = pay - int;
    bal = Math.max(0, bal - prin);
    const y = Math.floor(i / 12);
    years[y] = years[y] || { y: y + 1, int: 0, prin: 0, bal: 0 };
    years[y].int += int; years[y].prin += prin; years[y].bal = bal;
  }
  const inc = incomeSplit(FP.buildPlan(s));
  const takeHome = inc.reduce((t, e) => t + e.regular, 0);
  console.log(`${d.label}: ${m(P)} over ${months} months at ${rate}% a year${addon ? ' (add-on rate)' : ' on the diminishing balance'}. Final figures: repeat them exactly.\n`);
  console.log(`  Monthly payment: ${money(s, pay)}${fee ? `\n  Service fee: ${m(fee)}, so you receive ${m(P - fee)}` : ''}`);
  console.log(`  Total paid: ${m(total)}, of which interest ${m(total - P)}${fee ? ` (plus the ${m(fee)} fee)` : ''}.`);
  if (addon) console.log(`  An add-on rate of ${rate}% costs about the same as ${(() => { let lo = 0, hi = 60; for (let i = 0; i < 60; i++) { const mid = (lo + hi) / 2; if (amort(P, mid, months) < pay) lo = mid; else hi = mid; } return lo.toFixed(1); })()}% on the diminishing balance.`);
  if (takeHome) console.log(`  That is ${Math.round(pay / takeHome * 100)}% of the household's regular take-home (${m(takeHome)} a month)${inc.length > 1 ? `, or ${inc.map(e => `${Math.round(pay / e.regular * 100)}% of ${e.name}'s`).join(', ')} alone` : ''}.`);
  if (years.length > 1) {
    console.log('\n  Year   Interest   Principal   Still owed');
    for (const r of years) console.log(`  ${String(r.y).padEnd(5)}  ${m(r.int).padStart(9)}  ${m(r.prin).padStart(10)}  ${m(r.bal).padStart(11)}`);
  }
  if (RATES[kind]) console.log(`\n  Rate: ${RATES[kind].note}`);
  if (a.plan && a.plan !== true) await addLoanToPlan(a, s, a.what && a.what !== true ? String(a.what) : `${d.label} payment`, Math.round(pay), months);
}

// Put a loan payment (or MP2 contribution) into a saved plan as a monthly cost for its term.
async function addLoanToPlan(a, s, what, amount, months) {
  const all = loadPlans();
  const k = findPlan(all, String(a.plan));
  if (!k) noPlan(all, String(a.plan));
  const p = all[k];
  const from = a.starting && a.starting !== true ? looseMonth(a.starting, p.from) : FP.addMonths(`${today().slice(0, 7)}-01`, 1);
  if (!from) die(`"${a.starting}" isn't a month`);
  const until = FP.addMonths(`${from}-01`, months - 1);
  let owner = 'joint';
  if (a.for && a.for !== true) { const i = whoIndex(s, a.for); if (i < 0) die(`no one called "${a.for}"`); owner = i ? 'b' : 'a'; }
  p.items = p.items.filter(i => !(i.every === 'month' && i.what.toLowerCase() === what.toLowerCase())).concat([{ every: 'month', amount, what, owner, from, until }]);
  p.updated = today();
  savePlans(all);
  console.log(`\nAdded to "${p.name}": ${what} ${money(s, amount)} a month from ${monthName(from)} until ${monthName(until)}. If the loan pays for a one-off already in the plan, lower or remove that one-off (finance_plan_change / finance_plan_remove).`);
}

// A plan's figures without printing anything (the same data Surplus' Roadmap gets).
const planNumbers = (p, s, period) => runPlan(p, Object.assign({ publish: true }, period || {}), s);

// Two versions of a plan side by side: A/B testing, or a change before it is saved.
async function comparePlans(A, B, la, lb, s, { image = true, title, quiet = false } = {}) {
  const log = quiet ? () => {} : console.log;
  let x = await planNumbers(A, s), y = await planNumbers(B, s);
  if (x.from !== y.from || x.to !== y.to) {   // same months for both, so the totals compare
    const period = { from: x.from < y.from ? x.from : y.from, to: x.to > y.to ? x.to : y.to };
    x = await planNumbers(A, s, period); y = await planNumbers(B, s, period);
  }
  const m = v => money(s, v);
  const sgn = v => `${v > 0 ? '+' : v < 0 ? '−' : ''}${money(s, Math.abs(v))}`;
  const short = mo => new Date(`${mo}-15T12:00:00`).toLocaleDateString('en', { month: 'short' }) + ` '${mo.slice(2, 4)}`;
  const sum = (r, k) => r.rows.reduce((t, q) => t + (q[k] || 0), 0);
  const end = r => (r.rows.length ? r.rows[r.rows.length - 1].saved : 0);
  const shortMonths = r => r.rows.filter(q => q.free < 0 || (q.per || []).some(z => z.free < 0)).map(q => monthName(q.month));
  const lowest = (r, k) => Math.min(...r.rows.map(q => q.per[k].free));
  log(`${title || `Comparing "${la}" (A) with "${lb}" (B)`}. Final figures: repeat them exactly, don't recalculate.\n`);
  const facts = [
    ['Period', `${monthName(x.from)} to ${monthName(x.to)}`, `${monthName(y.from)} to ${monthName(y.to)}`, ''],
    ['Take-home', m(sum(x, 'pay')), m(sum(y, 'pay')), sgn(sum(y, 'pay') - sum(x, 'pay'))],
    ['Monthly costs', m(sum(x, 'spend')), m(sum(y, 'spend')), sgn(sum(y, 'spend') - sum(x, 'spend'))],
    ['One-offs', m(sum(x, 'due')), m(sum(y, 'due')), sgn(sum(y, 'due') - sum(x, 'due'))],
    ['Free to save', m(sum(x, 'free')), m(sum(y, 'free')), sgn(sum(y, 'free') - sum(x, 'free'))],
    ['Savings by the end', m(end(x)), m(end(y)), sgn(end(y) - end(x))],
    ['Tightest month', `${monthName(x.tightest.month)}, ${m(x.tightest.free)} free`, `${monthName(y.tightest.month)}, ${m(y.tightest.free)} free`, sgn(y.tightest.free - x.tightest.free)]
  ];
  (x.names || []).forEach((n, k) => { if (x.names.length > 1) facts.push([`${n}: lowest free month`, m(lowest(x, k)), m(lowest(y, k)), sgn(lowest(y, k) - lowest(x, k))]); });
  facts.push(['Months someone is short', shortMonths(x).join(', ') || 'none', shortMonths(y).join(', ') || 'none', '']);
  const w = [0, 1, 2, 3].map(i => Math.max(...facts.map(f => f[i].length), ['', 'A', 'B', 'B − A'][i].length));
  const line = f => `  ${f[0].padEnd(w[0])}  ${f[1].padStart(w[1])}  ${f[2].padStart(w[2])}  ${f[3].padStart(w[3])}`;
  log(line(['', 'A', 'B', 'B − A']));
  for (const f of facts) log(line(f));
  // what is different between them
  const key = i => `${i.every === 'month' ? 'm' : 'o'}|${i.what.toLowerCase()}`;
  const ia = new Map(A.items.map(i => [key(i), i])), ib = new Map(B.items.map(i => [key(i), i]));
  const when = i => (i.every === 'month' ? `${m(i.amount)} a month${i.from ? ` from ${monthName(i.from)}` : ''}${i.until ? ` until ${monthName(i.until)}` : ''}` : `${m(i.amount)} in ${monthName(i.month)}`);
  const diff = [];
  for (const [k, i] of ia) if (!ib.has(k)) diff.push(`only in A: ${i.what}, ${when(i)}`);
  for (const [k, i] of ib) if (!ia.has(k)) diff.push(`only in B: ${i.what}, ${when(i)}`);
  for (const [k, i] of ia) { const j = ib.get(k); if (j && when(i) !== when(j)) diff.push(`${i.what}: A ${when(i)}, B ${when(j)}`); }
  const pa = describePay(A, s), pb = describePay(B, s);
  if (pa !== pb) diff.push(`pay: A ${pa || 'as in Surplus'}; B ${pb || 'as in Surplus'}`);
  log(`\nWhat's different:${diff.length ? '\n' + diff.map(d => `  - ${d}`).join('\n') : ' nothing in the items or pay.'}`);
  // month by month
  const months = [...new Set(x.rows.map(r => r.month).concat(y.rows.map(r => r.month)))].sort();
  const at = (r, mo) => r.rows.find(q => q.month === mo);
  const rows = months.map(mo => { const p1 = at(x, mo), p2 = at(y, mo); return { label: monthName(mo), short: short(mo), a: p1 ? p1.free : null, b: p2 ? p2.free : null, d: p1 && p2 ? p2.free - p1.free : null, sa: p1 ? p1.saved : null, sb: p2 ? p2.saved : null }; });
  const cols = [['label', 'Month'], ['a', 'A: free to save'], ['b', 'B: free to save'], ['d', 'B − A'], ['sa', 'A: savings so far'], ['sb', 'B: savings so far']];
  const cell = (r, k) => (k === 'label' ? r.label : r[k] == null ? '–' : k === 'd' ? sgn(r[k]) : m(r[k]));
  const cw = cols.map(([k, h]) => Math.max(h.length, ...rows.map(r => cell(r, k).length)));
  log('\nMonth by month:');
  log(cols.map(([, h], i) => (i ? h.padStart(cw[i]) : h.padEnd(cw[i]))).join('  '));
  for (const r of rows) log(cols.map(([k], i) => (i ? cell(r, k).padStart(cw[i]) : cell(r, k).padEnd(cw[i]))).join('  '));
  const better = end(y) - end(x);
  log(`\nIn short: B ends with ${better === 0 ? 'the same savings as' : `${m(Math.abs(better))} ${better > 0 ? 'more' : 'less'} than`} A by ${monthName(months[months.length - 1])}; ` +
    `its tightest month has ${m(Math.abs(y.tightest.free - x.tightest.free))} ${y.tightest.free >= x.tightest.free ? 'more' : 'less'} free${shortMonths(y).length ? `, and someone is short in ${shortMonths(y).length} month${shortMonths(y).length === 1 ? '' : 's'}` : ''}.`);
  const result = { x, y, facts, rows, cols, diff, la, lb };
  if (!image || quiet) return result;
  const rowsImg = rows.map(r => Object.assign({}, r, { a: r.a ?? 0, b: r.b ?? 0, d: r.d == null ? '–' : sgn(r.d), sa: r.sa ?? 0, sb: r.sb ?? 0 }));
  const factTable = facts.map(f => ({ label: f[0], A: f[1], B: f[2], D: f[3] }));
  const factCols = [['label', ''], ['A', `A: ${la}`.slice(0, 28)], ['B', `B: ${lb}`.slice(0, 28)], ['D', 'B − A']];
  const sections = [
    headed('A against B', forecastTable(factTable.concat([{ label: '', A: '', B: '', D: '' }]), factCols, v => v)),
    peso => compareChart([{ rows: rows.map(r => ({ short: r.short, running: r.sa ?? 0 })), label: `A: ${la}`, color: IMG.good }, { rows: rows.map(r => ({ short: r.short, running: r.sb ?? 0 })), label: `B: ${lb}`, color: IMG.blue, dash: true }], peso, 'Savings so far'),
    headed('Month by month', forecastTable(rowsImg.concat([{ label: 'Total', a: sum(x, 'free'), b: sum(y, 'free'), d: sgn(sum(y, 'free') - sum(x, 'free')), sa: end(x), sb: end(y) }]), cols, v => (typeof v === 'number' ? money(s, v) : v)))
  ];
  log(saveImage(sections, `${la} vs ${lb}`, 'compare-' + planKey(`${la}-${lb}`).replace(/[^a-z0-9]+/g, '-').slice(0, 60)));
  return result;
}

// Earliest month a new one-off fits in a plan without anyone's free money dropping below `keep`.
async function affordIn(all, k, a) {
  const amount = +String(a.amount || '').replace(/[,₱\s]/g, '');
  if (!(amount > 0)) die('say how much: --amount 50000');
  const keep = Math.max(0, +String(a.keep || 0).replace(/[,₱\s]/g, '') || 0);
  const what = a.what && a.what !== true ? String(a.what) : 'new purchase';
  const { state: s } = await getState();
  const p = all[k];
  let owner = 'joint';
  if (a.for && a.for !== true) { const i = whoIndex(s, a.for); if (i < 0) die(`no one called "${a.for}"`); owner = i ? 'b' : 'a'; }
  const base = await planNumbers(p, s);
  const earliest = a.after && a.after !== true ? looseMonth(a.after, base.from) : base.from;
  // the plan's months, then up to two years past its end (the plan runs longer to get there)
  const months = base.rows.map(r => r.month).concat(Array.from({ length: 24 }, (_, i) => FP.addMonths(`${base.to}-01`, i + 1))).filter(mo => mo >= earliest);
  const low = r => Math.min(...r.rows.map(q => Math.min(q.free, ...(q.per || []).map(z => z.free))));
  let found = null, best = null;
  for (const mo of months) {
    const q = JSON.parse(JSON.stringify(p));
    q.items.push({ month: mo, amount, what, owner });
    const r = await planNumbers(q, s, mo > base.to ? { to: mo } : null);
    const l = low(r);
    if (!best || l > best.l) best = { mo, l, r };
    if (l >= keep) { found = { mo, l, r }; break; }
  }
  const m = v => money(s, v);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const whoText = owner === 'joint' ? '' : ` for ${names[owner === 'b' ? 1 : 0]}`;
  console.log(`When ${what} (${m(amount)}${whoText}) fits in "${p.name}", keeping at least ${m(keep)} free every month for ${base.names.length > 1 ? 'each of you' : 'you'}. Final figures: repeat them exactly.\n`);
  console.log(`  Without it: lowest free month ${m(low(base))}; savings by ${monthName(base.to)} ${m(base.rows[base.rows.length - 1].saved)}.`);
  if (!found) {
    console.log(`  It doesn't fit anywhere from ${monthName(earliest)} to ${monthName(months[months.length - 1])}: someone would drop below ${m(keep)}. Closest: ${monthName(best.mo)}, lowest free month ${m(best.l)}.`);
    console.log('  Options: a lower amount, a longer plan (more months to save), or moving a flexible one-off later (finance_plan_fit).');
    return;
  }
  const r = found.r;
  const endBase = base.rows[base.rows.length - 1].saved;
  const endWith = (r.rows.find(q => q.month === base.to) || r.rows[r.rows.length - 1]).saved;
  console.log(`  Earliest month: ${monthName(found.mo)}${found.mo > base.to ? ` (after the plan's end, ${monthName(base.to)}: the plan would run until then)` : ''}. ` +
    `With it the lowest free month is ${m(found.l)} (tightest: ${monthName(r.tightest.month)}), and savings by ${monthName(base.to)} are ${m(endWith)} (${m(endBase - endWith)} less, set aside for it).`);
  if (a.add === 'yes' || a.add === true) {
    p.items.push({ month: found.mo, amount, what, owner });
    p.updated = today();
    savePlans(all);
    console.log(`  Added to "${p.name}": ${found.mo} ${amount} ${what}${whoText}.\n`);
    return runPlan(p, {}, s);
  }
  console.log(`  Not added. To add it: finance_plan_add name="${p.name}" items="${found.mo} ${amount} ${what}${whoText}", or ask again with add=yes.`);
}

async function plans(a) {
  const sub = a._[1] || 'list';
  const name = a._.slice(2).join(' ').trim();
  const all = loadPlans();
  if (sub === 'list') {
    const keys = Object.keys(all);
    if (!keys.length) return console.log('No custom plans yet. Save one with: finance plan save <name> --items "…"');
    console.log('Custom plans:');
    for (const k of keys) {
      const p = all[k];
      const monthly = p.items.filter(i => i.every === 'month').length, once = p.items.length - monthly;
      console.log(`  ${p.name}: ${monthly} monthly, ${once} one-off item${once === 1 ? '' : 's'}; ${p.from || 'first item'} to ${p.to || 'end of that year'} (changed ${p.updated})`);
    }
    return;
  }
  if (sub === 'publish') return publishPlans(a.quiet === true);
  if (sub === 'change' || sub === 'move') return changeItems(all, a.plan && a.plan !== true ? String(a.plan) : name, a);
  if (sub === 'compare') {
    const [n1, n2] = a.with && a.with !== true ? [name, String(a.with)] : name.split(/\s+(?:vs\.?|versus|against|with|and)\s+/i);
    if (!n1 || !n2) die('name two plans: finance plan compare "Plan A" --with "Plan B"');
    const k1 = findPlan(all, n1), k2 = findPlan(all, n2);
    if (!k1) noPlan(all, n1);
    if (!k2) noPlan(all, n2);
    const { state: s } = await getState();
    await comparePlans(all[k1], all[k2], all[k1].name, all[k2].name, s, { image: a['no-image'] === undefined && a.image !== 'no' });
    return;
  }
  if (sub === 'afford' && !name && Object.keys(all).length === 1) return affordIn(all, Object.keys(all)[0], a);
  if (!name) die(`give the plan's name: finance plan ${sub} <name>`);

  if (sub === 'save') {
    if (!a.items || a.items === true) die('give the items: --items "monthly 20000 rent; 2027-03 15000 laptop"');
    const { state: s } = await getState();
    const couple = !!(s.household && s.household.couple);
    const items = parseItems(a.items, s, couple);
    const past = items.filter(i => i.every !== 'month' && i.month < today().slice(0, 7));
    if (past.length) die(`${past.map(i => `${i.month} ${i.what}`).join(', ')}: that month is already past. Did you mean ${past.map(i => `${+i.month.slice(0, 4) + 1}${i.month.slice(4)}`).join(', ')}? Nothing was changed.`);
    for (const k of ['from', 'to']) if (a[k] && a[k] !== true && !MONTH_RE.test(a[k])) die(`--${k} must look like 2027-01`);
    // exact name, so 'house 2' doesn't update 'house'; adding to an existing plan finds it more loosely
    const k = a['must-exist'] ? findPlan(all, name) : planKey(name);
    if (!k) noPlan(all, name);
    const old = all[k];
    const mode = a.mode === 'replace' || !old ? 'replace' : 'add';
    const before = old ? JSON.parse(JSON.stringify(old)) : null;
    const p = old && mode === 'add' ? old : { name: old ? old.name : name.trim(), created: today(), items: [] };
    if (mode === 'add') {   // same item again (same what and month) replaces the old one
      const same = (x, y) => x.what.toLowerCase() === y.what.toLowerCase() && x.every === y.every && x.month === y.month;
      p.items = p.items.filter(x => !items.some(y => same(x, y))).concat(items);
    } else p.items = items;
    for (const k2 of ['from', 'to', 'bonus', 'split']) if (a[k2] && a[k2] !== true) p[k2] = a[k2];
    else if (old && mode === 'replace' && old[k2]) p[k2] = old[k2];
    if (a.pay && a.pay !== true) applyPay(p, parsePay(a.pay, s), s);
    if ((a.preview === 'yes' || a.preview === true) && before) {
      console.log(`Preview only, NOTHING saved: "${p.name}" with ${items.map(i => itemText(i, (s.household && s.household.names) || ['You', 'Partner'], couple)).join('; ')}.\n`);
      await comparePlans(before, p, 'Now', 'With it', s, { image: false, title: 'Now (A) and with it (B)' });
      return console.log('\nTo keep it, run the same again without preview.');
    }
    p.updated = today();
    all[k] = p;
    savePlans(all);
    const names = (s.household && s.household.names) || ['You', 'Partner'];
    console.log(`${old ? (mode === 'add' ? 'Updated' : 'Replaced') : 'Saved'} the plan "${p.name}" (${p.items.length} item${p.items.length === 1 ? '' : 's'}):`);
    for (const e of p.items) console.log(`  - ${itemText(e, names, couple)}`);
    console.log('');
    return runPlan(p, a, s);
  }

  const k = findPlan(all, name);
  if (!k) noPlan(all, name);
  if (sub === 'run' || sub === 'show') return runPlan(all[k], a);
  if (sub === 'afford') return affordIn(all, k, a);
  if (sub === 'copy' || sub === 'rename') {
    const to = a.as && a.as !== true ? String(a.as).trim() : null;
    if (!to) die(`give the new name: finance plan ${sub} "${all[k].name}" --as "Plan B"`);
    const nk = planKey(to), oldName = all[k].name;
    if (all[nk] && nk !== k) die(`there's already a plan called "${all[nk].name}". Nothing was changed.`);
    const p = JSON.parse(JSON.stringify(all[k]));
    Object.assign(p, { name: to, updated: today() }, sub === 'copy' ? { created: today() } : {});
    if (sub === 'rename') delete all[k];
    all[nk] = p;
    savePlans(all);
    return console.log(sub === 'copy'
      ? `Copied "${oldName}" to "${to}" (${p.items.length} items, same pay). Change the copy (finance_plan_change, finance_plan_add, finance_plan_pay, finance_plan_remove), then compare: finance_plan_compare a="${oldName}" b="${to}".`
      : `Renamed "${oldName}" to "${to}".`);
  }
  if (sub === 'breakdown' || sub === 'items') return runPlan(all[k], Object.assign({}, a, { breakdown: true }));
  if (sub === 'pay') {
    if (!a.changes || a.changes === true) die('give the changes: --changes "Sam salary 30000; Sam bonus 60000 every quarter"');
    const { state: s } = await getState();
    const changes = parsePay(a.changes, s);
    const before = JSON.parse(JSON.stringify(all[k]));
    // --starting 2027-06 (or "june"): from that month on, e.g. a raise or a new side income
    if (a.starting && a.starting !== true) {
      const from = looseMonth(a.starting, all[k].from);
      if (!from) die(`"${a.starting}" isn't a month: use 2027-06 or a month name like June`);
      if (from < today().slice(0, 7)) die(`${monthName(from)} is already past. Nothing was changed.`);
      // "raise 5% every year": the same raise again each year from that month, for 10 years
      const yearly = /\bevery\s+year\b|\byearly\b|\bannual(?:ly)?\b|\beach\s+year\b/i.test(a.changes) && changes.every(c => c.field === 'raise');
      const add = Array.from({ length: yearly ? 10 : 1 }, (_, y) => ({ from: `${+from.slice(0, 4) + y}${from.slice(4)}`, text: String(a.changes).replace(/\s*\b(?:every\s+year|yearly|annually|annual|each\s+year)\b/i, '') + (yearly ? ` (yearly, #${y + 1})` : ''), changes }));
      all[k].payChanges = (all[k].payChanges || []).concat(add).sort((x, y) => x.from.localeCompare(y.from));
    } else applyPay(all[k], changes, s);
    if (a.preview === 'yes' || a.preview === true) {
      console.log(`Preview only, NOTHING saved: pay in "${all[k].name}" would be ${describePay(all[k], s) || 'as in Surplus'}.\n`);
      planPayLines(all[k], s);
      await comparePlans(before, all[k], 'Now', 'With the new pay', s, { image: false, title: 'Now (A) and with the new pay (B)' });
      return console.log('\nTo keep it, run the same again without preview.');
    }
    all[k].updated = today();
    savePlans(all);
    console.log(`Pay in the plan "${all[k].name}" (Surplus itself is unchanged): ${describePay(all[k], s) || 'as in Surplus'}.
`);
    planPayLines(all[k], s);
    return runPlan(all[k], Object.assign({}, a, { starting: undefined }), s);
  }
  if (sub === 'remove') {
    if (!a.items || a.items === true) die('say which items to remove: --items "laptop; rent"');
    const words = String(a.items).split(/[;,\n]+/).map(x => x.trim().toLowerCase()).filter(Boolean);
    const before = all[k].items.length;
    const hits = (i, w) => {
      const m = w.match(/^(\d{4}-\d{2})\s+(.+)$/);
      return m ? i.month === m[1] && i.what.toLowerCase().includes(m[2]) : i.what.toLowerCase().includes(w);
    };
    const gone = all[k].items.filter(i => words.some(w => hits(i, w)));
    const was = JSON.parse(JSON.stringify(all[k]));
    all[k].items = all[k].items.filter(i => !gone.includes(i));
    if (!gone.length) die(`nothing in "${all[k].name}" matches ${words.join(', ')}. Items: ${all[k].items.map(i => i.what).join(', ')}`);
    if (a.preview === 'yes' || a.preview === true) {
      const { state: s } = await getState();
      console.log(`Preview only, NOTHING saved: "${all[k].name}" without ${gone.map(i => i.what).join(', ')}.\n`);
      await comparePlans(was, all[k], 'Now', 'Without them', s, { image: false, title: 'Now (A) and without them (B)' });
      return console.log('\nTo keep it, run the same again without preview.');
    }
    all[k].updated = today();
    savePlans(all);
    console.log(`Removed from "${all[k].name}": ${gone.map(i => i.what).join(', ')} (${before} -> ${all[k].items.length} items).\n`);
    return runPlan(all[k], a);
  }
  if (sub === 'goals') {
    // each unfinished goal: what's still needed, due in its target month (or when Surplus expects it)
    const { state: s } = await getState();
    const g = FP.goalsSummary(s, FP.buildPlan(s), today());
    const byId = new Map((s.goals || []).map(x => [x.id, x]));
    const norm = t => String(t).toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
    const have = all[k].items.map(i => norm(i.what));
    const added = [], skipped = [];
    const dated = all[k].items.map(i => i.month || i.from).filter(Boolean).sort();
    const end = all[k].to || `${(dated[dated.length - 1] || today()).slice(0, 4)}-12`;
    for (const x of g.goals) {
      const raw = byId.get(x.id) || {};
      const n = norm(x.name);
      if (x.done || !(x.remaining > 0)) { skipped.push(`${x.name} (done)`); continue; }
      const dup = have.find(h => h && (h.includes(n) || n.includes(h)));
      if (dup) { skipped.push(`${x.name} (already in as "${all[k].items[have.indexOf(dup)].what}")`); continue; }
      let month = raw.date || x.projectedMonth || null;
      if (!month) { skipped.push(`${x.name} (no date)`); continue; }
      if (month < today().slice(0, 7)) month = today().slice(0, 7);
      if (month > end) { skipped.push(`${x.name} (due ${monthName(month)}, after the plan ends)`); continue; }
      const owner = raw.owner === 'a' || raw.owner === 'b' ? raw.owner : 'joint';
      added.push({ month, amount: Math.round(x.remaining), what: x.name, owner, goal: x.id });
    }
    all[k].items = all[k].items.concat(added);
    all[k].updated = today();
    savePlans(all);
    const names = (s.household && s.household.names) || ['You', 'Partner'];
    const couple = !!(s.household && s.household.couple);
    console.log(added.length ? `Added Surplus goals to "${all[k].name}" as one-offs (what's still needed, in the goal's month):` : `No new goals to add to "${all[k].name}".`);
    for (const e of added) console.log(`  - ${itemText(e, names, couple)}`);
    if (skipped.length) console.log(`Not added: ${skipped.join(', ')}.`);
    console.log('');
    return runPlan(all[k], Object.assign({}, a, { breakdown: true }), s);
  }
  if (sub === 'aside') {
    const how = String(a.how || '').toLowerCase();
    const mode = /^(level|even|smooth)/.test(how) ? 'level' : /^(per|item|equal)/.test(how) ? 'per-item' : null;
    if (!mode) die('say how to plan the set-aside: finance plan aside <name> --how level|per-item');
    all[k].aside = mode;
    all[k].updated = today();
    savePlans(all);
    console.log(`Set-aside in "${all[k].name}" is now ${mode === 'level' ? 'level (free money kept even, bonuses into the pot first)' : 'per item (each one-off saved for in equal parts from the first month)'}.\n`);
    return runPlan(all[k], Object.assign({}, a, { breakdown: true }));
  }
  if (sub === 'fit') {
    return runPlan(all[k], Object.assign({}, a, { fit: true, save: () => { all[k].updated = today(); savePlans(all); } }));
  }
  if (sub === 'split') {
    const how = String(a.how || '').toLowerCase();
    const mode = /^(equal|equally|half|50)/.test(how) ? 'equal' : /^(income|take|proportion|ratio)/.test(how) ? 'income' : null;
    if (!mode) die('say how to split shared costs: finance plan split <name> --how equal|income');
    const key = k;
    all[key].split = mode;
    all[key].updated = today();
    savePlans(all);
    console.log(`Shared costs in "${all[key].name}" are now split ${mode === 'equal' ? 'equally' : 'in proportion to take-home'}.\n`);
    return runPlan(all[key], Object.assign({}, a, { breakdown: true }));
  }
  if (sub === 'delete') {
    const p = all[k];
    delete all[k];
    savePlans(all);
    return console.log(`Deleted the plan "${p.name}" (${p.items.length} item${p.items.length === 1 ? '' : 's'}). Surplus wasn't touched.`);
  }
  die(`unknown: finance plan ${sub} (try: list, save, run, remove, delete)`);
}

// The projection itself: take-home from Surplus, the plan's costs, nothing else.
async function runPlan(p, a, given) {
  const s = given || (await getState()).state;
  const now = today(), thisMonth = now.slice(0, 7);
  const once = p.items.filter(i => i.every !== 'month').map(i => i.month).sort();
  // starts with the plan's first dated item (a one-off, or a monthly cost with a start), else this month
  const starts = once.concat(p.items.filter(i => i.every === 'month' && i.from).map(i => i.from)).sort();
  const pick = (k, dflt) => (a[k] && a[k] !== true ? a[k] : p[k] || dflt);
  let from = pick('from', starts[0] && starts[0] > thisMonth ? starts[0] : thisMonth);
  if (from < thisMonth) from = thisMonth;
  const lastOnce = once[once.length - 1];
  const to = pick('to', lastOnce && lastOnce > `${from.slice(0, 4)}-12` ? lastOnce : `${from.slice(0, 4)}-12`);
  if (!MONTH_RE.test(from) || !MONTH_RE.test(to)) die('months must look like 2027-01');
  if (from > to) die(`the plan starts ${from}, after it ends (${to})`);
  const n = FP.monthsUntil(`${from}-01`, to) + 1;
  if (n > 120) die('plans go up to 10 years ahead');
  const mode = ['yes', 'no', 'both'].includes(a.bonus) ? a.bonus : ['yes', 'no', 'both'].includes(p.bonus) ? p.bonus : 'yes';
  const byYear = a.by ? a.by === 'year' : n > 24;
  const peopleText = a.people === 'yes' || a.people === true;

  const planState = withPlanPay(s, p);
  const inc = incomeSplit(FP.buildPlan(planState));
  const couple = inc.length > 1;
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const sched = inc.map((_, k) => bonusSchedule(p, planState, k ? 'b' : 'a'));
  const bonusAt = sched.map(m => [...m.keys()].sort((x, y) => x - y));
  // after-tax bonus in a month: the year's after-tax bonuses, shared out like the gross payouts
  const bonusIn = (k, mNum) => {
    const total = [...sched[k].values()].reduce((x, y) => x + y, 0);
    return total ? inc[k].bonus * (sched[k].get(mNum) || 0) / total : 0;
  };
  // Pay changes during the plan (a raise, new side income from a month): each month's
  // take-home is worked out with the changes that have started by then.
  const steps = (p.payChanges || []).filter(c => c.from && c.from <= to).sort((x, y) => x.from.localeCompare(y.from));
  const incCache = new Map();
  const incFor = m => {
    const n = steps.filter(c => c.from <= m).length;
    if (!n) return { inc, sched };
    if (!incCache.has(n)) {
      const q = JSON.parse(JSON.stringify(p));
      for (const c of steps.slice(0, n)) applyPay(q, c.changes, s);
      const st = withPlanPay(s, q);
      const i2 = incomeSplit(FP.buildPlan(st));
      incCache.set(n, { inc: i2, sched: i2.map((_, k) => bonusSchedule(q, st, k ? 'b' : 'a')) });
    }
    return incCache.get(n);
  };
  const payAt = (k, m, noBonus) => {
    const { inc: i2, sched: sc } = incFor(m);
    const total = [...sc[k].values()].reduce((x, y) => x + y, 0);
    return i2[k].regular + (!noBonus && total ? i2[k].bonus * (sc[k].get(+m.slice(5)) || 0) / total : 0);
  };
  const monthList = ms => ms.map(m => MONTH_NAMES[m - 1][0].toUpperCase() + MONTH_NAMES[m - 1].slice(1)).join(', ');
  // From scratch there's no budget to split by, so shared costs go in proportion to take-home.
  const yearly = inc.map(e => e.regular * 12 + e.bonus);
  const tot = yearly.reduce((x, y) => x + y, 0) || 1;
  const splitMode = ['equal', 'income'].includes(a.split) ? a.split : p.split === 'equal' ? 'equal' : 'income';
  const ratio = inc.map((_, k) => (!couple ? 1 : splitMode === 'equal' ? 1 / inc.length : yearly[k] / tot));
  const share = o => (o === 'a' ? [1, 0] : o === 'b' ? [0, 1] : ratio);
  const inPeriod = p.items.filter(i => i.every === 'month' ? !(i.until && i.until < from) && !(i.from && i.from > to) : i.month >= from && i.month <= to);
  const outside = p.items.filter(i => !inPeriod.includes(i));
  // Set-aside schedule: each one-off is saved for in equal parts from the plan's first month up
  // to its month; what's left after monthly costs and the set-aside is free to save, and its
  // running total is the projected savings.
  // Each person's money month by month: what's left after their share of monthly costs (avail)
  // and their share of the one-offs due (due).
  const monthsAll = Array.from({ length: n }, (_, i) => FP.addMonths(`${from}-01`, i));
  const activeAt = (x, m) => !(x.from && x.from > m) && !(x.until && x.until < m);
  function series(items, noBonus) {
    const monthly = items.filter(x => x.every === 'month'), once = items.filter(x => x.every !== 'month');
    return inc.map((e, k) => ({
      avail: monthsAll.map(m => payAt(k, m, noBonus) -
        monthly.filter(x => activeAt(x, m)).reduce((t, x) => t + x.amount * share(x.owner)[k], 0)),
      due: monthsAll.map(m => once.filter(x => x.month === m).reduce((t, x) => t + x.amount * share(x.owner)[k], 0))
    }));
  }
  // Level set-aside: free money is kept as even as possible. It is the highest amount the pot
  // allows up to each due date and only rises after that; bonuses go into the pot first; the
  // pot never goes below zero and is empty at the end.
  function levelAside(avail, due) {
    const len = avail.length, aside = new Array(len), free = new Array(len);
    let start = 0;
    while (start < len) {
      let best = Infinity, at = len - 1, ca = 0, cd = 0;
      for (let t = start; t < len; t++) {
        ca += avail[t]; cd += due[t];
        const lvl = (ca - cd) / (t - start + 1);
        if (lvl <= best + 1e-6) { best = Math.min(best, lvl); at = t; }
      }
      for (let t = start; t <= at; t++) { free[t] = best; aside[t] = avail[t] - best; }
      start = at + 1;
    }
    return { aside, free };
  }
  const asideMode = ['level', 'per-item'].includes(a.aside) ? a.aside : p.aside === 'level' ? 'level' : 'per-item';

  if (a.fit) return fitPlan();

  // Move flexible one-offs (savings goals, things for one person, or the ones named) later, each
  // by as little as needed, until everyone keeps at least `keep` free every month with a level
  // set-aside. Fixed-date items (birthdays, holidays, bills) stay where they are.
  function fitPlan() {
    const noBonus = mode === 'no';
    const keep = Math.max(0, +String(a.keep || 0).replace(/[,₱\s]/g, '') || 0);
    const named = a.move && a.move !== true ? String(a.move).split(/[;\n]+/).map(x => x.trim().toLowerCase()).filter(Boolean) : null;
    const movable = x => x.every !== 'month' && (named ? named.some(w => x.what.toLowerCase().includes(w)) : !!(x.goal || x.flexible || x.owner !== 'joint'));
    const items = inPeriod.map(x => Object.assign({}, x));
    const lows = its => series(its, noBonus).map(sr => Math.min(...levelAside(sr.avail, sr.due).free));
    const fine = ls => ls.every(v => v >= keep - 0.5);
    const better = (x, y) => { for (let j = 0; j < Math.max(x.length, y.length); j++) { if ((x[j] ?? -Infinity) !== (y[j] ?? -Infinity)) return (x[j] ?? -Infinity) > (y[j] ?? -Infinity); } return false; };
    const before = lows(items);
    let now = before;
    const moved = new Map();   // index -> original month
    for (let round = 0; round < 40 && !fine(now); round++) {
      const k = now.indexOf(Math.min(...now));
      let pick = null;
      items.forEach((x, i) => {
        if (!movable(x) || !(share(x.owner)[k] > 0)) return;
        const orig = x.month;
        for (const m of monthsAll.filter(mm => mm > orig)) {
          x.month = m;
          const ls = lows(items);
          const delay = monthsAll.indexOf(m) - monthsAll.indexOf(orig);
          // a move that fixes everything, with the least delay (then the smaller item) wins;
          // else the one that helps the person who's shortest the most
          const score = fine(ls) ? [1, -delay, -x.amount] : [0, ls[k], -delay];
          if (!pick || better(score, pick.score)) pick = { i, m, score, ls };
          if (fine(ls)) break;   // later months only delay more
        }
        x.month = orig;
      });
      if (!pick || pick.ls[k] <= now[k] + 0.5) break;   // nothing left that helps
      if (!moved.has(pick.i)) moved.set(pick.i, items[pick.i].month);
      items[pick.i].month = pick.m;
      now = pick.ls;
    }
    const lowText = ls => inc.map((e, k) => `${e.name} ${money(s, Math.round(ls[k]))}`).join(', ');
    console.log(`Fitting "${p.name}" so ${couple ? 'each of you keeps' : 'you keep'} at least ${money(s, keep)} free every month (set-aside levelled: free money kept even, bonuses go into the pot first).`);
    console.log(`Lowest free money in a month before: ${lowText(before)}.`);
    const changes = [...moved.entries()].filter(([i, orig]) => items[i].month !== orig);
    if (!changes.length) console.log(fine(before) ? 'Nothing needs to move.' : 'Moving the flexible items doesn\'t help enough; lower or drop one, or raise the take-home.');
    else {
      console.log('Moves:');
      for (const [i, orig] of changes) {
        const x = items[i];
        console.log(`  - ${x.what} ${money(s, x.amount)}${couple && x.owner !== 'joint' ? ` (${names[x.owner === 'b' ? 1 : 0]}'s)` : ''}: ${monthName(orig)} -> ${monthName(x.month)}`);
      }
      console.log(`Lowest free money in a month after: ${lowText(now)}.`);
    }
    if (!fine(now)) {
      // the year itself is the limit: free money can't beat (everything left over) / months
      const sr = series(items, noBonus);
      const notes = inc.map((e, k) => {
        if (now[k] >= keep - 0.5) return null;
        const yearLeft = sr[k].avail.reduce((x, y) => x + y, 0) - sr[k].due.reduce((x, y) => x + y, 0);
        const most = yearLeft / n;
        return most < keep
          ? `${e.name}'s money over the whole period allows at most ${money(s, Math.round(most))} free a month with these costs; to keep ${money(s, keep)}, ${money(s, Math.round((keep - most) * n))} of their share has to move past ${monthName(to)}, be lowered or dropped`
          : `${e.name} can reach ${money(s, keep)} only by moving fixed-date items too, or lowering one`;
      }).filter(Boolean);
      console.log(`Still short: ${notes.join('; ')}.${couple && splitMode === 'equal' ? ' Splitting shared costs by take-home instead of equally also helps (finance plan split --how income).' : ''}`);
    }
    const apply = a.apply === 'yes' || a.apply === true;
    let q = p;
    if (apply) {
      changes.forEach(([i]) => { inPeriod[i].month = items[i].month; });
      p.aside = 'level';
      if (a.save) a.save();
      console.log(`Saved: ${changes.length ? 'the moves above and the level set-aside are' : 'the level set-aside is'} now part of "${p.name}".\n`);
    } else {
      q = JSON.parse(JSON.stringify(p));
      const idx = inPeriod.map(x => p.items.indexOf(x));
      changes.forEach(([i]) => { q.items[idx[i]].month = items[i].month; });
      q.aside = 'level';
      console.log(`Preview only, nothing saved. To keep it: finance plan fit "${p.name}"${keep ? ` --keep ${keep}` : ''} --apply yes\n`);
    }
    return runPlan(q, Object.assign({}, a, { fit: false, breakdown: true, aside: undefined }), s);
  }

  function asidePlan(noBonus) {
    const months = monthsAll;
    const monthly = inPeriod.filter(x => x.every === 'month');
    const onceIn = inPeriod.filter(x => x.every !== 'month');
    const activeIn = (x, m) => !(x.from && x.from > m) && !(x.until && x.until < m);
    const perMonth = months.map(m => monthly.filter(x => activeIn(x, m)).reduce((t, x) => t + x.amount, 0));
    const lv = asideMode === 'level' ? series(inPeriod, noBonus).map(sr => levelAside(sr.avail, sr.due)) : null;
    let pot = 0, saved = 0;
    const rows = months.map((m, i) => {
      const pay = Math.round(inc.reduce((t, e, k) => t + payAt(k, m, noBonus), 0));
      const aside = lv ? lv.reduce((t, l) => t + l.aside[i], 0)
        : onceIn.filter(x => x.month >= m).reduce((t, x) => t + x.amount / (FP.monthsUntil(`${from}-01`, x.month) + 1), 0);
      const due = onceIn.filter(x => x.month === m).reduce((t, x) => t + x.amount, 0);
      pot += aside - due;
      const free = Math.round(pay - perMonth[i] - aside);
      saved += free;
      // each person's part: their pay, their share of monthly costs and of the set-aside
      const per = inc.map((e, k) => {
        const pk = Math.round(payAt(k, m, noBonus));
        const ck = Math.round(monthly.filter(x => activeIn(x, m)).reduce((t, x) => t + x.amount * share(x.owner)[k], 0));
        const ak = Math.round(lv ? lv[k].aside[i]
          : onceIn.filter(x => x.month >= m).reduce((t, x) => t + x.amount * share(x.owner)[k] / (FP.monthsUntil(`${from}-01`, x.month) + 1), 0));
        return { pay: pk, spend: ck, aside: ak, free: pk - ck - ak };
      });
      return { label: monthName(m), pay, spend: perMonth[i], aside: Math.round(aside), due, pot: Math.max(0, Math.round(pot)), free, saved, per };
    });
    const tot = { label: 'Total', pay: 0, spend: 0, aside: 0, due: 0, pot: rows.length ? rows[rows.length - 1].pot : 0, free: 0, saved };
    for (const r of rows) for (const k of ['pay', 'spend', 'aside', 'due', 'free']) tot[k] += r[k];
    return { months, monthly, onceIn, activeIn, perMonth, rows, all: rows.concat([tot]), tot };
  }
  const ASIDE_COLS = [['label', 'Month'], ['pay', 'Take-home'], ['spend', 'Monthly costs'], ['aside', 'Set aside'], ['due', 'One-offs paid'],
    ['pot', 'Set-aside pot'], ['free', 'Free to save'], ['saved', 'Savings so far']];

  // For Surplus' Roadmap page: the set-aside plan as data (bonuses in, unless the plan leaves them out).
  if (a.publish) {
    const ap = asidePlan(mode === 'no');
    const tight = ap.rows.reduce((x, r) => (r.free < x.free ? r : x), ap.rows[0]);
    const pick = x => ({ what: x.what, amount: x.amount, owner: x.owner || 'joint', month: x.month, from: x.from, until: x.until });
    return {
      name: p.name, updated: p.updated || null, from, to, bonus: mode, aside: asideMode, split: couple ? splitMode : null,
      pay: describePay(p, s) || '', names: inc.map(e => e.name), ratio: couple ? ratio : null,
      takeHome: inc.map(e => ({ name: e.name, regular: Math.round(e.regular), bonus: Math.round(e.bonus) })),
      monthly: ap.monthly.map(pick), once: ap.onceIn.map(pick), outside: outside.map(x => x.what),
      rows: ap.rows.map((r, i) => ({ month: ap.months[i], pay: r.pay, spend: r.spend, aside: r.aside, due: r.due, pot: r.pot, free: r.free, saved: r.saved, per: r.per })),
      total: ap.tot, tightest: { month: ap.months[ap.rows.indexOf(tight)], free: tight.free },
      breakdown: planBreakdown(true)   // exactly what Jarvis shows when asked for the breakdown
    };
  }
  if (a.breakdown) return planBreakdown();

  // Costs by month, and a set-aside plan: each one-off is saved for in equal parts from the
  // plan's first month up to its month, so no month has to pay for one out of that month's pay.
  // quiet: print nothing and return the same breakdown as data (for Surplus' Roadmap page).
  function planBreakdown(quiet) {
    const log = quiet ? () => {} : console.log;
    const noBonus = mode === 'no';
    const { months, monthly, onceIn, activeIn, perMonth, rows, all, tot } = asidePlan(noBonus);
    const who = e => (couple && e.owner !== 'joint' ? ` (${names[e.owner === 'b' ? 1 : 0]}'s)` : '');
    const L = [], M = [];
    const say = (t, arr = L) => { log(t); arr.push(t.replace(/^\n/, '')); };
    log(`Plan "${p.name}": costs by month, ${monthName(from)} to ${monthName(to)}, ${noBonus ? 'without' : 'with'} bonuses. Final figures: repeat them exactly as they are, don't recalculate.\n`);
    const payText = describePay(p, s);
    say(payText ? `Pay used in this plan (Surplus itself is unchanged): ${payText}.\n` : 'Pay: as in Surplus.\n');

    say('Every month:');
    for (const x of monthly) say(`  ${x.what} ${money(s, x.amount)}${x.from ? ` from ${monthName(x.from)}` : ''}${x.until ? ` until ${monthName(x.until)}` : ''}${who(x)}`);
    const fixedTotal = perMonth.reduce((t, v) => t + v, 0);
    if (monthly.length) say(`  Total ${money(s, Math.max(...perMonth))} a month${Math.min(...perMonth) !== Math.max(...perMonth) ? ` at most (from ${money(s, Math.min(...perMonth))})` : ''}; ${money(s, fixedTotal)} over the period.`);
    else say('  none');

    say('\nOne-off costs by month:');
    const onceTotal = onceIn.reduce((t, x) => t + x.amount, 0);
    for (const m of months) {
      const xs = onceIn.filter(x => x.month === m);
      if (xs.length) say(`  ${monthName(m)}: ${xs.map(x => `${x.what} ${money(s, x.amount)}${who(x)}`).join(', ')} = ${money(s, xs.reduce((t, x) => t + x.amount, 0))}`);
    }
    say(onceIn.length ? `  Total ${money(s, onceTotal)} (${onceIn.length} items; none in ${months.filter(m => !onceIn.some(x => x.month === m)).map(m => monthName(m).split(' ')[0]).join(', ') || 'no month'}).` : '  none');

    const cols = ASIDE_COLS;
    const cell = (r, k) => (k === 'label' ? r.label : money(s, r[k]));
    const w = cols.map(([k, h]) => Math.max(h.length, ...all.map(r => cell(r, k).length)));
    const asideNote = asideMode === 'level'
      ? 'Level: each person\'s free money kept as even as possible, bonuses go into the pot first, the pot never runs out; Savings so far = free to save, added up.'
      : 'Each one-off saved for in equal parts from the first month, so it never comes out of one month\'s pay; Savings so far = free to save, added up.';
    log(`\nSet-aside plan and projected savings (${asideNote[0].toLowerCase()}${asideNote.slice(1, -1)}):`);
    log(cols.map(([, h], i) => (i ? h.padStart(w[i]) : h.padEnd(w[i]))).join('  '));
    for (const r of all) log(cols.map(([k], i) => (i ? cell(r, k).padStart(w[i]) : cell(r, k).padEnd(w[i]))).join('  '));

    // who puts in what each month (shared costs split as the plan says; "for <name>" items are theirs)
    let perAll = null, perCols = null, perNote = '';
    if (couple) {
      perCols = [['label', 'Month']];
      inc.forEach((e, k) => perCols.push([`c${k}`, `${e.name}: costs`], [`a${k}`, `${e.name}: set aside`], [`f${k}`, `${e.name}: free`]));
      const flat = r => Object.assign({ label: r.label }, ...r.per.map((q, k) => ({ [`c${k}`]: q.spend, [`a${k}`]: q.aside, [`f${k}`]: q.free })));
      perAll = rows.map(flat);
      const sumRow = { label: 'Total' };
      for (const [key] of perCols.slice(1)) sumRow[key] = perAll.reduce((t, r) => t + r[key], 0);
      perAll.push(sumRow);
      const pw = perCols.map(([k, h]) => Math.max(h.length, ...perAll.map(r => cell(r, k).length)));
      perNote = `Shared costs split ${splitMode === 'equal' ? 'equally' : 'in proportion to take-home'}: ${inc.map((e, k) => `${e.name} ${Math.round(ratio[k] * 100)}%`).join(', ')}; "for <name>" items are theirs alone.`;
      log(`\nEach person's part (${perNote[0].toLowerCase()}${perNote.slice(1, -1)}):`);
      log(perCols.map(([, h], i) => (i ? h.padStart(pw[i]) : h.padEnd(pw[i]))).join('  '));
      for (const r of perAll) log(perCols.map(([k], i) => (i ? cell(r, k).padStart(pw[i]) : cell(r, k).padEnd(pw[i]))).join('  '));
    }

    // plain facts to build advice on
    const regular = Math.round(inc.reduce((t, e) => t + e.regular, 0));
    const tight = rows.reduce((x, r) => (r.free < x.free ? r : x), rows[0]);
    const maxFixed = Math.max(0, ...perMonth);
    say('\nWhat this means:', M);
    say(`  - Regular take-home ${money(s, regular)} a month; monthly costs are ${pct(maxFixed / (regular || 1))} of it.`, M);
    if (onceIn.length && asideMode === 'level') {
      say(`  - Each month, move the Set aside amount${couple ? ' (each person\'s own column below)' : ''} into a separate savings account and pay the one-offs from it. It keeps free money even: ${couple ? inc.map((e, k) => `${e.name} from ${money(s, Math.min(...rows.map(r => r.per[k].free)))} a month`).join(', ') : `from ${money(s, Math.min(...rows.map(r => r.free)))} a month`}.`, M);
    } else if (onceIn.length) {
      const first = rows[0].aside, last = rows.filter(r => r.aside > 0).pop();
      say(`  - Move ${money(s, first)} into a separate savings account in ${rows[0].label}${last && last.aside !== first ? `, falling to ${money(s, last.aside)} by ${last.label} as one-offs are paid` : ' and every month after'}. Pay each one-off from that account.`, M);
    }
    say(`  - Tightest month: ${tight.label}, with ${money(s, tight.free)} free after costs and the set-aside${tight.free < 0 ? ' (short: move a one-off later, lower it, or set aside more in earlier months)' : ''}.`, M);
    if (maxFixed) say(`  - Emergency fund to aim for: 3 to 6 months of monthly costs, ${money(s, 3 * maxFixed)} to ${money(s, 6 * maxFixed)}, kept apart from the set-aside account.`, M);
    say(`  - Projected savings by ${rows[rows.length - 1].label}: ${money(s, tot.saved)} if everything free to save is kept.`, M);
    say(`  - Free to save over the period: ${money(s, tot.free)}. Decide where it goes first (emergency fund, savings goals, investments) so it isn't spent by default.`, M);
    if (outside.length) say(`  - Outside this period, so left out: ${outside.map(e => e.what).join(', ')}.`, M);
    if (!noBonus && inc.some(e => e.bonus > 0)) say(`  - Bonus months raise take-home in ${[...new Set(bonusAt.flat())].sort((x, y) => x - y).map(m => MONTH_NAMES[m - 1][0].toUpperCase() + MONTH_NAMES[m - 1].slice(1)).join(', ')}; ${asideMode === 'level' ? 'they go into the set-aside first where it needs them' : 'the set-aside doesn\'t count on them'}.`, M);

    if (quiet) {
      return {
        title: `Costs by month, ${monthName(from)} to ${monthName(to)}, ${noBonus ? 'without' : 'with'} bonuses`,
        lines: L.filter(t => t.trim()).map(t => t.replace(/\n+$/, '')), means: M.slice(1),
        table: { title: 'Set-aside plan and projected savings', note: asideNote, cols, rows: all },
        people: perAll ? { title: 'Each person\'s part', note: perNote, cols: perCols, rows: perAll } : null
      };
    }
    if (a.image === 'no' || a['no-image'] !== undefined) return;
    // lines as text: headings ("Every month:") in bold, indented lines indented, long ones wrapped
    const textBlock = (lines, size = 13, fill = IMG.ink) => {
      const ls = lines.flatMap(t => (t.trim() ? wrap(t.trim(), 115).map((x, j) => ({ x, indent: /^\s/.test(t) ? (j ? 26 : 12) : 0, bold: /:$/.test(t.trim()) })) : [{ x: '' }]));
      return { svg: ls.map((l, i) => svgText(IMG_PAD + (l.indent || 0), 16 + i * 21, l.x, { size, fill, weight: l.bold ? 600 : 400 })).join(''), height: ls.length * 21 + 8 };
    };
    const sections = [headed('Costs', textBlock(L)), headed('Set-aside plan and projected savings', forecastTable(all, cols, x => money(s, x)))];
    if (perAll) sections.push(headed(`Each person's part (shared costs split ${splitMode === 'equal' ? 'equally' : 'by take-home'})`, forecastTable(perAll, perCols, x => money(s, x))));
    sections.push(textBlock(M, 12, IMG.ink2));
    const short = m => new Date(`${m}-15T12:00:00`).toLocaleDateString('en', { month: 'short', year: 'numeric' });
    console.log(saveImage(sections, `${p.name}: breakdown, ${short(from)} to ${short(to)}`,
      'plan-' + planKey(p.name).replace(/[^a-z0-9]+/g, '-') + '-breakdown'));
  }

  function run(noBonus) {
    const mk = () => ({ rows: [], running: 0 });
    const hh = mk(), per = inc.map(mk);
    for (let i = 0; i < n; i++) {
      const month = FP.addMonths(`${from}-01`, i);
      const label = monthName(month);
      const short = new Date(`${month}-15T12:00:00`).toLocaleDateString('en', { month: 'short' }) + (i === 0 || month.endsWith('-01') ? ` '${month.slice(2, 4)}` : '');
      const parts = inc.map((e, k) => {
        const pay = Math.round(payAt(k, month, noBonus));
        const monthly = Math.round(inPeriod.filter(x => x.every === 'month' && !(x.from && x.from > month) && !(x.until && x.until < month))
          .reduce((t, x) => t + x.amount * share(x.owner)[k], 0));
        const oneoff = Math.round(inPeriod.filter(x => x.every !== 'month' && x.month === month).reduce((t, x) => t + x.amount * share(x.owner)[k], 0));
        return { pay, spend: monthly, plan: oneoff, left: pay - monthly - oneoff };
      });
      const sum = k => parts.reduce((x, q) => x + q[k], 0);
      const add = (t, v) => { t.running += v.left; t.rows.push({ label, short, year: month.slice(0, 4), ...v, running: t.running }); };
      add(hh, { pay: sum('pay'), spend: sum('spend'), plan: sum('plan'), left: sum('left') });
      parts.forEach((v, k) => add(per[k], v));
    }
    return { hh: hh.rows, per: per.map((t, k) => ({ name: inc[k].name, rows: t.rows })) };
  }
  const SUMS = ['pay', 'spend', 'plan', 'left'];
  function shown(rows) {
    let out = rows;
    if (byYear) {
      const ys = new Map();
      for (const r of rows) {
        const y = ys.get(r.year) || { label: r.year, pay: 0, spend: 0, plan: 0, left: 0, months: 0 };
        for (const k of SUMS) y[k] += r[k];
        y.months++; y.running = r.running; ys.set(r.year, y);
      }
      out = [...ys.values()].map(y => Object.assign(y, { label: `${y.label} (${y.months} mo)` }));
    }
    const t = { label: 'Total', pay: 0, spend: 0, plan: 0, left: 0, running: rows.length ? rows[rows.length - 1].running : 0 };
    for (const r of rows) for (const k of SUMS) t[k] += r[k];
    return out.concat([t]);
  }
  const cols = whose => [['label', byYear ? 'Year' : 'Month'], ['pay', 'Take-home'], ['spend', whose ? 'Monthly costs share' : 'Monthly costs'],
    ['plan', whose ? 'One-off share' : 'One-off'], ['left', 'Left'], ['running', 'Running total']];
  const print = (heading, rows, c) => {
    const cell = (r, k) => (k === 'label' ? r.label : money(s, r[k]));
    const w = c.map(([k, h]) => Math.max(h.length, ...rows.map(r => cell(r, k).length)));
    console.log(`\n${heading}`);
    console.log(c.map(([, h], i) => (i ? h.padStart(w[i]) : h.padEnd(w[i]))).join('  '));
    for (const r of rows) console.log(c.map(([k], i) => (i ? cell(r, k).padStart(w[i]) : cell(r, k).padEnd(w[i]))).join('  '));
  };

  const variants = (mode === 'both' ? [false, true] : [mode === 'no']).map(noBonus => ({ noBonus, label: noBonus ? 'without bonuses' : 'with bonuses', ...run(noBonus) }));
  const title = `Plan "${p.name}": ${monthName(from)} to ${monthName(to)}, ${mode === 'both' ? 'with and without bonuses' : variants[0].label}`;
  const notes = [];
  notes.push('A projection from scratch: take-home pay from Surplus and only this plan\'s costs. Surplus\' budget and savings goals are left out, and Surplus isn\'t changed.');
  if (describePay(p, s)) notes.push(`Pay used in this plan (Surplus itself is unchanged): ${describePay(p, s)}. Taxed by Surplus' rules.`);
  notes.push('Take-home every month (after tax and contributions): ' + inc.map(e => `${couple ? e.name + ' ' : ''}${money(s, e.regular)}`).join(', ') + '.' +
    (inc.some(e => e.bonus > 0) ? ' 13th month and bonuses after tax: ' + inc.map((e, k) => `${couple ? e.name + ' ' : ''}${money(s, e.bonus)} a year` +
      ` (${bonusAt[k].map(m => `${monthShort(m)} ${money(s, bonusIn(k, m))}`).join(', ')})`).join(', ') + (mode === 'no' ? '; left out here.' : '.') : ''));
  const describe = e => {
    const who = couple && e.owner !== 'joint' ? ` (${names[e.owner === 'b' ? 1 : 0]}'s)` : '';
    return e.every === 'month'
      ? `${e.what} ${money(s, e.amount)} a month${e.from ? ` from ${monthName(e.from)}` : ''}${e.until ? ` until ${monthName(e.until)}` : ''}${who}`
      : `${monthName(e.month)} ${e.what} ${money(s, e.amount)}${who}`;
  };
  notes.push('Items: ' + (inPeriod.map(describe).join(', ') || 'none in this period') + '.');
  if (outside.length) notes.push('Outside this period, so left out: ' + outside.map(e => e.what).join(', ') + '.');
  if (couple) notes.push(`Shared costs are split ${splitMode === 'equal' ? 'equally' : 'in proportion to take-home'}: ${inc.map((e, k) => `${e.name} ${Math.round(ratio[k] * 100)}%`).join(', ')}. "for <name>" items are that person's alone.`);
  notes.push(`Running total starts at ${money(s, 0)} in ${monthName(from)} (money already saved isn't included).`);

  console.log(`${title}. Final figures: show these tables as they are, don't recalculate.`);
  for (const v of variants) {
    print(`Household, ${v.label}:`, shown(v.hh), cols(false));
    if (couple && peopleText && mode !== 'both') for (const q of v.per) print(`${q.name}, ${v.label}:`, shown(q.rows), cols(true));
    else if (couple) {
      console.log(`Per person, ${v.label} (totals; full tables are in the image):`);
      for (const q of v.per) { const t = shown(q.rows).pop(); console.log(`  ${q.name}: take-home ${money(s, t.pay)}, monthly costs ${money(s, t.spend)}, one-off ${money(s, t.plan)}, left ${money(s, t.left)}`); }
    }
  }
  console.log('');
  for (const t of notes) console.log(t);
  if (a.image === 'no' || a['no-image'] !== undefined) return;
  const fmt = x => money(s, x);
  const sections = [mode === 'both'
    ? peso => compareChart(variants.map((v, i) => ({ rows: v.hh, label: `Household ${v.label}`, color: i ? IMG.blue : IMG.good, dash: false })), peso)
    : peso => forecastChart(variants[0].hh, peso)];
  for (const v of variants) {
    sections.push(headed(`Household, ${v.label}`, forecastTable(shown(v.hh), cols(false), fmt)));
    if (couple) for (const q of v.per) sections.push(headed(`${q.name}, ${v.label}`, forecastTable(shown(q.rows), cols(true), fmt)));
  }
  if (inPeriod.length) {
    const ap = asidePlan(mode === 'no');
    sections.push(headed(`Set-aside plan and projected savings${mode === 'both' ? ', with bonuses' : ''}`,
      forecastTable(ap.all, ASIDE_COLS.filter(([k]) => k !== 'pay' && k !== 'spend'), fmt)));
    notes.push(`Set-aside: each one-off is saved for in equal parts from ${monthName(from)} until it's paid, so no month pays for it alone. ` +
      `Savings so far adds up what's free to save after monthly costs and the set-aside: ${money(s, ap.tot.saved)} by ${monthName(to)}.`);
  }
  const lines = notes.flatMap(t => wrap(t, 125));
  sections.push({ svg: lines.map((t, i) => svgText(IMG_PAD, 14 + i * 20, t, { size: 12, fill: IMG.ink2 })).join(''), height: lines.length * 20 });
  console.log(saveImage(sections, title, 'plan-' + planKey(p.name).replace(/[^a-z0-9]+/g, '-')));
}

// ---------- Tax and 13th month calculators ----------
// Both use Surplus' own PH rules (FP.RULES.PH: TRAIN tax table, SSS, PhilHealth, Pag-IBIG, the
// ₱90,000 tax-free ceiling for the 13th month and other benefits), so they match its Taxes page.

// "Alex", "me", "partner" -> { i, name, person } from Surplus; null when not given.
function personFor(s, whoText) {
  if (!whoText || whoText === true) return null;
  const couple = !!(s.household && s.household.couple);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const w = String(whoText).trim().toLowerCase().replace(/['’]s$/, '');
  let i = names.findIndex(n => n.toLowerCase() === w);
  if (i < 0 && /^(me|my|i|a|you)$/.test(w)) i = 0;
  if (i < 0 && /^(partner|b)$/.test(w)) i = 1;
  if (i < 0) die(`no one called "${whoText}" (names in Surplus: ${couple ? names.join(', ') : names[0]})`);
  if (i === 1 && !couple) die('Surplus is set up for one person, so there is no partner.');
  const p = FP.buildPlan(s).person;
  return { i, name: names[i], person: i ? FP.partnerPerson(p) : p };
}
const m2 = x => FP.money(x, 'PH', 2);
const bracketText = taxable => {
  const B = FP.RULES.PH.brackets;
  let lo = 0;
  for (const [hi, r] of B) { if (hi == null || taxable <= hi) return r ? `${Math.round(r * 100)}% on each peso of taxable pay above ${m2(lo).replace('.00', '')} a year` : 'no income tax (taxable pay ₱250,000 a year or less)'; lo = hi; }
  return '';
};

// One person's year and month by the PH rules: what the calculator and its side-by-side table show.
function taxFigures(p) {
  const full = FP.computePH(p), noBonus = FP.computePH(Object.assign({}, p, { bonus: 0 }));
  const slip = FP.phPayslip(Object.assign({}, p, { bonus: 0 }));
  const k = full.contributionsMonthly;
  const basic = (+p.salary || 0) / 12, allowance = +p.nonTaxableMonthly || 0, taxableAllowance = (+p.otherIncome || 0) / 12;
  const withholding = noBonus.compTax / 12;
  const bonusTax = Math.max(0, full.compTax - noBonus.compTax);
  const freelance = (+p.freelanceGross || 0) / 12;
  const freelanceTax = slip.freelance ? slip.freelance.setAsideMonthly : 0;
  const yearTake = full.gross - full.mandatoryContrib - full.totalTax;
  return {
    full, noBonus, slip, k, basic, allowance, taxableAllowance, withholding, bonusTax, freelance, freelanceTax, yearTake,
    net: basic + allowance + taxableAllowance - k.totalEe - withholding, bonus: +p.bonus || 0
  };
}

// Surplus' pay for one person as calculator input: its one "13th month and bonuses" figure is a
// 13th month of one month's basic plus other bonuses.
function payFromSurplus(base) {
  const m = (+base.salary || 0) / 12, b = +base.bonus || 0;
  const thirteenth = b >= m - 1 ? m : b;
  return { thirteenth, bonus: Math.max(0, b - thirteenth) };
}

// finance tax [--who <name>] --salary <monthly basic> [--allowance <monthly non-taxable>]
//   [--taxable-allowance <monthly>] [--thirteenth <amount>] [--bonus <other bonuses a year>]
//   [--freelance <monthly gross>] [--type employed|self|voluntary|ofw|kasambahay] [--minimum-wage yes]
//   [--compare yes]   side by side with everyone's pay in Surplus
// With --who, that person's Surplus pay is the starting point and only the given figures change
// (a new salary brings a 13th month equal to it). Saves nothing.
async function tax(a) {
  const { state: s } = await getState();
  if (((s.profile && s.profile.jurisdiction) || 'PH') !== 'PH') die('the tax calculator follows Philippine rules; Surplus is set to another country');
  const R = FP.RULES.PH;
  const who = personFor(s, a.who);
  const base = who ? who.person : {};
  const num = (k, what) => numArg(a[k], what);
  const salaryM = num('salary', '--salary') ?? ((+base.salary || 0) / 12);
  if (!(salaryM > 0) && !(num('freelance', '--freelance') > 0)) die('give the monthly basic salary: --salary 42000');
  const oldSalaryM = (+base.salary || 0) / 12, oldBonus = +base.bonus || 0;
  // Surplus keeps one "13th month and bonuses" figure: the 13th month is one month's old basic,
  // the rest is other bonuses
  const oldThirteenth = payFromSurplus(base).thirteenth;
  const thirteenth = num('thirteenth', '--thirteenth') ?? (who && num('salary') == null ? oldThirteenth : salaryM);
  const bonus = num('bonus', '--bonus') ?? (who ? Math.max(0, oldBonus - oldThirteenth) : 0);
  const allowance = num('allowance', '--allowance') ?? (+base.nonTaxableMonthly || 0);
  const taxableAllowance = num('taxable-allowance', '--taxable-allowance') ?? ((+base.otherIncome || 0) / 12);
  const freelance = num('freelance', '--freelance') ?? ((+base.freelanceGross || 0) / 12);
  const type = a.type && a.type !== true ? String(a.type).toLowerCase() : (base.residency || 'employed');
  if (!R.memberTypes[type]) die(`--type is one of: ${Object.keys(R.memberTypes).join(', ')}`);
  const p = {
    residency: type, salary: salaryM * 12, nonTaxableMonthly: allowance, otherIncome: taxableAllowance * 12,
    bonus: thirteenth + bonus, freelanceGross: freelance * 12, freelanceExpenses: +base.freelanceExpenses || 0,
    freelanceMethod: base.freelanceMethod || 'auto', minimumWage: a['minimum-wage'] === 'yes' || (!!base.minimumWage && a['minimum-wage'] == null)
  };
  const F = taxFigures(p);
  const { full, noBonus, slip, k } = F;
  const employee = type === 'employed' || type === 'kasambahay';
  if (a.compare === 'yes' || a.compare === true) return taxTable(s, who, p, F);

  const pay = [`basic ${m2(salaryM)}`];
  if (allowance) pay.push(`non-taxable allowances ${m2(allowance)}`);
  if (taxableAllowance) pay.push(`taxable allowances ${m2(taxableAllowance)}`);
  if (freelance) pay.push(`freelance ${m2(freelance)}`);
  console.log(`${who ? who.name + "'s pay" : 'Pay'} used (a month): ${pay.join(', ')}; 13th month ${m2(thirteenth)}${bonus ? `, other bonuses ${m2(bonus)} a year` : ''}. Member type: ${type}${p.minimumWage ? ', minimum wage earner' : ''}. Nothing is saved.\n`);

  const rows = [['Basic salary', salaryM]];
  if (allowance) rows.push(['Non-taxable allowances', allowance]);
  if (taxableAllowance) rows.push(['Taxable allowances', taxableAllowance]);
  rows.push([`SSS (${Math.round(R.sss.employee * 100)}% of ${m2(k.msc || 0).replace('.00', '')} credit)`, -k.sss.ee],
    [`PhilHealth (${(R.philhealth.rate * 50).toFixed(1)}% of basic)`, -k.philhealth.ee], ['Pag-IBIG', -k.pagibig.ee]);
  const withholding = noBonus.compTax / 12;
  rows.push(['Withholding tax', -withholding]);
  const net = salaryM + allowance + taxableAllowance - k.totalEe - withholding;
  const w = Math.max(...rows.map(r => r[0].length)) + 2;
  console.log('Monthly payslip (no bonus month):');
  for (const [l, v] of rows) console.log(`  ${l.padEnd(w)}${(v < 0 ? '−' + m2(-v) : m2(v)).padStart(14)}`);
  console.log(`  ${'Net pay'.padEnd(w)}${m2(net).padStart(14)}   (paid twice a month: ${m2(net / 2)} each)`);
  console.log(`  Taxable pay ${m2(Math.max(0, salaryM + taxableAllowance - k.totalEe))} a month; ${bracketText(noBonus.taxable)}.`);
  if (slip.freelance) console.log(`  Freelance ${m2(freelance)} a month: set aside ${m2(slip.freelance.setAsideMonthly)} a month for its tax (${slip.freelance.method === 'eight' ? '8% option' : 'graduated'}; paid quarterly ${m2(slip.freelance.quarterly)}).`);

  const bonusTotal = thirteenth + bonus;
  if (bonusTotal) {
    const exempt = employee ? Math.min(bonusTotal, R.bonusExempt) : 0;
    const bonusTax = Math.max(0, full.compTax - noBonus.compTax);
    console.log(`\n13th month and bonuses: ${m2(bonusTotal)} a year (13th month ${m2(thirteenth)}${bonus ? ` + other ${m2(bonus)}` : ''}).` +
      ` Tax-free up to ${m2(R.bonusExempt).replace('.00', '')}: ${m2(exempt)} tax-free, ${m2(bonusTotal - exempt)} taxed` +
      `${bonusTax ? ` (tax ${m2(bonusTax)}, usually withheld in December)` : ''}; after tax ${m2(bonusTotal - bonusTax)}.`);
  }
  const contributions = full.mandatoryContrib;
  const yearTake = full.gross - contributions - full.totalTax;
  console.log(`\nWhole year: gross ${m2(full.gross)}; contributions ${m2(contributions)}; tax ${m2(full.totalTax)}` +
    ` (${pct(full.gross ? full.totalTax / full.gross : 0)} of gross); take-home ${m2(yearTake)}, ${m2(yearTake / 12)} a month on average with bonuses spread out.`);
  if (employee && k.totalEr) console.log(`Employer pays on top (not taken from your pay): SSS ${m2(k.sss.er)}, PhilHealth ${m2(k.philhealth.er)}, Pag-IBIG ${m2(k.pagibig.er)} a month.`);
  console.log(`Rules: ${R.taxYearLabel}; SSS ${Math.round((R.sss.employee + R.sss.employer) * 100)}% (${Math.round(R.sss.employee * 100)}% yours) of a salary credit ${m2(R.sss.mscMin).replace('.00', '')}–${m2(R.sss.mscMax).replace('.00', '')};` +
    ` PhilHealth ${Math.round(R.philhealth.rate * 100)}% shared equally, basic ${m2(R.philhealth.floor).replace('.00', '')}–${m2(R.philhealth.ceiling).replace('.00', '')};` +
    ` Pag-IBIG ${Math.round(R.pagibig.employee * 100)}% of up to ${m2(R.pagibig.fundSalaryCap).replace('.00', '')}. An employer's payroll may round differently by a few pesos.`);
}

// --compare yes: everyone's pay in Surplus side by side, plus the what-if column.
function taxTable(s, who, p, F) {
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const couple = !!(s.household && s.household.couple);
  const plan = FP.buildPlan(s).person;
  const cols = [];
  for (let i = 0; i < (couple ? 2 : 1); i++) {
    const base = i ? FP.partnerPerson(plan) : plan;
    const q = Object.assign({ residency: 'employed' }, base);
    cols.push({ head: `${names[i]} now`, F: taxFigures(q) });
  }
  const label = who ? `${who.name} what-if` : 'What-if';
  cols.splice(who ? who.i + 1 : cols.length, 0, { head: label, F, what: true });
  const r0 = x => money(s, Math.round(x));
  const rows = [
    ['Basic salary', c => c.F.basic],
    ['Non-taxable allowances', c => c.F.allowance],
    ['Taxable allowances', c => c.F.taxableAllowance],
    ['SSS', c => -c.F.k.sss.ee],
    ['PhilHealth', c => -c.F.k.philhealth.ee],
    ['Pag-IBIG', c => -c.F.k.pagibig.ee],
    ['Withholding tax', c => -c.F.withholding],
    ['Net pay a month', c => c.F.net, true],
    ['Freelance (gross)', c => c.F.freelance],
    ['Freelance tax to set aside', c => -c.F.freelanceTax],
    ['13th month + bonuses a year', c => c.F.bonus],
    ['Tax on bonuses over ₱90k', c => -c.F.bonusTax],
    ['Take-home a year', c => c.F.yearTake, true],
    ['Average a month (all in)', c => c.F.yearTake / 12]
  ].filter(([, f]) => cols.some(c => Math.abs(f(c)) >= 0.5));
  const cell = v => (Math.abs(v) < 0.5 ? '—' : v < 0 ? '−' + r0(-v) : r0(v));
  const W0 = Math.max(...rows.map(r => r[0].length)) + 2;
  const W = Math.max(...cols.map(c => c.head.length), 12) + 2;
  console.log(`Side by side, per month unless it says a year (by Surplus' PH tax rules; the what-if is not saved):\n`);
  console.log(`  ${''.padEnd(W0)}${cols.map(c => c.head.padStart(W)).join('')}`);
  for (const [l, f, bold] of rows) {
    if (bold) console.log(`  ${'-'.repeat(W0 + W * cols.length)}`);
    console.log(`  ${l.padEnd(W0)}${cols.map(c => cell(f(c)).padStart(W)).join('')}`);
  }
  if (who) {
    const now = cols.find(c => c.head === `${who.name} now`);
    if (now) {
      const d = F.net - now.F.net, y = F.yearTake - now.F.yearTake;
      console.log(`\n${who.name}: net pay ${d >= 0 ? '+' : '−'}${r0(Math.abs(d))} a month; take-home ${y >= 0 ? '+' : '−'}${r0(Math.abs(y))} a year with the what-if.`);
    }
    const others = cols.filter(c => !c.what && c !== now);
    if (others.length) console.log(`${others.map(c => c.head.replace(/ now$/, '')).join(', ')}: unchanged (pay as saved in Surplus).`);
  }
  const tot = cols.filter(c => !c.head.startsWith(`${who ? who.name : '\u0000'} now`));
  if (couple && who) {
    const year = tot.reduce((x, c) => x + c.F.yearTake, 0);
    console.log(`Together with the what-if: take-home ${r0(year)} a year, ${r0(year / 12)} a month on average (payslips ${r0(tot.reduce((x, c) => x + c.F.net, 0))} a month; freelance and bonuses on top).`);
  }
}

// 13th month (PD 851): total basic salary actually earned in the calendar year ÷ 12. A month
// partly worked counts its working days; unpaid absences come off at the daily rate.
//   finance 13th [--who <name>] [--salary <monthly basic>] [--year 2027] [--start 2027-03-16]
//     [--end 2027-10-31] [--raise "42000 from 2027-07; 45000 from 2027-11"] [--unpaid <days>]
//     [--days 261|313] [--bonus <other bonuses that year>]
async function thirteenthMonth(a) {
  const { state: s } = await getState();
  const R = FP.RULES.PH;
  const who = personFor(s, a.who);
  const base = who ? who.person : {};
  const salary0 = numArg(a.salary, '--salary') ?? ((+base.salary || 0) / 12);
  if (!(salary0 > 0)) die('give the monthly basic salary: --salary 42000 (or --who <name> to use Surplus)');
  const isDay = v => /^\d{4}-\d{2}-\d{2}$/.test(String(v));
  const dayArg = (v, what) => {
    if (v == null || v === true) return null;
    const t = String(v).trim();
    if (isDay(t)) return t;
    const mo = looseMonth(t, a.year && a.year !== true ? `${a.year}-01` : null);
    if (!mo) die(`${what} should be a date like 2027-03-16 or a month like 2027-03`);
    return `${mo}-01`;
  };
  let start = dayArg(a.start, '--start'), end = dayArg(a.end, '--end');
  if (end && !isDay(String(a.end).trim())) {   // "--end 2027-10": the whole of that month
    const [y, m] = end.split('-').map(Number); end = `${end.slice(0, 8)}${String(new Date(y, m, 0).getDate()).padStart(2, '0')}`;
  }
  const year = a.year && a.year !== true ? +a.year : +(start || end || today()).slice(0, 4);
  if (!(year >= 2000 && year <= 2100)) die('--year should look like 2027');
  if (start && start.slice(0, 4) > String(year)) die(`--start ${start} is after ${year}`);
  const from = start && start > `${year}-01-01` ? start : `${year}-01-01`;
  const to = end && end < `${year}-12-31` ? end : `${year}-12-31`;
  if (from > to) die(`nothing worked in ${year} (${from} to ${to})`);
  // salary changes during the year: "42000 from 2027-07; 45000 from november"
  const raises = String(a.raise && a.raise !== true ? a.raise : '').split(/[;\n]+/).map(x => x.trim()).filter(Boolean).map(x => {
    const mm = x.match(/^₱?([\d,]+(?:\.\d+)?k?)\s+(?:from|starting|since)\s+(.+)$/i);
    if (!mm) die(`"${x}" should look like "42000 from 2027-07"`);
    return { amount: numArg(mm[1], '--raise'), from: dayArg(mm[2], '--raise') };
  }).sort((x, y) => x.from.localeCompare(y.from));
  const rateOn = d => raises.filter(r => r.from <= d).reduce((v, r) => r.amount, salary0);
  const workweek = +a.days === 313 ? 6 : 5;
  const factor = workweek === 6 ? 313 : 261;
  const isWorkday = d => { const g = new Date(`${d}T12:00:00Z`).getUTCDay(); return g !== 0 && (workweek === 6 || g !== 6); };
  const iso = dt => dt.toISOString().slice(0, 10);

  const rows = [];
  let total = 0, sofar = 0;
  const now = today();
  for (let mo = 1; mo <= 12; mo++) {
    const first = `${year}-${String(mo).padStart(2, '0')}-01`;
    const last = iso(new Date(Date.UTC(year, mo, 0, 12)));
    if (last < from || first > to) continue;
    // each day earns its own month's rate; a raise mid-month splits the month
    const workdays = [];
    for (let dt = new Date(`${first}T12:00:00Z`); iso(dt) <= last; dt.setUTCDate(dt.getUTCDate() + 1)) if (isWorkday(iso(dt))) workdays.push(iso(dt));
    const days = workdays.length, inside = workdays.filter(d => d >= from && d <= to), worked = inside.length;
    const rates = new Set(inside.map(rateOn));
    const earned = inside.reduce((sum, d) => sum + rateOn(d) / days, 0);
    total += earned;
    if (last <= now) sofar += earned;   // the current month counts once it ends
    rows.push({ label: monthName(`${year}-${String(mo).padStart(2, '0')}`), rate: [...rates].map(m2).join(' → '), days: `${worked}/${days}`, earned });
  }
  const unpaid = numArg(a.unpaid, '--unpaid') || 0;
  const unpaidAmt = unpaid * rateOn(to) * 12 / factor;   // at the daily rate of the latest basic
  const basicEarned = Math.max(0, total - unpaidAmt);
  const thirteenth = basicEarned / 12;

  console.log(`${who ? who.name + "'s " : ''}13th month for ${year}${from !== `${year}-01-01` || to !== `${year}-12-31` ? ` (worked ${from} to ${to})` : ''}: total basic salary earned in the year ÷ 12. Nothing is saved.\n`);
  const W = { label: 16, rate: Math.max(12, ...rows.map(r => r.rate.length)) + 2 };
  console.log(`  ${'Month'.padEnd(W.label)}${'Basic a month'.padStart(W.rate)}${'Workdays'.padStart(10)}${'Basic earned'.padStart(16)}`);
  for (const r of rows) console.log(`  ${r.label.padEnd(W.label)}${r.rate.padStart(W.rate)}${r.days.padStart(10)}${m2(r.earned).padStart(16)}`);
  if (unpaid) console.log(`  ${`Unpaid absences: ${unpaid} day${unpaid === 1 ? '' : 's'} × ${m2(unpaidAmt / unpaid)}`.padEnd(W.label + W.rate + 10)}${('−' + m2(unpaidAmt)).padStart(16)}`);
  console.log(`  ${'Total basic earned'.padEnd(W.label + W.rate + 10)}${m2(basicEarned).padStart(16)}`);
  console.log(`\n13th month: ${m2(basicEarned)} ÷ 12 = ${m2(thirteenth)}` +
    (thirteenth < Math.max(salary0, ...raises.map(r => r.amount)) - 0.5 ? ` (a full year at the latest basic would be ${m2(Math.max(salary0, ...raises.map(r => r.amount)))}).` : '.'));
  if (year === +now.slice(0, 4) && to > now && sofar > 0) console.log(`Earned so far (months finished by ${now}): ${m2(sofar / 12)}.`);

  const other = numArg(a.bonus, '--bonus') ?? (who ? Math.max(0, (+base.bonus || 0) - (+base.salary || 0) / 12) : 0);
  const exempt = Math.max(0, R.bonusExempt - other);
  const taxed = Math.max(0, thirteenth - exempt);
  let taxNote = `fully tax-free (13th month and other benefits are tax-free up to ${m2(R.bonusExempt).replace('.00', '')} a year together${other ? `; other bonuses ${m2(other)} use part of that` : ''}).`;
  if (taxed > 0) {
    const p = Object.assign({ residency: 'employed' }, base, { salary: rateOn(to) * 12, bonus: 0, freelanceGross: 0 });
    const marg = FP.computePH(p).marginal || 0;
    taxNote = `${m2(thirteenth - taxed)} tax-free, ${m2(taxed)} taxed at about ${Math.round(marg * 100)}%: tax ≈ ${m2(taxed * marg)}, after tax ≈ ${m2(thirteenth - taxed * marg)}.`;
  }
  console.log(`Tax: ${taxNote}`);
  console.log(`Paid on or before December 24${end && end < `${year}-12-31` ? '; when someone leaves, the prorated amount comes with the final pay' : ''}. Only basic salary counts: allowances, overtime and other pay don't, unless the company says otherwise.` +
    ` Unpaid days use the daily rate (monthly × 12 ÷ ${factor}, a ${workweek}-day week).`);
}

// ---------- House: the income and cash a house needs ----------
// Works backwards from a price and a target year (or age): the cash at purchase, the loan payment, the
// gross income a bank needs to approve it, the income to live comfortably with it, the savings needed
// each month to get the cash, and how far that is from the pay in Surplus. Nothing is saved.
//   finance house --price 20000000 (--by 2037 | --age 41 [--who alex]) [--down 20] [--costs 6] [--rate 7]
//     [--years 20] [--cap 35] [--growth 0] [--inflation 4] [--return 5] [--save 20]
async function house(a) {
  const { state: s } = await getState();
  const m = x => money(s, Math.round(x));
  const price0 = numArg(a.price, '--price');
  if (!(price0 > 0)) die('give the house price: --price 20000000');
  const pct = (k, d, lo, hi) => { const v = numArg(a[k], `--${k}`); const x = v == null ? d : v; if (x < lo || x > hi) die(`--${k} should be ${lo} to ${hi}`); return x; };
  const downPct = pct('down', 20, 0, 100), costsPct = pct('costs', 6, 0, 20), rate = pct('rate', 7, 0, 25);
  const years = pct('years', 20, 1, 30), cap = pct('cap', 35, 10, 60), growth = pct('growth', 0, 0, 15);
  const infl = pct('inflation', 4, 0, 15), ret = pct('return', 5, 0, 15), saveRate = pct('save', 20, 0, 60);
  const names = (s.household && s.household.names) || ['You', 'Partner'];
  const couple = !!(s.household && s.household.couple);
  const who = personFor(s, a.who || 'me');
  const ageNow = +((who.i ? s.partner : s.profile) || {}).age || null;
  const thisYear = +today().slice(0, 4);
  let year;
  if (a.by && a.by !== true) year = +String(a.by).slice(0, 4);
  else if (a.age && a.age !== true) {
    if (!ageNow) die(`${who.name}'s age isn't in Surplus (Profile page); give the year instead: --by 2037`);
    year = thisYear + (+a.age - ageNow);
  } else die('say when: --by 2037, or --age 41 (uses the age in Surplus)');
  if (!(year > thisYear && year <= thisYear + 40)) die(`${year} should be a year after ${thisYear}`);
  const n = year - thisYear;                       // years from now
  const ageThen = ageNow ? ageNow + n : null;

  const price = price0 * Math.pow(1 + growth / 100, n);
  const cash = price * (downPct + costsPct) / 100;
  const loan = price * (1 - downPct / 100);
  const pay = amort(loan, rate, years * 12);
  const grossBank = pay / (cap / 100);

  // pay now, from Surplus' tax rules; living costs are Surplus' budget, grown with inflation
  const plan = FP.buildPlan(s);
  const people = [plan.person].concat(couple ? [FP.partnerPerson(plan.person)] : []);
  const grossNow = plan.taxBase.gross / 12, takeNow = plan.taxBase.takeHome / 12;
  const costsNow = plan.spend.kept / 12, costsThen = costsNow * Math.pow(1 + infl / 100, n);
  // everyone's pay scaled by the same factor: the gross that gives a take-home
  const SCALE = ['salary', 'bonus', 'otherIncome', 'nonTaxableMonthly', 'freelanceGross'];
  const atScale = f => people.reduce((acc, p) => {
    const q = Object.assign({ residency: 'employed' }, p);
    for (const k of SCALE) q[k] = (+p[k] || 0) * f;
    const t = FP.computePH(q);
    return { gross: acc.gross + t.gross / 12, take: acc.take + (t.gross - t.mandatoryContrib - t.totalTax) / 12 };
  }, { gross: 0, take: 0 });
  const grossFor = take => {
    if (!(grossNow > 0)) return take * 1.3;
    let lo = 0, hi = 1;
    while (atScale(hi).take < take && hi < 1e4) hi *= 2;
    for (let i = 0; i < 60; i++) { const mid = (lo + hi) / 2; if (atScale(mid).take < take) lo = mid; else hi = mid; }
    return atScale(hi).gross;
  };
  const takeComfort = (costsThen + pay) / (1 - saveRate / 100);
  const grossComfort = grossFor(takeComfort);
  const need = Math.max(grossBank, grossComfort);
  const growthNeeded = grossNow > 0 ? Math.pow(need / grossNow, 1 / n) - 1 : null;

  // the cash: what's saved beyond the emergency fund grows; the rest is saved monthly
  const have = Math.max(0, (plan.balances.cash || 0) + (plan.balances.taxable || 0) - (plan.efTarget || 0));
  const i = ret / 100 / 12, months = n * 12;
  const haveThen = have * Math.pow(1 + i, months);
  const short = Math.max(0, cash - haveThen);
  const monthly = short ? (i ? short * i / (Math.pow(1 + i, months) - 1) : short / months) : 0;
  const leftNow = plan.surplus / 12;

  console.log(`A ${m(price0)} house in ${year}${ageThen ? ` (${who.name} ${ageThen})` : ''}, ${n} year${n === 1 ? '' : 's'} from now.` +
    (growth ? ` With prices up ${growth}% a year it costs ${m(price)} by then.` : ' Price as given (today\'s; add --growth 4 for house prices rising).') + ' Nothing is saved.\n');
  console.log(`Cash at purchase: down payment ${downPct}% ${m(price * downPct / 100)} + buying costs ~${costsPct}% (taxes, fees, transfer) ${m(price * costsPct / 100)} = ${m(cash)}`);
  console.log(`Loan ${m(loan)} at ${rate}% for ${years} years: ${m(pay)} a month${ageThen ? `, paid off at ${ageThen + years}` : ''}${ageThen && ageThen + years > 65 ? ' (banks usually want it paid by 65 to 70)' : ''}.\n`);
  console.log(`Household income needed, a month:`);
  console.log(`  For the bank (payment at most ${cap}% of gross):     gross ${m(grossBank)}`);
  console.log(`  To live comfortably: living costs ${m(costsThen)} (Surplus budget ${m(costsNow)} today, +${infl}% a year)`);
  console.log(`    + loan ${m(pay)}, still saving ${saveRate}% of take-home: take-home ${m(takeComfort)} = gross ${m(grossComfort)}`);
  console.log(`  You now: gross ${m(grossNow)}, take-home ${m(takeNow)}.` + (grossNow > 0
    ? ` Needed: ${m(need)} gross, ${(need / grossNow).toFixed(1)}× today (pay up about ${Math.round(growthNeeded * 100)}% every year until ${year}).` : ''));
  console.log(`\nSaving for the ${m(cash)} cash by ${year} (at ${ret}% a year):`);
  console.log(`  Saved beyond the emergency fund now: ${m(have)} (grows to ${m(haveThen)}).` +
    (short ? ` Still to save: ${m(monthly)} a month for ${n} years.` : ' That already covers it.'));
  if (short) console.log(`  Left each month after spending now: ${m(leftNow)}; ${leftNow >= monthly ? `enough if ${m(monthly)} of it goes to the house fund` : `${m(monthly - leftNow)} a month short`}.`);

  // the levers: what changes the income needed most
  const lever = (label, o) => {
    const pr = price0 * Math.pow(1 + growth / 100, n) * (o.price || 1);
    const dp = o.down != null ? o.down : downPct, yr = o.years || years;
    const py = amort(pr * (1 - dp / 100), rate, yr * 12);
    const g = Math.max(py / (cap / 100), grossFor((costsThen + py) / (1 - saveRate / 100)));
    return [label, m(pr * (dp + costsPct) / 100), m(py), m(g), grossNow > 0 ? `${(g / grossNow).toFixed(1)}×` : ''];
  };
  const rows = [['', 'Cash needed', 'Payment', 'Gross needed', 'vs now'], lever(`As above`, {}),
    lever(`${m(price0 * 0.75)} house`, { price: 0.75 }), lever(`${m(price0 * 0.5)} house`, { price: 0.5 }),
    lever(`${downPct + 10}% down`, { down: downPct + 10 }), lever(`${Math.min(30, years + 5)} years`, { years: Math.min(30, years + 5) })];
  const w = rows[0].map((_, c) => Math.max(...rows.map(r => String(r[c]).length)) + 2);
  console.log('\nWhat changes it:');
  for (const r of rows) console.log('  ' + r.map((x, c) => c ? String(x).padStart(w[c]) : String(x).padEnd(w[c])).join(''));
  console.log(`\nAssumed: bank rate ${rate}% (change with --rate), payment cap ${cap}% of gross, buying costs ${costsPct}%,` +
    ` inflation ${infl}%, savings return ${ret}%. Pag-IBIG housing loans are cheaper but capped well below this price; check its current limit.` +
    ` To track it: a Surplus goal for the ${m(cash)} (finance_goal_add).`);
}

const COMMANDS = { summary, review, spending, goals, goal, afford, recent, add, paid, undo, income, payslips, 'payslip-salary': payslipSalary, statements, mp2, loan, house, tax, '13th': thirteenthMonth, thirteenth: thirteenthMonth, export: exportData, chart, forecast, 'set-income': setIncome, plan: plans };

(async () => {
  const a = args(process.argv.slice(2));
  const cmd = a._[0] || 'summary';
  if (cmd === '-h' || cmd === 'help' || a.help || a.h) {
    console.log(fs.readFileSync(__filename, 'utf8').split("\n").slice(1, 28).map(l => l.replace(/^\/\/ ?/, '')).join('\n'));
    return;
  }
  if (!COMMANDS[cmd]) die(`unknown command "${cmd}" (try: summary, review, spending, goals, goal, afford, recent, income, tax, 13th, house, payslips, payslip-salary, statements, set-income, forecast, plan, add, paid, undo)`);
  try { await COMMANDS[cmd](a); }
  catch (e) { die(e.message || String(e)); }
  if (savePlans.changed) await publishPlans(true).catch(e => console.error(`(plans not sent to Surplus: ${e.message})`));
})();
