/**
 * Argus — Risk & Settings
 * Reads/writes through dataFunctions.getRiskSettings()/saveRiskSettings().
 * Settings live in localStorage until the backend owns them; the form is the
 * contract the Stage 4 decision engine will consume.
 */

// Test instruments (decision log 2026-08-06): the three US indices first;
// FX/gold kept available for later experiments. Names are Exness Standard
// symbols (the 'm' suffix is theirs).
const AG_ALL_INSTRUMENTS = ['US500m', 'USTECm', 'US30m', 'EURUSDm', 'GBPUSDm', 'XAUUSDm'];

async function initializeSettings() {
    const settings = await dataFunctions.getRiskSettings();
    fillRiskForm(settings);
    renderEnvInfo();

    const form = document.getElementById('agRiskForm');
    if (form && !form.dataset.bound) {
        form.dataset.bound = 'true';
        form.addEventListener('submit', onRiskFormSubmit);

        const resetBtn = document.getElementById('agRiskReset');
        if (resetBtn) {
            resetBtn.addEventListener('click', async () => {
                localStorage.removeItem('argus_risk_settings');
                fillRiskForm(await dataFunctions.getRiskSettings());
                flashSaveNote('defaults restored');
            });
        }
    }
}

function fillRiskForm(s) {
    const set = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.value = value;
    };
    set('agRiskPerTrade', s.riskPerTradePct);
    set('agMaxDailyLoss', s.maxDailyLossPct);
    set('agDailyTarget', s.dailyTarget ?? 0);
    set('agDailyStretch', s.dailyTargetStretch ?? 0);
    set('agGivebackPct', s.targetGivebackPct ?? 20);
    set('agLossPct', s.targetLossPct ?? 50);
    set('agMaxPositions', s.maxOpenPositions);
    set('agSentimentThreshold', s.sentimentThreshold);
    set('agDefaultSl', s.defaultSlPct);
    set('agDefaultTp', s.defaultTpPct);
    set('agPilotMinScore', s.pilotMinScore);
    set('agLotMultiplier', s.lotMultiplier);
    const pilotEl = document.getElementById('agPilotEnabled');
    if (pilotEl) pilotEl.checked = !!s.pilotEnabled;
    set('agWindowStart', s.tradingWindow.start);
    set('agWindowEnd', s.tradingWindow.end);

    renderDayBanked(s);

    const checksEl = document.getElementById('agInstrumentChecks');
    if (checksEl) {
        checksEl.innerHTML = AG_ALL_INSTRUMENTS.map(inst => `
            <div class="form-check form-check-inline">
                <input class="form-check-input" type="checkbox" id="agInst-${inst}" value="${inst}"
                    ${s.instruments.includes(inst) ? 'checked' : ''}>
                <label class="form-check-label" for="agInst-${inst}">${inst}</label>
            </div>`).join('');
    }
}

/** Today's target already hit? Say so, and offer the way back in — raising
 *  the target alone won't reopen the day, the lock has to be cleared. */
function renderDayBanked(s) {
    const el = document.getElementById('agDayBanked');
    if (!el) return;
    const today = new Date().toISOString().slice(0, 10);
    const banked = s.dayBankedOn === today;
    const soft = s.daySoftOn === today;
    if (!banked && !soft) {
        el.hidden = true;
        el.innerHTML = '';
        return;
    }
    const rand = (n) => 'R' + Math.round(n).toLocaleString('en-ZA');
    const target = Number(s.dailyTarget || 0);
    const stretch = Number(s.dailyTargetStretch || 0);
    const floor = target * (1 - Number(s.targetGivebackPct || 0) / 100);
    const msg = banked
        ? '<span class="text-success">Day banked — closed out and standing down.</span>'
        : '<span class="text-success">Target reached (' + rand(target) + ') — no new entries.</span>'
          + ' Open trades run to ' + rand(target + stretch)
          + ', floor ' + rand(floor) + '.';
    el.hidden = false;
    el.innerHTML = msg
        + ' <button type="button" class="btn btn-link btn-sm p-0 align-baseline" id="agResumeToday">Resume trading today</button>';
    document.getElementById('agResumeToday').addEventListener('click', async () => {
        const result = await dataFunctions.resumeTradingToday();
        if (result.success) {
            fillRiskForm(await dataFunctions.getRiskSettings());
            flashSaveNote('day reopened — argus trades again');
        } else {
            flashSaveNote('resume failed: ' + result.error);
        }
    });
}

async function onRiskFormSubmit(e) {
    e.preventDefault();

    const num = (id) => parseFloat(document.getElementById(id).value);
    const settings = {
        riskPerTradePct: num('agRiskPerTrade'),
        maxDailyLossPct: num('agMaxDailyLoss'),
        dailyTarget: num('agDailyTarget'),
        dailyTargetStretch: num('agDailyStretch'),
        targetGivebackPct: num('agGivebackPct'),
        targetLossPct: num('agLossPct'),
        maxOpenPositions: parseInt(document.getElementById('agMaxPositions').value, 10),
        sentimentThreshold: num('agSentimentThreshold'),
        defaultSlPct: num('agDefaultSl'),
        defaultTpPct: num('agDefaultTp'),
        pilotMinScore: num('agPilotMinScore'),
        lotMultiplier: num('agLotMultiplier'),
        pilotEnabled: document.getElementById('agPilotEnabled').checked,
        instruments: AG_ALL_INSTRUMENTS.filter(inst => {
            const el = document.getElementById('agInst-' + inst);
            return el && el.checked;
        }),
        tradingWindow: {
            start: document.getElementById('agWindowStart').value,
            end: document.getElementById('agWindowEnd').value,
            timezone: 'UTC'
        }
        // Kill switch lives in the header now (frieze), not this form.
    };

    const result = await dataFunctions.saveRiskSettings(settings);
    flashSaveNote(result.success
        ? (dataFunctions.isLive() ? 'saved — the bot reads these' : 'saved (local only — no backend)')
        : 'save failed: ' + result.error);
}

function flashSaveNote(text) {
    const note = document.getElementById('agRiskSaveNote');
    if (!note) return;
    note.textContent = text;
    setTimeout(() => { note.textContent = ''; }, 3500);
}

function renderEnvInfo() {
    const el = document.getElementById('agEnvInfo');
    if (!el) return;

    const esc = dataFunctions.escapeHtml;
    const rows = [
        ['Environment', esc(_appRouter.environment)],
        ['Backend', dataFunctions.isLive() ? esc(_appRouter.SupabaseUrl) : 'not connected — mock data'],
        ['Portal version', esc(_appRouter.version)],
        ['Mode', 'paper · demo only']
    ];
    el.innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
}
