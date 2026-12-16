/* Launchpad scorecard: renders data/latest.json */
{
const MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pd = s => { const [y, m, d] = s.split('-').map(Number); return {y, m, d}; };
const dS = s => { const p = pd(s); return `${p.d} ${MON[p.m - 1]}`; };
function range(a, b) {
  const A = pd(a), B = pd(b);
  if (A.y !== B.y) return `${dS(a)} ${A.y} to ${dS(b)} ${B.y}`;
  if (A.m !== B.m) return `${dS(a)} to ${dS(b)} ${B.y}`;
  return `${A.d} to ${B.d} ${MON[B.m - 1]} ${B.y}`;
}
const usd = x => '$' + Math.round(x).toLocaleString('en-US');
function short(x) {
  if (x == null) return 'n/a';
  const a = Math.abs(x);
  if (a >= 1e9) return '$' + (x / 1e9).toFixed(2) + 'B';
  if (a >= 1e6) return '$' + (x / 1e6).toFixed(1) + 'M';
  if (a >= 1e3) return '$' + (x / 1e3).toFixed(a >= 1e5 ? 0 : 1).replace(/\.0$/, '') + 'k';
  return '$' + Math.round(x);
}
const mult = x => x == null ? 'n/a' : x.toFixed(x < 10 ? 2 : 1) + 'x';
const chg = x => x == null ? '<b>n/a</b>' : `<b class="${x >= 0 ? 'up' : 'down'}">${x >= 0 ? '+' : ''}${(x * 100).toFixed(0)}%</b>`;
function ctTime(sec) {
  const d = new Date(sec * 1000);
  const f = o => new Intl.DateTimeFormat('en-US', {timeZone: 'America/Chicago', ...o}).format(d);
  return `${f({hour: 'numeric', minute: '2-digit'})} CT, ${f({day: 'numeric', month: 'short'})}`;
}
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ${m % 60} min ago`;
}
const buyLink = p => p.buy && /^https:\/\//.test(p.buy.url) ? `<a class="buy" href="${esc(p.buy.url)}" target="_blank" rel="noopener${p.buy.referral ? ' sponsored' : ''}">Buy $${esc(p.ticker)} on ${esc(p.buy.label || 'pump.fun')} &#8599;</a>` : '';
const tok = x => x >= 1e9 ? (x / 1e9).toFixed(2) + 'B' : x >= 1e6 ? (x / 1e6).toFixed(1) + 'M' : x >= 1e3 ? (x / 1e3).toFixed(1) + 'K' : Math.round(x).toString();
const burnTxt = p => !p.burn ? 'n/a' : `${tok(p.burn.tokens)}${p.burn.share != null ? ' · ' + (p.burn.share * 100).toFixed(1) + '%' : ''}`;
const pc = x => x == null ? 'n/a' : `<span class="${x >= 0 ? 'up' : 'down'}">${x >= 0 ? '+' : ''}${(x * 100).toFixed(Math.abs(x) < 0.1 ? 1 : 0)}%</span>`;
const COLOR = {pass: 'var(--ok)', warn: 'var(--warn)', fail: 'var(--bad)', info: 'var(--dim)'};
const img = (p, s) => `<img src="${esc(p.logo)}" alt="" width="${s}" height="${s}">`;

let D = null, chart = null;
const ui = {m: 'rev', r: 30, log: false};

function header() {
  const W = D.window;
  $('sub').textContent = `Last 7 full days, ${range(W.start, W.end)} (UTC). Market caps as of ${ctTime(D.mcapAt)}.`;
  $('upd').textContent = ago(D.generatedAt);
  $('upd').title = new Date(D.generatedAt).toString();
  const c = D.checks.filter(x => x.status !== 'info');
  const fails = c.filter(x => x.status === 'fail').length, warns = c.filter(x => x.status === 'warn').length;
  const passes = c.filter(x => x.status === 'pass').length;
  const st = fails ? 'fail' : warns ? 'warn' : 'pass';
  $('checks-pill').innerHTML = `<span class="dot" style="background:${COLOR[st]}"></span>` +
    (fails ? `${fails} check${fails > 1 ? 's' : ''} failed` : warns ? `${warns} check${warns > 1 ? 's' : ''} to review` : `All ${passes} data checks agree`);
  const stale = D.platforms.filter(p => p.stale).map(p => p.name);
  if (D.mcapStale) stale.push('market caps');
  $('warn').hidden = !stale.length;
  $('warn').textContent = stale.length ? `Could not reach the source for ${stale.join(', ')} on the last run. Those figures are from the previous successful fetch.` : '';
}

function cards() {
  const end = D.window.end;
  $('cards').innerHTML = D.platforms.map(p => `<div class="card pc" style="--c:${p.color}">
<div class="hd">${img(p, 44)}<div><div class="nm">${esc(p.name)}</div><div class="tk">$${esc(p.ticker)} · ${esc(p.chain)}</div></div></div>
<div class="lab">MARKET CAP</div><div class="big">${short(p.mcap)}</div>
<div class="rows">
<div class="row"><span>7d revenue</span><b>${short(p.rev7)}</b></div>
<div class="row"><span>Annualized revenue</span><b>${short(p.rev7 * 52)}</b></div>
<div class="row"><span>${dS(end)} revenue</span><b>${short(p.latest)}</b></div>
<div class="row"><span>Today so far${p.today && p.today.estimate ? ' (est.)' : ''}</span><b title="${esc(p.today ? p.today.how : 'Not reported intraday')}">${p.today ? short(p.today.usd) : 'n/a'}</b></div>
<div class="row"><span>Mcap / yearly revenue</span><b>${mult(p.multiple)}</b></div>
<div class="row"><span>Week over week</span>${chg(p.wow)}</div>
<div class="row"><span>Price, 7 days</span><b>${pc(p.priceChg && p.priceChg['7d'])}</b></div>
<div class="row"><span>Supply burned</span><b>${burnTxt(p)}</b></div>
</div>${buyLink(p)}</div>`).join('');
}

function bars() {
  D.platforms.forEach(p => { p.burnShare = p.burn && p.burn.share != null ? p.burn.share : null; });
  const panel = (title, cap, key, fmt) => {
    const rows = [...D.platforms].filter(p => p[key] != null).sort((a, b) => b[key] - a[key]);
    const mx = Math.max(...rows.map(p => p[key]));
    return `<div class="card bp" data-name="${esc(title)}"><div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px"><h2>${title}</h2><button type="button" class="dlb dl-panel" aria-label="Download ${esc(title)} as PNG">PNG</button></div><div class="cap">${cap}</div>` + rows.map(p =>
      `<div class="bl">${img(p, 22)}<span>${esc(p.name)}</span><div class="track"><div class="fill" style="width:${Math.max(p[key] / mx * 100, 1.5).toFixed(2)}%;background:${p.color}"></div></div><b>${fmt(p[key])}</b></div>`).join('') + '</div>';
  };
  $('bars').innerHTML =
    panel('Market cap', 'Token market cap (circulating), USD', 'mcap', short) +
    panel('7-day revenue', "The platform's own cut of trading fees, USD", 'rev7', short) +
    panel('Market cap / yearly revenue', '7-day revenue × 52. Lower means more revenue per dollar of market cap', 'multiple', mult) +
    panel('Supply burned', 'Share of all tokens ever issued that has been burned', 'burnShare', x => (x * 100).toFixed(1) + '%');
}

const METRIC = {
  rev: {cap: 'Revenue per day, USD', fmt: short},
  roll7: {cap: 'Trailing 7-day revenue, USD', fmt: short},
  mcap: {cap: 'Market cap at each day’s close (00:00 UTC), USD', fmt: short},
  mult: {cap: 'Market cap at close ÷ (trailing 7-day revenue × 52)', fmt: mult},
};
function drawChart() {
  const ax = D.axis;
  const n = ui.r ? Math.min(ui.r, ax.length) : ax.length;
  const from = ax.length - n;
  const labels = ax.slice(from).map(dS);
  const M = METRIC[ui.m];
  $('trend-cap').textContent = M.cap + (ui.log ? ' (log scale)' : '');
  const datasets = D.platforms.map(p => ({
    label: p.name, data: p.series[ui.m].slice(from).map(v => v == null ? null : (ui.log && v <= 0 ? null : v)),
    borderColor: p.color, backgroundColor: p.color, borderWidth: 2, pointRadius: n > 45 ? 0 : 2.5, pointHoverRadius: 4, tension: 0.2, spanGaps: false,
  }));
  const opts = {
    responsive: true, maintainAspectRatio: false, animation: false, devicePixelRatio: Math.max(2, window.devicePixelRatio || 1),
    interaction: {mode: 'index', intersect: false},
    plugins: {
      legend: {position: 'bottom', labels: {color: '#D4D4D8', boxWidth: 12, boxHeight: 12, useBorderRadius: true, borderRadius: 3, padding: 16, font: {family: 'Inter', size: 13}}},
      tooltip: {backgroundColor: '#0F0F11', borderColor: '#3F3F46', borderWidth: 1, padding: 10, titleFont: {family: 'Inter', weight: '600'}, bodyFont: {family: 'Inter'},
        itemSort: (a, b) => (b.raw ?? -1) - (a.raw ?? -1),
        callbacks: {label: c => ` ${c.dataset.label}: ${c.raw == null ? 'n/a' : M.fmt(c.raw)}`}},
    },
    scales: {
      x: {ticks: {color: '#A1A1AA', maxRotation: 0, autoSkipPadding: 18, font: {family: 'Inter', size: 12}}, grid: {display: false}},
      y: {type: ui.log ? 'logarithmic' : 'linear', beginAtZero: !ui.log,
        ticks: {color: '#A1A1AA', font: {family: 'Inter', size: 12}, maxTicksLimit: 7, callback: v => M.fmt(+v)}, grid: {color: '#2E2E33'}},
    },
  };
  if (chart) chart.destroy();
  chart = new Chart($('chart'), {type: 'line', data: {labels, datasets}, options: opts});
}

function changes() {
  const C = D.changes || [];
  const col = id => (D.platforms.find(p => p.id === id) || {}).color || '#71717A';
  const icon = {up: '▲', down: '▼', record: '★', rank: '↑', burn: '◆'};
  $('changes').innerHTML = C.length ? C.map(c => `<li style="--c:${col(c.pid)}"><span class="ic">${icon[c.kind] || '•'}</span>${esc(c.text)}</li>`).join('') : '<li>No notable changes since yesterday’s window.</li>';
  const t = D.today;
  $('today-note').textContent = t ? `Today so far covers ${t.hours} of 24 hours (UTC ${t.date}). Estimates are marked; see How the numbers work.` : '';
}

function growth() {
  const P = D.platforms;
  const g = (a, b) => a != null && b ? a / b - 1 : null;
  let h = '<thead><tr><th>Launchpad</th><th>Revenue, 7d vs prior 7d</th><th>Price, 7 days</th><th>Revenue, 30d vs prior 30d</th><th>Price, 30 days</th></tr></thead><tbody>';
  h += P.map(p => `<tr><td><span style="display:inline-flex;align-items:center;gap:8px">${img(p, 20)}${esc(p.name)}</span></td><td>${pc(p.wow)}</td><td>${pc(p.priceChg && p.priceChg['7d'])}</td><td>${pc(g(p.rev30, p.prev30))}</td><td>${pc(p.priceChg && p.priceChg['30d'])}</td></tr>`).join('');
  $('growth').innerHTML = h + '</tbody>';
}

let dailyRows = 14;
function dailyTable() {
  const P = D.platforms, rows = (D.recent || []).slice(0, dailyRows);
  const name = id => (P.find(p => p.id === id) || {}).name;
  let h = '<thead><tr><th>Day (UTC)</th>' + P.map(p => `<th>${esc(p.name)}</th>`).join('') + '<th>Combined</th></tr></thead><tbody>';
  for (const r of rows) {
    const cs = P.map(p => r.cells[p.id] || {status: 'none'});
    const live = cs.some(c => c.status === 'partial');
    const waiting = P.filter(p => (r.cells[p.id] || {}).status === 'pending').map(p => p.name);
    const t = D.today;
    const badge = live ? `<span class="badge b-live">In progress · ${t ? t.hours : '?'}h of 24h</span>`
      : waiting.length ? `<span class="badge b-wait" title="Waiting on ${esc(waiting.join(', '))}">Waiting on ${esc(waiting.join(', '))}</span>` : '';
    const cell = c => c.status === 'complete' ? `<td>${short(c.usd)}</td>`
      : c.status === 'partial' ? (c.usd == null ? '<td class="pend">not yet reported</td>' : `<td>${short(c.usd)}<small>${c.estimate ? 'est. so far' : 'so far'}</small></td>`)
      : c.status === 'pending' ? '<td class="pend">pending</td>' : '<td></td>';
    const vals = cs.filter(c => c.usd != null);
    const complete = cs.every(c => c.status === 'complete' || c.status === 'none');
    const tot = vals.length ? vals.reduce((a, c) => a + c.usd, 0) : null;
    const totCell = tot == null ? '<td class="pend">—</td>' : complete ? `<td><b>${short(tot)}</b></td>` : `<td>${short(tot)}<small>partial</small></td>`;
    h += `<tr class="${live ? 'live' : ''} ${r.inWindow ? 'win' : ''}"><td>${dS(r.d)}${badge}</td>` + cs.map(cell).join('') + totCell + '</tr>';
  }
  $('daily').innerHTML = h + '</tbody>';
  const more = $('daily-more');
  more.hidden = (D.recent || []).length <= 14;
  more.textContent = dailyRows > 14 ? 'Show 14 days' : `Show ${Math.min(30, (D.recent || []).length)} days`;
}

function weeks() {
  const P = D.platforms, W = D.weeks.filter(w => P.some(p => w.values[p.id] != null));
  let h = '<thead><tr><th>7 days ending</th>' + P.map(p => `<th>${esc(p.name)}</th>`).join('') + '<th>Combined</th></tr></thead><tbody>';
  W.forEach((w, i) => {
    const nx = W[i + 1];
    const cell = (v, pv) => v == null ? '<td>n/a</td>' : `<td>${short(v)}${pv ? `<small class="${v >= pv ? 'up' : 'down'}">${v >= pv ? '+' : ''}${((v / pv - 1) * 100).toFixed(0)}%</small>` : '<small>&nbsp;</small>'}</td>`;
    const tot = P.every(p => w.values[p.id] != null) ? P.reduce((a, p) => a + w.values[p.id], 0) : null;
    const ptot = nx && P.every(p => nx.values[p.id] != null) ? P.reduce((a, p) => a + nx.values[p.id], 0) : null;
    h += `<tr class="${i ? '' : 'cur'}"><td>${dS(w.end)}<small>from ${dS(w.start)}</small></td>` + P.map(p => cell(w.values[p.id], nx && nx.values[p.id])).join('') + cell(tot, ptot) + '</tr>';
  });
  $('weeks').innerHTML = h + '</tbody>';
}

function checks() {
  const name = id => (D.platforms.find(p => p.id === id) || {}).name || 'All';
  const order = {fail: 0, warn: 1, pass: 2, info: 3};
  const list = [...D.checks].sort((a, b) => (order[a.status] - order[b.status]) || name(a.pid).localeCompare(name(b.pid)));
  $('checklist').innerHTML = list.map(c => `<div class="ck"><span class="dot" style="background:${COLOR[c.status]}"></span><div><b>${esc(name(c.pid))}: ${esc(c.check)}</b><p>${esc(c.detail)}</p></div></div>`).join('') ||
    '<p class="cap">No checks ran.</p>';
}

function meth() {
  const per = D.platforms.map(p => `<b>${esc(p.name)}:</b> ${esc(p.revenueLabel)}, from ${esc(p.revenueSite)}.`).join(' ');
  $('meth').innerHTML = `
<p><b>Revenue</b> is each launchpad's own share of trading and launch fees, measured when the fees land, before any buybacks or burns. Payouts to token creators and holder rewards are not counted, because they never belong to the platform. ${per}</p>
<p><b>StonkFun</b> shows a larger "Total revenue" on stonkfun.xyz. That figure is close to its gross fees and includes creator and reward payouts, so this page uses DefiLlama's net figure to compare like for like. The data checks compare the two gross figures every hour.</p>
<p><b>Days</b> are UTC. The 7-day window ends on the latest day that every launchpad has reported, so every launchpad always covers the same days. Sources can revise their latest days slightly as fees are claimed and priced.</p>
<p><b>Market cap</b> is CoinGecko's circulating market cap, updated hourly. Each one is cross-checked against DexScreener's pool prices. History charts use each day's close at 00:00 UTC.</p>
<p><b>Mcap / yearly revenue</b> is market cap ÷ (7-day revenue × 52). It is a snapshot of one week's pace, not a forecast. A lower number means more revenue per dollar of market cap.</p>
<p><b>Supply burned</b> is each project's own all-time count of its token burned, through buybacks and other burns: ${D.platforms.filter(p => p.burn).map(p => `$${esc(p.ticker)} ${tok(p.burn.tokens)}${p.burn.usd ? ' (' + short(p.burn.usd) + ' at today\'s price)' : ''}`).join(', ')}. The share is burned ÷ (current supply + burned). For coins with a known 1B starting supply, the data checks confirm that current supply plus burns adds back up to 1B.</p>
<p><b>Today so far</b> is the current UTC day up to the last hourly update, so it is always partial. Etchy and PONS report it directly. StonkFun's is estimated: its site's gross fees so far, times DefiLlama's net-to-gross ratio over the last 7 days. Montra's is its own protocol fees priced at current token prices. Neither aggregator reports intraday.</p>
<p><b>Price change</b> is CoinGecko's 7-day and 30-day token price change. Revenue growth compares the latest 7 or 30 days with the 7 or 30 days before.</p>
<p><b>What changed</b> compares the latest 7-day window with the one ending a day earlier, plus records and the largest 24-hour market cap move.</p>
<p><b>Buy links</b> go to each coin's page on pump.fun. ${D.platforms.filter(p => p.buy && p.buy.referral).map(p => '$' + esc(p.ticker)).join(', ') || 'None'} ${D.platforms.filter(p => p.buy && p.buy.referral).length === 1 ? 'uses' : 'use'} the site owner's referral link; the others are plain links. Links don't affect any numbers. Not financial advice.</p>
<p><b>Not included:</b> trading volume. Volume definitions differ too much between platforms and pools to compare fairly, so this page tracks revenue only.</p>`;
}

// ---------- PNG export ----------
const SITE = 'navi9000x.github.io/launchpad-stats';
function save(url, name) {
  const a = document.createElement('a');
  a.href = url; a.download = name.replace(/[^A-Za-z0-9 ._-]/g, ' ').replace(/\s+/g, ' ').trim() + '.png';
  document.body.appendChild(a); a.click(); a.remove();
}
const stamp = () => `${D.window.start} to ${D.window.end}`;
async function exportTrend(btn) {
  const src = chart.canvas, s = src.width / src.clientWidth;
  const pad = 28 * s, head = 74 * s, foot = 40 * s;
  const c = document.createElement('canvas');
  c.width = src.width + pad * 2; c.height = src.height + head + foot + pad;
  const g = c.getContext('2d');
  g.fillStyle = '#232326'; g.fillRect(0, 0, c.width, c.height);
  const label = document.querySelector('[data-m][aria-pressed=true]').textContent;
  const rng = document.querySelector('[data-r][aria-pressed=true]').textContent;
  g.fillStyle = '#F4F4F5'; g.font = `700 ${22 * s}px Inter, sans-serif`; g.textBaseline = 'top';
  g.fillText(`Launchpad ${label.toLowerCase()} · ${rng}`, pad, pad);
  g.fillStyle = '#A1A1AA'; g.font = `500 ${14 * s}px Inter, sans-serif`;
  g.fillText($('trend-cap').textContent + ` · data through ${dS(D.axis[D.axis.length - 1])} ${D.axis[D.axis.length - 1].slice(0, 4)} (UTC)`, pad, pad + 32 * s);
  g.drawImage(src, pad, head);
  g.fillStyle = '#A1A1AA'; g.font = `600 ${14 * s}px Inter, sans-serif`;
  g.fillText(`@navi9000x · ${SITE}`, pad, head + src.height + 12 * s);
  save(c.toDataURL('image/png'), `Launchpad ${label} ${rng} ${D.axis[D.axis.length - 1]}`);
}
async function exportPanel(panel) {
  const btn = panel.querySelector('.dl-panel');
  const credit = document.createElement('div');
  credit.className = 'cap'; credit.style.marginTop = '14px'; credit.style.fontWeight = '600';
  credit.textContent = `${range(D.window.start, D.window.end)} (UTC) · @navi9000x · ${SITE}`;
  btn.style.visibility = 'hidden'; panel.appendChild(credit);
  try {
    await document.fonts.ready;
    const url = await htmlToImage.toPng(panel, {pixelRatio: 2, backgroundColor: '#232326'});
    save(url, `Launchpad ${panel.dataset.name} ${stamp()}`);
  } finally { credit.remove(); btn.style.visibility = ''; }
}

function render() { changes(); growth(); dailyTable(); const r = D.platforms.filter(p => p.buy && p.buy.referral).map(p => '$' + p.ticker); $('ref-note').textContent = r.length ? `${r.join(', ')} buy link is a referral link.` : ''; header(); cards(); bars(); drawChart(); weeks(); checks(); meth(); }

document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b || !D) return;
  if (b.id === 'dl-trend' || b.classList.contains('dl-panel')) {
    const old = b.textContent; b.disabled = true; b.textContent = '…';
    (b.id === 'dl-trend' ? exportTrend(b) : exportPanel(b.closest('.bp')))
      .catch(err => { console.error(err); b.textContent = 'Failed'; setTimeout(() => (b.textContent = old), 2000); })
      .finally(() => { b.disabled = false; if (b.textContent === '…') b.textContent = old; });
    return;
  }
  if (b.id === 'daily-more') { dailyRows = dailyRows > 14 ? 14 : 30; dailyTable(); return; }
  if (b.dataset.m) { ui.m = b.dataset.m; document.querySelectorAll('[data-m]').forEach(x => x.setAttribute('aria-pressed', x === b)); drawChart(); }
  if (b.dataset.r) { ui.r = +b.dataset.r; document.querySelectorAll('[data-r]').forEach(x => x.setAttribute('aria-pressed', x === b)); drawChart(); }
  if (b.id === 'log') { ui.log = !ui.log; b.setAttribute('aria-pressed', ui.log); drawChart(); }
});

async function load() {
  try {
    const r = await fetch('data/latest.json?t=' + Date.now(), {cache: 'no-store'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    D = await r.json();
    window.DATA = D;
    render();
    document.body.dataset.ready = '1';
  } catch (err) {
    $('warn').hidden = false;
    $('warn').textContent = 'Could not load data: ' + err.message;
  }
}
load();
setInterval(load, 10 * 60 * 1000);
setInterval(() => D && ($('upd').textContent = ago(D.generatedAt)), 60 * 1000);
}
