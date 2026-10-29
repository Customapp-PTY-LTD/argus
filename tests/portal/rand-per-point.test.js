// Rands per point, portal side. Run: node --test tests/portal/
// Shares tests/fixtures/rand_per_point.json with tests/test_money.py so the
// portal and Python versions of the sum cannot drift apart.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');

const rpp = require(path.join(__dirname, '..', '..', 'admin-portal', 'js', 'rand-per-point.js'));
const fixture = JSON.parse(fs.readFileSync(
    path.join(__dirname, '..', 'fixtures', 'rand_per_point.json'), 'utf8'));

test('factors match the shared fixture', () => {
    assert.deepEqual(rpp.factorsFromClosed(fixture.rows), fixture.factors);
});

test('per-trade figures match the shared cases', () => {
    for (const c of fixture.cases) {
        const got = rpp.forTrade(c.lots, c.instrument, fixture.factors);
        if (c.expect === null) assert.equal(got, null, JSON.stringify(c));
        else assert.ok(Math.abs(got - c.expect) < 1e-9, JSON.stringify(c) + ' got ' + got);
    }
});

test('a tiny move is too noisy to learn from', () => {
    const rows = Array(5).fill({ instrument: 'X', side: 'long', lots: 1, entry: 100, exit: 101, pnl: 99 });
    assert.deepEqual(rpp.factorsFromClosed(rows), {});
});

test('too few samples means unknown, not a borrowed guess', () => {
    const rows = Array(rpp.MIN_SAMPLES - 1).fill(
        { instrument: 'US30m', side: 'long', lots: 0.05, entry: 50000, exit: 50100, pnl: 82 });
    assert.deepEqual(rpp.factorsFromClosed(rows), {});
});

test('open and malformed rows are skipped', () => {
    const rows = [{ instrument: 'X', side: 'long', lots: 1, entry: 100, exit: null, pnl: 5 },
                  { instrument: 'X' }, {}, { lots: 'n/a' }, null].filter(Boolean);
    assert.deepEqual(rpp.factorsFromClosed(rows), {});
    assert.deepEqual(rpp.factorsFromClosed(null), {});
});

test('a losing trade counts the same as a winning one', () => {
    const rows = Array(3).fill({ instrument: 'X', side: 'long', lots: 1, entry: 100, exit: 90, pnl: -165 });
    assert.deepEqual(rpp.factorsFromClosed(rows), { X: 16.5 });
});

test('one outlier does not move the median', () => {
    const good = { instrument: 'X', side: 'long', lots: 1, entry: 100, exit: 110, pnl: 165 };
    assert.deepEqual(rpp.factorsFromClosed([good, good, { ...good, pnl: 900 }]), { X: 16.5 });
});

test('doubling the size doubles the figure; no factors means unknown', () => {
    const one = rpp.forTrade(0.14, 'US500m', { US500m: 16.5 });
    const two = rpp.forTrade(0.28, 'US500m', { US500m: 16.5 });
    assert.ok(Math.abs(two - one * 2) < 1e-9);
    assert.equal(rpp.forTrade(0.14, 'US500m', null), null);
});
