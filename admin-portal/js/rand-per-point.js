/**
 * Rands per point: what one index point is worth for a trade of a given size.
 *
 * The owner reads rands per point, not lots (2026-10-28: "lots will just
 * confuse me"). The value of one point per 1.0 lot is MEASURED from closed
 * trades - realised pnl / points moved / lots - so it follows the exchange
 * rate and never needs configuring.
 *
 * This is the same sum as src/argus/money.py. tests/test_money.py and
 * tests/portal/rand-per-point.test.js run one shared fixture through both, so
 * change them together. Plain script: a browser global, and require()-able
 * from node for the test.
 */
(function (root, factory) {
    if (typeof module === 'object' && module.exports) module.exports = factory();
    else root.randPerPoint = factory();
})(typeof self !== 'undefined' ? self : this, function () {

    // pnl is stored in cents, so a small move makes pnl / move noisy.
    const MIN_MOVE_PTS = 3;
    // Fewer samples than this and the answer is "unknown", never a guess: a
    // different instrument's factor would be silently wrong.
    const MIN_SAMPLES = 3;

    function median(values) {
        const s = values.slice().sort((a, b) => a - b);
        const mid = s.length >> 1;
        return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
    }

    /** {instrument: rands per point per 1.0 lot} from closed-trade rows
     *  carrying instrument, side, lots, entry, exit and pnl. */
    function factorsFromClosed(rows) {
        const per = {};
        (rows || []).forEach(function (r) {
            if (r.exit == null || r.pnl == null || r.entry == null) return;   // open, or incomplete
            const lots = Number(r.lots), entry = Number(r.entry);
            const exit = Number(r.exit), pnl = Number(r.pnl);
            if (![lots, entry, exit, pnl].every(Number.isFinite)) return;
            const move = (exit - entry) * (r.side === 'long' ? 1 : -1);
            if (lots <= 0 || Math.abs(move) < MIN_MOVE_PTS) return;
            const k = pnl / (move * lots);
            if (k <= 0) return;      // pnl and the move disagree in sign: costs, not value
            (per[r.instrument] = per[r.instrument] || []).push(k);
        });
        const out = {};
        Object.keys(per).forEach(function (inst) {
            if (per[inst].length >= MIN_SAMPLES) {
                out[inst] = Math.round(median(per[inst]) * 1e4) / 1e4;
            }
        });
        return out;
    }

    /** Rands one point is worth for this trade, or null when unknown. */
    function forTrade(lots, instrument, factors) {
        const k = factors && factors[instrument];
        const n = Number(lots);
        if (!(k > 0) || !(n > 0)) return null;
        return n * k;
    }

    return { factorsFromClosed: factorsFromClosed, forTrade: forTrade,
             MIN_MOVE_PTS: MIN_MOVE_PTS, MIN_SAMPLES: MIN_SAMPLES };
});
