// Shared by the pages that read public files from GitHub.
const $ = id => document.getElementById(id), SRC = document.body.dataset.source;
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const SHORT = { 'Brighton & Hove Albion': 'Brighton', 'Tottenham Hotspur': 'Tottenham', 'Wolverhampton Wanderers': 'Wolves', 'Manchester United': 'Man United', 'Manchester City': 'Man City', 'Nottingham Forest': 'Nott’m Forest', 'Newcastle United': 'Newcastle', 'West Ham United': 'West Ham', 'Leeds United': 'Leeds', 'Hull City': 'Hull', 'Ipswich Town': 'Ipswich', 'Coventry City': 'Coventry' };
const club = n => { const s = n.replace(/^AFC | A?FC$/g, ''); return SHORT[s] || s; };
const pct = v => v === 0 ? '0%' : v < .01 ? '<1%' : v > .99 && v < 1 ? '>99%' : `${Math.round(v * 100)}%`;
const day = (d, o = { day: 'numeric', month: 'long' }) => new Date(d).toLocaleDateString('en-GB', { timeZone: 'UTC', ...o });
const get = async n => { const r = await fetch(SRC + n, { cache: 'no-cache' }); if (!r.ok) throw Error(`${n}: ${r.status}`); return r.text(); };
const part = (names, show, fail) => Promise.all(names.map(get)).then(show).catch(e => { console.error(e); fail(); });
