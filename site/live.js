// Reads the public files on the `ledger` branch, so the page updates without being republished.
const COLS = [['title', 'Champions', 'to win the title'], ['top_four', 'Top four', 'to finish in the top four'], ['relegated', 'Relegated', 'to go down']];
const PAST_SHOWN = 10;
let days = [], by = 'title', next = null, past = null, all = false, mine = '';
try { mine = localStorage.getItem('club') || ''; } catch { /* storage can be blocked: the choice then lasts until the page closes */ }
const involves = m => !mine || m.home === mine || m.away === mine;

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
  $('clubs').innerHTML = `<caption class="sr">Chance of each finish</caption><thead><tr><th scope="col">Club</th>${COLS.map(([k, t]) => `<th scope="col" class="${k === by ? 'on' : 'off'}" ${k === by ? 'aria-sort="descending"' : ''}>${t}</th>`).join('')}<th scope="col">Points range</th>${hist ? `<th scope="col" class="sp">Trend</th>` : ''}</tr></thead><tbody>${rows.map(c => `<tr${c.club === mine ? ' class="mine"' : ''}><th scope="row">${esc(club(c.club))}</th>${COLS.map(([k]) => `<td class="${k === by ? 'on' : 'off'}" style="--v:${(c[k] * 100).toFixed(1)}%">${pct(c[k])}</td>`).join('')}<td>${c.points[0]} to ${c.points[2]}</td>${hist ? `<td class="sp">${spark(c.club)}</td>` : ''}</tr>`).join('')}</tbody>`;
  const top = rows[0], what = COLS.find(c => c[0] === by)[2];
  $('lead').textContent = `${club(top.club)} ${top[by] > .5 ? 'are likely' : 'have the best chance'} ${what}, at ${pct(top[by])}.`;
  if (by === 'relegated') $('lead').textContent = `${club(top.club)} are most at risk of going down, at ${pct(top[by])}.`;
  const cut = Object.entries(now.points_changes).map(([n, v]) => `${club(n)} ${v}`).join(', ');
  $('seasonNote').textContent = `Worked out on ${day(now.made_at_utc, { day: 'numeric', month: 'long', year: 'numeric' })} with ${now.matches_left} matches left, and again each day. The points range covers the middle 80% of simulated seasons.${hist ? ` The trend starts on ${day(days[0].day)}.` : ''} ${cut ? `Points deductions included: ${cut}.` : 'No points deductions are included. If the league takes points off a club, the next update counts it.'}`;
  $('late').hidden = !RECORD.late(now.made_at_utc, Date.now());
  $('late').textContent = `These numbers are old. They should update every day, but the last update was on ${day(now.made_at_utc)}.`;
  $('sorts').querySelectorAll('button').forEach(b => b.onclick = () => { by = b.dataset.k; season(); $('sorts').querySelector(`[data-k=${by}]`).focus(); });
}
const when = t => new Date(t).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
// One forecast: teams, time, the three chances, how it ended if known, and the reasons.
function game(m) {
  const [h, a] = [club(m.home), club(m.away)].map(esc), end = RECORD.ending(m, pct), why = RECORD.why(m, club, pct);
  return `<li><p class="t">${h} v ${a}</p><time datetime="${esc(m.kickoff_utc)}">${esc(when(m.kickoff_utc))}</time><div class="view" role="img" aria-label="${h} ${pct(m.p[0])}, draw ${pct(m.p[1])}, ${a} ${pct(m.p[2])}"><div class="mix">${m.p.map((v, i) => `<i style="flex:${v * 100};background:var(--${['home', 'draw', 'away'][i]})"></i>`).join('')}</div><div class="nums">${m.p.map(v => `<span style="flex:${v * 100}">${pct(v)}</span>`).join('')}</div></div>${end.text ? `<p class="end">${end.score ? `<b>Finished ${esc(end.score)}.</b> ` : ''}${esc(end.text)}</p>` : ''}${why.length ? `<details><summary>Why these numbers?</summary>${why.map(t => `<p>${esc(t).replace(/(\d)–(\d)/g, '$1\u2060–\u2060$2')}</p>`).join('')}<p>Saved on ${esc(when(m.recorded_at_utc))}, before kickoff.</p></details>` : ''}</li>`;
}
function matches() {
  if (!next) return;
  const due = next.filter(m => Date.parse(m.kickoff_utc) > Date.now()), list = due.filter(involves);
  $('matches').innerHTML = list.length ? list.map(game).join('') : `<li><p>${due.length ? `${esc(club(mine))} have no match with a forecast yet.` : 'No match is within three days.'} Forecasts appear here up to three days before kickoff.</p></li>`;
}
function played() {
  if (!past) return;
  const list = past.filter(involves), { known, right } = RECORD.tally(list);
  $('past').hidden = !past.length;
  $('pastNote').textContent = !list.length ? `No forecast for ${club(mine)} has been played yet.` : known ? `The likeliest result came up in ${right} of ${known} ${known === 1 ? 'match' : 'matches'}.${known < 100 ? ' That’s too few to judge the model.' : ''}` : 'The last forecast before each kickoff. Final scores aren’t shown here.';
  $('played').innerHTML = (all ? list : list.slice(0, PAST_SHOWN)).map(game).join('');
  $('more').hidden = all || list.length <= PAST_SHOWN;
  $('more').textContent = `Show all ${list.length}`;
}
$('more').onclick = () => { all = true; played(); $('played').children[PAST_SHOWN]?.querySelector('summary')?.focus(); };
$('table').href = SRC + 'forecasts.csv';
// Following a club moves nothing off the page for good: "All clubs" brings everything back.
function follow() {
  const names = days.at(-1).clubs.map(c => c.club).sort((a, b) => club(a).localeCompare(club(b)));
  if (!names.includes(mine)) mine = '';
  $('mine').innerHTML = `<option value="">All clubs</option>${names.map(n => `<option value="${esc(n)}"${n === mine ? ' selected' : ''}>${esc(club(n))}</option>`).join('')}`;
  $('follow').hidden = false;
  $('mine').onchange = e => {
    mine = e.target.value; all = false;
    try { localStorage.setItem('club', mine); } catch { /* see above */ }
    season(); matches(); played();
  };
}
// The matches whose result alone changes the final table most often (docs/match_importance.md)
function decides(f) {
  const next = f.matches.filter(m => m.rank && Date.parse(m.kickoff_utc) > Date.now()).slice(0, 5), box = $('decides');
  const what = { title: 'chance of the title', top_four: 'chance of the top four', relegated: 'chance of going down' };
  box.hidden = !next.length;
  box.querySelector('ul').innerHTML = next.map(m => {
    // The club and prize with the most riding on this match
    const [c, k] = [m.home, m.away].flatMap(c => COLS.map(([k]) => [c, k])).reduce((a, b) => Math.abs(b[0][b[1]].win - b[0][b[1]].loss) > Math.abs(a[0][a[1]].win - a[0][a[1]].loss) ? b : a);
    return `<li><div><p class="t">${esc(club(m.home.club))} v ${esc(club(m.away.club))}</p><p class="who">${esc(new Date(m.kickoff_utc).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }))}</p></div><div><p><b>${pct(m.decides)}</b> of simulated seasons end differently.</p><p class="risk">Most at stake: ${esc(club(c.club))}’s ${what[k]} is ${pct(c[k].win)} with a win and ${pct(c[k].loss)} with a defeat.</p></div></li>`;
  }).join('');
  box.querySelector('.fine').textContent = `Worked out on ${day(f.made_at_utc)}. Until the last weeks of the season most matches come out close together, so the order says little. On past seasons these percentages ran slightly high.`;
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
part(['season.jsonl'], ([t]) => { days = t.trim().split('\n').map(l => JSON.parse(l)); days = days.filter(d => d.season === days.at(-1).season); follow(); season(); matches(); played(); }, () => { $('lead').textContent = 'The season chances can’t be loaded right now. Try again later.'; });
part(['upcoming.json'], ([t]) => { next = JSON.parse(t).matches; matches(); }, () => { $('matches').innerHTML = '<li><p>The forecasts can’t be loaded right now. Try again later.</p></li>'; });
part(['past.json'], ([t]) => { past = JSON.parse(t).matches; played(); }, () => {}); // hidden until the first forecast match is played
part(['importance.json'], ([t]) => decides(JSON.parse(t)), () => {}); // an extra: the section stays hidden without it
part(['scoreboard.json', 'coverage.json'], ([a, b]) => record(JSON.parse(a), JSON.parse(b)), () => { $('recordNote').textContent = 'The scores can’t be loaded right now. Try again later.'; });
