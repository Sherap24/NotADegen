{
const $ = id => document.getElementById(id), still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const css = n => { const d = document.createElement('i'); d.style.color = `var(${n})`; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
const res = m => m.s[0] > m.s[1] ? 0 : m.s[0] < m.s[1] ? 2 : 1;
const HUE = ['var(--home)', 'var(--draw)', 'var(--away)'];

// The game: split 100% across home, draw and away, then score both sides (game.js)
const EVEN = [33, 34, 33];
let splits = {}; try { const kept = JSON.parse(localStorage.getItem('nad-splits')); if (kept && typeof kept === 'object' && !Array.isArray(kept)) splits = kept; } catch {}
const save = () => { try { localStorage.setItem('nad-splits', JSON.stringify(splits)); } catch {} };
const valid = p => Array.isArray(p) && p.length === 3 && p.every(v => Number.isInteger(v) && v >= 0) && p[0] + p[1] + p[2] === 100;
const key = i => `${SHEETS[S].id}-${i}`, spoiled = i => S === 0 && i === 0; // the headline gives this result away
const games = () => SHEETS[S].m.map((m, i) => ({ m, i, you: splits[key(i)] })).filter(g => !spoiled(g.i)), done = () => games().filter(g => valid(g.you));
const sum = a => a.reduce((x, y) => x + y, 0), totals = d => [sum(d.map(g => GAME.points(g.you, res(g.m)))), sum(d.map(g => GAME.points(g.m.p, res(g.m))))];
const mix = p => `<div class="mix">${p.map((v, j) => `<i style="flex:${v};background:${HUE[j]}"></i>`).join('')}</div>`;
const say = (m, p) => `${m.h} ${Math.round(p[0])}%, draw ${Math.round(p[1])}%, ${m.a} ${Math.round(p[2])}%`;
const three = p => `<div class="three">${p.map(v => `<b>${Math.round(v)}%</b>`).join('')}</div>`;
let S = 0, now = null, open = false, cut = [33, 67]; // now: match on show. open: its result is on show. cut: where the bar is divided

function draw() {
  $('note').textContent = `Split 100% between home, draw and away, then see who was closer. ${S ? 'The model’s percentages were saved before kickoff.' : 'The model’s percentages were worked out later, from results known a day before kickoff.'}`;
  $('sheets').innerHTML = SHEETS.length < 2 ? '' : ['10–12 October 2026', '12–14 December 2026'].map((t, i) => `<button aria-pressed="${i === S}">${t}</button>`).join('');
  [...$('sheets').children].forEach((b, i) => b.onclick = () => { S = i; next(); draw(); $('sheets').children[i].focus(); });
  play(); list();
}
function next() { const g = games().find(g => !valid(g.you)); now = g ? g.i : null; open = false; cut = [EVEN[0], EVEN[0] + EVEN[1]]; }
function play() {
  if (now === null) return final();
  const all = games(), m = SHEETS[S].m[now], y = res(m), d = done(), [you, bot] = totals(d), n = all.findIndex(g => g.i === now) + 1, p = splits[key(now)];
  const lost = s => open && y === 2 - s ? 'lost' : '';
  $('play').innerHTML = `<p class="step"><span>Match ${n} of ${all.length}</span><span>${d.length ? `You ${you}, model ${bot}` : ''}</span></p>
  <p class="tie"><span class="${lost(0)}">${m.h}</span> <span class="s">${open ? m.s.join('–') : 'v'}</span> <span class="${lost(2)}">${m.a}</span></p>
  <div class="side"><span class="who">You</span><div><div class="three names">${[m.h, 'Draw', m.a].map((t, j) => `<span><i style="background:${HUE[j]}"></i>${t}</span>`).join('')}</div>${three(open ? p : EVEN)}
    ${open ? `<div class="bar">${mix(p)}</div>` : `<div class="bar" id="bar">${mix(EVEN)}
      <input type="range" min="0" max="100" aria-label="Divide ${m.h} from the draw"><span class="grip"></span>
      <input type="range" min="0" max="100" aria-label="Divide the draw from ${m.a}"><span class="grip"></span></div>`}</div>
    <span class="pts">${open ? `<b>${GAME.points(p, y)}</b> points` : ''}</span></div>
  <div class="side model"><span class="who">Model</span>${open ? `<div>${three(m.p)}<div class="bar">${mix(m.p)}</div></div><span class="pts"><b>${GAME.points(m.p, y)}</b> points</span>` : '<p>Hidden until you lock yours in.</p>'}</div>
  <button id="go">${!open ? 'Lock it in' : d.length < all.length ? 'Next match' : 'See the final score'}</button>`;
  if (!open) slider(m);
  $('go').onkeydown = e => { if (e.repeat) e.preventDefault(); }; // nor must a held Enter key
  $('go').onclick = e => {
    if (e.detail > 1) return; // a double click must not skip the result
    if (open) { next(); play(); (now === null ? $('play').querySelector('h3') : $('bar').querySelector('input')).focus({ preventScroll: true }); return; }
    splits[key(now)] = [cut[0], cut[1] - cut[0], 100 - cut[1]]; save(); open = true; play(); list(); $('go').focus({ preventScroll: true });
    $('said').textContent = `${m.h} ${m.s[0]}, ${m.a} ${m.s[1]}. You got ${GAME.points(splits[key(now)], y)} points. The model said ${say(m, m.p)} and got ${GAME.points(m.p, y)}.`;
  };
}
function slider(m) {
  const bar = $('bar'), inputs = [...bar.querySelectorAll('input')], grips = [...bar.querySelectorAll('.grip')], parts = [...bar.querySelectorAll('.mix i')], nums = [...$('play').querySelectorAll('.three b')];
  const show = () => {
    const p = [cut[0], cut[1] - cut[0], 100 - cut[1]];
    p.forEach((v, j) => { parts[j].style.flex = v; nums[j].textContent = `${v}%`; });
    cut.forEach((v, k) => { inputs[k].value = v; inputs[k].setAttribute('aria-valuetext', say(m, p)); grips[k].style.left = `${v}%`; });
  };
  // Moving one divider past the other pushes it along, so the three parts always add up to 100
  const move = (k, v) => { v = Math.max(0, Math.min(100, Math.round(v))); cut[k] = v; cut[1 - k] = k ? Math.min(cut[0], v) : Math.max(cut[1], v); show(); };
  inputs.forEach((el, k) => el.oninput = () => move(k, +el.value));
  let k = null, off = 0, from = 0, before;
  const at = e => { const r = bar.getBoundingClientRect(); return (e.clientX - r.left) / r.width * 100; };
  bar.onpointerdown = e => {
    if (e.button) return;
    before = [...cut]; const x = at(e), near = 26 / bar.clientWidth * 100, gap = cut.map(c => Math.abs(x - c));
    bar.setPointerCapture(e.pointerId); from = x; bar.classList.add('held');
    k = cut[0] === cut[1] && gap[0] < near ? -1 : gap[0] <= gap[1] && !(cut[0] === cut[1] && x > cut[0]) ? 0 : 1; // -1: both dividers are here, so wait for a direction
    off = k < 0 || gap[k] < near ? x - cut[Math.max(k, 0)] : 0;
    if (!off && k >= 0) move(k, x);
  };
  bar.onpointermove = e => { if (k === null) return; const x = at(e); if (k < 0) { if (Math.abs(x - from) < .5) return; k = x > from ? 1 : 0; } move(k, x - off); };
  bar.onpointerup = () => { k = null; bar.classList.remove('held'); };
  bar.onpointercancel = () => { if (k !== null) { cut = before; show(); } bar.onpointerup(); }; // the finger was scrolling the page
  show();
}
function final() {
  const d = done(), [you, bot] = totals(d), even = sum(d.map(g => GAME.points(EVEN, res(g.m)))), odds = Math.round(GAME.luck(d.map(g => g.you), d.map(g => g.m.p)) * 100);
  $('play').innerHTML = `<h3 tabindex="-1">${you > bot ? `You beat the model, ${you} to ${bot}.` : you < bot ? `The model beat you, ${bot} to ${you}.` : `You and the model drew, ${you} each.`}</h3>
  <p>Leaving the bar where it starts, at 33/34/33, would have got ${even}.</p>
  <p><b>How much of that was luck?</b> Suppose the model’s percentages were exactly right. Yours would still beat it over these ${d.length} matches ${odds < 1 ? 'less than 1%' : `about ${odds}%`} of the time.</p>
  <div class="tally"><button id="copy">Copy my score</button><button id="clear">Play again</button></div>`;
  $('copy').onclick = async () => { try { await navigator.clipboard.writeText(`I got ${you} points forecasting ${d.length} Premier League matches. A maths model got ${bot}. (NotADegen)`); $('copy').textContent = 'Copied'; } catch { $('copy').textContent = 'Copying is blocked here'; } };
  $('clear').onclick = () => { games().forEach(g => delete splits[key(g.i)]); save(); next(); draw(); $('bar').querySelector('input').focus({ preventScroll: true }); };
}
function list() {
  const line = (who, m, p) => `<div class="row" role="img" aria-label="${who}: ${say(m, p)}. ${GAME.points(p, res(m))} points"><span>${who}</span>${mix(p)}<b>${GAME.points(p, res(m))}</b></div>`;
  $('list').innerHTML = SHEETS[S].m.map((m, i) => ({ m, i, you: splits[key(i)] })).filter(g => spoiled(g.i) || valid(g.you)).map(({ m, i, you }) => {
    const y = res(m), t = s => `t ${s ? '' : 'h '}${y === 2 - s ? 'lost' : ''}`;
    return `<li><span class="${t(0)}">${m.h}</span><span class="s">${m.s.join('–')}</span><span class="${t(2)}">${m.a}</span><div class="view">${spoiled(i) ? '' : line('You', m, you)}${line('Model', m, m.p)}${spoiled(i) ? 'Doesn’t count. The top of the page gave it away.' : ''}</div></li>`;
  }).join('');
}

// Replay: sample full-time scores from the model's own score grid
const SIM = SHEETS[0].m, N = 10000, cv = $('cv'), cx = cv.getContext('2d'); let id = 0, W, P, C, hue, dots;
$('pick').innerHTML = SIM.map((m, i) => `<option value="${i}">${m.h} v ${m.a}</option>`).join('');
function board(m) {
  const d = Math.min(2, devicePixelRatio || 1); W = Math.max(300, cv.clientWidth); cv.width = cv.height = W * d; cx.setTransform(d, 0, 0, d, 0, 0);
  P = W < 480 ? 44 : 64; C = (W - P) / 7; hue = ['--home', '--draw', '--away'].map(css); cx.fillStyle = css('--ink'); cx.textAlign = 'center'; cx.textBaseline = 'middle';
  cx.font = `700 ${W < 480 ? 24 : 36}px "Sofia Sans Extra Condensed","Arial Narrow",sans-serif`;
  for (let i = 0; i < 7; i++) { const t = i > 5 ? '6+' : i; cx.fillText(t, P + C * (i + .5), P * .74); cx.fillText(t, P * .74, P + C * (i + .5)); }
  cx.font = `600 ${W < 480 ? 13 : 16}px "Sofia Sans",Arial`; cx.fillText(m.a, P + C * 3.5, P * .2); cx.save(); cx.translate(P * .2, P + C * 3.5); cx.rotate(-Math.PI / 2); cx.fillText(m.h, 0, 0); cx.restore();
}
function dot([h, a, r, t]) { cx.fillStyle = hue[h > a ? 0 : h === a ? 1 : 2]; const s = W < 480 ? .75 : 1.25; cx.beginPath(); cx.arc(P + C * (a + .5 + r * Math.cos(t)), P + C * (h + .5 + r * Math.sin(t)), s, 0, 7); cx.fill(); }
function ring(m) { cx.strokeStyle = css('--ink'); cx.lineWidth = 2.5; cx.beginPath(); cx.arc(P + C * (Math.min(6, m.s[1]) + .5), P + C * (Math.min(6, m.s[0]) + .5), C * .47, 0, 7); cx.stroke(); }
function run(now) {
  const m = SIM[$('pick').value], me = ++id, flat = m.g.flat(), peak = Math.max(...flat); let sum = 0; const cum = flat.map(p => sum += p), w = [0, 0, 0]; let hit = 0; dots = [];
  for (let i = 0; i < N; i++) { const u = Math.random() * sum; let k = cum.findIndex(c => u <= c); if (k < 0) k = 48; const h = k / 7 | 0, a = k % 7; w[h > a ? 0 : h === a ? 1 : 2]++; if (h === Math.min(6, m.s[0]) && a === Math.min(6, m.s[1])) hit++; dots.push([h, a, .46 * Math.sqrt(Math.random() * Math.max(.05, flat[k] / peak)), Math.random() * 6.283]); }
  board(m); const n = v => v.toLocaleString('en-GB');
  const end = () => { ring(m); $('odd').textContent = `It really finished ${m.h} ${m.s[0]}, ${m.a} ${m.s[1]}. That score came up ${hit === 1 ? 'once' : n(hit) + ' times'} in ${n(N)}.`; $('split').innerHTML = [`${m.h} win`, 'Draw', `${m.a} win`].map((t, i) => `<p><span><i style="background:${HUE[i]}"></i>${t}</span><b>${n(w[i])}</b></p>`).join(''); };
  if (still || now === true) { dots.forEach(dot); return end(); }
  $('odd').textContent = 'Playing…'; let k = 0; const t0 = performance.now();
  const step = t => { if (me !== id) return; const to = Math.min(N, N * (Math.max(0, t - t0) / 1600) ** 2 | 0); for (; k < to; k++) dot(dots[k]); k < N ? requestAnimationFrame(step) : end(); }; requestAnimationFrame(step);
}
const paint = () => { if (!cv.clientWidth) return; id++; const m = SIM[$('pick').value]; board(m); dots.forEach(dot); ring(m); };
$('run').onclick = () => run(); $('pick').onchange = () => run();

// Difference in log loss against the league average, with 95% intervals (docs/evaluation.md, forecast review)
const lo = -.18, hi = .06, x = v => (v - lo) / (hi - lo) * 100;
$('ci').innerHTML = [['2023/24 and 2024/25', '760 matches', -.113, -.140, -.086], ['2025/26', '380 matches', -.056, -.091, -.018], ['2026/27, to 12 October', '60 matches, too few to be sure', -.065, -.160, .052]].map(([n, k, m, a, b]) => `<div class="ci"><p><b>${n}</b><span>${k}</span></p><div class="ax ${b > 0 ? 'unsure' : ''}" role="img" aria-label="Log loss ${m} against the league average, 95% interval ${a} to ${b}"><i style="left:${x(a)}%;width:${x(b) - x(a)}%"></i><b style="left:${x(m)}%"></b></div></div>`).join('') + '<div class="ci"><p></p><div class="key"><span style="right:26%">Beats the average</span><span style="left:76.5%">Loses to it</span></div></div>';

next(); draw(); run(true); document.fonts?.ready.then(paint);
let last = innerWidth; const ro = new ResizeObserver(() => { if (innerWidth !== last) { last = innerWidth; paint(); } }); ro.observe(document.body);
new MutationObserver(paint).observe(document.documentElement, { attributeFilter: ['data-theme'] }); matchMedia('(prefers-color-scheme:dark)').addEventListener('change', paint);
}
