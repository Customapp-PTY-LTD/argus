# MQL5 side of argus

Code that runs *inside* the MT5 terminal. This is the Mac-friendly path: the
official `MetaTrader5` Python package is Windows-only, but the Mac MT5 app
executes MQL5 natively — so terminal-side code talks to Supabase directly
over HTTPS and the Python bot never has to touch MT5 on macOS.

| File | What it does |
|---|---|
| `ArgusStage1Probe.mq5` | Stage 1 gate as a one-shot script: demo-check, live tick, optional 0.01-lot open+close, pushes an account snapshot to Supabase (portal tiles go live). Install steps are in the file header. |

## The two integration routes (decide at Stage 4)

- **Windows path** (`scripts/stage1_mt5_probe.py`): Python and the terminal on
  one Windows box/VPS; the bot drives MT5 directly. Simplest logic, needs
  Windows hosting.
- **Bridge path** (this folder): an always-on MQL5 EA pushes account/tick data
  to Supabase and polls a commands table that the Python engine writes
  (open/close/modify). Works with the Mac app; the decision engine stays in
  Python on any OS. More moving parts, but no Windows anywhere.

Stage 1 only needs the probe to pass — either route proves the pipe.

## WebRequest allowlist (required once per terminal)

MT5 blocks outbound HTTP unless the URL is allowlisted:
Tools → Options → Expert Advisors → tick **Allow WebRequest for listed URL**
and add `https://wyiapfxzzyzzacbqxiwq.supabase.co`.
