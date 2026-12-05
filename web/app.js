'use strict';
/* WoW Gold Finder UI - vanilla JS, talks to the local Python server at /api/*. */
const UI_VERSION = '1.11.1'; // keep in step with wowgold/version.py VERSION
const TZ = new Date().getTimezoneOffset(); // minutes; sent so time-of-day stats use your local time

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const state = {
  status: null,
  tab: null,
  house: { flips: 'home', trends: 'home', market: 'home', vendor: 'home' },
  data: {},
  filters: {},
  sort: {},
  limit: {},
  expanded: new Set(),
  signalFilter: 'all',
  marketFilter: 'all',
  formFilled: false,
  drawer: null,
  showUnproven: false,
  opts: { planMode: 'gold', party: '0', farmMode: 'gold', questSort: 'xp' },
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
  const names = { home: 'Horde', other: 'Alliance', blackwater: 'Blackwater' };
  if (state.status?.profile?.faction === 'alliance') { names.home = 'Alliance'; names.other = 'Horde'; }
  const per = Object.entries(dr.houses || {}).filter(([, h]) => h.snapshots).map(([k, h]) => `${names[k] || k} ${h.snapshots}`).join(' · ');
  const span = `${fmtWhen(dr.from)} → ${fmtWhen(dr.to)}`;
  return short ? `Data ${span}` : `Prices pulled from the ${esc(dr.source || 'auction house API')}, ${span} <span class="muted">(${per} snapshots)</span> · newest ${ago(dr.newest)}`;
}
function renderDataRange(dr) {
  state.dataRange = dr;
  $('#data-range-text').innerHTML = rangeText(dr);
  const f = dr.filter || { preset: 'all' };
  $$('#date-preset button').forEach((b) => b.classList.toggle('on', b.dataset.v === f.preset));
  $('#date-custom').hidden = f.preset !== 'custom';
  const ban = $('#stale-banner');
  if (dr.newest && !dr.live) {
    ban.hidden = false;
    const span = dr.from ? `Everything here describes the market between ${fmtDay(dr.from)} and ${fmtDay(dr.to)}, not today.`
      : 'Your date range has no snapshots in it, so there is nothing to show.';
    ban.innerHTML = `⚠ <b>Not live.</b> The newest auction snapshot is from ${fmtWhen(dr.newest)} (${ago(dr.newest)}). ${span} Add your Blizzard API key in Setup and turn on background collection to get current prices.`;
  } else ban.hidden = true;
}
const toLocalInput = (ts) => { if (!ts) return ''; const d = new Date(ts * 1000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
async function setDateRange(range) {
  const r = await api('settings', { date_range: range });
  state.status.profile = r.profile;
  state.data = {};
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
  return `<span class="${cls}">${signed && v > 0 ? '+' : ''}${t}%</span>`;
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
function ago(ts) {
  if (!ts) return 'never';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return 'just now';
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
function itemCell(r, house) {
  const variant = r.variant ? '<span class="tag" title="Variant with bonus stats, priced separately">variant</span>' : '';
  return `<span class="item q-${esc(r.quality)}" data-item="${esc(r.key)}" data-house="${house || 'home'}">${esc(r.name)}</span>${variant}`;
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
  return ` <span class="tag warn" title="On your auction house, half of the listings this cheap are gone within about ${halfText}. This data is ${esc(ago(state.status.houses[house].last_ts))}, so there's about a ${Math.round(p * 100)}% chance it's still listed. Check in game before counting on it.">likely gone</span>`;
}
function starCell(r) {
  const on = (state.status?.profile.watchlist || []).includes(r.key);
  return `<button class="star ${on ? 'on' : ''}" data-star="${esc(r.key)}" title="Watchlist">${on ? '★' : '☆'}</button>`;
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
  dip: ['Dip', "Price is far below its own 7-day median (robust z-score ≤ −2 and at least 15% lower), and it isn't in a steady downtrend. Buy, then relist at what buyers have actually paid recently."],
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
  return `<span class="sig ${s.tone}" title="${esc(s.text)}">${esc(label)}</span>`;
}

/* ---------- generic sortable table ---------- */
// does a row pass the text in a table's filter box? (searchText: what the box searches, the name by default)
function matchesFilter(name, r, searchText) {
  const filter = (state.filters[name] || '').toLowerCase();
  return !filter || (searchText ? searchText(r) : r.name).toLowerCase().includes(filter);
}
function table(name, rows, cols, opts = {}) {
  const el = $(`#${name}-table`);
  const filter = (state.filters[name] || '').toLowerCase();
  let list = rows;
  if (filter && !opts.serverFiltered) list = list.filter((r) => matchesFilter(name, r, opts.searchText));
  const sort = state.sort[name] || opts.defaultSort;
  if (sort) {
    const col = cols.find((c) => c.k === sort.k);
    const val = col?.sortVal || ((r) => r[sort.k]);
    list = [...list].sort((a, b) => {
      if (opts.pinFirst) {
        const pa = opts.pinFirst(a), pb = opts.pinFirst(b);
        if (pa !== pb) return pa ? -1 : 1;
      }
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
    el.innerHTML = `<div class="empty">${hidden ? `Nothing matches "${esc(state.filters[name])}". Clear the filter box to see all ${rows.length}.` : (opts.empty || 'Nothing here yet.')}</div>`;
    return;
  }
  const limit = state.limit[name] || 150;
  const head = cols.map((c) => `<th data-sort="${c.k}" class="${c.num ? 'num' : ''} ${sort?.k === c.k ? 'sorted' + (sort.asc ? ' asc' : '') : ''}" title="${esc(c.title || '')}">${c.label}</th>`).join('');
  const body = list.slice(0, limit).map((r) => {
    const id = opts.rowId ? opts.rowId(r) : r.key;
    const cells = cols.map((c) => `<td class="${c.num ? 'num' : ''}">${c.fmt ? c.fmt(r) : esc(r[c.k])}</td>`).join('');
    const open = opts.expand && state.expanded.has(`${name}:${id}`);
    const expandRow = open ? `<tr class="expand"><td colspan="${cols.length}">${opts.expand(r)}</td></tr>` : '';
    return `<tr data-row="${esc(id)}" ${opts.expand ? 'style="cursor:pointer"' : ''}>${cells}</tr>${expandRow}`;
  }).join('');
  const more = list.length > limit ? `<div class="more"><button class="btn" data-more="${name}">Show more (${list.length - limit} hidden)</button></div>` : '';
  el.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>${more}`;
  el.onclick = (e) => {
    const th = e.target.closest('th[data-sort]');
    if (th) {
      const k = th.dataset.sort;
      const cur = state.sort[name] || opts.defaultSort;
      state.sort[name] = { k, asc: cur?.k === k ? !cur.asc : false };
      return table(name, rows, cols, opts);
    }
    const more = e.target.closest('[data-more]');
    if (more) { state.limit[name] = limit + 300; return table(name, rows, cols, opts); }
    if (e.target.closest('.item, .star, button, a')) return;
    const tr = e.target.closest('tr[data-row]');
    if (tr && opts.expand) {
      const id = `${name}:${tr.dataset.row}`;
      state.expanded.has(id) ? state.expanded.delete(id) : state.expanded.add(id);
      table(name, rows, cols, opts);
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
  $('#context').innerHTML = `${esc(Object.fromEntries(rulesetList(st))[p.ruleset] || 'Ruleset ' + p.ruleset)} · <b>${p.faction === 'horde' ? 'Horde' : 'Alliance'}</b> · <span class="money"><span class="g">${num(p.gold)}</span><i class="g">g</i></span> · ${profs}`;

  if (st.data_range) renderDataRange(st.data_range);
  const home = st.houses.home;
  const age = $('#data-age');
  age.textContent = home.last_ts ? `Prices from ${ago(home.last_ts)} · ${home.snapshots} snapshots` : 'No auction data yet';
  age.classList.toggle('stale', !home.last_ts || Date.now() / 1000 - home.last_ts > 3 * 3600);

  const job = st.job;
  $('#job').hidden = !job.running;
  if (job.running) {
    $('#job-msg').textContent = job.message || job.name;
    $('#job-bar').style.width = job.total ? `${Math.round((100 * job.done) / job.total)}%` : '15%';
  }
  $('#btn-refresh').disabled = !st.has_credentials;

  const warns = [...st.warnings];
  const outdated = st.version !== UI_VERSION;
  if (job.error && !job.running) warns.unshift(job.error);
  if (!st.has_credentials) warns.unshift('Add your Blizzard API key in Setup to start downloading auction data.');
  $('#warnings').innerHTML = (outdated
    ? `<div class="warning">WoW Gold Finder was updated, but the copy that's running is older than this page. <button class="btn" data-app="restart">Restart now</button> <span class="muted">(if that button does nothing, close the app and start WoWGold.sh / WoWGold.bat again)</span></div>`
    : '') + warns.map((w) => `<div class="warning">${esc(w)}</div>`).join('');

  $('#cred-card').hidden = st.mode === 'server';
  $('#btn-resync').hidden = st.mode === 'server';
  $('#cred-saved').hidden = !st.has_credentials;
  renderBackground(st.background);
  renderAddon(st.addon);
  renderUpdate(st.update);
  document.body.classList.toggle('remote', !!st.remote_session);
  $('#remote-note').hidden = !st.remote_session;
  if (!st.remote_session && state.tab === 'setup' && !state.remoteLoaded) { state.remoteLoaded = true; loadRemote(); }
  renderAlerts(st.alerts || []);
  const thr = st.thresholds;
  $('#data-status').innerHTML = `<div class="table-wrap">
    <table class="book"><tbody>
      <tr><td>Faction auction house</td><td>#${home.id} ${esc(home.name || '')}</td><td>${num(home.auctions)} auctions · ${home.snapshots} snapshots · ${ago(home.last_ts)}</td></tr>
      <tr><td>Blackwater auction house</td><td>#${st.houses.blackwater.id} ${esc(st.houses.blackwater.name || '')}</td><td>${num(st.houses.blackwater.auctions)} auctions · ${st.houses.blackwater.snapshots} snapshots · ${ago(st.houses.blackwater.last_ts)}</td></tr>
      ${st.houses.other ? `<tr><td>Other faction's auction house</td><td>#${st.houses.other.id} ${esc(st.houses.other.name || '')}</td><td>${num(st.houses.other.auctions)} auctions · ${st.houses.other.snapshots} snapshots · ${ago(st.houses.other.last_ts)}</td></tr>` : ''}
      <tr><td>Items cached</td><td colspan="2">${num(st.items_cached)}</td></tr>
      <tr><td>Recipe skill data</td><td colspan="2">${thr ? `client build ${esc(thr.version)} (${num(thr.rows)} rows)` : 'not loaded'}</td></tr>
      <tr><td>Community game data (forever-db)</td><td colspan="2">${fdbText(st.foreverdb)}</td></tr>
      <tr><td>Auto refresh</td><td colspan="2">${st.refresh_minutes ? `checks about a minute after Blizzard publishes each auction house (and at least every ${st.refresh_minutes} min)${st.next_check_at ? `; next check ${new Date(st.next_check_at * 1000).toLocaleTimeString([], { timeStyle: 'short' })}` : ''}` : 'off'}</td></tr>
      <tr><td>Blizzard access token</td><td colspan="2">${st.token ? `renewed automatically ${ago(st.token.issued_at)}, valid until ${new Date(st.token.expires_at * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}` : 'requested on the next download'}</td></tr>
    </tbody></table></div>`;

  if (!state.formFilled) fillProfile(p);
  renderProfessionOptions();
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
  $('#alerts-list').innerHTML = list.length
    ? list.map((a) => `<div class="alert-row ${a.seen ? '' : 'unseen'}"><span class="item" data-item="${esc(a.item_key)}">${esc(a.text)}</span><div class="muted small">${ago(a.ts)}</div></div>`).join('')
    : '<p class="muted small">No alerts yet.</p>';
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
  gathering: loadGathering,
  farming: loadFarming,
  bestiary: loadBestiary,
  crafting: loadCrafting,
  flips: loadFlips,
  trends: loadTrends,
  market: loadMarket,
  vendor: loadVendor,
  arbitrage: loadArbitrage,
  forever: loadForever,
};

function showTab(tab) {
  state.tab = tab;
  if (tab === 'setup') loadRemote();
  store('wowgold.tab', tab);
  try { history.replaceState(null, '', '#' + tab); } catch { /* file:// etc. */ }
  $$('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  $$('main > section').forEach((s) => { s.hidden = s.id !== `tab-${tab}`; });
  loadTab();
}

// where a tab shows its spinner, errors and "no data" text: its main table (#<tab>-table on most tabs)
const TAB_TABLE = { gathering: 'routes', forever: 'crates' };
const tabTable = (tab) => $(`#${TAB_TABLE[tab] || tab}-table`);
// the cards below a tab's main table: hidden while the tab shows a state instead of data
const SUB_CARDS = {
  plan: ['#shopping-card'],
  gathering: ['#gather-more', '#skin-card', '#fish-card', '#gathering-notes'],
  forever: ['#disenchant-card', '#writs-card', '#containers-card'],
};
function hideSubCards(tab) {
  (SUB_CARDS[tab] || []).forEach((s) => { const el = $(s); if (el) el.hidden = true; });
}

async function loadTab(force = false) {
  const tab = state.tab;
  const fn = loaders[tab];
  if (!fn) return;
  try {
    await fn(force);
  } catch (e) {
    const el = tabTable(tab);
    if (el) el.innerHTML = `<div class="empty error">${esc(e.message)}</div>`;
    hideSubCards(tab);
  }
}

async function cached(key, path, force) {
  if (!force && state.data[key]) return state.data[key];
  const el = tabTable(state.tab);
  if (el && !state.data[key]) {
    el.innerHTML = '<div class="empty"><span class="spinner"></span> Crunching numbers…</div>';
    hideSubCards(state.tab);
  }
  state.data[key] = await api(path);
  return state.data[key];
}

/* Sell prices are "proven" when they come from what buyers actually paid (auctions that
   disappeared between snapshots). Unproven ones are only asking prices, which may never sell. */
const PRICE_SOURCE = {
  sales: ['sales ✓', 'What buyers actually paid, from auctions that sold between snapshots'],
  history: ['price history', 'Median of past asking prices: no confirmed sales yet'],
  listings: ['asking prices', "What people are asking right now: no confirmed sales yet, may never sell"],
};
function sellCell(price, r) {
  if (r.verified) return money(price);
  return `${money(price)} <span class="tag warn" title="No confirmed sales at this price yet. It's only what people are asking.">unproven</span>`;
}
function sourceCell(r) {
  const [label, tip] = PRICE_SOURCE[r.price_source] || [r.price_source, ''];
  let extra = '';
  if (r.price_source === 'sales' && r.sales_seen) extra = ` <span class="muted">(${r.sales_seen} sold)</span>`;
  else if (r.exposure_h && !r.sales_seen) extra = ` <span class="muted" title="Listed for this long while the app watched, with no sale at a market price">0 sales in ${Math.round(r.exposure_h)}h</span>`;
  return `<span class="${r.price_source === 'sales' ? 'up' : 'muted'}" title="${esc(tip)}">${esc(label)}</span>${extra}`;
}
function depositCell(r) {
  if (!r.deposit) return '<span class="muted">—</span>';
  return `<span title="Expected deposit lost on postings that expire before selling (deposit to post: ${esc(moneyText(r.deposit_reserve || 0))}, refunded on sale)">${money(r.deposit)}</span>`;
}
function provenOnly(name, rows, searchText) {
  // count only the unproven rows the filter box would let through
  const unproven = rows.filter((r) => !r.verified && matchesFilter(name, r, searchText)).length;
  const el = $(`#${name}-meta`);
  const learning = !state.status.houses.home.snapshots || state.status.houses.home.snapshots < 7;
  let note = '';
  if (unproven) {
    note = state.showUnproven
      ? `Showing <b>${unproven}</b> unproven ${unproven === 1 ? 'row' : 'rows'}: their sell price is only what people are asking, and may never sell. `
      : `<b>${unproven}</b> more ${unproven === 1 ? 'opportunity is' : 'opportunities are'} hidden because nothing has sold at that price yet (only asking prices). `;
    if (learning) note += 'The app learns real sale prices by comparing hourly snapshots, so this gets accurate after a few hours of running. ';
    note += `<button class="btn" data-unproven>${state.showUnproven ? 'Hide unproven' : 'Show unproven'}</button>`;
  }
  if (el) el.innerHTML = note;
  return { rows: state.showUnproven ? rows : rows.filter((r) => r.verified), note };
}

function noData() {
  const st = state.status;
  if (!st.has_credentials) return 'Add your Blizzard API key in <b>Setup</b> first.';
  if (!st.houses.home.last_ts) return st.job.running ? 'Downloading the first auction snapshot…' : 'No auction data yet. Click Refresh.';
  return null;
}

/* ---------- crafting ---------- */
async function loadCrafting(force) {
  const st = state.status;
  if (!st.profile.professions.length) {
    $('#crafting-meta').innerHTML = '';
    $('#crafting-table').innerHTML = '<div class="empty">Add your professions in <b>My Character</b> to see crafting profits.</div>';
    return;
  }
  const nd = noData();
  if (nd) { $('#crafting-table').innerHTML = `<div class="empty">${nd}</div>`; return; }
  const d = await cached('crafting', 'crafting', force);
  const names = Object.fromEntries(st.professions.map((x) => [x.id, x.name]));
  const skipped = Object.entries(d.meta.skipped || {}).map(([k, v]) => `${v} ${k}`).join(', ');
  let meta = `${d.meta.craftable} recipes available to you, ${d.rows.length} profitable.`;
  if (skipped) meta += ` Skipped: ${esc(skipped)}.`;
  const below = d.meta.skipped?.['below your minimums'];
  if (below && d.meta.best_below_minimum) {
    const b = d.meta.best_below_minimum;
    meta += ` <b>${below} more ${below === 1 ? 'craft is' : 'crafts are'} profitable but below your minimum profit or return</b> (best: ${esc(b.recipe)}, ${money(b.total_profit)} total). You can lower the minimums under <b>My Character → Advanced</b>.`;
  }
  if (d.meta.professions_pending?.length) meta += ` <span class="warning-inline">Still downloading recipes for ${d.meta.professions_pending.map((id) => esc(names[id] || id)).join(', ')}.</span>`;
  if (!d.meta.has_thresholds) meta += ' Recipe skill data isn\'t loaded, so recipes aren\'t filtered by skill.';
  const craftText = (r) => `${r.name} ${r.recipe} ${r.profession}`; // what the filter box searches
  const shown = provenOnly('crafting', d.rows, craftText);
  $('#crafting-meta').innerHTML = meta + (shown.note ? `<div style="margin-top:6px">${shown.note}</div>` : '');
  const cols = [
    { k: 'name', label: 'Craft', fmt: (r) => `${itemCell(r)}${r.out_qty > 1 ? ` <span class="muted">×${r.out_qty}</span>` : ''}<span class="sub">${esc(r.profession || '')} · ${esc(r.recipe)}${r.category ? ' · ' + esc(r.category) : ''}</span>`, sortVal: (r) => r.name },
    { k: 'required_skill', label: 'Skill', num: true, title: '~ = estimated from game data. ✓ = your imported character knows it.', fmt: (r) => r.known ? '<span class="up" title="Known recipe">✓</span>' : r.required_skill != null ? `~${r.required_skill}` : '<span class="muted">?</span>' },
    { k: 'cost', label: 'Cost / craft', num: true, fmt: (r) => money(r.cost) },
    { k: 'sell_price', label: 'Sells for', num: true, title: 'Per item. Auction house value is after nothing; profit is after the AH cut.', fmt: (r) => r.sell_to === 'Vendor' ? `${money(r.value / r.out_qty)} <span class="tag vendor">vendor</span>` : sellCell(r.sell_price, r) },
    { k: 'profit', label: 'Profit / craft', num: true, title: 'After the auction house cut', fmt: (r) => money(r.profit) },
    { k: 'roi', label: 'Return', num: true, fmt: (r) => pct(r.roi, false) },
    { k: 'return_per_day', label: 'Return / day', num: true, title: 'Profit per gold, per day your gold is tied up (until it sells). Ranks quick, steady trades above slow ones.', fmt: (r) => pct(r.return_per_day, false) },
    { k: 'crafts', label: 'Crafts', num: true, fmt: (r) => `<span title="Limited by ${esc(r.limited_by)}">${r.crafts}</span>${r.cooldown_h ? ` <span class="tag warn" title="${esc(r.cooldown_group ? 'Shares its cooldown with other ' + r.cooldown_group + ' recipes' : 'Cooldown')}">every ${r.cooldown_h >= 24 ? Math.round(r.cooldown_h / 24 * 10) / 10 + 'd' : r.cooldown_h + 'h'}</span>` : ''}` },
    { k: 'total_profit', label: 'Total profit', num: true, fmt: (r) => `<b>${money(r.total_profit)}</b>` },
    { k: 'sold_per_day', label: 'Sold / day', num: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'days_to_sell', label: 'Time to sell', num: true, fmt: (r) => (r.sell_to === 'Vendor' ? '<span class="muted">instant</span>' : days(r)) },
    { k: 'deposit', label: 'Deposit risk', num: true, title: 'Expected auction deposit lost on postings that expire unsold (already taken off the profit)', fmt: depositCell },
    { k: 'listed', label: 'Listed', num: true, fmt: (r) => num(r.listed) },
  ];
  table('crafting', shown.rows, cols, {
    rowId: (r) => r.recipe_id,
    defaultSort: { k: 'total_profit', asc: false },
    searchText: craftText,
    empty: 'No profitable crafts right now with your professions, skill and gold. Check back after the next snapshot.',
    pinFirst: (r) => r.verified,
    expand: (r) => `
      <table class="reagents"><thead><tr><th>Reagent</th><th class="num">Qty</th><th class="num">Unit cost</th><th>Get it from</th><th class="num">Subtotal</th></tr></thead><tbody>
      ${r.reagents.map((g) => `<tr><td>${itemCell({ key: String(g.item_id), name: g.name, quality: g.quality })}</td><td class="num">${g.qty}</td><td class="num">${money(g.unit_cost)}</td>
        <td><span class="tag ${g.source === 'AH' ? 'ah' : g.source === 'Vendor' ? 'vendor' : g.source === 'Own' ? 'own' : 'craft'}" ${g.source === 'Own' ? `title="You have ${num(g.owned)}. Valued at ${state.status.profile.own_value === 'free' ? 'nothing (set in My Character)' : 'what selling them raw would net you'}."` : ''}>${g.source === 'Own' ? `yours (${num(g.owned)})` : esc(g.source)}</span>${g.gatherable ? ' <span class="tag" title="A gathering profession can collect this. See the Gathering tab.">gatherable</span>' : ''}</td><td class="num">${money(g.unit_cost * g.qty)}</td></tr>`).join('')}
      </tbody></table>
      ${r.raw_value ? `<p class="small">⚖️ Selling these materials raw would net about ${money(r.raw_value)} per craft; crafting turns them into ${money(r.value)} (${r.vs_raw >= 0 ? `<span class="up">${money(r.vs_raw)} more</span>` : `<span class="down">${money(-r.vs_raw)} less</span>`}).</p>` : ''}
      ${r.teach_item ? `<p class="small">📜 Learned from <span class="item q-${esc(r.teach_item.quality)}" data-item="${esc(String(r.teach_item.item_id))}">${esc(r.teach_item.name)}</span>${r.teach_item.price ? ` (on the auction house from ${money(r.teach_item.price)})` : ''}. Check you know this recipe before buying reagents.</p>` : ''}
      ${r.station ? `<p class="small">🔨 Needs a <b>${esc(r.station)}</b> nearby.</p>` : ''}
      ${r.cooldown_h ? `<p class="small">⏳ ${r.cooldown_h}h cooldown${r.cooldown_group ? `, shared with other ${esc(r.cooldown_group)} recipes` : ''}: one craft per cooldown.</p>` : ''}
      <p class="muted small">Crafts limited by <b>${esc(r.limited_by)}</b>. ${r.bop ? 'Binds on pickup: vendor value only. ' : ''}${r.sold_price ? `Buyers paid ${money(r.sold_price)} on average. ` : ''}${r.hist_value ? `Median asking price over your price memory: ${money(r.hist_value)}.` : ''}</p>`,
  });
}

/* ---------- plan ---------- */
const KIND = { flip: ['flip', 'ah'], cross: ['cross-AH', 'ah'], craft: ['craft', 'craft'], vendor: ['vendor', 'vendor'], disenchant: ['disenchant', 'craft'], gather: ['gather', 'own'] };
const MODE_TEXT = {
  gold: 'Ranked by <b>return on your gold</b> per day it is tied up: the most profit per gold, sold soonest.',
  hour: 'Ranked by <b>profit per hour you play</b>. Gathering counts here: it costs time, not gold.',
  quick: 'Ranked by <b>gold you will actually have back within a day</b>: fast sellers first.',
};
function minutesText(m) {
  if (m == null) return '—';
  if (m < 60) return `${Math.round(m)} min`;
  return `${Math.floor(m / 60)}h ${Math.round(m % 60)}m`;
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
  return state.status.profile.faction === 'horde' ? 'Horde AH' : 'Alliance AH';
}
function stepText(st, t) {
  const it = (id) => itemCell({ key: String(id), name: id === t.item_id ? t.name : (state.names?.[id] || `item ${id}`), quality: id === t.item_id ? t.quality : 'COMMON' });
  switch (st.do) {
    case 'buy': return `Buy <b>${num(st.qty)}</b> × ${it(st.item_id)} at or under ${money(st.max_price)} <span class="muted">(${houseName(st.house)})</span>`;
    case 'post': return `Post <b>${num(st.qty)}</b> at ${money(st.price)} <span class="muted">(${houseName(st.house)})</span>`;
    case 'craft': return `Craft <b>${num(st.qty)}</b> × ${esc(st.recipe)}`;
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
  if (!pp.trades) return pp.waiting ? `<div class="small muted" style="margin-top:8px">Track record: ${num(pp.waiting)} planned trades are waiting for a day of real sales to check them against.</div>` : '';
  const plans = Math.max(pp.plans || 1, 1);
  const made = (pp.result || 0) / plans;
  const vs = pp.vs_expected != null ? ` (${Math.round(pp.vs_expected * 100)}% of the ${money(pp.expected / plans)} it expected)` : '';
  return `<div class="small" style="margin-top:8px" title="Each hour the app writes down this plan as if you had followed it (bought at its prices, posted at its price) and a day later checks it against what buyers actually paid. Unsold goods are valued at the market a day later.">Track record, last ${pp.days} days: a plan spending ${money(pp.cost / plans)} made <b class="${made >= 0 ? 'up' : 'down'}">${made >= 0 ? '+' : ''}${money(made)}</b> a day later${vs}; ${num(pp.in_profit)} of ${num(pp.trades)} trades made money and ${Math.round((pp.sold_share || 0) * 100)}% of the goods sold within the day.</div>`;
}
async function loadPlan(force) {
  const nd = noData();
  if (nd) { $('#plan-table').innerHTML = `<div class="empty">${nd}</div>`; $('#plan-summary').innerHTML = ''; hideSubCards('plan'); return; }
  const mode = state.opts.planMode, party = state.opts.party;
  const d = await cached(`plan:${mode}:${party}:${state.showUnproven ? 1 : 0}`, `plan?mode=${mode}&party=${party}&unproven=${state.showUnproven ? 1 : 0}`, force);
  const t = d.totals;
  const partyNote = party === '1' && d.members.length < 2 ? ' <span class="warning-inline">No party members yet: add them in My Character → Party.</span>' : '';
  $('#plan-meta').innerHTML = `${MODE_TEXT[d.mode]} ${party === '1' ? `Party: ${membersText(d.members)}.` : ''}${partyNote}
    <div class="small" style="margin-top:6px">${d.available.verified} of ${d.available.tasks} possible tasks are backed by real sales. <button class="btn" data-unproven>${state.showUnproven ? 'Only proven' : 'Include unproven'}</button><span class="muted plan-note">Unproven gear is never included: its "price" is only what a seller is asking. Profits count only what's likely to sell within 2 days.</span></div>`;
  $('#plan-summary').innerHTML = d.tasks.length ? `
    <div class="stat"><span>Spend</span><b>${money(t.cost)}</b><small>${t.deposits ? `+ ${money(t.deposits)} deposits (back when it sells) · ` : ''}of ${money(d.budget)}</small></div>
    <div class="stat"><span>Expected profit</span><b class="up">+${money(t.expected)}</b><small>${[t.profit_24h ? `${money(t.profit_24h)} within a day` : '', t.profit > t.expected ? `+${money(t.profit)} if it all sells` : ''].filter(Boolean).join(' · ')}</small></div>
    <div class="stat"><span>Play time</span><b>${minutesText(t.play_minutes)}</b><small>${t.expected && t.play_minutes ? `${money(t.expected / t.play_minutes * 60)} per hour` : ''}</small></div>
    <div class="stat"><span>All sold within</span><b>${hoursText(t.slowest_hours)}</b><small>${t.idle_gold > 0 ? `${money(t.idle_gold)} left over` : 'all your gold at work'}</small></div>` : '';
  table('plan', d.tasks, [
    { k: 'n', label: '#', num: true, title: 'The order the plan picked tasks in (click a column heading to sort by it)', fmt: (r) => d.tasks.indexOf(r) + 1, sortVal: (r) => d.tasks.indexOf(r) },
    { k: 'title', label: 'Task', fmt: (r) => `<span class="tag ${KIND[r.kind]?.[1] || ''}">${KIND[r.kind]?.[0] || r.kind}</span> ${esc(r.title)}${r.partial ? ' <span class="tag warn" title="Scaled down to fit your gold">partial</span>' : ''}${r.verified ? '' : ' <span class="tag warn">unproven</span>'}<span class="sub">${esc(r.detail.replace(/(\d+)c/g, (m0, c) => moneyText(Number(c))))}</span>` },
    { k: 'who', label: 'Who', fmt: (r) => (r.who || []).map((w) => `${esc(w.member)}${w.profession ? ` <span class="muted small">${esc(w.profession)}</span>` : ''}`).join('<br>') },
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => (r.cost ? money(r.cost) : '<span class="muted">free</span>') },
    { k: 'expected', label: 'Profit', num: true, title: 'Expected profit: what is likely to sell within 2 days, after the cut and deposits. Below it: the profit if it all sells.', fmt: (r) => `<b>${money(r.expected)}</b>${r.fill < 0.95 ? ` <span class="muted small" title="Chance the cheap listings are still there">${Math.round(r.fill * 100)}%</span>` : ''}${r.calibration ? ` <span class="muted small" title="Adjusted by how your past quests of this kind went">×${r.calibration}</span>` : ''}${r.profit > r.expected + 0.5 ? `<span class="sub">+${money(r.profit)} if it all sells</span>` : ''}` },
    { k: 'gold_per_hour', label: 'Per hour played', num: true, fmt: (r) => money(r.gold_per_hour) },
    { k: 'play_minutes', label: 'Play time', num: true, fmt: (r) => minutesText(r.play_minutes) },
    { k: 'hours_to_sell_est', label: 'Sold within', num: true, fmt: (r) => `${hoursText(r.hours_to_sell)}${r.sell_through != null && r.sell_through < 0.95 ? `<span class="sub" title="Share expected to sell within 2 days, given the listings ahead of yours and how bursty sales are">${Math.round(r.sell_through * 100)}% likely sells in 2 days</span>` : ''}` },
  ], {
    rowId: (r) => r.id, defaultSort: { k: 'expected', asc: false },
    empty: state.showUnproven ? 'Nothing fits your gold and minimums right now.' : 'No proven opportunities fit right now. Try "Include unproven", or check back after a few more snapshots.',
    expand: (r) => `<ol class="steps">${r.steps.map((st) => `<li>${stepText(st, r)}</li>`).join('')}</ol>${r.waypoints ? routeSvg(r.waypoints) : ''}`,
  });
  table('shopping', d.shopping, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell({ key: r.key, name: state.planNames?.[r.key] || d.tasks.find((t) => t.key === r.key)?.name || `Item #${r.item_id}`, quality: 'COMMON' }, r.house) },
    { k: 'house', label: 'Where', fmt: (r) => houseName(r.house) },
    { k: 'qty', label: 'Buy', num: true, fmt: (r) => num(r.qty) },
    { k: 'max_price', label: 'Pay at most', num: true, fmt: (r) => money(r.max_price) },
  ], { rowId: (r) => r.house + r.key, empty: 'Nothing to buy.' });
  $('#shopping-card').hidden = !d.shopping.length;
  const qs = Object.entries(d.quest_stats || {});
  const record = qs.length ? `<div class="small" style="margin-top:8px">Your in-game quests so far: ${qs.map(([k, v]) => `${v.n} ${esc(KIND[k]?.[0] || k)} (${v.estimated ? Math.round(v.actual / v.estimated * 100) : 0}% of the estimate)`).join(' · ')}. After 3 of a kind, estimates follow how yours actually went.</div>` : '';
  $('#plan-meta').insertAdjacentHTML('beforeend', record + paperText(d.paper));
  $('#plan-skipped').innerHTML = d.skipped.length ? `Also considered: ${d.skipped.slice(0, 8).map((x) => `${esc(x.title)} <span class="muted">(${esc(x.why)})</span>`).join(' · ')}` : '';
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
async function loadGathering(force) {
  const nd = noData();
  if (nd) { $('#routes-table').innerHTML = `<div class="empty">${nd}</div>`; hideSubCards('gathering'); return; }
  const party = state.opts.party;
  const d = await cached(`gathering:${party}`, `gathering?party=${party}`, force);
  const gatherers = d.members.some((m) => ['Mining', 'Herbalism', 'Skinning', 'Fishing'].some((p) => p in m.skills));
  let meta = `${party === '1' ? 'Party' : 'You'}: ${membersText(d.members)}.`;
  if (d.location) meta += ` 📍 ${esc(d.location.zone || '')} <span class="muted">(from the addon, ${ago(d.location.ts)})</span>`;
  if (!gatherers) meta += ' <span class="warning-inline">Add Mining, Herbalism, Skinning or Fishing in My Character to see gathering.</span>';
  if (!d.has_data) meta += ` <span class="warning-inline">Node and zone data hasn't downloaded yet${d.foreverdb_error ? ` (${esc(d.foreverdb_error.error)})` : ''}. It comes with the next refresh.</span>`;
  $('#gathering-meta').innerHTML = meta;
  table('routes', d.routes, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${r.here ? ' <span class="tag own">you are here</span>' : ''}${zoneFlag(r.zone_flag)}<span class="sub">${esc(r.professions.join(' & '))}${r.zone_levels ? ` · levels ${r.zone_levels[0]}–${r.zone_levels[1]}` : ''}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, title: 'Estimated: nodes found per hour × what they sell for (after the cut, capped by demand)', fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'nodes_h', label: 'Nodes / hour', num: true, fmt: (r) => num(r.nodes_h) },
    { k: 'value_node', label: 'Per node', num: true, fmt: (r) => money(r.value_node) },
    { k: 'mix', label: 'Nodes', fmt: (r) => r.mix.slice(0, 4).map((x) => `${colorDot(x.color)}${esc(x.node)} <span class="muted small">${x.spawns}</span>`).join('<br>'), sortVal: (r) => r.mix.length },
    { k: 'skill', label: 'Skill-ups / hour', num: true, fmt: (r) => Object.entries(r.skillups_h).map(([k, v]) => `${num(v)} <span class="muted small">${esc(k)}</span>`).join('<br>') || '—', sortVal: (r) => Object.values(r.skillups_h).reduce((a, b) => a + b, 0) },
    { k: 'loop_minutes', label: 'Loop', num: true, fmt: (r) => `${r.loop_minutes} min <span class="muted small">${num(r.loop_yards)} yd</span>` },
    { k: 'proven_share', label: 'Proven prices', num: true, fmt: (r) => pct(r.proven_share, false) },
    ...tripCols(d.routes),
  ], {
    rowId: (r) => r.map_id + r.professions.join(), defaultSort: { k: 'gold_h', asc: false },
    empty: 'No routes yet for your professions and skill.',
    expand: (r) => `<div class="route-detail"><div>${routeSvg(r.waypoints)}</div><div>
      <table class="reagents"><thead><tr><th>You get</th><th class="num">Per hour</th><th class="num">Each</th><th class="num">Gold / hour</th></tr></thead><tbody>
      ${r.items.map((i) => `<tr><td>${itemCell({ key: String(i.item_id), name: i.name, quality: 'COMMON' })}${i.proven ? '' : ' <span class="tag warn">unproven</span>'}${i.demand_capped ? ' <span class="tag warn" title="More than the market buys in a few days: the extra is valued at vendor price">more than sells</span>' : ''}</td><td class="num">${num(i.units_h, 1)}</td><td class="num">${money(i.unit_value)}</td><td class="num">${money(i.value_h)}</td></tr>`).join('')}
      </tbody></table>
      <p class="small">${r.mix.map((x) => `${colorDot(x.color)}${esc(x.node)} (skill ${x.skill}, ${money(x.value_node)} per node, ${x.spawns} spots on the loop)`).join(' · ')}</p>
      ${r.mailbox ? `<p class="small">Nearest ${mailText(r.mailbox)} <span class="muted">(to mail home what you've gathered)</span></p>` : ''}</div></div>`,
  });
  $('#gather-more').hidden = false;
  $('#leveling').innerHTML = Object.entries(d.leveling).map(([prof, rows]) => `<h4>${esc(prof)}</h4>${rows.length ? `<ol class="small">${rows.slice(0, 5).map((x) => `<li><b>${esc(x.zone)}</b>: ~${num(x.skillups_h)} skill-ups an hour, ${money(x.gold_h)}/h</li>`).join('')}</ol>` : '<p class="muted small">Nothing gives skill-ups at your level here.</p>'}`).join('') || '<p class="muted small">No gathering professions.</p>';
  $('#unlocks').innerHTML = d.unlocks.length ? `<ul class="small">${d.unlocks.map((u) => `<li><b>${esc(u.profession)} ${u.skill}</b> <span class="muted">(+${u.points_away})</span>: ${esc(u.node)}, about ${money(u.value_node)} per node${u.best_zone ? `, most in ${esc(u.best_zone)}` : ''}</li>`).join('')}</ul>` : '<p class="muted small">Nothing new to unlock.</p>';
  const pnames = Object.fromEntries(state.status.professions.map((x) => [x.id, x.name]));
  const tr = Object.entries(d.trainers || {});
  $('#trainers').innerHTML = tr.length ? `<ul class="small">${tr.map(([pid, rows]) => `<li><b>${esc(pnames[pid] || '#' + pid)}</b>: ${rows.map((t) => `${esc(t.name)} <span class="muted">${esc(t.zone)} (${(t.x / 10).toFixed(0)}, ${(t.y / 10).toFixed(0)})</span>`).join(' · ')}</li>`).join('')}</ul><p class="muted small">Ranks: Journeyman (to 150) from skill 50 and level 10, Expert (to 225) from 125 and level 20, Artisan (to 300) from 200 and level 35.</p>` : '<p class="muted small">No trainers known for your professions yet.</p>';
  $('#skin-card').hidden = !d.skinning.length;
  table('skinning', d.skinning, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${zoneFlag(r.zone_flag)}` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'value_skin', label: 'Per skin', num: true, fmt: (r) => money(r.value_skin) },
    { k: 'mobs', label: 'Skin these', fmt: (r) => r.mobs.slice(0, 4).map((m) => `${colorDot(m.color)}${esc(m.name)} <span class="muted small">lvl ${m.level}</span>`).join('<br>'), sortVal: (r) => r.mobs.length },
    ...tripCols(d.skinning),
  ], { rowId: (r) => r.map_id, defaultSort: { k: 'gold_h', asc: false } });
  $('#fish-card').hidden = !d.fishing.length;
  table('fishing', d.fishing, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${zoneFlag(r.zone_flag)} <span class="muted small">skill ${r.skill}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'value_catch', label: 'Per catch', num: true, fmt: (r) => money(r.value_catch) },
    { k: 'catch_rate', label: 'Landed', num: true, title: 'Below the zone\'s skill some fish get away', fmt: (r) => pct(r.catch_rate, false) },
  ], { rowId: (r) => r.zone, defaultSort: { k: 'gold_h', asc: false } });
  const pools = d.pools || [];
  $('#pools-head').hidden = !pools.length;
  if (pools.length) $('#fish-card').hidden = false;
  table('pools', pools, [
    { k: 'zone', label: 'Zone', fmt: (r) => `<b>${esc(r.zone)}</b>${r.here ? ' <span class="tag own">you are here</span>' : ''} <span class="muted small">skill ${r.skill}</span><span class="sub">${esc(r.pools.join(', '))}</span>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, title: 'Estimate: pools found per hour × catches per pool × what they sell for (after the cut, capped by demand)', fmt: (r) => `<b>~${money(r.gold_h)}</b>` },
    { k: 'pools_h', label: 'Pools / hour', num: true, fmt: (r) => `${num(r.pools_h)}<div class="sub">${num(r.catches_h)} catches</div>` },
    { k: 'value_catch', label: 'Per catch', num: true, fmt: (r) => money(r.value_catch) },
    { k: 'catch_rate', label: 'Landed', num: true, title: 'Below the zone\'s skill some fish get away', fmt: (r) => pct(r.catch_rate, false) },
    { k: 'loop_minutes', label: 'Loop', num: true, fmt: (r) => `${r.loop_minutes} min <span class="muted small">${num(r.loop_yards)} yd</span>` },
    ...tripCols(pools),
  ], {
    rowId: (r) => 'pool' + r.map_id, defaultSort: { k: 'gold_h', asc: false },
    expand: (r) => `<div class="route-detail"><div>${routeSvg(r.waypoints)}</div><div>
      <table class="reagents"><thead><tr><th>You get</th><th class="num">Per hour</th><th class="num">Each</th><th class="num">Gold / hour</th></tr></thead><tbody>
      ${r.items.map((i) => `<tr><td>${itemCell({ key: String(i.item_id), name: i.name, quality: 'COMMON' })}${i.proven ? '' : ' <span class="tag warn">unproven</span>'}${i.demand_capped ? ' <span class="tag warn" title="More than the market buys in a few days: the extra is valued at vendor price">more than sells</span>' : ''}</td><td class="num">${num(i.units_h, 1)}</td><td class="num">${money(i.unit_value)}</td><td class="num">${money(i.value_h)}</td></tr>`).join('')}
      </tbody></table><p class="small muted">Estimate: about ${d.assumptions.pool_catches} catches a pool, ${Math.round((d.assumptions.pool_active_share || 0) * 100)}% of the pool spots up at a time. Pool spots: forever-db.</p></div></div>`,
  });
  const a = d.assumptions;
  $('#gathering-notes').innerHTML = `Estimates, best used to compare zones: ${Math.round(a.node_competition * 100)}% of nodes taken by other players, travelling at ${a.speed_yards_per_sec} yards/s, ${a.gather_seconds}s per node, ${a.kill_rate} kills an hour, ${a.casts_per_hour} casts an hour (change these in My Character → Advanced). Node locations and zones: forever-db community data (GPL-3.0); yields: Classic loot tables and community reports. ${colorDot('orange')}always / ${colorDot('yellow')}usually / ${colorDot('green')}sometimes gives a skill point.`;
  $('#gathering-notes').hidden = false;
}

/* ---------- party ---------- */
function renderParty(p) {
  const names = Object.fromEntries(state.status.professions.map((x) => [x.id, x.name]));
  const seen = state.status.addon?.last_import?.party || [];
  const known = new Set(p.party.map((m) => `${m.name} ${m.surname}`.toLowerCase()));
  const missing = seen.filter((n) => !known.has(n.toLowerCase()));
  $('#party-msg').innerHTML = missing.length ? `In your party in game: ${missing.map((n) => `<b>${esc(n)}</b>`).join(', ')}. If they weren't added automatically, enter their name and surname above.` : '';
  $('#party-rows').innerHTML = p.party.length ? p.party.map((m) => `<div class="party-row"><span><b>${esc(m.name)} ${esc(m.surname)}</b>${m.level ? ` <span class="muted">level ${m.level}</span>` : ''}<span class="sub">${m.professions.map((x) => `${esc(names[x.id] || '#' + x.id)} ${x.skill}`).join(', ') || 'no professions'}${m.imported_at ? ` · read ${ago(m.imported_at)}` : ''}</span></span><button type="button" class="btn ghost icon-only" data-party-del="${esc(m.name)}|${esc(m.surname)}" title="Remove">✕</button></div>`).join('') : '<p class="muted small">Nobody yet.</p>';
  $$('#party-rows [data-party-del]').forEach((b) => {
    b.onclick = async () => {
      const [name, surname] = b.dataset.partyDel.split('|');
      const r = await api('party', { action: 'remove', name, surname });
      state.status.profile = r.profile; state.data = {};
      renderParty(r.profile);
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
    msg.innerHTML = '<span class="ok">Added.</span>';
    renderParty(r.profile);
  } catch (e) {
    msg.innerHTML = `<span class="error">${esc(e.message)}</span>`;
  }
}

/* ---------- flips ---------- */
async function loadFlips(force) {
  const nd = noData();
  if (nd) { $('#flips-table').innerHTML = `<div class="empty">${nd}</div>`; return; }
  const house = state.house.flips;
  const d = await cached(`flips:${house}`, `flips?house=${house}`, force);
  table('flips', provenOnly('flips', d.rows).rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, house) + goneTag(r, house) },
    { k: 'units', label: 'Buy', num: true, fmt: (r) => `${num(r.units)} <span class="muted">(${r.listings} listing${r.listings > 1 ? 's' : ''})</span>${r.market_share > 0.3 ? ` <span class="tag warn" title="Buys ${Math.round(r.market_share * 100)}% of everything listed: a market reset, riskier if others relist cheaper">${Math.round(r.market_share * 100)}% of market</span>` : ''}` },
    { k: 'buy_up_to', label: 'Buy up to', num: true, title: 'Buy every listing at or below this price', fmt: (r) => money(r.buy_up_to) },
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => money(r.cost) },
    { k: 'sell_price', label: 'Relist at', num: true, fmt: (r) => sellCell(r.sell_price, r) },
    { k: 'profit', label: 'Profit', num: true, title: 'After the auction house cut', fmt: (r) => `<b>${money(r.profit)}</b>` },
    { k: 'roi', label: 'Return', num: true, fmt: (r) => pct(r.roi, false) },
    { k: 'return_per_day', label: 'Return / day', num: true, title: 'Profit per gold, per day your gold is tied up (until it sells). Ranks quick, steady trades above slow ones.', fmt: (r) => pct(r.return_per_day, false) },
    { k: 'deposit', label: 'Deposit risk', num: true, title: 'Expected auction deposit lost on postings that expire unsold (already taken off the profit)', fmt: depositCell },
    { k: 'sold_price', label: 'Avg sold', num: true, title: 'Average price buyers actually paid', fmt: (r) => money(r.sold_price) },
    { k: 'sold_per_day', label: 'Sold / day', num: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'days_to_sell', label: 'Time to sell', num: true, fmt: days },
    { k: 'price_source', label: 'Priced from', fmt: sourceCell },
  ], { defaultSort: { k: 'profit', asc: false }, pinFirst: (r) => r.verified, empty: 'No proven flips meet your minimum profit and return right now.' });
}

/* ---------- vendor ---------- */
async function loadVendor(force) {
  const nd = noData();
  if (nd) { $('#vendor-table').innerHTML = `<div class="empty">${nd}</div>`; return; }
  const house = state.house.vendor;
  if ((state.opts.vendordir || 'sell') === 'buy') return loadVendorBuy(house, force);
  $('#vendor-intro').textContent = 'Listings cheaper than what a vendor pays for the item. Buy, then sell to any vendor. No risk, no auction house cut.';
  const d = await cached(`vendor:${house}`, `vendor?house=${house}`, force);
  table('vendor', d.rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, house) + goneTag(r, house) },
    { k: 'units', label: 'Units', num: true, fmt: (r) => num(r.units) },
    { k: 'min_price', label: 'Cheapest', num: true, fmt: (r) => money(r.min_price) },
    { k: 'vendor_price', label: 'Vendor pays', num: true, fmt: (r) => money(r.vendor_price) },
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => money(r.cost) },
    { k: 'profit', label: 'Profit', num: true, fmt: (r) => `<b>${money(r.profit)}</b>` },
  ], { defaultSort: { k: 'profit', asc: false }, empty: 'Nothing is listed below vendor price right now. These get bought fast, so check often.' });
}

// goods an NPC vendor sells that buyers here pay more for (forever-db's vendor lists, proven sales only)
async function loadVendorBuy(house, force) {
  $('#vendor-intro').textContent = 'Goods an NPC vendor sells that buyers on this auction house have paid more for. '
    + 'Buy from the vendor, post at what buyers paid. Only everyday goods (3+ vendors stock them without a limit; no herbs, recipes or goods sold a few at a time), proven sales, about two days of demand.';
  const d = await cached(`vendorbuy:${house}`, `vendor?dir=buy&house=${house}`, force);
  const where = (r) => (r.vendors || []).map((v) => `${esc(v.name)}${v.sub ? ` &lt;${esc(v.sub)}&gt;` : ''}, ${esc(v.zone || '?')}`
    ).slice(0, 2).join('<br>') + (r.vendor_count > 2 ? `<br><span class="muted small">+${r.vendor_count - 2} more vendors</span>` : '');
  table('vendor', d.rows, [
    { k: 'name', label: 'Item', fmt: (r) => itemCell(r, house) },
    { k: 'vendors', label: 'Sold by', fmt: where },
    { k: 'vendor_price', label: 'Vendor price', num: true, fmt: (r) => money(r.vendor_price) },
    { k: 'sell_price', label: 'Buyers pay', num: true, fmt: (r) => money(r.sell_price) },
    { k: 'units', label: 'Units', num: true, fmt: (r) => `${num(r.units)}<div class="sub">${r.sold_per_day != null ? num(Math.round(r.sold_per_day * 10) / 10) + '/day sell' : ''}</div>` },
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => money(r.cost) },
    { k: 'profit', label: 'Profit', num: true, fmt: (r) => `<b>${money(r.profit)}</b>` },
  ], { defaultSort: { k: 'profit', asc: false }, empty: 'No vendor goods sell for more here right now (proven sales only).' });
}

/* ---------- farming: gold or XP an hour ---------- */
const perHour = (v) => v != null ? `${num(Math.round(v))}<span class="muted small">/h</span>` : '—';
function xpStateText(xs) {
  if (!xs) return '';
  const bits = [`Level ${xs.level}`];
  if (xs.xp_max) bits.push(`${num(xs.xp)} / ${num(xs.xp_max)} XP`);
  if (xs.rested) bits.push(`<b>${num(xs.rested)} rested XP</b> (kill XP doubled until it's used up)`);
  if (xs.ts) bits.push(`<span class="muted">from the addon ${ago(xs.ts)}</span>`);
  else bits.push('<span class="muted">XP and rested come from the addon (log in with it once)</span>');
  if (xs.measured_kills >= 10 && Math.abs(xs.ratio - 1) > 0.02) bits.push(`<span class="muted">your kills give ${Math.round(xs.ratio * 100)}% of the formula's XP (measured over ${xs.measured_kills})</span>`);
  return bits.join(' · ');
}
function trackButton(id, name) {
  return `<button class="btn" data-track="${id}" data-track-name="${esc(name)}" title="The addon paths you to the nearest spawn after its next sync (/reload)">Track in game</button>`;
}
async function trackCreature(id, name, btn) {
  try {
    const r = await api('track', { kind: 'creature', id: Number(id), name });
    state.status.profile = r.profile;
    if (btn) { btn.textContent = r.synced ? 'Sent: /reload in game' : 'Saved: sync the addon'; btn.disabled = true; }
  } catch (e) { if (btn) btn.textContent = e.message; }
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-track]');
  if (b) { e.stopPropagation(); trackCreature(b.dataset.track, b.dataset.trackName, b); }
}, true);
// how a creature meets you: neutral ones won't attack first; the other faction's are PvP-flagged NPCs
function reactionText(r) {
  if (r === 'neutral') return ' · <span title="Won\'t attack you first">neutral</span>';
  if (r === 'Alliance' || r === 'Horde') return ` · <span title="Fights for the ${r}">${r}</span>`;
  return '';
}

// contested zones (both factions quest there) and the other faction's land, shown, never re-ranked
function zoneFlag(f) {
  if (!f) return '';
  if (f === 'contested') return ' <span class="tag" title="Contested zone: both factions quest here. On a PvP ruleset players of the other faction can attack you.">contested</span>';
  return ` <span class="tag warn" title="The other faction's zone: its guards attack you">${esc(f)}</span>`;
}
const mapPos = (x, y) => `${(x / 10).toFixed(0)}, ${(y / 10).toFixed(0)}`;
// the nearest mailbox to a loop (yours or a neutral town's), as the crow flies
function mailText(m) {
  return m ? `<span title="The nearest mailbox to the loop, in your faction's or a neutral town; straight-line distance">mailbox ${esc(m.zone || '')} (${mapPos(m.x, m.y)}), ~${num(m.yards)} yd</span>` : '';
}
function zonesText(list, level) {
  if (!list || !list.length) return '';
  return `<div class="small">Zones for level ${esc(level)}: ${list.map((z) => `${esc(z.zone)} <span class="muted">${z.lo}–${z.hi}</span>${zoneFlag(z.flag)}`).join(' · ')}</div>`;
}
// a quest's turn-in, objective and reward items (row expand)
function questDetail(r) {
  const parts = [];
  if (r.objective) parts.push(`<p class="small"><b>To do:</b> ${esc(r.objective)}</p>`);
  const e = r.ender;
  if (e && e.npc) parts.push(`<p class="small"><b>Turn in:</b> ${esc(e.name)} · ${esc(e.zone || '')} (${mapPos(e.x, e.y)})${zoneFlag(e.flag)}</p>`);
  else if (e && e.object) parts.push('<p class="small"><b>Turn in:</b> at an object</p>');
  if ((r.rewards || []).length) {
    parts.push(`<p class="small"><b>Reward items</b> <span class="muted">(estimated value: vendor price, or what buyers pay on the auction house for ones you can sell there)</span>: ${r.rewards.map((it) => `${esc(it.name)} ${money(it.value)}${it.choice ? ` <span class="muted small">${it.best ? 'choice, the best' : 'choice'}</span>` : ''}${it.proven === false ? ' <span class="tag warn">unproven</span>' : ''}`).join(' · ')}</p>`);
  }
  return parts.join('') || '<p class="muted small">Nothing more known about this quest.</p>';
}

function dropsText(r, n = 3) {
  // the encyclopedia sends a drop's chance as `chance`, Farming as `rate`
  return (r.drops || []).slice(0, n).map((x) => {
    const ch = x.chance ?? x.rate;
    const pct = typeof ch === 'number' ? ` <span class="muted small">${(ch * 100).toFixed(ch < 0.01 ? 1 : 0)}%</span>` : '';
    return `<span class="q-${esc(x.quality || 'COMMON')}">${esc(x.name)}</span>${pct}`;
  }).join(', ');
}
// "Getting there" from where you are (the addon's last location), only when the app knows it
function tripCols(rows) {
  if (!(rows || []).some((r) => r.trip)) return [];
  return [{
    k: 'trip', label: 'Getting there', num: true, sortVal: (r) => (r.trip ? r.trip.min : 1e9),
    title: 'From where you are (the addon\'s last location): walking, your flight paths, boats and zeppelins. An estimate.',
    fmt: (r) => (r.trip ? `~${r.trip.min < 1 ? '&lt;1' : Math.round(r.trip.min)} min${r.trip.via ? `<div class="sub" title="${esc((r.trip.steps || []).join(' · '))}">${esc(r.trip.via)}</div>` : ''}` : '<span class="muted">no way known</span>'),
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
  if (d.has_data === false) return 'No creature data yet (forever-db downloads on the next refresh).';
  return `No creatures worth farming at level ${esc(d.level)}: nothing in the data around that level. Try another level in the "At level" box.`;
}
async function loadFarming(force) {
  const mode = state.opts.farmMode;
  const lvl = $('#farm-level').value;
  const qsort = state.opts.questSort === 'gold' ? 'gold' : 'xp';
  $('#quest-sort').hidden = mode !== 'quests';
  const params = new URLSearchParams();
  if (lvl) params.set('level', lvl);
  if (mode === 'quests' && qsort === 'gold') params.set('sort', 'gold');
  const q = params.toString() ? `?${params}` : '';
  const d = await cached(`farming:${mode}:${lvl}${mode === 'quests' ? ':' + qsort : ''}`, (mode === 'xp' ? 'xp' : mode === 'quests' ? 'quests' : 'farming') + q, force);
  if (!$('#farm-level').value && d.level) $('#farm-level').placeholder = d.level;
  const zones = zonesText(d.zones_for_level, d.level);
  if (mode === 'quests') {
    // "Most gold" / "Most XP" picks the order: a column sort picked earlier gives way to it
    if (state.questSortShown && state.questSortShown !== qsort) delete state.sort.farming;
    state.questSortShown = qsort;
    $('#farming-meta').innerHTML = `${xpStateText(d.xp_state)}${d.to_level ? ` · ${num(d.to_level)} XP to level ${d.level + 1}` : ''} · <span class="muted">Quests you can take, from forever-db: your faction's (your class's and race's once the character import or the addon has told the app), none whose earlier quests you can't have done yet; the addon also hides the ones you've done. XP at your level: full until you're 6 levels above a quest, then less. Gold: money plus reward items (an estimate; with a choice, the best one). Time: what players took where measured, else an estimate (~) from what the quest asks for, your kill speed and the way from the giver to the objectives and back. Click a quest for what it asks, where you hand it in and its rewards.</span>${zones}`;
    table('farming', d.rows, [
      { k: 'name', label: 'Quest', fmt: (r) => `<b>${esc(r.name)}</b>${r.later ? ` <span class="tag warn">at level ${r.min_level}</span>` : ''}<div class="sub">${r.giver ? `${esc(r.giver.name)} · ${esc(r.giver.zone)} (${mapPos(r.giver.x, r.giver.y)})${zoneFlag(r.giver.flag)}` : 'started from an object or item'}</div>${r.ender && r.ender.npc && (!r.giver || r.ender.npc !== r.giver.npc) ? `<div class="sub">turn in: ${esc(r.ender.name)} · ${esc(r.ender.zone || '')}</div>` : ''}${questStopsText(r) ? `<div class="sub">${esc(questStopsText(r))}</div>` : ''}` },
      { k: 'level', label: 'Level', num: true, fmt: (r) => `${r.level}<div class="sub">from ${r.min_level}</div>` },
      { k: 'xp', label: 'XP now', num: true, fmt: (r) => `<b>${num(r.xp)}</b>${r.xp < r.xp_full ? `<div class="sub" title="Less XP: you're over 5 levels above it">of ${num(r.xp_full)}</div>` : ''}` },
      { k: 'gold', label: 'Gold', num: true, title: 'Money plus reward items, estimated: vendor price, or what buyers pay on the auction house for items you can sell there; with a choice of items, the best one', fmt: (r) => r.gold ? `${money(r.gold)}${r.items_value ? `<div class="sub">${r.money ? `${money(r.money)} + ` : ''}items ${money(r.items_value)} (est.)</div>` : ''}` : '—' },
      { k: 'minutes', label: 'Time', num: true, sortVal: (r) => r.minutes ?? 1e9, fmt: (r) => r.minutes ? (r.est ? `~${r.minutes} min<div class="sub" title="${esc(questStopsText(r))}">estimate${r.travel_min >= 1 ? `, ${r.travel_min} min of it getting around` : ''}</div>` : `${r.minutes} min<div class="sub">${num(r.runs)} run${r.runs === 1 ? '' : 's'} measured</div>`) : '<span class="muted">no estimate</span>' },
      { k: 'xp_h', label: 'XP / hour', num: true, fmt: (r) => r.xp_h ? `${r.est ? '~' : ''}${num(r.xp_h)}` : '—' },
      { k: 'gold_h', label: 'Gold / hour', num: true, title: 'Gold (money and reward items, estimated) over the time players took', fmt: (r) => r.gold_h ? money(r.gold_h) : '—' },
      ...tripCols(d.rows),
      { k: 'track', label: '', fmt: (r) => r.giver ? trackButton(r.giver.npc, r.giver.name) : '' },
    ], { defaultSort: { k: qsort === 'gold' ? 'gold' : 'xp', asc: false }, rowId: (r) => r.id, expand: questDetail, empty: d.has_data ? 'No quests you can take around this level.' : 'No quest data yet (forever-db downloads on the next refresh).' });
    return;
  }
  if (mode === 'xp') {
    $('#farming-meta').innerHTML = xpStateText(d.xp_state) + (d.to_level ? ` · ${num(d.to_level)} XP to level ${d.level + 1}` : '') + zones;
    table('farming', d.rows, [
      { k: 'name', label: 'Creature', fmt: (r) => `<b>${esc(r.name)}</b>${r.sub ? ` <span class="muted small">&lt;${esc(r.sub)}&gt;</span>` : ''}<div class="sub">${esc(r.zone || '')}${zoneFlag(r.zone_flag)} · ${r.spawns} spawns</div>` },
      { k: 'max_level', label: 'Level', num: true, fmt: (r) => r.min_level === r.max_level ? r.max_level : `${r.min_level}–${r.max_level}` },
      { k: 'xp', label: 'XP / kill', num: true, fmt: (r) => num(r.xp) },
      { k: 'kills_h', label: 'Kills / h', num: true, fmt: (r) => `${num(r.kills_h)}<div class="sub">${r.kill_s}s each${r.measured ? ' (measured)' : ''}</div>` },
      { k: 'xp_h', label: 'XP / hour', num: true, fmt: (r) => `<b>${num(r.xp_h)}</b>${r.xp_h_rested > r.xp_h ? `<div class="sub">${num(r.xp_h_rested)} with rest</div>` : ''}` },
      { k: 'to_level', label: 'To level', num: true, sortVal: (r) => d.to_level && r.xp_h ? d.to_level / r.xp_h : null, fmt: (r) => d.to_level && r.xp_h ? hoursText(d.to_level / r.xp_h) : '—' },
      { k: 'gold_h', label: 'Gold / h too', num: true, fmt: (r) => money(r.gold_h) },
      ...tripCols(d.rows),
      { k: 'track', label: '', fmt: (r) => trackButton(r.npc_id, r.name) },
    ], { defaultSort: { k: 'xp_h', asc: false }, rowId: (r) => r.npc_id, empty: farmEmpty(d) });
    return;
  }
  $('#farming-meta').innerHTML = `Level ${d.level}${d.combat && d.combat.kills ? ` · kill speed measured over ${num(d.combat.kills)} kills` : ' · kill speed: level model until the addon has measured 10 of your fights'}${zones}`;
  table('farming', d.rows, [
    { k: 'name', label: 'Creature', fmt: (r) => `<b>${esc(r.name)}</b><div class="sub">${esc(r.zone || '')}${zoneFlag(r.zone_flag)} · ${r.spawns} spawns · ${num(r.kills_recorded)} kills recorded${r.mailbox ? ` · ${mailText(r.mailbox)}` : ''}</div>` },
    { k: 'max_level', label: 'Level', num: true, fmt: (r) => r.min_level === r.max_level ? r.max_level : `${r.min_level}–${r.max_level}` },
    { k: 'value_kill', label: 'Per kill', num: true, fmt: (r) => `${money(r.value_kill)}<div class="sub">${money(r.money)} coin${r.money_estimated ? ' (est.)' : ''}</div>` },
    { k: 'kills_h', label: 'Kills / h', num: true, fmt: (r) => `${num(r.kills_h)}<div class="sub">${r.limited_by}</div>` },
    { k: 'gold_h', label: 'Gold / hour', num: true, fmt: (r) => `<b>${money(r.gold_h)}</b>` },
    { k: 'drops', label: 'Best drops', fmt: (r) => dropsText(r) },
    ...tripCols(d.rows),
    { k: 'track', label: '', fmt: (r) => trackButton(r.npc_id, r.name) },
  ], { defaultSort: { k: 'gold_h', asc: false }, rowId: (r) => r.npc_id, empty: farmEmpty(d) });
}

/* ---------- encyclopedia ---------- */
function bestiaryQuery() {
  const [sort, then] = ($('#bsort').value || 'ease:gold_h').split(':');
  const qs = new URLSearchParams({ q: $('#bq').value.trim(), sort, then });
  for (const [id, k] of [['#blo', 'lo'], ['#bhi', 'hi'], ['#brank', 'rank'], ['#btype', 'type'], ['#bzone', 'zone'], ['#blevel', 'level']]) {
    if ($(id).value !== '') qs.set(k, $(id).value);
  }
  if ($('#bdrops').checked) qs.set('drops', '1');
  return qs.toString();
}
async function loadBestiary(force) {
  const qs = bestiaryQuery();
  const d = await cached(`bestiary:${qs}`, `bestiary?${qs}`, force);
  if ($('#btype').options.length <= 1 && d.types) $('#btype').insertAdjacentHTML('beforeend', d.types.map((t) => `<option>${esc(t)}</option>`).join(''));
  if ($('#bzone').options.length <= 1 && d.zones) $('#bzone').insertAdjacentHTML('beforeend', d.zones.map(([id, n]) => `<option value="${id}">${esc(n)}</option>`).join(''));
  if (!$('#blevel').value) $('#blevel').placeholder = d.level;
  $('#bestiary-meta').innerHTML = `${num(d.total)} creatures${d.total > d.rows.length ? `, showing the first ${d.rows.length}` : ''} · ${xpStateText(d.xp_state)}`;
  const then = ($('#bsort').value || '').split(':')[1] || 'gold_h';
  table('bestiary', d.rows, [
    { k: 'name', label: 'Creature', fmt: (r) => `<b>${esc(r.name)}</b>${r.sub ? ` <span class="muted small">&lt;${esc(r.sub)}&gt;</span>` : ''}${r.rank ? ` <span class="tag ${r.rank === 4 || r.rank === 2 ? 'warn' : ''}">${esc(r.rank_name)}</span>` : ''}<div class="sub">${esc(r.dungeon ? 'Inside ' + r.dungeon : (r.zone || 'unknown zone'))}${r.type ? ' · ' + esc(r.type) : ''}${reactionText(r.reaction)}</div>` },
    { k: 'max_level', label: 'Level', num: true, fmt: (r) => r.min_level === r.max_level ? (r.max_level ?? '?') : `${r.min_level}–${r.max_level}` },
    { k: 'ease', label: 'Ease', num: true, fmt: (r) => `<span class="ease ease-${esc(r.ease_label.replace(' ', '-').toLowerCase())}">${esc(r.ease_label)}</span><div class="sub">${r.kill_s}s a kill</div>` },
    { k: 'value_kill', label: 'Per kill', num: true, fmt: (r) => money(r.value_kill) },
    { k: 'gold_h', label: 'Gold / h', num: true, fmt: (r) => then === 'gold_h' ? `<b>${money(r.gold_h)}</b>` : money(r.gold_h) },
    { k: 'xp', label: 'XP / kill', num: true, fmt: (r) => r.xp ? num(r.xp) : '<span class="muted">grey</span>' },
    { k: 'xp_h', label: 'XP / h', num: true, fmt: (r) => r.xp_h ? `${then === 'xp_h' ? '<b>' : ''}${num(r.xp_h)}${then === 'xp_h' ? '</b>' : ''}${r.xp_h_rested > r.xp_h ? `<div class="sub">${num(r.xp_h_rested)} rested</div>` : ''}` : '—' },
    { k: 'drops', label: 'Drops', fmt: (r) => dropsText(r) },
  ], { serverFiltered: true, rowId: (r) => r.npc_id, expand: (r) => { setTimeout(() => loadCreature(r.npc_id), 0); return `<div id="cr-${r.npc_id}" class="creature"><span class="spinner"></span> Loading…</div>`; },
       empty: d.has_data === false ? 'No creature data yet (forever-db downloads on the next refresh).' : 'No creature matches these filters.' });
}
const SRC_LABEL = { rec: ['recorded', 'WoW: Forever kill recordings (20+ kills)'], few: ['few kills', 'WoW: Forever recordings of fewer than 20 kills'], db: ['classic', '1.12 server databases (no Forever recordings yet)'] };
async function loadCreature(id) {
  const el = $(`#cr-${id}`);
  if (!el) return;
  const lvl = $('#blevel').value;
  let c;
  try { c = await api(`creature?id=${id}${lvl ? '&level=' + lvl : ''}`); } catch (e) { el.textContent = e.message; return; }
  const drops = (c.drops || []).map((x) => `<tr><td><span class="item q-${esc(x.quality || 'COMMON')}" data-item="${x.item_id}">${esc(x.name)}</span>${x.grey ? ' <span class="muted small">vendor</span>' : ''}</td><td class="num">${(x.chance * 100).toFixed(x.chance < 0.01 ? 2 : 1)}%</td><td><span class="tag" title="${esc(SRC_LABEL[x.src]?.[1] || '')}">${esc(SRC_LABEL[x.src]?.[0] || x.src)}</span>${x.of ? ` <span class="muted small">${x.seen}/${x.of}</span>` : ''}</td><td class="num">${money(x.unit)}</td><td class="num">${money(x.value)}</td><td class="num">${money(x.value * c.kills_h)}</td></tr>`).join('');
  const zones = (c.zones || []).slice(0, 8).map(([, n, k]) => `${esc(n)} <span class="muted small">${k}</span>`).join(' · ');
  const moves = (c.spells || []).length ? c.spells.map(([s, n]) => `${esc(s)} <span class="muted small">×${n}</span>`).join(' · ') : '<span class="muted">None seen yet. The addon records the spells creatures cast at you (or at anyone you target) and they appear here after a sync.</span>';
  el.innerHTML = `<div class="grid2">
    <div>
      <p>${c.rank_name} · level ${c.min_level === c.max_level ? c.max_level : `${c.min_level}–${c.max_level}`}${c.type ? ` · ${esc(c.type)}${c.family ? ' (' + esc(c.family) + ')' : ''}` : ''}${c.dungeon ? ` · inside ${esc(c.dungeon)}` : ''}${reactionText(c.reaction)}</p>
      <p><b>Coin</b> ${money(c.money)}${c.money_range ? ` <span class="muted small">(${money(c.money_range[0])}–${money(c.money_range[1])})</span>` : ' <span class="muted small">(estimate for its level)</span>'} · <b>per kill</b> ${money(c.value_kill)} · <b>${money(c.gold_h)}/h</b> at ${num(c.kills_h)} kills an hour (${c.limited_by})</p>
      <p><b>XP</b> ${c.xp ? `${num(c.xp)} a kill · ${num(c.xp_h)}/h${c.xp_h_rested > c.xp_h ? ` (${num(c.xp_h_rested)}/h while rested)` : ''}` : 'none at this level (grey)'} · <b>${esc(c.ease_label)}</b>: ${c.fight_s}s fights, ${c.kill_s}s a kill with looting and walking</p>
      <p><b>Lives in</b> ${zones || '—'}${c.respawn_s ? ` · respawns in about ${Math.round(c.respawn_s / 60)} min` : ''}</p>
      ${c.note ? `<p class="muted">📌 ${esc(c.note)}</p>` : ''}
      <p><b>Moves seen</b> ${moves}</p>
      <p>${trackButton(c.npc_id, c.name)} <a class="btn ghost" href="https://www.wowhead.com/classic/npc=${c.npc_id}" target="_blank" rel="noopener noreferrer" title="Opens Wowhead's page (3D model viewer) in your browser">Wowhead ↗</a> <span class="muted small">Rotatable 3D model: the addon's Encyclopedia tab.</span></p>
    </div>
    <div><table class="small"><thead><tr><th>Drop</th><th class="num">Chance</th><th>Source</th><th class="num">Each</th><th class="num">Per kill</th><th class="num">Per hour</th></tr></thead><tbody>${drops || '<tr><td colspan="6" class="muted">No drop data.</td></tr>'}</tbody></table>
    ${c.world_value ? `<p class="muted small">Plus random world drops worth about ${money(c.world_value)} a kill at this level (pooled over every recorded kill nearby).</p>` : ''}</div>
  </div>`;
}

/* ---------- arbitrage ---------- */
async function loadArbitrage(force) {
  const nd = noData();
  if (nd) { $('#arbitrage-table').innerHTML = `<div class="empty">${nd}</div>`; return; }
  const d = await cached('arbitrage', 'arbitrage', force);
  const fac = state.status.profile.faction === 'horde' ? 'Horde AH' : 'Alliance AH';
  table('arbitrage', provenOnly('arbitrage', d.rows).rows, [
    { k: 'name', label: 'Item', fmt: (r) => { const h = r.direction === 'blackwater_to_home' ? 'blackwater' : 'home'; return itemCell(r, h) + goneTag(r, h); } },
    { k: 'direction', label: 'Route', fmt: (r) => r.direction === 'blackwater_to_home' ? `Blackwater → ${fac}` : `${fac} → Blackwater` },
    { k: 'units', label: 'Units', num: true, fmt: (r) => num(r.units) },
    { k: 'buy_up_to', label: 'Buy up to', num: true, fmt: (r) => money(r.buy_up_to) },
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => money(r.cost) },
    { k: 'sell_price', label: 'Sell at', num: true, title: 'What buyers actually paid there, but no higher than just under the competition you would have to beat', fmt: (r) => sellCell(r.sell_price, r) },
    { k: 'profit', label: 'Profit', num: true, title: "After the selling house's cut", fmt: (r) => `<b>${money(r.profit)}</b>` },
    { k: 'roi', label: 'Return', num: true, fmt: (r) => pct(r.roi, false) },
    { k: 'return_per_day', label: 'Return / day', num: true, title: 'Profit per gold, per day your gold is tied up (until it sells). Ranks quick, steady trades above slow ones.', fmt: (r) => pct(r.return_per_day, false) },
    { k: 'sold_per_day', label: 'Sold / day', num: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'deposit', label: 'Deposit risk', num: true, title: 'Expected auction deposit lost on postings that expire unsold (Blackwater deposits are 5x the faction rate)', fmt: depositCell },
    { k: 'days_to_sell', label: 'Time to sell', num: true, title: 'Including the units already listed below your price', fmt: days },
    { k: 'price_source', label: 'Priced from', fmt: sourceCell },
  ], { rowId: (r) => r.key + r.direction, defaultSort: { k: 'profit', asc: false }, pinFirst: (r) => r.verified, empty: 'No proven price gaps big enough to cover the auction house cut and deposits right now.' });
}

/* ---------- Forever markets ---------- */
async function loadForever(force) {
  const nd = noData();
  if (nd) { $('#crates-table').innerHTML = `<div class="empty">${nd}</div>`; hideSubCards('forever'); return; }
  const d = await cached('forever', 'forever', force);
  const el = $(`#crates-table`);
  if (el) el.dataset.loaded = '1';
  $('#favor-buys').innerHTML = `<p class="small"><b>Favor buys:</b> ${d.favor_buys.map((b) => `${esc(b.what)} <span class="muted">(${esc(String(b.favor))})</span>`).join(' · ')}</p>`;
  const src = (o) => `<span class="tag ${o.source === 'AH' ? 'ah' : o.source === 'Vendor' ? 'vendor' : 'craft'}">${esc(o.source)}</span>`;
  table('crates', d.crates, [
    { k: 'name', label: 'Crate', fmt: (r) => `${itemCell({ ...r, name: r.name.replace('Waylaid Crate: ', '') })}<span class="sub">${esc(r.tier)} · ${r.kind === 'crafted' ? 'crafted goods (double Favor)' : 'gathered goods'}</span>` },
    { k: 'favor', label: 'Favor', num: true, fmt: (r) => num(r.favor) },
    { k: 'crate_price', label: 'Crate', num: true, fmt: (r) => (r.crate_price ? `${money(r.crate_price)} <span class="muted small">(${num(r.crate_listed)})</span>` : '<span class="muted">not listed</span>') },
    { k: 'best', label: 'Cheapest bundle', fmt: (r) => `${r.best.qty} × ${itemCell({ key: String(r.best.item_id), name: r.best.name, quality: r.best.quality })} ${src(r.best)}`, sortVal: (r) => r.best.cost },
    { k: 'bundle_cost', label: 'Bundle cost', num: true, fmt: (r) => money(r.best.cost), sortVal: (r) => r.best.cost },
    { k: 'silver', label: 'Silver back', num: true, fmt: (r) => (r.silver ? money(r.silver) : '<span class="muted">—</span>') },
    { k: 'per_favor', label: 'Per Favor', num: true, title: 'Crate + bundle − silver back, per Favor', fmt: (r) => `<b>${money(r.per_favor)}</b>` },
    { k: 'per_favor_own', label: 'Per Favor (own crate)', num: true, title: 'If you already have the crate (they drop while gathering and questing)', fmt: (r) => money(r.per_favor_own) },
  ], {
    rowId: (r) => r.key, defaultSort: { k: 'per_favor', asc: true },
    empty: 'No crates or bundle materials are listed on your auction house right now.',
    expand: (r) => `<table class="reagents"><thead><tr><th>Bundle option</th><th class="num">Qty</th><th class="num">Each</th><th>From</th><th class="num">Total</th></tr></thead><tbody>
      ${r.bundles.map((o) => `<tr><td>${itemCell({ key: String(o.item_id), name: o.name, quality: o.quality })}</td><td class="num">${o.qty}</td><td class="num">${money(o.unit_cost)}</td><td>${src(o)}</td><td class="num">${money(o.cost)}</td></tr>`).join('')}
      </tbody></table>`,
  });

  $('#disenchant-card').hidden = false;
  $('#writs-card').hidden = false;
  $('#disenchant-meta').innerHTML = (d.has_enchanting ? '' : '<span class="warning-inline">Disenchanting needs the Enchanting profession (any skill level in Forever, according to player guides).</span> ')
    + 'Green, blue and purple gear listed for less than the enchanting materials it disenchants into, priced at what buyers pay for those materials (after the auction house cut). Uses the Classic disenchant tables, which players report are unchanged in Forever; results are random, so profit is an average over many items. Items the game won\'t disenchant (enchanter-made wands and similar) are excluded.';
  table('disenchant', d.disenchant, [
    { k: 'name', label: 'Item', fmt: (r) => `${itemCell(r)}${goneTag(r)}<span class="sub">item level ${r.item_level} · ${esc(r.item_class || '')}</span>` },
    { k: 'units', label: 'Buy', num: true, fmt: (r) => num(r.units) },
    { k: 'buy_up_to', label: 'Buy up to', num: true, fmt: (r) => money(r.buy_up_to) },
    { k: 'cost', label: 'Cost', num: true, fmt: (r) => money(r.cost) },
    { k: 'de_value', label: 'Disenchants into (avg)', num: true, fmt: (r) => sellCell(r.de_value, r) },
    { k: 'profit', label: 'Profit', num: true, fmt: (r) => `<b>${money(r.profit)}</b>` },
    { k: 'roi', label: 'Return', num: true, fmt: (r) => pct(r.roi, false) },
  ], {
    rowId: (r) => r.key, defaultSort: { k: 'profit', asc: false }, pinFirst: (r) => r.verified,
    empty: 'No gear is listed below its disenchant value right now.',
    expand: (r) => `<table class="reagents"><thead><tr><th>Material</th><th class="num">Chance</th><th class="num">Avg qty</th><th class="num">Price</th></tr></thead><tbody>
      ${r.outcomes.map((o) => `<tr><td>${itemCell({ key: String(o.item_id), name: o.name, quality: 'COMMON' })}</td><td class="num">${Math.round(o.chance * 1000) / 10}%</td><td class="num">${o.qty}</td><td class="num">${money(o.price)}</td></tr>`).join('')}
      </tbody></table>`,
  });

  loadContainers(force);

  table('writs', d.writs, [
    { k: 'name', label: 'Writ', fmt: (r) => itemCell(r) },
    { k: 'target', label: 'Asks for', fmt: (r) => (r.sealed_tier ? `<span class="muted">a random ${esc(r.sealed_tier)} order</span>` : r.target ? itemCell({ key: String(r.target.item_id), name: r.target.name, quality: 'COMMON' }) : '<span class="muted">unknown item</span>'), sortVal: (r) => r.target?.name || '' },
    { k: 'writ_price', label: 'Writ price', num: true, fmt: (r) => `${money(r.writ_price)} <span class="muted small">(${num(r.listed)})</span>` },
    { k: 'item_cost', label: 'Item cost', num: true, fmt: (r) => (r.item_cost ? `${money(r.item_cost)} ${src({ source: r.item_source })}` : '<span class="muted">—</span>') },
    { k: 'total', label: 'Total cost', num: true, fmt: (r) => `<b>${money(r.total)}</b>` },
  ], { rowId: (r) => r.key, defaultSort: { k: 'total', asc: true }, empty: 'No Craftsman\'s Writs are listed right now.' });
}

// clams, trunks and lockboxes: what's inside (estimate) against what they sell for
async function loadContainers(force) {
  // its own fetch (cached() would put a spinner over the crates table above)
  let d = state.data.containers;
  if (!d || force) {
    try { d = state.data.containers = await api('containers'); } catch (e) { $('#containers-table').innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  }
  const rows = d.rows.filter((r) => r.inside > 0 || r.sell > 0);
  $('#containers-card').hidden = !rows.length;
  $('#containers-meta').innerHTML = 'What a container holds on average (the 1.12 loot tables, or WoW: Forever\'s own records once 20 or more have been opened; each item at what buyers pay here after the cut, or a vendor\'s price) against what the container itself sells for. Estimates: contents are random.';
  table('containers', rows, [
    { k: 'name', label: 'Container', fmt: (r) => `${itemCell({ key: String(r.item_id), name: r.name, quality: r.quality || 'COMMON' })}${r.locked ? ' <span class="tag" title="Needs a key, Lockpicking (rogues) or a blacksmith\'s skeleton key">locked</span>' : ''}` },
    { k: 'verdict', label: 'Do', fmt: (r) => r.verdict === 'open' ? '<b>open it</b>' : '<b>sell it</b>' },
    { k: 'inside', label: 'Inside (est.)', num: true, fmt: (r) => `${money(r.inside)}${r.unknown ? `<div class="sub" title="Items whose odds aren't known count as nothing">${r.unknown} item${r.unknown === 1 ? '' : 's'} with unknown odds</div>` : ''}` },
    { k: 'sell', label: 'Sells for', num: true, fmt: (r) => `${money(r.sell)}${r.sell_proven ? '' : '<div class="sub">vendor or unproven</div>'}` },
    { k: 'contents', label: 'Best finds', fmt: (r) => (r.contents || []).slice(0, 3).map((c) => `${esc(c.name)} <span class="muted small">${(c.chance * 100).toFixed(c.chance < 0.01 ? 1 : 0)}%</span>`).join(', '), sortVal: (r) => (r.contents || []).length },
    { k: 'src', label: 'Odds from', fmt: (r) => r.src === 'rec' ? `Forever records <span class="muted small">${num(r.opens)} opened</span>` : '1.12 loot tables' },
  ], { rowId: (r) => r.item_id, defaultSort: { k: 'inside', asc: false }, empty: 'No container prices yet.' });
}

/* ---------- trends ---------- */
function hourProfile(el, profile, caption) {
  const head = caption ? `<h4>${caption}</h4>` : '';
  if (!profile) {
    el.innerHTML = `${head}<p class="muted small">Needs at least 2 days of snapshots (with enough sales). Leave the app running, or turn on background collection in Setup.</p>`;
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
  el.innerHTML = `${head}
    <div class="small">${summary} ${profile.items ? `<span class="muted">Based on ${profile.items} items that sell regularly.</span>` : ''}</div>
    <div class="hours" style="position:relative"><div class="hours-mid"></div>${bars}</div><div class="hours-axis">${axis}</div>`;
}

function signalOpportunity(r) {
  const out = [];
  for (const s of r.signals) {
    const proof = s.verified ? '' : ' <span class="tag warn" title="No confirmed recent sales at this price yet">unproven</span>';
    if (s.type === 'dip' && s.units) out.push(`Buy ${num(s.units)} for ${money(s.cost)}, relist ≈ ${money(s.target)} → <b>+${money(s.profit)}</b>${proof}`);
    if (s.type === 'range') out.push(s.units ? `Buy ${num(s.units)} for ${money(s.cost)}, sell ≈ ${money(s.sell_near)} → <b>+${money(s.profit)}</b>${proof}` : `Buy ≤ ${money(s.buy_below)}, sell ≈ ${money(s.sell_near)}`);
  }
  return out.join('<br>') || '<span class="muted">—</span>';
}

async function loadTrends(force) {
  const nd = noData();
  if (nd) { $('#trends-table').innerHTML = `<div class="empty">${nd}</div>`; return; }
  const house = state.house.trends;
  const d = await cached(`trends:${house}`, `trends?house=${house}&tz=${TZ}`, force);
  const since = d.first_ts ? new Date(d.first_ts * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '-';
  $('#trends-coverage').innerHTML = `${d.snapshots} snapshots over the last week (since ${esc(since)}), analysing ${num(d.liquid)} items that trade regularly (stackable goods, and gear with ${3}+ listings). An item needs about 12 hours of history before patterns are flagged.`;
  hourProfile($('#hour-profile'), d.profile, 'When is the auction house cheapest? (your local time)');

  const counts = {};
  d.rows.forEach((r) => r.signals.forEach((s) => { counts[s.type] = (counts[s.type] || 0) + 1; }));
  $('#signal-chips').innerHTML = [`<button class="chip ${state.signalFilter === 'all' ? 'on' : ''}" data-sig="all">All patterns<b>${d.rows.length}</b></button>`]
    .concat(Object.keys(SIGNALS).filter((k) => counts[k]).map((k) => `<button class="chip ${state.signalFilter === k ? 'on' : ''}" data-sig="${k}">${SIGNALS[k][0]}<b>${counts[k]}</b></button>`)).join('');
  const rec = d.track_record || {};
  $('#signal-legend').innerHTML = Object.entries(SIGNALS).map(([k, [l, t]]) => {
    const r = rec[k];
    const move = r && r.median_move != null ? (r.tone === 'buy' ? `, typical best resale to a real buyer within a day ${pct(r.median_move)}` : `, typical (median) price move a day later ${pct(r.median_move)}`) : '';
    const record = r && r.n ? `<div class="record">Track record on your auction house: worked ${r.hits} of ${r.n} times (${Math.round(r.rate * 100)}%)${move}.</div>` : '';
    return `<dt><b>${esc(l)}</b></dt><dd>${esc(t)}${record}</dd>`;
  }).join('') + '<dt></dt><dd class="muted small">"Worked", for a buy pattern: within a day someone actually paid 3%+ more than the price at the time, after the 5% cut. For a sell pattern: the market value fell 3%+ within a day. Patterns are logged automatically, so this fills in over the days the app runs.</dd>';

  const rows = d.rows.filter((r) => state.signalFilter === 'all' || r.signals.some((s) => s.type === state.signalFilter));
  table('trends', rows, [
    { k: 'name', label: 'Item', fmt: (r) => `${starCell(r)}${itemCell(r, house)}` },
    { k: 'strength', label: 'Patterns', fmt: (r) => r.signals.map(sigBadge).join(''), title: 'Hover a badge for details. Sorts by pattern strength (0-100, comparable across types).' },
    { k: 'price', label: 'Price', num: true, fmt: (r) => money(r.price) },
    { k: 'change_24h', label: '24h', num: true, fmt: (r) => pct(r.change_24h) },
    { k: 'change_7d', label: '7d', num: true, fmt: (r) => pct(r.change_7d) },
    { k: 'vs_median', label: `vs ${d.window_days}-day median`, num: true, fmt: (r) => pct(r.vs_median) },
    { k: 'spark', label: '3 days', fmt: (r) => sparkline(r.spark), sortVal: (r) => r.change_72h },
    { k: 'rsi', label: 'RSI', num: true, fmt: (r) => num(r.rsi) },
    { k: 'qty', label: 'Listed', num: true, fmt: (r) => num(r.qty) },
    { k: 'sold_per_day', label: 'Sold / day', num: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'opp', label: 'Opportunity', fmt: signalOpportunity, title: 'Expected profit of the buy signals, for your gold', sortVal: (r) => (r.rank || 0) + r.strength / 1000 },
  ], {
    defaultSort: { k: 'opp', asc: false },
    empty: d.snapshots < 12 ? `Collecting history: ${d.snapshots} of ~12 snapshots needed. Keep the app open (or turn on background collection in Setup); there's one snapshot per hour.` : 'No patterns in this category right now.',
  });
}

/* ---------- market (screener + watchlist): filtered on the server ---------- */
const MARKET_CHIPS = {
  all: 'Most listed', watch: '★ Watchlist', gainers: 'Top gainers 24h', losers: 'Top losers 24h', sellers: 'Fastest selling',
};
async function loadMarket(force) {
  const nd = noData();
  if (nd) { $('#market-table').innerHTML = `<div class="empty">${nd}</div>`; return; }
  const house = state.house.market;
  const chip = MARKET_CHIPS[state.marketFilter] ? state.marketFilter : 'all';
  const q = state.filters.market || '';
  const thin = state.marketThin ? 1 : 0;
  const d = await cached(`market:${house}:${chip}:${q}:${thin}`, `market?house=${house}&tz=${TZ}&chip=${chip}&thin=${thin}&q=${encodeURIComponent(q)}`, force);
  const wl = new Set(state.status.profile.watchlist);
  $('#market-holidays').innerHTML = (d.holidays || []).length ? `🎉 ${d.holidays.map((h) => `<b>${esc(h.name)}</b> ${h.now ? `on now${h.end ? `, until ${new Date(h.end * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' })}` : ''}` : `from ${new Date(h.start * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' })}${h.end ? ` (${Math.round((h.end - h.start) / 86400)} days)` : ''}`}`).join(' · ')} <span class="muted small" title="From the game's own holiday calendar (forever-db). Forever may run events on its own dates.">game calendar</span>` : '';
  $('#market-chips').innerHTML = Object.entries(MARKET_CHIPS).map(([k, l]) => `<button class="chip ${chip === k ? 'on' : ''}" data-mkt="${k}">${l}${k === 'watch' ? `<b>${wl.size}</b>` : ''}</button>`).join('')
    + `<label class="check small" style="margin-left:8px" title="Single-listing gear: its 'price' is one seller's ask, so changes there aren't market moves"><input type="checkbox" id="mkt-thin" ${thin ? 'checked' : ''}> include thin items</label>`
    + `<span class="muted small" style="margin-left:auto">Showing ${num(d.rows.length)} of ${num(d.total)}</span>`;
  $('#mkt-thin').onchange = (e) => { state.marketThin = e.target.checked; loadTab(); };
  const listed = (r) => (r.unlisted ? `<span class="muted" title="Not listed right now; last seen ${r.last_seen ? new Date(r.last_seen * 1000).toLocaleDateString() : 'never'}">not listed</span>` : num(r.qty));
  table('market', d.rows, [
    { k: 'name', label: 'Item', fmt: (r) => `${starCell(r)}${itemCell(r, house)}` },
    { k: 'price', label: 'Market value', num: true, fmt: (r) => money(r.price) },
    { k: 'min_price', label: 'Cheapest', num: true, fmt: (r) => money(r.min_price) },
    { k: 'change_24h', label: '24h', num: true, fmt: (r) => pct(r.change_24h) },
    { k: 'change_7d', label: '7d', num: true, fmt: (r) => pct(r.change_7d) },
    { k: 'spark', label: '3 days', fmt: (r) => sparkline(r.spark), sortVal: (r) => r.change_72h },
    { k: 'qty', label: 'Listed', num: true, fmt: listed },
    { k: 'sold_per_day', label: 'Sold / day', num: true, fmt: (r) => perDay(r.sold_per_day) },
    { k: 'sold_price', label: 'Avg sold', num: true, fmt: (r) => money(r.sold_price) },
    { k: 'signals', label: 'Patterns', fmt: (r) => r.signals.map(sigBadge).join(''), sortVal: (r) => r.strength },
  ], {
    serverFiltered: true, // search and chip filters run on the server
    // a search that hides every starred item isn't an empty watchlist
    empty: q ? `No items match "${esc(q)}".` : chip === 'watch' ? 'Your watchlist is empty. Click ☆ next to an item to add it.' : 'No items match.',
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
  $('#f-gold').value = p.gold;
  $('#f-known').checked = p.use_known_recipes;
  $('#f-other').checked = p.track_other_faction;
  $('#f-faction-cut').value = +(p.faction_cut * 100).toFixed(2);
  $('#f-bw-cut').value = +(p.blackwater_cut * 100).toFixed(2);
  $('#f-min-profit').value = p.min_profit_gold;
  $('#f-min-roi').value = Math.round(p.min_roi * 100);
  $('#f-max-crafts').value = p.max_crafts;
  $('#f-hist-days').value = p.history_days;
  $('#f-post-hours').value = String(p.post_hours);
  $('#f-dep-faction').value = +(p.deposit_faction * 100).toFixed(1);
  $('#f-dep-bw').value = +(p.deposit_blackwater * 100).toFixed(1);
  $('#f-competition').value = Math.round(p.node_competition * 100);
  $('#f-kill-rate').value = p.kill_rate;
  renderParty(p);
  $('#prof-rows').innerHTML = '';
  p.professions.forEach((x) => addProfRow(x.id, x.skill));
  $('#f-own-value').value = p.own_value;
  state.ownMaterials = { ...(p.own_materials || {}) };
  renderOwnMaterials();
  const c = p.character;
  $('#known-toggle').hidden = !c;
  $('#import-info').innerHTML = c ? `Imported <b>${esc(c.name)} ${esc(c.surname)}</b>${c.level ? `, level ${c.level}` : ''}, with ${c.known_recipes.length} known recipes (${ago(c.imported_at)}).` : '';
  if (c) { $('#imp-name').value = c.name; $('#imp-surname').value = c.surname; }
  state.formFilled = true;
}

function renderOwnMaterials() {
  const names = state.status.own_material_names || {};
  const rows = Object.entries(state.ownMaterials || {});
  $('#own-rows').innerHTML = rows.length
    ? rows.map(([id, qty]) => `<div class="prof-row"><span class="item" data-item="${esc(id)}">${esc(names[id] || state.ownNames?.[id] || 'Item #' + id)}</span><input type="number" min="0" value="${qty}" data-own="${esc(id)}" title="How many you have"><button type="button" class="btn ghost icon-only" data-own-del="${esc(id)}" title="Remove">✕</button></div>`).join('')
    : '<p class="muted small">None yet. The in-game addon fills this in from your bags and bank, or add them here.</p>';
  $$('#own-rows [data-own]').forEach((i) => { i.onchange = () => { state.ownMaterials[i.dataset.own] = Number(i.value || 0); }; });
  $$('#own-rows [data-own-del]').forEach((b) => {
    b.onclick = () => {
      state.ownMaterials = Object.fromEntries(Object.entries(state.ownMaterials).filter(([k]) => k !== b.dataset.ownDel));
      renderOwnMaterials();
    };
  });
}
async function searchOwnMaterial() {
  const q = $('#own-search').value.trim();
  if (q.length < 2) { $('#own-results').innerHTML = ''; return; }
  const res = await api(`search?q=${encodeURIComponent(q)}`);
  const seen = new Set();
  const list = (res.rows || res).filter((r) => !r.variant && !seen.has(r.item_id) && seen.add(r.item_id)).slice(0, 8);
  $('#own-results').innerHTML = list.map((r) => `<button type="button" class="btn ghost small" data-own-add="${r.item_id}" data-name="${esc(r.name)}">+ ${esc(r.name)}</button>`).join(' ');
  $$('#own-results [data-own-add]').forEach((b) => {
    b.onclick = () => {
      state.ownNames = { ...(state.ownNames || {}), [b.dataset.ownAdd]: b.dataset.name };
      state.ownMaterials[b.dataset.ownAdd] = (state.ownMaterials[b.dataset.ownAdd] || 0) + 20;
      $('#own-results').innerHTML = '';
      $('#own-search').value = '';
      renderOwnMaterials();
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
  row.innerHTML = `<select class="p-id">${profOptions(id)}</select><input class="p-skill" type="number" min="0" max="1000" value="${skill ?? 1}" title="Skill level"><button type="button" class="btn ghost icon-only" title="Remove">✕</button>`;
  row.querySelector('button').onclick = () => row.remove();
  $('#prof-rows').appendChild(row);
}

function renderProfessionOptions() {
  const has = state.status.professions.length > 0;
  $('#btn-add-prof').disabled = !has;
  $('#prof-hint').textContent = has
    ? 'Skill = your current skill level in that profession (e.g. 150). Recipe requirements are estimates unless you import your character.'
    : 'The profession list downloads with the first auction data (needs the API key in Setup).';
  $$('#prof-rows .p-id').forEach((sel) => {
    if (sel.options.length <= 1 && has) sel.innerHTML = profOptions(Number(sel.value));
  });
}

async function saveProfile(e) {
  e.preventDefault();
  const body = {
    ruleset: Number($('#f-ruleset').value),
    faction: $('#f-faction').value,
    gold: Number($('#f-gold').value || 0),
    use_known_recipes: $('#f-known').checked,
    track_other_faction: $('#f-other').checked,
    faction_cut: Number($('#f-faction-cut').value) / 100,
    blackwater_cut: Number($('#f-bw-cut').value) / 100,
    min_profit_gold: Number($('#f-min-profit').value),
    min_roi: Number($('#f-min-roi').value) / 100,
    max_crafts: Number($('#f-max-crafts').value),
    history_days: Number($('#f-hist-days').value),
    post_hours: Number($('#f-post-hours').value),
    deposit_faction: Number($('#f-dep-faction').value) / 100,
    deposit_blackwater: Number($('#f-dep-bw').value) / 100,
    node_competition: Number($('#f-competition').value) / 100,
    kill_rate: Number($('#f-kill-rate').value),
    own_value: $('#f-own-value').value,
    own_materials: state.ownMaterials || {},
    professions: $$('#prof-rows .prof-row').map((r) => ({ id: Number(r.querySelector('.p-id').value), skill: Number(r.querySelector('.p-skill').value || 0) })).filter((x) => x.id),
  };
  const msg = $('#save-msg');
  try {
    const res = await api('settings', body);
    msg.innerHTML = `<span class="ok">Saved.</span> ${res.sync_started ? 'Downloading data for your new settings…' : ''}`;
    state.data = {};
    state.formFilled = false;
    await loadStatus();
  } catch (err) {
    msg.innerHTML = `<span class="error">${esc(err.message)}</span>`;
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
    msg = `<span class="ok">On.</span> Starts when you log in (installed as ${BG_METHOD[bg.method] || bg.method}). `;
    msg += bg.running_here ? "You're connected to the background copy right now." : 'It takes over automatically when you close this copy of the app.';
  } else {
    msg = '<span class="muted">Off. Prices are only collected while the app is open.</span>';
    if (bg.running_here) msg += ' The background copy keeps running until you log out, then it won\'t start again.';
  }
  if (bg.error) msg += ` <span class="error">${esc(bg.error)}</span>`;
  $('#bg-msg').innerHTML = (note ? note + ' ' : '') + msg;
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
  msg.textContent = 'The update is taking a while: check back in a minute.';
}

function renderAddon(a) {
  $('#addon-card').hidden = !a;
  if (!a) return;
  const parts = [];
  if (!a.found) parts.push('<span class="warning-inline">WoW: Forever wasn\'t found automatically. Enter its <code>_forever_</code> folder below.</span>');
  else parts.push(`WoW: Forever: <code>${esc(a.path)}</code>`);
  if (a.installed) {
    parts.push(a.outdated
      ? `<span class="warning-inline">Addon ${esc(a.installed_version)} is installed; this app has ${esc(a.bundled_version)}. Click Update, then /reload in game.</span>`
      : `<span class="ok">✓ Addon ${esc(a.installed_version)} installed.</span>`);
    if (a.data_written_at) parts.push(`Prices sent to the game ${ago(a.data_written_at)} (${num((a.data_bytes || 0) / 1024)} KB): type <code>/reload</code> in game to load them.`);
    if (a.imported_at) parts.push(`Last heard from the game ${ago(a.saved_at)}${a.characters?.length ? ` (${a.characters.map(esc).join(', ')})` : ''}.`);
    else parts.push('Not heard from the game yet: log in with the addon enabled, then /reload or log out.');
  }
  if (a.error) parts.push(`<span class="error">${esc(a.error)}</span>`);
  $('#addon-status').innerHTML = parts.map((x) => `<div>${x}</div>`).join('');
  $('#btn-addon-install').textContent = a.installed ? (a.outdated ? 'Update addon' : 'Reinstall addon') : 'Install addon';
  $('#btn-addon-install').disabled = !a.found;
  $('#btn-addon-sync').hidden = !a.installed;
  $('#btn-addon-remove').hidden = !a.installed;
  $('#f-addon-gold').checked = a.sync_gold;
  if (!$('#addon-path').value && a.path) $('#addon-path').value = a.path;
}
async function addonAction(action, extra = {}) {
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

async function toggleStar(key) {
  const on = !state.status.profile.watchlist.includes(key);
  const res = await api('watchlist', { key, on });
  state.status.profile = res.profile;
  if (state.drawer?.key === key) {
    $('#d-star').classList.toggle('on', on);
    $('#d-star').textContent = on ? '★' : '☆';
  }
  if (['trends', 'market'].includes(state.tab)) loadTab();
}

/* ---------- item drawer with chart ---------- */
let chart = null;
const tzShift = (t) => t - new Date(t * 1000).getTimezoneOffset() * 60;

async function openItem(key, house = 'home') {
  state.drawer = { key, house, interval: store('wowgold.interval') || '6h', data: null };
  $('#drawer').hidden = false;
  $('#drawer-backdrop').hidden = false;
  document.body.style.overflow = 'hidden';
  clearDrawer('Loading…');
  await loadDrawer();
}

// empty the drawer, so another item's numbers never show under this one's name
function clearDrawer(title) {
  if (chart) { chart.remove(); chart = null; }
  $('#d-name').className = 'd-name';
  $('#d-name').textContent = title;
  ['#d-sub', '#d-range', '#d-price', '#d-change', '#d-stats', '#d-signals', '#d-chart', '#d-legend', '#d-alert-list', '#d-book', '#d-profile']
    .forEach((s) => { $(s).innerHTML = ''; });
  $('#d-book-ts').textContent = 'cheapest 25 prices';
  $('#d-where').hidden = true;
  $('#d-star').classList.remove('on');
  $('#d-star').textContent = '☆';
}

function closeDrawer() {
  $('#drawer').hidden = true;
  $('#drawer-backdrop').hidden = true;
  document.body.style.overflow = '';
  if (chart) { chart.remove(); chart = null; }
  state.drawer = null;
}

async function loadDrawer() {
  const dr = state.drawer;
  let data;
  try {
    data = await api(`item?key=${encodeURIComponent(dr.key)}&house=${dr.house}&tz=${TZ}`);
  } catch (e) {
    if (state.drawer !== dr) return; // closed, or another item opened meanwhile
    clearDrawer("Couldn't load this item.");
    $('#d-sub').textContent = e.message;
    return;
  }
  if (state.drawer !== dr) return; // an answer for an item that's no longer open
  dr.data = data;
  renderDrawer();
}

function renderDrawer() {
  if (!state.drawer?.data) return; // still loading, or it failed: the drawer says so
  const dr = state.drawer, d = dr.data, st = d.stats || {}, cur = d.current;
  const fac = state.status.profile.faction === 'horde' ? 'Horde AH' : 'Alliance AH';
  $('#d-name').className = `d-name q-${esc(d.item.quality || 'COMMON')}`;
  $('#d-name').textContent = d.item.name;
  $('#d-sub').textContent = `Item ${d.item.id}${d.variant ? ' · variant ' + d.key.split(':').slice(1).join(':') : ''}${d.item.item_class ? ' · ' + d.item.item_class : ''}${d.item.sell_price ? ' · vendor ' + moneyText(d.item.sell_price) : ''} · ${dr.house === 'home' ? fac : 'Blackwater AH'}`;
  const watched = state.status.profile.watchlist.includes(d.key);
  $('#d-star').classList.toggle('on', watched);
  $('#d-star').textContent = watched ? '★' : '☆';
  $('#d-price').innerHTML = cur.price != null ? money(cur.price) : '<span class="muted">not listed</span>';
  $('#d-change').innerHTML = `${pct(st.change_24h)} <span class="muted small">24h</span> &nbsp; ${pct(st.change_7d)} <span class="muted small">7d</span>`;
  const stat = (label, v) => `<div><small>${label}</small><b>${v}</b></div>`;
  $('#d-stats').innerHTML = [
    stat('Cheapest now', money(cur.min_price)),
    stat('Listed', `${num(cur.qty)} <span class="muted small">in ${cur.listings}</span>`),
    stat('Sold / day', perDay(cur.sold_per_day)),
    stat('Avg sold', cur.sold_price ? `${money(cur.sold_price)}${cur.recent_sold && Math.abs(cur.recent_sold / cur.sold_price - 1) > 0.05 ? ` <span class="muted small" title="Last 24 hours">(24h: ${moneyText(cur.recent_sold)})</span>` : ''}` : (cur.exposure_h ? `<span class="muted small">0 sales in ${Math.round(cur.exposure_h)}h</span>` : '—')),
    stat(`${st.window_days || 7}-day median`, money(st.median)),
    stat('High / low', st.high ? `${money(st.high)} / ${money(st.low)}` : '—'),
    stat('Trend / day', pct(st.trend_per_day)),
    stat('RSI', num(st.rsi)),
    stat('Volatility', st.volatility != null ? `<span title="Typical move between snapshots">${(st.volatility * 100).toFixed(1)}%</span>` : '—'),
  ].join('');
  $('#d-signals').innerHTML = d.signals.map((s) => {
    let extra = '';
    if (s.type === 'dip' && s.units) extra = ` Buy ${num(s.units)} for ${money(s.cost)}, relist near ${money(s.target)}: <b>+${money(s.profit)}</b>.`;
    return `<div>${sigBadge(s)} ${esc(s.text)}.${extra}</div>`;
  }).join('') || (st.points ? '' : '<div class="muted">Not enough history for pattern detection yet.</div>');
  $$('#d-interval button').forEach((b) => b.classList.toggle('on', b.dataset.v === dr.interval));
  const hn = d.house_names || {};
  $$('#d-house button').forEach((b) => { b.classList.toggle('on', b.dataset.v === dr.house); if (hn[b.dataset.v]) b.textContent = hn[b.dataset.v]; });
  $$('#d-compare [data-l]').forEach((l) => { if (hn[l.dataset.l]) l.textContent = hn[l.dataset.l].replace(' AH', ''); });
  $$('#d-compare input').forEach((i) => { i.closest('label').hidden = i.dataset.h === dr.house; });
  $$('#d-book-house button').forEach((b) => { if (hn[b.dataset.v]) b.textContent = hn[b.dataset.v].replace(' AH', ''); });
  $('#d-range').innerHTML = d.data_range ? `${rangeText(d.data_range, true)}${d.data_range.filter && d.data_range.filter.preset !== 'all' ? ' <span class="tag">date filter on</span>' : ''}` : '';
  renderWhere(d);
  renderChart();
  dr.bookHouse = dr.bookHouse && d.compare?.[dr.bookHouse] ? dr.bookHouse : dr.house;
  renderBookFor(d, dr.bookHouse);
  renderItemAlerts();
  hourProfile($('#d-profile'), d.profile, '');
}

function bucketize(points, size) {
  // points: [ts, min, mv, qty] -> [{time, open, high, low, close, min, qty}]
  const map = new Map();
  for (const [ts, mn, mv, qty] of points) {
    if (mv == null) continue;
    const t = size ? Math.floor(tzShift(ts) / size) * size : tzShift(ts);
    let b = map.get(t);
    if (!b) { b = { time: t, open: mv, high: mv, low: mv, close: mv, min: mn, qtySum: 0, n: 0 }; map.set(t, b); }
    b.high = Math.max(b.high, mv); b.low = Math.min(b.low, mv); b.close = mv;
    b.min = Math.min(b.min ?? mn, mn); b.qtySum += qty || 0; b.n += 1;
  }
  return [...map.values()].sort((a, b) => a.time - b.time);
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

function renderChart() {
  if (!state.drawer?.data) return;
  const dr = state.drawer, d = dr.data, el = $('#d-chart');
  if (chart) { chart.remove(); chart = null; }
  el.innerHTML = '';
  const iv = dr.interval;
  let bars;
  const sold = new Map(), paid = new Map();
  if (iv === '1d') {
    bars = d.daily.filter((r) => r.close != null).map((r) => ({
      time: r.day, open: r.open, high: r.high, low: r.low, close: r.close, min: r.min_low,
      qtySum: r.qty_sum, n: r.points,
    }));
    d.daily.forEach((r) => sold.set(r.day, r.sold));
    for (const [ts, units, value] of d.sales) {
      const t = ts - (ts % 86400);
      const a = paid.get(t) || [0, 0];
      paid.set(t, [a[0] + units, a[1] + (value || 0)]);
    }
  } else {
    const size = iv === '6h' ? 21600 : 0;
    bars = bucketize(d.points, size);
    for (const [ts, units, value] of d.sales) {
      const t = size ? Math.floor(tzShift(ts) / size) * size : tzShift(ts);
      sold.set(t, (sold.get(t) || 0) + units);
      const a = paid.get(t) || [0, 0];
      paid.set(t, [a[0] + units, a[1] + (value || 0)]);
    }
  }
  if (bars.length < 2) {
    el.innerHTML = '<div class="empty">Not enough history to chart yet. Each hourly snapshot adds a point, so check back in a few hours.</div>';
    $('#d-legend').innerHTML = '';
    return;
  }
  if (typeof LightweightCharts === 'undefined') {
    el.innerHTML = '<div class="empty error">Chart library failed to load.</div>';
    return;
  }
  chart = LightweightCharts.createChart(el, {
    autoSize: true,
    layout: { background: { type: 'solid', color: '#0d0f13' }, textColor: '#8a909c', fontFamily: 'system-ui, sans-serif' },
    grid: { vertLines: { color: '#171b22' }, horzLines: { color: '#171b22' } },
    rightPriceScale: { borderColor: '#262b35', scaleMargins: { top: 0.08, bottom: 0.26 } },
    timeScale: { borderColor: '#262b35', timeVisible: iv !== '1d', secondsVisible: false },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  });
  const priceFormat = { type: 'custom', formatter: moneyText, minMove: 1 };
  const legend = [];

  const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' }, color: '#2b3546', lastValueVisible: false, priceLineVisible: false });
  chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  const volMode = store('wowgold.vol') || 'sold';
  $$('#d-vol button').forEach((b) => b.classList.toggle('on', b.dataset.v === volMode));
  if (volMode === 'sold') {
    const times = [...new Set([...bars.map((b) => b.time), ...sold.keys()])].sort((a, b) => a - b);
    vol.setData(times.map((t) => ({ time: t, value: sold.get(t) || 0 })));
  } else {
    vol.setData(bars.map((b) => ({ time: b.time, value: Math.round(b.qtySum / Math.max(1, b.n)) })));
  }
  legend.push(['#2b3546', volMode === 'sold' ? 'Est. units sold' : 'Units listed']);

  let main;
  if (iv === '1h') {
    main = chart.addAreaSeries({ lineColor: '#e8b923', topColor: 'rgba(232,185,35,.25)', bottomColor: 'rgba(232,185,35,0)', lineWidth: 2, priceFormat });
    main.setData(bars.map((b) => ({ time: b.time, value: b.close })));
    legend.push(['#e8b923', 'Market value']);
  } else {
    main = chart.addCandlestickSeries({ upColor: '#22c55e', downColor: '#ef4444', borderVisible: false, wickUpColor: '#22c55e', wickDownColor: '#ef4444', priceFormat });
    main.setData(bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    legend.push(['#22c55e', 'Market value (candles)']);
  }
  const median = d.current.hist_value ?? d.stats.median;
  if (median) {
    main.createPriceLine({ price: median, color: '#a3a3a3', lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dashed, axisLabelVisible: true, title: 'median' });
  }
  if ($('#d-min').checked) {
    const s = chart.addLineSeries({ color: '#94a3b8', lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dotted, priceFormat, lastValueVisible: false, priceLineVisible: false });
    s.setData(bars.filter((b) => b.min != null).map((b) => ({ time: b.time, value: b.min })));
    legend.push(['#94a3b8', 'Cheapest listing']);
  }
  const paidLine = [...paid.entries()].filter(([, [u, v]]) => u && v).sort((a, b) => a[0] - b[0]).map(([t, [u, v]]) => ({ time: t, value: v / u }));
  if (paidLine.length > 1) {
    chart.addLineSeries({ color: '#34d399', lineWidth: 2, lineStyle: LightweightCharts.LineStyle.Dashed, priceFormat, lastValueVisible: false, priceLineVisible: false, pointMarkersVisible: true })
      .setData(paidLine);
    legend.push(['#34d399', 'Avg price buyers paid']);
  }
  if ($('#d-ma').checked) {
    const [a, b] = iv === '1h' ? [6, 24] : iv === '6h' ? [4, 12] : [7, 30];
    const labels = iv === '1h' ? ['6h avg', '24h avg'] : iv === '6h' ? ['1 day avg', '3 day avg'] : ['7 day avg', '30 day avg'];
    [[a, '#60a5fa', labels[0]], [b, '#c084fc', labels[1]]].forEach(([n, color, label]) => {
      const data = sma(bars, n);
      if (data.length > 1) {
        chart.addLineSeries({ color, lineWidth: 1.5, priceFormat, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }).setData(data);
        legend.push([color, label]);
      }
    });
  }
  const HOUSE_COLOR = { home: '#fb923c', other: '#38bdf8', blackwater: '#f472b6' };
  if (d.house_names?.home?.startsWith('Alliance')) { HOUSE_COLOR.home = '#38bdf8'; HOUSE_COLOR.other = '#fb923c'; }
  $$('#d-compare input').forEach((inp) => {
    const h = inp.dataset.h;
    if (!inp.checked || h === dr.house || !d.compare?.[h]) return;
    const other = bucketize(d.compare[h].points, iv === '6h' ? 21600 : iv === '1d' ? 86400 : 0);
    if (other.length > 1) {
      chart.addLineSeries({ color: HOUSE_COLOR[h], lineWidth: 1.5, lineStyle: LightweightCharts.LineStyle.Dashed, priceFormat, lastValueVisible: false, priceLineVisible: false })
        .setData(other.map((b) => ({ time: b.time, value: b.close })));
      legend.push([HOUSE_COLOR[h], d.compare[h].label]);
    }
  });
  chart.timeScale().fitContent();
  $('#d-legend').innerHTML = legend.map(([c, l]) => `<span><i style="background:${c}"></i>${esc(l)}</span>`).join('') +
    (iv === '1d' ? '<span class="muted">Daily candles use UTC days and are kept for a year.</span>' : '<span class="muted">Times are your local time.</span>');
}

function renderBookFor(d, house) {
  const c = d.compare?.[house];
  $$('#d-book-house button').forEach((b) => b.classList.toggle('on', b.dataset.v === house));
  if (!c) { renderBook(d.order_book, d.book_total); return; }
  $('#d-book-ts').textContent = c.listings_ts ? `${c.label}, snapshot of ${fmtWhen(c.listings_ts)}` : c.label;
  renderBook(c.book, c.book_total);
}

function renderWhere(d) {
  const w = d.sell_where, el = $('#d-where');
  if (!w) { el.hidden = true; return; }
  el.hidden = false;
  el.className = `d-where ${w.tone || ''}`;
  const hn = d.house_names || {};
  const row = (label, x) => !x ? '' : `<tr><td>${esc(label)}</td><td>${x.price ? money(x.price) : '—'}</td><td>${x.sold_per_day != null ? perDay(x.sold_per_day) : '<span class="muted">not watched yet</span>'}</td><td>${x.sales != null ? num(x.sales) : '—'}</td><td>${x.expected_sold != null ? `${Math.round(100 * (x.sell_through || 0))}%` : '—'}</td><td>${x.value != null ? money(x.value) : '—'}</td><td>${num(x.listed || 0)}</td></tr>`;
  const o = w.other;
  el.innerHTML = `<b>Where to sell${w.units > 1 ? ` your ${num(w.units)}` : ''}:</b> ${esc(w.verdict)}
    <table><thead><tr><th></th><th>List at</th><th>Sold / day</th><th title="Hours with sales in the date range">Sales seen</th><th title="Chance a posting sells within ${w.hours}h (cautious sales rate, cheaper listings go first)">Sells in ${w.hours}h</th><th title="Expected net within ${w.hours}h after the cut and lost deposits">Expected</th><th>Listed now</th></tr></thead>
    <tbody>${row(hn.home || 'Your faction', w.home)}${row(hn.blackwater || 'Blackwater', w.blackwater)}</tbody></table>
    ${o && (o.price || o.sold_per_day) ? `<div class="muted small">${esc(hn.other || 'Other faction')}: ${o.price ? money(o.price) : 'not listed'}${o.sold_per_day ? `, ${perDay(o.sold_per_day)} sold` : ''}. Blackwater buyers are mostly the other faction, so its prices cap what Blackwater pays. Shown for comparison only.</div>` : ''}`;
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

const ALERT_LABEL = { below: 'cheapest ≤', above: 'market value ≥', buy_signal: 'a buy pattern appears', supply_below: 'listed ≤' };
function renderItemAlerts() {
  const dr = state.drawer;
  if (!dr) return;
  const mine = (state.status.profile.alerts || []).filter((a) => a.key === dr.key && a.house === dr.house);
  $('#d-alert-list').innerHTML = mine.map((a) => `<div class="small">🔔 When ${ALERT_LABEL[a.kind]} ${a.kind === 'buy_signal' ? '' : a.kind === 'supply_below' ? num(a.value) : money(a.value)} <button class="btn ghost icon-only" data-alert-id="${esc(a.id)}" title="Remove">✕</button></div>`).join('');
  document.querySelectorAll('#d-alert-list [data-alert-id]').forEach((b) => {
    b.onclick = async () => {
      const r = await api('alerts', { action: 'remove', id: b.dataset.alertId });
      state.status.profile = r.profile;
      renderItemAlerts();
    };
  });
}
async function addAlert() {
  const dr = state.drawer;
  if (!dr) return;
  const kind = $('#d-alert-kind').value;
  let value = Number($('#d-alert-value').value || 0);
  if (kind !== 'buy_signal' && !(value > 0)) { $('#d-alert-value').focus(); return; }
  if (kind === 'below' || kind === 'above') value = Math.round(value * 10000); // gold -> copper
  // browsers only allow this prompt directly inside the click, so ask before any await
  if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission();
  const r = await api('alerts', { action: 'add', alert: { key: dr.key, house: dr.house, kind, value, name: dr.data.item.name } });
  state.status.profile = r.profile;
  $('#d-alert-value').value = '';
  renderItemAlerts();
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
  const age = $('#data-age');
  age.textContent = at ? `Last heard from the app at ${at}` : "Can't reach the app";
  age.classList.remove('stale');
  const what = state.status?.remote_session ? 'Check that your PC is on.' : 'Start it with WoWGold.sh / WoWGold.bat.';
  $('#warnings').innerHTML = `<div class="warning"><b>Can't reach WoW Gold Finder.</b> The app on your PC isn't answering (stopped, restarting, or the PC is asleep).${at ? ` Showing what loaded at ${at}.` : ''} ${what}</div>`;
}

/* ---------- wiring ---------- */
function wire() {
  $('#tabs').onclick = (e) => { const b = e.target.closest('button[data-tab]'); if (b) showTab(b.dataset.tab); };
  let searchTimer, ownTimer;
  $('#own-search').oninput = () => { clearTimeout(ownTimer); ownTimer = setTimeout(searchOwnMaterial, 300); };
  $$('.filter').forEach((inp) => {
    inp.oninput = () => {
      state.filters[inp.dataset.filter] = inp.value;
      state.limit[inp.dataset.filter] = 0;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadTab, inp.dataset.filter === 'market' ? 300 : 0); // market searches the server
    };
  });
  $$('.seg[data-opt]').forEach((seg) => {
    seg.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      state.opts[seg.dataset.opt] = b.dataset.v;
      $$(`.seg[data-opt="${seg.dataset.opt}"] button`).forEach((x) => x.classList.toggle('on', x.dataset.v === b.dataset.v));
      loadTab();
    };
  });
  $('#btn-party-add').onclick = addPartyMember;
  let bTimer = null;
  ['#bq', '#blo', '#bhi', '#brank', '#btype', '#bzone', '#bdrops', '#bsort', '#blevel'].forEach((id) => {
    $(id).addEventListener(id === '#bq' ? 'input' : 'change', () => { clearTimeout(bTimer); bTimer = setTimeout(() => loadTab(), id === '#bq' ? 300 : 0); });
  });
  $('#farm-level').addEventListener('change', () => loadTab());
  $('#login-form').onsubmit = submitLogin;
  $('#f-remote').onchange = () => remoteAction('enable', { on: $('#f-remote').checked });
  $('#btn-remote-password').onclick = () => remoteAction('password', { password: $('#remote-password').value });
  $('#btn-remote-signout').onclick = () => remoteAction('signout');
  $('#btn-logout').onclick = async () => { try { await api('logout', {}); } catch { /* ignore */ } location.reload(); };
  $('#btn-addon-install').onclick = () => addonAction('install');
  $('#btn-addon-sync').onclick = () => addonAction('sync');
  $('#btn-addon-remove').onclick = () => addonAction('uninstall');
  $('#btn-addon-path').onclick = () => addonAction('path', { path: $('#addon-path').value.trim() });
  $('#f-addon-gold').onchange = () => addonAction('sync_gold', { on: $('#f-addon-gold').checked });
  $$('.seg[data-house]').forEach((seg) => {
    seg.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      state.house[seg.dataset.house] = b.dataset.v;
      $$('button', seg).forEach((x) => x.classList.toggle('on', x === b));
      loadTab();
    };
  });
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-app]');
    if (b) appAction(b.dataset.app);
  });
  document.addEventListener('click', (e) => {
    if (!e.target.closest('[data-unproven]')) return;
    state.showUnproven = !state.showUnproven;
    store('wowgold.unproven', state.showUnproven ? '1' : '0');
    loadTab();
  });
  $('#signal-chips').onclick = (e) => { const b = e.target.closest('[data-sig]'); if (b) { state.signalFilter = b.dataset.sig; loadTab(); } };
  $('#market-chips').onclick = (e) => {
    const b = e.target.closest('[data-mkt]'); if (!b) return;
    state.marketFilter = b.dataset.mkt; state.sort.market = { k: '__server', asc: true }; loadTab();
  };
  document.addEventListener('click', (e) => {
    const it = e.target.closest('[data-item]');
    if (it) { openItem(it.dataset.item, it.dataset.house || 'home'); return; }
    const star = e.target.closest('[data-star]');
    if (star) toggleStar(star.dataset.star);
  });
  $('#btn-refresh').onclick = refreshNow;
  $('#btn-bell').onclick = () => { $('#alerts-panel').hidden = !$('#alerts-panel').hidden; };
  $('#btn-alerts-read').onclick = async () => { await api('alerts', { action: 'seen' }); await loadStatus(); };
  $('#d-alert-add').onclick = addAlert;
  $('#d-alert-kind').onchange = () => {
    $('#d-alert-value').hidden = $('#d-alert-kind').value === 'buy_signal';
    $('#d-alert-value').placeholder = $('#d-alert-kind').value === 'supply_below' ? 'units' : 'gold';
  };
  $('#btn-refresh2').onclick = refreshNow;
  $('#btn-update-check').onclick = checkUpdate;
  $('#btn-update-install').onclick = installUpdate;
  $('#update-pill').onclick = () => { showTab('setup'); $('#update-card').scrollIntoView({ block: 'center' }); };
  $('#btn-resync').onclick = async () => { try { await api('resync', {}); poll(true); } catch (e) { alertMsg(e); } };
  $('#profile-form').onsubmit = saveProfile;
  $('#btn-add-prof').onclick = () => addProfRow(state.status.professions[0]?.id, 1);
  $('#btn-import').onclick = importCharacter;
  $('#cred-form').onsubmit = saveCredentials;
  $('#f-region').onchange = saveRegion;
  $('#f-bg').onchange = toggleBackground;

  $('#d-close').onclick = closeDrawer;
  $('#drawer-backdrop').onclick = closeDrawer;
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state.drawer) closeDrawer(); });
  $('#d-star').onclick = () => state.drawer && toggleStar(state.drawer.key);
  $('#d-interval').onclick = (e) => {
    const b = e.target.closest('button'); if (!b || !state.drawer) return;
    state.drawer.interval = b.dataset.v; store('wowgold.interval', b.dataset.v); renderDrawer();
  };
  $('#d-house').onclick = (e) => {
    const b = e.target.closest('button'); if (!b || !state.drawer) return;
    state.drawer.house = b.dataset.v; state.drawer.bookHouse = b.dataset.v; loadDrawer();
  };
  $('#d-book-house').onclick = (e) => {
    const b = e.target.closest('button'); if (!b || !state.drawer?.data) return;
    state.drawer.bookHouse = b.dataset.v; renderBookFor(state.drawer.data, b.dataset.v);
  };
  $('#d-compare').onchange = () => state.drawer && renderChart();
  $('#date-preset').onclick = (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.v === 'custom') {
      $('#date-custom').hidden = false;
      const dr = state.dataRange || {};
      $('#date-from').value = toLocalInput(dr.filter?.from || dr.from);
      $('#date-to').value = toLocalInput(dr.filter?.to || dr.to);
      $$('#date-preset button').forEach((x) => x.classList.toggle('on', x === b));
      return;
    }
    setDateRange({ preset: b.dataset.v });
  };
  $('#date-apply').onclick = () => {
    const f = $('#date-from').value, t = $('#date-to').value;
    setDateRange({ preset: 'custom', from: f ? Math.floor(new Date(f) / 1000) : null, to: t ? Math.floor(new Date(t) / 1000) : null });
  };
  $('#d-vol').onclick = (e) => { const b = e.target.closest('button'); if (b) { store('wowgold.vol', b.dataset.v); renderChart(); } };
  ['#d-ma', '#d-min'].forEach((s) => { $(s).onchange = () => state.drawer && renderChart(); });
}

async function appAction(action) {
  const msg = $('#app-msg');
  if (action === 'quit') {
    try { await api('app', { action }); } catch { /* it may already be gone */ }
    document.body.innerHTML = '<div class="empty" style="padding-top:120px"><h2>WoW Gold Finder has stopped.</h2><p class="muted">Start it again with WoWGold.sh (Linux) or WoWGold.bat (Windows). If background collection is on, it also starts by itself next time you log in.</p></div>';
    return;
  }
  if (msg) msg.innerHTML = '<span class="spinner"></span> Restarting…';
  $('#warnings').insertAdjacentHTML('afterbegin', '<div class="warning"><span class="spinner"></span> Restarting the app…</div>');
  try { await api('app', { action }); } catch (e) { if (msg) msg.textContent = e.message; return; }
  await new Promise((r) => setTimeout(r, 1500));
  for (let i = 0; i < 60; i++) {
    try { const r = await fetch('/api/ping', { cache: 'no-store' }); if (r.ok) { location.reload(); return; } } catch { /* still starting */ }
    await new Promise((r) => setTimeout(r, 500));
  }
  if (msg) msg.textContent = 'The app did not come back. Start it with WoWGold.sh / WoWGold.bat.';
}

function alertMsg(e) {
  $('#warnings').insertAdjacentHTML('afterbegin', `<div class="warning">${esc(e.message || e)}</div>`);
}

async function refreshNow() {
  try { await api('refresh', {}); poll(true); } catch (e) { alertMsg(e); }
}

async function init() {
  state.showUnproven = store('wowgold.unproven') === '1';
  wire();
  try {
    await loadStatus();
  } catch (e) {
    $('#warnings').innerHTML = `<div class="warning">Can't reach the app server: ${esc(e.message)}. Is the WoW Gold Finder window still open?</div>`;
    return;
  }
  const st = state.status;
  // URL hash: #trends or #market/item:2840 (handy for bookmarks)
  const [hashTab, hashItem] = decodeURIComponent(location.hash.slice(1)).split('/item:');
  let tab = hashTab || store('wowgold.tab');
  if (!st.has_credentials) tab = 'setup';
  else if (!tab || !$(`#tab-${tab}`)) tab = st.profile.professions.length ? 'crafting' : 'character';
  showTab(tab);
  if (hashItem) openItem(hashItem);
  window.addEventListener('hashchange', () => {
    const [t, item] = decodeURIComponent(location.hash.slice(1)).split('/item:');
    if (t && $(`#tab-${t}`) && t !== state.tab) showTab(t);
    if (item) openItem(item);
    else if (state.drawer) closeDrawer();
  });
  wasRunning = st.job.running;
  pollTimer = setTimeout(poll, wasRunning ? 1500 : 15000);
}

init();
