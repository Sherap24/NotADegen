// Reads the public files on the `ledger` branch, so the page updates without being republished.
const $ = id => document.getElementById(id), SRC = document.body.dataset.source;
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const SHORT = { 'Brighton & Hove Albion': 'Brighton', 'Tottenham Hotspur': 'Tottenham', 'Wolverhampton Wanderers': 'Wolves', 'Manchester United': 'Man United', 'Manchester City': 'Man City', 'Nottingham Forest': 'Nott’m Forest', 'Newcastle United': 'Newcastle', 'West Ham United': 'West Ham', 'Leeds United': 'Leeds', 'Hull City': 'Hull', 'Ipswich Town': 'Ipswich', 'Coventry City': 'Coventry' };
const club = n => { const s = n.replace(/^AFC | A?FC$/g, ''); return SHORT[s] || s; };
const pct = v => v === 0 ? '0%' : v < .01 ? '<1%' : v > .99 && v < 1 ? '>99%' : `${Math.round(v * 100)}%`;
const day = (d, o = { day: 'numeric', month: 'long' }) => new Date(d).toLocaleDateString('en-GB', { timeZone: 'UTC', ...o });
const get = async n => { const r = await fetch(SRC + n, { cache: 'no-cache' }); if (!r.ok) throw Error(`${n}: ${r.status}`); return r.text(); };
const COLS = [['title', 'Champions', 'to win the title'], ['top_four', 'Top four', 'to finish in the top four'], ['relegated', 'Relegated', 'to go down']];
let days = [], by = 'title';

function spark(name) {
  const pts = days.map(d => [Date.parse(d.day), d.clubs.find(c => c.club === name)?.[by]]).filter(p => p[1] !== undefined);
  if (pts.length < 2) return '';
  const a = pts[0][0], b = pts.at(-1)[0], xy = pts.map(([t, v]) => [3 + (t - a) / (b - a) * 114, 27 - v * 24]);
  const say = `${pct(pts[0][1])} on ${day(a)}, ${pct(pts.at(-1)[1])} on ${day(b)}`;
  return `<svg viewBox="0 0 120 30" role="img" aria-label="${say}"><title>${say}</title><path d="M3 27H117" class="base"/><path d="M${xy.map(p => p.map(n => n.toFixed(1)).join(' ')).join('L')}"/><circle cx="${xy.at(-1)[0]}" cy="${xy.at(-1)[1]}" r="3"/></svg>`;
}
function season() {
  const now = days.at(-1), hist = days.length > 1, rows = [...now.clubs].sort((a, b) => b[by] - a[by] || (by === 'relegated' ? a.points[1] - b.points[1] : b.points[1] - a.points[1]));
  $('sorts').hidden = $('clubs').hidden = false;
  $('sorts').innerHTML = COLS.map(([k, t]) => `<button aria-pressed="${k === by}" data-k="${k}">${t}</button>`).join('');
  $('clubs').innerHTML = `<caption class="sr">Chance of each finish</caption><thead><tr><th scope="col">Club</th>${COLS.map(([k, t]) => `<th scope="col" class="${k === by ? 'on' : 'off'}" ${k === by ? 'aria-sort="descending"' : ''}>${t}</th>`).join('')}<th scope="col">Points range</th>${hist ? `<th scope="col" class="sp">Trend</th>` : ''}</tr></thead><tbody>${rows.map(c => `<tr><th scope="row">${esc(club(c.club))}</th>${COLS.map(([k]) => `<td class="${k === by ? 'on' : 'off'}" style="--v:${(c[k] * 100).toFixed(1)}%">${pct(c[k])}</td>`).join('')}<td>${c.points[0]} to ${c.points[2]}</td>${hist ? `<td class="sp">${spark(c.club)}</td>` : ''}</tr>`).join('')}</tbody>`;
  const top = rows[0], what = COLS.find(c => c[0] === by)[2];
  $('lead').textContent = `${club(top.club)} ${top[by] > .5 ? 'are likely' : 'have the best chance'} ${what}, at ${pct(top[by])}.`;
  if (by === 'relegated') $('lead').textContent = `${club(top.club)} are most at risk of going down, at ${pct(top[by])}.`;
  const cut = Object.entries(now.points_changes).map(([n, v]) => `${club(n)} ${v}`).join(', ');
  $('seasonNote').textContent = `Worked out on ${day(now.made_at_utc, { day: 'numeric', month: 'long', year: 'numeric' })} with ${now.matches_left} matches left, and again each day. The points range covers the middle 80% of simulated seasons.${hist ? ` The trend starts on ${day(days[0].day)}.` : ''} ${cut ? `Points deductions included: ${cut}.` : 'No points deductions are included. If the league takes points off a club, the next update counts it.'}`;
  $('sorts').querySelectorAll('button').forEach(b => b.onclick = () => { by = b.dataset.k; season(); $('sorts').querySelector(`[data-k=${by}]`).focus(); });
}
function matches(up) {
  const next = up.matches.filter(m => Date.parse(m.kickoff_utc) > Date.now());
  $('matches').innerHTML = next.length ? next.map(m => {
    const [h, a] = [club(m.home), club(m.away)].map(esc), when = new Date(m.kickoff_utc).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    return `<li><p class="t">${h} v ${a}</p><time datetime="${esc(m.kickoff_utc)}">${esc(when)}</time><div class="view" role="img" aria-label="${h} ${pct(m.p[0])}, draw ${pct(m.p[1])}, ${a} ${pct(m.p[2])}"><div class="mix">${m.p.map((v, i) => `<i style="flex:${v * 100};background:var(--${['home', 'draw', 'away'][i]})"></i>`).join('')}</div><div class="nums">${m.p.map(v => `<span style="flex:${v * 100}">${pct(v)}</span>`).join('')}</div></div></li>`;
  }).join('') : '<li><p>No match is within three days. Forecasts appear here once one is.</p></li>';
}
const WHEN = { 'T-72h': '1 to 3 days before', 'T-24h': '3 to 24 hours before', 'T-3h': 'Last 3 hours' };
function record(board, cover) {
  const rows = board.cohorts.filter(c => c.models['dixon_coles@baseline_v1']);
  const most = Math.max(0, ...rows.map(c => c.matches));
  $('recordNote').textContent = !rows.length ? 'No recorded match has finished yet. Scores appear here after the first results.' : `Lower is better. “The average” says the same thing about every match, so a useful model has to beat it.${most < 100 ? ' With so few matches, this mostly shows luck.' : ''}`;
  $('scores').hidden = !rows.length;
  $('scores').innerHTML = `<caption class="sr">Average log loss</caption><thead><tr><th scope="col">Forecast made</th><th scope="col">Matches</th><th scope="col">Model</th><th scope="col">Average</th></tr></thead><tbody>${rows.map(c => { const s = c.models['dixon_coles@baseline_v1'].logloss_1x2; return `<tr><th scope="row">${esc(WHEN[c.horizon] || c.horizon)}</th><td>${c.matches}</td><td>${s.mean.toFixed(3)}</td><td>${(s.mean - s.minus_baseline).toFixed(3)}</td></tr>`; }).join('')}</tbody>`;
  const t = cover.totals, all = Object.values(t).reduce((a, b) => a + b, 0);
  $('coverage').textContent = all ? `Each match should get a forecast in each of the three periods. So far ${t.forecast} of ${all} are complete and ${t.missed} were missed. Missed ones are never filled in later.` : '';
}
const part = (names, show, fail) => Promise.all(names.map(get)).then(show).catch(e => { console.error(e); fail(); });
part(['season.jsonl'], ([t]) => { days = t.trim().split('\n').map(l => JSON.parse(l)); days = days.filter(d => d.season === days.at(-1).season); season(); }, () => { $('lead').textContent = 'The season chances can’t be loaded right now. Try again later.'; });
part(['upcoming.json'], ([t]) => matches(JSON.parse(t)), () => { $('matches').innerHTML = '<li><p>The forecasts can’t be loaded right now. Try again later.</p></li>'; });
part(['scoreboard.json', 'coverage.json'], ([a, b]) => record(JSON.parse(a), JSON.parse(b)), () => { $('recordNote').textContent = 'The scores can’t be loaded right now. Try again later.'; });
