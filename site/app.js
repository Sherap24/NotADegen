{
const $ = id => document.getElementById(id), still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const SIDE = ['home', 'draw', 'away'];
const res = m => m.s[0] > m.s[1] ? 0 : m.s[0] < m.s[1] ? 2 : 1;
const best = p => p.indexOf(Math.max(...p));
const side = (m, i) => i === 1 ? 'Draw' : m[i ? 'a' : 'h'];
const loss = (p, r) => -Math.log(p[r] / 100);
const when = m => m.d[4] === '-' ? new Date(m.d + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : m.d;
let calls = {}; try { calls = JSON.parse(localStorage.getItem('nad-calls')) || {}; } catch {}
const save = () => { try { localStorage.setItem('nad-calls', JSON.stringify(calls)); } catch {} };
let S = 0, M = 0, busy = false;
const key = (i = M) => `${SHEETS[S].id}-${i}`;
const share = ([pick, conf]) => SIDE.map((_, i) => i === pick ? conf : (100 - conf) / 2);

// opening scene
const seats = []; const hue = ['#fff', '#d8232a', '#ffc629', '#17171a', '#f2b98f', '#8a5636', '#1746c9'];
for (let r = 0; r < 5; r++) { let row = ''; for (let i = 0; i < 74; i++) { const n = (i * 7 + r * 13 + (i * i) % 11) % 7; row += `<circle cx="${i * 20 + (r % 2) * 10}" cy="${92 + r * 25 + (i * 5 % 7)}" r="10" fill="${hue[(n + 3) % 6 + (n > 5 ? 1 : 0)]}"/><path d="M${i * 20 + (r % 2) * 10 - 11} ${118 + r * 25}c0-20 22-20 22 0z" fill="${hue[n]}"/>`; } seats.push(`<g class="crowd">${row}</g>`); }
const lamp = x => `<path d="M${x} 60v170" stroke="${K}" stroke-width="9"/><path d="M${x - 44} 14h88v50h-88z" fill="${K}"/>${[0, 1, 2, 3, 4, 5].map(i => `<circle cx="${x - 28 + (i % 3) * 28}" cy="${28 + (i > 2) * 23}" r="9" fill="#fff6c9"/>`).join('')}`;
const put = (a, x, y, s) => `<ellipse cx="${x + 100 * s}" cy="${y + 238 * s}" rx="${100 * s}" ry="${10 * s}" fill="${K}" opacity=".25"/><g transform="translate(${x} ${y}) scale(${s})">${a}</g>`;
$('scene').innerHTML = `${lamp(40)}${lamp(1400)}<path d="M0 84h1440v180H0z" fill="var(--far)"/>${seats.join('')}<path d="M0 226h1440v34H0z" fill="#fff" ${O}/><path d="M0 258h1440v120H0z" fill="var(--grass)"/><path d="M0 300h1440" stroke="#fff" stroke-width="5"/><path d="M560 372a190 70 0 0 1 380 0" fill="none" stroke="#fff" stroke-width="5"/>
${put(ART.cone(), 300, 150, .82)}${put(ART.duo(), 520, 138, .88)}${put(ART.fish('smug'), 745, 128, .92)}${put(ART.knight(), 960, 142, .86)}${ART.ball(910, 338, 21)}`;
const cheer = () => { if (!still) document.querySelectorAll('.crowd').forEach((g, i) => { setTimeout(() => g.style.translate = '0 -16px', i * 70); setTimeout(() => g.style.translate = '', 320 + i * 70); }); };

const under = m => { const r = res(m); return `<div class="under wait"><div><h3>${m.h}</h3><div class="big">${m.s.join('–')}</div><h3>${m.a}</h3></div>${svg(ART.duo(best(m.p) === r ? 'ok' : 'no'), '-34 14 268 200')}<div><div style="font-weight:700;font-size:16px;margin-bottom:5px">The model gave it</div><div class="pb">${SIDE.map((_, i) => `<span>${i === r ? '▶ ' : ''}${side(m, i)}</span><i><b style="width:${m.p[i]}%"></b></i><span>${Math.round(m.p[i])}%</span>`).join('')}</div></div></div>`; };
const sticker = m => `<div class="st">${under(m)}<div class="top">${cover(m)}<div class="name"><span>${m.h}</span><span>v ${m.a}</span></div></div><div class="flap"></div></div>`;

const verdict = (m, c) => {
  const r = res(m), you = c[0] === r, bot = best(m.p) === r, y = loss(share(c), r), b = loss(m.p, r);
  const line = r === 1 && !you && !bot ? 'The draw strikes again.' : you && !bot ? 'Ball knowledge confirmed.' : you ? 'Easy game, innit.' : bot ? 'The maths sends its regards.' : 'Nobody saw that. Football, eh?';
  const mine = Math.round(share(c)[r]), its = Math.round(m.p[r]), what = r === 1 ? 'the draw' : side(m, r);
  return { line, won: y < b, text: `You gave ${what} ${mine}%. The model gave it ${its}%. ${mine === its ? 'Dead level.' : y < b ? 'You were closer.' : 'The model was closer.'}` };
};

function desk(focus) {
  const m = SHEETS[S].m[M], c = calls[key()], more = SHEETS[S].m.some((_, i) => !calls[key(i)]);
  if (!c) {
    $('desk').innerHTML = `<form id="f"><p><b>${m.h} v ${m.a}</b>, ${when(m)}</p>
    <fieldset><legend>Who wins?</legend><div class="seg">${SIDE.map((_, i) => `<label><input type="radio" name="w" id="w${i}" value="${i}" required><span>${side(m, i)}</span></label>`).join('')}</div></fieldset>
    <fieldset><legend>How sure are you? <span style="font-weight:500">What’s left is split between the other two.</span></legend><div class="seg">${[['Hunch', 45], ['Fairly sure', 60], ['Certain', 80]].map(([t, v], i) => `<label><input type="radio" name="s" id="s${v}" value="${v}" ${i === 1 ? 'checked' : ''}><span>${t}, ${v}%</span></label>`).join('')}</div></fieldset>
    <button class="go">Peel it</button></form>`;
    $('f').onsubmit = e => { e.preventDefault(); const d = new FormData(e.target); peel([+d.get('w'), +d.get('s')]); };
  } else {
    const v = verdict(m, c);
    $('desk').innerHTML = `<h2 id="say" tabindex="-1">${v.line}</h2><p style="margin-top:12px">${v.text}</p>${(m.thin || []).length ? `<p class="small">In the model’s defence, it had only 5 matches from the last 400 days for ${m.thin.join(' and ')}.</p>` : ''}
    <div class="row"><button class="go" id="next">${more ? 'Next match' : 'See how you did'}</button>${m.g ? '<button id="re">Replay it 10,000 times</button>' : ''}</div>`;
    $('next').onclick = () => { if (!more) return $('album').scrollIntoView({ behavior: still ? 'auto' : 'smooth' }); const n = SHEETS[S].m.length; let i = M; do i = (i + 1) % n; while (calls[key(i)]); open(i, true); };
    if ($('re')) $('re').onclick = () => { $('pick').value = M; $('replay').scrollIntoView({ behavior: still ? 'auto' : 'smooth' }); run(); };
    if (focus) $('say').focus({ preventScroll: true });
  }
}
function stage() {
  const m = SHEETS[S].m[M]; $('stage').innerHTML = sticker(m);
  const el = $('stage').firstElementChild; if (!still) el.classList.add('land');
  if (calls[key()]) { show(el); fold(el, 1); stamp(el); } else fold(el, .09);
}
const show = el => el.firstElementChild.classList.remove('wait');
const stamp = el => { const v = verdict(SHEETS[S].m[M], calls[key()]); el.insertAdjacentHTML('beforeend', `<div class="stamp">${v.won ? 'You win this one' : 'Model wins this one'}</div>`); };
function open(i, focus) { if (busy) return; M = i; stage(); desk(); if (focus) $('w0').focus({ preventScroll: true }); }
function peel(c) {
  if (busy) return; busy = true;
  const el = $('stage').firstElementChild, k = key(), t0 = performance.now(), T = still ? 1 : 750;
  $('desk').querySelectorAll('button,input').forEach(b => b.disabled = true);
  if (innerWidth < 761) $('stage').scrollIntoView({ block: 'start', behavior: still ? 'auto' : 'smooth' });
  show(el);
  const step = now => {
    const x = Math.min(1, Math.max(0, now - t0) / T), e = 1 - (1 - x) ** 3; fold(el, .09 + .91 * e);
    if (x < 1) return requestAnimationFrame(step);
    calls[k] = c; save(); stamp(el); cheer(); busy = false; desk(true); album();
  };
  requestAnimationFrame(step);
}

function album() {
  const sh = SHEETS[S];
  $('tabs').innerHTML = SHEETS.map((s, i) => `<button aria-pressed="${i === S}" id="tab${i}">${s.name}</button>`).join('');
  SHEETS.forEach((_, i) => $('tab' + i).onclick = () => { if (busy || i === S) return; S = i; const f = SHEETS[S].m.findIndex((_, j) => !calls[key(j)]); open(Math.max(0, f)); album(); $('tab' + i).focus(); });
  $('note').textContent = sh.note;
  $('grid').innerHTML = sh.m.map((m, i) => { const c = calls[key(i)]; return `<li><button class="slot" data-i="${i}"><span class="c">${c ? `<span class="done"><span class="big">${m.s.join('–')}</span>${verdict(m, c).won ? 'You were closer' : 'Model was closer'}</span>` : cover(m)}</span><em>${m.h} v ${m.a}</em></button></li>`; }).join('');
  $('grid').querySelectorAll('button').forEach(b => b.onclick = () => { open(+b.dataset.i, false); scrollTo({ top: 0, behavior: still ? 'auto' : 'smooth' }); });
  const done = sh.m.map((m, i) => [m, calls[key(i)]]).filter(x => x[1]);
  if (!done.length) { $('tot').innerHTML = '<p>No stickers peeled yet. Tap any match to call it.</p>'; return; }
  const n = f => done.filter(f).length, you = n(([m, c]) => c[0] === res(m)), bot = n(([m]) => best(m.p) === res(m)), won = n(([m, c]) => verdict(m, c).won);
  $('tot').innerHTML = `<div><span class="big">${you}/${done.length}</span>your right calls</div><div><span class="big">${bot}/${done.length}</span>the model’s right calls</div><div><span class="big">${won}/${done.length}</span>where you were closer</div><div class="row"><button id="copy">Copy my result</button><button id="clear">Start again</button></div><p class="small" style="flex-basis:100%">Ten matches is mostly luck, for you and for the model.</p>`;
  $('copy').onclick = async () => { const t = `NotADegen, ${sh.name}: I got ${you}/${done.length}, the model got ${bot}/${done.length}.\n` + done.map(([m, c]) => verdict(m, c).won ? '🟨' : '🟦').join('') + '\n🟨 I was closer, 🟦 the model was'; try { await navigator.clipboard.writeText(t); $('copy').textContent = 'Copied'; } catch { $('copy').textContent = 'Copying is blocked here'; } };
  $('clear').onclick = () => { if (busy) return; sh.m.forEach((_, i) => delete calls[key(i)]); save(); open(0); album(); };
}

// replay: sample the model's own score grid
const SIM = SHEETS[0].m, N = 10000, COL = ['#ffc629', '#fff', '#ff8d8d'];
let sim = 0, count, tally, made, target;
$('pick').innerHTML = SIM.map((m, i) => `<option value="${i}">${m.h} v ${m.a}</option>`).join('');
const cv = $('cv'), cx = cv.getContext('2d'); let W, P, C;
function frame() {
  const m = SIM[$('pick').value]; const d = Math.min(2, devicePixelRatio || 1); W = cv.clientWidth; cv.width = cv.height = W * d; cx.setTransform(d, 0, 0, d, 0, 0);
  P = W < 480 ? 34 : 46; C = (W - P) / 7; cx.fillStyle = '#fff'; cx.font = `700 ${W < 480 ? 14 : 17}px "Familjen Grotesk",Arial`; cx.textAlign = 'center'; cx.textBaseline = 'middle';
  for (let i = 0; i < 7; i++) { const t = i === 6 ? '6+' : i; cx.fillText(t, P + C * (i + .5), P * .74); cx.fillText(t, P * .74, P + C * (i + .5)); }
  cx.fillText(m.a + ' goals', P + C * 3.5, P * .26); cx.save(); cx.translate(P * .24, P + C * 3.5); cx.rotate(-Math.PI / 2); cx.fillText(m.h + ' goals', 0, 0); cx.restore();
  cx.fillStyle = '#0e2f91'; for (let h = 0; h < 7; h++) for (let a = 0; a < 7; a++) cx.fillRect(P + a * C + 2, P + h * C + 2, C - 4, C - 4);
}
function dot(h, a) { const w = h > a ? 0 : h === a ? 1 : 2; cx.fillStyle = COL[w]; const r = W < 480 ? 1.6 : 2.2; cx.fillRect(P + a * C + 4 + Math.random() * (C - 8 - r), P + h * C + 4 + Math.random() * (C - 8 - r), r, r); }
function labels() {
  const m = SIM[$('pick').value]; cx.font = `700 ${W < 480 ? 12 : 15}px "Familjen Grotesk",Arial`;
  for (let h = 0; h < 7; h++) for (let a = 0; a < 7; a++) { const n = count[h * 7 + a]; if (!n) continue; const t = n.toLocaleString('en-GB'), w = cx.measureText(t).width + 10, x = P + (a + .5) * C, y = P + (h + .5) * C; cx.fillStyle = K; cx.fillRect(x - w / 2, y - 11, w, 22); cx.fillStyle = '#fff'; cx.fillText(t, x, y + 1); }
  cx.strokeStyle = '#ff5a5f'; cx.lineWidth = 5; cx.strokeRect(P + Math.min(6, m.s[1]) * C + 3, P + Math.min(6, m.s[0]) * C + 3, C - 6, C - 6);
}
const bars = () => { const m = SIM[$('pick').value]; $('bars').innerHTML = [0, 1, 2].map(i => `<span>${i === 1 ? 'Draw' : side(m, i)}</span><i style="width:${made ? tally[i] / made * 100 : 0}%;background:${COL[i]}"></i><b>${made ? Math.round(tally[i] / made * 100) : 0}%</b>`).join(''); };
function run(now) {
  const m = SIM[$('pick').value], id = ++sim; let sum = 0; const cum = m.g.flat().map(p => sum += p);
  count = Array(49).fill(0); tally = [0, 0, 0]; made = 0; target = 0; frame(); $('odd').textContent = '';
  const go = n => { for (; made < n; made++) { const u = Math.random() * sum; let i = cum.findIndex(c => u <= c); if (i < 0) i = 48; const h = i / 7 | 0, a = i % 7; count[i]++; tally[h > a ? 0 : h === a ? 1 : 2]++; dot(h, a); } bars(); };
  const end = () => { go(N); labels(); $('skip').hidden = true; const c = count[Math.min(6, m.s[0]) * 7 + Math.min(6, m.s[1])]; $('odd').innerHTML = `<b>It really finished ${m.s.join('–')}</b> (red box). That exact score came up ${c.toLocaleString('en-GB')} ${c === 1 ? 'time' : 'times'} in ${N.toLocaleString('en-GB')}.`; };
  if (still || now === true) return end();
  $('skip').hidden = false; $('skip').onclick = () => { sim++; end(); };
  const t0 = performance.now(); const step = t => { if (id !== sim) return; const x = Math.max(0, t - t0) / 2400; if (x >= 1) return end(); go(N * x * x | 0); requestAnimationFrame(step); }; requestAnimationFrame(step);
}
$('run').onclick = () => run(); $('pick').onchange = () => run();

// squad: 2025/26 test season, docs/evaluation.md
const SQUAD = [['fish', 'Poisson', '#7cc4f0', 'Counts goals, ignores vibes. The name is French for fish, and it has never lived it down.', '0.055 better'], ['duo', 'Dixon-Coles', '#ffc629', 'Two statisticians, one coat. Like Poisson, but fussier about low scores such as 0–0 and 1–1.', '0.056 better'], ['knight', 'Elo', '#d8232a', 'Borrowed from chess. Beat someone good and your rating jumps. Win big and it jumps further.', '0.057 better'], ['cone', 'League Average', '#1746c9', 'A training cone. Says the same thing about every match, and is annoyingly hard to embarrass.', 'the bar to beat']];
$('cards').innerHTML = SQUAD.map(([a, n, c, t, v]) => `<article class="card"><span class="art" style="background:${c}">${svg(ART[a](a === 'fish' ? 'ok' : undefined))}</span><h3>${n}</h3><p>${t}</p><dl><dt>Against the average</dt><dd>${v}</dd></dl></article>`).join('')
 + `<article class="card none"><span class="art" aria-hidden="true">?</span><h3>The Draw</h3><p>Missing. In every Premier League season tested, no model made a draw its favourite. Yet 27% of 2025/26 matches ended level.</p></article>`;

// bloopers
const board = (x, y, a, s) => `<g transform="translate(${x} ${y})"><path d="M0 0h250v92H0z" fill="${K}"/><text x="125" y="32" text-anchor="middle" font-family="Familjen Grotesk,Arial" font-weight="700" font-size="21" fill="#fff">${a}</text><text x="125" y="80" text-anchor="middle" font-family="Bowlby One,Impact" font-size="44" fill="#ffc629">${s}</text></g>`;
const wave = (y, c, o = 1) => `<path d="M0 ${y}${'q25-16 50 0t50 0'.repeat(7)}V520H0z" fill="${c}" opacity="${o}"/>`;
const drip = [...Array(34)].map((_, i) => `<path d="M${(i * 83) % 640} ${(i * 57) % 300}l-9 34" stroke="#fff" stroke-width="3" opacity=".7"/>`).join('');
const flood = `<svg viewBox="0 0 640 500" preserveAspectRatio="xMidYMax slice" role="img" aria-label="A fish in goalkeeper gloves looks smug on a flooded pitch while the scoreboard shows one-all"><path d="M0 0h640v500H0z" fill="#5d7fb8"/><path d="M0 210h640v80H0z" fill="#2c4a86"/>${drip}${board(195, 40, 'Liverpool v Burnley', '1–1')}
<path d="M54 420V190h330v230" fill="none" stroke="#fff" stroke-width="13"/><path d="M54 230h330M54 270h330M54 310h330M54 350h330M104 190v220M154 190v220M204 190v220M254 190v220M304 190v220M354 190v220" stroke="#fff" stroke-width="2.5" opacity=".65"/>
${wave(368, '#3aa0d8')}<g transform="translate(108 176) scale(1.18)">${ART.fish('smug')}</g>${wave(410, '#1f78bd', .82)}${wave(456, '#155a9a', .9)}${ART.ball(486, 398, 32)}<g transform="translate(540 330) rotate(18) scale(.36)">${ART.cone()}</g></svg>`;
const two = `<svg viewBox="0 0 560 420" role="img" aria-label="Two pundits in one coat wave away a draw as favourite, then happily accept another draw at 24 percent"><path d="M0 0h560v210H0z" fill="#ffd9d2"/><path d="M0 210h560v210H0z" fill="#ffc629"/><path d="M0 210h560" ${O}/><g transform="translate(40 18) scale(.86)">${ART.duo('no')}</g><g transform="translate(40 228) scale(.86)">${ART.duo('ok')}</g>
<g font-family="Bowlby One,Impact" font-size="27" fill="${K}"><text x="262" y="94">Making the</text><text x="262" y="128">draw favourite</text><text x="262" y="304">Draw: 24%.</text><text x="262" y="338">Again.</text></g></svg>`;
const nap = `<svg viewBox="0 0 560 330" role="img" aria-label="A laptop in a nightcap asleep in the dugout as the match kicks off"><path d="M0 0h560v330H0z" fill="#14204f"/><circle cx="478" cy="60" r="32" fill="#ffc629"/><circle cx="464" cy="52" r="28" fill="#14204f"/><path d="M0 268h560v62H0z" fill="#1d6b35"/><path d="M52 268V120c0-50 40-72 90-72h250c44 0 56 30 56 72" fill="none" stroke="#fff" stroke-width="13"/><path d="M52 206h396v62H52z" fill="#d8232a" ${O}/>
<path d="M168 98h168v112H168z" fill="#d5d9e2" ${O}/><path d="M182 112h140v84H182z" fill="#1746c9"/><path d="M206 146c8 9 22 9 30 0M268 146c8 9 22 9 30 0M240 174h24" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round"/><path d="M160 100c30-60 118-70 176-12 24 6 38 26 44 46-22-6-34-20-44-34z" fill="#ffc629" ${O}/><circle cx="380" cy="138" r="13" fill="#fff" ${O}/><path d="M156 96h190v18H156z" fill="#fff" ${O}/>
<path d="M112 222c50-26 240-26 296 0v52H112z" fill="#7cc4f0" ${O}/><path d="M160 214v58M220 208v64M280 206v66M340 210v62" stroke="#fff" stroke-width="8"/><g font-family="Bowlby One,Impact" fill="#fff"><text x="392" y="100" font-size="26">z</text><text x="414" y="78" font-size="36">z</text></g></svg>`;
$('mm').innerHTML = [[flood, '“Perfect conditions, lads”', 'Before Liverpool v Burnley in January 2026, all three models gave Liverpool at least a 76% chance. It finished 1–1, one of the season’s biggest misses.'], [two, 'Allergic to draws', 'Forecasts put the draw at about 22–24%. In 2025/26, 27% of matches ended level.'], [nap, 'Asleep before kickoff', 'By mid-December, no live forecast had been saved in the last three hours before a match. The PC was probably off.']].map(([a, h, t]) => `<figure class="m">${a}<figcaption><h3>${h}</h3>${t}</figcaption></figure>`).join('');

// evidence: difference in 1X2 log loss against the league average, 95% interval
const lo = -.18, hi = .06, x = v => (v - lo) / (hi - lo) * 100;
$('ci').innerHTML = [['2023/24 and 2024/25', '760 matches', -.113, -.140, -.086], ['2025/26', '380 matches', -.056, -.091, -.018], ['2026/27, to 12 October', '60 matches, too few to be sure', -.065, -.160, .052]].map(([n, k, m, a, b]) => `<div><p><b>${n}</b><span>${k}</span></p><div class="ax ${b > 0 ? 'maybe' : ''}" role="img" aria-label="${m} on average, interval ${a} to ${b}"><i style="left:${x(a)}%;width:${x(b) - x(a)}%"></i><b style="left:${x(m)}%"></b></div></div>`).join('') + `<div><p></p><div class="key"><span style="right:27%">← better than average</span><span style="left:77%">worse →</span></div></div>`;
let rt; $('wet').onclick = () => { clearTimeout(rt); $('drops').innerHTML = [...Array(90)].map(() => `<i style="left:${Math.random() * 120}%;animation-delay:-${Math.random().toFixed(2)}s"></i>`).join(''); rt = setTimeout(() => $('drops').innerHTML = '', 6000); };
let typed = ''; addEventListener('keydown', e => { typed = (typed + e.key).slice(-5).toLowerCase(); if (typed === 'stoke') { $('proof').scrollIntoView({ behavior: still ? 'auto' : 'smooth' }); $('wet').click(); } });

const first = SHEETS[0].m.findIndex((_, i) => !calls[key(i)]); open(Math.max(0, first)); album();
run(true); document.fonts?.ready.then(() => { if (sim === 1) run(true); });
let lastW = innerWidth; const ro = new ResizeObserver(() => { if (innerWidth === lastW) return; lastW = innerWidth; run(true); stage(); }); ro.observe(document.body);
}
