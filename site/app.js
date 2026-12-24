{
const $ = id => document.getElementById(id), still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const css = n => { const d = document.createElement('i'); d.style.color = `var(${n})`; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
const res = m => m.s[0] > m.s[1] ? 0 : m.s[0] < m.s[1] ? 2 : 1, best = p => p.indexOf(Math.max(...p));
const HUE = ['var(--home)', 'var(--draw)', 'var(--away)'];
let picks = {}; try { picks = JSON.parse(localStorage.getItem('nad-picks')) || {}; } catch {}
const save = () => { try { localStorage.setItem('nad-picks', JSON.stringify(picks)); } catch {} };
let S = 0; const key = i => `${SHEETS[S].id}-${i}`, shown = i => S === 0 && i === 0; // the headline match is already given away
const word = r => r ? 'right' : 'wrong';

function row(m, i, fresh) {
  const p = picks[key(i)], open = p !== undefined || shown(i), r = res(m);
  if (!open) return `<button class="h" data-p="0" aria-label="${m.h} to beat ${m.a}">${m.h}</button><button class="x" data-p="1" aria-label="${m.h} v ${m.a} to be a draw">draw</button><button data-p="2" aria-label="${m.a} to beat ${m.h}">${m.a}</button><div class="view"></div>`;
  const c = s => `t ${s === 0 ? 'h ' : ''}${r === 2 - s ? 'lost ' : ''}${p === s ? 'you' : ''}`;
  return `<span class="${c(0)}">${m.h}</span><span class="s ${p === 1 ? 'you' : ''}" tabindex="-1">${m.s.join('–')}</span><span class="${c(2)}">${m.a}</span>
  <div class="view"><div class="mix">${m.p.map((v, j) => `<i style="flex:${v};background:${HUE[j]}"></i>`).join('')}</div><div class="nums">${m.p.map(v => `<span style="flex:${v}">${Math.round(v)}%</span>`).join('')}</div>${p === undefined ? 'What the model thought' : `You were ${word(p === r)}. The model was ${word(best(m.p) === r)}.`}</div>`;
}
function draw() {
  const sh = SHEETS[S];
  $('note').textContent = S ? 'Pick a winner, or the draw. Bars show home, draw and away. These forecasts were saved before kickoff.' : 'Pick a winner, or the draw. Bars show home, draw and away. These forecasts were worked out later, from results known a day before kickoff.';
  $('sheets').innerHTML = SHEETS.length < 2 ? '' : ['10–12 October 2026', '12–14 December 2026'].map((t, i) => `<button aria-pressed="${i === S}">${t}</button>`).join('');
  [...$('sheets').children].forEach((b, i) => b.onclick = () => { S = i; draw(); $('sheets').children[i].focus(); });
  $('list').innerHTML = sh.m.map((m, i) => `<li data-i="${i}">${row(m, i)}</li>`).join('');
  tally();
}
function tally() {
  const d = SHEETS[S].m.map((m, i) => [m, picks[key(i)]]).filter(x => x[1] !== undefined), n = d.length, all = SHEETS[S].m.length - (S ? 0 : 1);
  const you = d.filter(([m, p]) => p === res(m)).length, bot = d.filter(([m]) => best(m.p) === res(m)).length;
  $('tally').textContent = n ? `You got ${you} of ${n}. The model got ${bot}.${n === all ? ' It’s mostly luck over so few matches, for both of you.' : ''}` : 'Nothing picked yet.';
  $('copy').hidden = $('clear').hidden = !n; $('copy').textContent = 'Copy my score';
  $('copy').onclick = async () => { try { await navigator.clipboard.writeText(`I got ${you} of ${n} Premier League results. A maths model got ${bot}. (NotADegen)`); $('copy').textContent = 'Copied'; } catch { $('copy').textContent = 'Copying is blocked here'; } };
}
$('list').onclick = e => {
  const b = e.target.closest('button'); if (!b) return; const li = b.closest('li'), i = +li.dataset.i;
  picks[key(i)] = +b.dataset.p; save(); li.innerHTML = row(SHEETS[S].m[i], i); li.className = 'new'; li.querySelector('.s').focus({ preventScroll: true }); tally();
};
$('clear').onclick = () => { SHEETS[S].m.forEach((_, i) => delete picks[key(i)]); save(); draw(); $('list').querySelector('button').focus({ preventScroll: true }); };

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

draw(); run(true); document.fonts?.ready.then(paint);
let last = innerWidth; const ro = new ResizeObserver(() => { if (innerWidth !== last) { last = innerWidth; paint(); } }); ro.observe(document.body);
new MutationObserver(paint).observe(document.documentElement, { attributeFilter: ['data-theme'] }); matchMedia('(prefers-color-scheme:dark)').addEventListener('change', paint);
}
