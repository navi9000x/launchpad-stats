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
const ui = {m: 'rev', r: 14, log: false, t: 'line'};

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
  const open = new Set([...document.querySelectorAll('#cards .pc.open')].map(e => e.id));   // keep what the reader expanded
  $('cards').classList.toggle('by3', D.platforms.length > 4 && D.platforms.length % 4 !== 0);   // 5, 6, 7, 9 pads: three across, so the figures never get squeezed
  // every label carries a plain-language explanation: hover on desktop, tap or focus elsewhere
  const tip = (label, text, cls = '') => text ? `<span class="tip ${cls}" tabindex="0" data-tip="${esc(text)}">${label}</span>` : label;
  const row = (label, value, text) => `<div class="row"><span>${tip(label, text)}</span><b>${value}</b></div>`;
  // cheapest first by the multiple without own-token trading; pads without that figure go last, by their plain multiple
  const key = p => p.multipleEx != null ? [0, p.multipleEx] : [1, p.multiple != null ? p.multiple : Infinity];
  const order = [...D.platforms].sort((a, b) => key(a)[0] - key(b)[0] || key(a)[1] - key(b)[1]);
  $('padnav').innerHTML = order.map(p => `<a href="#pad-${esc(p.id)}" data-pad="${esc(p.id)}" style="--c:${p.color}">${img(p, 20)}${esc(p.name)}</a>`).join('');
  $('cards').innerHTML = order.map(p => {
    const t = p.tokenShare, tk = '$' + esc(p.ticker), ex = p.multipleEx != null;
    const basis = t ? (t.basis === 'volume' ? 'launchpad volume' : t.basis === 'fees' ? 'launchpad fee income' : 'launchpad revenue') : 'launchpad trading';
    const off = t && t.all24 > 0 && t.pool24 != null ? Math.max(0, 1 - t.pool24 / t.all24) : null;
    const T = '$' + p.ticker, site = p.revenueSite;
    const wo = `Market cap ÷ (7-day revenue × 52), counting only revenue from coins launched on ${p.name}. Revenue from people trading ${T} itself is left out, because it follows interest in the token rather than use of the launchpad. Lower means more revenue for each dollar of market cap.${t ? ' ' + t.how : ''}`;
    const wi = `Market cap ÷ (7-day revenue × 52), counting all of ${p.name}'s revenue, including fees from trading ${T} itself. Lower means more revenue for each dollar of market cap. It is one week's pace, not a forecast.`;
    return `<div class="card pc${open.has('pad-' + p.id) ? ' open' : ''}" id="pad-${esc(p.id)}" style="--c:${p.color}">
<div class="hd">${img(p, 44)}<div><div class="nm">${esc(p.name)}</div><div class="tk">${tk} · ${esc(p.chain)}</div></div><div class="mc"><b>${short(p.mcap)}</b>${tip('market cap', `Value of all ${T} in circulation at the current price. From CoinGecko, updated hourly and cross-checked against DexScreener.`, 'r')}</div></div>
<div class="hl">
<div>${tip('7-DAY REVENUE', `${p.name}'s own share of trading and launch fees over the last 7 finished days (UTC), before buybacks and burns. Payouts to coin creators and holders are not counted. Source: ${site}. The line below compares it with the 7 days before.`)}<b>${short(p.rev7)}</b>${p.rev7Ex != null ? `<i class="wo"><em>${short(p.rev7Ex)}</em> w/o ${tk}</i>` : ''}<i>${p.wow == null ? '&nbsp;' : (p.wow >= 0 ? '+' : '') + (p.wow * 100).toFixed(0) + '% vs prior 7d'}</i></div>
<div>${tip('MCAP / YEARLY REV', ex ? wo : wi, 'r')}<b>${mult(ex ? p.multipleEx : p.multiple)}</b><i>${ex ? 'w/o ' + tk + (t && !t.exact ? ' · est.' : '') : 'with ' + tk}</i></div>
</div>
<button type="button" class="xp" aria-expanded="${open.has('pad-' + p.id)}"><span class="x1">All stats</span><span class="x2">Fewer stats</span></button>
<div class="det">
<div class="grp">Revenue</div>
${row('Annualized (7 days × 52)', short(p.rev7 * 52), `The last 7 days of revenue multiplied by 52: what ${p.name} would earn in a year if every week looked like this one. A pace, not a forecast.`)}
${row(dS(end) + ' revenue', short(p.latest), `Revenue on the latest finished day (UTC) that every launchpad has reported.${p.estDays && p.estDays.includes(end) ? ' This day is an estimate until the source posts its final figure.' : ''}`)}
${row('Today so far' + (p.today && p.today.estimate ? ' (est.)' : ''), p.today ? short(p.today.usd) : 'n/a', `Revenue for the current UTC day up to the last hourly update, so it is always a partial day. ${p.today ? 'How it is measured: ' + p.today.how + '.' : p.name + ' does not report revenue during the day.'}`)}
${row('7-day revenue w/o ' + tk + (t && !t.exact ? ' (est.)' : ''), p.rev7Ex != null ? short(p.rev7Ex) : 'n/a', t ? `7-day revenue with the part that comes from people trading ${T} itself taken out. This is the revenue the multiple without ${T} is built on. ${t.how}` : `Not available: ${p.name} does not publish enough to separate ${T} trading from the rest.`)}
<div class="row"><span>${tip('Week over week', 'Change in 7-day revenue compared with the 7 days before it.')}</span>${chg(p.wow)}</div>
<div class="grp">Valuation</div>
${row('Multiple w/o ' + tk + (t && !t.exact ? ' (est.)' : ''), mult(p.multipleEx), t ? wo : `Not available: ${p.name} does not publish enough to separate ${T} trading from the rest.`)}
${row('Multiple with ' + tk + ' trading', mult(p.multiple), wi)}
${row(tk + ' share of ' + basis, t ? (t.pct * 100).toFixed(1) + '%' : 'n/a', t ? `How much of ${p.name}'s own fee-paying activity is people trading ${T} rather than coins launched on the pad. Lower means the business leans less on its own token. ${t.how}` : 'Not measurable from what this pad publishes.')}
${off != null ? row(tk + ' traded elsewhere', (off * 100).toFixed(0) + '% · ' + short(t.all24 - t.pool24) + '/day', `Share of all ${T} trading in the last 24 hours that happened on exchanges that pay ${p.name} no fee. It is not part of the launchpad's volume or revenue, so it is left out of the share above. From DexScreener.`) : ''}
${row('Price, 7 days', pc(p.priceChg && p.priceChg['7d']), `Change in the price of ${T} over the last 7 days. From CoinGecko.`)}
<div class="grp">Supply</div>
${row('Burned', burnTxt(p), p.burn ? `${T} permanently removed from supply through buybacks and other burns, all time, and that amount as a share of every token ever issued. Source: ${p.burn.site || p.name}.` : `${p.name} does not publish a burn figure.`)}
</div>${buyLink(p)}</div>`; }).join('');
}
document.addEventListener('click', e => {
  const b = e.target.closest('.pc .xp');
  if (b) { const c = b.closest('.pc'); b.setAttribute('aria-expanded', c.classList.toggle('open')); return; }
  const a = e.target.closest('#padnav a');
  if (a) {                                   // jump to that pad's card and open it
    e.preventDefault();
    const c = document.getElementById('pad-' + a.dataset.pad);
    if (!c) return;
    c.classList.add('open'); c.querySelector('.xp').setAttribute('aria-expanded', 'true');
    c.scrollIntoView({behavior: 'smooth', block: 'start'});
    c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash');
  }
});

function bars() {
  D.platforms.forEach(p => { p.burnShare = p.burn && p.burn.share != null ? p.burn.share : null; });
  D.platforms.forEach(p => { p.tokenPct = p.tokenShare ? p.tokenShare.pct : null; });
  // dir 'low': a smaller number is better, so the smallest is listed first. 'high': the largest first. '' = no better or worse.
  const panel = (title, cap, key, fmt, dir = '', why = '') => {
    const rows = [...D.platforms].filter(p => p[key] != null).sort((a, b) => dir === 'low' ? a[key] - b[key] : b[key] - a[key]);
    const tag = dir ? `<div class="dir ${dir}">${dir === 'low' ? '&#9660; Lower is better' : '&#9650; Higher is better'}${why ? '<span>' + why + '</span>' : ''}</div>` : '';
    const mx = Math.max(...rows.map(p => p[key]));
    return `<div class="card bp" data-name="${esc(title)}"><div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px"><h2>${title}</h2><button type="button" class="dlb dl-panel" aria-label="Download ${esc(title)} as PNG">PNG</button></div><div class="cap">${cap}</div>${tag}` + rows.map(p =>
      `<div class="bl">${img(p, 22)}<span>${esc(p.name)}</span><div class="track"><div class="fill" style="width:${Math.max(p[key] / mx * 100, 1.5).toFixed(2)}%;background:${p.color}"></div></div><b>${fmt(p[key])}</b></div>`).join('') + '</div>';
  };
  $('bars').innerHTML =
    panel('Market cap', 'Token market cap (circulating), USD', 'mcap', short) +
    panel('7-day revenue', "The platform's own cut of trading fees, USD", 'rev7', short, 'high') +
    panel('Market cap / yearly revenue, without platform token trading', "Market cap ÷ (7-day revenue × 52), leaving out revenue from trading the pad's own token. Estimated unless the pad publishes revenue per coin", 'multipleEx', mult, 'low', 'More revenue for each dollar of market cap: a cheaper valuation') +
    panel('Multiple with platform token trading', 'Market cap ÷ (7-day revenue × 52), all revenue counted', 'multiple', mult, 'low', 'More revenue for each dollar of market cap: a cheaper valuation') +
    panel('Platform token share of launchpad activity', "Share of the launchpad's own fee-paying volume, fee income or revenue that comes from its token. Trading of the token on other exchanges pays the launchpad nothing and is not counted", 'tokenPct', x => (x * 100).toFixed(1) + '%', 'low', 'Less of the business depends on trading the pad\'s own token') +
    panel('Supply burned', 'Share of all tokens ever issued that has been burned', 'burnShare', x => (x * 100).toFixed(1) + '%', 'high', 'More of the supply removed for good');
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
  const bars = ui.t === 'bar';
  const datasets = D.platforms.map(p => ({
    label: p.name, data: p.series[ui.m].slice(from).map(v => v == null ? null : (ui.log && v <= 0 ? null : v)),
    borderColor: p.color, backgroundColor: p.color, borderWidth: 2, pointRadius: n > 45 ? 0 : 2.5, pointHoverRadius: 4, tension: 0.2, spanGaps: false,
  }));
  // Daily revenue only: today's revenue so far. Line view: a dotted segment from the last
  // full day. Bar view: a faded bar. Pads with no intraday figure yet (or zero) get nothing.
  const t = D.today;
  const soFar = ui.m === 'rev' && t && t.date > ax[ax.length - 1] ? D.platforms.filter(p => p.today && p.today.usd > 0) : [];
  if (soFar.length) {
    labels.push(dS(t.date) + ' (so far)');
    datasets.forEach(d => d.data.push(null));
    const last = labels.length - 1;
    soFar.forEach(p => {
      if (bars) {
        const d = datasets[D.platforms.indexOf(p)];
        d.data[last] = p.today.usd; d.est = !!p.today.estimate;
        return;
      }
      const data = Array(labels.length).fill(null);
      const prev = p.series.rev[ax.length - 1];
      if (prev != null && !(ui.log && prev <= 0)) data[last - 1] = prev;
      data[last] = p.today.usd;
      datasets.push({label: p.name, soFar: true, est: !!p.today.estimate, data,
        borderColor: p.color, backgroundColor: '#18181B', borderWidth: 2, borderDash: [5, 5], tension: 0,
        pointRadius: c => c.dataIndex === last ? 3.5 : 0, pointHoverRadius: 5, pointBorderWidth: 2, spanGaps: false});
    });
  }
  if (bars) {
    const li = labels.length - 1, partial = soFar.length > 0;
    datasets.forEach((d, i) => {
      const col = D.platforms[i].color;
      Object.assign(d, {
        backgroundColor: c => partial && c.dataIndex === li ? col + '55' : col,
        borderColor: col, borderWidth: c => partial && c.dataIndex === li ? 1.5 : 0,
        borderRadius: 2, borderSkipped: 'bottom', categoryPercentage: 0.8, barPercentage: 0.92,
      });
    });
  }
  const last = labels.length - 1;
  const opts = {
    responsive: true, maintainAspectRatio: false, animation: false, devicePixelRatio: Math.max(2, window.devicePixelRatio || 1),
    interaction: {mode: 'index', intersect: false},
    plugins: {
      legend: {position: 'bottom',
        onClick: (e, item, lg) => { const ch = lg.chart, name = ch.data.datasets[item.datasetIndex].label, show = !ch.isDatasetVisible(item.datasetIndex);
          ch.data.datasets.forEach((d, i) => { if (d.label === name) ch.setDatasetVisibility(i, show); }); ch.update(); },
        labels: {filter: (it, data) => !data.datasets[it.datasetIndex].soFar, color: '#D4D4D8', boxWidth: 12, boxHeight: 12, useBorderRadius: true, borderRadius: 3, padding: 16, font: {family: 'Inter', size: 13}}},
      tooltip: {backgroundColor: '#0F0F11', borderColor: '#3F3F46', borderWidth: 1, padding: 10, titleFont: {family: 'Inter', weight: '600'}, bodyFont: {family: 'Inter'},
        filter: c => !c.dataset.soFar || c.dataIndex === last,
        itemSort: (a, b) => (b.raw ?? -1) - (a.raw ?? -1),
        callbacks: {
          title: items => items.length && items[0].dataIndex === last && soFar.length ? `${dS(t.date)}, so far (${t.hours} of 24h UTC)` : items[0]?.label,
          label: c => ` ${c.dataset.label}${c.dataset.est && c.dataIndex === last ? ' (est.)' : ''}: ${c.raw == null ? 'n/a' : M.fmt(c.raw)}`}},
    },
    scales: {
      x: {ticks: {color: '#A1A1AA', maxRotation: 0, autoSkipPadding: 18, font: {family: 'Inter', size: 12}}, grid: {display: false}},
      y: {type: ui.log ? 'logarithmic' : 'linear', beginAtZero: !ui.log,
        ticks: {color: '#A1A1AA', font: {family: 'Inter', size: 12}, maxTicksLimit: 7, callback: v => M.fmt(+v)}, grid: {color: '#2E2E33'}},
    },
  };
  if (chart) chart.destroy();
  chart = new Chart($('chart'), {type: bars ? 'bar' : 'line', data: {labels, datasets}, options: opts});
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

const tc = {pad: null, per: 'v24'};
function coinCell(c, rows) {
  const logo = c.img && /^coins\/[a-f0-9]{16}\.(png|jpg|webp|gif)$/.test(c.img)
    ? `<img class="ci" src="${esc(c.img)}" alt="" width="30" height="30" loading="lazy">`
    : `<span class="cf" aria-hidden="true">${esc((c.symbol || '?').slice(0, 1).toUpperCase())}</span>`;
  const dup = rows.filter(r => r.symbol === c.symbol).length > 1 ? `<span class="nm">(${esc(c.short || '')})</span>` : '';
  const inner = `${logo}<span><span class="sym">$${esc(c.symbol)}</span>${dup}<span class="nm">${esc(c.name)}</span>${c.platform ? '<span class="badge b-wait">platform token</span>' : ''}${c.url ? ' <span class="ext" aria-hidden="true">&#8599;</span>' : ''}</span>`;
  return c.url && /^https:\/\/pump\.fun\/coin\/[A-Za-z0-9]+$/.test(c.url)
    ? `<a class="coin" href="${esc(c.url)}" target="_blank" rel="noopener" title="Open $${esc(c.symbol)} on pump.fun">${inner}</a>`
    : `<span class="coin" style="display:inline-flex;align-items:center;gap:10px">${inner}</span>`;
}
function topCoins() {
  const T = D.topCoins || {};
  const pads = D.platforms.filter(p => T[p.id]);
  if (!pads.length) { $('tc-sec').hidden = true; return; }
  if (!tc.pad || !T[tc.pad]) tc.pad = pads[0].id;
  $('tc-pads').innerHTML = pads.map(p => `<button type="button" data-tcpad="${esc(p.id)}" aria-pressed="${p.id === tc.pad}" style="--c:${p.color}">${img(p, 18)}${esc(p.name)}</button>`).join('');
  const p = D.platforms.find(x => x.id === tc.pad), t = T[tc.pad];
  const key = tc.per, sk = key === 'v24' ? 'share24' : 'share7';
  // 7 days: a full figure where there is one, otherwise the days recorded so far (shown with a +)
  const val = c => key === 'v24' ? c.v24 : (c.v7 != null ? c.v7 : c.v7p);
  // 7 days ranks the week's coins (a wider pool than today's list); 24h ranks today's
  const pool = key === 'v7' && t.week && t.week.length ? t.week : t.coins;
  const rows = [...pool].filter(c => val(c) != null).sort((a, b) => val(b) - val(a)).slice(0, 10);
  const partial = key === 'v7' && rows.some(c => c.v7 == null);
  const anyShare = rows.some(c => c[sk] != null);
  const anyCap = rows.some(c => c.mcap);
  // what the pad itself kept from each coin's trades, where its cut per coin is published (7 days only)
  const anyRev = key === 'v7' && rows.some(c => c.rev7 != null);
  $('topcoins').classList.toggle('hasrev', anyRev);
  let h = `<thead><tr><th>#</th><th>Coin</th>${anyCap ? '<th class="mc"><span class="lg">Market cap</span><span class="sm">Mcap</span></th>' : ''}<th><span class="lg">Volume, ${key === 'v24' ? '24h' : '7 days'}</span><span class="sm">Vol ${key === 'v24' ? '24h' : '7d'}</span></th>${anyRev ? `<th><span class="lg">Est. revenue to ${esc(p.name)}</span><span class="sm">Rev</span></th>` : ''}${anyShare ? '<th><span class="lg">Share of pad volume</span><span class="sm">Share</span></th>' : ''}</tr></thead><tbody>`;
  h += rows.map((c, i) => `<tr style="--c:${p.color}"><td>${i + 1}</td><td>${coinCell(c, rows)}</td>${anyCap ? `<td class="mc">${c.mcap ? short(c.mcap) : 'n/a'}</td>` : ''}<td>${short(val(c))}${key === 'v7' && c.v7 == null ? `+<span class="nm" style="display:block;margin:0;font-size:12px">${c.v7d} of 7 days</span>` : ''}</td>${anyRev ? `<td>${c.rev7 == null ? 'n/a' : short(c.rev7) + `<span class="nm" style="display:block;margin:0;font-size:12px">${c.feePct}% of volume</span>`}</td>` : ''}${anyShare ? `<td>${c[sk] == null ? 'n/a' : (c[sk] * 100).toFixed(1) + '%'}${c[sk] != null ? `<span class="sharebar"><i style="width:${Math.min(c[sk] * 100, 100).toFixed(1)}%"></i></span>` : ''}</td>` : ''}</tr>`).join('');
  if (!rows.length) h += `<tr><td></td><td colspan="4" class="pend">7-day figures are still building: the site records each coin's 24h volume every hour and needs a full week of records.</td></tr>`;
  $('topcoins').innerHTML = h + '</tbody>';
  const asOf = t.asOf ? ctTime(new Date(t.asOf).getTime() / 1000) : 'n/a';
  const tot = key === 'v24' ? t.pad24 : t.pad7;
  const noShare = {stonkfun: 'StonkFun doesn\u2019t publish a comparable total, so no share is shown.', pons: 'PONS\u2019s published total includes stock-token trading, so a share would mislead; none is shown.'};
  const dexCap = rows.some(c => c.mcapSrc === 'dexscreener');
  $('tc-note').textContent = `Volume${anyCap ? ' and market cap' : ''} from ${t.source}, as of ${asOf}.` + (dexCap ? ' Market caps the launchpad doesn\u2019t list come from DexScreener.' : '') + (tot ? ` ${p.name} total: ${short(tot)}.` : '') + (noShare[tc.pad] ? ' ' + noShare[tc.pad] : '') + (anyRev ? ` Est. revenue = the coin\u2019s 7-day volume \u00d7 ${p.name}\u2019s own cut of each trade on that coin, from its published fee table; the cut differs by coin.` : '') + (partial ? ' A + means the coin has fewer than 7 daily readings so far (new, or not always in the pad\u2019s top list), so its 7-day figure is a floor; the count of days is shown.' : '');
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
    const cell = c => c.status === 'complete' ? `<td>${short(c.usd)}${c.estimate ? '<small>est.</small>' : ''}</td>`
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
  const basisName = {revenue: 'revenue per coin', fees: 'fee income by pair', volume: 'trading volume'};
  const src = D.platforms.map(p => { const t = (D.topCoins || {})[p.id];
    return `<li><b>${esc(p.name)}:</b> revenue from ${esc(p.revenueSite)}` + (p.burn && p.burn.site ? `; burns from ${esc(p.burn.site)}` : '') + (t && t.source ? `; top coins from ${esc(t.source)}` : '') +
      (p.tokenShare ? `; platform token share from ${esc(basisName[p.tokenShare.basis])} (hover the figure for the source and numbers)` : '') + '.</li>'; }).join('');
  $('meth').innerHTML = `
<p><b>Revenue</b> is each launchpad's own share of trading and launch fees, measured when the fees land, before any buybacks or burns. Payouts to token creators and holder rewards are not counted, because they never belong to the platform. ${per}</p>
<p><b>StonkFun</b> shows a larger "Total revenue" on stonkfun.xyz. That figure is close to its gross fees and includes creator and reward payouts, so this page takes stonkfun.xyz's fees for each day and keeps only DefiLlama's net share for that day (its revenue ÷ its fees). Where the two agree on fees, that is DefiLlama's own net figure. DefiLlama counts a fee only when StonkFun claims it and has come up short on busy days (22% short for 20 to 26 Dec 2026, while both sources agreed on what StonkFun spent on buybacks), so on those days the missing fees are put back. The data checks show both figures every hour.</p>
<p><b>Days</b> are UTC. The 7-day window ends on the latest day that every launchpad has reported, so every launchpad always covers the same days. Sources can revise their latest days slightly as fees are claimed and priced.</p>
<p><b>Market cap</b> is CoinGecko's circulating market cap, updated hourly. Each one is cross-checked against DexScreener's pool prices. History charts use each day's close at 00:00 UTC.</p>
<p><b>Mcap / yearly revenue</b> is market cap ÷ (7-day revenue × 52). It is a snapshot of one week's pace, not a forecast. A lower number means more revenue per dollar of market cap.</p>
<p><b>Platform token share</b> is how much of a launchpad's own fee-paying activity over the 7-day window is trading of its token rather than coins launched on it. It counts only the token's pool on the launchpad. Most platform tokens also trade on other exchanges, often far more than on the launchpad itself, but those exchanges keep their own fees and pay the launchpad nothing, so that trading is not part of the launchpad's volume or revenue and is left out. Example: $PONS trades millions of dollars a day across Robinhood Chain, yet only its launchpad pool, a small part of that, earns PONS a fee. Each card shows how much of the token's trading is on other exchanges, and the data checks confirm the launchpad pool's volume against DexScreener every hour. Pads publish different things, so the basis is named on each card: share of revenue (exact, where revenue per coin is published), share of fee income, or share of trading volume. <b>Multiple without platform token trading</b> is the same market cap ÷ yearly revenue with that share of revenue left out. It is exact only on a revenue basis; elsewhere it assumes revenue follows volume and is marked est. Hover a figure to see the numbers behind it. n/a means the pad does not publish enough to measure it. Etchy's cut differs by coin (0.25% to 1.00% of each trade, per its fee table), so its figure is $ETCHY's pool volume times the rate that pool pays, against Etchy's reported revenue.</p>
<p><b>Supply burned</b> is each project's own all-time count of its token burned, through buybacks and other burns: ${D.platforms.filter(p => p.burn).map(p => `$${esc(p.ticker)} ${tok(p.burn.tokens)}${p.burn.usd ? ' (' + short(p.burn.usd) + ' at today\'s price)' : ''}`).join(', ')}. The share is burned ÷ (current supply + burned). For coins with a known 1B starting supply, the data checks confirm that current supply plus burns adds back up to 1B.</p>
<p><b>Today so far</b> is the current UTC day up to the last hourly update, so it is always partial. Etchy and PONS report it directly. StonkFun's is estimated: its site's gross fees so far, times DefiLlama's net-to-gross ratio over the last 7 days. Montra's is its own protocol fees priced at current token prices. Neither aggregator reports intraday.</p>
<p><b>StonkFun's latest finished day</b> can be an estimate for a few hours after midnight UTC: stonkfun.xyz posts the day before DefiLlama does, so the site uses stonkfun.xyz's gross fees times DefiLlama's net-to-gross ratio from the prior 7 days, marked "est.", and switches to that day's own net share when DefiLlama posts it.</p>
<p><b>Price change</b> is CoinGecko's 7-day and 30-day token price change. Revenue growth compares the latest 7 or 30 days with the 7 or 30 days before.</p>
<p><b>What changed</b> compares the latest 7-day window with the one ending a day earlier, plus records and the largest 24-hour market cap move.</p>
<p><b>Top coins</b> ranks each launchpad's top 10 coins by trading volume as the launchpad reports it, over the last 24 hours or 7 days. The 7-day list is ranked by the week's volume, so it can hold coins that are quiet today. Etchy, HOOKIT, Quadra and Rings publish each coin's trades, so their week is complete. Montra, PONS and StonkFun only publish a 24-hour figure per coin, so the site saves each pad's 20 busiest coins every hour and adds the days up; a coin missing some days shows a "+" and the number of days counted, and its real week is at least that. Share = the coin's volume ÷ the launchpad's own total volume over the same period, shown only where the launchpad publishes a comparable total. Revenue per coin isn't published by most of these launchpads, so it isn't shown in this table.</p>
<p><b>Buy links</b> go to each coin's page on pump.fun. Links don't affect any numbers. Not financial advice.</p>
<p><b>Sources.</b> Every figure is pulled hourly from the places below. Market caps and price changes are from CoinGecko, cross-checked against DexScreener. Rings is not on CoinGecko, so its market cap is from DexScreener and it has no price-change figures yet.</p><ul style="margin:0 0 12px 18px;padding:0">${src}</ul>
<p><b>Not included:</b> trading volume. Volume definitions differ too much between platforms and pools to compare fairly, so this page tracks revenue only.</p>`;
}

// ---------- PNG export ----------
const SITE = 'navi9000x.github.io/launchpad-stats';
let saveBtn = null;   // the button that started the current export
const save = (url, name) => savePng(url, name, saveBtn);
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

function render() { changes(); growth(); dailyTable(); topCoins(); header(); cards(); bars(); drawChart(); weeks(); checks(); meth(); }

document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b || !D) return;
  if (b.id === 'dl-trend' || b.classList.contains('dl-panel')) {
    if (sharePending(b)) return;
    const old = b.textContent; b._label = old; b.disabled = true; b.textContent = '…'; saveBtn = b;
    (b.id === 'dl-trend' ? exportTrend(b) : exportPanel(b.closest('.bp')))
      .catch(err => { console.error(err); b.textContent = 'Failed'; setTimeout(() => (b.textContent = old), 2000); })
      .finally(() => { b.disabled = false; if (b.textContent === '…') b.textContent = old; });
    return;
  }
  if (b.dataset.tcpad) { tc.pad = b.dataset.tcpad; topCoins(); return; }
  if (b.dataset.tc) { tc.per = b.dataset.tc; document.querySelectorAll('[data-tc]').forEach(x => x.setAttribute('aria-pressed', x === b)); topCoins(); return; }
  if (b.id === 'daily-more') { dailyRows = dailyRows > 14 ? 14 : 30; dailyTable(); return; }
  if (b.dataset.m) { ui.m = b.dataset.m; document.querySelectorAll('[data-m]').forEach(x => x.setAttribute('aria-pressed', x === b)); drawChart(); }
  if (b.dataset.r) { ui.r = +b.dataset.r; document.querySelectorAll('[data-r]').forEach(x => x.setAttribute('aria-pressed', x === b)); drawChart(); }
  if (b.dataset.t) { ui.t = b.dataset.t; document.querySelectorAll('[data-t]').forEach(x => x.setAttribute('aria-pressed', x === b)); drawChart(); }
  if (b.id === 'log') { ui.log = !ui.log; b.setAttribute('aria-pressed', ui.log); drawChart(); }
});

async function load() {
  try {
    const r = await fetch((window.DATA_URL || 'data/latest.json') + '?t=' + Date.now(), {cache: 'no-store'});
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
