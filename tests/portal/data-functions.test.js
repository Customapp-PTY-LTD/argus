// The portal's data layer attaches rands-per-point to every trade row, from
// the closed-trade record. Loads the real data-functions.js in a sandbox with
// a stubbed Supabase client. Run: node --test tests/portal/
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '..', '..', 'admin-portal', 'js');
const rpp = require(path.join(root, 'rand-per-point.js'));

// Six closed US500m trades at 0.14 lots: a point is worth R16.5 per lot.
const closed = [10, -10, 12, -8, 15, -9].map((move, i) => ({
    instrument: 'US500m', side: 'long', lots: 0.14, entry: 7000,
    exit: 7000 + move, pnl: Math.round(move * 0.14 * 16.5 * 100) / 100,
}));
const open = { ref: 'p1', instrument: 'US500m', side: 'long', lots: 0.28, entry: 7000,
               pnl: -1.5, opened_at: '2026-10-28T12:00:00Z', currency: 'ZAR' };
const trade = { ref: 't1', instrument: 'US500m', side: 'long', lots: 0.14, entry: 7000,
                exit: 7010, pnl: 23.1, opened_at: '2026-10-28T11:00:00Z',
                closed_at: '2026-10-28T11:30:00Z', currency: 'ZAR' };
const unknown = { ref: 't2', instrument: 'US30m', side: 'long', lots: 0.05, entry: 50000,
                  exit: 50100, pnl: 82, opened_at: '2026-10-28T10:00:00Z',
                  closed_at: '2026-10-28T10:30:00Z', currency: 'ZAR' };

function load(queries) {
    const client = {
        from(table) {
            const q = { table, notClosed: false };
            const chain = {
                select: () => chain,
                is: () => { q.openOnly = true; return chain; },
                not: () => { q.notClosed = true; return chain; },
                order: () => chain,
                limit: () => chain,
                then(resolve) {
                    queries.push(q);
                    const data = q.notClosed ? closed : q.openOnly ? [open] : [trade, unknown];
                    resolve({ data, error: null });
                },
            };
            return chain;
        },
    };
    const sandbox = {
        window: { getSupabaseClient: () => client },
        _appRouter: { hasBackend: () => true },
        randPerPoint: rpp, console, Date, Number, Object, Math, Promise,
    };
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(path.join(root, 'data-functions.js'), 'utf8')
        + '\nthis.dataFunctions = dataFunctions;', sandbox);
    return sandbox.dataFunctions;
}

test('open positions carry rands per point, doubled with the size', async () => {
    const df = load([]);
    const [p] = await df.getOpenPositions();
    assert.ok(Math.abs(p.randPerPoint - 0.28 * 16.5) < 1e-6, String(p.randPerPoint));
    assert.equal(df.formatRandPerPoint(p.randPerPoint, p.currency).endsWith('/ pt'), true);
});

test('trades carry it too, and an instrument with no record shows a dash', async () => {
    const df = load([]);
    const rows = await df.getTrades();
    const t1 = rows.find(r => r.id === 't1');
    const t2 = rows.find(r => r.id === 't2');
    assert.ok(Math.abs(t1.randPerPoint - 0.14 * 16.5) < 1e-6);
    assert.equal(t2.randPerPoint, null);
    assert.equal(df.formatRandPerPoint(t2.randPerPoint), '—');
});

test('the factor lookup is cached, not repeated for every call', async () => {
    const queries = [];
    const df = load(queries);
    await df.getOpenPositions();
    await df.getTrades();
    await df.getRandPerPointFactors();
    assert.equal(queries.filter(q => q.notClosed).length, 1);
});

test('formatting: a figure, a dash for unknown, never NaN', () => {
    const df = load([]);
    assert.match(df.formatRandPerPoint(4.62, 'ZAR'), /4[.,]62.*\/ pt$/);
    assert.equal(df.formatRandPerPoint(null), '—');
    assert.equal(df.formatRandPerPoint(undefined), '—');
    assert.equal(df.formatRandPerPoint(NaN), '—');
});
