// Original artwork for NotADegen. No crests, player likenesses or third-party images.
const K = '#17171a';
const O = `stroke="${K}" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"`;
const eye = (x, y, r = 13, dx = 3, dy = 2) =>
  `<circle cx="${x}" cy="${y}" r="${r}" fill="#fff" ${O}/><circle cx="${x + dx}" cy="${y + dy}" r="${r * .42}" fill="${K}"/>`;
const glove = (x, y, rot, flip = 1) => `<g transform="translate(${x} ${y}) rotate(${rot}) scale(${flip} 1)">
  <path d="M-16 20V-6c0-9 10-9 10-1v-13c0-9 11-9 11 0v-2c0-8 10-8 10 1v6c0-7 9-6 9 1v16c0 12-6 18-14 18z" fill="#ffc629" ${O}/>
  <path d="M-16 18l-13-14c-6-7 2-14 8-8l6 7" fill="#ffc629" ${O}/><path d="M-17 21h34v11h-34z" fill="#fff" ${O}/></g>`;

const ART = {
  fish: (mood = 'ok') => `<g>
    <path d="M52 108C30 104 18 92 14 72M148 108c22-4 34-16 38-36" fill="none" stroke="${K}" stroke-width="19" stroke-linecap="round"/>
    <path d="M52 108C30 104 18 92 14 72M148 108c22-4 34-16 38-36" fill="none" stroke="#d8232a" stroke-width="9" stroke-linecap="round"/>
    <path d="M66 40C72 8 124 0 140 40z" fill="#a3141b" ${O}/>
    <path d="M100 184c-16 16-42 22-52 44 24 8 42 0 52-14 10 14 28 22 52 14-10-22-36-28-52-44z" fill="#a3141b" ${O}/>
    <path d="M100 24c48 0 66 54 56 104-7 36-30 62-56 70-26-8-49-34-56-70C34 78 52 24 100 24z" fill="#d8232a"/>
    <path d="M100 24c48 0 66 54 56 104-7 36-30 62-56 70 26-40 34-120 0-174z" fill="#a3141b" opacity=".55"/>
    <path d="M100 118c26 0 38 10 36 24-6 26-20 42-36 48-16-6-30-22-36-48-2-14 10-24 36-24z" fill="#ffd9d2"/>
    <path d="M80 146c6 7 13 7 19 0 6 7 13 7 19 0M90 163c5 6 10 6 15 0" fill="none" stroke="#d8232a" stroke-width="4" stroke-linecap="round"/>
    <path d="M100 24c48 0 66 54 56 104-7 36-30 62-56 70-26-8-49-34-56-70C34 78 52 24 100 24z" fill="none" ${O}/>
    ${eye(78, 70, 16, mood === 'smug' ? 6 : 2, mood === 'shock' ? -2 : 3)}${eye(122, 70, 16, mood === 'smug' ? 6 : 2, mood === 'shock' ? -2 : 3)}
    ${mood === 'smug' ? `<path d="M60 62h36M104 62h36" stroke="${K}" stroke-width="7"/>` : ''}
    ${mood === 'shock' ? `<ellipse cx="100" cy="106" rx="13" ry="16" fill="${K}"/><ellipse cx="100" cy="113" rx="7" ry="6" fill="#ff8a8a"/>`
      : `<path d="M78 100c12 13 32 13 44 0" fill="none" ${O}/>`}
    ${glove(12, 48, -14, 1)}${glove(188, 48, 14, -1)}</g>`,

  duo: (mood = 'ok') => `<g>
    ${mood === 'no' ? `<path d="M46 142C20 140 8 122 8 98" fill="none" stroke="${K}" stroke-width="27" stroke-linecap="round"/><path d="M46 142C20 140 8 122 8 98" fill="none" stroke="#1746c9" stroke-width="17" stroke-linecap="round"/><path d="M-6 92V64c0-7 8-7 8 0v-8c0-7 8-7 8 0v2c0-7 8-7 8 0v34c0 12-24 12-24 0z" fill="#f2b98f" ${O}/>`
      : `<path d="M46 142C24 146 10 134-4 118" fill="none" stroke="${K}" stroke-width="27" stroke-linecap="round"/><path d="M46 142C24 146 10 134-4 118" fill="none" stroke="#1746c9" stroke-width="17" stroke-linecap="round"/><path d="M0 122l-20-22c-5-6 3-12 8-6l12 11c4-6 16-2 15 7z" fill="#f2b98f" ${O}/>`}
    ${mood === 'no' ? '' : `<path d="M154 142c22 4 36-8 50-24" fill="none" stroke="${K}" stroke-width="27" stroke-linecap="round"/><path d="M154 142c22 4 36-8 50-24" fill="none" stroke="#1746c9" stroke-width="17" stroke-linecap="round"/><path d="M200 122l20-22c5-6-3-12-8-6l-12 11c-4-6-16-2-15 7z" fill="#8a5636" ${O}/>`}
    <path d="M28 236l14-104c4-22 26-32 58-32s54 10 58 32l14 104z" fill="#1746c9"/>
    <path d="M100 100c32 0 54 10 58 32l14 104h-52c4-50 0-96-20-136z" fill="#0e2f91"/>
    <path d="M28 236l14-104c4-22 26-32 58-32s54 10 58 32l14 104z" fill="none" ${O}/>
    <path d="M100 106l-30-4 14 46 16-14 16 14 14-46z" fill="#fff" ${O}/><path d="M100 134v102" stroke="${K}" stroke-width="5"/>
    <circle cx="86" cy="172" r="5" fill="#ffc629"/><circle cx="86" cy="202" r="5" fill="#ffc629"/>
    <path d="M34 68c-4-44 66-50 66-6v14c0 40-60 42-66 4z" fill="#f2b98f" ${O}/>
    <path d="M32 60c-6-46 66-56 70-8-14 2-28-4-36-12-8 10-18 18-34 20z" fill="#6b3a1c" ${O}/>
    <path d="M100 68c0-46 70-40 66 6l-2 10c-6 38-64 32-64-6z" fill="#8a5636" ${O}/>
    <path d="M100 54c4-40 64-44 68 2-22 4-46 2-68-2z" fill="${K}" ${O}/>
    ${eye(56, 70, 8, mood === 'no' ? 4 : -2, 1)}${eye(80, 70, 8, mood === 'no' ? 4 : -2, 1)}${eye(121, 72, 8, mood === 'no' ? 4 : 2, 1)}${eye(146, 72, 8, mood === 'no' ? 4 : 2, 1)}
    ${mood === 'no' ? `<path d="M58 96c6-7 14-7 20 0M124 98c6-7 14-7 20 0" fill="none" ${O}/>` : `<path d="M56 90c8 9 18 9 24 0M124 92c6 9 16 9 22 0" fill="none" ${O}/>`}
    </g>`,

  knight: () => `<g>
    <path d="M78 194v24M122 194v24" stroke="${K}" stroke-width="20"/><path d="M78 194v24M122 194v24" stroke="#fff" stroke-width="10"/>
    <path d="M46 236c-2-16 14-20 24-24h18v24zM90 236c-2-16 14-20 24-24h20v24z" fill="#d8232a" ${O}/>
    <path d="M58 172c2-30 22-40 28-62-10-6-22 0-34 10-12 8-28 0-26-14C36 78 48 52 66 40L68 12l22 18c50 0 72 44 60 98-4 18-6 30-6 44z" fill="#ffc629"/>
    <path d="M104 32c40 8 56 48 46 96-4 18-6 30-6 44h-28c14-50 14-100-12-140z" fill="#e39a00"/>
    <path d="M58 172c2-30 22-40 28-62-10-6-22 0-34 10-12 8-28 0-26-14C36 78 48 52 66 40L68 12l22 18c50 0 72 44 60 98-4 18-6 30-6 44z" fill="none" ${O}/>
    <path d="M100 30c14-10 26-4 28 6 14-4 24 6 22 16 12 0 18 12 12 22 10 6 10 18 0 24 6 10 0 20-10 20" fill="#fff" ${O}/>
    <path d="M44 170h112v26H44z" fill="#fff" ${O}/><path d="M118 172h36v22h-36z" fill="#d5d9e2"/>
    <circle cx="36" cy="102" r="4" fill="${K}"/><path d="M34 114c8 2 14-2 18-6" fill="none" ${O}/>${eye(80, 62, 11, -4, 1)}<path d="M66 48l24 2" ${O}/></g>`,

  cone: () => `<g>
    <path d="M88 24c4-10 20-10 24 0l46 180H42z" fill="#ff7a1a"/><path d="M104 17c4 1 7 3 8 7l46 180h-40z" fill="#cf5200"/>
    <path d="M73 82h54l13 50H60z" fill="#fff"/><path d="M118 82h9l13 50h-14z" fill="#d5d9e2"/>
    <path d="M88 24c4-10 20-10 24 0l46 180H42z" fill="none" ${O}/>
    <path d="M22 204h156c8 0 10 6 10 12v18H12v-18c0-6 2-12 10-12z" fill="#ff7a1a" ${O}/>
    ${eye(84, 104, 11, 0, 3)}${eye(116, 104, 11, 0, 3)}<path d="M72 98h25M103 98h25" stroke="${K}" stroke-width="7"/><path d="M84 150h32" ${O}/></g>`,

  ball: (x, y, r) => `<g transform="translate(${x} ${y}) scale(${r / 50})"><circle r="48" fill="#fff" ${O}/><path d="M0-19l18 13-7 21h-22l-7-21z" fill="${K}"/><path d="M0-19v-27M18-6l26-9M11 15l16 23M-11 15l-16 23M-18-6l-26-9" ${O}/><path d="M-14-46h28L0-34zM46-14l1 26-12-10zM-46-14l-1 26 12-10zM20 43L34 33 24 28zM-20 43l-14-10 10-5z" fill="${K}"/></g>`,

  shirt: (a, b, id) => `<path d="M34 16L2 40l16 34 16-8v78h72V66l16 8 16-34-32-24c-8 12-64 12-72 0z" fill="${a}"/><path d="M88 144V22c8 0 14-2 18-6l32 24-16 34-16-8v78z" fill="${K}" opacity=".16"/><path d="M2 40l16 34 11-5L14 31zM138 40l-16 34-11-5 15-38z" fill="${b}"/><path d="M34 16c8 12 64 12 72 0l-9-4c-8 7-46 7-54 0z" fill="${b}"/><path d="M34 16L2 40l16 34 16-8v78h72V66l16 8 16-34-32-24c-8 12-64 12-72 0z" fill="none" ${O}/>`,
};
const svg = (inner, box = '-26 -4 252 246', extra = '') => `<svg viewBox="${box}" aria-hidden="true" ${extra}>${inner}</svg>`;

// Generic two-colour shirts: main, trim. Colour pairs only.
const KIT = {
  Arsenal: ['#e2202c', '#fff'], Leeds: ['#fff', '#1d56c4'], Sunderland: ['#e2202c', '#17171a'], Brighton: ['#1d66d6', '#fff'],
  Ipswich: ['#2a4fd0', '#fff'], Fulham: ['#fff', '#17171a'], 'Aston Villa': ['#7a1b3e', '#8fc7f0'], Brentford: ['#e2202c', '#ffc629'],
  Chelsea: ['#1a3fd0', '#fff'], Bournemouth: ['#17171a', '#e2202c'], 'Man United': ['#d3182a', '#17171a'], Tottenham: ['#fff', '#1b2350'],
  'Crystal Palace': ['#1b4fc0', '#e2202c'], "Nott'm Forest": ['#d3182a', '#fff'], Hull: ['#ff9d1c', '#17171a'], Everton: ['#1f4bc4', '#fff'],
  Liverpool: ['#c8102e', '#ffc629'], 'Man City': ['#7cc4f0', '#fff'], Coventry: ['#7cc4f0', '#17171a'], Newcastle: ['#17171a', '#fff'],
};
const BACK = { '#fff': '#c9d3e6', '#17171a': '#8b8f9c' };
const cover = m => {
  const [h, a] = [KIT[m.h], KIT[m.a]];
  const g = c => BACK[c[0]] || c[0];
  return `<svg viewBox="0 0 250 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
   <path d="M0 0h250v350H0z" fill="${g(a)}"/><path d="M0 0h250L0 350z" fill="${g(h)}"/>
   <path d="M250 0L0 350" stroke="#fff" stroke-width="9"/>
   <g transform="translate(14 44) rotate(-7 70 76)">${ART.shirt(...h)}</g><g transform="translate(98 160) rotate(6 70 76)">${ART.shirt(...a)}</g>
   ${ART.ball(212, 96, 25)}</svg>`;
};

// Fold a card along the 45-degree line x + y = s. Returns the clip for what is left and what has lifted.
const cut = (w, h, s, keep) => {
  const pts = [[0, 0], [w, 0], [w, h], [0, h]], f = p => keep * (s - p[0] - p[1]), out = [];
  pts.forEach((p, i) => {
    const q = pts[(i + 1) % 4], a = f(p), b = f(q);
    if (a >= 0) out.push(p);
    if (a * b < 0) { const t = a / (a - b); out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]); }
  });
  return out.length ? `polygon(${out.map(p => p.map(v => v.toFixed(1) + 'px').join(' ')).join(',')})` : 'polygon(0 0,0 0,0 0)';
};
const fold = (el, t) => {
  const w = el.clientWidth, h = el.clientHeight, s = (w + h) * (1 - t), top = el.querySelector('.top'), flap = el.querySelector('.flap');
  top.style.clipPath = cut(w, h, s, 1);
  flap.style.clipPath = cut(w, h, s, -1);
  flap.style.transform = `matrix(0,-1,-1,0,${s},${s})`;
  flap.style.opacity = Math.max(0, Math.min(1, (.74 - t) / .24));
  top.style.visibility = flap.style.visibility = t >= 1 ? 'hidden' : 'visible';
};
