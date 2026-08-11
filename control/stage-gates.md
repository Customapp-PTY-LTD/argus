# Stage gates

Each stage has an entry gate (what must be true to start) and an exit gate (what must be proven to move on). A stage is not "done" because its code exists - it is done when the exit gate passes honestly.

---

## Stage 1 - MT5 demo connection — GATE PASSED 2026-08-06

**Entry:**
- [x] Broker chosen and MT5 demo account opened - MetaQuotes-Demo instant demo `5054026237` (USD, $100k paper). A ZAR broker demo can replace it later without code changes.
- [x] Decided where the MT5 terminal + backend run - nobody hosts a terminal: MetaApi cloud bridge (decision log 2026-08-06); the bot runs on the Mac for now.

**Exit:**
- [x] Python pulls live price data from the demo account - `scripts/stage1_metaapi_probe.py`, EURUSD bid/ask live.
- [x] A manual test trade placed and closed from Python, end to end - 0.01 lots EURUSD, position 57851619078 opened and closed 2026-08-06.
- [x] Connection recovery understood - MetaApi holds the server-side connection; each bot run reconnects via websocket. Deploy-from-cold was exercised on the first probe run (account was UNDEPLOYED; probe deployed it). Failure mode to watch: MetaApi credit exhaustion undeploys the account and the probe fails with a Forbidden error - top up and rerun.

## Stage 2 - News/sentiment pipeline (standalone)

**Entry:**
- [ ] News source(s) chosen (cost, latency, coverage compared in decision log)

**Exit:**
- [ ] Headlines flow through sentiment scoring on a schedule
- [ ] Scores logged to SQLite with timestamps - zero trading code involved
- [ ] At least 2 weeks of sentiment history accumulated for Stage 3

## Stage 3 - Backtesting

**Entry:**
- [ ] Historical price data for target instruments obtained
- [ ] Sentiment history from Stage 2 available

**Exit:**
- [ ] Backtest answers: did sentiment signals predict price moves?
- [ ] Result written up honestly in the decision log - including "no edge found" if so
- [ ] GATE: no Stage 4 work until a defensible edge is shown here

## Stage 4 - Decision engine + paper trading

**Entry:**
- [ ] Stage 3 showed a defensible edge

**Exit:**
- [ ] Buy/sell/hold logic combines sentiment + technicals
- [ ] Risk management live: position sizing, SL/TP, max daily loss
- [ ] Trades execute on the demo account with full reasoning logged per trade

## Stage 5 - WhatsApp control layer

**Entry:**
- [ ] Stage 4 running on demo

**Exit:**
- [ ] Commands work: `status`, `pause`/`resume`, `explain <trade>`, `set risk <%>`, `report`
- [ ] Outbound notifications: trade opened/closed, daily summary, unusual news flagged

## Stage 6 - Offline retraining loop — STAGED 2026-08-12 (first full week: w/e 2026-08-15)

**Exit:**
- [x] Periodic review process for logged trades exists - the weekly ritual (`scripts/week_ritual.sh`, launchd `za.co.customapp.argus.weekly`, Saturdays 10:00): (1) `weekly_review.py` writes the week's record honestly to control/reports/, (2) full wide sweep retrains on the entire archive, (3) refine sweep tunes exits around survivors. Ad-hoc runs via `scripts/movie.sh` anytime.
- [x] Retrained logic is re-backtested before deployment - structurally guaranteed: every sweep ranks ONLY on walk-forward out-of-sample results and adopts nothing that lost on unseen data. Known caveat: the sim does not yet model the profit-protect/flip-cut exits (decision log 2026-08-11) - alignment queued.
- [ ] GATE PASS awaits: one full week completed end-to-end (review + retrain + adoption) with the report reviewed by a human

## Stage 7 - Go-live decision point

Out of scope for this build plan. A separate, deliberate decision after sustained honest demo performance - not a stage to drift into.
