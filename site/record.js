// The words around a forecast on the live page. No page code here, so tests/test_site_record.py can run it in Node.
const RECORD = (() => {
  const HOUR = 36e5, sides = ['home', 'draw', 'away'];
  const top = p => p.indexOf(Math.max(...p));
  const outcome = ([h, a]) => h > a ? 0 : h < a ? 2 : 1;
  return {
    top, outcome,
    // Why the percentages are what they are, as short sentences. `name` shortens a club, `pct` writes a chance.
    // Older files have no reasons in them: then there is nothing to say.
    why(m, name, pct) {
      if (!m.goals || !m.scores?.length) return [];
      const [h, a] = [name(m.home), name(m.away)], out = [];
      out.push(`On average the model expects ${m.goals[0].toFixed(1)} goals for ${h} and ${m.goals[1].toFixed(1)} for ${a}. It works that out from past scores, with recent ones counting more, and from who is at home.`);
      out.push(`Likeliest scores: ${m.scores.map(([x, y, p]) => `${x}–${y} (${pct(p)})`).join(', ')}.`);
      const each = Object.values(m.models || {}), i = top(m.p);
      if (each.length > 1) {
        const v = each.map(p => p[i]), low = pct(Math.min(...v)), high = pct(Math.max(...v)), what = i === 1 ? 'a draw' : `${[h, , a][i]} to win`;
        out.push(low === high ? `All ${each.length} models give ${what} ${low}.` : `Our ${each.length} models give ${what} between ${low} and ${high}.`);
      }
      if (m.first) {
        const was = m.first.p.map(pct), is = m.p.map(pct);
        out.push(was.every((v, k) => v === is[k]) ? 'It hasn’t moved since our first forecast for this match.' : `Our first forecast for this match was ${was.map((v, k) => `${sides[k]} ${v}`).join(', ')}.`);
      }
      out.push('It doesn’t know about injuries, line-ups or betting odds.');
      return out;
    },
    // How a finished forecast turned out. Says so plainly when the model’s favourite didn’t win.
    ending(m, pct) {
      if (m.off) return { score: '', text: 'Postponed or called off.' };
      if (!m.result) return { score: '', text: '' };
      const y = outcome(m.result), right = y === top(m.p);
      return { score: m.result.join('–'), text: right ? `The likeliest result came up, at ${pct(m.p[y])}.` : `The likeliest result didn’t come up. The model gave this one ${pct(m.p[y])}.` };
    },
    // Counts only matches with a known result.
    tally(matches) {
      const known = matches.filter(m => m.result && !m.off);
      return { known: known.length, right: known.filter(m => outcome(m.result) === top(m.p)).length };
    },
    // The season chances are made once a day. After a day and a half, something is wrong.
    late: (made, now) => now - Date.parse(made) > 36 * HOUR,
  };
})();
if (typeof module !== 'undefined') module.exports = RECORD;
