/**
 * Argus — Bot Brain
 * The bot's live chart-trend reasoning (brain_state, published every
 * analysis pass) plus the human's two correction levers:
 *   1. brain_settings — thresholds, horizon, evidence weights
 *   2. per-opinion agree/disagree verdicts — labeled data for Stage 6
 */

async function initializeBrain() {
    await Promise.allSettled([
        hydrateBrainCards(),
        hydrateBrainSettings(),
        hydrateBrainOpinions(),
        hydratePlaybook()
    ]);
    wireBrainForm();
}

async function hydratePlaybook() {
    const wrap = document.getElementById('agPlaybook');
    if (!wrap) return;
    const rows = await dataFunctions.getPlaybook();
    const esc = dataFunctions.escapeHtml;
    if (!rows.length) {
        wrap.innerHTML = '<div class="ag-empty"><i class="fas fa-book-open"></i>' +
            'No pages yet — the playbook writes itself as argus\'s trades close.</div>';
        return;
    }
    wrap.innerHTML = '<div class="table-responsive"><table class="table table-sm ag-table mb-0">' +
        '<thead><tr><th>Setup</th><th>Live record</th><th>Live P&amp;L</th>' +
        '<th>Backtest record</th><th>Backtest net %</th><th>Verdict</th></tr></thead><tbody>' +
        rows.map(r => {
            const liveRefuse = r.trades >= 5 && (r.wins / r.trades) < 0.35 && r.totalPnl < 0;
            const btRefuse = r.trades < 5 && r.btTrades >= 10 &&
                (r.btWins / r.btTrades) < 0.35 && r.btReturnPct < 0;
            const verdict = liveRefuse || btRefuse
                ? '<span class="ag-chip ag-chip-short">avoids this setup' +
                  (btRefuse ? ' (backtest)' : '') + '</span>'
                : (r.trades >= 5 || r.btTrades >= 10)
                    ? '<span class="ag-chip ag-chip-long">keeps trading it</span>'
                    : '<span class="ag-chip ag-chip-flat">learning (' + r.trades + '/5 live)</span>';
            const pnlCls = r.totalPnl > 0 ? 'ag-pos' : (r.totalPnl < 0 ? 'ag-neg' : '');
            const btCls = r.btReturnPct > 0 ? 'ag-pos' : (r.btReturnPct < 0 ? 'ag-neg' : '');
            return '<tr><td>' + esc(r.description) + '</td>' +
                '<td>' + r.wins + 'W · ' + (r.trades - r.wins) + 'L</td>' +
                '<td class="' + pnlCls + '">' + dataFunctions.formatMoney(r.totalPnl, r.currency || 'USD') + '</td>' +
                '<td>' + (r.btTrades ? r.btWins + 'W · ' + (r.btTrades - r.btWins) + 'L' : '—') + '</td>' +
                '<td class="' + btCls + '">' + (r.btTrades ? (r.btReturnPct >= 0 ? '+' : '') + r.btReturnPct.toFixed(2) + '%' : '—') + '</td>' +
                '<td>' + verdict + '</td></tr>';
        }).join('') + '</tbody></table></div>';
}

async function hydrateBrainCards() {
    const wrap = document.getElementById('agBrainCards');
    if (!wrap) return;

    const [states, rules, trades] = await Promise.all([
        dataFunctions.getBrainState(),
        dataFunctions.getRiskSettings(),
        dataFunctions.getTrades({ limit: 50 })
    ]);
    const openBot = new Set(trades
        .filter(t => t.origin === 'bot' && !t.closedAt)
        .map(t => t.instrument));
    const esc = dataFunctions.escapeHtml;

    // The bot explains its own inaction: why is this opinion not a trade?
    const tradeStance = (s) => {
        if (!rules) return '';
        if (!rules.pilotEnabled) return 'not trading: pilot is off';
        if (rules.killSwitch) return 'not trading: kill switch engaged';
        if (openBot.has(s.symbol)) return 'holding its position on this — one at a time';
        const min = rules.pilotMinScore;
        if (Math.abs(s.score) >= min) {
            return 'conviction above the ±' + min.toFixed(2) +
                ' trade threshold — trades at the next signal';
        }
        return 'no trade: conviction ' + (s.score >= 0 ? '+' : '') + s.score.toFixed(2) +
            ' is below the ±' + min.toFixed(2) + ' trade threshold';
    };

    if (!states.length) {
        wrap.innerHTML = '<div class="col-12"><div class="ag-panel"><div class="ag-empty">' +
            '<i class="fas fa-brain"></i>The brain has not published yet — is the runner lit?' +
            '</div></div></div>';
        return;
    }

    if (!wrap.dataset.overrideWired) {
        wrap.dataset.overrideWired = '1';
        wrap.addEventListener('click', async (e) => {
            const btn = e.target.closest('.ag-override-btn');
            if (!btn) return;
            btn.disabled = true;
            const r = await dataFunctions.requestOverride(btn.dataset.symbol, btn.dataset.side);
            btn.textContent = r.success
                ? 'override filed — argus executes within ~20s'
                : 'failed: ' + r.error;
        });
    }

    wrap.innerHTML = states.map(s => {
        const width = Math.min(50, Math.abs(s.score) * 50);
        const dir = s.score >= 0 ? 'pos' : 'neg';
        const scoreClass = s.score > 0 ? 'ag-pos' : (s.score < 0 ? 'ag-neg' : '');
        const ind = s.indicators;
        const rows = [
            ['EMA20 / EMA50', ind.ema20 != null ? ind.ema20 + ' / ' + ind.ema50 : '—'],
            ['EMA spread', ind.ema_spread_pct != null ? ind.ema_spread_pct + '%' : '—'],
            ['RSI(14)', ind.rsi14 != null ? ind.rsi14 : '—'],
            ['30m momentum', ind.roc30_pct != null ? ind.roc30_pct + '%' : '—']
        ].map(([k, v]) =>
            `<span class="k">${esc(k)}</span><span class="v">${esc(String(v))}</span>`).join('');

        return `
            <div class="col-md-4">
                <div class="ag-brain-card">
                    <div class="ag-brain-card-head">
                        <span class="ag-brain-symbol">${esc(s.symbol)}</span>
                        <span class="ag-brain-at" title="last analysis pass">${esc(dataFunctions.formatClock(s.at))}</span>
                        <span class="ag-brain-score ${scoreClass}">${(s.score >= 0 ? '+' : '') + s.score.toFixed(2)}</span>
                    </div>
                    <div class="ag-brain-track"><div class="ag-brain-fill ${dir}" style="width:${width}%"></div></div>
                    <div class="ag-brain-summary">${esc(s.summary)}</div>
                    <div class="ag-brain-indicators">${rows}</div>
                    <div class="ag-brain-stance">${esc(tradeStance(s))}${
                        rules && rules.pilotEnabled && !rules.killSwitch &&
                        !openBot.has(s.symbol) && Math.abs(s.score) < rules.pilotMinScore &&
                        Math.abs(s.score) >= 0.05
                            ? `<button type="button" class="ag-override-btn" data-symbol="${esc(s.symbol)}"
                                       data-side="${s.score >= 0 ? 'long' : 'short'}"
                                       title="Overrule the threshold: argus trades this ${s.score >= 0 ? 'long' : 'short'} lean at minimum size with full exit discipline">
                                   Override — trade this ${s.score >= 0 ? 'long' : 'short'} lean
                               </button>`
                            : ''
                    }</div>
                </div>
            </div>`;
    }).join('');
}

async function hydrateBrainSettings() {
    const s = await dataFunctions.getBrainSettings();
    if (!s) return;
    const set = (id, value) => {
        const el = document.getElementById(id);
        if (el && document.activeElement !== el) el.value = value;
    };
    set('agBrainMinOpinion', s.minOpinion);
    set('agBrainHorizon', s.horizonMinutes);
    set('agBrainCooldown', s.cooldownMinutes);
    set('agBrainWTrend', s.wTrend);
    set('agBrainWRsi', s.wRsi);
    set('agBrainWMomentum', s.wMomentum);
    set('agBrainWStructure', s.wStructure);
    const selfTuneEl = document.getElementById('agBrainSelfTune');
    if (selfTuneEl) selfTuneEl.checked = !!s.selfTune;
    const learnEl = document.getElementById('agBrainLearnWeights');
    if (learnEl) learnEl.checked = !!s.learnWeights;
}

function wireBrainForm() {
    const form = document.getElementById('agBrainForm');
    if (!form || form.dataset.wired) return;
    form.dataset.wired = '1';
    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const num = (id) => parseFloat(document.getElementById(id).value);
        const result = await dataFunctions.saveBrainSettings({
            minOpinion: num('agBrainMinOpinion'),
            horizonMinutes: parseInt(document.getElementById('agBrainHorizon').value, 10),
            cooldownMinutes: parseInt(document.getElementById('agBrainCooldown').value, 10),
            wTrend: num('agBrainWTrend'),
            wRsi: num('agBrainWRsi'),
            wMomentum: num('agBrainWMomentum'),
            wStructure: num('agBrainWStructure'),
            selfTune: document.getElementById('agBrainSelfTune').checked,
            learnWeights: document.getElementById('agBrainLearnWeights').checked
        });
        const note = document.getElementById('agBrainSaveNote');
        if (note) {
            note.textContent = result.success
                ? 'saved — the bot thinks this way from its next pass'
                : 'save failed: ' + result.error;
            setTimeout(() => { note.textContent = ''; }, 4000);
        }
    });
}

async function hydrateBrainOpinions() {
    const wrap = document.getElementById('agBrainOpinions');
    if (!wrap) return;

    const signals = (await dataFunctions.getSignals({ limit: 60 }))
        .filter(s => s.kind === 'technical')
        .slice(0, 12);
    const esc = dataFunctions.escapeHtml;

    const accEl = document.getElementById('agBrainAccuracy');
    if (accEl) {
        const graded = signals.filter(s => s.outcome !== null && s.outcome !== undefined);
        const correct = graded.filter(s => s.outcome === true).length;
        accEl.textContent = graded.length
            ? 'reality-graded accuracy: ' + Math.round(correct / graded.length * 100) +
              '% (' + correct + '/' + graded.length + ')'
            : 'no graded opinions yet';
    }

    if (!signals.length) {
        wrap.innerHTML = '<div class="ag-empty"><i class="fas fa-graduation-cap"></i>' +
            'No opinions yet — the bot only speaks when the evidence clears the threshold.</div>';
        return;
    }

    wrap.innerHTML = signals.map(s => {
        const outcome = s.outcome === true
            ? '<span class="ag-chip ag-chip-long">✓</span>'
            : s.outcome === false
                ? '<span class="ag-chip ag-chip-short">✗</span>'
                : '<span class="ag-chip ag-chip-flat">…</span>';
        const agreeCls = s.humanVerdict === 'agree' ? ' active-agree' : '';
        const disagreeCls = s.humanVerdict === 'disagree' ? ' active-disagree' : '';
        return `
            <div class="ag-opinion-row" data-signal="${s.id}">
                <span class="ag-opinion-time">${esc(dataFunctions.formatClock(s.at))}</span>
                <span class="ag-opinion-text" title="${esc(s.headline)}">${esc(s.headline.replace(/ 1m trend /, ' '))}</span>
                ${outcome}
                <span class="ag-opinion-verdict">
                    <button type="button" class="ag-verdict-btn${agreeCls}" data-verdict="agree"
                            title="I agree with this opinion"><i class="fas fa-thumbs-up"></i></button>
                    <button type="button" class="ag-verdict-btn${disagreeCls}" data-verdict="disagree"
                            title="I disagree — correct the record"><i class="fas fa-thumbs-down"></i></button>
                </span>
            </div>`;
    }).join('');

    if (!wrap.dataset.wired) {
        wrap.dataset.wired = '1';
        wrap.addEventListener('click', async (e) => {
            const btn = e.target.closest('.ag-verdict-btn');
            if (!btn) return;
            const row = btn.closest('[data-signal]');
            const id = row && row.dataset.signal;
            if (!id) return;
            const already = btn.classList.contains('active-agree') || btn.classList.contains('active-disagree');
            const verdict = already ? null : btn.dataset.verdict;
            const result = await dataFunctions.setSignalVerdict(id, verdict);
            if (result.success) hydrateBrainOpinions();
            else console.error('verdict save failed:', result.error);
        });
    }
}
