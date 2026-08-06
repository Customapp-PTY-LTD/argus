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

    const open = trades.filter(t => !t.closedAt);
    const closed = trades.filter(t => t.closedAt);

    set('agTradeCount', String(trades.length));
    set('agTradeCountMeta', open.length + ' open · ' + closed.length + ' closed');

    // Headline money figure: total unrealized (floating) P&L, live.
    const floating = open.reduce((sum, t) => sum + t.pnl, 0);
    const floatCurrency = open.length ? open[0].currency
        : (closed.length ? closed[0].currency : 'USD');
    set('agTradeNetPnl',
        open.length ? dataFunctions.formatSignedMoney(floating, floatCurrency) : '—',
        floating);

    if (!closed.length) {
        set('agTradeWinRate', '—');
        set('agTradeAvgHold', '—');
    } else {
        const wins = closed.filter(t => t.pnl > 0).length;
        const netPnl = closed.reduce((sum, t) => sum + t.pnl, 0);
        const avgHold = closed.reduce((sum, t) => sum + t.holdHours, 0) / closed.length;
        const currency = closed[0].currency;

        // A losing record shows itself plainly — no hiding behind a sub-50
        // "win rate". And percentages lie on tiny samples ("100% loss rate"
        // on one trade), so under 5 closed trades the tile speaks in plain
        // counts instead.
        const rateLabel = document.getElementById('agTradeRateLabel');
        if (rateLabel) rateLabel.textContent = 'Performance · closed';
        const losses = closed.length - wins;
        if (closed.length < 5) {
            set('agTradeWinRate',
                wins + (wins === 1 ? ' win' : ' wins') + ' · ' +
                losses + (losses === 1 ? ' loss' : ' losses'),
                wins > losses ? 1 : (wins < losses ? -1 : 0));
        } else {
            const winPct = Math.round((wins / closed.length) * 100);
            set('agTradeWinRate',
                winPct >= 50 ? winPct + '% wins' : (100 - winPct) + '% losses',
                winPct > 50 ? 1 : (winPct < 50 ? -1 : 0));
        }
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
        body.innerHTML = '<tr><td colspan="10"><div class="ag-empty"><i class="fas fa-right-left"></i>The record is empty — Argus has not yet struck.</div></td></tr>';
        return;
    }

    body.innerHTML = trades.map(t => {
        const sideChip = t.side === 'long'
            ? '<span class="ag-chip ag-chip-long">long</span>'
            : '<span class="ag-chip ag-chip-short">short</span>';
        const pnlClass = t.pnl >= 0 ? 'ag-pos' : 'ag-neg';
        const statusCell = t.closedAt
            ? '<span class="ag-chip ag-chip-flat">closed</span>'
            : '<span class="ag-chip ag-chip-amber">open</span>';
        const openedCell = t.openedAt
            ? `<span title="${esc(dataFunctions.formatTimeAgo(t.openedAt))}">${esc(dataFunctions.formatClock(t.openedAt))}</span>`
            : '—';
        const closedCell = t.closedAt
            ? `<span title="${esc(dataFunctions.formatTimeAgo(t.closedAt))}">${esc(dataFunctions.formatClock(t.closedAt))}</span>`
            : '—';

        return `
            <tr data-trade="${esc(t.id)}">
                <td class="ag-trade-when">${statusCell}</td>
                <td class="ag-trade-when">${openedCell}</td>
                <td class="ag-trade-when">${closedCell}</td>
                <td class="ag-trade-mono">${esc(t.id)}</td>
                <td class="ag-trade-mono">${esc(t.instrument)}</td>
                <td>${sideChip}</td>
                <td class="ag-trade-mono text-end">${t.lots.toFixed(2)}</td>
                <td class="ag-trade-mono text-end">${t.entry}</td>
                <td class="ag-trade-mono text-end">${t.exit == null ? '—' : t.exit}</td>
                <td class="ag-trade-mono text-end ${pnlClass}" ${t.closedAt ? '' : 'title="floating — refreshed live"'}>${esc(dataFunctions.formatSignedMoney(t.pnl, t.currency))}${t.closedAt ? '' : ' ~'}</td>
            </tr>
            <tr class="ag-trade-reason-row" data-reason-for="${esc(t.id)}" hidden>
                <td colspan="10">
                    <div class="ag-trade-reason">
                        <i class="fas fa-feather"></i>
                        <span class="label">why</span>
                        <span>${esc(t.reason)}</span>
                    </div>
                </td>
            </tr>`;
    }).join('');

    body.querySelectorAll('tr[data-trade]').forEach(row => {
        row.addEventListener('click', () => {
            const reasonRow = body.querySelector('tr[data-reason-for="' + row.getAttribute('data-trade') + '"]');
            if (reasonRow) reasonRow.hidden = !reasonRow.hidden;
        });
    });
}
