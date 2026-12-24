// Scoring for the percentage game. No page code here, so tests/test_site_game.py can run it in Node.
const GAME = {
  // Points out of 100 for percentages p = [home, draw, away] when outcome y (0, 1 or 2) happens.
  // This is the Brier score turned upside down: 100 * (1 - brier / 2). It is a proper score, so
  // honest percentages do best on average. An even split gets about 67, 100% on the wrong result gets 0.
  points(p, y) {
    const sum = p.reduce((a, b) => a + b, 0); // the model's rounded percentages can add up to 100.1
    return Math.round(100 * (1 - p.reduce((t, v, i) => t + (v / sum - (i === y ? 1 : 0)) ** 2, 0) / 2));
  },
  // If the model's percentages were exactly right, how often would yours outscore it on this set?
  // Exact: builds up the chance of every possible points gap, one match at a time.
  luck(yours, model) {
    let gaps = new Map([[0, 1]]);
    model.forEach((q, i) => {
      const next = new Map(), sum = q.reduce((a, b) => a + b, 0);
      for (const [gap, chance] of gaps) for (let y = 0; y < 3; y++) {
        const g = gap + GAME.points(yours[i], y) - GAME.points(q, y);
        next.set(g, (next.get(g) || 0) + chance * q[y] / sum);
      }
      gaps = next;
    });
    let win = 0;
    for (const [gap, chance] of gaps) if (gap > 0) win += chance;
    return win;
  },
};
if (typeof module !== 'undefined') module.exports = GAME;
