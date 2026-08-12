/**
 * Argus — Signals (Stage 2 output)
 * Scored headlines from dataFunctions.getSignals(). The diverging score bar
 * always ships with its numeric label — polarity is never color-alone.
 */

async function initializeSignals() {
    await populateSignalInstrumentFilter();
    await renderSignalsTable();

    const rerender = () => renderSignalsTable();
    const instEl = document.getElementById('agSignalInstrument');
    const scoreEl = document.getElementById('agSignalMinScore');
    if (instEl && !instEl.dataset.wired) {
        instEl.dataset.wired = '1';
        instEl.addEventListener('change', rerender);
    }
    if (scoreEl && !scoreEl.dataset.wired) {
        scoreEl.dataset.wired = '1';
        scoreEl.addEventListener('change', rerender);
    }
}

async function populateSignalInstrumentFilter() {
    const select = document.getElementById('agSignalInstrument');
    if (!select || select.options.length > 1) return;

    const signals = await dataFunctions.getSignals({});
    const instruments = [...new Set(signals.flatMap(s => s.instruments))].sort();
    instruments.forEach(inst => {
        const opt = document.createElement('option');
        opt.value = inst;
        opt.textContent = inst;
        select.appendChild(opt);
    });
}

async function renderSignalsTable() {
    const body = document.getElementById('agSignalsBody');
    if (!body) return;

    const instrument = (document.getElementById('agSignalInstrument') || {}).value || null;
    const minAbsScore = parseFloat((document.getElementById('agSignalMinScore') || {}).value || '0');

    const signals = await dataFunctions.getSignals({ instrument, minAbsScore });
    const esc = dataFunctions.escapeHtml;

    const countEl = document.getElementById('agSignalCount');
    if (countEl) {
        // The learning scoreboard: graded predictions vs reality (all kinds)
        const graded = signals.filter(s => s.outcome !== null && s.outcome !== undefined);
        const correct = graded.filter(s => s.outcome === true).length;
        countEl.textContent = signals.length + ' signal' + (signals.length === 1 ? '' : 's') +
            (graded.length
                ? ' · prediction accuracy ' + Math.round(correct / graded.length * 100) +
                  '% (' + correct + '/' + graded.length + ' graded)'
                : '');
    }

    if (!signals.length) {
        body.innerHTML = '<tr><td colspan="7"><div class="ag-empty"><i class="fas fa-satellite-dish"></i>The hundred eyes see nothing here — no signals match these filters.</div></td></tr>';
        return;
    }

    body.innerHTML = signals.map(s => {
        const width = Math.min(50, Math.abs(s.score) * 50); // half-track = score 1.0
        const dir = s.score >= 0 ? 'pos' : 'neg';
        const valueClass = s.score > 0 ? 'ag-pos' : (s.score < 0 ? 'ag-neg' : '');
        const scoreLabel = (s.score >= 0 ? '+' : '') + s.score.toFixed(2);

        let outcomeCell = '<span class="ag-chip ag-chip-flat">—</span>';
        if (s.kind === 'technical' || s.kind === 'news' || s.kind === 'human_exit') {
            const fwd = s.outcomeReturn == null ? '' :
                ' (market did ' + (s.outcomeReturn >= 0 ? '+' : '') + s.outcomeReturn.toFixed(3) + '%)';
            if (s.outcome === true) {
                outcomeCell = `<span class="ag-chip ag-chip-long" title="prediction correct${fwd}">✓ correct</span>`;
            } else if (s.outcome === false) {
                outcomeCell = `<span class="ag-chip ag-chip-short" title="prediction wrong${fwd}">✗ wrong</span>`;
            } else {
                outcomeCell = '<span class="ag-chip ag-chip-flat" title="horizon not reached yet">pending</span>';
            }
        }
        return `
            <tr${s.actioned ? ` class="ag-pos-clickable" data-inst="${esc(s.instruments[0] || '')}" data-at="${s.at}"
                 title="this signal became a trade — click for its record"` : ''}>
                <td class="ag-signal-when" title="${esc(dataFunctions.formatTimeAgo(s.at))}">${esc(dataFunctions.formatClock(s.at))}</td>
                <td class="ag-signal-source">${esc(s.source)}</td>
                <td class="ag-signal-headline">${esc(s.headline)}</td>
                <td class="ag-signal-instruments">${s.instruments.map(i => '<span class="ag-chip ag-chip-info">' + esc(i) + '</span>').join('')}</td>
                <td>
                    <div class="ag-score-cell" title="Signal ${scoreLabel}">
                        <div class="ag-score-track"><div class="ag-score-fill ${dir}" style="width:${width}%"></div></div>
                        <span class="ag-score-value ${valueClass}">${scoreLabel}</span>
                    </div>
                </td>
                <td>${outcomeCell}</td>
                <td>${s.actioned
                    ? '<span class="ag-chip ag-chip-amber">traded</span>'
                    : '<span class="ag-chip ag-chip-flat">logged</span>'}</td>
            </tr>`;
    }).join('');

    if (!body.dataset.recordWired && window.agOpenTradeForContext) {
        body.dataset.recordWired = '1';
        body.addEventListener('click', (e) => {
            const row = e.target.closest('tr[data-inst]');
            if (row) window.agOpenTradeForContext(row.dataset.inst, Number(row.dataset.at));
        });
    }
}
