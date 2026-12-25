// Picks come from the `fpl-picks` branch and fixture ratings from the `ledger` branch. Both update daily.
const RUN = 5, HOUR = 36e5;
const clock = (d, o = { weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) => new Date(d).toLocaleString(undefined, o);
let picks, ahead = {}, by = 'goals';

// Every club's coming matches, seen from that club's side.
function sides(matches) {
  const out = {};
  for (const m of matches) {
    if (Date.parse(m.kickoff_utc) <= Date.now()) continue;
    [[m.home, m.away, 'H', 0], [m.away, m.home, 'A', 1]].forEach(([us, them, at, i]) => (out[us] ||= []).push({ them, at, goals: m.goals[i], clean: m.clean_sheet[i] }));
  }
  return out;
}
const show = (g, k) => k === 'goals' ? g.goals.toFixed(1) : pct(g.clean);
const run = (name, k) => { const next = (ahead[name] || []).slice(0, RUN); return next.length ? `<ol class="run" aria-label="Next matches">${next.map(g => `<li><span>${esc(club(g.them))} (${g.at})</span><b>${show(g, k)}</b></li>`).join('')}</ol>` : ''; };
const refs = r => r.sources.map(i => `<a href="#s${i + 1}" aria-label="Source ${i + 1}">${i + 1}</a>`).join(' ');
const back = p => p.position === 'GK' || p.position === 'DEF';
const row = (r, extra = '') => `<li><div><p class="t">${esc(r.name)}</p><p class="who">${[club(r.club), r.position, r.price ? `£${r.price.toFixed(1)}m` : r.position && 'price not found'].filter(Boolean).map(esc).join(' · ')}</p></div><div><p>${esc(r.why)} <span class="refs">${refs(r)}</span></p>${r.risk ? `<p class="risk"><b>Risk:</b> ${esc(r.risk)}</p>` : ''}${extra}</div></li>`;

function drawPicks() {
  const late = Date.now() > Date.parse(picks.deadline_utc), age = (Date.now() - Date.parse(picks.checked_at_utc)) / HOUR;
  $('lead').textContent = late ? `The gameweek ${picks.gameweek} deadline has passed. New picks come with the next daily update.` : `Gameweek ${picks.gameweek} deadline: ${clock(picks.deadline_utc)}, your time.`;
  $('when').textContent = `Last checked ${clock(picks.checked_at_utc)}.${age > 36 ? ` That is ${Math.floor(age / 24) || 1} day${age >= 48 ? 's' : ''} ago, so injuries and prices may have changed.` : ''}`;
  $('buys').innerHTML = picks.buy.map(p => row(p, run(p.club, back(p) ? 'clean' : 'goals'))).join('');
  [['captains', 'captain'], ['sells', 'sell'], ['waits', 'wait'], ['news', 'news']].forEach(([id, k]) => { $(id).hidden = !picks[k].length; $(id).querySelector('ul').innerHTML = picks[k].map(p => row(p)).join(''); });
  $('sources').innerHTML = picks.sources.map((s, i) => `<li id="s${i + 1}"><a href="${esc(s.url)}">${esc(s.title)}</a>, ${day(s.date)}</li>`).join('');
}
function drawFixtures(made) {
  const add = (l, k) => l.reduce((s, g) => s + g[k], 0), rows = Object.entries(ahead).map(([name, l]) => ({ name, next: l.slice(0, RUN) })).map(c => ({ ...c, goals: add(c.next, 'goals'), clean: add(c.next, 'clean') })).sort((a, b) => b[by] - a[by]);
  const cols = [['goals', 'Goals'], ['clean', 'Clean sheets']], top = rows[0]?.[by] || 1;
  $('fixNote').textContent = `What our model expects from each club’s next ${RUN} matches, added up. Worked out on ${day(made)}.`;
  $('runNote').textContent = 'Beside each fixture: the goals our model expects for forwards and midfielders, and the chance of a clean sheet for defenders and goalkeepers.';
  $('sorts').hidden = $('clubs').hidden = false;
  $('sorts').innerHTML = cols.map(([k, t]) => `<button aria-pressed="${k === by}" data-k="${k}">${t}</button>`).join('');
  $('clubs').innerHTML = `<caption class="sr">Expected goals and clean sheets</caption><thead><tr><th scope="col">Club</th>${cols.map(([k, t]) => `<th scope="col" class="${k === by ? 'on' : 'off'}"${k === by ? ' aria-sort="descending"' : ''}>${t}</th>`).join('')}<th scope="col" class="list">Next matches</th></tr></thead><tbody>${rows.map(c => `<tr><th scope="row">${esc(club(c.name))}</th>${cols.map(([k]) => `<td class="${k === by ? 'on' : 'off'}" style="--v:${(c[k] / top * 100).toFixed(1)}%">${c[k].toFixed(1)}</td>`).join('')}<td class="list">${c.next.map(g => `${esc(club(g.them))} (${g.at})`).join(', ')}</td></tr>`).join('')}</tbody>`;
  $('sorts').querySelectorAll('button').forEach(b => b.onclick = () => { by = b.dataset.k; drawFixtures(made); $('sorts').querySelector(`[data-k=${by}]`).focus(); });
}
part(['fpl-picks/picks.json'], ([t]) => { picks = JSON.parse(t); drawPicks(); }, () => { $('lead').textContent = 'The picks can’t be loaded right now. Try again later.'; });
part(['ledger/fixtures.json'], ([t]) => { const f = JSON.parse(t); ahead = sides(f.matches); drawFixtures(f.made_at_utc); if (picks) drawPicks(); }, () => { $('fixNote').textContent = 'The fixture ratings can’t be loaded right now. Try again later.'; });
