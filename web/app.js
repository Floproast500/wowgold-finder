'use strict';
/* WoW Gold Finder UI - vanilla JS, talks to the local Python server at /api/*. */
const UI_VERSION = '1.13.0'; // keep in step with wowgold/version.py VERSION
const TZ = new Date().getTimezoneOffset(); // minutes; sent so time-of-day stats use your local time

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const state = {
  status: null,
  tab: null,
  house: { deals: 'home', trends: 'home', market: 'home' },
  data: {},
  filters: {},
  sort: {},
  page: {}, // the first row of each list's page (lists keep their page across tab switches)
  pageSig: {},
  expanded: new Set(),
  signalFilter: 'all', // the Patterns tab: the pattern picked
  marketSignal: 'all', // the Market's Patterns: the pattern picked
  marketFilter: 'patterns', // the Market opens on Patterns, as the addon's does
  formFilled: false,
  drawer: null,
  creature: null,
  showUnproven: false,
  opts: { planMode: 'gold', party: '0', farmMode: 'gold', questSort: 'xp', deal: 'flips', craftView: 'now' },
};

function store(key, val) {
  try { if (val === undefined) return localStorage.getItem(key); localStorage.setItem(key, val); } catch { /* private mode */ }
  return null;
}

async function api(path, body) {
  const opts = { headers: {} };
  if (body !== undefined) {
    opts.method = 'POST';
    opts.headers['Content-Type'] = 'application/json';
    opts.headers['X-WoWGold'] = '1';
    opts.body = JSON.stringify(body);
  }
  const r = await fetch('/api/' + path, opts);
  let data = {};
  try { data = await r.json(); } catch { /* empty */ }
  if (r.status === 401 && data.login_required) {
    showLogin();
    const err = new Error('Sign in first.');
    err.login = true; // the app answered: polling mustn't report it as unreachable
    throw err;
  }
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  if (data && data.data_range) renderDataRange(data.data_range);
  return data;
}

/* ---------- where the numbers come from + the date filter ---------- */
const fmtWhen = (ts) => new Date(ts * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const fmtDay = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
// a date range with no snapshots in it: "between 1 Dec, 10:00 and 2 Dec, 10:00" (or "before"/"after" one end)
function rangeSpan(f) {
  if (f && f.from && f.to) return `between ${fmtWhen(f.from)} and ${fmtWhen(f.to)}`;
  if (f && f.from) return `after ${fmtWhen(f.from)}`;
  if (f && f.to) return `before ${fmtWhen(f.to)}`;
  return 'in your date range';
}
function rangeText(dr, short = false) {
  if (dr && !dr.from && dr.newest) { // there are snapshots, just none in the date range
    return short ? 'No snapshots in your date range' : `No snapshots ${esc(rangeSpan(dr.filter))} (your date range) · newest snapshot ${fmtWhen(dr.newest)}`;
  }
  if (!dr || !dr.from) return 'No auction data yet';
  const span = `${fmtWhen(dr.from)} → ${fmtWhen(dr.to)}`;
  return short ? `Data ${span}` : `Data ${span} · newest ${ago(dr.newest)}`;
}
function renderDataRange(dr) {
  state.dataRange = dr;
  $('#data-range-text').innerHTML = rangeText(dr);
  $('#pop-data-body').innerHTML = rangeDetails(dr);
  const f = dr.filter || { preset: 'all' };
  $$('.date-preset button').forEach((b) => b.classList.toggle('on', b.dataset.v === f.preset));
  $('#date-btn-label').textContent = PRESET_LABEL[f.preset] || 'Dates';
  $('#range-chip').innerHTML = rangeChip(dr);
  renderBanners();
}
const toLocalInput = (ts) => { if (!ts) return ''; const d = new Date(ts * 1000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
async function setDateRange(range) {
  const r = await api('settings', { date_range: range });
  state.status.profile = r.profile;
  state.data = {};
  $('#date-custom').hidden = true;
  if (state.drawer) drawerLoading();
  const st = await api('status');
  state.status = st;
  renderStatus();
  loadTab(true);
  if (state.drawer) loadDrawer();
}

/* ---------- phone access (Tailscale) ---------- */
function showLogin() {
  $('#login').hidden = false;
  setTimeout(() => $('#login-password').focus(), 50);
}
async function submitLogin(e) {
  e.preventDefault();
  const msg = $('#login-msg');
  try {
    await api('login', { password: $('#login-password').value });
    location.reload();
  } catch (err) {
    msg.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
}
async function loadRemote() {
  if (state.status?.remote_session || !$('#remote-card')) return;
  let r;
  try { r = await api('remote'); } catch { return; }
  renderRemote(r);
}
function renderRemote(r) {
  const ts = r.tailscale;
  $('#f-remote').checked = r.enabled;
  $('#f-remote').disabled = !r.has_password;
  $('#btn-remote-signout').hidden = !r.enabled; // nothing to sign out while phone access is off
  const step = (done, html) => `<li class="${done ? 'done' : ''}">${done ? '✓ ' : ''}${html}</li>`;
  $('#remote-steps').innerHTML = [
    step(ts.installed, ts.installed ? 'Tailscale is installed on this PC.' : 'Install Tailscale on this PC and on your phone (<code>tailscale.com/download</code>), and sign in to the <b>same account</b> on both.'),
    step(ts.signed_in, ts.signed_in ? `Signed in: this PC is <code>${esc(ts.dns_name || '')}</code>.` : 'Sign in to Tailscale on this PC.'),
    step(r.has_password, r.has_password ? 'Password set.' : 'Choose a password below (your phone asks for it once a month).'),
    step(r.enabled, r.enabled ? 'Phone access is on.' : 'Turn on Phone access with the switch.'),
    step(ts.serving, ts.serving ? 'Tailscale is publishing the app to your devices.' : `On this PC, run once in a terminal: <code>${esc(ts.command)}</code> (it keeps working after restarts).`),
  ].join('');
  const url = ts.url;
  if (url && r.enabled && ts.serving) {
    let qr = '';
    try {
      const q = qrcode(0, 'M');
      q.addData(url);
      q.make();
      qr = q.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
    } catch { /* no QR */ }
    $('#remote-url').innerHTML = `<div class="remote-url"><div class="qr">${qr}</div><div>On your phone (with Tailscale on), open<br><a href="${esc(url)}" target="_blank" rel="noopener"><b>${esc(url)}</b></a><br><span class="muted small">${r.sessions} phone${r.sessions === 1 ? '' : 's'} signed in.</span></div></div>`;
  } else {
    $('#remote-url').innerHTML = '';
  }
}
async function remoteAction(action, extra = {}) {
  const msg = $('#remote-msg');
  try {
    renderRemote(await api('remote', { action, ...extra }));
    msg.innerHTML = '<span class="ok">Saved.</span>';
    if (action === 'password') $('#remote-password').value = '';
  } catch (e) {
    msg.innerHTML = `<span class="error">${esc(e.message)}</span>`;
    loadRemote();
  }
}

/* ---------- formatting ---------- */
function money(c) {
  if (c == null || Number.isNaN(c)) return '<span class="muted">—</span>';
  c = Math.round(c);
  const neg = c < 0;
  c = Math.abs(c);
  const g = Math.floor(c / 10000), s = Math.floor((c % 10000) / 100), cp = c % 100;
  const parts = [];
  if (g) {
    parts.push(`<span class="g">${g.toLocaleString()}</span><i class="g">g</i>`);
    if (s && g < 1000) parts.push(`<span class="s">${s}</span><i class="s">s</i>`);
  } else {
    if (s) parts.push(`<span class="s">${s}</span><i class="s">s</i>`);
    if (cp || !s) parts.push(`<span class="c">${cp}</span><i class="c">c</i>`);
  }
  return `<span class="money">${neg ? '−' : ''}${parts.join(' ')}</span>`;
}
function moneyText(c) {
  if (c == null) return '';
  c = Math.round(c);
  const a = Math.abs(c);
  if (a >= 10000) return (c / 10000).toFixed(a >= 1e6 ? 0 : 2) + 'g';
  if (a >= 100) return `${Math.trunc(c / 100)}s ${a % 100}c`;
  return `${c}c`;
}
function pct(v, signed = true) {
  if (v == null || Number.isNaN(v)) return '<span class="muted">—</span>';
  const cls = v > 0.0005 ? 'up' : v < -0.0005 ? 'down' : '';
  const t = (v * 100).toFixed(Math.abs(v) < 0.1 ? 1 : 0);
  const arrow = signed && cls ? (v > 0 ? '↑' : '↓') : '';
  return `<span class="${cls}">${arrow}${signed && v > 0 ? '+' : ''}${t}%</span>`;
}
function num(v, digits = 0) {
  if (v == null) return '<span class="muted">—</span>';
  return Number(v).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}
function perDay(v) {
  if (v == null) return '<span class="muted" title="Needs a few hours of snapshots">—</span>';
  return v < 10 ? (Math.round(v * 10) / 10).toString() : num(v);
}
function days(r) {
  if (r.no_recent_sales) return '<span class="down" title="No sales seen in the price-memory window">none seen</span>';
  if (r.days_to_sell == null) return '<span class="muted">—</span>';
  if (r.days_to_sell < 1) return '<1 day';
  return `${r.days_to_sell.toFixed(1)} days`;
}
/* how long ago: one format with the addon's ns.Ago and the app's timefmt.ago_text (whole minutes,
   hours and days gone by) */
function ago(ts, now = Date.now() / 1000) {
  if (!ts) return 'never';
  const s = Math.max(0, Math.trunc(now - ts));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 172800) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)} days ago`;
}
function itemCell(r, house) {
  const variant = r.variant ? badge('kind', 'variant', 'Variant with bonus stats, priced separately') : '';
  return `<span class="item q-${esc(r.quality || 'COMMON')}" data-item="${esc(r.key)}" data-house="${house || 'home'}">${esc(r.name)}</span>${variant}`;
}
/* "Likely gone": listings this far under market value disappear at a measured rate per
   hour (bought or pulled); with the snapshot's age that gives the chance it's still there. */
function stillListed(r, house = 'home') {
  const ts = state.status?.houses?.[house]?.last_ts;
  if (r.gone_rate == null || !ts) return null;
  return Math.exp(-r.gone_rate * Math.max(0, Date.now() / 1000 - ts) / 3600);
}
function goneTag(r, house = 'home') {
  const p = stillListed(r, house);
  if (p == null || p >= 0.5) return '';
  const half = Math.log(2) / r.gone_rate;
  const halfText = half < 1 ? `${Math.max(1, Math.round(half * 60))} min` : `${Math.round(half * 10) / 10}h`;
  return badge('likely-gone', 'likely gone', `On your auction house, half of the listings this cheap are gone within about ${halfText}. This data is ${ago(state.status.houses[house].last_ts)}, so there's about a ${Math.round(p * 100)}% chance it's still listed. Check in game before counting on it.`);
}
function starCell(r) {
  const on = (state.status?.profile.watchlist || []).includes(r.key);
  return `<button type="button" class="icon-btn star" data-star="${esc(r.key)}" title="${on ? 'Stop watching' : 'Watch'}" aria-label="Watch" aria-pressed="${on}">${icon('watch')}</button>`;
}
function sparkline(vals, w = 90, h = 24) {
  if (!vals || vals.length < 2) return '';
  const min = Math.min(...vals), max = Math.max(...vals);
  const span = max - min || 1;
  const pts = vals.map((v, i) => `${((i / (vals.length - 1)) * (w - 2) + 1).toFixed(1)},${(h - 2 - ((v - min) / span) * (h - 4)).toFixed(1)}`);
  const color = vals[vals.length - 1] >= vals[0] ? 'var(--up)' : 'var(--down)';
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline fill="none" stroke="${color}" stroke-width="1.5" points="${pts.join(' ')}"/></svg>`;
}

const SIGNALS = {
  dip: ['Dip', "Price is far below its own 7-day median (robust z-score ≤ −2 and at least 15% lower), and it isn't in a steady downtrend. Buy, then relist near what it sells for (what buyers have paid lately)."],
  spike: ['Spike', 'Price is far above its median. A good moment to sell any you hold; risky to buy.'],
  uptrend: ['Uptrend', 'A steady rise over 3 days (log-linear fit, R² ≥ 0.5). Holding stock may pay; flips can be priced higher.'],
  downtrend: ['Downtrend', 'A steady fall over 3 days. Sell stock sooner rather than later; wait before buying.'],
  breakout_up: ['Breakout ↑', 'Price moved above its 3-day high. Momentum, but often overshoots.'],
  breakout_down: ['Breakdown ↓', 'Price dropped below its 3-day low. Information only: falling prices often keep falling.'],
  oversold: ['Oversold', 'RSI ≤ 25: prices fell hard in a short time and often bounce back. Only shown for items whose price really moves both ways.'],
  overbought: ['Overbought', 'RSI ≥ 75: prices rose fast and often pull back.'],
  golden_cross: ['Golden cross', 'The 6-hour average crossed above the 24-hour average: short-term momentum turned up.'],
  death_cross: ['Death cross', 'The 6-hour average crossed below the 24-hour average: short-term momentum turned down.'],
  supply_flood: ['Flooded', 'Far more units listed than usual. Prices tend to soften; good time to buy, bad time to sell.'],
  range: ['Range', 'Crossed between its low (20th percentile) and high (80th percentile) band at least 3 times in 3 days without trending. Buy near the low end; the sell target is capped at what buyers have actually paid.'],
};
function sigBadge(s) {
  const [label] = SIGNALS[s.type] || [s.type];
  return `<span class="sig sig-${esc(s.tone)}" title="${esc(s.text)}">${esc(label)}</span>`;
}

/* ---------- glance, hover, click ----------
   A table cell shows its value at a glance. Its grey hints (.sub lines and small muted notes), any
   tag after the row's first, the rest of a list and over-long text go to the cell's hover text;
   clicking the row opens its drill-down, where everything is shown in full. */
// characters a cell shows before it's cut short (the rest on hover)
const GLANCE_LONG = 48;
function plainText(html) {
  return String(html ?? '').replace(/<br\s*\/?>/g, ', ').replace(/<(?:span|div) class="(?:badge|sig|sub)\b/g, ' $&')
    .replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
}
// [start, end] of the closing tag that matches an opening <tag ...> ending at `from`
function closeTag(html, tag, from) {
  const re = new RegExp(`<(/?)${tag}\\b[^>]*>`, 'g');
  re.lastIndex = from;
  let depth = 1;
  for (let m; (m = re.exec(html));) {
    depth += m[1] ? -1 : 1;
    if (!depth) return [m.index, m.index + m[0].length];
  }
  return [html.length, html.length];
}
// the lines of a cell split at its own <br>s (not ones inside a tag, such as a hint's)
function topLines(html) {
  const lines = [];
  let depth = 0, from = 0;
  for (const m of html.matchAll(/<(\/?)([a-z0-9]+)\b[^>]*?(\/?)>/gi)) {
    const tag = m[2].toLowerCase();
    if (tag === 'br') { if (!depth) { lines.push(html.slice(from, m.index)); from = m.index + m[0].length; } continue; }
    if (m[3] || ['img', 'input', 'hr', 'wbr'].includes(tag)) continue;
    depth = Math.max(0, depth + (m[1] ? -1 : 1));
  }
  lines.push(html.slice(from));
  return lines;
}
// one cell: { html: what shows, tips: [hover lines], tags: tags kept (0 or 1) }
function glance(html, tagFree = true, first = false) {
  let src = String(html ?? '');
  const tips = [];
  // a list (one line each): the first line shows, "+N" says how many more, the whole list on hover
  const lines = topLines(src);
  const list = lines.length > 1;
  if (list) { tips.push(lines.map(plainText).filter(Boolean).join(' · ')); src = lines[0]; }
  let out = '', at = 0, tags = 0, dropped = 0;
  const open = /<(span|div)\b([^>]*)>/g;
  for (let m; (m = open.exec(src));) {
    const cls = ` ${(m[2].match(/class="([^"]*)"/) || [])[1] || ''} `;
    const hint = cls.includes(' sub ') || (cls.includes(' muted ') && cls.includes(' small '));
    const tag = cls.includes(' badge ') || cls.includes(' sig ');
    if (!hint && !tag) continue;
    const [inner, end] = closeTag(src, m[1], m.index + m[0].length);
    open.lastIndex = end;
    if (tag && tagFree && !tags) { tags = 1; continue; } // the row's one tag stays
    const text = plainText(src.slice(m.index + m[0].length, inner));
    const title = (m[2].match(/title="([^"]*)"/) || [])[1];
    if (!list && (text || title)) tips.push(title && title !== text ? (text ? `${text} (${title})` : title) : text);
    if (tag) dropped++;
    out += src.slice(at, m.index);
    at = end;
  }
  out += src.slice(at);
  if (!plainText(out) && !/<(svg|button|img)\b/.test(out)) return { html, tips: [], tags: 0 }; // nothing but hints: keep it whole
  if (dropped || list) out += ` <span class="more-n">+${dropped + (list ? lines.length - 1 : 0)}</span>`;
  if (!first && plainText(out).length > GLANCE_LONG) { tips.unshift(plainText(out)); out = `<span class="clip">${out}</span>`; }
  return { html: out, tips, tags };
}
// the drill-down's facts: every column the row doesn't show, and every cell that hid something,
// in full; a column without a label (buttons) shows as is
function drillFacts(cells) {
  const items = cells.filter((x) => x.hidden || x.tips.length).map((x) => (x.c.label
    ? `<div><dt>${x.c.label}</dt><dd>${x.full}</dd></div>` : `<div><dd>${x.full}</dd></div>`));
  return items.length ? `<dl class="facts drill">${items.join('')}</dl>` : '';
}
const isPhone = () => typeof matchMedia === 'function' && matchMedia('(max-width: 760px)').matches;

/* ---------- one look per element: tags, drop-downs, pagers ---------- */
// the first tag (a badge or a pattern) in a cell, or ''
function firstTag(html) {
  const src = String(html ?? '');
  const m = /<span class="(?:badge|sig)\b[^>]*>/.exec(src);
  if (!m) return '';
  return src.slice(m.index, closeTag(src, 'span', m.index + m[0].length)[1]);
}
// a drop-down: options [[value, label]]; attrs are the select's own (data-*, aria-label)
function selectHtml(attrs, options, value) {
  return `<select ${attrs}>${options.map(([v, l]) => `<option value="${esc(v)}"${String(v) === String(value) ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
}
// rows a page in lists the page cuts itself (the server's lists say their own)
const PAGE_SIZE = 100;
// under a list that shows part of its rows: "◀ 81–160 of 6,011 ▶", the page number on hover;
// nothing when it all fits on one page. A button's data-page is the first row of its page. note: a
// second line for the hover (e.g. how many rows the app keeps)
function pager(total, offset, size, note = '') {
  if (!(total > size)) return '';
  const a = offset + 1, b = Math.min(total, offset + size);
  const page = Math.floor(offset / size) + 1, pages = Math.ceil(total / size);
  return `<nav class="pager" title="Page ${page} of ${pages}${note ? '&#10;' + esc(note) : ''}" aria-label="Pages">`
    + `<button type="button" class="icon-btn" data-page="${Math.max(0, offset - size)}" aria-label="Previous page"${offset > 0 ? '' : ' disabled'}>◀</button>`
    + `<span class="pager-text">${num(a)}–${num(b)} of ${num(total)}</span>`
    + `<button type="button" class="icon-btn" data-page="${offset + size}" aria-label="Next page"${b < total ? '' : ' disabled'}>▶</button></nav>`;
}

/* ---------- generic sortable table ----------
   A row shows its name, one number (the one the list is sorted by) and one tag; the other columns
   are in the row's hover text and its drill-down. Sort picks the number. Long lists come in pages. */
// does a row pass the text in a table's filter box? (searchText: what the box searches, the name by default)
function matchesFilter(name, r, searchText) {
  const filter = (state.filters[name] || '').toLowerCase();
  return !filter || (searchText ? searchText(r) : r.name).toLowerCase().includes(filter);
}
// opts: defaultSort, main (the number to show unless you sort by another), sorts: false (the list
// keeps its own order: no Sort), page: { total, offset, limit, go(offset), sorts, note } for a list
// the server pages (sorts: the server sorts it by state.sort[name], so Sort asks it for page 1 in
// the new order; note: the pager's second hover line), serverFiltered, rowId, rowClick, expand,
// empty, sinkLast, pinFirst, dim, searchText
function table(name, rows, cols, opts = {}) {
  const el = $(`#${name}-table`);
  const filter = (state.filters[name] || '').toLowerCase();
  let list = rows;
  if (filter && !opts.serverFiltered) list = list.filter((r) => matchesFilter(name, r, opts.searchText));
  // a column marked hideEmpty only shows when some row has a value for it
  cols = cols.filter((c) => !c.hideEmpty || rows.some((r) => { const v = c.val ? c.val(r) : r[c.k]; return v != null && v !== 0 && v !== ''; }));
  const sort = opts.sorts === false ? opts.defaultSort : (state.sort[name] || opts.defaultSort);
  // a page from the server comes in its list's order: sorting one page would mix the pages up
  if (!opts.page && (sort || opts.sinkLast || opts.pinFirst)) {
    const col = sort && cols.find((c) => c.k === sort.k);
    const val = col?.sortVal || ((r) => r[sort.k]);
    list = [...list].sort((a, b) => {
      if (opts.sinkLast) { // e.g. "likely gone": always below the rest
        const sa = !!opts.sinkLast(a), sb = !!opts.sinkLast(b);
        if (sa !== sb) return sa ? 1 : -1;
      }
      if (opts.pinFirst) {
        const pa = opts.pinFirst(a), pb = opts.pinFirst(b);
        if (pa !== pb) return pa ? -1 : 1;
      }
      if (!sort || !col) return 0;
      let x = val(a), y = val(b);
      if (x == null) x = sort.asc ? Infinity : -Infinity;
      if (y == null) y = sort.asc ? Infinity : -Infinity;
      if (typeof x === 'string') return sort.asc ? x.localeCompare(y) : y.localeCompare(x);
      return sort.asc ? x - y : y - x;
    });
  }
  if (!list.length) {
    // rows exist but the filter box hides them all: say so, not "there's nothing"
    const hidden = filter && !opts.serverFiltered && rows.length;
    const empty = opts.empty || 'Nothing here.';
    el.innerHTML = hidden
      ? stateBlock('filtered', `Nothing matches "${esc(state.filters[name])}"`, `Clear the filter box to see all ${rows.length}.`, { act: 'clear-filter', arg: name, label: 'Clear filter' })
      : (empty.startsWith('<div') ? empty : stateBlock('empty', empty));
    return;
  }
  // pages: the server's, or this list's own; back to the first page when the filter, the sort or
  // the rows change (a page kept across tab switches otherwise)
  state.page = state.page || {};
  state.pageSig = state.pageSig || {};
  const server = opts.page;
  const size = server ? server.limit : PAGE_SIZE;
  const sig = `${filter}|${sort ? sort.k + ':' + sort.asc : ''}|${list.length}`;
  if (!server && state.pageSig[name] !== sig) { state.pageSig[name] = sig; state.page[name] = 0; }
  let offset = server ? server.offset : (state.page[name] || 0);
  if (!server && offset >= list.length) offset = 0;
  const total = server ? server.total : list.length;
  const pageRows = server ? list : list.slice(offset, offset + size);
  // the columns a row shows: its name, one number (the one you sorted by, else the list's own) and
  // any marked keep (buttons)
  const nameCol = cols.findIndex((c) => !c.num);
  const picked = opts.sorts !== false && state.sort[name] && cols.find((c) => c.k === state.sort[name].k && c.num);
  const main = picked || cols.find((c) => c.k === opts.main) || (sort && cols.find((c) => c.k === sort.k && c.num))
    || cols.find((c) => c.num && !c.minor) || cols.find((c) => c.num);
  const shows = (c, i) => i === nameCol || c === main || c.keep;
  const cls = (c) => (c.num ? 'num' : '');
  // glance, hover, click: each cell trimmed to its value (the rest in its hover text), the other
  // columns in the row's hover, each row's drill-down from all of it and the view's own detail
  const shown = pageRows.map((r) => {
    let tagFree = true;
    const cells = cols.map((c, i) => {
      const full = c.fmt ? c.fmt(r) : esc(r[c.k]);
      if (!shows(c, i)) return { c, full, hidden: true, html: '', tips: [], tags: 0 };
      const g = glance(full, tagFree, i === nameCol);
      if (g.tags) tagFree = false;
      return { c, full, ...g };
    });
    const hiddenCells = cells.filter((x) => x.hidden);
    // the row's one tag, when only a column it doesn't show has one
    const tag = tagFree && nameCol >= 0 ? hiddenCells.map((x) => firstTag(x.full)).find(Boolean) : '';
    if (tag) cells[nameCol].html += tag;
    const hover = hiddenCells.map((x) => {
      const t = plainText(x.full);
      return t && x.c.label ? `${plainText(x.c.label)}: ${t}` : t;
    }).filter(Boolean).join(' · ');
    const item = (cells[nameCol >= 0 ? nameCol : 0].full.match(/data-item="([^"]*)"(?: data-house="([^"]*)")?/) || []);
    const drill = !opts.rowClick && !!(opts.expand || hiddenCells.length || cells.some((x) => x.tips.length));
    return { r, cells, drill, item, hover };
  });
  const visible = cols.filter(shows);
  const chev = shown.some((x) => x.drill);
  const head = (chev ? '<th class="chev"></th>' : '') + visible.map((c) => `<th data-sort="${c.k}" class="${cls(c)} ${sort?.k === c.k ? 'sorted' + (sort.asc ? ' asc' : '') : ''}"${c.title ? ` title="${esc(c.title)}"` : ''}>${c.label}${c.info ? ' ' + infoButton(c.infoTitle || c.label, c.info) : ''}</th>`).join('');
  const body = shown.map(({ r, cells, drill, item, hover }) => {
    const id = opts.rowId ? opts.rowId(r) : r.key;
    const open = drill && state.expanded.has(`${name}:${id}`);
    const tds = cells.filter((x) => !x.hidden).map((x) => `<td class="${cls(x.c)}"${x.tips.length ? ` title="${x.tips.join(' · ').replace(/"/g, '&quot;')}"` : ''}>${x.html}</td>`).join('');
    const chart = item[1] ? `<p><button type="button" class="btn small" data-item="${item[1]}" data-house="${item[2] || 'home'}">${icon('chart')}Chart and details</button></p>` : '';
    // (an item's: its text, Used in and Drops in after the row's own, as the item view has them)
    const own = item[1] ? `<div class="drill-item" data-drill-item="${item[1]}"></div>` : '';
    const expandRow = open ? `<tr class="expand"><td colspan="${visible.length + 1}">${drillFacts(cells)}${opts.expand ? opts.expand(r) : chart}${own}</td></tr>` : '';
    // a row with nothing more to show opens its item (or the view's own page) instead
    const click = drill || opts.rowClick || item[1];
    const rowCls = [click ? 'clickable' : '', opts.dim && opts.dim(r) ? 'dim' : ''].filter(Boolean).join(' ');
    return `<tr data-row="${esc(id)}"${hover ? ` title="${esc(hover)}"` : ''}${rowCls ? ` class="${rowCls}"` : ''}${!drill && !opts.rowClick && item[1] ? ` data-open-item="${item[1]}" data-open-house="${item[2] || 'home'}"` : ''}>${chev ? `<td class="chev">${drill ? icon('expand', open ? 'turn' : '') : ''}</td>` : ''}${tds}</tr>${expandRow}`;
  }).join('');
  // Sort: the number a row shows, from every column it could be (not where the list keeps its own
  // order, nor on a server's pages it doesn't sort)
  const fixed = opts.sorts === false || opts.serverFiltered || (server && !server.sorts);
  const sortable = fixed ? [] : cols.filter((c, i) => c.num || i === nameCol);
  const tools = sortable.length > 2
    ? `<div class="table-tools"><span class="seg-label">Sort</span>${selectHtml(`data-sort-by="${name}" aria-label="Sort"`, sortable.map((c) => [c.k, plainText(c.label)]), sort?.k)}</div>` : '';
  el.innerHTML = `${tools}<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>${pager(total, offset, size, server?.note)}`;
  if (el.querySelectorAll) fillDrillItems(el);
  const redraw = () => table(name, rows, cols, opts);
  // a new order on a server's pages: its first page in that order
  const resort = () => (server ? server.go(0) : redraw());
  el.onchange = (e) => {
    const s = e.target.closest('[data-sort-by]');
    if (!s) return;
    const col = cols.find((c) => c.k === s.value);
    state.sort[name] = { k: s.value, asc: opts.defaultSort?.k === s.value ? !!opts.defaultSort.asc : !col?.num };
    resort();
  };
  el.onclick = (e) => {
    if (e.target.closest('.info, [popover]')) return;
    const pg = e.target.closest('[data-page]');
    if (pg) {
      if (pg.disabled) return;
      if (server) { server.go(Number(pg.dataset.page)); return; }
      state.page[name] = Number(pg.dataset.page);
      return redraw();
    }
    const th = e.target.closest('th[data-sort]');
    if (th) {
      if (opts.sorts === false || (server && !server.sorts)) return;
      const k = th.dataset.sort;
      const cur = state.sort[name] || opts.defaultSort;
      state.sort[name] = { k, asc: cur?.k === k ? !cur.asc : false };
      return resort();
    }
    if (e.target.closest('.item, .star, button, a, select, tr.expand')) return;
    const tr = e.target.closest('tr[data-row]');
    if (!tr) return;
    if (opts.rowClick) { opts.rowClick(list.find((r) => String(opts.rowId ? opts.rowId(r) : r.key) === tr.dataset.row)); return; }
    if (tr.dataset.openItem) { openItem(tr.dataset.openItem, tr.dataset.openHouse || 'home'); return; }
    if (chev && tr.querySelector('td.chev svg')) {
      const id = `${name}:${tr.dataset.row}`;
      state.expanded.has(id) ? state.expanded.delete(id) : state.expanded.add(id);
      redraw();
    }
  };
}

/* ---------- status / header ---------- */
// [[id, name], ...]; older app versions sent {id: name}, so accept both
const rulesetList = (st) => (Array.isArray(st.rulesets) ? st.rulesets : Object.entries(st.rulesets || {}));

async function loadStatus() {
  state.status = await api('status');
  state.heardAt = Date.now();
  state.pollFails = 0;
  renderStatus();
}

function renderStatus() {
  const st = state.status;
  const p = st.profile;
  const profNames = Object.fromEntries(st.professions.map((x) => [x.id, x.name]));
  const profs = p.professions.map((x) => `${esc(profNames[x.id] || '#' + x.id)} ${x.skill}`).join(', ') || 'no professions set';
  $('#context').innerHTML = `${esc(Object.fromEntries(rulesetList(st))[p.ruleset] || 'Ruleset ' + p.ruleset)} · <b>${p.faction === 'horde' ? 'Horde' : 'Alliance'}</b> · ${money(p.gold * 10000)}<span class="profs"> · ${profs}</span>`;
  $$('[data-hl]').forEach((b) => { b.textContent = houseName(b.dataset.hl); });
  $('#data-heard').hidden = true;

  const job = st.job;
  $('#job').hidden = !job.running;
  if (job.running) {
    $('#job-msg').textContent = job.message || job.name;
    $('#job-bar').style.width = job.total ? `${Math.round((100 * job.done) / job.total)}%` : '15%';
  }
  $('#btn-refresh').disabled = !st.has_credentials && !(st.feed && st.feed.on);
  if (st.data_range) renderDataRange(st.data_range);
  else renderBanners();
  renderWarnings(st);

  $('#cred-card').hidden = st.mode === 'server';
  $('#btn-resync').hidden = st.mode === 'server';
  $('#cred-saved').hidden = !st.has_credentials;
  if (state.keyKnown !== st.has_credentials) { // the key steps fold away once a key is saved
    state.keyKnown = st.has_credentials;
    $('#key-steps').open = !st.has_credentials;
  }
  renderBackground(st.background);
  renderFeed(st.mode === 'server' ? null : st.feed);
  renderAddon(st.addon);
  renderUpdate(st.update);
  document.body.classList.toggle('remote', !!st.remote_session);
  $('#remote-note').hidden = !st.remote_session;
  if (!st.remote_session && state.tab === 'setup' && !state.remoteLoaded) { state.remoteLoaded = true; loadRemote(); }
  renderAlerts(st.alerts || []);
  const home = st.houses.home;
  const thr = st.thresholds;
  const houseRow = (label, h) => `<tr><td>${label}</td><td>#${h.id} ${esc(h.name || '')}</td><td>${num(h.auctions)} auctions · ${h.snapshots} snapshots · ${ago(h.last_ts)}</td></tr>`;
  $('#data-status').innerHTML = `<div class="table-wrap">
    <table class="book"><tbody>
      ${houseRow(esc(houseName('home')), home)}
      ${houseRow('Blackwater AH', st.houses.blackwater)}
      ${st.houses.other ? houseRow(esc(houseName('other')), st.houses.other) : ''}
      <tr><td>Items cached</td><td colspan="2">${num(st.items_cached)}</td></tr>
      <tr><td>Recipe skill data</td><td colspan="2">${thr ? `client build ${esc(thr.version)} (${num(thr.rows)} rows)` : 'not loaded'}</td></tr>
      <tr><td>Community game data (forever-db)</td><td colspan="2">${fdbText(st.foreverdb)}</td></tr>
      <tr><td>Auto refresh</td><td colspan="2">${st.refresh_minutes ? `checks about a minute after Blizzard publishes each auction house (and at least every ${st.refresh_minutes} min)${st.next_check_at ? `; next check ${fmtTime(st.next_check_at)}` : ''}` : 'off'}</td></tr>
      ${st.feed && st.feed.available ? `<tr><td>Shared prices</td><td colspan="2">${feedLine(st.feed)}</td></tr>` : ''}
      <tr><td>Blizzard access token</td><td colspan="2">${st.token ? `renewed automatically ${ago(st.token.issued_at)}, valid until ${new Date(st.token.expires_at * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}` : 'requested on the next download'}</td></tr>
    </tbody></table></div>`;

  if (!state.formFilled) fillProfile(p);
  renderTabSettings();
  fillGlobalSettings(p);
  renderProfessionOptions();
}

/* ---------- each tab's own settings (the same as the addon's tabs): saved at once, the list redone ---------- */
// "1g", "50s", "2g 50s" for gold as a number; 0 is "none"
function goldText(v) {
  const c = Math.round((v || 0) * 10000);
  if (c <= 0) return 'none';
  const g = Math.floor(c / 10000), sv = Math.floor((c % 10000) / 100);
  if (g && sv) return `${g}g ${sv}s`;
  if (g) return `${g}g`;
  return sv ? `${sv}s` : `${c % 100}c`;
}
const pctText = (v) => `${Math.round((v || 0) * 100)}%`;
// kind -> caption, the values to pick from (the one you have is added), its label, the hover
const TAB_SETTING_KINDS = {
  min_profit: ['Min profit', [0, 0.1, 0.25, 0.5, 1, 2, 5, 10, 25], goldText, 'Hides what makes less than this in all.'],
  min_roi: ['Min return', [0, 0.05, 0.1, 0.15, 0.25, 0.5, 1], pctText, 'Profit as a share of what you spend: at 15%, spending 1g must make 15s.'],
  max_crafts: ['Max crafts', [1, 3, 5, 10, 20, 50, 100], String, 'The most crafts of one recipe (it also stops at what sells).'],
  own_value: ['Own materials', ['market', 'free'], (v) => (v === 'free' ? 'Free' : 'Market price'), 'Materials in your bags and bank. Market price: what selling them would make (their real cost). Free: they cost nothing, so more crafts look profitable.'],
  competition: ['Competition', [0, 0.25, 0.5, 0.75, 0.9], pctText, 'How much other players get to first.'],
  kill_rate: ['Kills an hour', [0, 20, 30, 40, 60, 80, 120], (v) => (v > 0 ? String(v) : 'Yours'), 'Creatures you kill an hour, for skinning. Yours: timed from your fights (40 until ten are timed).'],
};
const settingKind = (key) => TAB_SETTING_KINDS[key] || TAB_SETTING_KINDS[(key.match(/_(min_profit|min_roi|competition)$/) || [])[1]];
// an on/off button (one look for every toggle)
function toggleHtml(attrs, label, on, title = '') {
  return `<button type="button" class="btn toggle" ${attrs} aria-pressed="${!!on}"${title ? ` title="${esc(title)}"` : ''}>${esc(label)}</button>`;
}
// one tab setting: "Min profit [1g]", what it does on hover
function tabSetting(key, value) {
  if (key === 'use_known_recipes') {
    return `<span class="toolbar-group">${toggleHtml(`data-setting-toggle="${key}"`, 'Known recipes only', value !== false, 'Only recipes your imported character knows (all recipes until you import it).')}</span>`;
  }
  const kind = settingKind(key);
  if (!kind) return '';
  const [label, values, text, tip] = kind;
  const opts = value == null || values.includes(value) ? values : [...values, value].sort((a, b) => (typeof a === 'number' ? a - b : 0));
  return `<span class="toolbar-group" title="${esc(tip)}"><span class="seg-label">${esc(label)}</span>${selectHtml(`data-setting="${key}" aria-label="${esc(label)}"`, opts.map((v) => [v, text(v)]), value)}</span>`;
}
function renderTabSettings() {
  const p = state.status?.profile;
  if (!p) return;
  $$('[data-settings]').forEach((el) => { el.innerHTML = el.dataset.settings.split(' ').map((k) => tabSetting(k, p[k])).join(''); });
  const gold = $('#f-gold');
  if (gold && document.activeElement !== gold) gold.value = p.gold;
}
// a tab setting (or one of Settings' global options) changed: saved for the app at once, every list
// worked out again. True once it's saved
async function saveTabSetting(changes) {
  try {
    const r = await api('settings', changes);
    state.status.profile = r.profile;
  } catch (e) { alertMsg(e); return false; }
  state.data = {};
  renderTabSettings();
  loadTab(true);
  return true;
}

/* ---------- Settings' global options (auction house costs, estimates): the addon's Advanced page ----------
   data-global is the app's key; data-scale shows it that many times over (100: a share as a %) */
function fillGlobalSettings(p, all = false) {
  if (!p) return;
  $$('[data-global]').forEach((el) => {
    const v = p[el.dataset.global];
    if (v == null || (!all && el === document.activeElement)) return; // never under your typing
    if (el.type === 'checkbox') el.checked = !!v;
    else el.value = String(+(v * Number(el.dataset.scale || 1)).toFixed(2));
  });
}
// one changed: saved at once (the app keeps it in range), "Saved." in its card
async function saveGlobalSetting(el) {
  const v = el.type === 'checkbox' ? el.checked : el.value.trim() === '' ? NaN : Number(el.value) / Number(el.dataset.scale || 1);
  const msg = el.closest('.card')?.querySelector('.section-meta');
  if (Number.isNaN(v)) { fillGlobalSettings(state.status.profile, true); return; } // emptied: back to the saved value
  if (msg) msg.innerHTML = '<span class="spinner"></span>';
  const ok = await saveTabSetting({ [el.dataset.global]: v });
  fillGlobalSettings(state.status.profile, true);
  if (msg) msg.innerHTML = ok ? '<span class="ok">Saved.</span>' : '';
}
// a tab's minimums text: "1g / 15%"
function minsText(tab) {
  const p = state.status?.profile || {};
  return [goldText(p[`${tab}_min_profit`]), pctText(p[`${tab}_min_roi`])].join(' / ');
}

// which forever-db build the app has (nodes, creatures, quests) and when it was downloaded
function fdbText(f) {
  if (!f || !f.fetched_at) return 'not downloaded yet (comes with the next refresh)';
  return `${f.build ? `build ${esc(f.build)}${f.hash ? ` <span class="muted small">${esc(f.hash)}</span>` : ''} · ` : ''}downloaded ${ago(f.fetched_at)}`;
}

/* ---------- alerts ---------- */
function renderAlerts(list) {
  const unseen = list.filter((a) => !a.seen);
  $('#bell-count').hidden = !unseen.length;
  $('#bell-count').textContent = unseen.length;
  $('#btn-alerts-read').hidden = !unseen.length;
  $('#alerts-list').innerHTML = list.length
    ? list.map((a) => `<div class="row-item ${a.seen ? '' : 'unseen'}"><div class="row-main"><span class="item" data-item="${esc(a.item_key)}">${esc(a.text)}</span><span class="row-sub">${ago(a.ts)}</span></div>${a.seen ? '' : badge('new', 'new')}</div>`).join('')
    : '<p class="muted small">Nothing has gone off yet.</p>';
  const mine = state.status?.profile?.alerts || [];
  $('#alerts-mine').innerHTML = mine.length
    ? mine.map((a) => `<div class="row-item"><div class="row-main"><span class="item" data-item="${esc(a.key)}" data-house="${esc(a.house || 'home')}">${esc(a.name || a.key)}</span><span class="row-sub">${alertText(a)} · ${esc(houseName(a.house || 'home'))}</span></div><div class="row-actions">${iconButton('remove', 'Remove alert', `data-alert-id="${esc(a.id)}"`)}</div></div>`).join('')
    : "<p class=\"muted small\">No alerts set. Click any item's name, then add one under Alerts for this item.</p>";
  const dr = state.dataRange;
  $('#alerts-paused').innerHTML = dr && dr.newest && !dr.live ? badge('warn', `Paused: no new snapshot since ${fmtWhen(dr.newest)}`) : '';
  // browser notifications for alerts not shown before
  const lastShown = Number(store('wowgold.alertShown') || 0);
  const fresh = unseen.filter((a) => a.id > lastShown);
  if (fresh.length) {
    store('wowgold.alertShown', String(Math.max(...fresh.map((a) => a.id))));
    if (lastShown && 'Notification' in window && Notification.permission === 'granted') {
      fresh.slice(0, 3).forEach((a) => new Notification('WoW Gold Finder', { body: a.text }));
    }
  }
}

/* ---------- tabs ---------- */
const loaders = {
  plan: loadPlan,
  deals: loadDeals,
  crafting: loadCrafting,
  gathering: loadGathering,
  farming: loadFarming,
  enemies: loadBestiary,
  market: loadMarket,
  patterns: loadTrends,
};

function showTab(tab) {
  const old = OLD_TABS[tab];
  if (old) { tab = old[0]; if (old[1]) setOpt('deal', old[1], false); }
  if (!TABS.includes(tab)) tab = 'plan';
  state.tab = tab;
  document.body.dataset.tab = tab; // e.g. the banner's "Open Settings" hides while Settings is open
  if (tab === 'setup') loadRemote();
  store('wowgold.tab', tab);
  try { history.replaceState(null, '', '#' + tab); } catch { /* file:// etc. */ }
  $$('#tabs button[data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  const minor = !PHONE_TABS.includes(tab);
  $('#tab-more').classList.toggle('on', minor);
  $('#tab-more-label').textContent = minor ? TAB_NAMES[tab] : 'More';
  $('#more-menu').hidden = true;
  $$('main > section').forEach((s) => { s.hidden = s.id !== `tab-${tab}`; });
  loadTab();
}

// where a tab shows its spinner, errors and "no data" text: its main table (#<tab>-table on most tabs)
const TAB_TABLE = { gathering: 'routes', enemies: 'bestiary', patterns: 'trends' };
const tabTable = (tab) => $(`#${tab === 'deals' ? DEALS[state.opts.deal].table : (TAB_TABLE[tab] || tab)}-table`);
// the cards below a tab's main table: hidden while the tab shows a state instead of data
const SUB_CARDS = {
  plan: ['#plan-summary', '#plan-foot', '#shopping-card', '#plan-left-out'],
  crafting: ['#craft-below', '#craft-train'],
  gathering: ['#gather-more', '#gather-train', '#skin-card', '#fish-card'],
  deals: ['#deals-extra', '#containers-card'],
  patterns: ['#hour-card'],
};
// counts and notes that describe the data on screen: emptied while it's loading, failed or filtered away
const SUB_TEXT = {
  plan: ['#plan-context', '#plan-meta'],
  crafting: ['#crafting-context', '#crafting-meta', '#crafting-notes'],
  gathering: ['#gathering-meta', '#routes-meta'],
  deals: ['#deals-context', '#deals-meta'],
  market: ['#market-meta', '#market-holidays'],
};
function hideSubCards(tab) {
  (SUB_CARDS[tab] || []).forEach((s) => { const el = $(s); if (el) el.hidden = true; });
  (SUB_TEXT[tab] || []).forEach((s) => { const el = $(s); if (el) el.innerHTML = ''; });
}

async function loadTab(force = false) {
  const tab = state.tab;
  const fn = loaders[tab];
  if (!fn) return;
  const blocked = tabBlocked(tab);
  if (blocked) {
    if (tab === 'deals') showDealKind();
    const el = tabTable(tab);
    if (el) el.innerHTML = blocked;
    hideSubCards(tab);
    return;
  }
  const seq = state.loadSeq = (state.loadSeq || 0) + 1;
  try {
    await fn(force);
  } catch (e) {
    if (e.login || e.stale || seq !== state.loadSeq) return; // a newer load of this or another view owns the page now
    const el = tabTable(tab);
    if (el) el.innerHTML = stateBlock('error', "Couldn't load this view", esc(e.message), { act: 'reload-tab', label: 'Try again' });
    hideSubCards(tab);
  }
}

async function cached(key, path, force) {
  if (!force && state.data[key]) return state.data[key];
  const el = tabTable(state.tab);
  if (el && !state.data[key]) {
    el.innerHTML = stateBlock('loading', 'Crunching numbers…');
    hideSubCards(state.tab);
  }
  const seq = state.loadSeq;
  const d = await api(path);
  state.data[key] = d;
  // the view or one of its options changed while this was downloading: let the newer load draw
  if (seq !== state.loadSeq) throw Object.assign(new Error('superseded'), { stale: true });
  return d;
}

/* Sell prices are "proven" when they come from what buyers actually paid (auctions that
   disappeared between snapshots). Unproven ones are only asking prices, which may never sell. */
const PRICE_SOURCE = {
  sales: ['sales', 'What buyers actually paid, from auctions that sold between snapshots'],
  history: ['price history', 'Median of past asking prices: no confirmed sales yet'],
  listings: ['asking prices', 'What people are asking right now: no confirmed sales yet, may never sell'],
};
function sellCell(price, r) {
  if (r.verified) return `${money(price)}<span class="proven-mark" title="Proven: what buyers actually paid, from auctions that sold between snapshots">${icon('done')}</span>`;
  return `${money(price)}${badge('unproven', 'unproven', "No confirmed sales at this price yet: it's only what people are asking. Nobody may buy at it.")}`;
}
function sourceCell(r) {
  const [label, tip] = PRICE_SOURCE[r.price_source] || [r.price_source, ''];
  let extra = '';
  if (r.price_source === 'sales' && r.sales_seen) extra = ` <span class="muted">(${r.sales_seen} sold)</span>`;
  else if (r.exposure_h && !r.sales_seen) extra = ` <span class="muted" title="Listed for this long while the app watched, with no sale at a market price">0 sales in ${Math.round(r.exposure_h)}h</span>`;
  return `<span class="${r.price_source === 'sales' ? 'up' : 'muted'}" title="${esc(tip)}">${esc(label)}</span>${extra}`;
}
// D1: every list's profit is the expected profit (what sells within 2 days, after the cut and the
// deposits you can expect to lose: the app works it out once, the game shows the same); "if it all
// sells" is on hover and in the details. each: the number per craft (a craft's batch shared out).
function profitCell(r, each) {
  const all = r.total_profit ?? r.profit; // the whole row's, if it all sells
  const n = each ? r.crafts || 1 : 1;
  const tip = all != null && r.expected != null && all > r.expected + 0.5 ? ` title="If it all sells: ${esc(moneyText(all / n))}${each ? ' each' : ''}"` : '';
  return `<b${tip}>${money(r.expected / n)}</b>`;
}
function ifAllSellsFact(r) {
  const all = r.total_profit ?? r.profit;
  return all != null && r.expected != null && all > r.expected + 0.5 ? ['If it all sells', money(all)] : null;
}
function depositCell(r) {
  if (!r.deposit) return '<span class="muted">—</span>';
  return `<span title="Expected deposit lost on postings that expire before selling (deposit to post: ${esc(moneyText(r.deposit_reserve || 0))}, refunded on sale)">${money(r.deposit)}</span>`;
}
function provenOnly(name, rows, searchText) {
  // count only the unproven rows the filter box would let through
  const unproven = rows.filter((r) => !r.verified && matchesFilter(name, r, searchText)).length;
  let note = '';
  if (unproven) {
    note = state.showUnproven
      ? `Showing <b>${unproven}</b> unproven: nobody may buy at their price.`
      : `<span title="No sales at their price yet"><b>${unproven}</b> unproven hidden</span> <button type="button" class="btn ghost small" data-unproven>Show</button>`;
  }
  return { rows: state.showUnproven ? rows : rows.filter((r) => r.verified), note, hidden: state.showUnproven ? 0 : unproven };
}

function noData() {
  const st = state.status;
  if (st.houses.home.last_ts) return null; // old or bundled data still shows, under the not-live banner
  const fb = feedBanner(st);
  if (fb) return stateBlock(fb.kind, fb.title, fb.body, fb.action);
  if (!st.has_credentials) {
    return stateBlock('setup', 'Add your Blizzard API key', `The app needs it to download auction snapshots (about 2 minutes to set up).${st.remote_session ? ' Add it in Settings on your PC.' : ''}`,
      st.remote_session ? null : { act: 'setup', label: 'Open Settings', icon: 'settings', primary: true });
  }
  if (st.job.running) return stateBlock('loading', 'Downloading the first auction snapshot', `${esc(st.job.message || '')} The first one takes a few minutes.`);
  return stateBlock('empty', 'No auction data yet', 'Nothing has been downloaded yet.', { act: 'refresh', label: 'Check for new auction data', icon: 'refresh' });
}

/* ---------- crafting ---------- */
async function loadCrafting(force) {
  const st = state.status;
  const soon = state.opts.craftView === 'soon';
  $('#crafting-title').textContent = soon ? 'Coming up in your next 50 points' : 'Profitable now';
  if (!st.profile.professions.length) {
    $('#crafting-meta').innerHTML = '';
    $('#crafting-context').innerHTML = '';
    $('#crafting-notes').innerHTML = '';
    hideSubCards('crafting');
    $('#crafting-table').innerHTML = stateBlock('setup', 'Add your professions', 'Crafting needs to know what you can make.', { act: 'tab', arg: 'character', label: 'Open My Character', primary: true });
    return;
  }
  const d = await cached(soon ? 'crafting:soon' : 'crafting', soon ? 'crafting?view=soon' : 'crafting', force);
  const names = Object.fromEntries(st.professions.map((x) => [x.id, x.name]));
  const notes = [];
  if (d.meta.professions_pending?.length) notes.push(stateBlock('loading', 'Still downloading recipes', `for ${d.meta.professions_pending.map((id) => esc(names[id] || id)).join(', ')}. They appear here when the download is done.`, null, { inline: true }));
  if (!d.meta.has_thresholds) notes.push(stateBlock('partial', "Recipe skill data isn't loaded", "Recipes aren't filtered by your skill yet. It downloads with the game data.", null, { inline: true }));
  $('#crafting-notes').innerHTML = notes.join('');
  const craftText = (r) => `${r.name} ${r.recipe} ${r.profession}`; // what the filter box searches
  const shown = provenOnly('crafting', d.rows, craftText);
  $('#crafting-meta').innerHTML = shown.note;
  if (soon) {
    $('#crafting-context').innerHTML = `${num(d.rows.length)} ${d.rows.length === 1 ? 'craft turns' : 'crafts turn'} profitable within ${d.meta.lookahead || 50} points`;
    $('#craft-below').hidden = true;
    table('crafting', shown.rows, [
      { k: 'name', label: 'Craft', fmt: (r) => `${itemCell(r)}${r.out_qty > 1 ? ` <span class="muted">×${r.out_qty}</span>` : ''}<span class="sub">${esc(r.profession || '')} · ${esc(r.recipe)}</span>`, sortVal: (r) => r.name },
      { k: 'away', label: 'At skill', num: true, title: 'The skill this recipe needs (~ = estimated from game data), and how many points away that is', fmt: (r) => `${r.skill_exact === false ? '~' : ''}${r.required_skill}<span class="sub">+${r.away} from ${r.have}</span>` },
      { k: 'cost', label: 'Cost per craft', minor: true, num: true, fmt: (r) => money(r.cost) },
      { k: 'sell_price', label: 'Sells for', minor: true, num: true, fmt: (r) => r.sell_to === 'Vendor' ? `${money(r.value / r.out_qty)}${badge('kind', 'vendor')}` : sellCell(r.sell_price, r) },
      { k: 'profit', label: 'Profit per craft', num: true, sortVal: (r) => r.expected / (r.crafts || 1), fmt: (r) => profitCell(r, true) },
      { k: 'expected', label: 'Total profit', num: true, minor: true, title: 'Expected: what sells within 2 days, after the cut and deposits (hover: if it all sells)', fmt: (r) => profitCell(r) },
      { k: 'days_to_sell', label: 'Time to sell', num: true, minor: true, fmt: (r) => (r.sell_to === 'Vendor' ? '<span class="muted">instant</span>' : days(r)) },
    ], {
      rowId: (r) => r.recipe_id, defaultSort: { k: 'away', asc: true }, searchText: craftText, expand: craftExpand,
      empty: shown.hidden ? stateBlock('empty', 'Nothing proven comes up soon', `${shown.hidden} more use prices nobody has paid yet.`, { act: 'unproven', label: 'Include unproven', primary: true })
        : 'Nothing profitable unlocks in your next 50 points with today\'s prices.',
    });
  } else {
    const skipped = Object.entries(d.meta.skipped || {}).map(([k, v]) => `<li>${num(v)} ${esc(k)}</li>`).join('');
    $('#crafting-context').innerHTML = `${num(d.meta.craftable)} ${d.meta.craftable === 1 ? 'recipe' : 'recipes'} · ${num(d.rows.length)} profitable now ${infoButton('Recipes checked', `<p>${num(d.meta.craftable)} recipes are available to you; ${num(d.rows.length)} make a profit.</p>${skipped ? `<p>Left out:</p><ul>${skipped}</ul>` : ''}`)}`;
    const below = d.meta.skipped?.['below your minimums'];
    const b = d.meta.best_below_minimum;
    $('#craft-below').hidden = !(below && b && shown.rows.length); // with no rows the empty state says it
    if (below && b) {
      $('#craft-below').innerHTML = `<div class="section-head"><svg class="i lg" aria-hidden="true"><use href="#i-filter"/></svg><h3>${num(below)} under your ${minsText('crafting')} minimums</h3></div>
        <p>Best: <b>${esc(b.recipe)}</b>, ${money(b.total_profit)} in total.</p>
        <button type="button" class="btn" data-act="minimums-none" data-arg="crafting">Show them</button>`;
    }
    table('crafting', shown.rows, [
      { k: 'name', label: 'Craft', fmt: (r) => `${itemCell(r)}${r.out_qty > 1 ? ` <span class="muted">×${r.out_qty}</span>` : ''}<span class="sub">${esc(r.profession || '')} · ${esc(r.recipe)}${r.category ? ' · ' + esc(r.category) : ''}</span>`, sortVal: (r) => r.name },
      { k: 'required_skill', label: 'Skill', num: true, minor: true, title: '~ = estimated from game data. A tick = your imported character knows it.', fmt: (r) => r.known ? `<span class="up" title="Known recipe">${icon('done')}</span>` : r.required_skill != null ? `${r.skill_exact === false ? '~' : ''}${r.required_skill}` : '<span class="muted">?</span>' },
      { k: 'cost', label: 'Cost per craft', minor: true, num: true, fmt: (r) => money(r.cost) },
      { k: 'sell_price', label: 'Sells for', minor: true, num: true, title: 'Per item. Profit is after the auction house cut.', fmt: (r) => r.sell_to === 'Vendor' ? `${money(r.value / r.out_qty)}${badge('kind', 'vendor')}` : sellCell(r.sell_price, r) },
      { k: 'profit', label: 'Profit per craft', num: true, title: 'Expected, after the auction house cut (hover: if it all sells)', sortVal: (r) => r.expected / (r.crafts || 1), fmt: (r) => profitCell(r, true) },
      { k: 'crafts', label: 'Crafts', minor: true, num: true, fmt: (r) => `<span title="Limited by ${esc(r.limited_by)}">${r.crafts}</span>${r.cooldown_h ? badge('warn', `every ${r.cooldown_h >= 24 ? Math.round(r.cooldown_h / 24 * 10) / 10 + 'd' : r.cooldown_h + 'h'}`, r.cooldown_group ? 'Shares its cooldown with other ' + r.cooldown_group + ' recipes' : 'Cooldown') : ''}` },
      { k: 'expected', label: 'Total profit', num: true, title: 'Expected: what sells within 2 days, after the cut and deposits (hover: if it all sells)', fmt: (r) => profitCell(r) },
      { k: 'days_to_sell', label: 'Time to sell', minor: true, num: true, fmt: (r) => (r.sell_to === 'Vendor' ? '<span class="muted">instant</span>' : days(r)) },
    ], {
      rowId: (r) => r.recipe_id, defaultSort: { k: 'expected', asc: false }, searchText: craftText,
      empty: craftEmpty(d, shown), pinFirst: (r) => r.verified, expand: craftExpand,
    });
  }
  const train = trainList(d, false);
  $('#craft-train').hidden = !train;
  $('#craft-trainers').innerHTML = train;
}

/* ---------- plan ---------- */
const KIND = { flip: ['flip', 'buy'], cross: ['cross-AH', 'sync'], craft: ['craft', 'craft'], vendor: ['vendor', 'vendor'], disenchant: ['disenchant', 'disenchant'], gather: ['gather', 'gather'] };
/* "45 min", "1h 12m": rounded to the minute first (never "1h 60m"); the addon's ns.Minutes and the
   app's timefmt.minutes_text say the same */
function minutesText(m) {
  if (m == null) return '—';
  const t = Math.floor(Math.max(0, m) + 0.5);
  if (t < 60) return `${t} min`;
  return `${Math.floor(t / 60)}h ${t % 60}m`;
}
function hoursText(h) {
  if (h == null) return '<span class="muted">?</span>';
  if (h <= 0) return 'instant';
  if (h < 1) return '<1h';
  if (h < 48) return `~${Math.round(h)}h`;
  return `~${Math.round(h / 24)} days`;
}
function houseName(h) {
  if (h === 'blackwater') return 'Blackwater';
  const horde = (state.status?.profile?.faction || 'horde') === 'horde';
  return (h === 'other' ? !horde : horde) ? 'Horde AH' : 'Alliance AH';
}
function stepText(st, t) {
  const it = (id) => itemCell({ key: String(id), name: id === t.item_id ? t.name : (state.names?.[id] || `item ${id}`), quality: id === t.item_id ? t.quality : 'COMMON' });
  switch (st.do) {
    case 'buy': return `Buy <b>${num(st.qty)}</b> × ${it(st.item_id)} at or under ${money(st.max_price)} <span class="muted">(${houseName(st.house)})</span>`;
    case 'post': return `Post <b>${num(st.qty)}</b> at ${money(st.price)} <span class="muted">(${houseName(st.house)})</span>`;
    case 'craft': return `Craft <b>${num(st.qty)}</b> × ${esc(st.recipe)}`;
    case 'have': return `Use <b>${num(st.qty)}</b> × ${it(st.item_id)} from your bags`;
    case 'vendor_buy': return `Buy <b>${num(st.qty)}</b> × ${it(st.item_id)} from a vendor (${money(st.price)} each)`;
    case 'learn': return st.item_id ? `Learn ${esc(st.recipe)}: buy ${it(st.item_id)} for ${money(st.max_price)} or less <span class="muted">(${houseName(st.house)})</span>` : `Learn ${esc(st.recipe)} from your profession trainer`;
    case 'vendor': return `Sell <b>${num(st.qty)}</b> to any vendor`;
    case 'disenchant': return `Disenchant all <b>${num(st.qty)}</b> and sell the materials`;
    case 'gather': return `Go to <b>${esc(st.zone)}</b> and follow the loop for ${st.minutes} minutes`;
    default: return esc(st.do);
  }
}
function membersText(members) {
  const profNames = Object.fromEntries(state.status.professions.map((x) => [x.id, x.name]));
  return members.map((m) => `<b>${esc(m.name)}</b>${m.level ? ` <span class="muted">${m.level}</span>` : ''} (${Object.entries(m.skills).map(([k, v]) => `${esc(k)} ${v}`).join(', ') || 'no professions'})`).join(' · ');
}
// the Plan's paper-trading record: each hour's picks as if you had followed them, checked a day
// later against what buyers actually paid (per hourly plan, on average)
function paperText(pp) {
  if (!pp) return '';
  if (!pp.trades) return pp.waiting ? `<p><b>Track record:</b> ${num(pp.waiting)} planned trades are waiting for a day of real sales to check them against.</p>` : '';
  const plans = Math.max(pp.plans || 1, 1);
  const made = (pp.result || 0) / plans;
  const vs = pp.vs_expected != null ? ` (${Math.round(pp.vs_expected * 100)}% of the ${money(pp.expected / plans)} it expected)` : '';
  return `<p><b>Track record, last ${pp.days} days:</b> a plan spending ${money(pp.cost / plans)} made <b class="${made >= 0 ? 'up' : 'down'}">${made >= 0 ? '+' : ''}${money(made)}</b> a day later${vs}; ${num(pp.in_profit)} of ${num(pp.trades)} trades made money and ${Math.round((pp.sold_share || 0) * 100)}% of the goods sold within the day. Each hour the app writes this plan down as if you had followed it and a day later checks it against what buyers actually paid.</p>`;
}
// your play sessions in game (the addon's session tracker): the last week's gold and XP an hour,
// against the Plan's own estimate
function sessionText(s, planRate) {
  if (!s || !s.n) return '';
  const xp = s.xp_h ? ` and ${num(s.xp_h)} XP an hour` : '';
  const vs = planRate ? ` (the Plan: about ${money(planRate)} an hour)` : '';
  return `<p><b>Your sessions, last ${s.days} days:</b> ${num(s.n)}, ${minutesText(s.minutes)} of play, <b class="${s.gold_h >= 0 ? 'up' : 'down'}">${money(s.gold_h)}</b> an hour${xp}${vs}.</p>`;
}
async function loadPlan(force) {
  const mode = state.opts.planMode, party = state.opts.party;
  const d = await cached(`plan:${mode}:${party}:${state.showUnproven ? 1 : 0}`, `plan?mode=${mode}&party=${party}&unproven=${state.showUnproven ? 1 : 0}`, force);
  const t = d.totals, dr = state.dataRange;
  const live = !dr || dr.live;
  const solo = party !== '1';
  $('#plan-context').innerHTML = solo ? '' : `Party: ${membersText(d.members)}${d.members.length < 2 ? ' ' + badge('warn', 'no party members', 'Add them in My Character → Party') : ''}`;
  const expInfo = infoButton('Expected profit', `<p>What is likely to sell within 2 days, after the auction house cut and the deposits you can expect to lose. "If it all sells" is the profit when every item sells.</p>${questRecord(d.quest_stats, d.quest_cal)}${paperText(d.paper)}${sessionText(d.sessions, t.expected && t.play_minutes ? t.expected / t.play_minutes * 60 : 0)}`);
  $('#plan-summary').hidden = !d.tasks.length;
  $('#plan-summary').innerHTML = d.tasks.length ? `
    <div class="stat"><span>${icon('buy')}Spend</span><b>${money(t.cost)}</b><small>${t.deposits ? `<span title="Deposits come back when it sells">+ ${money(t.deposits)} deposits</span> · ` : ''}of ${money(d.budget)}</small></div>
    <div class="stat"><span>${icon('gold')}Expected profit${live ? '' : ` <span class="muted">(prices from ${fmtDay(dr.to || dr.newest)})</span>`} ${expInfo}</span><b class="up">+${money(t.expected)}</b><small>${[t.all_sells > t.expected ? `+${money(t.all_sells)} if it all sells` : '', t.profit_24h ? `${money(t.profit_24h)} within a day` : ''].filter(Boolean).join(' · ')}</small></div>
    <div class="stat"><span>${icon('time')}Play time</span><b>${minutesText(t.play_minutes)}</b><small>${t.expected && t.play_minutes ? `${money(t.expected / t.play_minutes * 60)} per hour` : ''}</small></div>
    <div class="stat"><span>${icon('time')}All sold within</span><b>${hoursText(t.slowest_hours)}</b><small>${t.idle_gold > 0 ? `${money(t.idle_gold)} left over` : 'all your gold at work'}</small></div>` : '';
  $('#plan-foot').hidden = !d.tasks.length;
  $('#plan-foot').innerHTML = `<span title="Tasks whose prices come from what buyers actually paid">${num(d.available.verified)} of ${num(d.available.tasks)} possible tasks proven</span>`;
  $('#plan-meta').textContent = d.tasks.length ? `${d.tasks.length} ${d.tasks.length === 1 ? 'task' : 'tasks'}, in the order to do them` : '';
  const empty = state.showUnproven
    ? stateBlock('empty', `Nothing fits your gold and ${minsText('plan')} minimums.`, '', { act: 'minimums-none', arg: 'plan', label: 'Minimums: none', primary: true })
    : stateBlock('empty', 'No proven tasks fit right now', `${num(d.available.tasks - d.available.verified)} more use prices nobody has paid yet.`, { act: 'unproven', label: 'Include unproven', primary: true });
  table('plan', d.tasks, [
    { k: 'n', label: 'Order', minor: true, num: true, title: 'The order to do them in (click a heading to sort by it)', fmt: (r) => d.tasks.indexOf(r) + 1, sortVal: (r) => d.tasks.indexOf(r) },
    { k: 'title', label: 'Task', sortVal: (r) => r.title, fmt: (r) => `<span class="kind-icon" title="${esc(KIND[r.kind]?.[0] || r.kind)}">${icon(KIND[r.kind]?.[1] || 'gold')}</span>${taskTitle(r)}${r.partial ? badge('warn', 'partial', 'Scaled down to fit your gold') : ''}${r.verified ? '' : badge('unproven', 'unproven')}<span class="sub">${esc(r.detail.replace(/(\d+)c/g, (m0, c) => moneyText(Number(c))))}</span>` },
    ...(solo ? [] : [{ k: 'who', label: 'Who', fmt: (r) => (r.who || []).map((w) => `${esc(w.member)}${w.profession ? ` <span class="muted small">${esc(w.profession)}</span>` : ''}`).join('<br>') }]),
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => (r.cost ? money(r.cost) : '<span class="muted">free</span>') },
    { k: 'expected', label: 'Profit', num: true, info: '<p>Expected profit: what is likely to sell within 2 days, after the cut and deposits. Below it: the profit if it all sells. A % is the chance the cheap listings are still there; ×number means your past quests of this kind adjusted it.</p>', fmt: (r) => `<b>${money(r.expected)}</b>${r.fill < 0.95 ? ` <span class="muted small" title="Chance the cheap listings are still there">${Math.round(r.fill * 100)}%</span>` : ''}${r.calibration ? ` <span class="muted small" title="Adjusted by how your past quests of this kind went">×${r.calibration}</span>` : ''}${r.kind !== 'gather' && r.profit > r.expected + 0.5 ? `<span class="sub">+${money(r.profit)} if it all sells</span>` : ''}` },
    { k: 'gold_per_hour', label: 'Per hour played', num: true, minor: true, fmt: (r) => money(r.gold_per_hour) },
    { k: 'play_minutes', label: 'Play time', num: true, minor: true, fmt: (r) => minutesText(r.play_minutes) },
    { k: 'hours_to_sell_est', label: 'Sold within', minor: true, num: true, sortVal: (r) => r.hours_to_sell, fmt: (r) => `${hoursText(r.hours_to_sell)}${r.sell_through != null && r.sell_through < 0.95 ? `<span class="sub" title="Share expected to sell within 2 days, given the listings ahead of yours and how bursty sales are">${Math.round(r.sell_through * 100)}% sells in 2 days</span>` : ''}` },
  ], {
    // in plan order, each with its expected profit (no Sort: the order is the plan)
    rowId: (r) => r.id, defaultSort: { k: 'n', asc: true }, sorts: false, main: 'expected', empty,
    expand: (r) => `<ol class="steps">${r.steps.map((st) => `<li>${stepText(st, r)}</li>`).join('')}</ol>${r.waypoints ? routeSvg(r.waypoints) : ''}`,
  });
  $('#shopping-card').hidden = !d.shopping.length;
  if (d.shopping.length) {
    table('shopping', d.shopping, [
      { k: 'name', label: 'Item', fmt: (r) => itemCell({ key: r.key, name: d.tasks.find((x) => x.key === r.key)?.name || `Item #${r.item_id}`, quality: d.tasks.find((x) => x.key === r.key)?.quality }, r.house) },
      { k: 'house', label: 'Where', fmt: (r) => `${houseSwatch(r.house)}${esc(houseName(r.house))}` },
      { k: 'qty', label: 'Buy', num: true, fmt: (r) => num(r.qty) },
      { k: 'max_price', label: 'Pay at most', num: true, fmt: (r) => money(r.max_price) },
    ], { rowId: (r) => r.house + r.key, main: 'max_price' });
  }
  $('#plan-left-out').hidden = !d.skipped.length;
  $('#plan-left-meta').textContent = d.skipped.length ? `${d.skipped.length} ${d.skipped.length === 1 ? 'task' : 'tasks'} the plan considered and skipped` : '';
  if (d.skipped.length) {
    table('leftout', d.skipped, [
      { k: 'title', label: 'Task' },
      { k: 'why', label: 'Why it was left out', keep: true },
    ], { rowId: (r) => r.id });
  }
}

/* ---------- gathering ---------- */
const COLOR_TIP = { orange: 'always gives a skill point', yellow: 'usually gives a skill point', green: 'sometimes gives a skill point', grey: 'no more skill points' };
function colorDot(c) {
  return c ? `<span class="dot ${c}" title="${esc(COLOR_TIP[c] || '')}"></span>` : '';
}
function routeSvg(wp) {
  if (!wp || !wp.length) return '';
  const pts = wp.map(([x, y]) => `${x},${y}`).join(' ');
  return `<svg class="route" viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-label="Route">
    <rect x="0" y="0" width="1000" height="1000" rx="18"/>
    <polygon points="${pts}"/>
    ${wp.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="16"/><text x="${x}" y="${y + 7}">${i + 1}</text>`).join('')}
  </svg><div class="muted small">Map coordinates of each stop (open the world map: /way-style x, y): ${wp.map(([x, y], i) => `${i + 1}: ${(x / 10).toFixed(0)}, ${(y / 10).toFixed(0)}`).join(' · ')}</div>`;
}
// "×0.56" beside a gathering loop's gold an hour when your quests of its professions adjusted it
// (the same tag as the Plan's), the estimate before that on hover
function gatherCal(r, what) {
  const c = r.calibration;
  return c ? ` <span class="muted small" title="Your ${num(c.quests)} ${esc(what)} quests made ${Math.round(c.factor * 100)}% of the estimate (${moneyText(r.estimate_h)} an hour)">×${c.factor}</span>` : '';
}
async function loadGathering(force) {
  const party = state.opts.party;
  const d = await cached(`gathering:${party}`, `gathering?party=${party}`, force);
  const gatherers = d.members.some((m) => ['Mining', 'Herbalism', 'Skinning', 'Fishing'].some((p) => p in m.skills));
  let meta = `${party === '1' ? 'Party' : 'You'}: ${membersText(d.members)}`;
  if (d.location) meta += ` · <span title="Where you are, from the addon ${ago(d.location.ts)}">${icon('pin')} ${esc(d.location.zone || '')}</span>`;
  $('#gathering-meta').innerHTML = meta;
  const notes = [];
  if (!gatherers) notes.push(stateBlock('setup', 'No gathering professions', 'Add Mining, Herbalism, Skinning or Fishing in My Character to see gathering.', { act: 'tab', arg: 'character', label: 'Open My Character' }, { inline: true }));
  if (!d.has_data) notes.push(stateBlock('partial', "Node and zone data hasn't downloaded yet", `${d.foreverdb_error ? esc(d.foreverdb_error.error) + '. ' : ''}It comes with the next refresh.`, null, { inline: true }));
  $('#routes-meta').innerHTML = notes.length ? '' : `${num(d.routes.length)} ${d.routes.length === 1 ? 'route' : 'routes'}`;
  const a = d.assumptions;
  $('#gathering-notes').innerHTML = `<p>Estimates, best used to compare zones: ${Math.round(a.node_competition * 100)}% of nodes taken by other players, travelling at ${a.speed_yards_per_sec} yards a second, ${a.gather_seconds}s per node, ${a.kill_rate} kills an hour, ${a.casts_per_hour} casts an hour. Competition and Kills an hour are on this tab.</p><p>Node locations and zones: forever-db community data (GPL-3.0); yields: Classic loot tables and community reports.</p>`;
  $('#routes-legend').innerHTML = `<p>${colorDot('orange')}always, ${colorDot('yellow')}usually, ${colorDot('green')}sometimes, ${colorDot('grey')}never gives a skill point.</p>`;
  table('routes', d.routes, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${r.here ? badge('active', `${icon('pin')}you are here`) : ''}${zoneFlag(r.zone_flag)}<span class="sub">${esc(r.professions.join(' & '))}${r.zone_levels ? ` · levels ${r.zone_levels[0]}–${r.zone_levels[1]}` : ''}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, title: 'Estimated: nodes found per hour × what they sell for (after the cut, capped by demand); ×number: how your quests of these professions went', fmt: (r) => `<b>${money(r.gold_h)}</b>${gatherCal(r, r.professions.join(' & '))}` },
    { k: 'nodes_h', label: 'Nodes / hour', minor: true, num: true, fmt: (r) => num(r.nodes_h) },
    { k: 'value_node', label: 'Per node', minor: true, num: true, fmt: (r) => money(r.value_node) },
    { k: 'mix', label: 'Nodes', minor: true, info: `<p>The colour is the chance a node gives a skill point at your skill: ${colorDot('orange')}always, ${colorDot('yellow')}usually, ${colorDot('green')}sometimes, ${colorDot('grey')}never. The number is how many spots of it the loop passes.</p>`, fmt: (r) => r.mix.slice(0, 4).map((x) => `${colorDot(x.color)}${esc(x.node)} <span class="muted small">${num(x.spawns, 1)}</span>`).join('<br>'), sortVal: (r) => r.mix.length },
    { k: 'skill', label: 'Skill-ups / hour', num: true, minor: true, fmt: (r) => Object.entries(r.skillups_h).map(([k, v]) => `${num(v)} <span class="muted small">${esc(k)}</span>`).join('<br>') || '—', sortVal: (r) => Object.values(r.skillups_h).reduce((x, y) => x + y, 0) },
    { k: 'loop_minutes', label: 'Loop', num: true, minor: true, fmt: (r) => `${r.loop_minutes} min <span class="muted small">${num(r.loop_yards)} yd</span>` },
    { k: 'proven_share', label: 'Proven prices', num: true, minor: true, fmt: (r) => pct(r.proven_share, false) },
    ...tripCols(d.routes),
  ], {
    rowId: (r) => r.map_id + r.professions.join(), defaultSort: { k: 'gold_h', asc: false },
    empty: notes.length ? `<div>${notes.join('')}</div>` : 'No routes for your professions and skill.',
    expand: (r) => `<div class="route-detail"><div>${routeSvg(r.waypoints)}</div><div>
      <table class="reagents"><thead><tr><th>You get</th><th class="num">Per hour</th><th class="num">Each</th><th class="num">Gold / hour</th></tr></thead><tbody>
      ${r.items.map((i) => `<tr><td>${itemCell({ key: String(i.item_id), name: i.name, quality: 'COMMON' })}${i.proven ? '' : badge('unproven', 'unproven')}${i.demand_capped ? badge('warn', 'more than sells', 'More than the market buys in a few days: the extra is valued at vendor price') : ''}</td><td class="num">${num(i.units_h, 1)}</td><td class="num">${money(i.unit_value)}</td><td class="num">${money(i.value_h)}</td></tr>`).join('')}
      </tbody></table>
      ${r.calibration ? `<p class="small muted">That's the estimate, ${money(r.estimate_h)} an hour. Your ${num(r.calibration.quests)} ${esc(r.professions.join(' & '))} quests made ${Math.round(r.calibration.factor * 100)}% of theirs: ${money(r.gold_h)} an hour.</p>` : ''}
      <p class="small">${r.mix.map((x) => `${colorDot(x.color)}${esc(x.node)} (skill ${x.skill}, ${money(x.value_node)} per node, ${num(x.spawns, 1)} spots on the loop)`).join(' · ')}</p>
      ${r.mailbox ? `<p class="small">Nearest ${mailText(r.mailbox)} <span class="muted">(to mail home what you've gathered)</span></p>` : ''}</div></div>`,
  });
  $('#gather-more').hidden = false;
  $('#leveling').innerHTML = Object.entries(d.leveling).map(([prof, rows]) => `<h4>${esc(prof)}</h4>${rows.length ? `<ol class="small">${rows.slice(0, 5).map((x) => `<li><b>${esc(x.zone)}</b>: ~${num(x.skillups_h)} skill-ups an hour, ${money(x.gold_h)}/h</li>`).join('')}</ol>` : '<p class="muted small">Nothing gives skill-ups at your level here.</p>'}`).join('') || '<p class="muted small">No gathering professions.</p>';
  $('#unlocks').innerHTML = d.unlocks.length ? `<ul class="small">${d.unlocks.map((u) => `<li title="${u.points_away} points away${u.best_zone ? `; most in ${esc(u.best_zone)}` : ''}"><b>${esc(u.profession)} ${u.skill}</b>: ${esc(u.node)}, ${money(u.value_node)} a node</li>`).join('')}</ul>` : '<p class="muted small">Nothing new to unlock.</p>';
  const train = trainList(d, true);
  $('#gather-train').hidden = !train;
  $('#trainers').innerHTML = train;
  $('#skin-card').hidden = !d.skinning.length;
  table('skinning', d.skinning, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${zoneFlag(r.zone_flag)}` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'value_skin', label: 'Per skin', num: true, fmt: (r) => money(r.value_skin) },
    { k: 'mobs', label: 'Skin these', minor: true, fmt: (r) => r.mobs.slice(0, 4).map((m) => `${colorDot(m.color)}${esc(m.name)} <span class="muted small">level ${m.level}</span>`).join('<br>'), sortVal: (r) => r.mobs.length },
    ...tripCols(d.skinning),
  ], { rowId: (r) => r.map_id, defaultSort: { k: 'gold_h', asc: false } });
  $('#fish-card').hidden = !d.fishing.length;
  table('fishing', d.fishing, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${zoneFlag(r.zone_flag)} <span class="muted small">skill ${r.skill}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'value_catch', label: 'Per catch', num: true, fmt: (r) => money(r.value_catch) },
    { k: 'catch_rate', label: 'Landed', num: true, title: "Below the zone's skill some fish get away", fmt: (r) => pct(r.catch_rate, false) },
  ], { rowId: (r) => r.zone, defaultSort: { k: 'gold_h', asc: false } });
  const pools = d.pools || [];
  $('#pools-head').hidden = !pools.length;
  if (pools.length) $('#fish-card').hidden = false;
  else $('#pools-table').innerHTML = ''; // no pool loops: no empty table under Fishing
  $('#pools-note').textContent = `Estimates: about ${a.pool_catches} catches a pool, ${Math.round((a.pool_active_share || 0) * 100)}% of the pool spots up at a time. Pool spots: forever-db.`;
  if (pools.length) table('pools', pools, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${r.here ? badge('active', `${icon('pin')}you are here`) : ''}<span class="sub">skill ${r.skill} · ${esc(r.pools.join(', '))}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, title: 'Estimate: pools found per hour × catches per pool × what they sell for (after the cut, capped by demand); ×number: how your pool loops went', fmt: (r) => `<b>~${money(r.gold_h)}</b>${gatherCal(r, 'pool loop')}` },
    { k: 'pools_h', label: 'Pools / hour', num: true, minor: true, fmt: (r) => `${num(r.pools_h)}<span class="sub">${num(r.catches_h)} catches</span>` },
    { k: 'value_catch', label: 'Per catch', num: true, minor: true, fmt: (r) => money(r.value_catch) },
    { k: 'catch_rate', label: 'Landed', num: true, minor: true, title: "Below the zone's skill some fish get away", fmt: (r) => pct(r.catch_rate, false) },
    { k: 'loop_minutes', label: 'Loop', num: true, minor: true, fmt: (r) => `${r.loop_minutes} min <span class="muted small">${num(r.loop_yards)} yd</span>` },
    ...tripCols(pools),
  ], {
    rowId: (r) => 'pool' + r.map_id, defaultSort: { k: 'gold_h', asc: false },
    expand: (r) => `<div class="route-detail"><div>${routeSvg(r.waypoints)}</div><div>
      <table class="reagents"><thead><tr><th>You get</th><th class="num">Per hour</th><th class="num">Each</th><th class="num">Gold / hour</th></tr></thead><tbody>
      ${r.items.map((i) => `<tr><td>${itemCell({ key: String(i.item_id), name: i.name, quality: 'COMMON' })}${i.proven ? '' : badge('unproven', 'unproven')}${i.demand_capped ? badge('warn', 'more than sells', 'More than the market buys in a few days: the extra is valued at vendor price') : ''}</td><td class="num">${num(i.units_h, 1)}</td><td class="num">${money(i.unit_value)}</td><td class="num">${money(i.value_h)}</td></tr>`).join('')}
      </tbody></table></div></div>`,
  });
}

/* ---------- party ---------- */
function renderParty(p) {
  const names = Object.fromEntries(state.status.professions.map((x) => [x.id, x.name]));
  const seen = state.status.addon?.last_import?.party || [];
  const known = new Set(p.party.map((m) => `${m.name} ${m.surname}`.toLowerCase()));
  const missing = seen.filter((n) => !known.has(n.toLowerCase()));
  $('#party-msg').innerHTML = missing.length ? `In your party in game: ${missing.map((n) => `<b>${esc(n)}</b>`).join(', ')}. If they weren't added automatically, enter their name and surname above.` : '';
  $('#party-rows').innerHTML = p.party.length ? p.party.map((m) => `<div class="row-item"><div class="row-main"><span class="row-title"><b>${esc(m.name)} ${esc(m.surname)}</b>${m.level ? ` <span class="muted">level ${m.level}</span>` : ''}</span><span class="row-sub">${m.professions.map((x) => `${esc(names[x.id] || '#' + x.id)} ${x.skill}`).join(', ') || 'no professions'}${m.imported_at ? ` · read ${ago(m.imported_at)}` : ''}</span></div><div class="row-actions">${iconButton('remove', 'Remove from party', `data-party-del="${esc(m.name)}|${esc(m.surname)}"`)}</div></div>`).join('') : '<p class="muted small">Nobody yet.</p>';
  $$('#party-rows [data-party-del]').forEach((b) => {
    b.onclick = async () => {
      const [name, surname] = b.dataset.partyDel.split('|');
      const r = await api('party', { action: 'remove', name, surname });
      state.status.profile = r.profile; state.data = {};
      renderParty(r.profile);
      $('#party-msg').innerHTML = '<span class="ok">Removed (saved).</span>';
    };
  });
}
async function addPartyMember() {
  const name = $('#party-name').value.trim(), surname = $('#party-surname').value.trim();
  const msg = $('#party-msg');
  if (!name || !surname) { msg.innerHTML = '<span class="error">Enter both the name and the surname.</span>'; return; }
  msg.innerHTML = '<span class="spinner"></span> Looking them up…';
  try {
    const r = await api('party', { action: 'add', name, surname });
    state.status.profile = r.profile; state.data = {};
    $('#party-name').value = ''; $('#party-surname').value = '';
    msg.innerHTML = '<span class="ok">Added (saved).</span>';
    renderParty(r.profile);
  } catch (e) {
    msg.innerHTML = `<span class="error">${esc(e.message)}</span>`;
  }
}

/* ---------- flips ---------- */
async function loadFlips(force) {
  const house = state.house.deals;
  const d = await cached(`flips:${house}`, `flips?house=${house}`, force);
  const shown = provenOnly('flips', d.rows);
  $('#deals-meta').innerHTML = `${num(shown.rows.length)} ${shown.rows.length === 1 ? 'flip' : 'flips'}${shown.note ? ' · ' + shown.note : ''}`;
  table('flips', shown.rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, house) + goneTag(r, house) + (r.market_share > 0.3 ? badge('warn', 'big share', `Buys ${Math.round(r.market_share * 100)}% of everything listed: a market reset, riskier if others relist cheaper`) : '') },
    { k: 'units', label: 'Buy', minor: true, num: true, fmt: (r) => `${num(r.units)}<span class="sub">${r.listings} listing${r.listings > 1 ? 's' : ''}</span>` },
    { k: 'buy_up_to', label: 'Buy up to', num: true, title: 'Buy every listing at or below this price', fmt: (r) => money(r.buy_up_to) },
    { k: 'sell_price', label: 'Relist at', num: true, fmt: (r) => sellCell(r.sell_price, r) },
    { k: 'expected', label: 'Profit', num: true, title: 'Expected: what sells within 2 days, after the cut and deposits (hover: if it all sells)', fmt: (r) => profitCell(r) },
    { k: 'days_to_sell', label: 'Time to sell', minor: true, num: true, fmt: days },
  ], {
    defaultSort: { k: 'expected', asc: false }, pinFirst: (r) => r.verified, sinkLast: (r) => likelyGone(r, house), expand: (r) => dealExpand(r),
    empty: shown.hidden ? stateBlock('empty', 'No proven flips right now', `${shown.hidden} more use prices nobody has paid yet.`, { act: 'unproven', label: 'Include unproven', primary: true })
      : stateBlock('empty', `No flips on ${houseName(house)} over your ${minsText('deals')} minimums.`, '', { act: 'minimums-none', arg: 'deals', label: 'Minimums: none', primary: true }),
  });
}

/* ---------- vendor ---------- */
async function loadVendor(force) {
  const house = state.house.deals;
  const d = await cached(`vendor:${house}`, `vendor?house=${house}`, force);
  $('#deals-meta').textContent = `${num(d.rows.length)} ${d.rows.length === 1 ? 'listing' : 'listings'} under vendor price`;
  table('vendor', d.rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, house) + goneTag(r, house) },
    { k: 'units', label: 'Buy', minor: true, num: true, fmt: (r) => num(r.units) },
    { k: 'min_price', label: 'Cheapest', num: true, fmt: (r) => money(r.min_price) },
    { k: 'vendor_price', label: 'Vendor pays', num: true, fmt: (r) => money(r.vendor_price) },
    { k: 'cost', label: 'Cost', num: true, minor: true, fmt: (r) => money(r.cost) },
    { k: 'expected', label: 'Profit', num: true, title: 'Expected: discounted by the chance the cheap listings are gone (hover: if they are all there)', fmt: (r) => profitCell(r) },
  ], { defaultSort: { k: 'expected', asc: false }, sinkLast: (r) => likelyGone(r, house), expand: (r) => dealExpand(r),
    empty: stateBlock('empty', `Nothing under vendor price on ${houseName(house)} over your ${minsText('deals')} minimums.`, '', { act: 'minimums-none', arg: 'deals', label: 'Minimums: none', primary: true }) });
}

// goods an NPC vendor sells that buyers here pay more for (forever-db's vendor lists, proven sales only)
async function loadVendorBuy(force) {
  const house = state.house.deals;
  const d = await cached(`vendorbuy:${house}`, `vendor?dir=buy&house=${house}`, force);
  $('#deals-meta').textContent = `${num(d.rows.length)} vendor ${d.rows.length === 1 ? 'good' : 'goods'} buyers pay more for`;
  const where = (r) => (r.vendors || []).map((v) => `${esc(v.name)}${v.sub ? ` &lt;${esc(v.sub)}&gt;` : ''}, ${esc(v.zone || '?')}`
  ).slice(0, 2).join('<br>') + (r.vendor_count > 2 ? `<span class="sub">+${r.vendor_count - 2} more vendors</span>` : '');
  table('vendorbuy', d.rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, house) },
    { k: 'vendors', label: 'Sold by', minor: true, fmt: where, sortVal: (r) => r.vendor_count },
    { k: 'vendor_price', label: 'Vendor price', num: true, fmt: (r) => money(r.vendor_price) },
    { k: 'sell_price', label: 'Sells for', num: true, title: 'What it sells for within a day (as the item\'s tooltip and Where to sell say)', fmt: (r) => money(r.sell_price) },
    { k: 'units', label: 'Buy', minor: true, num: true, fmt: (r) => `${num(r.units)}${r.sold_per_day != null ? `<span class="sub">${num(Math.round(r.sold_per_day * 10) / 10)} sold a day</span>` : ''}` },
    { k: 'cost', label: 'Cost', num: true, minor: true, fmt: (r) => money(r.cost) },
    { k: 'expected', label: 'Profit', num: true, title: 'Expected: what sells within 2 days, after the cut and deposits (hover: if it all sells)', fmt: (r) => profitCell(r) },
  ], { defaultSort: { k: 'expected', asc: false }, expand: (r) => dealExpand(r), empty: 'No vendor goods sell for more here right now (proven sales only).' });
}

/* ---------- farming: gold or XP an hour ---------- */
const perHour = (v) => v != null ? `${num(Math.round(v))}<span class="muted small">/h</span>` : '—';
function xpStateText(xs) {
  if (!xs) return '';
  const bits = [`Level ${xs.level}`];
  if (xs.xp_max) bits.push(`${num(xs.xp)} / ${num(xs.xp_max)} XP`);
  if (xs.rested) bits.push(`<span class="xp">${num(xs.rested)} rested XP</span>`);
  if (xs.ts) bits.push(`<span class="muted">${ago(xs.ts)}</span>`);
  else if (addonHeard()) bits.push('<span class="muted" title="The addon hasn\'t sent your XP (needs addon 1.10 or newer)">no XP from the addon</span>');
  else bits.push('<span class="muted" title="XP and rested come from the addon (log in with it once)">no XP from the addon</span>');
  return bits.join(' · ');
}
function creatureButton(id, name) {
  return `<button type="button" class="btn small" data-creature="${id}" data-creature-name="${esc(name)}">${icon('farm')}Drops, spawns and more</button>`;
}
function trackButton(id, name, label = 'Track in game') {
  return `<button type="button" class="btn small" data-track="${id}" data-track-name="${esc(name)}" title="The addon shows the way to the nearest spawn">${icon('track')}${esc(label)}</button>`;
}
async function trackCreature(id, name, btn) {
  try {
    const r = await api('track', { kind: 'creature', id: Number(id), name });
    state.status.profile = r.profile;
    if (btn) { btn.innerHTML = `${icon('done')}${r.synced ? 'Sent to the game' : 'Saved for the addon'}`; btn.disabled = true; }
  } catch (e) { if (btn) btn.textContent = e.message; }
}
// how a creature meets you: neutral ones won't attack first; the other faction's are PvP-flagged NPCs
function reactionText(r) {
  if (r === 'neutral') return ' · <span title="Won\'t attack you first">neutral</span>';
  if (r === 'Alliance' || r === 'Horde') return ` · <span title="Fights for the ${r}">${r}</span>`;
  return '';
}

// contested zones (both factions quest there) and the other faction's land, shown, never re-ranked
function zoneFlag(f) {
  if (!f) return '';
  if (f === 'contested') return badge('kind', 'contested', 'Contested zone: both factions quest here. On a PvP ruleset players of the other faction can attack you.');
  return badge('warn', esc(f), "The other faction's zone: its guards attack you");
}
const mapPos = (x, y) => `${(x / 10).toFixed(0)}, ${(y / 10).toFixed(0)}`;
// the nearest mailbox to a loop (yours or a neutral town's), as the crow flies
function mailText(m) {
  return m ? `<span title="The nearest mailbox to the loop, in your faction's or a neutral town; straight-line distance">mailbox ${esc(m.zone || '')} (${mapPos(m.x, m.y)}), ~${num(m.yards)} yd</span>` : '';
}
// a quest's turn-in, objective and reward items (row expand)
function questDetail(r) {
  const parts = [];
  if (r.objective) parts.push(`<p class="small"><b>To do:</b> ${esc(r.objective)}</p>`);
  const e = r.ender;
  if (r.kill_xp > 0 && r.xp_h) parts.push(`<p class="small">Its kills give about ${num(r.kill_xp)} XP more (in its XP an hour).</p>`);
  if (e && e.npc) parts.push(`<p class="small"><b>Turn in:</b> ${esc(e.name)} · ${esc(e.zone || '')} (${mapPos(e.x, e.y)})${zoneFlag(e.flag)}</p>`);
  else if (e && e.object) parts.push('<p class="small"><b>Turn in:</b> at an object</p>');
  if ((r.rewards || []).length) {
    parts.push(`<p class="small"><b>Reward items</b> <span class="muted">(estimated value: vendor price, or what buyers pay on the auction house for ones you can sell there)</span>: ${r.rewards.map((it) => `${esc(it.name)} ${money(it.value)}${it.choice ? ` <span class="muted small">${it.best ? 'choice, the best' : 'choice'}</span>` : ''}${it.proven === false ? badge('unproven', 'unproven') : ''}`).join(' · ')}</p>`);
  }
  return parts.join(''); // the row's facts above it say the rest
}

// a creature's basis as its one tag: "verified" (WoW: Forever's data verifies 80% of its value a kill)
// or "assumption", the plain words on hover: the addon's ns.BasisTag
function basisTag(r) {
  return badge(r.verified ? 'kind' : 'unproven', esc(r.basis || 'assumption'), r.basis_tip || '');
}
// money a kill's basis after it: " (assumption)" with why on hover, nothing when verified (ns.MoneyNote)
function moneyNote(r) {
  return r.money_basis ? ` <span title="${esc(r.money_tip || '')}">(${esc(r.money_basis)})</span>` : '';
}
// rested XP doubles kill XP until the pool is spent: "21,882 an hour for the next 25 min" (ns.RestedText)
function restedText(r) {
  return r.rested_xp_h ? `${num(r.rested_xp_h)} an hour for the next ${minutesText(r.rested_min)}` : '';
}
function dropsText(r, n = 3) {
  // the encyclopedia sends a drop's chance as `chance`, Farming as `rate`
  return (r.drops || []).slice(0, n).map((x) => {
    const ch = x.chance ?? x.rate;
    const pct = typeof ch === 'number' ? ` <span class="muted small">${(ch * 100).toFixed(ch < 0.01 ? 1 : 0)}%</span>` : '';
    return `<span class="q-${esc(x.quality || 'COMMON')}">${esc(x.name)}</span>${pct}`;
  }).join('<br>');
}
// "Getting there" from where you are (the addon's last location), only when the app knows it
function tripCols(rows) {
  if (!(rows || []).some((r) => r.trip)) return [];
  return [{
    k: 'trip', label: 'Getting there', num: true, minor: true, sortVal: (r) => (r.trip ? r.trip.min : 1e9),
    title: 'From where you are (the addon\'s last location): walking, your flight paths, boats and zeppelins. An estimate.',
    fmt: (r) => (r.trip ? `~${r.trip.min < 1 ? '&lt;1' : Math.round(r.trip.min)} min${r.trip.via ? `<span class="sub" title="${esc((r.trip.steps || []).join(' · '))}">${esc(r.trip.via)}</span>` : ''}` : '<span class="muted">no way known</span>'),
  }];
}
// a quest's objective areas and who takes it back: "Kill 10 Defias Thug (Westfall 41, 40) · back to Pip"
function questStopsText(r) {
  const at = (s) => `${s.zone || '?'} ${(s.x / 10).toFixed(0)}, ${(s.y / 10).toFixed(0)}`;
  const parts = (r.stops || []).map((s) => s.do === 'explore' ? `Find the place (${at(s)})`
    : `${s.do[0].toUpperCase()}${s.do.slice(1)} ${s.guess && s.n > 1 ? 'about ' : ''}${s.n > 1 ? `${s.n} ` : ''}${s.what}${s.from && s.from !== s.what ? ` from ${s.from}` : ''} (${at(s)})`);
  if (r.ender && (!r.giver || r.ender.name !== r.giver.name)) parts.push(`hand in to ${r.ender.name} (${at(r.ender)})`);
  return parts.join(' · ');
}
// Gold and XP with no rows: no creature data at all, or just nothing around this level
function farmEmpty(d) {
  if (d.has_data === false) return 'No creature data from forever-db.';
  return `No creatures worth farming near level ${esc(d.level)}.`;
}
async function loadFarming(force) {
  const mode = state.opts.farmMode;
  const lvl = $('#farm-level').value;
  const qsort = state.opts.questSort === 'gold' ? 'gold' : 'xp';
  $('#quest-sort').hidden = mode !== 'quests';
  const params = new URLSearchParams();
  if (lvl) params.set('level', lvl);
  if (mode === 'quests' && qsort === 'gold') params.set('sort', 'gold');
  let paged = '';
  if (mode === 'gold' || mode === 'xp') {
    // the server pages the gold and XP lists in the order picked; a new list, level or order starts
    // at page 1 (the page is kept across tab switches)
    const s = state.sort.farming;
    if (s) { params.set('sort', s.k); params.set('asc', s.asc ? '1' : '0'); }
    const sig = `${mode}:${params}`;
    if (state.pageSig.farming !== sig) { state.pageSig.farming = sig; state.page.farming = 0; }
    params.set('offset', state.page.farming || 0);
    paged = `:${params}`;
  }
  const q = params.toString() ? `?${params}` : '';
  const d = await cached(`farming:${mode}:${lvl}${mode === 'quests' ? ':' + qsort : ''}${paged}`, (mode === 'xp' ? 'xp' : mode === 'quests' ? 'quests' : 'farming') + q, force);
  if (!$('#farm-level').value && d.level) $('#farm-level').placeholder = d.level;
  const xs = d.xp_state;
  const you = xs?.level || state.status?.profile?.character?.level;
  const ahead = lvl && you && Number(lvl) !== you ? badge('later', `planning for level ${esc(lvl)}; you're ${you}`) : '';
  // the zones for this level: one short line, the list in its ⓘ
  const zl = d.zones_for_level || [];
  const zones = zl.length ? ` · ${infoButton(`Zones for level ${d.level}`, `<ul>${zl.map((z) => `<li>${esc(z.zone)} <span class="muted">${z.lo}–${z.hi}</span>${zoneFlag(z.flag)}</li>`).join('')}</ul>`)}` : '';
  if (mode === 'quests') {
    // "Most gold" / "Most XP" picks the order: a column sort picked earlier gives way to it
    if (state.questSortShown && state.questSortShown !== qsort) delete state.sort.farming;
    state.questSortShown = qsort;
    $('#farming-meta').innerHTML = `${xpStateText(xs) || `Level ${d.level}`}${d.to_level ? ` · ${num(d.to_level)} XP to level ${d.level + 1}` : ''} ${ahead}`;
    $('#farming-meta-info').innerHTML = infoButton('XP quests', '<p>Quests you can take, from forever-db: your faction\'s (your class\'s and race\'s once the character import or the addon has told the app), none whose earlier quests you can\'t have done yet. The ones you\'ve done are hidden once the addon has read them, with those whose earlier quests you haven\'t done.</p><p>XP at your level: full until you\'re 6 levels above a quest, then less. Gold: money plus reward items (an estimate; with a choice, the best one). Time: what players took where measured (3 runs or more, and never less than its fights alone), else an estimate (~) from what the quest asks for, your kill speed and the way from the giver to the objectives and back. XP an hour counts the XP of the kills it needs.</p><p>Click a quest for what it asks, where you hand it in and its rewards. "Show giver in game" sends the quest giver to the addon, which shows the way after its next sync.</p>') + zones;
    table('farming', d.rows, [
      { k: 'name', label: 'Quest', fmt: (r) => `<b>${esc(r.name)}</b>${r.later ? badge('later', `${icon('time')}at level ${r.min_level}`) : ''}<span class="sub">${r.giver ? `${esc(r.giver.name)} · ${esc(r.giver.zone)} (${mapPos(r.giver.x, r.giver.y)})${zoneFlag(r.giver.flag)}` : 'started from an object or item'}</span>${r.ender && r.ender.npc && (!r.giver || r.ender.npc !== r.giver.npc) ? `<span class="sub">turn in: ${esc(r.ender.name)} · ${esc(r.ender.zone || '')}</span>` : ''}${questStopsText(r) ? `<span class="sub">${esc(questStopsText(r))}</span>` : ''}` },
      { k: 'level', label: 'Level', minor: true, num: true, fmt: (r) => `${r.level}<span class="sub">from ${r.min_level}</span>` },
      { k: 'xp', label: 'XP now', num: true, fmt: (r) => `<b class="xp">${num(r.xp)}</b>${r.repeat ? '<span class="sub" title="Pays money and no XP: a turn-in you can repeat">repeatable</span>' : r.xp < r.xp_full ? `<span class="sub" title="Less XP: you're over 5 levels above it">of ${num(r.xp_full)}</span>` : ''}` },
      { k: 'gold', label: 'Gold', num: true, hideEmpty: true, title: 'Money plus reward items, estimated: vendor price, or what buyers pay on the auction house for items you can sell there; with a choice of items, the best one', fmt: (r) => r.gold ? `${money(r.gold)}${r.items_value ? `<span class="sub">${r.money ? `${money(r.money)} + ` : ''}items ${money(r.items_value)} (estimate)</span>` : ''}` : '—' },
      { k: 'minutes', label: 'Time', minor: true, num: true, hideEmpty: true, sortVal: (r) => r.minutes ?? 1e9, fmt: (r) => r.minutes ? (r.est ? `~${minutesText(r.minutes)}<span class="sub" title="${esc(questStopsText(r))}">estimate${r.travel_min >= 1 ? `, ${minutesText(r.travel_min)} of it getting around` : ''}</span>` : `${minutesText(r.minutes)}<span class="sub">${num(r.runs)} runs measured</span>`) : '<span class="muted">no estimate</span>' },
      { k: 'xp_h', label: 'XP / hour', minor: true, num: true, hideEmpty: true, title: 'Its XP and the XP of the kills it needs, over the time it takes', fmt: (r) => r.xp_h ? `${r.est ? '~' : ''}${num(r.xp_h)}` : '—' },
      { k: 'gold_h', label: 'Gold / hour', minor: true, num: true, hideEmpty: true, title: 'Gold (money and reward items, estimated) over the time the quest takes', fmt: (r) => r.gold_h ? money(r.gold_h) : '—' },
      ...tripCols(d.rows),
    ], { defaultSort: { k: qsort === 'gold' ? 'gold' : 'xp', asc: false }, rowId: (r) => r.id, expand: (r) => questDetail(r) + (r.giver && r.giver.npc ? `<p class="drill-actions">${trackButton(r.giver.npc, r.giver.name, 'Show giver in game')}</p>` : ''), empty: d.has_data ? 'No quests you can take around this level.' : 'No quest data from forever-db.' });
    return;
  }
  $('#farming-meta-info').innerHTML = infoButton(mode === 'xp' ? 'XP and kill speed' : 'Kill speed', xpInfo(xs, d.combat)) + zones;
  if (mode === 'xp') {
    $('#farming-meta').innerHTML = `${xpStateText(xs) || `Level ${d.level}`}${d.to_level ? ` · ${num(d.to_level)} XP to level ${d.level + 1}` : ''} ${ahead}`;
    table('farming', d.rows, [
      { k: 'name', label: 'Creature', fmt: (r) => `<b>${esc(r.name)}</b>${r.sub ? ` <span class="muted small">&lt;${esc(r.sub)}&gt;</span>` : ''}<span class="sub">${esc(r.zone || '')}${zoneFlag(r.zone_flag)} · ${num(r.spawns)} spawns</span>` },
      { k: 'max_level', label: 'Level', minor: true, num: true, fmt: (r) => r.min_level === r.max_level ? r.max_level : `${r.min_level}–${r.max_level}` },
      { k: 'xp', label: 'XP per kill', minor: true, num: true, fmt: (r) => `<span class="xp">${num(r.xp)}</span>` },
      { k: 'kills_h', label: 'Kills / hour', minor: true, num: true, fmt: (r) => `${num(r.kills_h)}<span class="sub">${r.kill_s}s each${r.measured ? ' (measured)' : ''}</span>` },
      { k: 'xp_h', label: `${icon('xp')} XP / hour`, num: true, fmt: (r) => `<b class="xp">${num(r.xp_h)}</b>${restedText(r) ? `<span class="sub" title="Rested XP doubles kill XP until it's spent">rested: ${restedText(r)}</span>` : ''}` },
      ...(d.to_level ? [{ k: 'to_level', label: 'To level', minor: true, num: true, sortVal: (r) => r.level_h ?? null, title: 'Counting your rested XP', fmt: (r) => (r.level_h ? `${hoursText(r.level_h)}<span class="sub">${num(r.level_kills)} kills</span>` : '—') }] : []),
      { k: 'gold_h', label: 'Gold / hour too', num: true, minor: true, fmt: (r) => `${money(r.gold_h)}<span class="sub" title="${esc(r.basis_tip || '')}">${esc(r.basis || '')}</span>` },
      ...tripCols(d.rows),
    ], {
      defaultSort: { k: 'xp_h', asc: false }, rowId: (r) => r.npc_id, empty: farmEmpty(d), expand: (r) => `<p class="drill-actions">${creatureButton(r.npc_id, r.name)}${trackButton(r.npc_id, r.name)}</p>`,
      page: {
        total: d.total ?? d.rows.length, offset: d.offset || 0, limit: d.limit || d.rows.length || 1, sorts: true,
        note: d.top && d.total >= d.top ? `The app keeps the ${num(d.top)} creatures giving the most XP around your level; Enemies lists every one.` : '',
        go: (o) => { state.page.farming = o; loadTab(); },
      },
    });
    return;
  }
  $('#farming-meta').innerHTML = `Level ${d.level} · ${d.combat && d.combat.measured ? `<span title="Measured by the addon from your recent fights (${num(d.combat.kills)} kills timed)">kill speed measured</span>` : `<span title="A level model until the addon has measured 10 of your fights (${num(d.combat?.kills || 0)} of 10)">kill speed estimated</span>`} ${ahead}`;
  table('farming', d.rows, [
    { k: 'name', label: 'Creature', fmt: (r) => `<b>${esc(r.name)}</b>${basisTag(r)}<span class="sub">${esc(r.zone || '')}${zoneFlag(r.zone_flag)} · ${num(r.spawns)} spawns${r.mailbox ? ` · ${mailText(r.mailbox)}` : ''}</span>` },
    { k: 'max_level', label: 'Level', minor: true, num: true, fmt: (r) => r.min_level === r.max_level ? r.max_level : `${r.min_level}–${r.max_level}` },
    { k: 'value_kill', label: 'Per kill', minor: true, num: true, fmt: (r) => `${money(r.value_kill)}<span class="sub">${money(r.money)} coin${moneyNote(r)}${r.skin_value ? ` · ${money(r.skin_value)} skinning` : ''}</span>` },
    { k: 'kills_h', label: 'Kills / hour', minor: true, num: true, fmt: (r) => `${num(r.kills_h)}<span class="sub">${esc(r.limited_by)}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'drops', label: 'Best drops', minor: true, fmt: (r) => dropsText(r) },
    ...tripCols(d.rows),
  ], {
    defaultSort: { k: 'gold_h', asc: false }, rowId: (r) => r.npc_id, empty: farmEmpty(d), expand: (r) => `<p class="drill-actions">${creatureButton(r.npc_id, r.name)}${trackButton(r.npc_id, r.name)}</p>`,
    page: {
      total: d.total ?? d.rows.length, offset: d.offset || 0, limit: d.limit || d.rows.length || 1, sorts: true,
      note: d.top && d.total >= d.top ? `The app keeps its best ${num(d.top)} creatures around your level; Enemies lists every one.` : '',
      go: (o) => { state.page.farming = o; loadTab(); },
    },
  });
}

/* ---------- encyclopedia ---------- */
function bestiaryQuery() {
  const [sort, then] = ($('#bsort').value || 'ease:gold_h').split(':');
  const qs = new URLSearchParams({ q: $('#bq').value.trim(), sort, then });
  for (const [id, k] of [['#blo', 'lo'], ['#bhi', 'hi'], ['#brank', 'rank'], ['#btype', 'type'], ['#bzone', 'zone'], ['#blevel', 'level']]) {
    if ($(id).value !== '') qs.set(k, $(id).value);
  }
  if ($('#bdrops').getAttribute('aria-pressed') === 'true') qs.set('drops', '1');
  return qs.toString();
}
// the number an Enemies row shows, by its order
const BESTIARY_NUMBER = { gold_h: 'gold_h', xp_h: 'xp_h', value_kill: 'value_kill', level: 'max_level' };
// a creature's one tag: how easy it is, an elite or rare mark folded in
function easeTag(r) {
  const label = r.rank ? `${r.ease_label} · ${r.rank_name}` : r.ease_label;
  return badge(`ease ease-${esc((r.ease_label || '').replace(' ', '-').toLowerCase())}`, esc(label), `${r.kill_s}s a kill`);
}
async function loadBestiary(force) {
  const qs = bestiaryQuery();
  // a new search, filter or order starts at the first page (kept across tab switches)
  if (state.pageSig.bestiary !== qs) { state.pageSig.bestiary = qs; state.page.bestiary = 0; }
  const off = state.page.bestiary || 0;
  const d = await cached(`bestiary:${qs}:${off}`, `bestiary?${qs}&offset=${off}`, force);
  if ($('#btype').options.length <= 1 && d.types) $('#btype').insertAdjacentHTML('beforeend', d.types.map((t) => `<option>${esc(t)}</option>`).join(''));
  if ($('#bzone').options.length <= 1 && d.zones) $('#bzone').insertAdjacentHTML('beforeend', d.zones.map(([id, n]) => `<option value="${id}">${esc(n)}</option>`).join(''));
  if (!$('#blevel').value) $('#blevel').placeholder = d.level;
  $('#bestiary-meta').innerHTML = `${num(d.total)} ${d.total === 1 ? 'creature' : 'creatures'} at level ${esc($('#blevel').value || d.level)}`;
  const [order, then = 'gold_h'] = ($('#bsort').value || 'ease:gold_h').split(':');
  table('bestiary', d.rows, [
    { k: 'name', label: 'Creature', fmt: (r) => `<b>${esc(r.name)}</b>${r.sub ? ` <span class="muted small">&lt;${esc(r.sub)}&gt;</span>` : ''}${easeTag(r)}<span class="sub">${esc(r.dungeon ? 'Inside ' + r.dungeon : (r.zone || 'unknown zone'))}${r.type ? ' · ' + esc(r.type) : ''}${reactionText(r.reaction)}</span>` },
    { k: 'max_level', label: 'Level', minor: true, num: true, fmt: (r) => r.min_level === r.max_level ? (r.max_level ?? '?') : `${r.min_level}–${r.max_level}` },
    { k: 'ease', label: 'Ease', minor: true, num: true, fmt: (r) => `<span class="ease ease-${esc(r.ease_label.replace(' ', '-').toLowerCase())}">${esc(r.ease_label)}</span><span class="sub">${r.kill_s}s a kill</span>` },
    { k: 'value_kill', label: 'Per kill', num: true, minor: true, fmt: (r) => `${money(r.value_kill)}<span class="sub" title="${esc(r.basis_tip || '')}">${esc(r.basis || '')}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => then === 'gold_h' ? `<b>${money(r.gold_h)}</b>` : money(r.gold_h) },
    { k: 'xp', label: 'XP per kill', num: true, minor: true, fmt: (r) => r.xp ? `<span class="xp">${num(r.xp)}</span>` : '<span class="muted">grey</span>' },
    { k: 'xp_h', label: 'XP / hour', num: true, fmt: (r) => r.xp_h ? `<span class="xp">${then === 'xp_h' ? '<b>' : ''}${num(r.xp_h)}${then === 'xp_h' ? '</b>' : ''}</span>${restedText(r) ? `<span class="sub" title="Rested XP doubles kill XP until it's spent">rested: ${restedText(r)}</span>` : ''}` : '—' },
    { k: 'drops', label: 'Drops', minor: true, fmt: (r) => dropsText(r) },
  ], {
    serverFiltered: true, sorts: false, main: BESTIARY_NUMBER[order] || then,
    page: { total: d.total, offset: d.offset || 0, limit: d.limit || d.rows.length || 1, go: (o) => { state.page.bestiary = o; loadTab(); } },
    rowId: (r) => r.npc_id, rowClick: (r) => r && openCreature(r.npc_id, r.name),
    empty: d.has_data === false ? 'No creature data from forever-db.' : stateBlock('filtered', 'No creature matches these filters.', '', { act: 'clear-bestiary', label: 'Clear filters' }),
  });
}
/* ---------- arbitrage ---------- */
async function loadArbitrage(force) {
  const d = await cached('arbitrage', 'arbitrage', force);
  const shown = provenOnly('arbitrage', d.rows);
  $('#deals-meta').innerHTML = `${num(shown.rows.length)} price ${shown.rows.length === 1 ? 'gap' : 'gaps'}${shown.note ? ' · ' + shown.note : ''}`;
  const from = (r) => (r.direction === 'blackwater_to_home' ? 'blackwater' : 'home');
  table('arbitrage', shown.rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, from(r)) + goneTag(r, from(r)) },
    { k: 'direction', label: 'Route', fmt: (r) => { const a = from(r), b = a === 'home' ? 'blackwater' : 'home'; return `${houseSwatch(a)}${esc(houseName(a))} → ${houseSwatch(b)}${esc(houseName(b))}`; } },
    { k: 'units', label: 'Buy', minor: true, num: true, fmt: (r) => num(r.units) },
    { k: 'buy_up_to', label: 'Buy up to', minor: true, num: true, fmt: (r) => money(r.buy_up_to) },
    { k: 'sell_price', label: 'Sell at', minor: true, num: true, title: 'What buyers actually paid there, but no higher than just under the competition you would have to beat', fmt: (r) => sellCell(r.sell_price, r) },
    { k: 'expected', label: 'Profit', num: true, title: "Expected: what sells within 2 days, after the selling house's cut and deposits (hover: if it all sells)", fmt: (r) => profitCell(r) },
    { k: 'days_to_sell', label: 'Time to sell', minor: true, num: true, title: 'Including the units already listed below your price', fmt: days },
  ], {
    rowId: (r) => r.key + r.direction, defaultSort: { k: 'expected', asc: false }, pinFirst: (r) => r.verified, sinkLast: (r) => likelyGone(r, from(r)), expand: (r) => dealExpand(r),
    empty: shown.hidden ? stateBlock('empty', 'No proven price gaps right now', `${shown.hidden} more use prices nobody has paid yet.`, { act: 'unproven', label: 'Include unproven', primary: true })
      : 'No price gaps big enough to cover the auction house cut and deposits right now.',
  });
}

/* ---------- Forever markets ---------- */
async function loadForever(kind, force) {
  const d = await cached('forever', 'forever', force);
  const src = (o) => badge('kind', esc(o.source));
  if (kind === 'crates') {
    $('#deals-meta').textContent = `${num(d.crates.length)} ${d.crates.length === 1 ? 'crate' : 'crates'}`;
    $('#deals-extra').innerHTML = d.favor_buys.length ? `<div class="chips favor"><span class="seg-label">Favor buys</span>${d.favor_buys.slice(0, 6).map((b) => `<span class="chip">${esc(b.what)} <b>${esc(String(b.favor))}</b></span>`).join('')}${infoButton('What Merchant\'s Favor buys', `<ul>${d.favor_buys.map((b) => `<li>${esc(b.what)}: ${esc(String(b.favor))} Favor</li>`).join('')}</ul>`)}</div>` : '';
    table('crates', d.crates, [
      { k: 'name', label: 'Crate', fmt: (r) => `${itemCell({ ...r, name: r.name.replace('Waylaid Crate: ', '') })}<span class="sub">${esc(r.tier)} · ${r.kind === 'crafted' ? 'crafted goods (double Favor)' : 'gathered goods'}</span>` },
      { k: 'favor', label: 'Favor', minor: true, num: true, fmt: (r) => num(r.favor) },
      { k: 'crate_price', label: 'Crate', minor: true, num: true, fmt: (r) => (r.crate_price ? `${money(r.crate_price)}<span class="sub">${num(r.crate_listed)} listed</span>` : '<span class="muted">not listed</span>') },
      { k: 'best', label: 'Cheapest bundle', fmt: (r) => `${r.best.qty} × ${itemCell({ key: String(r.best.item_id), name: r.best.name, quality: r.best.quality })}<span class="sub">from ${esc(r.best.source)}</span>`, sortVal: (r) => r.best.cost },
      { k: 'bundle_cost', label: 'Bundle cost', num: true, minor: true, fmt: (r) => money(r.best.cost), sortVal: (r) => r.best.cost },
      { k: 'silver', label: 'Silver back', num: true, minor: true, fmt: (r) => (r.silver ? money(r.silver) : '<span class="muted">—</span>') },
      { k: 'per_favor', label: 'Per Favor', num: true, title: 'Crate + bundle − silver back, per Favor', fmt: (r) => `<b>${money(r.per_favor)}</b>` },
      { k: 'per_favor_own', label: 'Per Favor (your own crate)', num: true, minor: true, title: 'If you already have the crate (they drop while gathering and questing)', fmt: (r) => money(r.per_favor_own) },
    ], {
      rowId: (r) => r.key, defaultSort: { k: 'per_favor', asc: true },
      empty: 'No crates or bundle materials are listed on your auction house right now.',
      expand: (r) => `<table class="reagents"><thead><tr><th>Bundle option</th><th class="num">Qty</th><th class="num">Each</th><th>From</th><th class="num">Total</th></tr></thead><tbody>
        ${r.bundles.map((o) => `<tr><td>${itemCell({ key: String(o.item_id), name: o.name, quality: o.quality })}</td><td class="num">${o.qty}</td><td class="num">${money(o.unit_cost)}</td><td>${src(o)}</td><td class="num">${money(o.cost)}</td></tr>`).join('')}
        </tbody></table>`,
    });
    loadContainers(force);
    return;
  }
  if (kind === 'disenchant') {
    const shown = provenOnly('disenchant', d.disenchant);
    $('#deals-meta').innerHTML = `${num(shown.rows.length)} ${shown.rows.length === 1 ? 'item' : 'items'}${d.has_enchanting ? '' : ' ' + badge('warn', `${icon('warning')}needs Enchanting`, 'Disenchanting needs the Enchanting profession (any skill level in Forever, according to player guides).')}${shown.note ? ' · ' + shown.note : ''}`;
    table('disenchant', shown.rows, [
      { k: 'name', label: 'Item', fmt: (r) => `${itemCell(r)}${goneTag(r)}<span class="sub">item level ${r.item_level} · ${esc(r.item_class || '')}</span>` },
      { k: 'units', label: 'Buy', minor: true, num: true, fmt: (r) => num(r.units) },
      { k: 'buy_up_to', label: 'Buy up to', num: true, fmt: (r) => money(r.buy_up_to) },
      { k: 'de_value', label: 'Disenchants into (average)', minor: true, num: true, fmt: (r) => sellCell(r.de_value, r) },
      { k: 'expected', label: 'Profit', num: true, title: 'Expected: discounted by the chance the cheap listings are gone (hover: if they are all there)', fmt: (r) => profitCell(r) },
    ], {
      rowId: (r) => r.key, defaultSort: { k: 'expected', asc: false }, pinFirst: (r) => r.verified, sinkLast: (r) => likelyGone(r),
      empty: 'No gear is listed below its disenchant value right now.',
      expand: (r) => dealExpand(r, `<table class="reagents"><thead><tr><th>Material</th><th class="num">Chance</th><th class="num">Average quantity</th><th class="num">Price</th></tr></thead><tbody>
        ${r.outcomes.map((o) => `<tr><td>${itemCell({ key: String(o.item_id), name: o.name, quality: 'COMMON' })}</td><td class="num">${Math.round(o.chance * 1000) / 10}%</td><td class="num">${o.qty}</td><td class="num">${money(o.price)}</td></tr>`).join('')}
        </tbody></table>`),
    });
    return;
  }
  $('#deals-meta').textContent = `${num(d.writs.length)} ${d.writs.length === 1 ? 'writ' : 'writs'} listed`;
  table('writs', d.writs, [
    { k: 'name', label: 'Writ', fmt: (r) => itemCell(r) },
    { k: 'target', label: 'Asks for', fmt: (r) => (r.sealed_tier ? `<span class="muted">a random ${esc(r.sealed_tier)} order</span>` : r.target ? itemCell({ key: String(r.target.item_id), name: r.target.name, quality: 'COMMON' }) : '<span class="muted">unknown item</span>'), sortVal: (r) => r.target?.name || '' },
    { k: 'writ_price', label: 'Writ price', minor: true, num: true, fmt: (r) => `${money(r.writ_price)}<span class="sub">${num(r.listed)} listed</span>` },
    { k: 'item_cost', label: 'Item cost', minor: true, num: true, fmt: (r) => (r.item_cost ? `${money(r.item_cost)} ${src({ source: r.item_source })}` : '<span class="muted">—</span>') },
    { k: 'total', label: 'Total cost', num: true, fmt: (r) => `<b>${money(r.total)}</b>` },
  ], { rowId: (r) => r.key, defaultSort: { k: 'total', asc: true }, empty: "No Craftsman's Writs are listed right now." });
}

// clams, trunks and lockboxes: what's inside (estimate) against what they sell for
async function loadContainers(force) {
  // its own fetch (cached() would put a spinner over the crates table above)
  let d = state.data.containers;
  if (!d || force) {
    try { d = state.data.containers = await api('containers'); } catch (e) { $('#containers-table').innerHTML = stateBlock('error', "Couldn't load containers", esc(e.message), null, { inline: true }); return; }
  }
  if (state.tab !== 'deals' || state.opts.deal !== 'crates') return;
  const rows = d.rows.filter((r) => r.inside > 0 || r.sell > 0);
  $('#containers-card').hidden = !rows.length;
  $('#containers-meta').textContent = `${num(rows.length)} ${rows.length === 1 ? 'container' : 'containers'}`;
  table('containers', rows, [
    { k: 'name', label: 'Container', fmt: (r) => `${itemCell({ key: String(r.item_id), name: r.name, quality: r.quality || 'COMMON' })}${r.locked ? badge('kind', 'locked', "Needs a key, Lockpicking (rogues) or a blacksmith's skeleton key") : ''}` },
    { k: 'verdict', label: 'Do', fmt: (r) => r.verdict === 'open' ? '<b>open it</b>' : '<b>sell it</b>' },
    { k: 'inside', label: 'Inside (estimate)', num: true, fmt: (r) => `${money(r.inside)}${r.unknown ? `<span class="sub" title="Items whose odds aren't known count as nothing">${r.unknown} item${r.unknown === 1 ? '' : 's'} with unknown odds</span>` : ''}` },
    { k: 'sell', label: 'Sells for', num: true, fmt: (r) => `${money(r.sell)}${r.sell_proven ? '' : '<span class="sub">vendor or unproven</span>'}` },
    { k: 'contents', label: 'Best finds', minor: true, fmt: (r) => (r.contents || []).slice(0, 3).map((c) => `${esc(c.name)} <span class="muted small">${(c.chance * 100).toFixed(c.chance < 0.01 ? 1 : 0)}%</span>`).join('<br>'), sortVal: (r) => (r.contents || []).length },
    { k: 'src', label: 'Odds from', minor: true, fmt: (r) => r.src === 'rec' ? `Forever records <span class="muted small">${num(r.opens)} opened</span>` : '1.12 loot tables' },
  ], { rowId: (r) => r.item_id, defaultSort: { k: 'inside', asc: false }, empty: 'No container prices yet.' });
}

/* ---------- trends ---------- */
function hourProfile(el, profile, caption) {
  const head = caption ? `<h4>${caption}</h4>` : '';
  if (!profile) {
    el.innerHTML = `${head}<p class="muted small">Needs at least 2 days of snapshots (with enough sales). Leave the app running, or turn on background collection in Settings.</p>`;
    return;
  }
  // the server already bins by your local hour (it gets your time zone offset)
  const local = profile.hours;
  const vals = local.filter((v) => v != null);
  if (!vals.length) { el.innerHTML = `${head}<p class="muted small">Not enough data yet.</p>`; return; }
  const maxAbs = Math.max(...vals.map(Math.abs), 0.001);
  const best = local.indexOf(Math.min(...vals)), worst = local.indexOf(Math.max(...vals));
  const fmtH = (h) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: 'numeric' });
  const bars = local.map((v, h) => {
    if (v == null) return '<div></div>';
    const hgt = (Math.abs(v) / maxAbs) * 50;
    const cls = !profile.meaningful ? (v > 0 ? 'pos' : 'neg') : h === best ? 'best' : h === worst ? 'worst' : v > 0 ? 'pos' : 'neg';
    const pos = v >= 0 ? `bottom:50%;height:${hgt}%` : `top:50%;height:${hgt}%`;
    return `<div title="${fmtH(h)}: ${(v * 100).toFixed(1)}% vs the surrounding 24 hours"><span class="${cls}" style="${pos}"></span></div>`;
  }).join('');
  const axis = local.map((_, h) => `<span>${h % 3 === 0 ? fmtH(h).replace(/\s/g, '') : ''}</span>`).join('');
  const summary = profile.meaningful
    ? `Cheapest around <b class="up">${fmtH(best)}</b> (${pct(local[best])}), priciest around <b class="down">${fmtH(worst)}</b> (${pct(local[worst])}).`
    : '<span class="muted">No meaningful time-of-day pattern yet: the differences are within normal noise.</span>';
  const n = profile.items;
  el.innerHTML = `${head}
    <div class="small"${n ? ` title="Based on ${n} ${n === 1 ? 'item that sells' : 'items that sell'} regularly"` : ''}>${summary}</div>
    <div class="hours" style="position:relative"><div class="hours-mid"></div>${bars}</div><div class="hours-axis">${axis}</div>`;
}

// a row's buy-pattern profit: the best of its patterns (of the kind picked, as the addon's)
function signalOpportunity(r, want = 'all') {
  const out = [];
  const sigs = r.signals.filter((s) => want === 'all' || s.type === want);
  for (const s of sigs) {
    const proof = s.verified ? '' : badge('unproven', 'unproven', 'No confirmed recent sales at this price yet');
    if (s.type === 'dip' && s.units) out.push(`Buy ${num(s.units)} for ${money(s.cost)}, relist near ${money(s.target)} → <b>+${money(s.profit)}</b>${proof}`);
    if (s.type === 'range') out.push(s.units ? `Buy ${num(s.units)} for ${money(s.cost)}, sell ≈ ${money(s.sell_near)} → <b>+${money(s.profit)}</b>${proof}` : `Buy ≤ ${money(s.buy_below)}, sell ≈ ${money(s.sell_near)}`);
  }
  if (!out.length) return '<span class="muted">—</span>';
  const best = Math.max(...sigs.map((s) => s.profit || 0));
  return best > 0 ? `<b class="up">+${money(best)}</b><span class="sub">${out.join('<br>')}</span>` : out.join('<br>');
}

async function loadTrends(force) {
  const house = state.house.trends;
  const d = await cached(`trends:${house}`, `trends?house=${house}&tz=${TZ}`, force);
  const since = d.first_ts ? new Date(d.first_ts * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '-';
  $('#patterns-coverage').innerHTML = `${num(d.snapshots)} snapshots over the last week (since ${esc(since)}), analysing ${num(d.liquid)} items that trade regularly (stackable goods, and gear with 3 or more listings). An item needs about 12 hours of history before patterns are flagged.`;
  hourProfile($('#hour-profile'), d.profile, '');
  $('#hour-card').hidden = false;

  // the pattern picker, as the Market's: how many items show each pattern
  const want = SIGNALS[state.signalFilter] ? state.signalFilter : 'all';
  const counts = {};
  d.rows.forEach((r) => new Set(r.signals.map((s) => s.type)).forEach((t) => { counts[t] = (counts[t] || 0) + 1; }));
  patternPicker($('#trends-pattern'), 'data-trends-sig', counts, d.rows.length, want);
  const rec = d.track_record || {};
  $('#signal-legend').innerHTML = Object.entries(SIGNALS).map(([k, [l, t]]) => {
    const r = rec[k];
    const move = r && r.median_move != null ? (r.tone === 'buy' ? `, typical best resale to a real buyer within a day ${pct(r.median_move)}` : `, typical (median) price move a day later ${pct(r.median_move)}`) : '';
    const record = r && r.n ? `<div class="record">Track record on your auction house: worked ${r.hits} of ${r.n} times (${Math.round(r.rate * 100)}%)${move}.</div>` : '';
    return `<dt><b>${esc(l)}</b></dt><dd>${esc(t)}${record}</dd>`;
  }).join('') + '<dt></dt><dd class="muted small">"Worked", for a buy pattern: within a day someone actually paid 3%+ more than the price at the time, after the 5% cut. For a sell pattern: the market value fell 3%+ within a day. Patterns are logged automatically, so this fills in over the days the app runs.</dd>';

  const rows = d.rows.filter((r) => want === 'all' || r.signals.some((s) => s.type === want));
  // a pattern picked: a row's tag and profit are that pattern's (as the Market's), and it sorts by them
  const profitOf = (r) => (want === 'all' ? r.rank || 0 : Math.max(0, ...r.signals.filter((s) => s.type === want).map((s) => s.profit || 0)));
  table('trends', rows, [
    { k: 'name', label: 'Item', fmt: (r) => `${starCell(r)}${itemCell(r, house)}` },
    { k: 'strength', label: 'Patterns', fmt: (r) => [...r.signals].sort((a, b) => (b.type === want) - (a.type === want)).map(sigBadge).join(''), title: 'Hover a badge for details. Sorts by pattern strength (0-100, comparable across types).' },
    { k: 'price', label: 'Price', minor: true, num: true, fmt: (r) => money(r.price) },
    { k: 'change_24h', label: '24h', minor: true, num: true, fmt: (r) => pct(r.change_24h) },
    { k: 'spark', label: '3 days', minor: true, fmt: (r) => sparkline(r.spark), sortVal: (r) => r.change_72h },
    { k: 'sold_per_day', label: 'Sold / day', num: true, minor: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'opp', label: 'Opportunity', num: true, fmt: (r) => signalOpportunity(r, want), title: 'Expected profit of the buy patterns, for your gold', sortVal: (r) => profitOf(r) + r.strength / 1000 },
  ], {
    defaultSort: { k: 'opp', asc: false },
    expand: (r) => facts([['7 days', pct(r.change_7d)], [`vs ${d.window_days}-day median`, pct(r.vs_median)], ['RSI', num(r.rsi)], ['Listed', num(r.qty)], ['Sold per day', perDay(r.sold_per_day)]]),
    empty: d.snapshots < 12 ? `Collecting history: ${d.snapshots} of about 12 snapshots needed. Keep the app open (or turn on background collection in Settings); there's one snapshot an hour.`
      : want !== 'all' ? `No items show ${esc(SIGNALS[want][0])} right now.` : 'No patterns right now.',
  });
}

/* ---------- market (screener + watchlist): filtered on the server ---------- */
// the views, in the addon's order and with its names (its Alerts are the web's bell)
const MARKET_CHIPS = {
  patterns: 'Patterns', gainers: 'Gainers', losers: 'Losers', sellers: 'Fastest selling', all: 'Most listed', watch: 'Watchlist',
};
// the number a Market row shows: the one its list is sorted by (Patterns: the best pattern profit)
const MARKET_NUMBER = { patterns: 'opp', all: 'qty', watch: 'price', gainers: 'change_24h', losers: 'change_24h', sellers: 'sold_per_day' };
// a pattern picker's choices, as the addon's: "All patterns (12)", then each pattern items show now
// ("Dip (3)"), in the legend's order; the picked one stays listed
function patternOptions(counts, all, value) {
  return [['all', `All patterns (${num(all)})`]]
    .concat(Object.keys(SIGNALS).filter((k) => counts[k] || k === value).map((k) => [k, `${SIGNALS[k][0]} (${num(counts[k] || 0)})`]));
}
// the pattern picker (the Market's Patterns and the Patterns tab): shown in el, what the picked
// pattern means on hover. attr marks its <select> for the tab's change handler
function patternPicker(el, attr, counts, all, value) {
  el.hidden = false;
  el.title = value === 'all' ? 'Pattern' : SIGNALS[value][1];
  el.innerHTML = selectHtml(`${attr} aria-label="Pattern"`, patternOptions(counts, all, value), value);
}
async function loadMarket(force) {
  const house = state.house.market;
  const chip = MARKET_CHIPS[state.marketFilter] ? state.marketFilter : 'patterns';
  const q = state.filters.market || '';
  const thin = state.marketThin ? 1 : 0;
  const want = chip === 'patterns' && SIGNALS[state.marketSignal] ? state.marketSignal : 'all'; // the pattern picked
  // a new section, pattern, house, search or Thin items starts at the first page (kept across tab switches)
  const sig = `${house}:${chip}:${q}:${thin}:${want}`;
  if (state.pageSig.market !== sig) { state.pageSig.market = sig; state.page.market = 0; }
  const off = state.page.market || 0;
  const d = await cached(`market:${sig}:${off}`, `market?house=${house}&tz=${TZ}&chip=${chip}&sig=${want}&thin=${thin}&q=${encodeURIComponent(q)}&offset=${off}`, force);
  const wl = new Set(state.status.profile.watchlist);
  $('#market-holidays').innerHTML = holidayChip(d.holidays);
  // Patterns first (items showing a price pattern, best profit first), then the other lists
  const chipIcon = { patterns: 'chart', watch: 'watch' };
  $('#market-chips').innerHTML = Object.entries(MARKET_CHIPS).map(([k, l]) => `<button class="chip ${chip === k ? 'on' : ''}" data-mkt="${k}">${chipIcon[k] ? icon(chipIcon[k]) : ''}${l}${k === 'watch' ? `<b>${wl.size}</b>` : ''}</button>`).join('');
  $('#mkt-thin').setAttribute('aria-pressed', String(!!thin));
  // Patterns' pattern picker (as the addon's): what the picked one means on hover
  const pick = $('#mkt-pattern');
  if (chip === 'patterns') patternPicker(pick, 'data-mkt-sig', d.sig_counts || {}, d.sig_all ?? d.total, want);
  else { pick.hidden = true; pick.innerHTML = ''; }
  $('#market-title').textContent = `${MARKET_CHIPS[chip]} on ${houseName(house)}`;
  $('#market-meta').textContent = `${num(d.total)} ${d.total === 1 ? 'item' : 'items'}${['gainers', 'losers', 'sellers'].includes(chip) ? ' · last 24 hours' : ''}`;
  const listed = (r) => (r.unlisted ? `<span class="muted" title="Not listed right now; last seen ${r.last_seen ? new Date(r.last_seen * 1000).toLocaleDateString() : 'never'}">not listed</span>` : num(r.qty));
  table('market', d.rows, [
    { k: 'name', label: 'Item', fmt: (r) => `${starCell(r)}${itemCell(r, house)}` },
    { k: 'price', label: 'Market value', num: true, fmt: (r) => money(r.price) },
    { k: 'min_price', label: 'Cheapest', num: true, minor: true, fmt: (r) => money(r.min_price) },
    { k: 'change_24h', label: '24h', num: true, fmt: (r) => pct(r.change_24h) },
    { k: 'change_7d', label: '7 days', num: true, minor: true, hideEmpty: true, fmt: (r) => pct(r.change_7d) },
    { k: 'spark', label: '3 days', minor: true, fmt: (r) => sparkline(r.spark), sortVal: (r) => r.change_72h },
    { k: 'qty', label: 'Listed', minor: true, num: true, fmt: listed },
    { k: 'sold_per_day', label: 'Sold / day', minor: true, num: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'sold_price', label: 'Buyers paid', num: true, minor: true, title: 'What buyers typically paid (proven sales)', fmt: (r) => money(r.sold_price) },
    // (the picked pattern's tag first)
    { k: 'signals', label: 'Patterns', minor: true, fmt: (r) => [...r.signals].sort((a, b) => (b.type === want) - (a.type === want)).map(sigBadge).join(''), sortVal: (r) => r.strength },
    ...(chip === 'patterns' ? [{ k: 'opp', label: 'Pattern profit', num: true, title: 'Expected profit of the buy patterns, for your gold', fmt: (r) => signalOpportunity(r, want) }] : []),
  ], {
    serverFiltered: true, // search and chip filters run on the server, and its pages
    sorts: false, main: MARKET_NUMBER[chip],
    page: { total: d.total, offset: d.offset || 0, limit: d.limit || d.rows.length || 1, go: (o) => { state.page.market = o; loadTab(); } },
    rowClick: (r) => r && openItem(r.key, house), // its drill-down is the item's chart and numbers
    // a search that hides every starred item isn't an empty watchlist
    empty: q ? stateBlock('filtered', `No items match "${esc(q)}"`, 'Clear the search box to see them all.', { act: 'clear-filter', arg: 'market', label: 'Clear search' })
      : chip === 'watch' ? 'Watchlist empty.'
        : chip === 'patterns' ? (d.snapshots < 12 ? `Collecting history: ${num(d.snapshots)} of about 12 snapshots.`
          : want !== 'all' ? `No items show ${esc(SIGNALS[want][0])} right now.` : 'No patterns right now.') : 'No items match.',
  });
}

/* ---------- character / profile ---------- */
function fillProfile(p) {
  const st = state.status;
  $('#f-region').innerHTML = Object.entries(st.regions).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  $('#f-ruleset').innerHTML = rulesetList(st).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  $('#f-region').value = p.region;
  $('#f-ruleset').value = String(p.ruleset);
  $('#f-faction').value = p.faction;
  renderParty(p);
  $('#prof-rows').innerHTML = '';
  p.professions.forEach((x) => addProfRow(x.id, x.skill));
  state.ownMaterials = { ...(p.own_materials || {}) };
  renderOwnMaterials();
  const c = p.character;
  // imported from the Armory (needs a key), or filled in by the in-game addon (no import)
  $('#import-info').innerHTML = c && c.imported_at ? `Imported <b>${esc(c.name)} ${esc(c.surname)}</b>${c.level ? `, level ${c.level}` : ''}, with ${c.known_recipes.length} known recipes (${ago(c.imported_at)}).`
    : c && c.name ? `From the in-game addon: <b>${esc(`${c.name} ${c.surname || ''}`.trim())}</b>${c.level ? `, level ${c.level}` : ''}.`
    : !st.has_credentials ? 'Import needs an API key. Without one, the in-game addon fills in your faction, level, class, race and professions.' : '';
  if (c) { $('#imp-name').value = c.name; $('#imp-surname').value = c.surname; }
  state.formFilled = true;
}

function renderOwnMaterials() {
  const names = state.status.own_material_names || {};
  const rows = Object.entries(state.ownMaterials || {});
  $('#own-rows').innerHTML = rows.length
    ? rows.map(([id, qty]) => `<div class="prof-row"><span class="item" data-item="${esc(id)}">${esc(names[id] || state.ownNames?.[id] || 'Item #' + id)}</span><input type="number" min="0" value="${qty}" data-own="${esc(id)}" title="How many you have" aria-label="How many you have">${iconButton('remove', 'Remove', `data-own-del="${esc(id)}"`)}</div>`).join('')
    : '<p class="muted small">None yet. The in-game addon fills this in from your bags and bank, or add them here.</p>';
  $$('#own-rows [data-own]').forEach((i) => { i.onchange = () => { state.ownMaterials[i.dataset.own] = Number(i.value || 0); markDirty(true); }; });
  $$('#own-rows [data-own-del]').forEach((b) => {
    b.onclick = () => {
      state.ownMaterials = Object.fromEntries(Object.entries(state.ownMaterials).filter(([k]) => k !== b.dataset.ownDel));
      renderOwnMaterials();
      markDirty(true);
    };
  });
}
async function searchOwnMaterial() {
  const q = $('#own-search').value.trim();
  if (q.length < 2) { $('#own-results').innerHTML = ''; return; }
  const res = await api(`search?q=${encodeURIComponent(q)}`);
  const seen = new Set();
  const list = (res.rows || res).filter((r) => !r.variant && !seen.has(r.item_id) && seen.add(r.item_id)).slice(0, 8);
  $('#own-results').innerHTML = list.length ? list.map((r) => `<div class="row-item"><div class="row-main"><span class="q-${esc(r.quality || 'COMMON')}">${esc(r.name)}</span></div><div class="row-actions">${iconButton('add', `Add ${r.name}`, `data-own-add="${r.item_id}" data-name="${esc(r.name)}"`)}</div></div>`).join('') : '<p class="muted small">No items found.</p>';
  $$('#own-results [data-own-add]').forEach((b) => {
    b.onclick = () => {
      state.ownNames = { ...(state.ownNames || {}), [b.dataset.ownAdd]: b.dataset.name };
      state.ownMaterials[b.dataset.ownAdd] = (state.ownMaterials[b.dataset.ownAdd] || 0) + 20;
      $('#own-results').innerHTML = '';
      $('#own-search').value = '';
      renderOwnMaterials();
      markDirty(true);
    };
  });
}

function profOptions(selected) {
  const list = state.status.professions;
  const opts = list.map((x) => `<option value="${x.id}" ${x.id === selected ? 'selected' : ''}>${esc(x.name)}</option>`);
  if (selected && !list.some((x) => x.id === selected)) opts.unshift(`<option value="${selected}" selected>Profession #${selected}</option>`);
  return opts.join('');
}

function addProfRow(id, skill) {
  const row = document.createElement('div');
  row.className = 'prof-row';
  row.innerHTML = `<select class="p-id" aria-label="Profession">${profOptions(id)}</select><input class="p-skill" type="number" min="0" max="1000" value="${skill ?? 1}" title="Skill level" aria-label="Skill level">${iconButton('remove', 'Remove profession')}`;
  row.querySelector('button').onclick = () => { row.remove(); markDirty(true); };
  $('#prof-rows').appendChild(row);
}

function renderProfessionOptions() {
  const has = state.status.professions.length > 0;
  $('#btn-add-prof').disabled = !has;
  $('#prof-hint').textContent = has
    ? 'Skill = your current skill level in that profession (e.g. 150). Recipe requirements are estimates unless you import your character. The addon keeps these up to date.'
    : 'The profession list downloads with the first auction data (needs the API key in Settings).';
  $$('#prof-rows .p-id').forEach((sel) => {
    if (sel.options.length <= 1 && has) sel.innerHTML = profOptions(Number(sel.value));
  });
}

async function saveProfile(e) {
  e.preventDefault();
  const body = {
    ruleset: Number($('#f-ruleset').value),
    faction: $('#f-faction').value,
    own_materials: state.ownMaterials || {},
    professions: $$('#prof-rows .prof-row').map((r) => ({ id: Number(r.querySelector('.p-id').value), skill: Number(r.querySelector('.p-skill').value || 0) })).filter((x) => x.id),
  };
  const msg = $('#save-msg');
  $('#btn-save').disabled = true;
  msg.innerHTML = '<span class="spinner"></span> Saving…';
  try {
    const res = await api('settings', body);
    state.data = {};
    state.formFilled = false;
    state.savedTimer = setTimeout(() => { state.savedTimer = null; if (!state.dirty) $('#save-bar').hidden = true; }, 4000);
    await loadStatus();
    state.dirty = false;
    msg.innerHTML = `<span class="ok">Saved.</span> ${res.sync_started ? 'Downloading data for your new settings…' : ''}`;
  } catch (err) {
    msg.innerHTML = `<span class="error">${esc(err.message)}</span>`;
    $('#btn-save').disabled = false;
  }
}

const BG_METHOD = { systemd: 'a systemd user service', 'xdg-autostart': 'an autostart entry', 'windows-startup': 'a Windows startup entry' };
function renderBackground(bg, note) {
  $('#bg-card').hidden = !bg;
  if (!bg) return;
  const box = $('#f-bg');
  box.disabled = !bg.supported;
  box.checked = !!bg.enabled;
  let msg;
  if (!bg.supported) msg = '<span class="muted">Not available on this operating system yet.</span>';
  else if (bg.enabled) {
    msg = `Starts when you log in (installed as ${BG_METHOD[bg.method] || bg.method}). `;
    msg += bg.running_here ? "You're connected to the background copy right now." : 'It takes over automatically when you close this copy of the app.';
  } else {
    msg = '<span class="muted">Prices are only collected while the app is open.</span>';
    if (bg.running_here) msg += ' The background copy keeps running until you log out, then it won\'t start again.';
  }
  if (bg.error) msg += ` <span class="error">${esc(bg.error)}</span>`;
  $('#bg-meta').innerHTML = bg.supported ? (bg.enabled ? badge('live', `${icon('live')}on`) : badge('kind', 'off')) : '';
  $('#bg-msg').innerHTML = (note ? note + ' ' : '') + msg;
}

// the shared prices (Settings): on or off, the newest hour, what went wrong
function feedLine(f) {
  if (!f.on) return 'off';
  const next = f.next_at ? ` · next check ${fmtTime(f.next_at)}` : '';
  if (f.error) return `can't reach them (${esc(f.error)})${next}`;
  if (f.covered === false) return 'not shared for your ruleset yet';
  if (f.newest) return `last hour ${fmtTime(f.newest)}${next}`;
  if (f.waiting) return `waiting for ${esc(f.waiting)}${next}`;
  return f.checked_at ? `nothing yet${next}` : 'checking in a moment';
}
function renderFeed(f, note) {
  $('#feed-card').hidden = !(f && f.available);
  if (!f || !f.available) return;
  $('#f-feed').checked = !!f.on;
  $('#feed-meta').innerHTML = f.on ? badge('live', `${icon('live')}on`) : badge('kind', 'off');
  const line = feedLine(f);
  let msg = f.on ? line.charAt(0).toUpperCase() + line.slice(1) : '<span class="muted">Only your own checks fill your prices.</span>';
  if (f.on && f.filled && Date.now() / 1000 - f.filled.at < 86400) msg += `<br><span class="muted">Filled ${num(f.filled.snapshots)} snapshots ${ago(f.filled.at)}.</span>`;
  $('#feed-msg').innerHTML = (note ? note + ' ' : '') + msg;
}

async function toggleFeed() {
  const box = $('#f-feed');
  box.disabled = true;
  try {
    const res = await api('feed', { on: box.checked });
    state.status.feed = res.feed;
    renderFeed(res.feed);
    if (box.checked) poll(true);
  } catch (err) {
    box.checked = !box.checked;
    renderFeed(state.status.feed, `<span class="error">${esc(err.message)}</span>`);
  } finally {
    box.disabled = false;
  }
}

function renderUpdate(u) {
  $('#update-card').hidden = !u;
  $('#update-pill').hidden = !(u && u.available);
  if (!u) return;
  if (u.available) $('#update-pill').textContent = `Update ${u.latest}`;
  const parts = [`You have version <b>${esc(u.current)}</b>.`];
  if (u.available) parts.push(`<span class="ok">Version ${esc(u.latest)} is out.</span>`);
  else if (u.latest && !u.error) parts.push("That's the newest.");
  if (u.checked_at) parts.push(`<span class="muted">Checked ${ago(u.checked_at)}.</span>`);
  if (u.error) parts.push(`<span class="muted">${esc(u.error)}</span>`);
  if (u.git_checkout) parts.push('<span class="muted">This copy runs from git: updating fetches and fast-forwards it (commit your own changes first).</span>');
  const r = u.result;
  if (r && r.to && Date.now() / 1000 - r.ts < 7 * 86400) {
    const ingame = r.addon === 'restart' ? ' Restart WoW once so it loads the addon\'s new files (a /reload isn\'t enough).'
      : r.addon === 'reload' ? ' Type /reload in game to load the new addon.' : '';
    parts.push(`Updated from ${esc(r.from)} to ${esc(r.to)} ${ago(r.ts)}.${ingame}`);
  }
  $('#update-status').innerHTML = parts.join(' ');
  const btn = $('#btn-update-install');
  btn.hidden = !u.available;
  if (u.available) btn.textContent = state.status?.addon?.installed ? `Update app + addon to ${u.latest}` : `Update to ${u.latest}`;
  const notes = $('#update-notes');
  notes.hidden = !(u.available && u.notes);
  if (u.available && u.notes) notes.querySelector('pre').textContent = u.notes;
}

async function checkUpdate() {
  const msg = $('#update-msg');
  msg.innerHTML = '<span class="spinner"></span> Checking…';
  try {
    const u = await api('update', { action: 'check' });
    state.status.update = u;
    renderUpdate(u);
    msg.textContent = '';
  } catch (e) { msg.textContent = e.message; }
}

async function installUpdate() {
  const msg = $('#update-msg');
  const before = state.status.version;
  msg.innerHTML = '<span class="spinner"></span> Updating…';
  try { await api('update', { action: 'install' }); } catch (e) { msg.innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
  // the update runs in the app; when it's done the app restarts into the new version
  for (let i = 0; i < 300; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    let s = null;
    try { const r = await fetch('/api/status', { cache: 'no-store' }); if (r.ok) s = await r.json(); } catch { /* restarting */ }
    if (!s) { msg.innerHTML = '<span class="spinner"></span> Restarting…'; continue; }
    if (s.version !== before) { location.reload(); return; }
    if (s.job.running) msg.innerHTML = `<span class="spinner"></span> ${esc(s.job.message || 'Updating…')}`;
    else if (s.job.error) { msg.innerHTML = `<span class="error">${esc(s.job.error)}</span>`; return; }
  }
  msg.textContent = 'The update is taking a while.';
}

function renderAddon(a) {
  $('#addon-card').hidden = !a;
  if (!a) return;
  const parts = [];
  if (!a.found) parts.push(stateBlock('setup', "WoW: Forever wasn't found automatically", 'Enter its <code>_forever_</code> folder below.', null, { inline: true, icon: 'folder' }));
  else parts.push(`WoW: Forever: <code>${esc(a.path)}</code>`);
  if (a.installed) {
    parts.push(a.outdated
      ? stateBlock('setup', `Addon ${esc(a.installed_version)} is installed; this app has ${esc(a.bundled_version)}`, 'Click Update addon, then /reload in game.', null, { inline: true })
      : `${badge('proven', `${icon('done')}installed`)} Addon ${esc(a.installed_version)}.`);
    if (a.data_written_at) parts.push(`Prices sent to the game ${ago(a.data_written_at)} (${num((a.data_bytes || 0) / 1024)} KB); the addon loads them by itself when you're away.`);
    if (a.imported_at) parts.push(`Last heard from the game ${ago(a.saved_at)}${a.characters?.length ? ` (${a.characters.map(esc).join(', ')})` : ''}.`);
    else parts.push('Not heard from the game: log in with the addon on.');
  }
  if (a.error) parts.push(`<span class="error">${esc(a.error)}</span>`);
  $('#addon-status').innerHTML = parts.map((x) => `<div>${x}</div>`).join('');
  $('#btn-addon-install').textContent = a.installed ? (a.outdated ? 'Update addon' : 'Reinstall addon') : 'Install addon';
  $('#btn-addon-install').classList.toggle('primary', !a.installed || !!a.outdated);
  $('#btn-addon-install').disabled = !a.found;
  $('#btn-addon-sync').hidden = !a.installed;
  $('#btn-addon-remove').hidden = !a.installed;
  $('#f-addon-gold').checked = a.sync_gold;
  if (!$('#addon-path').value && a.path) $('#addon-path').value = a.path;
}
async function addonAction(action, extra = {}) {
  if (action === 'uninstall' && !confirm('Remove the WoW Gold Finder addon from your WoW folder? You can install it again any time.')) return;
  const msg = $('#addon-msg');
  msg.innerHTML = '<span class="spinner"></span>';
  try {
    const r = await api('addon', { action, ...extra });
    if (action === 'install') msg.innerHTML = r.result.first_install ? '<span class="ok">Installed. Restart WoW once so it loads the new addon.</span>' : '<span class="ok">Updated. Type /reload in game.</span>';
    else if (action === 'sync') msg.innerHTML = r.result ? `<span class="ok">Synced${r.result.character ? ` with ${esc(r.result.character)}` : ''}.</span>` : '<span class="ok">Nothing new from the game; fresh prices sent.</span>';
    else msg.innerHTML = '<span class="ok">Done.</span>';
    state.data = {};
    state.formFilled = false;
    await loadStatus();
  } catch (e) {
    msg.innerHTML = `<span class="error">${esc(e.message)}</span>`;
  }
}

async function toggleBackground() {
  const box = $('#f-bg');
  box.disabled = true;
  try {
    const res = await api('background', { on: box.checked });
    state.status.background = res.background;
    renderBackground(res.background);
  } catch (err) {
    box.checked = !box.checked;
    renderBackground(state.status.background, `<span class="error">${esc(err.message)}</span>`);
  } finally {
    box.disabled = !(state.status.background || {}).supported;
  }
}

async function saveRegion() {
  const msg = $('#region-msg');
  try {
    const res = await api('settings', { region: $('#f-region').value });
    msg.innerHTML = `<span class="ok">Saved.</span> ${res.sync_started ? 'Downloading that region\'s auction data…' : ''}`;
    state.data = {};
    state.formFilled = false;
    await loadStatus();
  } catch (err) {
    msg.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
}

async function importCharacter() {
  const name = $('#imp-name').value.trim(), surname = $('#imp-surname').value.trim();
  const info = $('#import-info');
  if (!name || !surname) { info.innerHTML = '<span class="error">Enter the name and surname.</span>'; return; }
  info.innerHTML = '<span class="spinner"></span> Looking up your character…';
  try {
    await api('import-character', { name, surname });
    state.formFilled = false;
    state.data = {};
    await loadStatus();
    markDirty(false);
  } catch (err) {
    info.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
}

async function saveCredentials(e) {
  e.preventDefault();
  const msg = $('#cred-msg');
  msg.innerHTML = '<span class="spinner"></span> Testing…';
  try {
    const r = await api('credentials', { client_id: $('#f-cid').value, client_secret: $('#f-secret').value });
    if (!r.ok) { msg.innerHTML = `<span class="error">${esc(r.error)}</span>`; return; }
    msg.innerHTML = '<span class="ok">Saved. Downloading auction data now; the first download takes a few minutes.</span>';
    $('#f-secret').value = '';
    await loadStatus();
    poll(true);
  } catch (err) {
    msg.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
}

/* ---------- first-start setup: ruleset, faction, then an optional API key ---------- */
const RULESET_TIPS = {
  1: 'Player versus player: in contested zones the other faction can attack you.',
  2: 'You choose when to fight other players.',
  3: 'Like Normal, for players who stay in character.',
  15: 'Roleplay with player versus player.',
  4: 'One life: a character that dies stays dead.',
};

async function openSetup() {
  const st = state.status;
  let info = {};
  try { info = await api('setup'); } catch { /* no prefill: the player picks */ }
  const rulesets = info.rulesets && info.rulesets.length ? info.rulesets : rulesetList(st);
  state.setup = {
    step: 1, steps: st.mode !== 'server' && !st.remote_session ? 3 : 2, keyOk: false,
    ruleset: Number(info.ruleset) || 1, faction: info.faction || null, character: info.character || null,
    rulesets: rulesets.map(([id, name]) => [Number(id), name]), shared: info.shared || [1],
  };
  $('#first-setup').hidden = false;
  renderSetup();
}

// "Shared prices cover PvP. Add your key to get prices for Normal." (or nothing on a shared ruleset)
function setupNote(s) {
  if (s.shared.includes(s.ruleset)) return '';
  const name = (s.rulesets.find(([id]) => id === s.ruleset) || [])[1] || 'your ruleset';
  return `Shared prices cover PvP. Add your key to get prices for ${esc(name)}.`;
}

function renderSetup() {
  const s = state.setup;
  const choice = (v, label, on, tip) => `<button type="button" class="btn toggle" data-v="${esc(String(v))}" aria-pressed="${on}" title="${esc(tip)}">${esc(label)}</button>`;
  const btn = (act, label, primary = false, disabled = false) => `<button type="button" class="btn${primary ? ' primary' : ''}" data-fs="${act}"${disabled ? ' disabled' : ''}>${label}</button>`;
  const note = setupNote(s);
  let title, body, actions;
  if (s.step === 1) {
    title = 'Your ruleset';
    body = `<p class="muted small">The ruleset you play on. Its auction houses give your prices.</p>
      <div class="choices" data-pick="ruleset">${s.rulesets.map(([id, name]) => choice(id, name, id === s.ruleset, RULESET_TIPS[id] || name)).join('')}</div>
      ${note ? `<p class="small">${note}</p>` : ''}`;
    actions = btn('next', 'Next', true);
  } else if (s.step === 2) {
    title = 'Your faction';
    body = `<p class="muted small">You buy and sell at your faction's auction house.</p>
      <div class="choices" data-pick="faction">${[['alliance', 'Alliance'], ['horde', 'Horde']].map(([v, label]) => choice(v, label, s.faction === v, `Prices from the ${label} auction house.`)).join('')}</div>
      ${s.character ? `<p class="small muted">${badge('kind', 'From your addon', 'The character the addon saw last in game.')} ${esc(s.character)}</p>` : ''}`;
    actions = btn('back', 'Back') + btn('next', s.steps === 2 ? 'Done' : 'Next', true, !s.faction);
  } else if (s.keyOk) {
    title = 'Blizzard API key';
    body = `<p class="ok">${icon('done')} Key works. Your own prices start downloading.</p>`;
    actions = btn('done', 'Done', true);
  } else {
    title = 'Blizzard API key (optional)';
    body = `${($('#key-guide') || {}).innerHTML || ''}
      ${note ? `<p class="small caution">${note}</p>` : ''}
      <div class="grid2"><label>Client ID<input id="fs-cid" spellcheck="false" autocomplete="off"></label>
      <label>Client Secret<input id="fs-secret" type="password" spellcheck="false" autocomplete="off"></label></div>`;
    actions = btn('back', 'Back') + btn('skip', 'Skip') + btn('save', 'Save &amp; test', true);
  }
  $('#fs-title').textContent = title;
  $('#fs-step').textContent = `${s.step} of ${s.steps}`;
  $('#fs-body').innerHTML = body;
  $('#fs-msg').innerHTML = '';
  $('#fs-actions').innerHTML = actions;
}

async function setupAction(act) {
  const s = state.setup;
  const msg = $('#fs-msg');
  if (!s) return;
  try {
    if (act === 'back') { s.step = Math.max(1, s.step - 1); s.keyOk = false; }
    else if (act === 'next' && s.step === 1) s.step = 2;
    else if (act === 'next' && s.step === 2) {
      if (!s.faction) return;
      msg.innerHTML = '<span class="spinner"></span> Saving…';
      await api('settings', { region: 'us', ruleset: s.ruleset, faction: s.faction });
      if (s.steps === 2) { await finishSetup(); return; }
      s.step = 3;
    } else if (act === 'save') { await saveSetupKey(); return; }
    else if (act === 'skip' || act === 'done') { await finishSetup(); return; }
    renderSetup();
  } catch (err) {
    msg.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
}

async function saveSetupKey() {
  const cid = $('#fs-cid').value.trim(), secret = $('#fs-secret').value.trim();
  const msg = $('#fs-msg');
  if (!cid || !secret) { msg.innerHTML = '<span class="error">Fill in both boxes, or Skip.</span>'; return; }
  msg.innerHTML = '<span class="spinner"></span> Testing the key…';
  const r = await api('credentials', { client_id: cid, client_secret: secret });
  if (!r.ok) { msg.innerHTML = `<span class="error">${esc(r.error)}</span>`; return; }
  $('#fs-secret').value = '';
  state.setup.keyOk = true;
  renderSetup();
}

// done or skipped: never shown again; the Plan opens
async function finishSetup() {
  await api('settings', { setup_done: true });
  $('#first-setup').hidden = true;
  state.setup = null;
  state.formFilled = false;
  state.data = {};
  await loadStatus();
  showTab('plan');
  poll(true);
}

async function toggleStar(key) {
  const on = !state.status.profile.watchlist.includes(key);
  let res;
  try { res = await api('watchlist', { key, on }); } catch (e) { alertMsg(e); return; }
  state.status.profile = res.profile;
  if (state.drawer?.key === key) $('#d-star').setAttribute('aria-pressed', String(on));
  $$(`[data-star="${CSS.escape(key)}"]`).forEach((b) => b.setAttribute('aria-pressed', String(on)));
  if (state.tab === 'market') loadTab(state.marketFilter === 'watch');
}

/* ---------- item drawer with chart ---------- */
let chart = null;
const tzShift = (t) => t - new Date(t * 1000).getTimezoneOffset() * 60;

async function openItem(key, house = 'home') {
  const houses = [house, house === 'blackwater' ? 'home' : 'blackwater'];
  const tf = store('wowgold.tf');
  state.drawer = { key, house, houses, bookHouse: house, tf: TF_KEYS.includes(tf) ? tf : 'auto', data: null, chart: null, req: 0 };
  $('#drawer').hidden = false;
  $('#drawer-backdrop').hidden = false;
  document.body.style.overflow = 'hidden';
  clearDrawer('Loading…');
  await loadDrawer();
}

// empty the drawer, so another item's numbers never show under this one's name
function clearDrawer(title) {
  if (chart) { chart.remove(); chart = null; }
  if (title != null) {
    $('#d-name').className = 'd-name';
    $('#d-name').textContent = title;
    $('#d-sub').innerHTML = '';
  }
  ['#d-range', '#d-price', '#d-change', '#d-lines', '#d-stats-more', '#d-signals', '#d-chart', '#d-hover', '#d-legend', '#d-alert-list', '#d-book', '#d-book-house', '#d-profile', '#d-alert-msg', '#d-sources', '#d-interval', '#d-where-body', '#d-desc', '#d-usedin', '#d-dropsin']
    .forEach((s) => { $(s).innerHTML = ''; });
  $('#d-book-ts').textContent = '';
  $('#d-where').hidden = true;
  $('#d-usedin-sec').hidden = true;
  $('#d-dropsin-sec').hidden = true;
  $('#d-star').setAttribute('aria-pressed', 'false');
}

function closeDrawer() {
  $('#drawer').hidden = true;
  if (chart) { chart.remove(); chart = null; }
  state.drawer = null;
  if (!state.creature) { $('#drawer-backdrop').hidden = true; document.body.style.overflow = ''; }
}

async function loadDrawer() {
  const dr = state.drawer;
  const req = ++dr.req;
  let data;
  try {
    data = await api(`item?key=${encodeURIComponent(dr.key)}&house=${dr.house}&tz=${TZ}`);
  } catch (e) {
    if (state.drawer !== dr || dr.req !== req) return; // closed, or another item or house asked for since
    clearDrawer("Couldn't load this item.");
    $('#d-sub').textContent = e.message;
    return;
  }
  if (state.drawer !== dr || dr.req !== req) return; // an answer nobody is waiting for any more
  dr.data = data;
  renderDrawer();
}

function renderDrawer() {
  if (!state.drawer?.data) return; // still loading, or it failed: the drawer says so
  const dr = state.drawer, d = dr.data, st = d.stats || {}, cur = d.current;
  const hn = d.house_names || {};
  $('#d-name').className = `d-name q-${esc(d.item.quality || 'COMMON')}`;
  $('#d-name').textContent = d.item.name;
  $('#d-sub').innerHTML = itemFactsLine(d);
  const watched = state.status.profile.watchlist.includes(d.key);
  $('#d-star').setAttribute('aria-pressed', String(watched));
  $('#d-star').title = watched ? 'Stop watching' : 'Watch';
  const dra = d.data_range;
  $('#d-range').innerHTML = dra ? `<span class="muted">${rangeText(dra, true)}</span>${dra.newest && !dra.live ? badge('warn', 'not live', `Newest snapshot ${fmtWhen(dra.newest)} (${ago(dra.newest)})`) : ''}${dra.filter && dra.filter.preset !== 'all' ? badge('kind', 'date range on') : ''}` : '';
  $('#d-price').innerHTML = cur.price != null ? money(cur.price) : '<span class="muted">not listed</span>';
  $('#d-change').innerHTML = `${pct(st.change_24h)} <span class="muted small">24h</span> &nbsp; ${pct(st.change_7d)} <span class="muted small">7 days</span>`;
  renderLines(d);
  const stat = (label, v) => `<div><small>${label}</small><b>${v}</b></div>`;
  $('#d-stats-more').innerHTML = [
    stat(`${st.window_days || 7}-day median`, money(st.median)),
    stat('High / low', st.high ? `${money(st.high)} / ${money(st.low)}` : '—'),
    stat('Trend per day', pct(st.trend_per_day)),
    stat('RSI', num(st.rsi)),
    stat('Volatility', st.volatility != null ? `<span title="Typical move between snapshots">${(st.volatility * 100).toFixed(1)}%</span>` : '—'),
  ].join('');
  $('#d-signals').innerHTML = d.signals.map((s) => {
    let extra = '';
    if (s.type === 'dip' && s.units) extra = ` Buy ${num(s.units)} for ${money(s.cost)}, relist near ${money(s.target)}: <b>+${money(s.profit)}</b>.`;
    return `<div>${sigBadge(s)} ${esc(s.text)}.${extra}</div>`;
  }).join('') || (st.points ? '<div class="muted">No patterns right now.</div>' : '<div class="muted">Not enough history for pattern detection yet.</div>');
  renderHouseToggles();
  renderWhere(d);
  renderChart();
  dr.bookHouse = dr.houses.includes(dr.bookHouse) && d.compare?.[dr.bookHouse] ? dr.bookHouse : dr.house;
  renderBookFor(d, dr.bookHouse);
  renderSources(d);
  renderUsedIn(d);
  renderDropsIn(d);
  renderDescription(d);
  renderItemAlerts();
  hourProfile($('#d-profile'), d.profile, '');
}

function sma(bars, n) {
  const out = [];
  let sum = 0;
  bars.forEach((b, i) => {
    sum += b.close;
    if (i >= n) sum -= bars[i - n].close;
    if (i >= n - 1) out.push({ time: b.time, value: sum / n });
  });
  return out;
}

// the chart: candles of a timeframe from the app (/api/chart: built like the addon's item view),
// with Auto, greyed timeframes that say when the item was last listed, and a true time axis
const TF_KEYS = ['auto', '1h', '3h', '12h', '1d', '3d', '1w'];
const TF_LABEL = { '1h': 'Candles of 1 hour', '3h': 'Candles of 3 hours', '12h': 'Candles of 12 hours', '1d': 'Candles of a day (24h, UTC)', '3d': 'Candles of 3 days', '1w': 'Candles of a week, from the Tuesday reset' };

function spanText(secs) {
  const d = secs / 86400;
  return d >= 14 && d % 7 === 0 ? `${d / 7} weeks` : d >= 1 ? `${d} days` : `${secs / 3600} hours`;
}

function lastListedText(last) {
  if (!last) return '';
  const when = last[0] % 86400 === 0 ? new Date(last[0] * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', timeZone: 'UTC' }) : fmtWhen(last[0]);
  return `last listed ${when} at ${moneyText(last[1])}`;
}

// the timeframe buttons: Auto first; one with nothing in its window greyed, with when it last was listed
function tfButtons(c) {
  const lastHome = c.houses?.[c.house]?.last;
  return TF_KEYS.map((k) => {
    if (k === 'auto') {
      return `<button type="button" data-v="auto" class="${c.auto ? 'on' : ''}" title="${esc(`The finest candles that show this item's moves${c.auto && c.tf ? `: ${c.tf} now` : ''}.`)}">Auto</button>`;
    }
    const t = c.timeframes.find((x) => x.key === k) || { has: false, span: 0 };
    const tip = t.has ? `${TF_LABEL[k]}: ${t.shown} in view, the last ${spanText(t.span)}. Scroll left for older ones.`
      : `Not listed in the last ${spanText(t.span)}${lastHome ? `; ${lastListedText(lastHome)}` : ''}.`;
    return `<button type="button" data-v="${k}" class="${!c.auto && c.tf === k ? 'on' : ''}${t.has ? '' : ' greyed'}"${t.has ? '' : ' aria-disabled="true"'} title="${esc(tip)}">${k}</button>`;
  }).join('');
}

function pickTimeframe(v) {
  const dr = state.drawer;
  if (!dr || !TF_KEYS.includes(v)) return;
  const t = dr.chart?.timeframes?.find((x) => x.key === v);
  if (v !== 'auto' && t && !t.has) return; // greyed: nothing in its window
  dr.tf = v;
  store('wowgold.tf', v);
  renderChart();
}

function renderChart() {
  const dr = state.drawer;
  if (!dr?.data) return;
  const c = dr.chart;
  if (c && c.key === dr.key && c.house === dr.house && c.ask === dr.tf) { drawChart(); return; }
  loadChart();
}

async function loadChart() {
  const dr = state.drawer;
  const req = dr.chartReq = (dr.chartReq || 0) + 1;
  let c;
  try {
    c = await api(`chart?key=${encodeURIComponent(dr.key)}&house=${dr.house}&tf=${dr.tf}`);
  } catch (e) {
    if (state.drawer === dr && dr.chartReq === req) $('#d-chart').innerHTML = stateBlock('error', "Couldn't load the chart", esc(e.message));
    return;
  }
  if (state.drawer !== dr || dr.chartReq !== req) return; // closed, or another item, house or timeframe since
  c.ask = dr.tf;
  dr.chart = c;
  drawChart();
  if (dr.data) renderLines(dr.data); // houses not listed now say when they last were
}

function drawChart() {
  const dr = state.drawer, c = dr.chart, el = $('#d-chart');
  if (chart) { chart.remove(); chart = null; }
  el.innerHTML = '';
  $('#d-hover').innerHTML = '';
  $('#d-interval').innerHTML = tfButtons(c);
  const hn = c.house_names || {};
  const shown = dr.houses.filter((h) => c.houses[h]?.bars?.length);
  el.classList.toggle('empty', !c.tf || !shown.length);
  if (!c.tf || !shown.length) {
    // nothing to chart: when each house last listed it, or since when it never was
    const lasts = ['home', 'other', 'blackwater'].filter((h) => c.houses[h]?.last)
      .map((h) => `${esc(hn[h] || houseName(h))}: ${esc(lastListedText(c.houses[h].last))}`);
    const since = c.since ? ` since ${new Date(c.since * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' })}` : '';
    el.innerHTML = lasts.length
      ? stateBlock('empty', 'Not listed at any auction house in the last 60 days', lasts.join('<br>'))
      : stateBlock('empty', `Never listed at an auction house${since}`, dr.data?.sources?.bop ? 'Binds when picked up: it can’t be sold at the auction house.' : '');
    $('#d-legend').innerHTML = '';
    return;
  }
  if (typeof LightweightCharts === 'undefined') {
    el.innerHTML = stateBlock('error', 'The chart library failed to load');
    return;
  }
  const unit = c.base === 'h' ? 3600 : 86400;
  const timeOf = (s) => { const t = (s * c.k + c.off) * unit; return c.base === 'h' ? tzShift(t) : t; };
  chart = LightweightCharts.createChart(el, {
    autoSize: true,
    layout: { background: { type: 'solid', color: '#0d0f13' }, textColor: '#8a909c', fontFamily: 'system-ui, sans-serif' },
    grid: { vertLines: { color: '#171b22' }, horzLines: { color: '#171b22' } },
    rightPriceScale: { borderColor: '#262b35', scaleMargins: { top: 0.08, bottom: 0.26 } },
    timeScale: { borderColor: '#262b35', timeVisible: c.base === 'h', secondsVisible: false },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  });
  const priceFormat = { type: 'custom', formatter: moneyText, minMove: 1 };
  const legend = [];
  const mainH = shown[0];
  const bars = c.houses[mainH].bars;
  const bySlot = new Map(bars.map((b) => [b[0], b]));
  // every slot from the first candle to the end: a gap keeps its place on the time axis
  const slots = [];
  for (let s = Math.min(...shown.map((h) => c.houses[h].bars[0][0])); s <= c.end; s++) slots.push(s);
  const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' }, color: '#2b3546', lastValueVisible: false, priceLineVisible: false });
  chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  const volMode = store('wowgold.vol') || 'sold';
  $$('#d-vol button').forEach((b) => b.classList.toggle('on', b.dataset.v === volMode));
  vol.setData(slots.map((s) => { const b = bySlot.get(s); return b ? { time: timeOf(s), value: volMode === 'sold' ? b[7] : Math.round(b[6]) } : { time: timeOf(s) }; }));
  legend.push(['#2b3546', volMode === 'sold' ? 'Units sold' : 'Units listed']);
  const main = chart.addCandlestickSeries({ upColor: '#22c55e', downColor: '#ef4444', borderVisible: false, wickUpColor: '#22c55e', wickDownColor: '#ef4444', priceFormat });
  main.setData(slots.map((s) => { const b = bySlot.get(s); return b ? { time: timeOf(s), open: b[1], high: b[2], low: b[3], close: b[4] } : { time: timeOf(s) }; }));
  legend.push(['#22c55e', `${hn[mainH] || houseName(mainH)} (candles)`]);
  // a stretch with no listing: a faint dotted line carrying the last close forward from the candle before it
  const carry = carryLine(slots, bySlot).map((v, i) => (v == null ? { time: timeOf(slots[i]) } : { time: timeOf(slots[i]), value: v }));
  if (carry.some((p) => p.value != null)) {
    chart.addLineSeries({ color: 'rgba(255,255,255,.35)', lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dotted, priceFormat, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false })
      .setData(carry);
    legend.push(['rgba(255,255,255,.35)', 'Not listed: last price carried']);
  }
  const median = dr.data.current?.hist_value ?? dr.data.stats?.median;
  if (median && mainH === dr.house) main.createPriceLine({ price: median, color: '#a3a3a3', lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dashed, axisLabelVisible: true, title: 'median' });
  if ($('#d-min').getAttribute('aria-pressed') === 'true') {
    chart.addLineSeries({ color: '#94a3b8', lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dotted, priceFormat, lastValueVisible: false, priceLineVisible: false })
      .setData(bars.filter((b) => b[5] > 0).map((b) => ({ time: timeOf(b[0]), value: b[5] })));
  }
  const paid = bars.filter((b) => b[7] > 0 && b[8] > 0).map((b) => ({ time: timeOf(b[0]), value: b[8] }));
  if (paid.length) {
    chart.addLineSeries({ color: '#34d399', lineWidth: 2, lineStyle: LightweightCharts.LineStyle.Dashed, priceFormat, lastValueVisible: false, priceLineVisible: false, pointMarkersVisible: true })
      .setData(paid);
    legend.push(['#34d399', 'Average price buyers paid']);
  }
  if ($('#d-ma').getAttribute('aria-pressed') === 'true') {
    const closes = bars.map((b) => ({ time: timeOf(b[0]), close: b[4] }));
    [[8, '#60a5fa', '8-candle average'], [24, '#c084fc', '24-candle average']].forEach(([n, color, label]) => {
      const data = sma(closes, n);
      if (data.length > 1) {
        chart.addLineSeries({ color, lineWidth: 1.5, priceFormat, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }).setData(data);
        legend.push([color, label]);
      }
    });
  }
  const HOUSE_COLOR = { home: '#fb923c', other: '#38bdf8', blackwater: '#f472b6' };
  if (state.status.profile.faction === 'alliance') { HOUSE_COLOR.home = '#38bdf8'; HOUSE_COLOR.other = '#fb923c'; }
  shown.slice(1).forEach((h) => {
    chart.addLineSeries({ color: HOUSE_COLOR[h], lineWidth: 1.5, priceFormat, lastValueVisible: false, priceLineVisible: false })
      .setData(c.houses[h].bars.map((b) => ({ time: timeOf(b[0]), value: b[4] })));
    legend.push([HOUSE_COLOR[h], `${hn[h] || houseName(h)} (close)`]);
  });
  // the window the addon shows; scroll left for the rest (14 days of hours, 400 days of days)
  const visible = (c.timeframes.find((t) => t.key === c.tf) || {}).shown || slots.length;
  chart.timeScale().setVisibleLogicalRange({ from: slots.length - visible - 0.5, to: slots.length - 0.5 }); // (fewer candles: room on the left)
  // hover: the candle under the mouse, like the addon's
  const others = new Map(shown.slice(1).map((h) => [h, new Map(c.houses[h].bars.map((b) => [timeOf(b[0]), b[4]]))]));
  const bt = new Map(bars.map((b) => [timeOf(b[0]), b]));
  chart.subscribeCrosshairMove((param) => {
    const b = param && param.time != null ? bt.get(param.time) : null;
    $('#d-hover').innerHTML = b ? candleText(c, b, [...others].filter(([, m]) => m.has(param.time)).map(([h, m]) => [hn[h] || houseName(h), m.get(param.time)])) : '';
  });
  $('#d-legend').innerHTML = legend.map(([col, l]) => `<span><i style="background:${col}"></i>${esc(l)}</span>`).join('');
}

// slots with no candle after one: the close carried forward (null elsewhere). A stretch starts at
// the candle before it, unless that candle sits right after another stretch (one line can't jump).
function carryLine(slots, bySlot) {
  const out = slots.map(() => null);
  let prev = null;
  slots.forEach((s, i) => {
    const b = bySlot.get(s);
    if (b) { prev = b; return; }
    if (!prev) return;
    out[i] = prev[4];
    if (i > 0 && bySlot.get(slots[i - 1]) && !(i > 1 && out[i - 2] != null)) out[i - 1] = prev[4];
  });
  return out;
}

// the hover line of one candle: its span, open and close, high and low, cheapest, sold, paid, listed
function candleText(c, b, others = []) {
  const parts = [`<b>${esc(candleSpan(c, b[0]))}</b>`, `Open / close ${money(b[1])} / ${money(b[4])}`, `High / low ${money(b[2])} / ${money(b[3])}`];
  if (b[5] > 0) parts.push(`Cheapest ${money(b[5])}`);
  parts.push(`Units sold ${num(b[7])}`);
  if (b[8] > 0) parts.push(`Buyers paid (avg) ${money(b[8])}`);
  if (b[6] > 0) parts.push(`Listed (avg) ${num(Math.round(b[6]))}`);
  others.forEach(([name, v]) => parts.push(`${esc(name)} close ${money(v)}`));
  return parts.join(' · ');
}

// a candle's time span in its timeframe's terms ("3 Dec 14:00–17:00", "3–5 Dec", "week of 3 Dec")
function candleSpan(c, s) {
  const unit = c.base === 'h' ? 3600 : 86400;
  const t = (s * c.k + c.off) * unit;
  const day = (x) => new Date(x * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', timeZone: 'UTC' });
  if (c.base === 'h') return `${fmtWhen(t)}–${fmtTime(t + c.k * 3600)}`;
  if (c.k === 1) return day(t);
  if (c.k === 7) return `week of ${day(t)}`;
  return `${day(t)} – ${day(t + (c.k - 1) * 86400)}`;
}

function renderBookFor(d, house) {
  const dr = state.drawer;
  const hn = d.house_names || {};
  $('#d-book-house').innerHTML = (dr ? dr.houses : [house]).map((h) => `<button type="button" data-v="${h}" class="${h === house ? 'on' : ''}">${houseSwatch(h)}${esc(hn[h] || houseName(h))}</button>`).join('');
  const c = d.compare?.[house];
  if (!c) { $('#d-book-ts').textContent = 'cheapest 25 prices'; renderBook(d.order_book, d.book_total); return; }
  $('#d-book-ts').textContent = c.listings_ts ? `cheapest 25 prices, snapshot of ${fmtWhen(c.listings_ts)}` : 'cheapest 25 prices';
  renderBook(c.book, c.book_total);
}

function renderWhere(d) {
  const w = d.sell_where, el = $('#d-where-body');
  $('#d-where').hidden = !w;
  if (!w) return;
  el.className = `d-where ${w.tone || ''}`;
  const hn = d.house_names || {};
  const row = (label, x) => !x ? '' : `<tr><td>${esc(label)}</td><td>${x.price ? money(x.price) : '—'}</td><td>${x.sold_per_day != null ? perDay(x.sold_per_day) : '<span class="muted">not watched yet</span>'}</td><td class="minor">${x.sales != null ? num(x.sales) : '—'}</td><td class="minor">${x.expected_sold != null ? `${Math.round(100 * (x.sell_through || 0))}%` : '—'}</td><td>${x.value != null ? money(x.value) : '—'}</td><td class="minor">${num(x.listed || 0)}</td></tr>`;
  const o = w.other;
  const otherNote = o && (o.price || o.sold_per_day) ? infoButton(`${hn.other || 'Other faction'}`, `<p>${esc(hn.other || 'Other faction')}: ${o.price ? money(o.price) : 'not listed'}${o.sold_per_day ? `, ${perDay(o.sold_per_day)} sold a day` : ''}. Blackwater buyers are mostly the other faction, so its prices cap what Blackwater pays. Shown for comparison only.</p>`) : '';
  el.innerHTML = `${w.units > 1 ? `<b>Your ${num(w.units)}:</b> ` : ''}${esc(w.verdict)} ${otherNote}
    <table><thead><tr><th></th><th title="What it sells for within a day: what buyers paid, following the price trend, just under the competition">Sells for</th><th>Sold / day</th><th class="minor" title="Hours with sales in the date range">Sales seen</th><th class="minor" title="Chance a posting sells within ${w.hours}h (cautious sales rate, cheaper listings go first)">Sells in ${w.hours}h</th><th title="Expected net within ${w.hours}h after the cut and lost deposits">Expected</th><th class="minor">Listed now</th></tr></thead>
    <tbody>${row(hn.home || 'Your faction', w.home)}${row(hn.blackwater || 'Blackwater', w.blackwater)}</tbody></table>`;
}

// the drawer's top, in the order of the addon's item view: the item's facts on one line, then a
// line a house (value, cheapest, buyers paid, sold a day, listed), then how sure the numbers are
const BIND_TEXT = { ON_ACQUIRE: 'binds when picked up', ON_EQUIP: 'binds when equipped', ON_USE: 'binds when used', TO_BNETACCOUNT: 'binds to your account' };
const grey = (s) => `<span class="muted">${s}</span>`;

function itemFactsLine(d) {
  const it = d.item || {};
  const parts = [];
  if (it.quality) parts.push(`<span class="q-${esc(it.quality)}">${esc(it.quality[0] + it.quality.slice(1).toLowerCase())}</span>`);
  if (it.item_class) parts.push(grey(esc(it.item_subclass && it.item_subclass !== it.item_class ? `${it.item_class}, ${it.item_subclass}` : it.item_class)));
  if (it.level) parts.push(`${grey('item level')} ${it.level}`);
  if (BIND_TEXT[it.binding]) parts.push(grey(BIND_TEXT[it.binding]));
  if (it.stackable) parts.push(grey('stacks'));
  if (it.sell_price) parts.push(`${grey('a merchant pays')} ${money(it.sell_price)}`);
  else if (it.sell_price === 0) parts.push(grey('no merchant buys it'));
  if (d.variant) parts.push(grey(`variant ${esc(d.key.split(':').slice(1).join(':'))}`));
  parts.push(grey(`item ${esc(it.id)}`));
  return parts.join(grey(' · '));
}

function renderLines(d) {
  const dr = state.drawer, hn = d.house_names || {};
  const lines = ['home', 'other', 'blackwater'].filter((h) => d.compare?.[h]).map((h) => {
    const c = d.compare[h].current || {};
    const name = `${houseSwatch(h)}<b>${esc(hn[h] || houseName(h))}</b>`;
    const tip = [hn[h] || houseName(h)];
    let parts;
    if (c.price != null || c.min_price != null || c.qty) {
      parts = [`${grey('value')} ${money(c.price)}`, `${grey('cheapest')} ${money(c.min_price)}`];
      if (c.sold_price) parts.push(`${grey('buyers paid')} ${money(c.sold_price)}`);
      parts.push(c.sold_per_day ? `${perDay(c.sold_per_day)} ${grey('sold a day')}` : grey(c.exposure_h ? `no sales in ${Math.round(c.exposure_h)}h` : 'no sales seen'));
      if (c.qty) parts.push(`${num(c.qty)} ${grey('listed')}`);
      if (c.listings) tip.push(`${c.listings} prices listed`);
      if (h === dr?.house && d.current?.recent_sold) tip.push(`Buyers paid in the last 24 hours: ${moneyText(d.current.recent_sold)}`);
      if (c.exposure_h) tip.push(`Watched for ${Math.round(c.exposure_h)} hours`);
    } else {
      const last = dr?.chart?.houses?.[h]?.last;
      parts = [grey(last ? `not listed now; ${esc(lastListedText(last))}` : 'not listed now')];
    }
    return `<div class="d-line${h === dr?.house ? ' main' : ''}" title="${esc(tip.join('\n'))}">${name} ${parts.join(grey(' · '))}</div>`;
  });
  const ev = d.current?.evidence, here = esc(hn[dr?.house] || houseName(dr?.house || 'home'));
  const sure = ev === 'sold' ? `<span class="up">Proven</span>${grey(`: sales seen at ${here}`)}`
    : ev === 'no-sales' ? `<span class="down">Nobody bought it</span>${grey(' at the prices listed')}`
      : d.current?.price != null ? `<span class="caution">Unproven</span>${grey(': priced from what sellers ask')}` : '';
  if (sure) lines.push(`<div class="d-line" title="Proven: the app saw units bought (not cancelled) between its hourly snapshots.&#10;Unproven: priced from what sellers ask; nobody may buy at that price.">${sure}</div>`);
  $('#d-lines').innerHTML = lines.join('');
}

// a row of the drawer's sections (Sources, Used in, Drops in): the name left, one number right, at most
// one tag, more on hover (tip: plain text, its lines joined by line breaks)
function sectionRow(left, right, tip, tag = '') {
  return `<div class="row-item"${tip ? ` title="${esc(tip)}"` : ''}><div class="row-main"><span>${left}</span></div>${tag}<span class="row-num">${right}</span></div>`;
}
// "+3 more" under a long list (Used in, Drops in): a click shows them all, for this item (act: the
// drawer's "more", or "drill-more" in a row's drill-down)
function moreRow(all, shown, what, key, act = 'more') {
  return `<div class="row-item more"><button type="button" class="btn ghost small" data-act="${act}" data-arg="${esc(key)}" title="Show all ${all} ${esc(what)}">+${all - shown} more</button></div>`;
}

// the item's own text under its lines (Item descriptions): the game's words (gold flavor, green Use: and
// Equip: lines), else Blizzard's, else a line of plain facts (grey); three lines, the rest on hover
function descriptionHtml(x) {
  if (!x || !(x.lines || []).length) return '';
  const facts = x.kind === 'facts';
  const shown = x.lines.slice(0, 3).map((l) => `<div class="${facts ? 'muted' : /^"/.test(l) ? 'flavor' : 'spell'}">${esc(l)}</div>`);
  if (x.lines.length > 3) shown.push(`<div class="muted small">+${x.lines.length - 3} more lines (hover)</div>`);
  if (x.note) shown.push(`<div class="muted small">${esc(x.note)}</div>`);
  return `<div title="${esc(x.lines.join('\n'))}">${shown.join('')}</div>`;
}
function renderDescription(d) { $('#d-desc').innerHTML = descriptionHtml(d.description); }

// Used in: the recipes it goes into, yours first. A row shows all of it (the approved exception to one
// number): the item made, the profession, the skill ("~": estimated) and where to learn the recipe, and
// how many a craft takes; hover: the other materials and Crafting's expected profit; click: the item
// it makes (an enchant makes none). The addon's ns.UsedIn rows, word for word
function renderUsedIn(d) {
  const sec = $('#d-usedin-sec');
  if (!d.used_in) { sec.hidden = true; return; }
  sec.hidden = false;
  $('#d-usedin').innerHTML = usedInHtml(d, state.drawer?.more?.usedin);
}
function usedInHtml(d, more, act) {
  const all = d.used_in;
  const n = more ? all.length : Math.min(all.length, d.used_in_shown || 5);
  const rows = all.slice(0, n).map((r) => {
    const skill = r.skill_text ? ` ${r.skill_text}` : '';
    const tip = [r.name, `${r.profession}${skill ? `, skill${skill}` : ''}${r.mine ? '' : ': not one of your professions'}`, `Learn it: ${r.where}`];
    if (r.others.length) tip.push(`Also needs ${r.others.map((o) => `${o.qty} ${o.name}`).join(', ')}`);
    if (r.out_qty !== 1) tip.push(`Makes ${r.out_qty} a craft`);
    if (r.expected != null) tip.push(`Crafting's expected profit: ${moneyText(r.expected)}`);
    const name = r.item_id ? `<span class="item" data-item="${esc(r.item_id)}">${esc(r.name)}</span>` : esc(r.name);
    return sectionRow(`${name} ${grey(esc(`${r.profession}${skill}  ${r.where}`))}`, `x${r.qty}`, tip.join('\n'));
  });
  if (n < all.length) rows.push(moreRow(all.length, n, 'recipes', 'usedin', act));
  return rows.join('') || '<p class="muted small">Not a material in any recipe.</p>';
}

// Drops in: a row a zone (or a world or level-wide drop), its best chance and whether WoW: Forever's data
// verifies it; hover: the creatures (or nodes, pools, chests) there; click: its likeliest creature, or
// Gathering for nodes and fishing (the addon's ns.DropsIn rows)
function renderDropsIn(d) {
  const sec = $('#d-dropsin-sec');
  if (!d.drops_in) { sec.hidden = true; return; }
  sec.hidden = false;
  $('#d-dropsin').innerHTML = dropsInHtml(d, state.drawer?.more?.dropsin);
}
function dropsInHtml(d, more, act) {
  const all = d.drops_in;
  const n = more ? all.length : Math.min(all.length, d.used_in_shown || 5);
  const rows = all.slice(0, n).map((r) => {
    let name = esc(r.name);
    if (r.npc && ['zone', 'dungeon', 'level'].includes(r.kind)) name = `<span class="item" data-creature="${esc(r.npc)}">${name}</span>`;
    else if (['mining', 'herbalism', 'fishing'].includes(r.kind)) name = `<span class="item" data-act="go" data-arg="gathering">${name}</span>`;
    const tag = r.tag ? badge(r.verified ? 'kind' : 'unproven', esc(r.tag)) : '';
    return sectionRow(name, r.chance_text || '', (r.tip || []).join('\n'), tag);
  });
  if (n < all.length) rows.push(moreRow(all.length, n, 'places', 'dropsin', act));
  return rows.join('') || '<p class="muted small">It drops nowhere the app knows of.</p>';
}

// a row's drill-down that shows an item shows the item's own too, as its item view does: its text, Used
// in and Drops in, the drawer's fields (/api/item part=own: those alone, not its prices) drawn by the
// drawer's renderers under its headings, each off with its switch. Fetched when the row opens, kept a
// few minutes; "+N more" shows a list in full there
const DRILL_KEEP_MS = 5 * 60 * 1000;
// (key -> { data, at, more })
const drillItems = new Map();
function drillItemHtml(x) {
  const d = x.data;
  const sec = (id, html) => `<section class="d-section">${$(`#${id} .section-head`)?.outerHTML || ''}<div class="d-sources">${html}</div></section>`;
  return `${d.description ? `<div class="d-desc">${descriptionHtml(d.description)}</div>` : ''}`
    + `${d.used_in ? sec('d-usedin-sec', usedInHtml(d, x.more.usedin, 'drill-more')) : ''}`
    + `${d.drops_in ? sec('d-dropsin-sec', dropsInHtml(d, x.more.dropsin, 'drill-more')) : ''}`;
}
async function fillDrillItems(root) {
  for (const box of root.querySelectorAll('.drill-item[data-drill-item]')) {
    const key = box.dataset.drillItem;
    let x = drillItems.get(key);
    if (!x || Date.now() - x.at > DRILL_KEEP_MS) {
      box.innerHTML = '<p class="muted small">Loading…</p>';
      try {
        const data = await api(`item?key=${encodeURIComponent(key)}&part=own`);
        x = { data, at: Date.now(), more: x?.more || {} };
        drillItems.set(key, x);
      } catch (e) {
        box.innerHTML = '';
        continue;
      }
    }
    box.innerHTML = drillItemHtml(x);
  }
}
// "+N more" in a row's drill-down: that list in full, there
function drillMore(btn) {
  const box = btn.closest('.drill-item');
  const x = box && drillItems.get(box.dataset.drillItem);
  if (!x) return;
  x.more[btn.dataset.arg] = true;
  box.innerHTML = drillItemHtml(x);
}

// Sources: where the item comes from, as rows (name left, number right, more on hover)
function renderSources(d) {
  const s = d.sources || {};
  const row = sectionRow;
  const chance = (x) => `${(x * 100).toFixed(x < 0.01 ? 2 : 1)}%`;
  const rows = [];
  if (s.vendor) rows.push(row(`${esc(s.vendor.name)} ${grey('sells it')}`, money(s.vendor.price), 'A merchant sells it for this'));
  if (s.craft) rows.push(row(`${esc(s.craft.profession)}${s.craft.skill ? ` ${s.craft.skill_exact === false ? '~' : ''}${s.craft.skill}` : ''} ${grey('crafts it')}`, money(s.craft.cost), 'What the materials cost now: yours first, then bought, from a merchant or crafted, the cheapest. ~ = skill estimated from game data'));
  // (the verified rates first: the app's dropped_by; where each chance comes from on hover, like the addon's)
  (s.drops || []).forEach((x) => rows.push(row(`<span class="item" data-creature="${esc(x.npc)}" data-creature-name="${esc(x.name)}">${esc(x.name)}</span> ${grey('drops it')}`, chance(x.chance), `${x.basis || ''} Click for its drops, spawns and more`)));
  if (s.world) rows.push(row(`World drop ${grey(`from creatures of level ${s.world} and up`)}`, '', 'A random drop from any creature of about this level'));
  (s.containers || []).forEach((x) => rows.push(row(`<span class="item" data-item="${esc(x.id)}">${esc(x.name)}</span> ${grey('holds it')}`, chance(x.chance), 'Chance an opened one has it. Click to open its view')));
  (s.quests || []).forEach((q) => rows.push(row(`${esc(q)} ${grey('quest reward')}`, '', '')));
  $('#d-sources').innerHTML = rows.join('') || `<p class="muted small">${s.bop ? 'Binds when picked up; no known source.' : 'No known source: not sold by merchants, crafted or dropped.'}</p>`;
}

function renderBook(book, total) {
  if (!book.length) { $('#d-book').innerHTML = '<p class="muted small">Not listed right now.</p>'; return; }
  const units = total?.units || book.reduce((a, [, q]) => a + q, 0);
  let cum = 0, cost = 0;
  const rows = book.map(([p, q]) => {
    cum += q;
    cost += p * q;
    return `<tr><td><span>${money(p)}</span></td><td class="num"><span>${num(q)}</span></td><td class="num"><div class="depth" style="width:${(100 * cum) / units}%"></div><span>${num(cum)}</span></td><td class="num"><span>${money(cost)}</span></td></tr>`;
  }).join('');
  const note = total && total.levels > book.length ? `<p class="muted small">Cheapest ${book.length} of ${num(total.levels)} price levels; depth bars are a share of all ${num(units)} units listed.</p>` : '';
  $('#d-book').innerHTML = `<table class="book"><thead><tr><th>Price</th><th class="num">Qty</th><th class="num">Cumulative</th><th class="num" title="Cost to buy everything up to this price">Cost to here</th></tr></thead><tbody>${rows}</tbody></table>${note}`;
}

const ALERT_LABEL = { below: 'Cheapest at or below', above: 'Market value at or above', buy_signal: 'A buy pattern appears', supply_below: 'Listed units at or below' };
function renderItemAlerts() {
  const dr = state.drawer;
  if (!dr) return;
  const mine = (state.status.profile.alerts || []).filter((a) => a.key === dr.key && a.house === dr.house);
  $('#d-alert-list').innerHTML = mine.length
    ? mine.map((a) => `<div class="row-item">${icon('alert')}<div class="row-main"><span>When ${alertText(a).replace(/^./, (m) => m.toLowerCase())}</span></div><div class="row-actions">${iconButton('remove', 'Remove alert', `data-alert-id="${esc(a.id)}"`)}</div></div>`).join('')
    : `<p class="muted small">No alerts for this item on ${esc(houseName(dr.house))}.</p>`;
  alertPlaceholder();
}
async function addAlert() {
  const dr = state.drawer;
  if (!dr || !dr.data) return;
  const kind = $('#d-alert-kind').value;
  const raw = $('#d-alert-value').value;
  let value = 0;
  const msg = $('#d-alert-msg');
  msg.innerHTML = '';
  if (kind === 'below' || kind === 'above') {
    value = parseMoney(raw);
    if (!(value > 0)) { msg.innerHTML = '<span class="error">Enter a price, like 5s or 1g 20s.</span>'; $('#d-alert-value').focus(); return; }
  } else if (kind === 'supply_below') {
    value = Number(raw);
    if (!(value > 0) || !Number.isInteger(value)) { msg.innerHTML = '<span class="error">Enter a number of units, like 20.</span>'; $('#d-alert-value').focus(); return; }
  }
  // browsers only allow this prompt directly inside the click, so ask before any await
  if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission();
  let r;
  try {
    r = await api('alerts', { action: 'add', alert: { key: dr.key, house: dr.house, kind, value, name: dr.data.item.name } });
  } catch (e) { msg.innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
  state.status.profile = r.profile;
  $('#d-alert-value').value = '';
  msg.innerHTML = '<span class="ok">Alert added.</span>';
  renderItemAlerts();
  renderAlerts(state.status.alerts || []);
}

/* ---------- polling ---------- */
let pollTimer = null, wasRunning = false, dataStamp = null;
function stampOf(st) {
  // changes whenever new auction data or a finished job could change what the tabs show
  return st ? [st.houses.home.last_ts, st.houses.blackwater.last_ts, st.job.finished_at, st.items_cached].join('|') : null;
}
async function poll(soon = false) {
  clearTimeout(pollTimer);
  if (!soon) {
    try { await loadStatus(); } catch (e) { if (!e.login) serverLost(); }
  }
  const running = state.status?.job.running;
  const stamp = stampOf(state.status);
  if ((wasRunning && !running) || (dataStamp && stamp !== dataStamp && !running)) {
    state.data = {};
    loadTab();
  }
  if (!running) dataStamp = stamp;
  wasRunning = running;
  pollTimer = setTimeout(poll, soon ? 500 : running ? 1500 : 15000);
}

// the app stopped answering: after two missed polls in a row (one can be a restart), say so instead
// of leaving the header's "Prices from 5 min ago" frozen. The next answer puts everything back.
function serverLost() {
  state.pollFails = (state.pollFails || 0) + 1;
  if (state.pollFails < 2) return;
  const at = state.heardAt ? new Date(state.heardAt).toLocaleTimeString([], { timeStyle: 'short' }) : null;
  const heard = $('#data-heard');
  heard.textContent = at ? `Last heard from the app at ${at}` : "Can't reach the app";
  heard.hidden = false;
  const what = state.status?.remote_session ? 'Check that your PC is on.' : 'Start it with WoWGold.sh / WoWGold.bat.';
  $('#warnings').innerHTML = stateBlock('error', "Can't reach WoW Gold Finder", `The app on your PC isn't answering (stopped, restarting, or the PC is asleep).${at ? ` Showing what loaded at ${at}.` : ''} ${what}`, { act: 'retry', label: 'Try again' }, { inline: true });
}

/* ---------- wiring ---------- */
function wire() {
  // kit: info buttons get their icon, [data-icon] buttons theirs
  $$('button.info').forEach((b) => { if (!b.innerHTML.trim()) b.innerHTML = icon('info'); });
  $$('[data-icon]').forEach((el) => el.insertAdjacentHTML('afterbegin', icon(el.dataset.icon)));
  // info popups open under the button that opened them (popover alone centres them)
  let invoker = null;
  document.addEventListener('click', (e) => { const b = e.target.closest('[popovertarget]'); if (b) invoker = b; }, true);
  document.addEventListener('toggle', (e) => {
    const pop = e.target;
    if (!pop.matches?.('.info-pop') || e.newState !== 'open') return;
    const btn = invoker && invoker.getAttribute('popovertarget') === pop.id ? invoker : document.querySelector(`[popovertarget="${pop.id}"]`);
    if (!btn) return;
    const r = btn.getBoundingClientRect(), w = Math.min(pop.classList.contains('wide') ? 520 : 360, innerWidth - 16);
    Object.assign(pop.style, { position: 'fixed', margin: '0', width: `${w}px`, left: `${Math.max(8, Math.min(r.left, innerWidth - w - 8))}px`, top: `${Math.min(r.bottom + 6, innerHeight - 80)}px`, maxHeight: `${innerHeight - Math.min(r.bottom + 6, innerHeight - 80) - 8}px`, overflow: 'auto' });
  }, true);

  $('#tabs').onclick = (e) => { const b = e.target.closest('button[data-tab]'); if (b) showTab(b.dataset.tab); };
  $('#tab-more').onclick = toggleMoreMenu;
  $('#more-menu').onclick = (e) => { const b = e.target.closest('[data-tab-go]'); if (b) showTab(b.dataset.tabGo); };
  let searchTimer, ownTimer;
  $('#own-search').oninput = () => { clearTimeout(ownTimer); ownTimer = setTimeout(searchOwnMaterial, 300); };
  $$('.filter[data-filter]').forEach((inp) => {
    inp.oninput = () => {
      const name = inp.dataset.filter;
      state.filters[name] = inp.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadTab, name === 'market' ? 300 : 0); // market searches the server
    };
  });
  $$('.seg[data-opt]').forEach((seg) => {
    seg.onclick = (e) => { const b = e.target.closest('button'); if (b) setOpt(seg.dataset.opt, b.dataset.v); };
  });
  $$('.seg[data-house]').forEach((seg) => {
    seg.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      state.house[seg.dataset.house] = b.dataset.v;
      $$('button', seg).forEach((x) => x.classList.toggle('on', x === b));
      loadTab();
    };
  });
  $('#btn-party-add').onclick = addPartyMember;
  let bTimer = null;
  ['#bq', '#blo', '#bhi', '#brank', '#btype', '#bzone', '#bsort', '#blevel'].forEach((id) => {
    $(id).addEventListener(id === '#bq' ? 'input' : 'change', () => { clearTimeout(bTimer); bTimer = setTimeout(() => loadTab(), id === '#bq' ? 300 : 0); });
  });
  $('#bdrops').onclick = () => { const b = $('#bdrops'); b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true')); loadTab(); };
  $('#farm-level').addEventListener('change', () => loadTab());
  $('#mkt-thin').onclick = () => { state.marketThin = !state.marketThin; loadTab(); };
  $('#login-form').onsubmit = submitLogin;
  $('#f-remote').onchange = () => remoteAction('enable', { on: $('#f-remote').checked });
  $('#btn-remote-password').onclick = () => remoteAction('password', { password: $('#remote-password').value });
  $('#btn-remote-signout').onclick = () => { if (confirm('Sign out every phone? Each one needs the password again.')) remoteAction('signout'); };
  $('#btn-logout').onclick = async () => { try { await api('logout', {}); } catch { /* ignore */ } location.reload(); };
  $('#btn-addon-install').onclick = () => addonAction('install');
  $('#btn-addon-sync').onclick = () => addonAction('sync');
  $('#btn-addon-remove').onclick = () => addonAction('uninstall');
  $('#btn-addon-path').onclick = () => addonAction('path', { path: $('#addon-path').value.trim() });
  $('#f-addon-gold').onchange = () => addonAction('sync_gold', { on: $('#f-addon-gold').checked });
  document.addEventListener('click', (e) => {
    const app = e.target.closest('[data-app]');
    if (app) { appAction(app.dataset.app); return; }
    const act = e.target.closest('[data-act]');
    if (act && act.dataset.act === 'dismiss') { act.closest('.state')?.remove(); return; }
    if (act && act.dataset.act === 'drill-more') { drillMore(act); return; }
    if (act) { doAct(act.dataset.act, act.dataset.arg); return; }
    if (e.target.closest('[data-unproven]')) { toggleUnproven(); return; }
    const del = e.target.closest('[data-alert-id]');
    if (del) { removeAlert(del.dataset.alertId); return; }
    const tr = e.target.closest('[data-track]');
    if (tr) { trackCreature(tr.dataset.track, tr.dataset.trackName, tr); return; }
    const cr = e.target.closest('[data-creature]');
    if (cr) { openCreature(Number(cr.dataset.creature), cr.dataset.creatureName); return; }
    const star = e.target.closest('[data-star]');
    if (star) { toggleStar(star.dataset.star); return; }
    const it = e.target.closest('[data-item]');
    if (it) { openItem(it.dataset.item, it.dataset.house || 'home'); return; }
    const title = e.target.closest('.state.inline .state-title');
    if (title) title.closest('.state').classList.toggle('open');
    if (!e.target.closest('#tab-more, #more-menu')) $('#more-menu').hidden = true;
    if (!e.target.closest('#date-panel, #date-btn, #date-preset')) $('#date-panel').hidden = true;
    if (!e.target.closest('#alerts-panel, #btn-bell, [popover]')) $('#alerts-panel').hidden = true;
  });
  $('#trends-pattern').onchange = (e) => { if (e.target.closest('[data-trends-sig]')) { state.signalFilter = e.target.value; loadTab(); } };
  $('#market-chips').onclick = (e) => {
    const b = e.target.closest('[data-mkt]'); if (!b) return;
    state.marketFilter = b.dataset.mkt; state.sort.market = { k: '__server', asc: true }; loadTab();
  };
  $('#mkt-pattern').onchange = (e) => { if (e.target.closest('[data-mkt-sig]')) { state.marketSignal = e.target.value; loadTab(); } };
  $('#btn-refresh').onclick = refreshNow;
  $('#btn-bell').onclick = () => { $('#alerts-panel').hidden = !$('#alerts-panel').hidden; };
  $('#btn-alerts-close').onclick = () => { $('#alerts-panel').hidden = true; };
  $('#btn-alerts-read').onclick = async () => { await api('alerts', { action: 'seen' }); await loadStatus(); };
  $('#d-alert-add').onclick = addAlert;
  $('#d-alert-value').onkeydown = (e) => { if (e.key === 'Enter') addAlert(); };
  $('#d-alert-kind').onchange = () => { $('#d-alert-msg').innerHTML = ''; alertPlaceholder(); };
  $('#d-alert-jump').onclick = () => { $('#d-alerts').scrollIntoView({ block: 'start', behavior: 'smooth' }); $('#d-alert-value').focus(); };
  $('#btn-refresh2').onclick = refreshNow;
  $('#btn-update-check').onclick = checkUpdate;
  $('#btn-update-install').onclick = installUpdate;
  $('#update-pill').onclick = () => { showTab('setup'); $('#update-card').scrollIntoView({ block: 'center' }); };
  $('#btn-resync').onclick = async () => { try { await api('resync', {}); poll(true); } catch (e) { alertMsg(e); } };
  $('#profile-form').onsubmit = saveProfile;
  // each tab's own settings: saved at once
  document.addEventListener('change', (e) => {
    const sel = e.target.closest('[data-setting]');
    if (sel) {
      const key = sel.dataset.setting, kind = settingKind(key);
      saveTabSetting({ [key]: typeof kind[1][0] === 'number' ? Number(sel.value) : sel.value });
      return;
    }
    if (e.target.closest('[data-spend]')) saveTabSetting({ gold: Math.max(0, Number(e.target.value || 0)) });
  });
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-setting-toggle]');
    if (t) saveTabSetting({ [t.dataset.settingToggle]: t.getAttribute('aria-pressed') !== 'true' });
  });
  $('#profile-form').addEventListener('input', (e) => { if (!e.target.closest('[data-instant], #own-search')) markDirty(true); });
  $('#profile-form').addEventListener('change', (e) => { if (!e.target.closest('[data-instant], #own-search')) markDirty(true); });
  $('#btn-add-prof').onclick = () => { addProfRow(state.status.professions[0]?.id, 1); markDirty(true); };
  $('#btn-import').onclick = importCharacter;
  $('#cred-form').onsubmit = saveCredentials;
  $('#f-region').onchange = saveRegion;
  $$('[data-global]').forEach((el) => { el.onchange = () => saveGlobalSetting(el); });
  $('#f-bg').onchange = toggleBackground;
  $('#f-feed').onchange = toggleFeed;

  $('#d-close').onclick = closeDrawer;
  $('#c-close').onclick = closeCreature;
  $('#drawer-backdrop').onclick = () => { closeDrawer(); closeCreature(); };
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || document.querySelector('.info-pop:popover-open')) return;
    if (state.drawer) closeDrawer(); else if (state.creature) closeCreature();
  });
  $('#d-star').onclick = () => state.drawer && toggleStar(state.drawer.key);
  $('#d-interval').onclick = (e) => { const b = e.target.closest('button'); if (b) pickTimeframe(b.dataset.v); };
  $('#d-houses').onclick = (e) => { const b = e.target.closest('[data-dhouse]'); if (b) toggleDrawerHouse(b.dataset.dhouse); };
  $('#d-book-house').onclick = (e) => {
    const b = e.target.closest('button'); if (!b || !state.drawer?.data) return;
    state.drawer.bookHouse = b.dataset.v; renderBookFor(state.drawer.data, b.dataset.v);
  };
  ['#d-ma', '#d-min'].forEach((s) => {
    $(s).onclick = () => { $(s).setAttribute('aria-pressed', String($(s).getAttribute('aria-pressed') !== 'true')); store('wowgold.line' + s, $(s).getAttribute('aria-pressed')); if (state.drawer) renderChart(); };
    if (store('wowgold.line' + s) === 'false') $(s).setAttribute('aria-pressed', 'false');
  });
  $('#d-vol').onclick = (e) => { const b = e.target.closest('button'); if (b) { store('wowgold.vol', b.dataset.v); renderChart(); } };
  $('#date-btn').onclick = () => { $('#date-panel').hidden = !$('#date-panel').hidden; };
  $$('.date-preset').forEach((seg) => {
    seg.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.v === 'custom') {
        $('#date-panel').hidden = false;
        $('#date-custom').hidden = false;
        const dr = state.dataRange || {};
        $('#date-from').value = toLocalInput(dr.filter?.from || dr.from);
        $('#date-to').value = toLocalInput(dr.filter?.to || dr.to);
        return;
      }
      $('#date-panel').hidden = true;
      setDateRange({ preset: b.dataset.v });
    };
  });
  $('#date-apply').onclick = () => {
    const f = $('#date-from').value, t = $('#date-to').value;
    $('#date-panel').hidden = true;
    // the inputs stop at the minute: "to 16:04" includes the snapshot taken at 16:04:37
    setDateRange({ preset: 'custom', from: f ? Math.floor(new Date(f) / 1000) : null, to: t ? Math.floor(new Date(t) / 1000) + 59 : null });
  };
  $('#date-cancel').onclick = () => { $('#date-panel').hidden = true; $('#date-custom').hidden = true; };
  // the first-start setup: a pick re-draws its step, the buttons move between steps
  $('#first-setup').onclick = (e) => {
    const pick = e.target.closest('[data-pick] button');
    if (pick && state.setup) {
      const k = pick.parentElement.dataset.pick;
      state.setup[k] = k === 'ruleset' ? Number(pick.dataset.v) : pick.dataset.v;
      renderSetup();
      return;
    }
    const b = e.target.closest('[data-fs]');
    if (b && !b.disabled) setupAction(b.dataset.fs);
  };
}

async function appAction(action) {
  const msg = $('#app-msg');
  if (action === 'quit') {
    if (!confirm('Quit WoW Gold Finder? It stops collecting prices until you start it again (or until you next log in, if background collection is on).')) return;
    try { await api('app', { action }); } catch { /* it may already be gone */ }
    document.body.innerHTML = '<div class="state" style="padding-top:120px"><h2>WoW Gold Finder has stopped.</h2><p class="muted">Start it again with WoWGold.sh (Linux) or WoWGold.bat (Windows). If background collection is on, it also starts by itself next time you log in.</p></div>';
    return;
  }
  if (msg) msg.innerHTML = '<span class="spinner"></span> Restarting…';
  $('#warnings').insertAdjacentHTML('afterbegin', stateBlock('loading', 'Restarting the app…', '', null, { inline: true }));
  try { await api('app', { action }); } catch (e) { if (msg) msg.textContent = e.message; return; }
  await new Promise((r) => setTimeout(r, 1500));
  for (let i = 0; i < 60; i++) {
    try { const r = await fetch('/api/ping', { cache: 'no-store' }); if (r.ok) { location.reload(); return; } } catch { /* still starting */ }
    await new Promise((r) => setTimeout(r, 500));
  }
  if (msg) msg.textContent = 'The app did not come back. Start it with WoWGold.sh / WoWGold.bat.';
}

function alertMsg(e) {
  $('#warnings').insertAdjacentHTML('afterbegin', stateBlock('error', esc(e.message || e), '', null, { inline: true, close: 'dismiss' }));
}

async function refreshNow() {
  try { await api('refresh', {}); poll(true); } catch (e) { alertMsg(e); }
}

async function init() {
  state.showUnproven = store('wowgold.unproven') === '1';
  for (const k of ['deal', 'craftView', 'farmMode', 'planMode']) {
    const v = store('wowgold.opt.' + k);
    if (v) state.opts[k] = v;
  }
  wire();
  Object.entries(state.opts).forEach(([k, v]) => $$(`.seg[data-opt="${k}"] button`).forEach((x) => x.classList.toggle('on', x.dataset.v === v)));
  syncToggles();
  try {
    await loadStatus();
  } catch (e) {
    if (e.login) return;
    $('#warnings').innerHTML = stateBlock('error', "Can't reach WoW Gold Finder", "The app on your PC isn't answering (stopped, restarting, or the PC is asleep). Start it with WoWGold.sh / WoWGold.bat.", { act: 'reload-page', label: 'Try again' }, { inline: true });
    return;
  }
  const st = state.status;
  // URL hash: #market or #market/item:2840 (handy for bookmarks)
  const [hashTab, hashItem] = decodeURIComponent(location.hash.slice(1)).split('/item:');
  showTab(landingTab(st, hashTab));
  if (hashItem) openItem(hashItem);
  if (st.setup_needed) openSetup(); // a new profile: ruleset, faction, then the API key
  window.addEventListener('hashchange', () => {
    const [t, item] = decodeURIComponent(location.hash.slice(1)).split('/item:');
    if (t && t !== state.tab && (TABS.includes(t) || OLD_TABS[t])) showTab(t);
    if (item) openItem(item);
    else if (state.drawer) closeDrawer();
  });
  wasRunning = st.job.running;
  pollTimer = setTimeout(poll, wasRunning ? 1500 : 15000);
}


const icon = (name, cls = '') => `<svg class="i ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;

function iconButton(name, title, attrs = '', pressed = null) {
  return `<button type="button" class="icon-btn" title="${esc(title)}" aria-label="${esc(title)}"${pressed == null ? '' : ` aria-pressed="${pressed}"`} ${attrs}>${icon(name)}</button>`;
}

function badge(kind, text, title = '') {
  return `<span class="badge ${kind}"${title ? ` title="${esc(title)}"` : ''}>${text}</span>`;
}

let infoSeq = 0;

function infoButton(title, html) {
  const id = `pop-x${++infoSeq}`;
  return `<button type="button" class="info" popovertarget="${id}" aria-label="About: ${esc(title)}">${icon('info')}</button><div popover id="${id}" class="info-pop"><h4>${esc(title)}</h4>${html}</div>`;
}

const STATE_ICON = { setup: 'settings', empty: 'empty', filtered: 'search', stale: 'stale', partial: 'warning', error: 'error', live: 'live' };

function stateBlock(kind, title, body = '', action = null, opts = {}) {
  const ic = kind === 'loading' ? '<span class="spinner"></span>' : icon(opts.icon || STATE_ICON[kind] || 'info', opts.inline ? 'lg' : 'xl');
  const acts = (Array.isArray(action) ? action : action ? [action] : []).map((a) => `<button type="button" class="btn${a.primary ? ' primary' : ''}" data-act="${esc(a.act)}"${a.arg != null ? ` data-arg="${esc(a.arg)}"` : ''}>${a.icon ? icon(a.icon) : ''}${esc(a.label)}</button>`).join('');
  const details = opts.details ? `<details class="state-details"><summary>Details</summary>${opts.details}</details>` : '';
  const close = opts.close ? iconButton('close', 'Dismiss', `data-act="${esc(opts.close)}"`) : '';
  return `<div class="state ${kind}${opts.inline ? ' inline' : ''}" role="status">${ic}<div class="state-text"><strong class="state-title">${title}</strong>${body ? `<span class="state-body">${body}</span>` : ''}${details}</div>${acts ? `<div class="state-actions">${acts}</div>` : ''}${close}</div>`;
}

function facts(pairs) {
  return `<dl class="facts">${pairs.filter(Boolean).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
}

function houseSwatch(h) {
  if (h === 'blackwater') return '<i class="swatch blackwater"></i>';
  const horde = (state.status?.profile?.faction || 'horde') === 'horde';
  return `<i class="swatch ${(h === 'other' ? !horde : horde) ? 'horde' : 'alliance'}"></i>`;
}

const fmtTime = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

const PRESET_LABEL = { all: 'All dates', '24h': 'Last 24h', '3d': 'Last 3 days', '7d': 'Last 7 days', custom: 'Custom' };

function rangeDetails(dr) {
  if (!dr) return '<p>No auction data yet.</p>';
  const per = Object.entries(dr.houses || {}).filter(([, h]) => h.snapshots)
    .map(([k, h]) => `<li>${houseSwatch(k)}${esc(houseName(k))}: ${num(h.snapshots)} snapshots${h.from ? `, ${fmtWhen(h.from)} → ${fmtWhen(h.to)}` : ''}</li>`).join('');
  return `<p>Prices are pulled from the ${esc(dr.source || 'Blizzard auction house API')}, one snapshot an hour per auction house.</p>`
    + (per ? `<ul>${per}</ul>` : '<p>No snapshots in your date range.</p>')
    + (dr.newest ? `<p>Newest snapshot: ${fmtWhen(dr.newest)} (${ago(dr.newest)}). Prices count as live for 2 hours.</p>` : '')
    + (dr.shared ? `<p>Shared prices: last hour ${fmtTime(dr.shared)}. They fill the hours this PC missed.</p>` : '');
}

function rangeChip(dr) {
  const f = dr && dr.filter;
  if (!f || f.preset === 'all' || !dr.from || !dr.newest || !dr.to) return '';
  if (dr.newest - dr.to <= 7200) return '';
  return `${badge('warn', `Showing ${fmtDay(dr.from)} to ${fmtDay(dr.to)}, not today`, 'Your date range is on: every view uses only those snapshots.')} <button type="button" class="btn ghost small" data-act="all-dates">Show all dates</button>`;
}

// no key and no prices yet, with the shared prices on: what they are doing
function feedBanner(st) {
  const f = st.feed;
  if (st.has_credentials || !f || !f.on || f.covered === false) return null;
  const at = f.next_at ? fmtTime(f.next_at) : null;
  if (st.job && st.job.running) return { kind: 'loading', title: 'Downloading the past 7 days of prices', body: esc(st.job.message || '') };
  if (f.error) return { kind: 'stale', title: "Can't reach the shared prices", body: `Check your internet connection: the app tries again${at ? ` at ${at}` : ' soon'}.`, action: st.remote_session ? null : { act: 'refresh', label: 'Try again', icon: 'refresh' } };
  return { kind: 'loading', title: 'Getting the shared prices', body: `The app checks${at && f.checked_at ? ` again at ${at}` : ' in a moment'}.` };
}

function bannerFor(st, dr) {
  const remote = !!st.remote_session;
  const setup = remote ? null : { act: 'setup', label: 'Open Settings', icon: 'settings', primary: true };
  const shared = !st.has_credentials && st.feed && st.feed.on && st.feed.covered !== false;
  if (!dr || !dr.newest) {
    if (st.houses && shared) return feedBanner(st);
    if (st.houses && !st.has_credentials) return { kind: 'setup', title: 'Add your Blizzard API key', body: `The app needs it to download auction snapshots (about 2 minutes to set up).${remote ? ' Add it in Settings on your PC.' : ''}`, action: setup };
    if (st.job && st.job.running) return { kind: 'loading', title: 'Downloading the first auction snapshot', body: `${esc(st.job.message || '')} The first one takes a few minutes.` };
    return null;
  }
  if (dr.live) {
    if (!st.has_credentials && !dr.shared) return { kind: 'setup', title: 'Add your Blizzard API key', body: `These prices come with the app and stop at ${fmtWhen(dr.newest)}: the app needs a key to download newer snapshots (about 2 minutes to set up).${remote ? ' Add it in Settings on your PC.' : ''}`, action: setup };
    return state.liveAgain ? { kind: 'live', title: 'Live again', body: `Prices are current: newest snapshot ${ago(dr.newest)}.`, close: 'live-ok' } : null;
  }
  // the dates are in the data bar above: the banner says why, in a few words
  const span = dr.from ? '' : 'Your date range has no snapshots in it.';
  if (shared) {
    const f = st.feed, at = f.next_at ? fmtTime(f.next_at) : null;
    const title = `Not live: newest snapshot ${fmtWhen(dr.newest)} (${ago(dr.newest)})`;
    if (st.job && st.job.running) return { kind: 'loading', title, body: `${span} Catching up now: ${esc(st.job.message || 'downloading')}.`.trim() };
    if (f.error) return { kind: 'stale', title, body: `${span} Can't reach the shared prices; the app tries again${at ? ` at ${at}` : ' soon'}.`.trim() };
    return { kind: 'stale', title, body: `${span} The shared prices have no newer hour yet; the app checks again${at ? ` at ${at}` : ' soon'}.`.trim() };
  }
  if (!st.has_credentials) {
    return { kind: 'setup', title: 'Prices from the snapshot that came with the app', body: `${dr.from ? `From ${fmtDay(dr.from)} to ${fmtDay(dr.to)}, not today.` : 'Your date range has no snapshots in it.'} ${remote ? 'Add your API key in Settings on your PC for current prices.' : 'Add your API key for current prices.'}`, action: setup };
  }
  const title = `Not live: newest snapshot ${fmtWhen(dr.newest)} (${ago(dr.newest)})`;
  const at = st.next_check_at ? fmtTime(st.next_check_at) : null;
  const errs = st.download_errors || [];
  if (st.job && st.job.running) return { kind: 'loading', title, body: `${span} Catching up now: ${esc(st.job.message || 'downloading')}.`.trim() };
  if (errs.length || (st.job && st.job.error)) {
    const list = errs.map((e) => `<li><b>${esc(e.house)}</b>${e.feed && e.feed !== 'auctions' ? ` (${esc(e.feed)})` : ''}: ${esc(e.error)}${e.at ? ` <span class="muted">${ago(e.at)}</span>` : ''}</li>`).join('');
    return { kind: 'stale', title, body: `${span} Downloads from Blizzard are failing.`.trim(), details: `<ul>${list}${st.job && st.job.error ? `<li>${esc(st.job.error)}</li>` : ''}</ul>` };
  }
  const checkedSince = st.last_refresh && st.last_refresh > dr.newest + 600;
  if (!checkedSince && st.background && st.background.supported && !st.background.enabled) {
    return { kind: 'stale', title, body: `${span} Prices are only collected while the app runs: leave it open, or turn on background collection.`.trim(), action: setup };
  }
  return { kind: 'stale', title, body: `${span} Blizzard hasn't published a newer snapshot; the app checks again${at ? ` at ${at}` : ' soon'}.`.trim() };
}

function renderBanners() {
  const st = state.status || {}, dr = state.dataRange;
  if (dr && dr.newest && !dr.live) store('wowgold.wasStale', '1');
  else if (dr && dr.live && store('wowgold.wasStale') === '1') { store('wowgold.wasStale', '0'); state.liveAgain = true; }
  const b = bannerFor(st, dr);
  const el = $('#stale-banner');
  el.hidden = !b;
  el.innerHTML = b ? stateBlock(b.kind, b.title, b.body, b.action, { inline: true, details: b.details, close: b.close }) : '';
}

const AUCTION_TABS = ['plan', 'deals', 'crafting', 'gathering', 'market', 'patterns'];

function tabBlocked(tab) {
  if (!AUCTION_TABS.includes(tab) || !state.status) return null;
  const nd = noData();
  if (nd) return nd;
  const dr = state.dataRange;
  if (dr && !dr.from && dr.newest) {
    return stateBlock('filtered', `Nothing ${esc(rangeSpan(dr.filter))}`, `Your date range has no snapshots in it. The newest snapshot is from ${fmtWhen(dr.newest)}.`,
      { act: 'all-dates', label: 'Show all dates', primary: true });
  }
  return null;
}

const likelyGone = (r, house = 'home') => { const p = stillListed(r, house); return p != null && p < 0.5; };

const TABS = ['plan', 'deals', 'crafting', 'gathering', 'farming', 'enemies', 'market', 'patterns', 'character', 'setup'];

const TAB_NAMES = { plan: 'Plan', deals: 'Deals', crafting: 'Crafting', gathering: 'Gathering', farming: 'Farming', enemies: 'Enemies', market: 'Market', patterns: 'Patterns', character: 'My Character', setup: 'Settings' };

const OLD_TABS = { flips: ['deals', 'flips'], arbitrage: ['deals', 'cross'], vendor: ['deals', 'vendor'], forever: ['deals', 'crates'], trends: ['patterns'], bestiary: ['enemies'] };

const PHONE_TABS = ['plan', 'deals', 'crafting', 'market'];

function toggleMoreMenu() {
  const menu = $('#more-menu');
  if (!menu.hidden) { menu.hidden = true; return; }
  menu.innerHTML = TABS.filter((t) => !PHONE_TABS.includes(t)).map((t) => `<button type="button" data-tab-go="${t}" class="${state.tab === t ? 'on' : ''}">${esc(TAB_NAMES[t])}</button>`).join('');
  const r = $('#tab-more').getBoundingClientRect();
  menu.style.top = `${r.bottom + 4}px`;
  menu.hidden = false;
}

const DEALS = {
  flips: { title: 'Flips', table: 'flips', house: true, unproven: true, icon: 'buy' },
  cross: { title: 'Cross-AH', table: 'arbitrage', unproven: true, icon: 'sync' },
  vendor: { title: 'Sell to a vendor', table: 'vendor', house: true, icon: 'vendor' },
  vendorbuy: { title: 'Buy from a vendor', table: 'vendorbuy', house: true, icon: 'vendor' },
  disenchant: { title: 'Disenchant', table: 'disenchant', unproven: true, icon: 'disenchant' },
  crates: { title: "Waylaid Crates → Merchant's Favor", table: 'crates', icon: 'quest' },
  writs: { title: "Craftsman's Writs", table: 'writs', icon: 'learn' },
};

function setOpt(opt, v, reload = true) {
  state.opts[opt] = v;
  store('wowgold.opt.' + opt, v);
  $$(`.seg[data-opt="${opt}"] button`).forEach((x) => x.classList.toggle('on', x.dataset.v === v));
  if (reload) loadTab();
}

function syncToggles() {
  $$('[data-unproven].toggle').forEach((b) => b.setAttribute('aria-pressed', String(state.showUnproven)));
}

function toggleUnproven() {
  state.showUnproven = !state.showUnproven;
  store('wowgold.unproven', state.showUnproven ? '1' : '0');
  syncToggles();
  loadTab();
}

function clearFilter(name) {
  state.filters[name] = '';
  $$(`.filter[data-filter="${name}"]`).forEach((i) => { i.value = ''; });
  loadTab();
}

function doAct(act, arg) {
  if (act === 'setup') showTab('setup');
  else if (act === 'tab') showTab(arg);
  else if (act === 'all-dates') setDateRange({ preset: 'all' });
  else if (act === 'unproven') toggleUnproven();
  else if (act === 'clear-filter') clearFilter(arg);
  else if (act === 'minimums-none') saveTabSetting({ [`${arg}_min_profit`]: 0, [`${arg}_min_roi`]: 0 });
  else if (act === 'clear-bestiary') {
    ['#bq', '#blo', '#bhi', '#brank', '#btype', '#bzone'].forEach((id) => { $(id).value = ''; });
    $('#bdrops').setAttribute('aria-pressed', 'false');
    loadTab();
  }
  else if (act === 'refresh') refreshNow();
  else if (act === 'retry') poll();
  else if (act === 'reload-tab') loadTab(true);
  else if (act === 'live-ok') { state.liveAgain = false; renderBanners(); }
  else if (act === 'restart') appAction('restart');
  else if (act === 'deal') { setOpt('deal', arg, false); showTab('deals'); }
  else if (act === 'reload-page') location.reload();
  else if (act === 'go') { closeDrawer(); showTab(arg); } // (from the item view: Drops in's nodes open Gathering)
  else if (act === 'more' && state.drawer?.data) { // "+N more" in the item view: all of that list
    state.drawer.more = { ...(state.drawer.more || {}), [arg]: true };
    if (arg === 'usedin') renderUsedIn(state.drawer.data); else renderDropsIn(state.drawer.data);
  }
}

function renderWarnings(st) {
  const out = [];
  if (st.version !== UI_VERSION) {
    out.push(stateBlock('setup', 'WoW Gold Finder was updated', "The copy that's running is older than this page. If Restart does nothing, close the app and start WoWGold.sh / WoWGold.bat again.", st.remote_session ? null : { act: 'restart', label: 'Restart now', icon: 'restart', primary: true }, { inline: true }));
  }
  // a failed job is part of the not-live banner while prices are old; otherwise it gets its own line
  if (st.job.error && !st.job.running && st.data_range && st.data_range.live) out.push(stateBlock('error', 'The last download failed', esc(st.job.error), null, { inline: true }));
  st.warnings.forEach((w) => out.push(stateBlock('partial', esc(w), '', null, { inline: true })));
  $('#warnings').innerHTML = out.join('');
}

function alertText(a) {
  const v = a.kind === 'buy_signal' ? '' : a.kind === 'supply_below' ? ` ${num(a.value)}` : ` ${money(a.value)}`;
  return `${ALERT_LABEL[a.kind] || esc(a.kind)}${v}`;
}

async function removeAlert(id) {
  let r;
  try { r = await api('alerts', { action: 'remove', id }); } catch (e) { alertMsg(e); return; }
  state.status.profile = r.profile;
  renderAlerts(state.status.alerts || []);
  renderItemAlerts();
}

function taskTitle(r) {
  // the item in "Flip Copper Ore" opens its chart (gathering tasks name a zone, not an item)
  const t = esc(r.title);
  if (!r.key || !r.name || r.kind === 'gather') return t;
  const n = esc(r.name), i = t.indexOf(n);
  return i < 0 ? t : t.slice(0, i) + itemCell(r) + t.slice(i + n.length);
}

/* the record in the addon's words (ns.QuestRecordLines): each kind against its estimate where the
   Plan uses it (gathering and farming, the quests of 5 minutes or more), then what it uses */
function questRecord(qs, cal = { n: 3, minutes: 5 }) {
  const list = Object.entries(qs || {}).map(([k, v]) => {
    const name = KIND[k]?.[0] || k;
    let text = `${v.n} ${esc(name)}`;
    if (v.measured && !v.cal_n) text += ' (none long enough)';
    else if (v.measured) {
      const pct = v.cal_est ? Math.floor(v.cal_actual / v.cal_est * 100 + 0.5) : 0;
      text += v.cal_n < v.n ? ` (${v.cal_n} long enough: ${pct}% of the estimate)` : ` (${pct}% of the estimate)`;
    }
    return [name, text];
  }).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  if (!list.length) return '';
  return `<p><b>Your quests so far:</b> ${list.map((x) => x[1]).join(', ')}. After ${cal.n} of a kind that ran ${cal.minutes} minutes or more, gathering and farming estimates follow how yours went (the ×number next to a task's profit); trades aren't adjusted (their money comes in after the quest).</p>`;
}

function showDealKind() {
  const kind = state.opts.deal, D = DEALS[kind];
  $('#deals-title').textContent = D.house ? `${D.title} on ${houseName(state.house.deals)}` : D.title;
  $('#deals-icon').innerHTML = `<use href="#i-${D.icon}"/>`;
  $('#deals-info').setAttribute('popovertarget', `pop-deal-${kind}`);
  $$('#tab-deals .deal-table').forEach((el) => { el.hidden = el.id !== `${D.table}-table`; });
  $('#deals-house-group').hidden = !D.house;
  $('#deals-unproven-group').hidden = !D.unproven;
  const inp = $('#deals-filter');
  inp.dataset.filter = D.table;
  inp.value = state.filters[D.table] || '';
  $('#deals-meta').innerHTML = '';
  $('#deals-extra').innerHTML = '';
  $('#containers-card').hidden = true; // Crates shows it once its own download is in
}

async function loadDeals(force) {
  showDealKind();
  const kind = state.opts.deal;
  if (kind === 'flips') return loadFlips(force);
  if (kind === 'cross') return loadArbitrage(force);
  if (kind === 'vendor') return loadVendor(force);
  if (kind === 'vendorbuy') return loadVendorBuy(force);
  return loadForever(kind, force);
}

function dealExpand(r, extra = '') {
  return facts([
    ['Cost', money(r.cost)],
    ifAllSellsFact(r),
    r.sell_through != null && r.sell_through < 0.95 && ['Sells within 2 days', `${Math.round(r.sell_through * 100)}%`],
    r.fill != null && r.fill < 0.95 && ['Cheap listings still there', `${Math.round(r.fill * 100)}% likely`],
    r.expected_roi != null && ['Return', pct(r.expected_roi, false)],
    r.return_per_day != null && ['Return per day', pct(r.return_per_day, false)],
    r.deposit != null && ['Deposit lost if unsold', depositCell(r)],
    r.sold_price != null && ['Buyers paid', money(r.sold_price)],
    r.sold_per_day !== undefined && ['Sold per day', perDay(r.sold_per_day)],
    r.price_source && ['Priced from', sourceCell(r)],
  ]) + extra;
}

const GATHER_IDS = [186, 182, 393, 356];

function trainList(d, gathering) {
  // trainers for your gathering professions (Gathering) or the rest (Crafting), with "Train now"
  const names = Object.fromEntries(state.status.professions.map((x) => [x.id, x.name]));
  const mine = state.status.profile.professions.filter((x) => GATHER_IDS.includes(x.id) === gathering);
  const trainers = d.trainers || {}, training = d.training || {};
  return mine.map((x) => {
    const t = training[x.id] || training[String(x.id)];
    const tr = trainers[x.id] || trainers[String(x.id)] || [];
    let when = '';
    if (t && t.can) when = badge('pos', `${icon('learn')}Train now`, `You can learn ${t.rank} (skill up to ${t.cap}) today.`);
    else if (t && t.due) when = badge('later', `${icon('time')}at level ${t.level}`, `${t.rank} needs level ${t.level}; your skill is ready.`);
    else if (t) when = `<span class="muted" title="${esc(t.rank)} from skill ${t.skill}${t.level ? ` and level ${t.level}` : ''}">${esc(t.rank)} at ${t.skill}</span>`;
    // the nearest trainer at a glance, the others on hover
    const at = (w) => `${w.name}, ${w.zone} (${(w.x / 10).toFixed(0)}, ${(w.y / 10).toFixed(0)})`;
    const where = tr.length ? `<span title="${esc(tr.slice(0, 3).map(at).join(' · '))}">${esc(at(tr[0]))}${tr.length > 1 ? ` <span class="more-n">+${Math.min(tr.length, 3) - 1}</span>` : ''}</span>` : '<span class="muted">no trainer known yet</span>';
    return `<div class="row-item train-row">${icon('learn', 'row-icon')}<div class="row-main"><span class="row-title"><b>${esc(names[x.id] || '#' + x.id)}</b> ${x.skill} ${when} · ${where}</span></div></div>`;
  }).join('');
}

function craftReagents(r) {
  return `<table class="reagents"><thead><tr><th>Reagent</th><th class="num">Qty</th><th class="num">Unit cost</th><th>Get it from</th><th class="num">Subtotal</th></tr></thead><tbody>
    ${r.reagents.map((g) => `<tr><td>${itemCell({ key: String(g.item_id), name: g.name, quality: g.quality })}</td><td class="num">${g.qty}</td><td class="num">${money(g.unit_cost)}</td>
      <td>${g.own_used ? badge('kind', `yours (${num(g.own_used)})`, `${num(g.own_used)} of yours for these crafts (you have ${num(g.owned)}), valued at ${state.status.profile.own_value === 'free' ? 'nothing (Own materials: Free)' : 'what selling them raw would net you'}${g.source === 'Own' ? '' : '; the rest bought'}. The unit cost is the average.`) : ''}${g.source === 'Own' ? '' : badge('kind', esc(g.source), g.seen ? 'Price seen in game: what you pay.' : '')}${g.gatherable ? badge('kind', 'gatherable', 'A gathering profession can collect this. See the Gathering tab.') : ''}</td><td class="num">${money(g.unit_cost * g.qty)}</td></tr>`).join('')}
    </tbody></table>`;
}

function craftExpand(r) {
  const notes = [
    r.raw_value ? `<div class="note-line">${icon('gold')}<span>Selling these materials raw would net about ${money(r.raw_value)} per craft; crafting turns them into ${money(r.value)} (${r.vs_raw >= 0 ? `<span class="up">${money(r.vs_raw)} more</span>` : `<span class="down">${money(-r.vs_raw)} less</span>`}).</span></div>` : '',
    r.teach_item ? `<div class="note-line">${icon('learn')}<span>Learned from <span class="item q-${esc(r.teach_item.quality)}" data-item="${esc(String(r.teach_item.item_id))}">${esc(r.teach_item.name)}</span>${r.teach_item.price ? ` (on the auction house from ${money(r.teach_item.price)})` : ''}.${r.teach_item.where ? ` ${esc(r.teach_item.where)}.` : ''} Check you know this recipe before buying reagents.</span></div>`
      : r.learn ? `<div class="note-line">${icon('learn')}<span>${esc(r.learn)}.${r.learn === 'Not on Forever' ? ' No trainer or recipe teaches it on WoW: Forever.' : ''}</span></div>` : '',
    r.station ? `<div class="note-line">${icon('craft')}<span>Needs a <b>${esc(r.station)}</b> nearby.</span></div>` : '',
    r.cooldown_h ? `<div class="note-line">${icon('time')}<span>${r.cooldown_h}h cooldown${r.cooldown_group ? `, shared with other ${esc(r.cooldown_group)} recipes` : ''}: one craft per cooldown.</span></div>` : '',
  ].join('');
  const more = infoButton('How this craft is counted', `<p>Crafts limited by <b>${esc(r.limited_by)}</b>. ${r.bop ? 'Binds on pickup: vendor value only. ' : ''}${r.sold_price ? `Buyers paid ${money(r.sold_price)}. ` : ''}${r.hist_value ? `Median asking price over your price memory: ${money(r.hist_value)}.` : ''}</p>`);
  return facts([
    ifAllSellsFact(r),
    r.sell_through != null && r.sell_through < 0.95 && ['Sells within 2 days', `${Math.round(r.sell_through * 100)}%`],
    ['Return', pct(r.expected_roi, false)],
    ['Return per day', pct(r.return_per_day, false)],
    ['Sold per day', perDay(r.sold_per_day)],
    ['Deposit lost if unsold', depositCell(r)],
    ['Listed now', num(r.listed)],
    ['Counted', more],
  ]) + craftReagents(r) + notes;
}

function craftEmpty(d, shown) {
  const below = d.meta.skipped?.['below your minimums'];
  const dr = state.dataRange;
  const best = d.meta.best_below_minimum;
  if (below) return stateBlock('empty', `${below} ${below === 1 ? 'craft' : 'crafts'} under your ${minsText('crafting')} minimums.`, best ? `Best: <b>${esc(best.recipe)}</b>, ${money(best.total_profit)} in total.` : '', { act: 'minimums-none', arg: 'crafting', label: 'Show them', primary: true });
  if (shown.hidden) return stateBlock('empty', 'No proven crafts right now', `${shown.hidden} more use prices nobody has paid yet.`, { act: 'unproven', label: 'Include unproven', primary: true });
  if (dr && dr.newest && !dr.live) return stateBlock('empty', `No profitable crafts in the snapshot from ${fmtWhen(dr.newest)}`, 'Prices are not live.');
  return stateBlock('empty', 'No profitable crafts right now', 'Nothing you can craft sells for more than its reagents cost.');
}

function addonHeard() {
  const a = state.status?.addon;
  return !!(a && (a.imported_at || a.saved_at));
}

function xpInfo(xs, combat) {
  const out = ['<p>Kill XP follows the Classic formula for your level and the creature\'s; rested XP doubles kill XP until it is used up.</p>'];
  if (xs && xs.measured_kills >= 10 && Math.abs(xs.ratio - 1) > 0.02) out.push(`<p>Your kills give ${Math.round(xs.ratio * 100)}% of the formula's XP (measured over ${num(xs.measured_kills)} kills), so the numbers here use that.</p>`);
  out.push(combat && combat.measured ? `<p>Kill speed is measured by the addon from your recent fights (${num(combat.kills)} kills timed): the fight, then looting, eating and the walk to the next one (each creature adds its own walk, from how close its spawns are).</p>`
    : `<p>Kill speed uses a level model until the addon has measured 10 of your fights (${num(combat?.kills || 0)} of 10).</p>`);
  return out.join('');
}

async function openCreature(id, name) {
  const cr = { id, req: 0 };
  state.creature = cr;
  $('#cdrawer').hidden = false;
  $('#drawer-backdrop').hidden = false;
  document.body.style.overflow = 'hidden';
  $('#c-name').textContent = name || 'Loading…';
  $('#c-sub').textContent = '';
  $('#c-actions').innerHTML = '';
  $('#c-body').innerHTML = stateBlock('loading', 'Loading…');
  const farm = state.tab === 'farming';
  const lvl = farm ? $('#farm-level').value : $('#blevel').value;
  let c;
  try { c = await api(`creature?id=${id}${lvl ? '&level=' + lvl : ''}${farm ? '&tab=farming' : ''}`); } catch (e) {
    if (state.creature !== cr) return;
    $('#c-body').innerHTML = stateBlock('error', "Couldn't load this creature", esc(e.message));
    return;
  }
  if (state.creature !== cr) return; // closed, or another creature opened meanwhile
  renderCreature(c);
}

// one detail layout for every drawer (the addon's Enemies detail): a portrait on the left, short
// fact lines beside it (key numbers coloured, the rest grey), then sections as name / number lists
function portrait(iconName, quality = '') {
  return `<div class="portrait${quality ? ' q-border-' + esc(quality) : ''}">${icon(iconName, 'xl')}</div>`;
}
function detailTop(pic, lines) {
  return `<div class="detail-top">${pic}<div class="detail-facts">${lines.filter(Boolean).map((l) => `<p>${l}</p>`).join('')}</div></div>`;
}
// a section: rows [{ name, number, hover }] (name and number are HTML, hover plain text)
function detailSection(title, rows, meta = '', empty = 'None.') {
  const items = rows.map((r) => `<li${r.hover ? ` title="${esc(r.hover)}"` : ''}><span class="dl-name">${r.name}</span><span class="dl-num">${r.number ?? ''}</span></li>`).join('');
  return `<section class="d-section"><div class="section-head"><h3>${esc(title)}</h3>${meta ? `<span class="section-meta">${meta}</span>` : ''}</div><ul class="detail-list">${items || `<li class="muted">${esc(empty)}</li>`}</ul></section>`;
}

function renderCreature(c) {
  const lv = c.min_level === c.max_level ? c.max_level : `${c.min_level}–${c.max_level}`;
  $('#c-name').textContent = c.name;
  $('#c-sub').innerHTML = `${esc(c.rank_name)} · level ${lv}${c.type ? ` · ${esc(c.type)}${c.family ? ' (' + esc(c.family) + ')' : ''}` : ''}${c.dungeon ? ` · inside ${esc(c.dungeon)}` : ''}${reactionText(c.reaction)}`;
  $('#c-actions').innerHTML = `${trackButton(c.npc_id, c.name)} <a class="btn ghost small" href="https://www.wowhead.com/classic/npc=${c.npc_id}" target="_blank" rel="noopener noreferrer" title="Opens Wowhead's page in your browser">${icon('external')}Wowhead</a>${infoButton('3D model', "<p>Wowhead's page has a 3D model viewer. A rotatable model is also in the addon's Enemies tab.</p>")}`;
  const zones = (c.zones || []).slice(0, 8).map(([, n, k]) => `${esc(n)} (${k})`).join(', ');
  const chance = (x) => `${(x.chance * 100).toFixed(x.chance < 0.01 ? 2 : 1)}%`;
  const lines = [
    `${easeTag(c)} <span class="muted">${c.fight_s}s fights, ${c.kill_s}s a kill (${esc(c.limited_by)})</span>`,
    `<b class="up">${money(c.gold_h)}</b> an hour <span class="muted">· ${moneyText(c.value_kill)} a kill · ${num(c.kills_h)} kills an hour</span>`,
    c.xp ? `<b class="xp">${num(c.xp_h)} XP</b> an hour <span class="muted">· ${num(c.xp)} a kill${restedText(c) ? ` · rested: ${restedText(c)}` : ''}</span>` : '<span class="muted">No XP at your level</span>',
    `${money(c.money)} coin <span class="muted">${c.money_range ? `${moneyText(c.money_range[0])}–${moneyText(c.money_range[1])}` : ''}${moneyNote(c)}</span>${c.skin_value ? ` · ${money(c.skin_value)} skinning` : ''}`,
    c.health ? `Health ${c.stats_estimated ? 'about ' : ''}${num(c.health)}${c.mana ? `, mana ${num(c.mana)}` : ''}` : '',
    c.basis_tip ? `<span class="muted">${esc(c.basis_tip)}</span>` : '',
    c.money_tip ? `<span class="muted">${esc(c.money_tip)}</span>` : '',
    c.money_yours ? `<span class="muted">Money you looted: ${moneyText(c.money_yours[0])} a kill (${num(c.money_yours[1])} ${c.money_yours[1] === 1 ? 'kill' : 'kills'})</span>` : '',
    `<span class="muted">Lives in ${zones || '—'}${c.respawn_s ? ` · respawns in about ${Math.round(c.respawn_s / 60)} min` : ''}</span>`,
  ];
  const drops = (c.drops || []).map((x) => ({
    name: `<span class="item q-${esc(x.quality || 'COMMON')}" data-item="${x.item_id}">${esc(x.name)}</span> <span class="muted">${chance(x)}</span>`,
    number: money(x.value),
    hover: `${chance(x)} a kill · ${moneyText(x.unit)} each · ${x.basis || ''} · ${moneyText(x.value * c.kills_h)} an hour${x.grey ? ' · vendor' : ''}`,
  }));
  const moves = (c.spells || []).map(([sp, n]) => ({ name: esc(sp), number: `×${num(n)}` }));
  $('#c-body').innerHTML = detailTop(portrait('farm'), lines)
    + (c.note ? `<div class="note-line xp">${icon('info')}<span>${esc(c.note)}</span></div>` : '')
    + detailSection('Drops', drops, 'value a kill', 'No drop data.')
    + (c.world_value ? `<p class="muted small">Plus random world drops worth about ${money(c.world_value)} a kill at this level.</p>` : '')
    + detailSection('Moves seen', moves, infoButton('Moves seen', '<p>The addon records the spells creatures cast at you (or at anyone you target).</p>'), 'None seen.');
}

function closeCreature() {
  $('#cdrawer').hidden = true;
  state.creature = null;
  if (!state.drawer) { $('#drawer-backdrop').hidden = true; document.body.style.overflow = ''; }
}

function holidayChip(hs) {
  if (!hs || !hs.length) return '';
  const day = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' });
  const text = (h) => (h.now ? `${esc(h.name)}, on now${h.end ? ` until ${day(h.end)}` : ''}` : `${esc(h.name)} ${day(h.start)}${h.end ? ` (${Math.round((h.end - h.start) / 86400)} days)` : ''}`);
  const first = hs[0];
  return `<span class="chip">${icon('time')}${first.now ? '' : 'Coming up: '}${text(first)}</span>${infoButton('Holidays', `<p>From the game's own holiday calendar (forever-db). Forever may run events on its own dates. Prices of holiday goods move around these dates.</p><ul>${hs.map((h) => `<li>${text(h)}</li>`).join('')}</ul>`)}`;
}

function drawerLoading() {
  // another house or date range: drop the old numbers at once, show the new ones when they come
  const dr = state.drawer;
  if (!dr) return;
  dr.data = null;
  clearDrawer(null);
  $('#d-price').innerHTML = '<span class="spinner"></span> <span class="muted small">Loading…</span>';
  renderHouseToggles();
}

function renderHouseToggles() {
  const dr = state.drawer;
  if (!dr) return;
  const hn = dr.data?.house_names || {};
  $('#d-houses').innerHTML = ['home', 'other', 'blackwater'].map((h) => {
    const i = dr.houses.indexOf(h);
    const tip = i === 0 ? 'Candles and numbers are for this house' : i > 0 ? 'Drawn as a line to compare' : 'Click to compare';
    return `<button type="button" class="btn toggle small${i === 0 ? ' main' : ''}" data-dhouse="${h}" aria-pressed="${i >= 0}" title="${tip}">${houseSwatch(h)}${esc(hn[h] || houseName(h))}</button>`;
  }).join('');
}

function toggleDrawerHouse(h) {
  const dr = state.drawer;
  if (!dr) return;
  const i = dr.houses.indexOf(h);
  if (i >= 0 && dr.houses.length === 1) return; // keep one house
  if (i >= 0) dr.houses.splice(i, 1); else dr.houses.push(h);
  if (!dr.houses.includes(dr.bookHouse)) dr.bookHouse = dr.houses[0];
  if (dr.houses[0] !== dr.house) {
    dr.house = dr.houses[0];
    drawerLoading();
    loadDrawer();
    return;
  }
  renderHouseToggles();
  if (dr.data) { renderChart(); renderBookFor(dr.data, dr.bookHouse); }
}

function moneyInput(c) {
  // copper as you'd type it: "1g 20s", "5s", "35c"
  if (c == null) return '';
  c = Math.round(c);
  const g = Math.floor(c / 10000), s = Math.floor((c % 10000) / 100), cp = c % 100;
  return [g ? `${g}g` : '', s ? `${s}s` : '', cp && !g ? `${cp}c` : ''].filter(Boolean).join(' ') || '0c';
}

function parseMoney(text) {
  // "5s", "1g 20s", "35c", "1g20s" or a plain number of gold -> copper; null when it isn't a price
  const s = String(text ?? '').trim().toLowerCase().replace(/,/g, '');
  if (/^\d+(\.\d+)?$/.test(s)) return Math.round(parseFloat(s) * 10000);
  if (!/^(\d+(\.\d+)?\s*[gsc]\s*)+$/.test(s)) return null;
  let c = 0;
  for (const [, n, u] of s.matchAll(/(\d+(?:\.\d+)?)\s*([gsc])/g)) c += parseFloat(n) * { g: 10000, s: 100, c: 1 }[u];
  return Math.round(c);
}

function alertPlaceholder() {
  const kind = $('#d-alert-kind').value, cur = state.drawer?.data?.current;
  $('#d-alert-value').hidden = kind === 'buy_signal';
  if (kind === 'supply_below') $('#d-alert-value').placeholder = cur?.qty != null ? `units, now ${num(cur.qty)}` : 'units';
  else {
    const ref = kind === 'below' ? cur?.min_price : cur?.price;
    $('#d-alert-value').placeholder = ref ? moneyInput(ref) : 'e.g. 1g 20s';
  }
}

function markDirty(on) {
  state.dirty = on;
  const bar = $('#save-bar');
  if (on) {
    clearTimeout(state.savedTimer);
    state.savedTimer = null;
    bar.hidden = false;
    $('#save-msg').textContent = 'Unsaved changes';
    $('#btn-save').disabled = false;
  } else if (!state.savedTimer) bar.hidden = true;
}

function landingTab(st, hashTab) {
  // L11: Plan, unless there's no key and no data at all (then Settings); old tab names still work
  let tab = hashTab || store('wowgold.tab');
  if (!st.has_credentials && !st.houses.home.last_ts) return 'setup';
  if (tab && OLD_TABS[tab]) return tab;
  return tab && TABS.includes(tab) ? tab : 'plan';
}
init();
