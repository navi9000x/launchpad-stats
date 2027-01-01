/* Launchpad revenue tracker: renders the four graphics from data/latest.json */
{
const ACC = '#F7931A';
const RUNES = window.RUNES_BG;
const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];

// ---------- helpers ----------
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = x => '$' + Math.round(x).toLocaleString('en-US');
const fM = x => '$' + (x / 1e6).toFixed(1) + 'M';
const fK = x => '$' + (x / 1000).toFixed(1) + 'K';
const pct = (x, d = 1) => (x * 100).toFixed(d) + '%';
const signPct = x => (x >= 0 ? '+' : '') + Math.round(x * 100) + '%';
const parts = s => { const [y, m, d] = s.split('-').map(Number); return {y, m, d}; };
const dShort = s => { const p = parts(s); return MONTHS[p.m - 1] + ' ' + p.d; };
const dDayMon = s => { const p = parts(s); return p.d + ' ' + MONTHS[p.m - 1]; };
function range(a, b) {               // "Dec 8 to 14, 2026"
  const A = parts(a), B = parts(b);
  if (A.y !== B.y) return `${dShort(a)}, ${A.y} to ${dShort(b)}, ${B.y}`;
  if (A.m !== B.m) return `${dShort(a)} to ${dShort(b)}, ${B.y}`;
  return `${dShort(a)} to ${B.d}, ${B.y}`;
}
function rangeDM(a, b) {             // "8 to 14 Dec" (daily graphic wording)
  const A = parts(a), B = parts(b);
  if (A.m !== B.m || A.y !== B.y) return `${dDayMon(a)} to ${dDayMon(b)}`;
  return `${A.d} to ${B.d} ${MONTHS[B.m - 1]}`;
}
function ctTime(sec) {               // "7:30 PM CT Dec 14"
  const d = new Date(sec * 1000);
  const t = new Intl.DateTimeFormat('en-US', {timeZone: 'America/Chicago', hour: 'numeric', minute: '2-digit'}).format(d);
  const md = new Intl.DateTimeFormat('en-US', {timeZone: 'America/Chicago', month: 'short', day: 'numeric'}).format(d);
  return `${t} CT ${md}`;
}
function niceMax(v) {                // axis top and step
  const steps = [1e3, 2e3, 2.5e3, 5e3, 1e4, 2e4, 2.5e4, 5e4, 1e5, 2e5, 2.5e5, 5e5, 1e6, 2e6, 5e6];
  const step = steps.find(s => v / s <= 6) || steps[steps.length - 1];
  return {max: Math.max(step, Math.ceil(v / step) * step), step};
}
const axisLab = v => v >= 1e6 ? `$${+(v / 1e6).toFixed(2)}M` : `$${+(v / 1e3).toFixed(1)}K`;
// The lead multiple leaves out revenue from trading the pad's own token. It is used only when every
// pad in the graphic has it, so one column never mixes two definitions.
let EXM = false;
const lm = p => EXM ? p.multipleEx : p.multiple;
const mult = p => lm(p) == null ? 'n/a' : lm(p).toFixed(1) + 'x';
const mult2 = p => lm(p) == null ? 'n/a' : lm(p).toFixed(2) + 'x';
const multHead = () => EXM ? 'MULTIPLE W/O TOKEN' : 'MCAP / ANN. REV';
const multTile = e => EXM ? `MCAP TO ANN. REV, W/O $${esc(e.ticker)}` : 'MCAP TO ANNUALIZED REV';
const multSub = e => EXM ? `${e.multiple.toFixed(2)}x with $${esc(e.ticker)} trading${e.tokenShare && !e.tokenShare.exact ? '. Est.' : ''}` : 'Last 7 days x 52';

function bg(w, h, extra = '') {
  return `width:${w}px;height:${h}px;box-sizing:border-box;color:#FFF;font-family:Inter,sans-serif;background-color:#0E0B09;` +
    `background-image:radial-gradient(ellipse at 0% 0%,rgba(247,147,26,.24),transparent 45%),radial-gradient(ellipse at 100% 100%,${extra || 'rgba(247,147,26,.12)'},transparent 45%),url('${RUNES}');` +
    `background-size:100% 100%,100% 100%,520px 500px;display:flex;flex-direction:column;`;
}
const CARD = 'background:rgba(21,17,14,.96);border:1px solid #3A2E25;border-radius:20px;box-sizing:border-box;';
const img = (p, s, r) => `<img src="${esc(p.logo)}" alt="" style="width:${s}px;height:${s}px;border-radius:${r}px;object-fit:cover;flex:none">`;

let FOCUS = 'etchy';
let HIDE = new Set();            // pads the viewer has switched off (the highlighted pad is always shown)
const NAME = p => esc(p.name.toUpperCase());
function pick(D) {               // pads on the graphics: the focus pad plus the others that are switched on, in config order
  const all = D.platforms;
  const f = all.find(p => p.id === FOCUS) || all[0];
  return [f, ...all.filter(p => p.id !== f.id && !HIDE.has(p.id))].slice(0, 7);
}
const NUM = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight'];
// Today so far: only when today directly follows the 7-day window, and only for pads with a figure above zero.
function partial(D) {
  const t = D.today, end = D.window.end;
  if (!t || !t.date) return null;
  const nx = new Date(end + 'T00:00:00Z'); nx.setUTCDate(nx.getUTCDate() + 1);
  if (nx.toISOString().slice(0, 10) !== t.date) return null;
  const P = pick(D);
  if (!P.some(p => p.today && p.today.usd > 0)) return null;
  return {date: t.date, hours: t.hours, val: p => (p.today && p.today.usd > 0 ? p.today.usd : null), est: p => !!(p.today && p.today.estimate)};
}
const SRCS = {etchy: 'Etchy: etchy.fun', stonkfun: 'StonkFun: stonkfun.xyz fees after creator and reward payouts (net share from DefiLlama)', pons: 'PONS: ponsfamily.com', montra: 'Montra: DefiLlama, matches montramarkets.xyz',
  hookit: 'HOOKIT: hookit.fun/stats', quadra: 'Quadra: quadracomputer.xyz/revenue', rings: 'Rings: api.rings.run ($RINGS buyback)'};
const srcText = P => P.map(p => SRCS[p.id] || `${p.name}: ${p.revenueSite || 'see scorecard'}`).join('. ') + '.' + (EXM ? ' Multiples exclude own-token trading.' : '');
function common(D) {
  const W = D.window;
  const f0 = pick(D)[0];
  const order = D.platforms.filter(p => pick(D).includes(p));
  let P = [f0, ...order.filter(p => p !== f0)].map(p => ({...p}));
  const R0 = P.reduce((a, p) => a + p.rev7, 0), M0 = P.reduce((a, p) => a + p.mcap, 0);
  P.forEach(p => { p.revShare = p.rev7 / R0; p.mcapShare = p.mcap / M0; });
  EXM = P.every(p => p.multipleEx != null && p.multiple != null);
  const by = Object.fromEntries(P.map(p => [p.id, p]));
  const e = P[0];
  const vs = P.slice(1).sort((a, b) => b.mcap - a.mcap)[0];   // comparison pad: the largest market cap among the others
  return {P, W, by, e, vs, R: R0, M: M0,
    win: range(W.start, W.end), mcapTime: ctTime(D.mcapAt)};
}
const SRC = "Etchy: etchy.fun. StonkFun: stonkfun.xyz fees after creator and reward payouts (net share from DefiLlama). PONS: ponsfamily.com. Montra: DefiLlama, matches montramarkets.xyz.";
const foot = (text, size = 12) => `<div style="display:flex;align-items:flex-end;gap:24px"><div style="font-size:${size}px;line-height:1.45;color:#9C9188;flex:1 1 auto">${text}</div><div style="font-size:15px;font-weight:700;color:#D6CCC2;white-space:nowrap">@navi9000x</div></div>`;

// ---------- 1. Revenue vs valuation (the posted image) ----------
function gValuation(D) {
  const {P, W, by, e, vs, R, win, mcapTime} = common(D);
  const bar = (label, key) => {
    const segs = P.map(p => {
      const v = p[key] * 100;
      return `<div style="width:${v.toFixed(3)}%;height:100%;background:${p.color};display:flex;align-items:center;justify-content:center;font-size:17px;font-weight:700;color:#0E0B09;border-right:2px solid #15110E;box-sizing:border-box">${v >= 7 ? v.toFixed(1) + '%' : ''}</div>`;
    }).join('');
    return `<div style="display:grid;grid-template-columns:170px minmax(0,1fr);align-items:center;gap:18px">
<div><div style="font-size:19px;font-weight:700">${label}</div><div style="font-size:15px;color:#B8ADA3;margin-top:2px">${esc(e.name)}: <span style="color:#FFB257;font-weight:700">${pct(e[key])}</span></div></div>
<div style="height:58px;border-radius:12px;overflow:hidden;display:flex">${segs}</div></div>`;
  };
  const legend = P.map(p => `<div style="display:flex;align-items:center;gap:8px"><div style="width:14px;height:14px;border-radius:4px;background:${p.color}"></div><span style="font-size:15px;color:#D6CCC2">${esc(p.name)}</span></div>`).join('');
  const share = `<div style="${CARD}padding:26px 28px;display:flex;flex-direction:column;gap:24px">
<div style="display:flex;justify-content:space-between;align-items:center"><div style="font-size:19px;font-weight:600">Share of combined revenue vs share of combined market cap</div><div style="display:flex;gap:18px">${legend}</div></div>
${bar('7-day revenue', 'revShare')}${bar('Market cap', 'mcapShare')}</div>`;
  const cols = 'grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) minmax(0,1fr) minmax(0,.9fr) minmax(0,.9fr) minmax(0,1fr)';
  const th = `<div style="display:grid;${cols};padding:8px 16px;font-size:12.5px;font-weight:600;letter-spacing:.1em;color:#B8ADA3"><div>PLATFORM</div><div style="text-align:right">7D REVENUE</div><div style="text-align:right">MARKET CAP</div><div style="text-align:right">REV SHARE</div><div style="text-align:right">MCAP SHARE</div><div style="text-align:right">${multHead()}</div></div>`;
  const num = 'font-size:20px;font-weight:700';
  const trs = P.map((p, i) => {
    const lead = p.id === e.id;
    const st = lead ? 'background:linear-gradient(90deg,rgba(247,147,26,.26),rgba(247,147,26,.05));border:1px solid rgba(247,147,26,.65);border-radius:12px' : 'border-bottom:1px solid #3A2E25';
    const many = P.length > 4;       // 5 or 6 pads: tighter rows so the table stays inside the card
    return `<div style="display:grid;${cols};align-items:center;padding:${many ? 4 : 12}px 16px;${st}">
<div style="display:flex;align-items:center;gap:12px">${img(p, many ? 26 : 30, 7)}<div><div style="font-size:${many ? 17 : 19}px;font-weight:${lead ? 800 : 600}">${esc(p.name)}</div>${many ? '' : `<div style="font-size:12.5px;color:#9C9188">${esc(p.chain)}</div>`}</div></div>
<div style="text-align:right;${num}">${money(p.rev7)}</div>
<div style="text-align:right;font-size:18px;color:#D6CCC2">${fM(p.mcap)}</div>
<div style="text-align:right;font-size:18px;color:#D6CCC2">${pct(p.revShare)}</div>
<div style="text-align:right;font-size:18px;color:#D6CCC2">${pct(p.mcapShare)}</div>
<div style="text-align:right;${num};color:${lead ? '#FFB257' : '#FFF'}">${mult2(p)}</div></div>`;
  }).join('');
  const table = `<div style="${CARD}padding:8px 14px 10px;flex:1 1 auto;display:flex;flex-direction:column">${th}<div style="flex:1 1 auto;display:flex;flex-direction:column;justify-content:${P.length >= 4 ? 'space-evenly' : 'flex-start'};gap:${P.length > 4 ? 2 : 10}px;padding-top:${P.length >= 4 ? 0 : 10}px">${trs}</div></div>`;
  const tile = (lab, big, sub, color = '#FFF', size = 44) => `<div style="${CARD}flex:1 1 0;display:flex;justify-content:space-between;align-items:center;gap:12px;padding:0 22px">
<div style="display:flex;flex-direction:column;gap:5px;min-width:0"><div style="font-size:13.5px;font-weight:600;letter-spacing:.13em;color:#B8ADA3">${lab}</div><div style="font-size:15px;color:#D6CCC2">${sub}</div></div>
<div style="font-size:${big.length > 5 ? Math.round(size * 0.82) : size}px;font-weight:700;color:${color};white-space:nowrap">${big}</div></div>`;
  const hero = `<div style="${CARD}flex:1.25 1 0;background:linear-gradient(135deg,rgba(247,147,26,.30),rgba(20,14,8,.97) 70%);border:1.5px solid rgba(247,147,26,.85);box-shadow:0 0 34px rgba(247,147,26,.32);display:flex;flex-direction:column;justify-content:center;gap:6px;padding:0 24px">
<div style="font-size:15px;font-weight:700;letter-spacing:.1em;color:#FFB257">${NAME(e)} · 7-DAY REVENUE</div>
<div style="font-size:56px;line-height:1;font-weight:700;text-shadow:0 0 20px rgba(247,147,26,.4)">${money(e.rev7)}</div>
<div style="font-size:16px;color:#D6CCC2">at a <span style="color:#FFF;font-weight:700">${fM(e.mcap)}</span> market cap</div></div>`;
  const recSub = e.latestIsRecord ? 'Highest day on record' : `Record: ${money(e.best.usd)} on ${dShort(e.best.d)}`;
  const rr = e.rev7 / vs.rev7, mr = vs.mcap / e.mcap;
  const vsSub = mr >= 1 ? `the revenue at 1/${Math.round(mr)} the market cap` : `the revenue at ${(1 / mr).toFixed(1)}x the market cap`;
  const right = hero +
    tile(multTile(e), mult2(e), multSub(e), ACC, 48) +
    tile(`${dShort(W.end).toUpperCase()} REVENUE`, money(e.latest), recSub, '#FFF', 40) +
    tile(`VS ${NAME(vs)}`, rr.toFixed(1) + 'x', vsSub, '#FFF', 46);
  const ft = `Revenue = each platform's own share of trading fees, ${win} (UTC), before buybacks and burns, counted when claimed. Sources: ${srcText(P)} Market caps: CoinGecko circulating, ${mcapTime}. Annualized = 7 days x 52.`;
  return `<div style="${bg(1600, 900)}padding:32px 46px 22px;gap:18px">
<div style="display:flex;justify-content:space-between;align-items:center;height:74px">
<div style="display:flex;align-items:center;gap:20px">${img(e, 70, 16)}
<div style="font-size:60px;font-weight:700;letter-spacing:.02em;color:${ACC};text-shadow:0 0 28px rgba(247,147,26,.55)">${NAME(e)}</div>
<div style="width:2px;height:54px;background:#3A2E25;margin:0 6px"></div>
<div style="display:flex;flex-direction:column;gap:4px"><div style="font-size:30px;font-weight:700">Launchpad revenue vs valuation</div><div style="font-size:18px;color:#B8ADA3">${P.map(p => '$' + esc(p.ticker)).join(', ').replace(/, ([^,]*)$/, ' and $1')} · ${win}</div></div></div>
<div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px"><div style="font-size:14px;font-weight:600;letter-spacing:.16em;color:#B8ADA3">COMBINED 7-DAY REVENUE</div><div style="font-size:38px;font-weight:700">${money(R)}</div></div></div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) 430px;gap:22px;flex:1 1 auto;min-height:0">
<div style="display:flex;flex-direction:column;gap:18px;min-width:0">${share}${table}</div>
<div style="display:flex;flex-direction:column;gap:14px">${right}</div></div>
${foot(ft)}</div>`;
}

// ---------- 2. Daily fee revenue, all four ----------
function gDaily(D) {
  const {P, W, R, mcapTime} = common(D);
  const days = W.days; // context + 7
  const f = money;
  const hdr = P.map((p, i) => (i ? '<div style="width:2px;height:44px;background:#3A2E25"></div>' : '') +
    `<div style="display:flex;align-items:center;gap:${P.length > 6 ? 9 : 14}px">${img(p, P.length > 6 ? 38 : 52, P.length > 6 ? 9 : 12)}<div style="font-size:${P.length > 6 ? 25 : 34}px;font-weight:800;letter-spacing:.02em;color:${p.color}">${esc(p.name.toUpperCase())}</div></div>`).join('');   // 7 pads: smaller, so the row stays inside the card
  const PT = partial(D), NG = PT ? 9 : 8, nP = P.length, many = nP > 4;   // many: tighter layout so 5 or 6 pads fit
  const Wd = 1150, H = 236, Lp = 58, T = 12, B = 30;
  const pw = Wd - Lp - 10, ph = H - T - B, gw = pw / NG, gap = nP > 4 ? 3 : 4, bw = Math.min(gw * 0.2, (gw * 0.78 - (nP - 1) * gap) / nP);
  const top = Math.max(...P.flatMap(p => p.window), ...(PT ? P.map(p => PT.val(p) || 0) : []));
  const ax = niceMax(top);
  const Y = v => T + ph * (1 - v / ax.max);
  const svg = [`<svg viewBox="0 0 ${Wd} ${H}" style="width:100%;height:auto;display:block" role="img" aria-label="Daily revenue by platform">`];
  for (let g = 0; g <= ax.max + 1e-6; g += ax.step)
    svg.push(`<line x1="${Lp}" x2="${Wd - 10}" y1="${Y(g).toFixed(1)}" y2="${Y(g).toFixed(1)}" stroke="#33291F"/><text x="${Lp - 10}" y="${(Y(g) + 5).toFixed(1)}" text-anchor="end" font-size="15" fill="#B8ADA3" font-family="Inter">${axisLab(g)}</text>`);
  for (let d = 0; d < NG; d++) {
    const today = d === 8;
    const x0 = Lp + d * gw + (gw - nP * bw - (nP - 1) * gap) / 2;
    P.forEach((p, i) => {
      const v = today ? PT.val(p) : p.window[d], x = x0 + i * (bw + gap);
      if (v == null) return;
      svg.push(today
        ? `<rect x="${(x + 0.75).toFixed(1)}" y="${Y(v).toFixed(1)}" width="${(bw - 1.5).toFixed(1)}" height="${Math.max(Y(0) - Y(v), 1).toFixed(1)}" rx="4" fill="${p.color}" fill-opacity=".32" stroke="${p.color}" stroke-width="1.5" stroke-dasharray="4 3"/>`
        : `<rect x="${x.toFixed(1)}" y="${Y(v).toFixed(1)}" width="${bw.toFixed(1)}" height="${(Y(0) - Y(v)).toFixed(1)}" rx="4" fill="${p.color}"/>`);
    });
    svg.push(`<text x="${(Lp + d * gw + gw / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle" font-size="16" fill="${today ? '#B8ADA3' : '#E4E4E7'}" font-family="Inter">${today ? dShort(PT.date) + ' so far' : dShort(days[d])}</text>`);
  }
  if (PT) svg.push(`<line x1="${(Lp + 8 * gw).toFixed(1)}" x2="${(Lp + 8 * gw).toFixed(1)}" y1="${T}" y2="${Y(0).toFixed(1)}" stroke="#4A4D57" stroke-dasharray="4 4"/>`);
  svg.push(`<line x1="${(Lp + gw).toFixed(1)}" x2="${(Lp + gw).toFixed(1)}" y1="${T}" y2="${Y(0).toFixed(1)}" stroke="#4A4D57" stroke-dasharray="4 4"/><text x="${(Lp + gw - 8).toFixed(1)}" y="${T + 12}" text-anchor="end" font-size="13" fill="#B8ADA3" font-family="Inter">Last 7 days &#8594;</text></svg>`);
  const legend = P.map(p => `<div style="display:flex;align-items:center;gap:8px"><div style="width:16px;height:16px;border-radius:4px;background:${p.color}"></div><span style="color:#E4E4E7">${esc(p.name)}</span><span style="font-weight:700">${f(p.rev7)}</span></div>`).join('');
  const chart = `<div style="${CARD}border-radius:18px;padding:16px 20px 10px;display:flex;flex-direction:column;gap:8px"><div style="display:flex;gap:${many ? 14 : 28}px;font-size:${many ? 14.5 : 17}px;white-space:nowrap">${legend}</div>${svg.join('')}</div>`;
  const cols = `grid-template-columns:${many ? 1.9 : 1.1}fr repeat(${nP},minmax(0,1fr))`;
  const th = `<div style="display:grid;${cols};padding:${many ? 6 : 8}px 18px;font-size:${many ? 12.5 : 14}px;font-weight:700;letter-spacing:.08em;color:#B8ADA3;border-bottom:1px solid #3A2E25"><div>DAY</div>` +
    P.map(p => `<div style="display:flex;align-items:center;justify-content:flex-end;gap:8px">${img(p, 20, 5)}<span style="color:${p.color}">${esc(p.name.toUpperCase())}</span></div>`).join('') + '</div>';
  let rows = '';
  const rp = many ? (PT ? 4 : 6) : PT ? 7 : 9;   // tighter rows when the extra "so far" row is shown, or with many pads
  for (let d = 0; d < 8; d++) {
    const b = d % 2 ? 'background:rgba(255,255,255,.03);' : '';
    rows += `<div style="display:grid;${cols};padding:${rp}px 18px;font-size:17px;${b}"><div style="color:#E4E4E7">${dShort(days[d])}</div>` + P.map(p => `<div style="text-align:right">${f(p.window[d])}</div>`).join('') + '</div>';
  }
  if (PT) rows += `<div style="display:grid;${cols};padding:${rp}px 18px;font-size:17px;color:#B8ADA3;font-style:italic"><div style="white-space:nowrap">${dShort(PT.date)} so far <span style="font-size:13px">(${PT.hours} of 24h)</span></div>` +
    P.map(p => `<div style="text-align:right">${PT.val(p) == null ? 'n/a' : f(PT.val(p)) + (PT.est(p) ? '*' : '')}</div>`).join('') + '</div>';
  rows += `<div style="display:grid;${cols};padding:${rp}px 18px;margin-top:4px;font-size:${many ? 17 : 19}px;font-weight:800;border-top:1px solid #3A3D46;border-bottom:1px solid #3A3D46"><div style="white-space:nowrap">Last 7 days <span style="font-weight:500;color:#B8ADA3;font-size:15px">(${rangeDM(W.start, W.end).replace(/(\d+) to (\d+) (\w+)/, '$3 $1 to $2')})</span></div>` + P.map(p => `<div style="text-align:right">${f(p.rev7)}</div>`).join('') + '</div>';
  rows += `<div style="display:grid;${cols};padding:${many ? 5 : 8}px 18px;font-size:17px"><div style="color:#B8ADA3">Market cap</div>` + P.map(p => `<div style="text-align:right;font-weight:600">${fM(p.mcap)}</div>`).join('') + '</div>';
  const table = `<div style="${CARD}border-radius:18px;padding:6px 0 8px;flex:1 1 auto">${th}${rows}</div>`;
  let cards = P.map(p => `<div style="${CARD}border-radius:18px;position:relative;flex:1 1 0;border-color:${p.color}88;box-shadow:0 0 18px ${p.color}22;display:flex;align-items:center;gap:${many ? 12 : 16}px;padding:0 ${many ? 14 : 20}px">${img(p, many ? 40 : 58, many ? 10 : 14)}<div style="display:flex;flex-direction:column;gap:3px"><div style="font-size:16px;font-weight:800;letter-spacing:.06em;color:${p.color}">${esc(p.name.toUpperCase())}</div>${many ? '' : '<div style="font-size:12.5px;font-weight:600;letter-spacing:.1em;color:#B8ADA3;margin-top:-2px">FEE REVENUE, LAST 7 DAYS</div>'}<div style="font-size:${many ? 25 : 33}px;font-weight:800;line-height:1.05">${f(p.rev7)}</div><div style="font-size:${many ? 13 : 14}px;color:#B8ADA3">Market cap <span style="color:#E4E4E7;font-weight:600">${fM(p.mcap)}</span>${many ? ` · ${dShort(W.end)} <span style="color:#E4E4E7;font-weight:600">${f(p.latest)}</span>` : ''}</div>${many ? '' : `<div style="font-size:14px;color:#B8ADA3">${dShort(W.end)}: <span style="color:#E4E4E7;font-weight:600">${f(p.latest)}</span>${p.id === FOCUS && p.latestIsRecord ? ', record day' : ''}</div>`}</div><div style="margin-left:auto;flex:none;width:${many ? 104 : 116}px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;padding:${many ? 5 : 12}px 6px;border-radius:14px;background:${p.color}1A;border:1px solid ${p.color}66"><div style="font-size:${many ? 27 : 38}px;font-weight:800;line-height:1;color:#FFFFFF">${mult(p)}</div><div style="font-size:${many ? 9.5 : 11}px;font-weight:600;letter-spacing:.06em;color:#C4C4CC;text-align:center;line-height:1.25">${EXM ? (many ? 'MCAP / YEARLY REV<br>W/O OWN TOKEN' : 'MCAP TO<br>YEARLY REV,<br>W/O OWN TOKEN') : 'MCAP TO<br>ANNUALIZED<br>REVENUE'}</div></div></div>`).join('');
  // pie
  let a = -Math.PI / 2; const cx = 62, cy = 62, Rr = 58;
  const paths = P.map(p => {
    const frac = p.revShare, b = a + frac * 2 * Math.PI;
    const x1 = cx + Rr * Math.cos(a), y1 = cy + Rr * Math.sin(a), x2 = cx + Rr * Math.cos(b), y2 = cy + Rr * Math.sin(b);
    const s = frac >= 0.9999 ? `<circle cx="${cx}" cy="${cy}" r="${Rr}" fill="${p.color}"/>` :
      `<path d="M${cx},${cy} L${x1.toFixed(2)},${y1.toFixed(2)} A${Rr},${Rr} 0 ${frac > 0.5 ? 1 : 0} 1 ${x2.toFixed(2)},${y2.toFixed(2)} Z" fill="${p.color}" stroke="#14151B" stroke-width="2"/>`;
    a = b; return s;
  }).join('');
  const leg = P.map(p => `<div style="display:flex;align-items:center;gap:6px;font-size:13px"><div style="width:10px;height:10px;border-radius:3px;flex:none;background:${p.color}"></div><span style="color:#D4D4D8">${esc(p.name)}</span><span style="font-weight:700;margin-left:auto">${pct(p.revShare)}</span></div>`).join('');
  if (!many) cards += `<div style="${CARD}border-radius:18px;flex:1.15 1 0;display:flex;align-items:center;gap:18px;padding:0 20px"><svg viewBox="0 0 124 124" role="img" aria-label="Share of total fee revenue" style="width:124px;height:124px;flex:none">${paths}</svg><div style="display:flex;flex-direction:column;gap:4px;flex:1 1 auto;min-width:0"><div style="font-size:12.5px;font-weight:600;letter-spacing:.1em;color:#B8ADA3">TOTAL FEE REVENUE, ${nP === 2 ? 'BOTH' : 'ALL ' + nP}</div><div style="font-size:14px;color:#B8ADA3">${range(W.start, W.end)}</div><div style="font-size:30px;font-weight:800;line-height:1.05">${f(R)}</div><div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:12px;row-gap:2px;margin-top:4px">${leg}</div></div></div>`;
  const yr = parts(W.end).y;
  const pt = PT ? ` ${dShort(PT.date)} so far covers ${PT.hours} of 24 hours (UTC)${P.some(p => PT.val(p) != null && PT.est(p)) ? '; * = estimate' : ''}${P.some(p => PT.val(p) == null) ? '; n/a = not reported intraday' : ''}, not counted in totals.` : '';
  const ft = `Fee revenue = the platform's own share of trading fees, before buybacks and burns, counted when fees are claimed; annualized = last 7 days x 52. Sources: ${srcText(P)} Market caps: CoinGecko circulating, ${mcapTime}.${pt}`;
  return `<div style="${bg(1672, 941, 'rgba(247,147,26,.12)').replace('.24),transparent', '.22),transparent')}padding:18px 32px 16px;gap:14px">
<div style="display:flex;flex-direction:column;align-items:center;gap:6px"><div style="font-size:15px;font-weight:700;letter-spacing:.22em;color:#D4D4D8">LAUNCHPAD FEE REVENUE, LAST 7 DAYS</div><div style="display:flex;align-items:center;gap:${nP > 6 ? 12 : nP > 4 ? 18 : 28}px">${hdr}</div><div style="font-size:17px;color:#B8ADA3">Daily fee revenue, ${rangeDM(W.context, W.end)} ${yr} (UTC). Totals cover the last 7 days, ${rangeDM(W.start, W.end)}.${PT ? ` ${dShort(PT.date)} is partial.` : ''}</div></div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) 470px;gap:18px;flex:1 1 auto;min-height:0">
<div style="display:flex;flex-direction:column;gap:14px;min-width:0">${chart}${table}</div>
<div style="display:flex;flex-direction:column;gap:${many ? 8 : 12}px">${cards}</div></div>
${foot(ft, 12.5)}</div>`;
}

// ---------- 3. Revenue per $1M of market cap ----------
function gPer1m(D) {
  const {P, win, mcapTime} = common(D);
  const rows = [...P].sort((a, b) => b.per1m - a.per1m);
  const mx = rows[0].per1m;
  const trs = rows.map(r => `<div style="display:grid;grid-template-columns:300px minmax(0,1fr) 170px;align-items:center;gap:28px">
<div style="display:flex;align-items:center;gap:16px">${img(r, 60, 14)}
<div><div style="font-size:28px;font-weight:700">${esc(r.name)}</div><div style="font-size:16px;color:#B8ADA3;margin-top:2px">${esc(r.chain)}</div></div></div>
<div style="display:flex;flex-direction:column;gap:10px">
<div style="height:34px;border-radius:10px;background:rgba(255,255,255,.05);overflow:hidden"><div style="width:${Math.max(r.per1m / mx * 100, 1.2).toFixed(2)}%;height:100%;border-radius:10px;background:linear-gradient(90deg,${r.color}99,${r.color});box-shadow:0 0 22px ${r.color}66"></div></div>
<div style="font-size:16px;color:#B8ADA3">${money(r.rev7)} revenue &nbsp;/&nbsp; ${fM(r.mcap)} market cap</div></div>
<div style="text-align:right;font-size:46px;font-weight:700;color:${r.color}">${fK(r.per1m)}</div></div>`).join('');
  const ft = `Fee revenue = each platform's own share of trading fees, ${win} (UTC), before buybacks and burns, counted when claimed. Sources: ${srcText(P)} Market caps: CoinGecko circulating, ${mcapTime}.`;
  return `<div style="${bg(1600, 900, 'rgba(120,90,200,.10)').replace('.24),transparent', '.16),transparent')}padding:48px 64px 30px">
<div><div style="font-size:16px;font-weight:600;letter-spacing:.18em;color:#B8ADA3">LAUNCHPAD FEE REVENUE · ${esc(win.toUpperCase())}</div>
<div style="font-size:58px;font-weight:700;margin-top:12px;letter-spacing:-.01em">Weekly revenue per $1M of market cap</div>
<div style="font-size:21px;color:#D6CCC2;margin-top:10px">How much fee revenue each launchpad earned in 7 days for every $1M its token is valued at</div></div>
<div style="flex:1 1 auto;margin-top:40px;background:rgba(21,17,14,.92);border:1px solid #3A2E25;border-radius:24px;padding:40px 48px;display:flex;flex-direction:column;justify-content:space-between">${trs}</div>
<div style="margin-top:20px">${foot(ft, 12.5)}</div></div>`;
}

// ---------- 4. Focus pad daily revenue (record day graphic) ----------
function gEtchy(D) {
  const {P, W, e, R, win, mcapTime} = common(D);
  const days = W.days.slice(1), vals = e.window.slice(1);
  const PT = partial(D), tv = PT ? PT.val(e) : null;
  const ax = niceMax(Math.max(...vals, tv || 0));
  const bestI = vals.indexOf(Math.max(...vals));
  const bestIsATH = days[bestI] === e.best.d;
  const bars = days.map((d, i) => {
    const h = Math.round(vals[i] / ax.max * 210), hi = i === bestI;
    return `<div style="flex:1 1 0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;gap:6px">
<div style="font-size:15px;font-weight:700;color:${hi ? '#FFB257' : '#FFFFFF'}">${fK(vals[i])}</div>
<div style="width:58%;height:${h}px;border-radius:8px 8px 2px 2px;background:linear-gradient(180deg,#FFB257,${ACC});box-shadow:0 0 18px rgba(247,147,26,.5)"></div>
<div style="font-size:15px;color:#D6CCC2">${dShort(d)}</div></div>`;
  }).join('') + (tv == null ? '' : `<div style="flex:1 1 0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;gap:6px">
<div style="font-size:15px;font-weight:700;color:#B8ADA3">${fK(tv)}${PT.est(e) ? '*' : ''}</div>
<div style="width:58%;height:${Math.max(Math.round(tv / ax.max * 210), 2)}px;box-sizing:border-box;border-radius:8px 8px 2px 2px;background:rgba(247,147,26,.28);border:1.5px dashed ${ACC}"></div>
<div style="font-size:15px;color:#B8ADA3;white-space:nowrap">${dShort(PT.date)} so far</div></div>`);
  const note = bestIsATH ? `${dShort(days[bestI])} is its highest day on record` : `Best day this week: ${dShort(days[bestI])}`;
  const chart = `<div style="${CARD}border-color:rgba(247,147,26,.45);box-shadow:0 0 32px rgba(247,147,26,.16);padding:20px 26px 16px;display:flex;flex-direction:column;gap:10px;height:338px">
<div style="display:flex;justify-content:space-between;align-items:center"><div style="display:flex;align-items:center;gap:10px"><div style="width:16px;height:16px;border-radius:4px;background:${ACC}"></div><div style="font-size:18px;font-weight:600">${esc(e.name)} daily fee revenue</div></div><div style="font-size:15px;color:#B8ADA3">${note}</div></div>
<div style="flex:1 1 auto;display:flex;gap:14px;align-items:stretch;border-bottom:1px solid #3A2E25">${bars}</div></div>`;
  const cols = 'grid-template-columns:minmax(0,1.5fr) minmax(0,1.3fr) minmax(0,1fr) minmax(0,.8fr) minmax(0,1fr) minmax(0,1fr)';
  const th = `<div style="display:grid;${cols};padding:10px 16px;font-size:13px;font-weight:600;letter-spacing:.1em;color:#B8ADA3"><div>PLATFORM</div><div>CHAIN</div><div style="text-align:right">7D REVENUE</div><div style="text-align:right">WOW</div><div style="text-align:right">MARKET CAP</div><div style="text-align:right">${multHead()}</div></div>`;
  const trs = P.map((r, i) => {
    const lead = r.id === e.id, w = r.wow;
    const wc = w == null ? '#B8ADA3' : lead ? (w >= 0 ? '#FFB257' : '#FF7A7A') : (w >= 0 ? '#4ADE80' : '#FF7A7A');
    const st = lead ? 'background:linear-gradient(90deg,rgba(247,147,26,.28),rgba(247,147,26,.06));border:1px solid rgba(247,147,26,.7);border-radius:14px;box-shadow:0 0 22px rgba(247,147,26,.22)' : 'border-bottom:1px solid #3A2E25';
    const nc = lead ? '#FFFFFF' : '#E8E0D8';
    const many = P.length > 4;
    return `<div style="display:grid;${cols};align-items:center;padding:${many ? 4 : 11}px 16px;${st}">
<div style="display:flex;align-items:center;gap:12px">${img(r, many ? 26 : 32, 8)}<div style="font-size:${many ? 18 : 21}px;font-weight:${lead ? 800 : 600};color:${nc}">${esc(r.name)}</div></div>
<div style="font-size:16px;color:#B8ADA3">${esc(r.chain)}</div>
<div style="text-align:right;font-size:22px;font-weight:700;color:${nc}">${money(r.rev7)}</div>
<div style="text-align:right;font-size:18px;font-weight:700;color:${wc}">${w == null ? 'n/a' : signPct(w)}</div>
<div style="text-align:right;font-size:18px;color:#D6CCC2">${fM(r.mcap)}</div>
<div style="text-align:right;font-size:22px;font-weight:700;color:${lead ? '#FFB257' : '#FFFFFF'}">${mult(r)}</div></div>`;
  }).join('');
  const table = `<div style="${CARD}padding:8px 14px 12px;flex:1 1 auto;display:flex;flex-direction:column;justify-content:space-between">${th}${trs}</div>`;
  const peers = P.slice(1).map(lm).filter(x => x != null).sort((a, b) => a - b);
  const card = (lab, sub, big, color, size) => `<div style="${CARD}flex:1 1 0;display:flex;justify-content:space-between;align-items:center;padding:0 24px">
<div style="display:flex;flex-direction:column;gap:6px"><div style="font-size:15px;font-weight:600;letter-spacing:.14em;color:#B8ADA3">${lab}</div><div style="font-size:16px;color:#D6CCC2">${sub}</div></div>
<div style="font-size:${big.length > 4 ? Math.round(size * 0.8) : size}px;font-weight:700;color:${color};white-space:nowrap">${big}</div></div>`;
  const cards = `<div style="${CARD}flex:1.2 1 0;background:linear-gradient(135deg,rgba(247,147,26,.30),rgba(20,14,8,.97) 70%);border:1.5px solid rgba(247,147,26,.85);box-shadow:0 0 34px rgba(247,147,26,.35);display:flex;align-items:center;gap:18px;padding:0 24px">
${img(e, 80, 18)}<div style="display:flex;flex-direction:column;gap:4px"><div style="font-size:17px;font-weight:700;letter-spacing:.08em;color:#FFB257">${NAME(e)} · 7D FEE REVENUE</div>
<div style="font-size:54px;line-height:1;font-weight:700;text-shadow:0 0 20px rgba(247,147,26,.45)">${money(e.rev7)}</div></div></div>` +
    card(multTile(e), peers.length ? `Peers: ${peers[0].toFixed(1)}x to ${peers[peers.length - 1].toFixed(1)}x` : '', mult(e), ACC, 56) +
    card('WEEK OVER WEEK', e.prev7 == null ? 'Prior week not available' : `${fK(e.prev7)} to ${fK(e.rev7)}`, e.wow == null ? 'n/a' : signPct(e.wow), e.wow != null && e.wow < 0 ? '#FF7A7A' : ACC, 50) +
    card(`SHARE OF FEES, ${P.length === 2 ? 'BOTH PADS' : 'ALL ' + P.length}`, `Record day ${dShort(e.best.d)}: ${money(e.best.usd)}`, pct(e.revShare), '#FFFFFF', 50);
  const title = e.latestIsRecord ? 'Record revenue day' : 'Daily fee revenue';
  const ft = `Fee revenue = each platform's own share of trading fees, before buybacks and burns, counted when fees are claimed. UTC days; WoW = ${range(W.start, W.end)} vs ${range(W.prevStart, W.prevEnd)}.${tv == null ? '' : ` ${dShort(PT.date)} so far covers ${PT.hours} of 24 hours${PT.est(e) ? ' (* estimate)' : ''}.`} Sources: ${srcText(P)} Annualized = 7 days x 52. Market caps: CoinGecko circulating, ${mcapTime}.`;
  return `<div style="${bg(1600, 900)}padding:34px 46px 24px;gap:20px">
<div style="display:flex;justify-content:space-between;align-items:center;height:76px">
<div style="display:flex;align-items:center;gap:20px">${img(e, 72, 16)}
<div style="font-size:62px;font-weight:700;letter-spacing:.02em;color:${ACC};text-shadow:0 0 28px rgba(247,147,26,.55)">${NAME(e)}</div>
<div style="width:2px;height:54px;background:#3A2E25;margin:0 6px"></div>
<div style="display:flex;flex-direction:column;gap:4px"><div style="font-size:30px;font-weight:700">${title}</div><div style="font-size:18px;color:#B8ADA3">${e.id === 'etchy' ? 'Bitcoin Runes at Solana speed' : esc(e.chain)}</div></div></div>
<div style="display:flex;flex-direction:column;align-items:flex-end;gap:6px"><div style="font-size:15px;font-weight:600;letter-spacing:.16em;color:#B8ADA3">LAUNCHPAD FEE REVENUE</div><div style="font-size:22px;font-weight:600">${win}</div></div></div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) 450px;gap:24px;flex:1 1 auto;min-height:0">
<div style="display:flex;flex-direction:column;gap:18px;min-width:0">${chart}${table}</div>
<div style="display:flex;flex-direction:column;gap:14px">${cards}</div></div>
${foot(ft)}</div>`;
}

// Neutral on purpose: no highlighted pad and no pad's colors in the frame, so it reads as a comparison of all of them.
function gOwnToken(D) {
  const {P, W, mcapTime} = common(D);
  const rows = [...P].sort((a, b) => (a.multipleEx ?? 1e9) - (b.multipleEx ?? 1e9));
  const mx = Math.max(...rows.map(p => p.multipleEx || 0), 1e-9);
  const basis = {volume: 'of launchpad volume', fees: 'of launchpad fee income', revenue: 'of launchpad revenue'};
  const big = rows.length > 4 ? 30 : 34, logo = rows.length > 4 ? 52 : 60;
  const track = (w, c) => `<div style="flex:1 1 auto;height:22px;border-radius:11px;background:#2E2E33;overflow:hidden"><div style="width:${w.toFixed(2)}%;height:100%;border-radius:11px;background:${c}"></div></div>`;
  const val = (top, sub) => `<div style="width:200px;flex:none;text-align:right"><div style="font-size:${big}px;font-weight:800;line-height:1.05">${top}</div><div style="font-size:13.5px;color:#A1A1AA;margin-top:4px;white-space:nowrap">${sub}</div></div>`;
  const grid = 'display:grid;grid-template-columns:330px minmax(0,1fr) minmax(0,1fr);gap:34px;align-items:center;';
  const trs = rows.map((p, i) => {
    const t = p.tokenShare;
    return `<div style="${grid}padding:10px 16px;${i < rows.length - 1 ? 'border-bottom:1px solid #34343A' : ''}">
<div style="display:flex;align-items:center;gap:16px">${img(p, logo, 13)}<div><div style="font-size:27px;font-weight:700">${esc(p.name)}</div><div style="font-size:15px;color:#A1A1AA">$${esc(p.ticker)} · ${esc(p.chain)}</div></div></div>
<div style="display:flex;align-items:center;gap:18px">${track(t ? Math.max(t.pct * 100, 1.2) : 0, p.color)}${val(t ? (t.pct * 100).toFixed(1) + '%' : 'n/a', t ? basis[t.basis] : 'not published')}</div>
<div style="display:flex;align-items:center;gap:18px">${track(p.multipleEx != null ? Math.max(p.multipleEx / mx * 100, 1.2) : 0, p.color)}${val(p.multipleEx != null ? p.multipleEx.toFixed(2) + 'x' : 'n/a', p.multiple != null ? `${p.multiple.toFixed(2)}x with $${esc(p.ticker)}${t && !t.exact ? ' · est.' : ''}` : '')}</div></div>`;
  }).join('');
  const how = [...new Set(rows.filter(p => p.tokenShare).map(p => p.tokenShare.basis))];
  const ft = `Revenue = each platform's own share of trading fees, before buybacks and burns. Token share uses what each pad publishes${how.includes('revenue') ? ': revenue per coin (exact)' : ''}${how.includes('fees') ? ', fee income by pair' : ''}${how.includes('volume') ? ', or trading volume' : ''}. A token's trading on other exchanges pays the launchpad nothing and is not counted. Est. = assumes revenue follows volume. Sources: ${srcText(P).replace(' Multiples exclude own-token trading.', '')} Market caps: CoinGecko circulating, ${mcapTime}. navi9000x.github.io/launchpad-stats`;
  return `<div style="width:1600px;height:900px;box-sizing:border-box;color:#FFF;font-family:Inter,sans-serif;background:#18181B;display:flex;flex-direction:column;padding:40px 48px 26px">
<div style="font-size:17px;font-weight:700;letter-spacing:.2em;color:#A1A1AA">LAUNCHPAD REVENUE QUALITY · ${range(W.start, W.end).toUpperCase()}</div>
<div style="font-size:46px;font-weight:800;line-height:1.1;margin-top:8px">How much of each launchpad runs on its own token?</div>
<div style="font-size:21px;color:#D4D4D8;margin-top:10px">Share of each launchpad's own fee-paying activity that is its token, and what the pad is valued at once that revenue is taken out.</div>
<div style="background:#232326;border:1px solid #34343A;border-radius:22px;margin:22px 0 14px;padding:10px 22px 12px;flex:1 1 auto;min-height:0;display:flex;flex-direction:column">
<div style="${grid}padding:12px 16px 10px;border-bottom:1px solid #34343A;font-size:15px;font-weight:700;letter-spacing:.12em;color:#A1A1AA"><div>LAUNCHPAD</div>
<div>PLATFORM TOKEN SHARE OF LAUNCHPAD ACTIVITY<div style="font-size:13.5px;font-weight:400;letter-spacing:0;color:#8E8E96;margin-top:3px">Counts only pools that pay the launchpad. Trading on other exchanges is left out</div></div>
<div>MARKET CAP / YEARLY REVENUE, W/O OWN TOKEN<div style="font-size:13.5px;font-weight:400;letter-spacing:0;color:#8E8E96;margin-top:3px">7-day revenue x 52, own-token trading left out. Lower = cheaper</div></div></div>
<div style="flex:1 1 auto;display:flex;flex-direction:column;justify-content:space-evenly">${trs}</div></div>
<div style="display:flex;align-items:flex-end;gap:24px"><div style="font-size:13px;line-height:1.45;color:#8E8E96;flex:1 1 0;min-width:0">${ft}</div><div style="font-size:15px;font-weight:700;color:#D4D4D8;white-space:nowrap;flex:none">@navi9000x</div></div></div>`;
}

// ---------- Market cap vs annualized revenue (scatter) ----------
function gScatter(D, ex = false) {
  const {P, W, e, win, mcapTime} = common(D);
  ex = ex && P.every(p => p.rev7Ex != null && p.multipleEx != null);
  const rv = p => ex ? p.rev7Ex : p.rev7, ml = p => ex ? p.multipleEx : p.multiple;
  const pts = P.filter(p => rv(p) > 0 && p.mcap > 0).map(p => ({p, x: rv(p) * 52, y: p.mcap}));
  const sum14 = p => { const s = new Date(W.end + 'T00:00:00Z'); s.setUTCDate(s.getUTCDate() - 13); const a = s.toISOString().slice(0, 10);
    const all = p.daily || [], r = all.filter(r => r.d >= a && r.d <= W.end); return all.length && all[0].d <= a && r.length >= 12 ? r.reduce((t, r) => t + r.usd, 0) : null; };
  const m14 = p => { const v = sum14(p); return v ? p.mcap / (v * 26) : null; };
  const X = 1000, Y = 640, L = 86, Rm = 24, T = 18, B = 62;
  const lg = Math.log10, pad = 0.28;
  const x0 = lg(Math.min(...pts.map(q => q.x))) - pad, x1 = lg(Math.max(...pts.map(q => q.x))) + pad + 0.1;
  const y0 = lg(Math.min(...pts.map(q => q.y), ...pts.map(q => q.x))) - pad, y1 = lg(Math.max(...pts.map(q => q.y))) + pad;
  const sx = v => L + (lg(v) - x0) / (x1 - x0) * (X - L - Rm), sy = v => Y - B - (lg(v) - y0) / (y1 - y0) * (Y - T - B);
  const lab = v => v >= 1e9 ? `$${+(v / 1e9).toFixed(1)}B` : v >= 1e6 ? `$${+(v / 1e6).toFixed(1)}M` : `$${Math.round(v / 1e3)}K`;
  const ticks = (a, b) => { const o = []; for (let k = Math.floor(a); k <= Math.ceil(b); k++) for (const m of [1, 2, 5]) { const v = m * 10 ** k; if (lg(v) >= a + 0.02 && lg(v) <= b - 0.02) o.push(v); } return o; };
  const svg = [`<svg viewBox="0 0 ${X} ${Y}" style="width:100%;height:100%;display:block" role="img" aria-label="Market cap against annualized revenue">`,
    `<defs><clipPath id="sc${ex ? "x" : ""}-clip"><rect x="${L}" y="${T}" width="${X - L - Rm}" height="${Y - T - B}"/></clipPath></defs>`];
  for (const v of ticks(x0, x1)) svg.push(`<line x1="${sx(v)}" x2="${sx(v)}" y1="${T}" y2="${Y - B}" stroke="#33291F"/><text x="${sx(v)}" y="${Y - B + 24}" text-anchor="middle" font-size="15" fill="#B8ADA3">${lab(v)}</text>`);
  for (const v of ticks(y0, y1)) svg.push(`<line x1="${L}" x2="${X - Rm}" y1="${sy(v)}" y2="${sy(v)}" stroke="#33291F"/><text x="${L - 12}" y="${sy(v) + 5}" text-anchor="end" font-size="15" fill="#B8ADA3">${lab(v)}</text>`);
  const xa = 10 ** x0, xb = 10 ** x1, ang = -Math.atan2((Y - T - B) / (y1 - y0), (X - L - Rm) / (x1 - x0)) * 180 / Math.PI;
  svg.push(`<g clip-path="url(#sc${ex ? "x" : ""}-clip)"><polygon points="${sx(xa)},${sy(xa)} ${sx(xb)},${sy(xb)} ${sx(xb)},${Y - B} ${sx(xa)},${Y - B}" fill="rgba(247,147,26,.10)"/>`);
  const maxM = Math.max(...pts.map(q => q.y / q.x));
  for (const k of [1, 3, 10, 30].filter(k => k === 1 || k < maxM * 1.6)) {
    const one = k === 1;
    svg.push(`<line x1="${sx(xa)}" y1="${sy(xa * k)}" x2="${sx(xb)}" y2="${sy(xb * k)}" stroke="${one ? '#F7931A' : '#6B6058'}" stroke-width="${one ? 2 : 1.4}" stroke-dasharray="8 7"/>`);
    // label sits on the line, as far right as stays inside the plot
    const lx = one ? Math.min(x1 - 0.42, y1 - 0.16) : Math.max(x0 + 0.22, y0 - lg(k) + 0.22), px = sx(10 ** lx), py = sy(10 ** lx * k);
    svg.push(`<text transform="translate(${px},${py - 8}) rotate(${ang})" text-anchor="middle" font-size="${one ? 15 : 14}" font-weight="700" fill="${one ? '#FFB257' : '#8E8178'}">${one ? '1x: market cap = 1 year of revenue' : k + 'x'}</text>`);
  }
  svg.push('</g>');
  if (pts.some(q => q.y < q.x)) svg.push(`<text x="${X - Rm - 14}" y="${Y - B - 16}" text-anchor="end" font-size="15" font-weight="700" letter-spacing="1.5" fill="#F7931A">CHEAPER THAN 1X</text>`);
  // points, with labels kept off each other
  const placed = [];
  const draw = pts.slice().sort((a, b) => (a.p.id === e.id) - (b.p.id === e.id));
  for (const q of draw) {
    const lead = q.p.id === e.id, r = lead ? 34 : 26, cx = sx(q.x), cy = sy(q.y);
    const name = q.p.name, mtxt = (q.y / q.x).toFixed(q.y / q.x >= 10 ? 1 : 2) + 'x', fs = lead ? 26 : 21;
    const wid = (name.length + mtxt.length + 1) * fs * 0.6;
    let right = cx + r + 12 + wid < X - Rm, ly = cy + fs * 0.34;
    const box = () => ({a: right ? cx + r + 8 : cx - r - 8 - wid, b: right ? cx + r + 12 + wid : cx - r - 8, t: ly - fs, u: ly + 6});
    const hit = () => placed.some(o => { const bx = box(); return bx.a < o.b && bx.b > o.a && bx.t < o.u && bx.u > o.t; });
    for (const dy of [0, -r, r, -2 * r, 2 * r]) { ly = cy + fs * 0.34 + dy; if (!hit()) break; right = !right; if (!hit() && box().a > L && box().b < X - Rm) break; right = !right; }
    placed.push(box(), {a: cx - r, b: cx + r, t: cy - r, u: cy + r});
    q.draw = `<circle cx="${cx}" cy="${cy}" r="${r + 4}" fill="#15110E" stroke="${q.p.color}" stroke-width="${lead ? 4 : 3}"/>` +
      `<clipPath id="sc${ex ? "x" : ""}-${q.p.id}"><circle cx="${cx}" cy="${cy}" r="${r}"/></clipPath><image href="${esc(q.p.logo)}" x="${cx - r}" y="${cy - r}" width="${2 * r}" height="${2 * r}" preserveAspectRatio="xMidYMid slice" clip-path="url(#sc${ex ? "x" : ""}-${q.p.id})"/>` +
      `<text x="${right ? cx + r + 12 : cx - r - 12}" y="${ly}" text-anchor="${right ? 'start' : 'end'}" font-size="${fs}" font-weight="700" paint-order="stroke" stroke="#15110E" stroke-width="5"><tspan fill="${q.p.color}">${esc(name)}</tspan><tspan fill="#FFF"> ${mtxt}</tspan></text>`;
  }
  draw.forEach(q => svg.push(q.draw));
  svg.push(`<text x="${(L + X - Rm) / 2}" y="${Y - 8}" text-anchor="middle" font-size="16" font-weight="600" fill="#E8E0D8">Annualized revenue${ex ? ', own-token trading left out' : ''} (last 7 days x 52)</text>`,
    `<text transform="translate(20,${(T + Y - B) / 2}) rotate(-90)" text-anchor="middle" font-size="16" font-weight="600" fill="#E8E0D8">Market cap</text></svg>`);
  // right column
  const rows = P.slice().sort((a, b) => (ml(a) ?? 1e9) - (ml(b) ?? 1e9));
  const f2 = v => v == null ? 'n/a' : v.toFixed(2) + 'x';
  const cols = 'grid-template-columns:minmax(0,1.3fr) repeat(3,minmax(0,1fr))';
  const tight = rows.length > 5;
  const trs = rows.map(p => { const lead = p.id === e.id; return `<div style="display:grid;${cols};align-items:center;padding:${tight ? 5 : 9}px 0;border-top:1px solid #3A2E25;font-size:${tight ? 18 : 20}px;font-weight:${lead ? 700 : 500}">
<div style="color:${p.color};font-weight:700">${esc(p.name)}</div><div style="text-align:right;color:${lead ? '#FFB257' : '#FFF'}">${f2(ex ? p.multipleEx : p.multiple)}</div><div style="text-align:right;color:${lead ? '#FFB257' : '#D6CCC2'}">${f2(ex ? p.multiple : m14(p))}</div><div style="text-align:right;color:${lead ? '#FFB257' : '#D6CCC2'}">${f2(ex ? m14(p) : p.multipleEx)}</div></div>`; }).join('');
  const mRank = rows.findIndex(p => p.id === e.id) + 1;
  const ord = n => n === 1 ? 'Lowest' : n === rows.length ? 'Highest' : `#${n} lowest`;
  const table = `<div style="${CARD}padding:20px 24px 14px"><div style="font-size:13.5px;font-weight:700;letter-spacing:.13em;color:#B8ADA3">MCAP / ANNUAL REVENUE, BY PACE</div>
<div style="display:grid;${cols};padding:8px 0 5px;font-size:12px;font-weight:600;letter-spacing:.1em;color:#9C9188"><div></div>${(ex ? ['W/O TOKEN', 'WITH TOKEN', '14D'] : ['7D', '14D', 'W/O TOKEN']).map(t => `<div style="text-align:right">${t}</div>`).join('')}</div>${trs}
<div style="font-size:14.5px;color:#B8ADA3;padding-top:9px;border-top:1px solid #3A2E25;white-space:nowrap;overflow:hidden">${esc(e.name)}: ${ord(mRank).toLowerCase()} multiple of the ${NUM[rows.length] || rows.length}${ex ? ', own token left out' : ' on the 7-day pace'}.</div></div>`;
  const rRank = P.slice().sort((a, b) => rv(b) - rv(a)).findIndex(p => p.id === e.id) + 1;
  const byCap = P.slice().sort((a, b) => a.mcap - b.mcap), cRank = byCap.findIndex(p => p.id === e.id) + 1;
  const capTxt = cRank === 1 ? 'smallest' : cRank === P.length ? 'largest' : `#${P.length - cRank + 1}`;
  const top = P.slice().sort((a, b) => rv(b) - rv(a)).find(p => p.id !== e.id);
  const hero = `<div style="${CARD}padding:20px 24px;flex:1 1 auto;display:flex;flex-direction:column;justify-content:center;gap:8px">
<div style="font-size:13.5px;font-weight:700;letter-spacing:.13em;color:#B8ADA3">LAST 7 DAYS${ex ? ', W/O OWN TOKEN' : ''}</div>
<div style="font-size:38px;line-height:1.08;font-weight:800"><span style="color:${ACC}">#${rRank}</span> in revenue, <span style="color:${ACC}">${capTxt}</span> mcap</div>
<div style="font-size:16px;line-height:1.4;color:#D6CCC2">${fK(rv(e))} earned${ex ? ` w/o $${esc(e.ticker)} trading` : ''} at a ${fM(e.mcap)} market cap. ${esc(top.name)}: ${fK(rv(top))} at ${fM(top.mcap)}.</div></div>`;
  const tile = (labl, big, sub) => `<div style="flex:1 1 0;min-width:0;padding:0 14px;border-left:1px solid #3A2E25"><div style="font-size:12px;font-weight:700;letter-spacing:.12em;color:#B8ADA3">${labl}</div><div style="font-size:32px;font-weight:800;color:${ACC};margin:4px 0 3px;white-space:nowrap">${big}</div><div style="font-size:13.5px;line-height:1.35;color:#B8ADA3">${sub}</div></div>`;
  const ts = e.tokenShare;
  const tiles = `<div style="${CARD}padding:18px 10px;display:flex"><div style="margin-left:-1px;display:flex;flex:1 1 auto">${[
    e.burn && e.burn.share != null ? tile('BURNED', pct(e.burn.share), `of all $${esc(e.ticker)}, bought back with revenue`) : '',
    e.rev30 != null ? tile('30-DAY REVENUE', e.rev30 >= 1e6 ? '$' + (e.rev30 / 1e6).toFixed(2) + 'M' : '$' + Math.round(e.rev30 / 1e3) + 'K', `${(e.rev30 / e.mcap * 100).toFixed(1)}% of today's market cap`) : '',
    ts && ts.pct != null ? tile('OWN TOKEN', pct(ts.pct, 0), `of 7-day revenue came from $${esc(e.ticker)} trading${ts.exact ? '' : ' (est.)'}`) : ''].join('')}</div></div>`;
  const ft = `Revenue = each platform's own share of fees, before buybacks and burns. Window ${win} (UTC); 14D = last 14 days x 26; W/O TOKEN = 7-day pace without ${ex ? "each platform's own token trading on its own pad (est. where a pad publishes volume only); WITH TOKEN counts it" : 'own-token trading'}. Both axes are log scale. Sources: ${srcText(P).replace(' Multiples exclude own-token trading.', '')} Market caps: CoinGecko circulating, ${mcapTime}. Live data: navi9000x.github.io/launchpad-stats`;
  return `<div style="${bg(1600, 900)}padding:30px 46px 20px;gap:16px">
<div><div style="font-size:15px;font-weight:700;letter-spacing:.2em;color:${ACC}">7-DAY REVENUE PACE${ex ? ' W/O OWN TOKEN' : ''}, ${win.replace(/, \d{4}$/, '').toUpperCase()}</div>
<div style="display:flex;align-items:center;gap:16px;margin-top:6px">${img(e, 50, 12)}<div style="font-size:44px;font-weight:800;letter-spacing:-.01em">Annualized revenue launchpad valuations</div></div>
<div style="font-size:17px;color:#B8ADA3;margin-top:6px">Every launchpad plotted by market cap against annualized revenue${ex ? ', not counting trading of its own token' : ''}. Below the 1x line = market cap smaller than a year of revenue.</div></div>
<div style="display:grid;grid-template-columns:minmax(0,1fr) 500px;gap:20px;flex:1 1 auto;min-height:0">
<div style="${CARD}padding:14px 14px 8px;min-height:0">${svg.join('')}</div>
<div style="display:flex;flex-direction:column;gap:14px;min-height:0">${table}${hero}${tiles}</div></div>
${foot(ft)}</div>`;
}

const GRAPHICS = [
  {id: 'valuation', title: 'Revenue vs valuation', file: () => `${focusName()} revenue vs valuation`, w: 1600, h: 900, fn: gValuation},
  {id: 'scatterex', title: 'Market cap vs annualized revenue, without own token', file: () => 'Launchpad valuations without own token', w: 1600, h: 900, fn: D => gScatter(D, true)},
  {id: 'scatter', title: 'Market cap vs annualized revenue, with own token', file: () => 'Launchpad valuations vs annualized revenue', w: 1600, h: 900, fn: D => gScatter(D, false)},
  {id: 'daily', title: 'Daily fee revenue, all pads', file: () => 'Launchpad fee revenue', w: 1672, h: 941, fn: gDaily},
  {id: 'per1m', title: 'Revenue per $1M of market cap', file: () => 'Revenue per 1M market cap', w: 1600, h: 900, fn: gPer1m},
  {id: 'owntoken', title: 'Own-token share and multiples', file: () => 'Launchpad own-token share and multiples', w: 1600, h: 900, fn: gOwnToken},
  {id: 'focus', title: 'Daily revenue, highlighted pad', file: () => `${focusName()} daily revenue`, w: 1600, h: 900, fn: gEtchy},
];
window.GRAPHICS = GRAPHICS;
const focusName = () => (DATA && DATA.platforms.find(p => p.id === FOCUS) || {name: 'Launchpad'}).name;

// ---------- recolor for a highlighted pad other than Etchy ----------
// Etchy's graphics keep their original amber rune style; any other pad gets
// a neutral dark background with its own color as the accent.
function hexRgb(h) { const n = parseInt(h.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; }
function theme(html, p) {
  if (p.id === 'etchy') return html;
  const [r, g, b] = hexRgb(p.color);
  const lt = '#' + [r, g, b].map(v => Math.round(v + (255 - v) * 0.35).toString(16).padStart(2, '0')).join('');
  const swaps = [[`,url('${RUNES}')`, ''], ['rgba(247,147,26,', `rgba(${r},${g},${b},`], ['#FFB257', lt], ['#F7931A', p.color],
    ['rgba(21,17,14,', 'rgba(20,20,24,'], ['rgba(20,14,8,', 'rgba(15,15,19,'], ['#0E0B09', '#0C0C0F'], ['#3A2E25', '#33333B'],
    ['#B8ADA3', '#A1A1AA'], ['#D6CCC2', '#D4D4D8'], ['#9C9188', '#8E8E96'], ['#E8E0D8', '#E4E4E7'], ['#33291F', '#2A2A31'], ['#15110E', '#131317']];
  for (const [a, z] of swaps) html = html.split(a).join(z);
  return html;
}
const renderG = (g, D) => theme(g.fn(D), common(D).e);

// ---------- key figures text ----------
function keyText(D) {
  const {P, e, vs, R, M, win} = common(D);
  return [`Launchpad fee revenue, ${win} (UTC)`, `Combined: ${money(R)}`, '',
    ...P.map(p => `${p.name}: ${money(p.rev7)} revenue, ${fM(p.mcap)} mcap, ${mult2(p)} mcap/annualized rev${EXM ? ' without own-token trading (' + p.multiple.toFixed(2) + 'x with it)' : ''}, ${pct(p.revShare)} of revenue, ${pct(p.mcapShare)} of mcap${p.wow == null ? '' : ', ' + signPct(p.wow) + ' WoW'}`),
    '', `${e.name} vs ${vs.name}: ${(e.rev7 / vs.rev7).toFixed(2)}x the revenue at ${vs.mcap >= e.mcap ? '1/' + (vs.mcap / e.mcap).toFixed(1) : (e.mcap / vs.mcap).toFixed(1) + 'x'} the market cap`,
    `${e.name} ${dShort(D.window.end)}: ${money(e.latest)}${e.latestIsRecord ? ' (highest day on record)' : ` (record: ${money(e.best.usd)} on ${dShort(e.best.d)})`}`,
    ...(() => { const PT = partial(D); return PT ? ['', `${dShort(PT.date)} so far (${PT.hours} of 24h UTC):`, ...P.map(p => `${p.name}: ${PT.val(p) == null ? 'not reported intraday' : money(PT.val(p)) + (PT.est(p) ? ' (estimate)' : '')}`)] : []; })()].join('\n');
}

// ---------- page ----------
let DATA = null;
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ${m % 60} min ago`;
}
function fit() {
  document.querySelectorAll('.frame').forEach(fr => {
    const st = fr.querySelector('.stage');
    const s = fr.clientWidth / +st.dataset.w;
    st.style.transform = `scale(${s})`;
    fr.style.height = (+st.dataset.h * s) + 'px';
  });
}
function picker(D) {
  const el = document.getElementById('picker');
  const f = D.platforms.find(p => p.id === FOCUS);
  const b = document.getElementById('buy');
  if (b) {
    const ok = f && f.buy && /^https:\/\//.test(f.buy.url);
    b.hidden = !ok;
    if (ok) { b.href = f.buy.url; b.rel = 'noopener' + (f.buy.referral ? ' sponsored' : ''); b.textContent = `Buy $${f.ticker} on ${f.buy.label || 'pump.fun'} ↗` + (f.buy.referral ? ' (referral link)' : ''); }
  }
  el.innerHTML = D.platforms.map(p => `<button type="button" class="pk" data-pad="${esc(p.id)}" aria-pressed="${p.id === FOCUS}" style="--c:${p.color}"><img src="${esc(p.logo)}" alt="" width="22" height="22">${esc(p.name)}</button>`).join('');
  const inc = document.getElementById('include');
  const shown = D.platforms.filter(p => p.id === FOCUS || !HIDE.has(p.id)).length;
  inc.innerHTML = D.platforms.map(p => {
    const on = p.id === FOCUS || !HIDE.has(p.id), lock = p.id === FOCUS || (on && shown <= 2);
    return `<button type="button" class="inc" data-inc="${esc(p.id)}" aria-pressed="${on}" ${lock ? 'disabled' : ''} title="${p.id === FOCUS ? 'The highlighted pad is always shown' : lock ? 'At least two pads are shown' : on ? 'Remove from the graphics' : 'Add to the graphics'}" style="--c:${p.color}"><span class="box">${on ? '✓' : ''}</span>${esc(p.name)}</button>`;
  }).join('');
}
function syncUrl() {
  try {
    const u = new URL(location.href); u.searchParams.set('pad', FOCUS);
    const h = [...HIDE].filter(id => id !== FOCUS);
    h.length ? u.searchParams.set('hide', h.join(',')) : u.searchParams.delete('hide');
    history.replaceState(null, '', u);
  } catch (e) {}
}
function render() {
  const D = DATA;
  if (!D.platforms.some(p => p.id === FOCUS)) FOCUS = D.platforms[0].id;
  picker(D);
  const st = document.getElementById('status');
  st.querySelector('#s-win').textContent = range(D.window.start, D.window.end) + ' (UTC)';
  st.querySelector('#s-upd').textContent = ago(D.generatedAt);
  st.querySelector('#s-upd').title = new Date(D.generatedAt).toString();
  st.querySelector('#s-mc').textContent = ctTime(D.mcapAt);
  const stale = D.platforms.filter(p => p.stale).map(p => p.name);
  if (D.mcapStale) stale.push('market caps');
  const warn = document.getElementById('warn');
  warn.hidden = !stale.length;
  warn.textContent = stale.length ? `Last update could not reach: ${stale.join(', ')}. Those figures are from the previous successful fetch, so check them before posting.` : '';
  const host = document.getElementById('graphics');
  host.innerHTML = GRAPHICS.map(g => `<section class="g" id="${g.id}"><div class="ghead"><h2>${esc(g.title)}</h2><button type="button" class="dl" data-g="${g.id}">Download PNG</button></div><div class="frame"><div class="stage" data-w="${g.w}" data-h="${g.h}" style="width:${g.w}px;height:${g.h}px">${renderG(g, D)}</div></div></section>`).join('');
  document.getElementById('key').textContent = keyText(D);
  fit();
}
async function download(btn) {
  const g = GRAPHICS.find(x => x.id === btn.dataset.g);
  const st = document.querySelector(`#${g.id} .stage`);
  const old = btn.textContent; btn.textContent = 'Rendering…'; btn.disabled = true;
  try {
    await document.fonts.ready;
    const blob = await htmlToImage.toBlob(st, {pixelRatio: 2, width: g.w, height: g.h, style: {transform: 'none'}, cacheBust: true});
    btn.textContent = old; btn.disabled = false;
    await savePng(blob, `${g.file()} ${DATA.window.start} to ${DATA.window.end}`, btn);
  } catch (err) {
    console.error(err); alert('Could not render the image: ' + err.message);
  } finally { btn.disabled = false; if (btn.textContent === 'Rendering…') btn.textContent = old; }
}
async function load() {
  try {
    const r = await fetch((window.DATA_URL || 'data/latest.json') + '?t=' + Date.now(), {cache: 'no-store'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    DATA = await r.json();
    window.DATA = DATA;
    await document.fonts.ready;
    render();
    document.body.dataset.ready = '1';
  } catch (err) {
    document.getElementById('warn').hidden = false;
    document.getElementById('warn').textContent = 'Could not load data: ' + err.message;
  }
}
document.addEventListener('click', ev => {
  const pk = ev.target.closest('.pk');
  if (pk && DATA) {
    FOCUS = pk.dataset.pad; HIDE.delete(FOCUS);
    syncUrl(); render();
    return;
  }
  const ic = ev.target.closest('.inc');
  if (ic && DATA && !ic.disabled) {
    const id = ic.dataset.inc;
    HIDE.has(id) ? HIDE.delete(id) : HIDE.add(id);
    syncUrl(); render();
    return;
  }
  const b = ev.target.closest('.dl'); if (b) { if (!sharePending(b)) download(b); }
  if (ev.target.id === 'copy') navigator.clipboard.writeText(document.getElementById('key').textContent).then(() => { ev.target.textContent = 'Copied'; setTimeout(() => ev.target.textContent = 'Copy', 1500); });
});
new ResizeObserver(fit).observe(document.documentElement);
try { const q = new URL(location.href).searchParams; FOCUS = q.get('pad') || FOCUS; HIDE = new Set((q.get('hide') || '').split(',').filter(Boolean)); HIDE.delete(FOCUS); } catch (e) {}
load();
setInterval(load, 10 * 60 * 1000);
}
