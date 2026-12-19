/* Jarvis desktop app: chat (streamed from `ai --jsonl` in the container) and every tool as a form. */
'use strict';

const TOKEN = document.querySelector('meta[name="jarvis-token"]').content;
const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

/* ---------- names people read ---------- */
const GROUPS = {
  finance: 'Money', money_plans: 'Plans & calculators', planner: 'Calendar & to-dos', habits: 'Habits', system: 'This PC',
  projects: 'Projects', library: 'Library', links: 'Links', research: 'Research', web: 'Web', files: 'Files',
  files_edit: 'File changes', core: 'Memory & maths'
};
const TITLES = {
  finance_summary: 'This month at a glance', finance_review: 'Full money review', finance_income: 'Income and take-home',
  finance_tax: 'Tax & take-home calculator', finance_13th: '13th month calculator', finance_house: 'House: income needed',
  finance_spending: 'Spending vs budget', finance_add_expense: 'Log spending', finance_forecast: 'Forecast',
  finance_afford: 'Can I afford it?', finance_mp2: 'MP2 calculator', finance_loan: 'Loan calculator',
  finance_plan_list: 'Plans', finance_plan_breakdown: 'Plan breakdown', finance_plan_pay: 'Plan pay',
  finance_plan_compare: 'Compare two plans', agenda: 'Agenda', habit_status: 'Habits', system_report: 'PC health'
};
const PARAMS = { who: 'Who', salary: 'Basic salary a month', allowance: 'Non-taxable allowance a month', bonus: 'Other bonuses a year',
  thirteenth: '13th month', freelance: 'Freelance a month', price: 'House price', by: 'Buy by (year)', age: 'Age when buying',
  name: 'Plan', month: 'Month', amount: 'Amount', preview: 'Preview only' };
const ENUM = { xlsx: 'Excel (.xlsx)', csv: 'CSV', ofw: 'OFW', sss: 'SSS salary loan', mpl: 'Pag-IBIG MPL', self: 'Self-employed',
  networth: 'Net worth', 'per-item': 'Per item', 'freelance-expenses': 'Freelance expenses', 261: '261 (5-day week)', 313: '313 (6-day week)' };
const human = s => s.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
const toolTitle = t => t.label || TITLES[t.name] || (t.name.startsWith('finance_plan_') ? 'Plan: ' + t.name.slice(13).replace(/_/g, ' ')
  : human(t.name.replace(/^(finance_|research_|library_|files_|system_)/, '')));
// what each main tool is for, in plain words (the model's descriptions are written for the model)
const BLURBS = {
  finance_tax: 'Payslip, deductions, tax and take-home for any pay, saved or not. Add Compare to see everyone side by side.',
  finance_13th: 'Basic pay earned in the year ÷ 12, prorated for a mid-year start or exit, raises and unpaid days.',
  finance_house: 'Works back from a price and an age or year: cash needed, loan payment, income needed and the gap from today.',
  finance_income: 'Each person’s real pay in Surplus: deductions, tax and take-home.',
  finance_summary: 'This month’s spending, budget and goals.', finance_review: 'Balances, net worth, spending, health checks and next steps.'
};
const blurb = t => t.help || BLURBS[t.name] || plain(t.description).split(/(?<=[.:])\s/)[0];
// model-facing wording ("the user says…", "digits only", SHOUTED words, tool_names) made readable for people
const plain = s => (s || '').replace(/\bthe user (says|said|gave|asks)\b/gi, (_, v) => 'you ' + ({ says: 'say', asks: 'ask' }[v] || v))
  .replace(/\bthe user's\b/gi, 'your').replace(/\bthe user\b/gi, 'you').replace(/,?\s*digits only/gi, '')
  .replace(/\b(?!YYYY)([A-Z]{4,})\b/g, w => w.toLowerCase()).replace(/\b[a-z]+_[a-z_]+\b/g, w => human(w.replace(/^(finance_|research_|library_|files_)/, '')).toLowerCase())
  .replace(/\s{2,}/g, ' ').trim();
const QUICK = { jarvis: ['finance_summary', 'finance_tax', 'finance_13th', 'finance_house', 'agenda', 'habit_status', 'system_report'],
  elmer: ['agenda', 'todo_list', 'project_status', 'library_search', 'research_brief'] };
const SUGGEST = {
  jarvis: [['Money', "What's our take-home this month?"],
    ['What if', "Compare Alex and Sam's pay side by side if Alex earned 42,000 basic + 3,000 allowance"],
    ['House', 'How much do we need to earn to buy a ₱20M house by the time I\'m 41?'],
    ['Calendar', "What's on my calendar this week?"], ['Habits', 'Did I go to the gym this week?'], ['PC', 'Is my PC healthy?']],
  elmer: [['Today', "What's on today, and what should I focus on?"], ['Projects', 'Status of all my projects'],
    ['Research', 'What do my sources say about pricing a SaaS for small businesses?'], ['Library', 'Search my library for runway']]
};

/* ---------- state ---------- */
const state = { persona: 'jarvis', personas: ['jarvis'], tools: {}, busy: false, used: {}, ctx: 12288, on: null };

async function post(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Jarvis-Token': TOKEN },
    body: JSON.stringify(Object.assign({ persona: state.persona }, body || {})) });
  return r;
}

/* ---------- safe Markdown: escape first, then a small set of blocks and inline marks ---------- */
const esc = s => s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const inline = s => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
const isNum = s => /^[-−+]?[₱$]?\s?[\d,.]+%?$|^[-−+]?₱[\d,.]+/.test(s.trim());
function markdown(src) {
  const lines = src.replace(/\r/g, '').split('\n');
  let html = '', i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      const head = cells(l); i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      const numCol = head.map((_, c) => rows.length && rows.every(r => !r[c] || isNum(r[c].replace(/\*\*/g, ''))));
      html += '<table><thead><tr>' + head.map((h, c) => `<th${numCol[c] ? ' class="n"' : ''}>${inline(h)}</th>`).join('') + '</tr></thead><tbody>' +
        rows.map(r => '<tr>' + head.map((_, c) => `<td${numCol[c] ? ' class="n"' : ''}>${inline(r[c] || '')}</td>`).join('') + '</tr>').join('') + '</tbody></table>';
      continue;
    }
    if (/^\s*[-*•]\s+/.test(l) || /^\s*\d+[.)]\s+/.test(l)) {
      const ordered = /^\s*\d/.test(l);
      const items = [];
      while (i < lines.length && (/^\s*[-*•]\s+/.test(lines[i]) || /^\s*\d+[.)]\s+/.test(lines[i]))) items.push(lines[i++].replace(/^\s*([-*•]|\d+[.)])\s+/, ''));
      html += (ordered ? '<ol>' : '<ul>') + items.map(x => `<li>${inline(x)}</li>`).join('') + (ordered ? '</ol>' : '</ul>');
      continue;
    }
    const h = l.match(/^#{1,4}\s+(.*)/);
    if (h) { html += `<h3>${inline(h[1])}</h3>`; i++; continue; }
    if (!l.trim()) { i++; continue; }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^\s*(\||[-*•]\s|\d+[.)]\s|#{1,4}\s)/.test(lines[i])) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    html += `<p>${para.map(inline).join('<br>')}</p>`;
  }
  return html;
}

/* ---------- tool output panel (tables as the tool made them, plus any chart image) ---------- */
function outputPanel(title, text, { collapsible = false } = {}) {
  const box = el('div', 'out');
  const head = el('div', 'out-head');
  head.append(el('span', 't', title));
  const actions = el('span');
  const copy = el('button', 'btn btn-sm', 'Copy');
  copy.type = 'button';
  copy.addEventListener('click', () => { navigator.clipboard.writeText(text); copy.textContent = 'Copied'; setTimeout(() => (copy.textContent = 'Copy'), 1200); });
  actions.append(copy);
  head.append(actions);
  // prose lines wrap; table rows (columns separated by runs of spaces) keep their alignment and scroll instead
  const pre = el('pre');
  for (const line of text.split('\n')) {
    const s = el('span', /\S {2,}\S/.test(line.trim()) || /^[-─=]{8,}$/.test(line.trim()) ? 'tbl' : null, line || ' ');
    pre.append(s);
  }
  box.append(head, pre);
  const img = text.match(/Image:\s*(\/\S+?\.png)/);
  if (img) { const i = el('img'); i.alt = title + ' chart'; i.loading = 'lazy'; i.src = '/img?p=' + encodeURIComponent(img[1]); box.append(i); }
  if (collapsible && text.split('\n').length > 30) {
    box.classList.add('collapsed');
    const more = el('button', 'btn btn-sm', 'Show all');
    more.type = 'button';
    more.addEventListener('click', () => { box.classList.toggle('collapsed'); more.textContent = box.classList.contains('collapsed') ? 'Show all' : 'Show less'; });
    actions.prepend(more);
  }
  return box;
}

/* ---------- chat ---------- */
const thread = $('#thread'), scroller = $('#scroll'), input = $('#composer-input');
const transcripts = {};          // persona -> saved thread HTML, so switching keeps each conversation
const nearBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 140;
const toBottom = (force) => { if (force || nearBottom()) scroller.scrollTop = scroller.scrollHeight; };

function setBusy(b) {
  state.busy = b;
  $('#send').disabled = b;
  $('#stop').hidden = !b;
  input.placeholder = b ? `${cap(state.persona)} is working…` : `Ask ${cap(state.persona)}…`;
}
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);

function showEmpty() {
  const empty = !thread.children.length;
  $('#empty').hidden = !empty;
  if (empty) {
    $('#hello').textContent = state.persona === 'elmer' ? 'What are we building today?' : 'What can I help with?';
    $('#hello-sub').textContent = state.persona === 'elmer'
      ? 'Projects, plans, research and your library. Elmer reads your sources before answering.'
      : 'Money, plans, calendar, habits and your PC. Every number comes from a tool, never a guess.';
    const box = $('#suggest'); box.replaceChildren();
    for (const [k, q] of SUGGEST[state.persona] || SUGGEST.jarvis) {
      const b = el('button'); b.type = 'button';
      b.append(el('span', null, k), document.createTextNode(q));
      b.addEventListener('click', () => send(q));
      box.append(b);
    }
  }
}

function botMessage() {
  const msg = el('div', 'msg bot');
  const av = el('div', 'avatar');
  av.innerHTML = '<svg width="16" height="16" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="17" fill="none" stroke="currentColor" stroke-opacity=".6" stroke-width="7"/><circle cx="32" cy="32" r="8" fill="currentColor"/></svg>';
  const body = el('div', 'bot-body');
  msg.append(av, body);
  thread.append(msg);
  const typing = el('div', 'typing'); typing.innerHTML = '<i></i><i></i><i></i>';
  body.append(typing);
  let prose = null, raw = '', calls = null;
  const callEls = [];
  return {
    text(t) {
      if (!prose) { prose = el('div', 'prose'); body.insertBefore(prose, typing); raw = ''; calls = null; }
      raw += t; prose.innerHTML = markdown(raw);
    },
    call(name, args) {
      prose = null;
      if (!calls) { calls = el('div', 'calls'); body.insertBefore(calls, typing); }
      const t = state.tools.byName && state.tools.byName[name];
      const c = el('button', 'call run'); c.type = 'button';
      const shown = Object.entries(args || {}).filter(([, v]) => v !== '' && v != null).map(([k, v]) => `${k} ${v}`).join(', ');
      c.append(el('span', 'k', t ? toolTitle(t) : human(name)));
      if (shown) c.append(el('span', null, shown.length > 70 ? shown.slice(0, 68) + '…' : shown));
      c.title = `${name} ${JSON.stringify(args || {})}`;
      calls.append(c);
      callEls.push({ name, c });
      return c;
    },
    result(name, text) {
      const hit = [...callEls].reverse().find(x => x.name === name && x.c.classList.contains('run'));
      if (!hit) return;
      hit.c.classList.replace('run', 'ok');
      const d = el('div', 'call-detail', text); d.hidden = true;
      hit.c.after(d);
      hit.c.addEventListener('click', () => { d.hidden = !d.hidden; });
    },
    show(name, text) {
      const hit = [...callEls].reverse().find(x => x.name === name && x.c.classList.contains('run'));
      if (hit) hit.c.classList.replace('run', 'ok');
      const t = state.tools.byName && state.tools.byName[name];
      prose = null;
      body.insertBefore(outputPanel(t ? toolTitle(t) : human(name || 'Output'), text, { collapsible: true }), typing);
    },
    note(t) { body.insertBefore(el('p', 'note', t), typing); },
    error(t) { body.insertBefore(el('div', 'err', t), typing); },
    done() { typing.remove(); for (const x of callEls) x.c.classList.replace('run', 'ok'); }
  };
}

async function stream(path, body, onEvent) {
  let r;
  try { r = await post(path, body); } catch (e) { onEvent({ t: 'error', text: "Can't reach the Jarvis app. Is it still running?" }); onEvent({ t: 'done' }); return; }
  if (!r.ok || !r.body) { onEvent({ t: 'error', text: `The app said ${r.status}.` }); onEvent({ t: 'done' }); return; }
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let k;
    while ((k = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, k); buf = buf.slice(k + 1);
      if (line.trim()) { try { onEvent(JSON.parse(line)); } catch (_) { /* partial */ } }
    }
  }
}

async function send(text) {
  text = (text || '').trim();
  if (!text || state.busy) return;
  if (state.on === false) { await power(true); }
  input.value = ''; autosize();
  const u = el('div', 'msg user'); u.append(el('div', 'bubble', text)); thread.append(u);
  showEmpty();
  const bot = botMessage();
  toBottom(true);
  setBusy(true);
  await stream('/api/say', { text }, ev => {
    switch (ev.t) {
      case 'text': bot.text(ev.text); break;
      case 'call': bot.call(ev.name, ev.args); break;
      case 'result': bot.result(ev.name, ev.text); break;
      case 'show': bot.show(ev.name, ev.text); break;
      case 'note': bot.note(ev.text); break;
      case 'error': bot.error(ev.text); break;
      case 'done': bot.done(); if (ev.used != null) meter(ev.used, ev.ctx); setBusy(false); saveThread(); status(); break;
    }
    toBottom();
  });
  if (state.busy) { bot.done(); setBusy(false); }
  input.focus();
}

function meter(used, ctx) {
  state.used[state.persona] = used; state.ctx = ctx || state.ctx;
  const pct = Math.min(100, Math.round(100 * used / state.ctx));
  const m = $('#meter'); m.querySelector('span').style.width = pct + '%';
  m.setAttribute('aria-valuenow', pct); m.classList.toggle('warn', pct >= 45);
  $('#meter-text').textContent = used ? `${used.toLocaleString()} of ${state.ctx.toLocaleString()} tokens (${pct}%). Condenses by itself at 50%.` : 'Nothing said yet.';
}
const saveThread = () => { transcripts[state.persona] = thread.innerHTML; };

function autosize() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, window.innerHeight * 0.4) + 'px'; }
input.addEventListener('input', autosize);
input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(input.value); } });
$('#composer').addEventListener('submit', e => { e.preventDefault(); send(input.value); });
$('#stop').addEventListener('click', async () => {
  await post('/api/stop');
  const m = thread.lastElementChild;
  if (m) m.querySelector('.bot-body')?.append(el('p', 'note', 'Stopped. The conversation starts fresh from here.'));
  meter(0);
});
$('#new-chat').addEventListener('click', async () => {
  if (state.busy) return;
  await stream('/api/op', { op: 'reset' }, () => {});
  thread.replaceChildren(); saveThread(); meter(0); showEmpty(); input.focus();
});
$('#condense').addEventListener('click', async () => {
  if (state.busy) return;
  const bot = botMessage(); setBusy(true);
  await stream('/api/op', { op: 'compact' }, ev => { if (ev.t === 'note') bot.note(ev.text); if (ev.t === 'error') bot.error(ev.text); if (ev.t === 'done') { bot.done(); meter(ev.used || 0, ev.ctx); } });
  setBusy(false); saveThread();
});
$('#memory').addEventListener('click', async () => {
  let text = '';
  await stream('/api/op', { op: 'memory' }, ev => { if (ev.t === 'memory') text = ev.text; if (ev.t === 'error') text = ev.text; });
  $('#memory-text').textContent = text.trim() || 'Nothing yet. Tell Jarvis "remember that…" to add something.';
  $('#memory-dialog').showModal();
});
document.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));

/* ---------- personas ---------- */
function renderPersonas() {
  const box = $('#personas'); box.replaceChildren();
  for (const p of state.personas) {
    const b = el('button', null, cap(p)); b.type = 'button';
    b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', String(p === state.persona));
    b.addEventListener('click', () => switchPersona(p));
    box.append(b);
  }
}
async function switchPersona(p) {
  if (p === state.persona || state.busy) return;
  saveThread();
  state.persona = p;
  thread.innerHTML = transcripts[p] || '';
  thread.querySelectorAll('.call').forEach(c => { const d = c.nextElementSibling; if (d && d.classList.contains('call-detail')) c.addEventListener('click', () => { d.hidden = !d.hidden; }); });
  renderPersonas(); meter(state.used[p] || 0); setBusy(false); showEmpty();
  await loadTools();
}

/* ---------- status and power ---------- */
async function status() {
  try {
    const r = await post('/api/status'); const d = await r.json();
    state.on = d.on;
    const s = $('#status'); s.classList.toggle('on', d.on); s.classList.toggle('off', !d.on);
    $('#status-text').textContent = d.on ? (d.model || 'On') : 'AI is off';
    $('#offline').hidden = d.on;
    if (d.personas && d.personas.join() !== state.personas.join()) { state.personas = d.personas; renderPersonas(); }
  } catch (_) { $('#status-text').textContent = 'App not reachable'; }
}
async function power(on) {
  $('#status-text').textContent = on ? 'Turning on…' : 'Turning off…';
  await post('/api/power', { on });
  await status();
}
$('#power').addEventListener('click', () => power(!state.on));
$('#turn-on').addEventListener('click', () => power(true));

/* ---------- theme ---------- */
const savedTheme = localStorage.getItem('theme');
if (savedTheme) document.documentElement.dataset.theme = savedTheme;
$('#theme').addEventListener('click', () => {
  const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.dataset.theme = dark ? 'light' : 'dark';
  localStorage.setItem('theme', document.documentElement.dataset.theme);
});

/* ---------- views ---------- */
function view(name) {
  $('#view-chat').hidden = name !== 'chat'; $('#view-tools').hidden = name !== 'tools';
  document.querySelectorAll('.nav a').forEach(a => a.toggleAttribute('aria-current', a.dataset.view === name));
  if (name === 'chat') input.focus();
}
document.querySelectorAll('[data-view]').forEach(a => a.addEventListener('click', e => { e.preventDefault(); view(a.dataset.view); history.replaceState(null, '', '#' + a.dataset.view); }));

/* ---------- tools ---------- */
async function loadTools() {
  try {
    const r = await post('/api/tools'); const d = await r.json();
    if (d.error) throw new Error(d.error);
    d.byName = Object.fromEntries(d.tools.map(t => [t.name, t]));
    state.tools = d;
  } catch (e) { state.tools = { tools: [], groups: {}, byName: {}, error: String(e.message || e) }; }
  renderToolList(); renderQuick();
}
function renderQuick() {
  const ul = $('#quick'); ul.replaceChildren();
  for (const n of QUICK[state.persona] || QUICK.jarvis) {
    const t = state.tools.byName && state.tools.byName[n]; if (!t) continue;
    const li = el('li'), b = el('button'); b.type = 'button';
    b.append(el('span', null, toolTitle(t)), el('small', null, GROUPS[t.group] || human(t.group)));
    b.addEventListener('click', () => { view('tools'); openTool(n); });
    li.append(b); ul.append(li);
  }
  if (!ul.children.length) ul.append(el('li', 'small muted', state.tools.error ? 'Tools unavailable: is the AI on?' : 'No tools yet.'));
}
function renderToolList(filter = '') {
  const box = $('#tool-groups'); box.replaceChildren();
  const f = filter.trim().toLowerCase();
  const byGroup = {};
  for (const t of state.tools.tools || []) {
    if (t.name === 'remember' || t.name === 'calc') continue;
    if (f && !(toolTitle(t) + ' ' + t.name + ' ' + (t.help || '') + ' ' + t.description).toLowerCase().includes(f)) continue;
    (byGroup[t.group] = byGroup[t.group] || []).push(t);
  }
  const order = Object.keys(GROUPS);
  for (const g of Object.keys(byGroup).sort((a, b) => (order.indexOf(a) + 99) % 99 - (order.indexOf(b) + 99) % 99)) {
    box.append(el('h3', null, GROUPS[g] || human(g)));
    for (const t of byGroup[g].sort((a, b) => toolTitle(a).localeCompare(toolTitle(b)))) {
      const b = el('button', null, toolTitle(t)); b.type = 'button'; b.dataset.tool = t.name;
      if (t.name === state.openTool) b.setAttribute('aria-current', 'true');
      b.addEventListener('click', () => openTool(t.name));
      box.append(b);
    }
  }
  if (!box.children.length) box.append(el('p', 'small muted', state.tools.error ? "Couldn't load the tools. " + state.tools.error.trim().split('\n').pop().slice(0, 160) : 'Nothing matches.'));
}
$('#tool-search').addEventListener('input', e => renderToolList(e.target.value));

function field(key, spec, required) {
  const wrap = el('div', 'field');
  const id = 'f-' + key;
  const lab = el('label', null, spec.label || PARAMS[key] || human(key)); lab.htmlFor = id;
  if (required) lab.append(el('span', 'req', 'Required'));
  let inp;
  if (spec.enum) {
    inp = el('select');
    if (!required) inp.append(new Option('—', ''));
    for (const v of spec.enum) inp.append(new Option(ENUM[v] || human(String(v)), String(v)));
  } else {
    inp = el('input'); inp.type = 'text';
    if (/amount|salary|price|allowance|bonus|thirteenth|freelance|monthly|lump/.test(key)) inp.inputMode = 'decimal';
  }
  inp.id = id; inp.name = key; if (required) inp.required = true;
  const help = spec.help || plain(spec.description);
  wrap.append(lab, inp);
  if (help) { const h = el('small', null, help); h.id = id + '-help'; inp.setAttribute('aria-describedby', h.id); wrap.append(h); }
  if (help && help.length > 90) wrap.classList.add('wide');
  return wrap;
}

function openTool(name) {
  const t = state.tools.byName && state.tools.byName[name]; if (!t) return;
  state.openTool = name;
  document.querySelectorAll('.tool-groups button').forEach(b => b.toggleAttribute('aria-current', b.dataset.tool === name));
  const pane = $('#tool-pane'); pane.replaceChildren(); pane.scrollTop = 0;
  const head = el('div', 'tool-head');
  head.append(el('p', 'label', GROUPS[t.group] || human(t.group)), el('h1', null, toolTitle(t)), el('p', null, blurb(t)));
  pane.append(head);
  const form = el('form', 'form'); form.noValidate = false;
  const req = new Set(t.required || []);
  const keys = Object.keys(t.params || {});
  const main = keys.filter(k => req.has(k)).concat(keys.filter(k => !req.has(k)).slice(0, req.size ? 3 : 4));
  for (const k of main) form.append(field(k, t.params[k], req.has(k)));
  const rest = keys.filter(k => !main.includes(k));
  if (rest.length) {
    const d = el('details'); d.append(el('summary', null, `More options (${rest.length})`));
    const more = el('div', 'more'); for (const k of rest) more.append(field(k, t.params[k], false));
    d.append(more); form.append(d);
  }
  const actions = el('div', 'form-actions');
  const run = el('button', 'btn btn-primary', 'Run'); run.type = 'submit';
  const ask = el('button', 'btn', `Ask ${cap(state.persona)} about it`); ask.type = 'button';
  ask.addEventListener('click', () => { view('chat'); input.value = `Use ${toolTitle(t).toLowerCase()} to `; autosize(); input.focus(); });
  actions.append(run, ask, el('span', 'small muted', keys.length ? 'Leave a box empty to use the default.' : 'No settings needed.'));
  form.append(actions);
  const runs = el('div', 'runs');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const args = {};
    for (const i of form.querySelectorAll('input, select')) if (i.value.trim()) args[i.name] = i.value.trim();
    run.disabled = true; run.textContent = 'Running…';
    let d;
    try { d = await (await post('/api/run', { name, args })).json(); } catch (_) { d = { ok: false, output: "Can't reach the Jarvis app." }; }
    run.disabled = false; run.textContent = 'Run';
    const shown = Object.entries(args).map(([k, v]) => `${(t.params[k] || {}).label || PARAMS[k] || human(k)}: ${/^\d{4,}$/.test(v) && !/year|by|month/.test(k) ? Number(v).toLocaleString('en') : v}`).join(' · ');
    const panel = d.ok ? outputPanel(shown || toolTitle(t), d.output || 'Done.') : el('div', 'err', d.output || 'Failed.');
    let h = runs.querySelector('h2');
    if (!h) { h = el('h2', null, 'Results'); runs.prepend(h); }
    h.after(panel);
    panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
  pane.append(form, runs);
  const first = form.querySelector('input, select'); if (first) first.focus();
}

/* ---------- start ---------- */
renderPersonas(); showEmpty(); setBusy(false);
view(location.hash === '#tools' ? 'tools' : 'chat');
status(); loadTools();
setInterval(status, 30000);
