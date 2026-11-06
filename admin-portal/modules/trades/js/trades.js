/**
 * Argus — Trades (Stage 4 record)
 * Closed trades from dataFunctions.getTrades(). Clicking a row toggles its
 * reasoning — the same explanation the WhatsApp `explain <trade>` command
 * will serve (docs/plan.md, Stage 5).
 */

async function initializeTrades() {
    const [trades, status] = await Promise.all([
        dataFunctions.getTrades({}),
        dataFunctions.getBotStatus()
    ]);
    renderTradeSummary(trades, status);
    renderTradesTable(trades);
}

function renderTradeSummary(trades, status) {
    const set = (id, text, signedValue) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.textContent = text;
        if (signedValue !== undefined) {
            el.classList.toggle('is-pos', signedValue > 0);
            el.classList.toggle('is-neg', signedValue < 0);
        }
    };

    // Test trades (plumbing round-trips) are visible in the table but count
    // toward NO statistic — they are not trading performance.
    const real = trades.filter(t => !t.isTest);
    const open = real.filter(t => !t.closedAt);
    const closed = real.filter(t => t.closedAt);
    const tests = trades.length - real.length;

    set('agTradeCount', String(real.length));
    set('agTradeCountMeta', open.length + ' open · ' + closed.length + ' closed' +
        (tests ? ' · ' + tests + ' test' : ''));

    // Headline money figure: total unrealized (floating) P&L, live.
    const floating = open.reduce((sum, t) => sum + t.pnl, 0);
    const floatCurrency = open.length ? open[0].currency
        : (closed.length ? closed[0].currency : 'USD');
    set('agTradeNetPnl',
        open.length ? dataFunctions.formatSignedMoney(floating, floatCurrency) : '—',
        floating);

    if (!closed.length) {
        set('agTradeWinRate', '—');
        set('agTradeRateMeta', 'no closed trades yet');
        set('agTradeAvgHold', '—');
    } else {
        const wins = closed.filter(t => t.pnl > 0).length;
        const netPnl = closed.reduce((sum, t) => sum + t.pnl, 0);
        const avgHold = closed.reduce((sum, t) => sum + t.holdHours, 0) / closed.length;
        const currency = closed[0].currency;

        // Profitability leads — win rate is NOT profit. A trend follower
        // can lose most trades and still bank money when the wins outsize
        // the losses. Headline = payoff ratio (gross wins ÷ gross losses,
        // >1 means the book makes money); win rate rides underneath.
        const rateLabel = document.getElementById('agTradeRateLabel');
        const losses = closed.length - wins;
        const winPct = Math.round((wins / closed.length) * 100);
        const grossWin = closed.filter(t => t.pnl > 0)
            .reduce((s, t) => s + t.pnl, 0);
        const grossLoss = Math.abs(closed.filter(t => t.pnl < 0)
            .reduce((s, t) => s + t.pnl, 0));
        const profitable = grossWin > grossLoss;
        const pf = grossLoss > 0 ? (grossWin / grossLoss) : (grossWin > 0 ? null : 0);
        if (rateLabel) rateLabel.textContent = 'Edge · closed trades';
        set('agTradeWinRate',
            (profitable ? 'profitable' : 'unprofitable') +
            (pf !== null ? ' · ' + pf.toFixed(2) + '×' : ''),
            profitable ? 1 : -1);
        const avgWin = wins ? grossWin / wins : 0;
        const avgLoss = losses ? grossLoss / losses : 0;
        set('agTradeRateMeta',
            winPct + '% wins (' + wins + 'W · ' + losses + 'L) · avg win ' +
            dataFunctions.formatMoney(avgWin, currency) + ' vs loss ' +
            dataFunctions.formatMoney(avgLoss, currency));
        set('agTradeAvgHold', avgHold < 1
            ? Math.round(avgHold * 60) + 'm'
            : avgHold.toFixed(1) + 'h');
    }

    // Meta line: realized (small print) + when the floating was last synced
    const floatEl = document.getElementById('agTradeNetMeta');
    if (floatEl) {
        const syncNote = status && status.lastHeartbeat
            ? ' · synced ' + dataFunctions.formatClock(status.lastHeartbeat)
            : '';
        const realized = closed.reduce((sum, t) => sum + t.pnl, 0);
        floatEl.innerHTML = dataFunctions.escapeHtml(
            (closed.length
                ? 'realized ' + dataFunctions.formatSignedMoney(realized, floatCurrency)
                : 'nothing realized yet') + syncNote);
    }
}

function renderTradesTable(trades) {
    const body = document.getElementById('agTradesBody');
    if (!body) return;

    const esc = dataFunctions.escapeHtml;

    if (!trades.length) {
        body.innerHTML = '<tr><td colspan="11"><div class="ag-empty"><i class="fas fa-right-left"></i>The record is empty — argus has not traded yet.</div></td></tr>';
        return;
    }

    body.innerHTML = trades.map(t => {
        const sideChip = t.side === 'long'
            ? '<span class="ag-chip ag-chip-long">long</span>'
            : '<span class="ag-chip ag-chip-short">short</span>';
        const pnlClass = t.pnl >= 0 ? 'ag-pos' : 'ag-neg';
        const statusCell = t.origin === 'test'
            ? '<span class="ag-chip ag-chip-flat" title="plumbing test — excluded from all statistics">test</span>'
            : (t.closedAt
                ? '<span class="ag-chip ag-chip-flat">closed</span>'
                : '<span class="ag-chip ag-chip-amber">open</span>');
        const openedCell = t.openedAt
            ? `<span title="${esc(dataFunctions.formatTimeAgo(t.openedAt))}">${esc(dataFunctions.formatClock(t.openedAt))}</span>`
            : '—';
        const closedCell = t.closedAt
            ? `<span title="${esc(dataFunctions.formatTimeAgo(t.closedAt))}">${esc(dataFunctions.formatClock(t.closedAt))}</span>`
            : '—';
        // How long the trade lived — closed trades use the recorded hold,
        // open ones tick live against now.
        const heldHours = t.closedAt
            ? (t.holdHours || (t.openedAt ? (t.closedAt - t.openedAt) / 3600e3 : null))
            : (t.openedAt ? (Date.now() - t.openedAt) / 3600e3 : null);
        const heldCell = heldHours == null ? '—'
            : heldHours < 1 ? Math.round(heldHours * 60) + 'm'
            : heldHours < 24 ? heldHours.toFixed(1) + 'h'
            : Math.floor(heldHours / 24) + 'd ' + Math.round(heldHours % 24) + 'h';
        // Index points the trade moved in its favour: a short gains when
        // price falls, so the sign follows the side, not the price.
        const points = (t.exit == null || !Number.isFinite(t.entry) || !Number.isFinite(t.exit)) ? null
            : (t.side === 'long' ? t.exit - t.entry : t.entry - t.exit);
        const pointsCell = points == null ? '—'
            : (points >= 0 ? '+' : '-') + Math.abs(points).toFixed(2);
        const pointsClass = points == null ? '' : (points >= 0 ? 'ag-pos' : 'ag-neg');

        return `
            <tr data-trade="${esc(t.id)}">
                <td class="ag-trade-when">${statusCell}</td>
                <td class="ag-trade-when">${openedCell}</td>
                <td class="ag-trade-when">${closedCell}</td>
                <td class="ag-trade-mono text-end"${t.closedAt ? '' : ' title="still open — ticking"'}>${heldCell}${t.closedAt ? '' : ' ~'}</td>
                <td class="ag-trade-mono">${esc(t.instrument)}</td>
                <td>${sideChip}</td>
                <td class="ag-trade-mono text-end">${esc(dataFunctions.formatRandPerPoint(t.randPerPoint, t.currency))}</td>
                <td class="ag-trade-mono text-end">${t.entry}</td>
                <td class="ag-trade-mono text-end">${t.exit == null ? '—' : t.exit}</td>
                <td class="ag-trade-mono text-end ${pointsClass}">${pointsCell}</td>
                <td class="ag-trade-mono text-end ${pnlClass}" ${t.closedAt ? '' : 'title="floating — refreshed live"'}>${esc(dataFunctions.formatSignedMoney(t.pnl, t.currency))}${t.closedAt ? '' : ' ~'}</td>
            </tr>`;
    }).join('');

    body.querySelectorAll('tr[data-trade]').forEach((row, i) => {
        row.style.cursor = 'pointer';
        row.addEventListener('click', () => openTradeRecord(trades[i]));
    });
}
